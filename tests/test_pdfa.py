"""Tests de la conformidad PDF/A y de cómo se guardan las páginas en un PDF.

pikepdf valida los bytes ya guardados. La validación independiente con veraPDF
está en ``test_pdfa_verapdf.py``.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pikepdf
import pymupdf
import pytest
from pikepdf import pdfa

from app.pipeline.page_context import AppContext
from app.services import pdfa_service
from app.services.ai_mode_assistant import TOOLS
from app.services.image_lib import ImageLib, add_pdf_page
from app.services.pdfa_service import (
    PdfAConformanceError,
    normalize_conformance,
    save_as_pdfa,
    upgrade_pdf_mode,
)
from app.services.transfer_service import (
    TransferConfig,
    TransferService,
    normalize_output_format,
    parse_transfer_config,
)
from app.ui.configurator.tabs.tab_transfer import TransferTab

LEVELS = [("PdfA1b", "1b"), ("PdfA2b", "2b")]


def _color(height: int = 60, width: int = 45) -> np.ndarray:
    img = np.full((height, width, 3), 240, np.uint8)
    img[10:30, 5:25] = (40, 90, 200)
    return img


def _gray(height: int = 60, width: int = 45) -> np.ndarray:
    return np.tile(np.linspace(0, 255, width, dtype=np.uint8), (height, 1))


def _bw(height: int = 61, width: int = 43) -> np.ndarray:
    """B/N con un ancho que no es múltiplo de 8 y un patrón asimétrico."""
    img = np.full((height, width), 255, np.uint8)
    img[3:20, 5:17] = 0
    img[40, :] = 0
    img[-1, -1] = 0
    return img


def _pages(tmp_path: Path, *images: np.ndarray) -> list[dict]:
    pages = []
    for i, img in enumerate(images):
        path = tmp_path / "paginas" / f"p{len(list(tmp_path.glob('paginas/*')))}.png"
        ImageLib.save(img, path)
        pages.append(
            {
                "image_path": str(path),
                "page_index": i,
                "fields": {},
                "ocr_text": "",
                "is_separator": False,
                "separator_value": "",
            }
        )
    return pages


def _config(dest: Path, **kw) -> TransferConfig:
    return TransferConfig(
        **{
            "mode": "pdf",
            "destination": str(dest),
            "filename_pattern": "doc",
            "pdf_conformance": "PdfA2b",
            **kw,
        }
    )


def _existing(path: Path, edit) -> bytes:
    """Crea un PDF ajeno con una página en color y lo que añada ``edit``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as doc:
        add_pdf_page(doc, _color(), dpi=72, quality=85)
        edit(doc)
        doc.save(path)
    return path.read_bytes()


def _image_info(path: Path, page: int) -> dict[str, str]:
    with pymupdf.open(path) as doc:
        xref = doc[page].get_images(full=True)[0][0]
        return {
            key: doc.xref_get_key(xref, key)[1]
            for key in ("Filter", "BitsPerComponent", "ColorSpace")
        }


class TestConfiguracion:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (None, "None"),
            ("", "None"),
            ("none", "None"),
            ("pdfa1B", "PdfA1b"),
            (" PdfA2b ", "PdfA2b"),
            ("PdfA9z", "PdfA9z"),
        ],
    )
    def test_normaliza_sin_perder_los_desconocidos(self, value, expected):
        assert normalize_conformance(value) == expected

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (None, ""),
            ("", ""),
            ("PDF", "pdf"),
            (".pdf", "pdf"),
            (" Tiff ", "tiff"),
            ("jpg", "jpg"),
            # Sin sinónimos: «jpeg» sale con la extensión .jpeg
            ("jpeg", "jpeg"),
            ("XYZ", "XYZ"),
            ("  ", "  "),  # falla al transferir: no es «(original)»
        ],
    )
    def test_normaliza_el_formato_sin_perder_los_desconocidos(self, value, expected):
        assert normalize_output_format(value) == expected
        assert TransferConfig(output_format=value).output_format == expected

    @pytest.mark.parametrize(
        ("mode", "conformance", "expected"),
        [
            ("pdf", None, ("pdf", "None")),
            ("pdf", "PdfA1b", ("pdf", "PdfA1b")),
            ("pdfa", None, ("pdf", "PdfA2b")),
            ("pdfa", "None", ("pdf", "PdfA2b")),  # «pdfa» prometía PDF/A
            ("pdfa", "PdfA1b", ("pdf", "PdfA1b")),
            ("tiff", None, ("tiff", "None")),
        ],
    )
    def test_modo_antiguo(self, mode, conformance, expected):
        assert upgrade_pdf_mode(mode, conformance) == expected

    def test_las_apps_antiguas_pasan_a_2b(self):
        config = parse_transfer_config('{"mode": "pdfa", "pdf_dpi": 300}')
        assert (config.mode, config.pdf_conformance) == ("pdf", "PdfA2b")
        assert config.pdf_dpi == 300

    def test_por_defecto_no_hay_pdfa(self):
        assert parse_transfer_config('{"mode": "pdf"}').pdf_conformance == "None"
        assert TransferConfig().pdf_conformance == "None"

    def test_los_scripts_ven_la_misma_configuracion(self):
        app = SimpleNamespace(
            id=1,
            name="App",
            description="",
            ai_config_json="{}",
            batch_fields_json="[]",
            pipeline_json="[]",
            transfer_json=json.dumps({"mode": "pdfa", "destination": "/out"}),
            auto_transfer=False,
            output_format="tiff",
        )
        config = AppContext.from_application(app).transfer_config
        assert (config["mode"], config["pdf_conformance"]) == ("pdf", "PdfA2b")

    def test_el_ai_mode_solo_propone_valores_validos(self):
        schema = json.dumps(TOOLS)
        assert '"pdfa"' not in schema
        assert '["None", "PdfA1b", "PdfA2b"]' in schema


class TestImagenes:
    """Paridad con FlexibarNET10: B/N en CCITT G4 y gris en un canal."""

    @pytest.mark.parametrize("width", [1, 8, 43, 2481])
    @pytest.mark.parametrize("channels", [1, 3, 4])
    def test_bn_en_g4_sin_perdida(self, tmp_path, width, channels):
        bw = _bw(width=width) if width > 17 else np.zeros((9, width), np.uint8)
        bw[0, 0] = 255
        image = bw if channels == 1 else np.dstack([bw] * 3)
        if channels == 4:
            image = np.dstack([image, np.full(bw.shape, 255, np.uint8)])

        path = tmp_path / "bn.pdf"
        with pymupdf.open() as doc:
            add_pdf_page(doc, image, dpi=72, quality=10)
            doc.save(path)

        assert _image_info(path, 0) == {
            "Filter": "/CCITTFaxDecode",
            "BitsPerComponent": "1",
            "ColorSpace": "/DeviceGray",
        }
        with pymupdf.open(path) as doc:
            pix = pymupdf.Pixmap(doc, doc[0].get_images(full=True)[0][0])
            got = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)
            assert np.array_equal(got[:, : pix.w], bw)
            rect = doc[0].rect
            assert (rect.width, rect.height) == (width, bw.shape[0])

    def test_paginas_de_un_solo_color(self, tmp_path):
        path = tmp_path / "lisas.pdf"
        with pymupdf.open() as doc:
            for value in (0, 255):
                add_pdf_page(
                    doc, np.full((20, 30), value, np.uint8), dpi=72, quality=85
                )
            doc.save(path)
        with pymupdf.open(path) as doc:
            for page, value in zip(doc, (0, 255), strict=True):
                pix = page.get_pixmap(colorspace=pymupdf.csGRAY)
                assert set(pix.samples) == {value}

    @pytest.mark.parametrize("channels", [1, 3])
    def test_el_gris_va_en_un_canal(self, tmp_path, channels):
        gray = _gray()
        path = tmp_path / "gris.pdf"
        with pymupdf.open() as doc:
            image = gray if channels == 1 else np.dstack([gray] * 3)
            add_pdf_page(doc, image, dpi=72, quality=95)
            doc.save(path)
        with pymupdf.open(path) as doc:
            extracted = doc.extract_image(doc[0].get_images(full=True)[0][0])
        assert (extracted["ext"], extracted["colorspace"]) == ("jpeg", 1)

    def test_el_color_sigue_en_color(self, tmp_path):
        path = tmp_path / "color.pdf"
        with pymupdf.open() as doc:
            add_pdf_page(doc, _color(), dpi=72, quality=95)
            doc.save(path)
        with pymupdf.open(path) as doc:
            extracted = doc.extract_image(doc[0].get_images(full=True)[0][0])
        assert (extracted["ext"], extracted["colorspace"]) == ("jpeg", 3)

    def test_afecta_al_pdf_normal_y_a_los_scripts(self, tmp_path):
        config = _config(tmp_path / "out", pdf_conformance="None")
        result = TransferService().transfer(_pages(tmp_path, _bw()), config)
        assert result.success, result.errors
        assert _image_info(Path(result.output_path), 0)["Filter"] == "/CCITTFaxDecode"

        # Antes, merge_to_pdf fallaba con las imágenes de un canal.
        merged = ImageLib.merge_to_pdf([_bw(), _gray()], tmp_path / "script.pdf")
        assert _image_info(merged, 0)["Filter"] == "/CCITTFaxDecode"
        assert _image_info(merged, 1)["Filter"] == "/DCTDecode"


class TestTransferencia:
    @pytest.mark.parametrize(("conformance", "level"), LEVELS)
    @pytest.mark.parametrize("dpi", [72, 200, 600])
    def test_lote_conforme(self, tmp_path, conformance, level, dpi):
        pages = _pages(tmp_path, _color(), _gray(), _bw())
        config = _config(tmp_path / "out", pdf_conformance=conformance, pdf_dpi=dpi)

        result = TransferService().transfer(pages, config, batch_id=1)

        assert result.success, result.errors
        assert result.files_transferred == 3
        report = pdfa.validate_written(result.output_path, level)
        assert report.passed, report.summary()
        with pymupdf.open(result.output_path) as doc:
            assert len(doc) == 3
            assert doc[0].rect.width == pytest.approx(45 * 72 / dpi, abs=0.01)
        assert [p.name for p in (tmp_path / "out").iterdir()] == ["doc.pdf"]

    @pytest.mark.parametrize(("conformance", "level"), LEVELS)
    def test_un_fichero_conforme_por_documento(self, tmp_path, conformance, level):
        pages = _pages(tmp_path, _color(), _bw(), _gray())
        pages[0].update(is_separator=True, separator_value="A")
        pages[2].update(is_separator=True, separator_value="B")
        config = _config(
            tmp_path / "out",
            pdf_conformance=conformance,
            grouping="document",
            filename_pattern="{separator}",
        )

        result = TransferService().transfer(pages, config, batch_id=1)

        assert result.success, result.errors
        files = sorted((tmp_path / "out").iterdir())
        assert [f.name for f in files] == ["A.pdf", "B.pdf"]
        for path in files:
            assert pdfa.validate_written(path, level).passed

    def test_el_pdf_normal_no_lleva_marcas(self, tmp_path):
        config = _config(tmp_path / "out", pdf_conformance="None")
        result = TransferService().transfer(_pages(tmp_path, _color()), config)
        assert result.success, result.errors
        with pymupdf.open(result.output_path) as doc:
            assert "pdfaid" not in (doc.get_xml_metadata() or "")

    @pytest.mark.parametrize(
        ("config", "reason"),
        [
            ({"pdf_conformance": "PdfA9z"}, "desconocida"),
            ({"mode": "folder", "output_format": "pdf"}, "un PDF por página"),
        ],
    )
    def test_lo_que_no_se_puede_cumplir_falla_antes_de_escribir(
        self, tmp_path, config, reason
    ):
        result = TransferService().transfer(
            _pages(tmp_path, _color()), _config(tmp_path / "out", **config)
        )
        assert not result.success
        assert reason in result.errors[0]
        assert not (tmp_path / "out").exists()

    @pytest.mark.parametrize("mode", ["folder", "tiff", "csv"])
    @pytest.mark.parametrize("output_format", ["", None])
    def test_solo_afecta_a_la_salida_en_pdf(self, tmp_path, mode, output_format):
        config = _config(tmp_path / "out", mode=mode, output_format=output_format)
        result = TransferService().transfer(_pages(tmp_path, _color()), config)
        assert result.success, result.errors

    def test_sin_pikepdf_falla_y_no_deja_nada(self, tmp_path, monkeypatch):
        monkeypatch.setitem(sys.modules, "pikepdf", None)
        result = TransferService().transfer(
            _pages(tmp_path, _color()), _config(tmp_path / "out")
        )
        assert not result.success
        assert "No se puede generar PDF/A-2b" in result.errors[0]
        assert result.files_transferred == 0
        assert not (tmp_path / "out").exists()

    @pytest.mark.parametrize("conformance", ["PdfA1b", "PdfA2b", "PdfA9z"])
    @pytest.mark.parametrize("output_format", ["pdf", "PDF", ".pdf", " pdf "])
    def test_pdf_por_pagina_explica_como_seguir(
        self, tmp_path, output_format, conformance
    ):
        """Falla hasta que el usuario decide, y el mensaje dice cómo hacerlo.

        ``TestPdfPorPaginaConfigurador`` sigue los pasos. Antes, con ``.pdf``
        salía un PDF corriente en lugar del PDF/A.
        """
        out = tmp_path / "out"
        config = _config(
            out,
            mode="folder",
            output_format=output_format,
            pdf_conformance=conformance,
        )
        result = TransferService().transfer(_pages(tmp_path, _color()), config)
        assert not result.success
        [error] = result.errors
        for text in (
            "PDF por página",
            "Configurador → Transferencia",
            "modo «pdf»",
            "«Conformidad PDF/A» en «Ninguna»",
        ):
            assert text in error
        assert "AI Mode" not in error
        assert not out.exists()


class TestPdfPorPaginaConfigurador:
    """Guardar en el Configurador y transferir de verdad.

    Sigue los dos caminos que propone el mensaje de ``conformance_problem``.
    """

    def _saved(self, qtbot, out: Path, edit=None, **kw) -> TransferConfig:
        """Abre la App en la pestaña, la edita con ``edit`` y la guarda."""
        app = SimpleNamespace(
            transfer_json=json.dumps(
                {
                    "mode": "folder",
                    "output_format": "pdf",
                    "destination": str(out),
                    "filename_pattern": "pagina_{page_index}",
                    "create_subdirs": False,
                    **kw,
                }
            )
        )
        tab = TransferTab(app)
        qtbot.addWidget(tab)
        if edit:
            edit(tab)
        tab.apply_to(app)
        return parse_transfer_config(app.transfer_json)

    def _assert_un_pdf_por_pagina(self, out: Path) -> None:
        files = sorted(out.iterdir())
        assert [f.name for f in files] == ["pagina_0.pdf", "pagina_1.pdf"]
        for path in files:
            with pymupdf.open(path) as doc:
                assert doc.is_pdf
                assert doc.page_count == 1

    @pytest.mark.parametrize("stored", ["pdf", "PDF", ".pdf"])
    def test_guardar_sin_cambios_sigue_dando_un_pdf_por_pagina(
        self, qtbot, tmp_path, stored
    ):
        out = tmp_path / "out"
        config = self._saved(qtbot, out, output_format=stored)
        result = TransferService().transfer(_pages(tmp_path, _color(), _bw()), config)
        assert result.success, result.errors
        assert result.files_transferred == 2
        self._assert_un_pdf_por_pagina(out)

    @pytest.mark.parametrize("conformance", ["PdfA1b", "PdfA2b"])
    def test_guardar_sin_cambios_no_quita_la_conformidad(
        self, qtbot, tmp_path, conformance
    ):
        out = tmp_path / "out"
        config = self._saved(qtbot, out, pdf_conformance=conformance)
        result = TransferService().transfer(_pages(tmp_path, _color()), config)
        assert not result.success
        assert "un PDF por página" in result.errors[0]
        assert not out.exists()

    @pytest.mark.parametrize("conformance", ["PdfA1b", "PdfA2b", "PdfA9z"])
    def test_paso_1_quitar_la_conformidad(self, qtbot, tmp_path, conformance):
        def quitar(tab: TransferTab) -> None:
            combo = tab._pdf_conformance_combo
            assert not tab._pdf_group.isHidden()
            combo.setCurrentIndex(combo.findData("None"))

        out = tmp_path / "out"
        config = self._saved(qtbot, out, quitar, pdf_conformance=conformance)
        result = TransferService().transfer(_pages(tmp_path, _color(), _bw()), config)
        assert result.success, result.errors
        self._assert_un_pdf_por_pagina(out)

    @pytest.mark.parametrize(("conformance", "level"), LEVELS)
    def test_paso_2_cambiar_al_modo_pdf(self, qtbot, tmp_path, conformance, level):
        out = tmp_path / "out"
        config = self._saved(
            qtbot,
            out,
            lambda tab: tab._mode_combo.setCurrentText("pdf"),
            pdf_conformance=conformance,
        )
        result = TransferService().transfer(_pages(tmp_path, _color(), _bw()), config)
        assert result.success, result.errors
        [path] = out.iterdir()
        assert pdfa.validate_written(path, level).passed
        with pymupdf.open(path) as doc:
            assert doc.page_count == 2

    def test_un_formato_desconocido_falla_tambien_despues_de_guardar(
        self, qtbot, tmp_path
    ):
        """Con «(original)» se exportarían los ficheros sin convertir."""
        out = tmp_path / "out"
        config = self._saved(qtbot, out, output_format="xyz")
        result = TransferService().transfer(_pages(tmp_path, _color()), config)
        assert not result.success
        assert ".xyz" in result.errors[0]
        assert not out.exists()


class TestFicherosProvisionales:
    """Un programa que vigile el destino no debe ver un PDF que no es PDF/A."""

    @pytest.mark.parametrize("fails", [False, True], ids=["conforme", "falla"])
    @pytest.mark.parametrize("exists", [False, True], ids=["nuevo", "fusionar"])
    def test_mientras_se_convierte_solo_se_ven_los_definitivos(
        self, tmp_path, monkeypatch, exists, fails
    ):
        out = tmp_path / "out"
        path = out / "doc.pdf"
        before = _existing(path, lambda doc: None) if exists else None
        seen: list[list[str]] = []
        real_save = pdfa.save

        def look() -> None:
            seen.append([p.name for p in out.iterdir() if p.suffix.lower() == ".pdf"])
            if exists:
                assert path.read_bytes() == before

        def save(*args, **kwargs):
            look()  # ya está escrito el PDF provisional
            if fails:
                raise RuntimeError("fallo simulado")
            report = real_save(*args, **kwargs)
            look()  # y ahora también el PDF/A, sin renombrar
            return report

        monkeypatch.setattr(pdfa, "save", save)
        result = TransferService().transfer(
            _pages(tmp_path, _color()), _config(out, collision_policy="merge")
        )

        assert result.success is not fails, result.errors
        final = ["doc.pdf"] if exists else []
        assert seen == [final] * (1 if fails else 2)
        if fails and not exists:
            assert not out.exists()
        else:
            assert [p.name for p in out.iterdir()] == ["doc.pdf"]
        if fails and exists:
            assert path.read_bytes() == before


class TestFusionar:
    @pytest.mark.parametrize(("conformance", "level"), LEVELS)
    def test_sigue_siendo_conforme_al_ampliar(self, tmp_path, conformance, level):
        config = _config(
            tmp_path / "out", pdf_conformance=conformance, collision_policy="merge"
        )
        for image in (_color(), _bw(), _gray()):
            result = TransferService().transfer(_pages(tmp_path, image), config)
            assert result.success, result.errors
            assert pdfa.validate_written(result.output_path, level).passed
        with pymupdf.open(result.output_path) as doc:
            assert len(doc) == 3

    @pytest.mark.parametrize("conformance", ["None", "PdfA2b"])
    def test_conserva_lo_que_tenia_el_pdf(self, tmp_path, conformance):
        """Regresión: el modo «pdfa» borraba enlaces, título y marcas."""

        def edit(doc):
            doc.set_metadata({"title": "Expediente 12", "author": "Archivo"})
            link = {
                "kind": pymupdf.LINK_URI,
                "from": pymupdf.Rect(5, 5, 30, 20),
                "uri": "https://example.org/",
            }
            doc[0].insert_link(link)

        _existing(tmp_path / "out" / "doc.pdf", edit)
        config = _config(
            tmp_path / "out", pdf_conformance=conformance, collision_policy="merge"
        )
        result = TransferService().transfer(_pages(tmp_path, _bw()), config)

        assert result.success, result.errors
        with pymupdf.open(result.output_path) as doc:
            assert len(doc) == 2
            assert doc.metadata["title"] == "Expediente 12"
            assert doc.metadata["author"] == "Archivo"
            assert [link["uri"] for link in doc[0].get_links()] == [
                "https://example.org/"
            ]

    @staticmethod
    def _widget(doc):
        widget = pymupdf.Widget()
        widget.field_name = "campo"
        widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        widget.rect = pymupdf.Rect(5, 5, 40, 20)
        doc[0].add_widget(widget)

    @pytest.mark.parametrize(
        ("edit", "reason"),
        [
            (lambda doc: doc[0].insert_text((5, 20), "x"), "not embedded"),
            (lambda doc: doc.embfile_add("a.txt", b"hola"), "embedded files"),
            (lambda doc: TestFusionar._widget(doc), "AcroForm"),
        ],
        ids=["fuente sin incrustar", "adjunto", "formulario"],
    )
    @pytest.mark.parametrize("conformance", ["PdfA1b", "PdfA2b"])
    def test_si_no_es_conforme_el_destino_no_cambia(
        self, tmp_path, conformance, edit, reason
    ):
        path = tmp_path / "out" / "doc.pdf"
        before = _existing(path, edit)
        config = _config(
            tmp_path / "out", pdf_conformance=conformance, collision_policy="merge"
        )

        result = TransferService().transfer(_pages(tmp_path, _color()), config)

        assert not result.success
        assert result.files_transferred == 0
        assert f"no cumple PDF/A-{conformance[-2:]}" in result.errors[0]
        assert reason in result.errors[0]
        assert path.read_bytes() == before
        assert [p.name for p in path.parent.iterdir()] == ["doc.pdf"]

    def test_un_fallo_retira_tambien_los_documentos_ya_escritos(self, tmp_path):
        """El segundo documento no es conforme: no queda salida a medias."""
        bad = tmp_path / "out" / "B.pdf"
        before = _existing(bad, lambda doc: doc[0].insert_text((5, 20), "x"))
        pages = _pages(tmp_path, _color(), _color())
        pages[0].update(is_separator=True, separator_value="A")
        pages[1].update(is_separator=True, separator_value="B")
        config = _config(
            tmp_path / "out",
            grouping="document",
            filename_pattern="{separator}",
            collision_policy="merge",
        )

        result = TransferService().transfer(pages, config)

        assert not result.success
        assert [p.name for p in bad.parent.iterdir()] == ["B.pdf"]
        assert bad.read_bytes() == before


class TestGuardarComoPdfA:
    def test_avisa_del_contenido_que_quita(self, tmp_path, caplog):
        src = tmp_path / "src.pdf"
        _existing(src, lambda doc: None)
        with pikepdf.open(src, allow_overwriting_input=True) as pdf:
            pdf.Root.Names = pikepdf.Dictionary(
                JavaScript=pikepdf.Dictionary(
                    Names=[
                        "a",
                        pdf.make_indirect(
                            pikepdf.Dictionary(
                                S=pikepdf.Name.JavaScript, JS="app.alert(1)"
                            )
                        ),
                    ]
                )
            )
            pdf.save(src)

        with caplog.at_level(logging.WARNING, logger=pdfa_service.__name__):
            save_as_pdfa(src, tmp_path / "dst.pdf", "PdfA2b", "final.pdf")

        assert "final.pdf" in caplog.text
        assert "JavaScript del documento" in caplog.text
        assert pdfa.validate_written(tmp_path / "dst.pdf", "2b").passed

    def test_no_avisa_si_no_quita_nada(self, tmp_path, caplog):
        src = tmp_path / "src.pdf"
        _existing(src, lambda doc: None)
        with caplog.at_level(logging.WARNING, logger=pdfa_service.__name__):
            save_as_pdfa(src, tmp_path / "dst.pdf", "PdfA2b", "final.pdf")
        assert caplog.text == ""

    def test_solo_quita_el_sello_de_mupdf(self, tmp_path):
        """Cualquier otro dato en ese ``/Info`` se conserva y se rechaza."""
        src = tmp_path / "src.pdf"
        _existing(src, lambda doc: None)
        with pikepdf.open(src, allow_overwriting_input=True) as pdf:
            assert list(pdf.Root.Info.keys()) == ["/Producer"]
            pdf.Root.Info["/Title"] = pikepdf.String("No se puede perder")
            pdf.save(src)

        with pytest.raises(PdfAConformanceError, match="/Info"):
            save_as_pdfa(src, tmp_path / "dst.pdf", "PdfA2b", "final.pdf")
        assert not (tmp_path / "dst.pdf").exists()

    def test_el_motivo_no_crece_sin_limite(self):
        findings = [SimpleNamespace(rule=f"r{i}", message="m" * 400) for i in range(9)]
        text = pdfa_service._reasons(
            SimpleNamespace(findings=findings + findings, verdict="fail")
        )
        assert len(text) <= 501
        few = pdfa_service._reasons(
            SimpleNamespace(
                findings=[SimpleNamespace(rule=f"r{i}", message="x") for i in range(5)],
                verdict="fail",
            )
        )
        assert few == "r0: x; r1: x; r2: x; y 2 más"
