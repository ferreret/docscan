"""Tests del PDF por página (modo ``folder`` con ``output_format: "pdf"``).

Antes lo escribía Pillow: sin DPI de salida, la página se calculaba a 72 DPI
(un A4 a 300 DPI medía 2480×3508 pt), todo iba en JPEG y no se aplicaba la
calidad. «Fusionar» fallaba siempre con «save to original must be incremental».
"""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pikepdf
import pymupdf
import pytest
from PIL import Image

from app.pipeline.page_context import AppContext, BatchContext
from app.services import image_lib
from app.services.image_lib import ImageLib, add_pdf_page, source_dpi
from app.services.script_engine import ScriptEngine
from app.services.transfer_flow import execute_transfer
from app.services.transfer_service import TransferConfig, TransferService

# A4 en puntos y en píxeles a 300 DPI
A4 = (595.2, 841.92)
A4_300 = (3508, 2480)

FORMATS = ["tiff", "png", "jpg"]


def _color(height: int = 120, width: int = 90) -> np.ndarray:
    img = np.full((height, width, 3), 240, np.uint8)
    img[10:60, 5:50] = (40, 90, 200)
    return img


def _gray(height: int = 120, width: int = 90) -> np.ndarray:
    return np.tile(np.linspace(0, 255, width, dtype=np.uint8), (height, 1))


def _bw(height: int = 121, width: int = 91) -> np.ndarray:
    img = np.full((height, width), 255, np.uint8)
    img[3:40, 5:37] = 0
    img[-1, -1] = 0
    return img


def _page(path: Path, index: int = 0) -> dict:
    return {"image_path": str(path), "page_index": index, "fields": {}}


def _saved(path: Path, image: np.ndarray, dpi: int | None = 300) -> Path:
    """Imagen con sus DPI o, con ``None``, como la guarda ``cv2.imwrite``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if dpi is None:
        assert cv2.imwrite(str(path), image)
    else:
        ImageLib.save(image, path, dpi=dpi)
    return path


def _config(dest: Path, **kw) -> TransferConfig:
    return TransferConfig(
        **{
            "destination": str(dest),
            "output_format": "pdf",
            "filename_pattern": "doc",
            "create_subdirs": False,
            **kw,
        }
    )


def _transfer(dest: Path, *sources: Path, **kw) -> Path:
    """Transfiere las imágenes y devuelve ``doc.pdf``."""
    pages = [_page(src, i) for i, src in enumerate(sources)]
    result = TransferService().transfer(pages, _config(dest, **kw))
    assert result.success, result.errors
    assert result.files_transferred == len(pages)
    return dest / "doc.pdf"


def _sizes(pdf: Path) -> list[tuple[float, float]]:
    with pymupdf.open(pdf) as doc:
        return [(page.rect.width, page.rect.height) for page in doc]


def _image(pdf: Path, page: int = 0) -> dict:
    """Datos de la imagen de una página, con los bytes tal como se guardan."""
    with pymupdf.open(pdf) as doc:
        xref = doc[page].get_images(full=True)[0][0]
        info = doc.extract_image(xref)
        return {
            "size": (info["height"], info["width"]),
            "channels": info["colorspace"],
            "filter": doc.xref_get_key(xref, "Filter")[1],
            "raw": doc.xref_stream_raw(xref),
        }


def _assert_only(folder: Path, *names: str) -> None:
    """Ni temporales ni copias de seguridad junto a la salida."""
    assert sorted(p.name for p in folder.iterdir()) == sorted(names)


def _foreign_pdf(path: Path, *, attachment: bool = True, **save) -> bytes:
    """PDF de otro programa, con todo lo que no se puede perder al ampliarlo.

    PDF/A no admite su adjunto: para convertirlo, ``attachment=False``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as doc:
        for _ in range(3):
            add_pdf_page(doc, _color(), dpi=72, quality=85)
        doc[0].insert_link(
            {
                "kind": pymupdf.LINK_URI,
                "from": pymupdf.Rect(0, 0, 20, 20),
                "uri": "https://example.org/",
            }
        )
        doc.set_metadata({"title": "Expediente", "author": "Archivo"})
        doc.set_toc([[1, "Portada", 1]])
        if attachment:
            doc.embfile_add("nota.txt", b"adjunto")
        doc.save(path, **save)
    return path.read_bytes()


class TestDpiDeOrigen:
    @pytest.mark.parametrize("ext", FORMATS)
    @pytest.mark.parametrize("dpi", [150, 200, 300, 600])
    def test_se_usan_los_del_fichero(self, tmp_path, ext, dpi):
        src = _saved(tmp_path / f"p.{ext}", _color(), dpi)
        assert source_dpi(src) == pytest.approx((dpi, dpi), abs=0.02)

    @pytest.mark.parametrize("ext", FORMATS)
    def test_sin_ellos_se_suponen_300(self, tmp_path, ext):
        """``cv2.imwrite`` no los guarda: en un TIFF deja resolución 1."""
        assert source_dpi(_saved(tmp_path / f"p.{ext}", _color(), None)) == (300, 300)

    @pytest.mark.parametrize("ext", FORMATS)
    @pytest.mark.parametrize("dpi", [1, 49, 72])
    def test_los_que_no_son_fiables_cuentan_como_si_faltaran(self, tmp_path, ext, dpi):
        src = _saved(tmp_path / f"p.{ext}", _color(), dpi)
        assert source_dpi(src) == (300, 300)

    @pytest.mark.parametrize("ext", ["png", "jpg"])
    def test_replace_image_deja_escrito_72(self, tmp_path, ext):
        """Por qué 72 no es fiable: lo escribe DocScan cuando falta el dato."""
        src = _saved(tmp_path / f"p.{ext}", _color(), None)
        # Lo que hacen el Workbench y el worker al guardar la imagen
        ImageLib.save(_color(), src, dpi=int(ImageLib.get_dpi(src)[0]))
        with Image.open(src) as img:
            assert round(img.info["dpi"][0]) == 72
        assert source_dpi(src) == (300, 300)

    def test_un_fichero_ilegible_no_falla(self, tmp_path):
        assert source_dpi(tmp_path / "no_existe.png") == (300, 300)


class TestTamano:
    @pytest.mark.parametrize("ext", FORMATS)
    @pytest.mark.parametrize("dpi", [300, None])
    def test_un_a4_mide_lo_que_un_a4(self, tmp_path, ext, dpi):
        src = _saved(tmp_path / f"p.{ext}", _color(*A4_300), dpi)
        pdf = _transfer(tmp_path / "out", src)
        assert _sizes(pdf) == [pytest.approx(A4, abs=0.1)]
        assert _image(pdf)["size"] == A4_300

    @pytest.mark.parametrize("ext", FORMATS)
    @pytest.mark.parametrize("dpi", [150, 200, 600])
    def test_con_otros_dpi_tambien_sale_el_tamano_del_papel(self, tmp_path, ext, dpi):
        src = _saved(tmp_path / f"p.{ext}", _color(4 * dpi, 2 * dpi), dpi)
        pdf = _transfer(tmp_path / "out", src)
        assert _sizes(pdf) == [pytest.approx((144, 288), abs=0.1)]
        assert _image(pdf)["size"] == (4 * dpi, 2 * dpi)

    def test_con_dpi_distintos_en_cada_eje(self, tmp_path):
        """Un fax tiene la mitad de resolución en vertical (204×98)."""
        src = tmp_path / "fax.tiff"
        Image.fromarray(_gray(392, 408)).save(src, dpi=(204, 98))
        assert _sizes(_transfer(tmp_path / "a", src)) == [
            pytest.approx((144, 288), abs=0.1)
        ]
        # También al cambiar la resolución
        pdf = _transfer(tmp_path / "b", src, output_dpi=102)
        assert _sizes(pdf) == [pytest.approx((144, 288), abs=0.1)]
        assert _image(pdf)["size"] == (196, 204)

    @pytest.mark.parametrize("ext", FORMATS)
    @pytest.mark.parametrize("dpi", [300, None])
    @pytest.mark.parametrize(
        ("output_dpi", "expected"), [(300, (1200, 600)), (150, (600, 300))]
    )
    def test_los_dpi_de_salida_cambian_la_imagen_pero_no_el_papel(
        self, tmp_path, ext, dpi, output_dpi, expected
    ):
        """Antes, sin DPI, 300 ampliaba un PNG o un JPG más de 4 veces.

        Y con 300 DPI, un PNG (299,9994) se remuestreaba sin motivo.
        """
        src = _saved(tmp_path / f"p.{ext}", _color(1200, 600), dpi)
        pdf = _transfer(tmp_path / "out", src, output_dpi=output_dpi)
        assert _image(pdf)["size"] == expected
        assert _sizes(pdf) == [pytest.approx((144, 288), abs=0.1)]

    @pytest.mark.parametrize("ext", FORMATS)
    def test_los_demas_formatos_tampoco_se_amplian(self, tmp_path, ext):
        src = _saved(tmp_path / f"p.{ext}", _color(1200, 600), None)
        config = _config(tmp_path / "out", output_format="png", output_dpi=300)
        assert TransferService().transfer([_page(src)], config).success
        assert ImageLib.load(tmp_path / "out" / "doc.png")[0].shape[:2] == (1200, 600)


class TestCompresion:
    @pytest.mark.parametrize("ext", ["tiff", "png"])
    @pytest.mark.parametrize(
        ("image", "expected"),
        [
            (_bw(), ("/CCITTFaxDecode", 1)),
            (_gray(), ("/DCTDecode", 1)),
            (_color(), ("/DCTDecode", 3)),
        ],
        ids=["bn", "gris", "color"],
    )
    def test_es_la_del_modo_pdf(self, tmp_path, ext, image, expected):
        src = _saved(tmp_path / f"p.{ext}", image)
        por_pagina = _image(_transfer(tmp_path / "a", src, output_jpeg_quality=60))
        multipagina = _image(
            _transfer(tmp_path / "b", src, mode="pdf", pdf_jpeg_quality=60)
        )
        assert (por_pagina["filter"], por_pagina["channels"]) == expected
        assert por_pagina["raw"] == multipagina["raw"]

    def test_el_blanco_y_negro_no_pierde_nada(self, tmp_path):
        src = _saved(tmp_path / "p.tiff", _bw())
        pdf = _transfer(tmp_path / "out", src, output_jpeg_quality=1)
        with pymupdf.open(pdf) as doc:
            pix = pymupdf.Pixmap(doc, doc[0].get_images(full=True)[0][0])
            got = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)
            assert np.array_equal(got[:, : pix.w], _bw())

    def test_el_color_de_salida_decide_la_compresion(self, tmp_path):
        src = _saved(tmp_path / "p.tiff", _color())
        bn = _transfer(tmp_path / "bn", src, output_color_mode="bw")
        gris = _transfer(tmp_path / "gris", src, output_color_mode="grayscale")
        assert _image(bn)["filter"] == "/CCITTFaxDecode"
        assert (_image(gris)["filter"], _image(gris)["channels"]) == ("/DCTDecode", 1)

    def test_se_aplica_la_calidad_jpeg_tambien_al_fusionar(self, tmp_path):
        noise = np.random.default_rng(0).integers(0, 256, (200, 200, 3), np.uint8)
        src = _saved(tmp_path / "p.tiff", noise)
        sizes = {}
        for quality in (10, 95):
            pdf = _transfer(
                tmp_path / str(quality),
                src,
                src,
                collision_policy="merge",
                output_jpeg_quality=quality,
            )
            first, second = _image(pdf, 0)["raw"], _image(pdf, 1)["raw"]
            assert first == second
            sizes[quality] = len(first)
        assert sizes[10] < sizes[95] / 2

    @pytest.mark.parametrize("mode", ["folder", "pdf"])
    def test_lo_transparente_queda_en_blanco(self, tmp_path, mode):
        """Pillow lo conservaba; en JPEG se vería el negro que hay debajo."""
        image = np.zeros((96, 96, 4), np.uint8)
        image[32:64, 32:64] = (40, 90, 200, 255)
        image[80:, 80:] = (0, 0, 0, 128)
        src = tmp_path / "p.png"
        assert cv2.imwrite(str(src), image)

        pdf = _transfer(tmp_path / "out", src, mode=mode, output_jpeg_quality=95)
        with pymupdf.open(pdf) as doc:
            pix = pymupdf.Pixmap(doc, doc[0].get_images(full=True)[0][0])
        assert min(pix.pixel(8, 8)) > 250
        assert pix.pixel(48, 48) == pytest.approx((200, 90, 40), abs=8)
        assert pix.pixel(88, 88) == pytest.approx((127, 127, 127), abs=8)

    def test_image_lib_save_escribe_el_mismo_pdf(self, tmp_path):
        """Los scripts también pueden guardar un PDF con ``ImageLib.save``."""
        path = ImageLib.save(_bw(400, 200), tmp_path / "a.pdf", dpi=200)
        assert _sizes(path) == [pytest.approx((72, 144), abs=0.01)]
        assert _image(path)["filter"] == "/CCITTFaxDecode"
        # Sin DPI se suponen 300, no 72
        path = ImageLib.save(_bw(600, 300), tmp_path / "b.pdf")
        assert _sizes(path) == [pytest.approx((72, 144), abs=0.01)]


class TestFusionar:
    @pytest.mark.parametrize("output_dpi", [0, 150])
    def test_dentro_de_un_lote(self, tmp_path, output_dpi):
        """Todas las páginas miden lo mismo: antes, al fusionar, iban a 200."""
        sources = [
            _saved(tmp_path / "a.tiff", _bw(1200, 600)),
            _saved(tmp_path / "b.png", _gray(1200, 600)),
            _saved(tmp_path / "c.jpg", _color(1200, 600), None),
        ]
        out = tmp_path / "out"
        pdf = _transfer(out, *sources, collision_policy="merge", output_dpi=output_dpi)
        assert _sizes(pdf) == [pytest.approx((144, 288), abs=0.1)] * 3
        assert [_image(pdf, i)["channels"] for i in range(3)] == [1, 1, 3]
        _assert_only(out, "doc.pdf")

    @pytest.mark.parametrize(
        "save",
        [
            {},
            {"use_objstms": 1},
            {
                "encryption": pymupdf.PDF_ENCRYPT_AES_256,
                "owner_pw": "propietario",
                "permissions": pymupdf.PDF_PERM_PRINT,
            },
        ],
        ids=["normal", "objstm", "protegido"],
    )
    def test_con_el_pdf_de_otro_lote_se_conserva_su_contenido(self, tmp_path, save):
        out = tmp_path / "out"
        pdf = out / "doc.pdf"
        original = _foreign_pdf(pdf, **save)
        with pymupdf.open(pdf) as doc:
            metadata, permissions = doc.metadata, doc.permissions

        src = _saved(tmp_path / "p.tiff", _bw(1200, 600))
        for _ in range(2):  # dos lotes
            _transfer(out, src, collision_policy="merge")

        # Lo anterior sigue byte a byte, también lo que cubra una firma digital
        assert pdf.read_bytes().startswith(original)
        with pymupdf.open(pdf) as doc:
            assert not doc.is_repaired
            assert doc.page_count == 5
            assert doc.metadata == metadata
            assert doc.permissions == permissions
            assert [link["uri"] for link in doc[0].get_links()] == [
                "https://example.org/"
            ]
            assert doc.get_toc() == [[1, "Portada", 1]]
            assert doc.embfile_get("nota.txt") == b"adjunto"
        assert _sizes(pdf)[3:] == [pytest.approx((144, 288), abs=0.1)] * 2
        # qpdf no encuentra errores
        with pikepdf.open(pdf) as checked:
            assert checked.check_pdf_syntax() == []
        _assert_only(out, "doc.pdf")

    def test_un_fallo_a_mitad_devuelve_el_pdf_a_como_estaba(self, tmp_path):
        out = tmp_path / "out"
        original = _foreign_pdf(out / "doc.pdf")
        good = _saved(tmp_path / "ok.tiff", _bw())
        bad = tmp_path / "rota.tiff"
        bad.write_bytes(b"no es una imagen")
        config = _config(out, collision_policy="merge")
        grown = []

        result = TransferService().transfer(
            [_page(good, 0), _page(bad, 1)],
            config,
            on_page_callback=lambda index, ok: grown.append(
                (ok, (out / "doc.pdf").read_bytes() != original)
            ),
        )

        assert grown == [(True, True), (False, True)]  # la 1.ª sí se añadió
        assert not result.success
        assert result.files_transferred == 0
        assert (out / "doc.pdf").read_bytes() == original
        _assert_only(out, "doc.pdf")

        # El reintento no duplica la página del intento fallido
        assert (
            _sizes(_transfer(out, good, good, collision_policy="merge"))[3:]
            == [pytest.approx((91 * 72 / 300, 121 * 72 / 300), abs=0.01)] * 2
        )

    def test_un_fallo_a_mitad_retira_el_pdf_creado_en_el_mismo_lote(self, tmp_path):
        out = tmp_path / "out"
        good = _saved(tmp_path / "ok.tiff", _bw())
        bad = tmp_path / "rota.tiff"
        bad.write_bytes(b"no es una imagen")
        result = TransferService().transfer(
            [_page(good, 0), _page(good, 1), _page(bad, 2)],
            _config(out, collision_policy="merge"),
        )
        assert not result.success
        assert not out.exists()

    def test_si_falla_on_transfer_advanced_tambien_se_restaura(self, tmp_path):
        out = tmp_path / "out"
        original = _foreign_pdf(out / "doc.pdf")
        seen = out / "doc.pdf"
        engine = ScriptEngine()
        engine.compile_script(
            "on_transfer_advanced",
            "def on_transfer_advanced(app, batch, pages=None, result=None):\n"
            f"    size = Path({str(seen)!r}).stat().st_size\n"
            f"    raise RuntimeError('ampliado' if size > {len(original)} else 'no')\n",
        )
        src = _saved(tmp_path / "p.tiff", _bw())
        result = execute_transfer(
            transfer_service=TransferService(),
            config=_config(out, collision_policy="merge"),
            pages=[_page(src)],
            batch_fields={},
            batch_id=7,
            script_engine=engine,
            contexts={"app": AppContext(id=1), "batch": BatchContext(id=7)},
        )
        assert not result.success
        assert any("ampliado" in e for e in result.errors), result.errors
        assert seen.read_bytes() == original
        _assert_only(out, "doc.pdf")

    @pytest.mark.parametrize("conformance", ["PdfA1b", "PdfA2b"])
    def test_con_pdfa_sigue_fallando_y_no_toca_el_pdf(self, tmp_path, conformance):
        out = tmp_path / "out"
        original = _foreign_pdf(out / "doc.pdf")
        src = _saved(tmp_path / "p.tiff", _bw())
        result = TransferService().transfer(
            [_page(src)],
            _config(out, collision_policy="merge", pdf_conformance=conformance),
        )
        assert not result.success
        assert "un PDF por página" in result.errors[0]
        assert (out / "doc.pdf").read_bytes() == original
        _assert_only(out, "doc.pdf")


class TestNoSePuedeAmpliar:
    """El PDF existente queda como estaba, en la transferencia y en un script."""

    def _assert_intacto(self, tmp_path: Path, data: bytes, reason: str) -> None:
        out = tmp_path / "out"
        pdf = out / "doc.pdf"
        pdf.write_bytes(data)

        with pytest.raises(ValueError, match=reason):
            ImageLib.merge_to_pdf([_bw()], pdf, append=True)
        assert pdf.read_bytes() == data
        _assert_only(out, "doc.pdf")

        src = _saved(tmp_path / "p.tiff", _bw())
        result = TransferService().transfer(
            [_page(src)], _config(out, collision_policy="merge")
        )
        assert not result.success
        assert re.search(reason, result.errors[0])
        assert ".tmp" not in result.errors[0]
        assert pdf.read_bytes() == data
        _assert_only(out, "doc.pdf")

    @pytest.mark.parametrize("percent", [20, 50, 90])
    def test_un_pdf_truncado(self, tmp_path, percent):
        """MuPDF lo repararía sin avisar, quizá con menos contenido."""
        data = _foreign_pdf(tmp_path / "out" / "doc.pdf")
        data = data[: len(data) * percent // 100]
        self._assert_intacto(tmp_path, data, "'doc.pdf': .*está dañado")

    def test_un_objeto_roto_nunca_hace_perder_contenido(self, tmp_path):
        """Se rechaza sin tocar el PDF, o se amplía y lo anterior sigue igual.

        Al reescribir el PDF entero, MuPDF descartaba el objeto roto al
        guardar, aunque al abrirlo no hubiera visto ningún daño.
        """
        pdf = tmp_path / "doc.pdf"
        original = _foreign_pdf(pdf)
        outcomes = set()
        for match in re.finditer(rb"\n\d+ 0 obj", original):
            broken = b"\n9 9 xxx".ljust(len(match[0]))
            data = original[: match.start()] + broken + original[match.end() :]
            pdf.write_bytes(data)
            try:
                ImageLib.merge_to_pdf([_bw()], pdf, append=True)
            except Exception:
                assert pdf.read_bytes() == data, match[0]
                outcomes.add("rechazado")
            else:
                assert pdf.read_bytes().startswith(data), match[0]
                assert len(_sizes(pdf)) == 4, match[0]
                outcomes.add("ampliado")
            _assert_only(tmp_path, "doc.pdf")
        assert outcomes == {"rechazado", "ampliado"}

    def test_un_pdf_que_pide_contrasena(self, tmp_path):
        data = _foreign_pdf(
            tmp_path / "out" / "doc.pdf",
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="propietario",
            user_pw="lector",
        )
        self._assert_intacto(tmp_path, data, "pide contraseña")

    @pytest.mark.parametrize("data", [b"", b"esto no es un PDF" * 20])
    def test_un_fichero_que_no_es_un_pdf(self, tmp_path, data):
        (tmp_path / "out").mkdir()
        self._assert_intacto(tmp_path, data, "no es un PDF")


class TestMergeToPdfDesdeUnScript:
    def test_crea_y_amplia(self, tmp_path):
        pdf = tmp_path / "script.pdf"
        for image in (_bw(), _gray(), _color()):
            assert ImageLib.merge_to_pdf([image], pdf, append=True) == pdf
        assert [_image(pdf, i)["channels"] for i in range(3)] == [1, 1, 3]

        # Sin append se sustituye
        ImageLib.merge_to_pdf([_bw()], pdf)
        assert len(_sizes(pdf)) == 1
        _assert_only(tmp_path, "script.pdf")

    def test_el_ejemplo_del_ai_mode_funciona(self, tmp_path):
        """Las instrucciones del AI Mode recomiendan ``append=True``."""
        out = tmp_path / "archivo"
        out.mkdir()
        original = _foreign_pdf(out / "P1.pdf")
        engine = ScriptEngine()
        engine.compile_script(
            "on_transfer_advanced",
            "def on_transfer_advanced(app, batch, pages, result):\n"
            "    from app.services.image_lib import ImageLib\n"
            "    for page in pages:\n"
            "        ImageLib.merge_to_pdf(\n"
            f"            [page.image_path], str(Path({str(out)!r}) / 'P1.pdf'),\n"
            "            append=True,\n"
            "        )\n"
            "    return True\n",
        )
        sources = [_saved(tmp_path / f"p{i}.tiff", _bw()) for i in range(2)]
        result = execute_transfer(
            transfer_service=TransferService(),
            config=_config(tmp_path / "out", standard_enabled=False),
            pages=[_page(src, i) for i, src in enumerate(sources)],
            batch_fields={},
            batch_id=7,
            script_engine=engine,
            contexts={"app": AppContext(id=1), "batch": BatchContext(id=7)},
        )
        assert result.success, result.errors
        assert (out / "P1.pdf").read_bytes().startswith(original)
        assert len(_sizes(out / "P1.pdf")) == 5

    @pytest.mark.parametrize("append", [True, False])
    def test_un_fallo_a_mitad_deja_el_original(self, tmp_path, append):
        pdf = tmp_path / "doc.pdf"
        original = _foreign_pdf(pdf)
        real, calls = image_lib.add_pdf_page, []

        def falla_en_la_segunda(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise OSError("disco lleno")
            real(*args, **kwargs)

        with (
            patch.object(image_lib, "add_pdf_page", falla_en_la_segunda),
            pytest.raises(OSError, match="disco lleno"),
        ):
            ImageLib.merge_to_pdf([_bw(), _bw()], pdf, append=append)
        assert pdf.read_bytes() == original
        _assert_only(tmp_path, "doc.pdf")

    def test_un_fallo_al_guardar_deja_el_original(self, tmp_path):
        """El fichero ya estaba a medio escribir: solo se toca la copia."""
        pdf = tmp_path / "doc.pdf"
        original = _foreign_pdf(pdf)
        real = pymupdf.Document.saveIncr

        def guarda_y_falla(doc):
            real(doc)
            raise OSError("disco lleno")

        with (
            patch.object(pymupdf.Document, "saveIncr", guarda_y_falla),
            pytest.raises(OSError, match="disco lleno"),
        ):
            ImageLib.merge_to_pdf([_bw()], pdf, append=True)
        assert pdf.read_bytes() == original
        _assert_only(tmp_path, "doc.pdf")
