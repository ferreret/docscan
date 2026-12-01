"""Tests de «Fusionar» en el modo ``pdf``, por lote y por documento.

Antes, el PDF existente se reescribía entero y la transferencia terminaba bien
aunque lo estropeara: uno protegido quedaba sin cifrar, y uno dañado se
sustituía por otro con páginas de menos o vacías.

El PDF por página y ``ImageLib.merge_to_pdf`` amplían con el mismo código
(``test_pdf_por_pagina.py``).
"""

from __future__ import annotations

import os
import re
import shutil
import stat
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pikepdf
import pymupdf
import pytest
from pikepdf import pdfa

from app.pipeline.page_context import AppContext, BatchContext
from app.services import image_lib, pdfa_service
from app.services.image_lib import ImageLib, write_pdf
from app.services.output_journal import OutputJournal
from app.services.script_engine import ScriptEngine
from app.services.transfer_flow import execute_transfer
from app.services.transfer_service import (
    TransferConfig,
    TransferResult,
    TransferService,
)
from tests.test_pdf_por_pagina import (
    _assert_only,
    _bw,
    _color,
    _foreign_pdf,
    _image,
    _page,
    _saved,
    _sizes,
)

PDFA = ["PdfA1b", "PdfA2b"]
CONFORMANCES = ["None", *PDFA]
GROUPINGS = ["batch", "document"]

# Se abre sin contraseña, pero solo deja imprimir.
OWNER = {"owner_pw": "propietario", "permissions": pymupdf.PDF_PERM_PRINT}
AES_256 = {"encryption": pymupdf.PDF_ENCRYPT_AES_256}

both_groupings = pytest.mark.parametrize("grouping", GROUPINGS)
all_conformances = pytest.mark.parametrize("conformance", CONFORMANCES)


def _config(out: Path, grouping: str, conformance: str, **kw) -> TransferConfig:
    return TransferConfig(
        **{
            "mode": "pdf",
            "destination": str(out),
            "grouping": grouping,
            "filename_pattern": "{separator}" if grouping == "document" else "B",
            "collision_policy": "merge",
            "pdf_conformance": conformance,
            **kw,
        }
    )


def _pages(folder: Path, grouping: str) -> list[dict]:
    """Dos páginas: las dos para ``B.pdf`` o, por documento, ``A.pdf`` y ``B.pdf``."""
    pages = [
        _page(_saved(folder / "src" / "0.png", _bw(400, 200)), 0),
        _page(_saved(folder / "src" / "1.png", _color(400, 200)), 1),
    ]
    if grouping == "document":
        for page, value in zip(pages, "AB", strict=True):
            page.update(is_separator=True, separator_value=value)
    return pages


def _transfer(
    tmp_path: Path, grouping: str, conformance: str, **kw
) -> tuple[Path, TransferResult]:
    """Amplía ``out/B.pdf``: devuelve el PDF y el resultado."""
    out = tmp_path / "out"
    result = TransferService().transfer(
        _pages(tmp_path, grouping), _config(out, grouping, conformance, **kw)
    )
    return out / "B.pdf", result


def _added(grouping: str) -> int:
    """Páginas que ``_transfer`` añade a ``B.pdf``."""
    return 2 if grouping == "batch" else 1


def _content(data: bytes, pages: int | None = None) -> dict:
    """Lo que se puede leer de un PDF (de sus ``pages`` primeras páginas)."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return {
            "metadatos": (doc.metadata["title"], doc.metadata["author"]),
            "marcadores": doc.get_toc(),
            "enlaces": [link["uri"] for link in doc[0].get_links()],
            "páginas": [
                doc[i].get_pixmap().samples
                for i in range(doc.page_count if pages is None else pages)
            ],
        }


def _assert_rejected(
    tmp_path: Path, grouping: str, conformance: str, data: bytes, reason: str
) -> None:
    """El PDF existente queda como estaba y no se crea ningún otro fichero."""
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    (out / "B.pdf").write_bytes(data)
    pdf, result = _transfer(tmp_path, grouping, conformance)
    assert not result.success
    assert result.files_transferred == 0
    assert re.search(reason, result.errors[0]), result.errors
    assert "B.pdf" in result.errors[0]
    assert not any(".tmp" in error for error in result.errors)
    assert pdf.read_bytes() == data
    # Por documento, tampoco queda el A.pdf que ya se había escrito
    _assert_only(out, "B.pdf")


def _broken_objects(data: bytes) -> dict[bytes, bytes]:
    """El mismo PDF con un objeto roto cada vez, sin cambiar de tamaño."""
    return {
        match[0].strip(): data[: match.start()]
        + b"\n9 9 xxx".ljust(len(match[0]))
        + data[match.end() :]
        for match in re.finditer(rb"\n\d+ 0 obj", data)
    }


class TestAmpliar:
    @pytest.mark.parametrize("use_objstms", [0, 1], ids=["normal", "objstm"])
    @both_groupings
    def test_sin_pdfa_lo_anterior_sigue_byte_a_byte(
        self, tmp_path, grouping, use_objstms
    ):
        original = _foreign_pdf(tmp_path / "out" / "B.pdf", use_objstms=use_objstms)
        for lote in (1, 2):
            pdf, result = _transfer(tmp_path, grouping, "None")
            assert result.success, result.errors
            assert pdf.read_bytes().startswith(original)
            assert _content(pdf.read_bytes(), 3) == _content(original)
            with pymupdf.open(pdf) as doc:
                assert not doc.is_repaired
                assert doc.page_count == 3 + lote * _added(grouping)
                assert doc.embfile_get("nota.txt") == b"adjunto"
        with pikepdf.open(pdf) as checked:
            assert checked.check_pdf_syntax() == []
        _assert_only(pdf.parent, *(["A.pdf"] * (grouping == "document")), "B.pdf")

    @pytest.mark.parametrize("use_objstms", [0, 1], ids=["normal", "objstm"])
    @pytest.mark.parametrize("conformance", PDFA)
    @both_groupings
    def test_con_pdfa_se_convierte_entero_y_conserva_lo_que_tenia(
        self, tmp_path, grouping, conformance, use_objstms
    ):
        original = _foreign_pdf(
            tmp_path / "out" / "B.pdf", attachment=False, use_objstms=use_objstms
        )
        for lote in (1, 2):
            pdf, result = _transfer(tmp_path, grouping, conformance)
            assert result.success, result.errors
            report = pdfa.validate_written(pdf, conformance[-2:])
            assert report.passed, report.summary()
            assert _content(pdf.read_bytes(), 3) == _content(original)
            assert len(_sizes(pdf)) == 3 + lote * _added(grouping)
        _assert_only(pdf.parent, *(["A.pdf"] * (grouping == "document")), "B.pdf")

    @all_conformances
    @both_groupings
    def test_las_paginas_salen_igual_que_en_un_pdf_nuevo(
        self, tmp_path, grouping, conformance
    ):
        """Mismos ``pdf_dpi``, calidad y compresión al crearlo y al ampliarlo."""
        options = {"pdf_dpi": 100, "pdf_jpeg_quality": 30}
        new, result = _transfer(tmp_path / "nuevo", grouping, conformance, **options)
        assert result.success, result.errors
        _foreign_pdf(tmp_path / "amp" / "out" / "B.pdf", attachment=False)
        grown, result = _transfer(tmp_path / "amp", grouping, conformance, **options)
        assert result.success, result.errors

        added = _added(grouping)
        assert _sizes(grown)[3:] == _sizes(new)
        # 200×400 píxeles a 100 DPI, aunque las imágenes digan 300
        assert _sizes(new) == [pytest.approx((144, 288), abs=0.01)] * added
        for i in range(added):
            assert _image(grown, 3 + i) == _image(new, i)
        # Y la calidad se aplica
        other, _ = _transfer(
            tmp_path / "otra",
            grouping,
            conformance,
            **{**options, "pdf_jpeg_quality": 95},
        )
        assert len(_image(other, added - 1)["raw"]) > len(_image(new, added - 1)["raw"])

    @pytest.mark.skipif(os.name == "nt", reason="permisos POSIX")
    @pytest.mark.parametrize("mode", [0o600, 0o444], ids=["privado", "solo lectura"])
    @all_conformances
    @both_groupings
    def test_conserva_los_permisos(self, tmp_path, grouping, conformance, mode):
        """Antes, al ampliar un PDF privado pasaban a leerlo otros usuarios."""
        pdf = tmp_path / "out" / "B.pdf"
        _foreign_pdf(pdf, attachment=False)
        pdf.chmod(mode)
        _, result = _transfer(tmp_path, grouping, conformance)
        assert result.success, result.errors
        assert pdf.stat().st_mode & 0o777 == mode
        assert len(_sizes(pdf)) == 3 + _added(grouping)


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.mark.skipif(os.name == "nt", reason="permisos POSIX")
class TestPermisosMientrasSeAmplia:
    """Otros usuarios con acceso a la carpeta no pueden leer un PDF privado.

    Quedan fuera la copia de ``OutputJournal`` mientras se crea y, con PDF/A,
    el temporal de pikepdf, que usa los permisos por defecto.
    """

    @pytest.fixture(autouse=True)
    def _umask(self) -> Iterator[None]:
        """Los ficheros nuevos los puede leer cualquiera (0644)."""
        previous = os.umask(0o022)
        yield
        os.umask(previous)

    @pytest.mark.parametrize("stale", [False, True], ids=["", "con restos"])
    @pytest.mark.parametrize("mode", [0o600, 0o440], ids=["0600", "0440"])
    @all_conformances
    @both_groupings
    def test_la_copia_es_privada_desde_que_se_crea(
        self, tmp_path, grouping, conformance, mode, stale
    ):
        pdf = tmp_path / "out" / "B.pdf"
        _foreign_pdf(pdf, attachment=False)
        pdf.chmod(mode)
        if stale:  # de un cierre inesperado, con permisos para todos
            for name in (".B.pdf.tmp", ".B.pdf.src.tmp"):
                (pdf.parent / name).write_bytes(b"resto")
        real, seen = shutil.copyfile, []

        def copia(src, dst, **kwargs):
            result = real(src, dst, **kwargs)
            if Path(dst).suffix == ".tmp":
                seen.append(_mode(Path(dst)))
            return result

        with patch.object(shutil, "copyfile", copia):
            _, result = _transfer(tmp_path, grouping, conformance)
        assert result.success, result.errors
        assert seen == [0o600]
        assert _mode(pdf) == mode

    @pytest.mark.parametrize("mode", [0o600, 0o440], ids=["0600", "0440"])
    @all_conformances
    @both_groupings
    def test_lo_sustituye_un_fichero_con_sus_permisos(
        self, tmp_path, grouping, conformance, mode
    ):
        pdf = tmp_path / "out" / "B.pdf"
        _foreign_pdf(pdf, attachment=False)
        pdf.chmod(mode)
        real, seen = Path.replace, []

        def sustituye(self, target):
            if Path(target) == pdf:
                seen.append(_mode(self))
            return real(self, target)

        with patch.object(Path, "replace", sustituye):
            _, result = _transfer(tmp_path, grouping, conformance)
        assert result.success, result.errors
        assert seen == [mode]
        assert _mode(pdf) == mode

    @pytest.mark.parametrize("convert", [None, shutil.copyfile], ids=["", "convert"])
    def test_si_no_se_pueden_poner_no_se_toca_el_pdf(self, tmp_path, convert):
        """También en los scripts, que no tienen quien restaure el PDF."""
        pdf = tmp_path / "B.pdf"
        original = _foreign_pdf(pdf)
        pdf.chmod(0o440)
        real = Path.chmod

        def falla(self, mode, **kwargs):
            if mode == 0o440:
                raise PermissionError("sin permisos")
            real(self, mode, **kwargs)

        with (
            patch.object(Path, "chmod", falla),
            pytest.raises(PermissionError, match="sin permisos"),
        ):
            write_pdf([_bw()], pdf, dpi=300, quality=85, append=True, convert=convert)
        assert pdf.read_bytes() == original
        assert _mode(pdf) == 0o440
        _assert_only(tmp_path, "B.pdf")

    @pytest.mark.parametrize("convert", [None, shutil.copyfile], ids=["", "convert"])
    def test_como_en_windows_no_queda_un_temporal_de_solo_lectura(
        self, tmp_path, convert
    ):
        """Windows no deja sustituir ni borrar un fichero de solo lectura."""
        pdf = tmp_path / "B.pdf"
        original = _foreign_pdf(pdf)
        pdf.chmod(0o444)
        real_replace, real_unlink = Path.replace, Path.unlink

        def check(path: Path) -> None:
            if path.exists() and not _mode(path) & stat.S_IWUSR:
                raise PermissionError(f"Acceso denegado: {path.name}")

        def replace(self, target):
            check(Path(target))
            return real_replace(self, target)

        def unlink(self, missing_ok=False):
            check(self)
            real_unlink(self, missing_ok=missing_ok)

        with (
            patch.object(Path, "replace", replace),
            patch.object(Path, "unlink", unlink),
            pytest.raises(PermissionError, match="Acceso denegado: B.pdf"),
        ):
            write_pdf([_bw()], pdf, dpi=300, quality=85, append=True, convert=convert)
        assert pdf.read_bytes() == original
        assert _mode(pdf) == 0o444
        _assert_only(tmp_path, "B.pdf")

    def test_un_pdf_nuevo_tiene_los_permisos_de_siempre(self, tmp_path):
        ImageLib.merge_to_pdf([_bw()], tmp_path / "nuevo.pdf", append=True)
        assert _mode(tmp_path / "nuevo.pdf") == 0o644
        for conformance in CONFORMANCES:
            pdf, result = _transfer(tmp_path / conformance, "batch", conformance)
            assert result.success, result.errors
            assert _mode(pdf) == 0o644


class TestProtegido:
    """Se abre sin contraseña, pero tiene restricciones del propietario."""

    encryptions = pytest.mark.parametrize(
        "encryption",
        [
            pymupdf.PDF_ENCRYPT_RC4_128,
            pymupdf.PDF_ENCRYPT_AES_128,
            pymupdf.PDF_ENCRYPT_AES_256,
        ],
        ids=["RC4-128", "AES-128", "AES-256"],
    )

    @encryptions
    @both_groupings
    def test_sin_pdfa_conserva_la_proteccion(self, tmp_path, grouping, encryption):
        pdf = tmp_path / "out" / "B.pdf"
        original = _foreign_pdf(pdf, encryption=encryption, **OWNER)
        with pikepdf.open(pdf) as doc:
            method, allow = doc.encryption.stream_method, doc.allow
        assert not allow.extract

        for lote in (1, 2):
            _, result = _transfer(tmp_path, grouping, "None")
            assert result.success, result.errors
            assert pdf.read_bytes().startswith(original)
            assert _content(pdf.read_bytes(), 3) == _content(original)
            with pikepdf.open(pdf) as doc:
                assert doc.is_encrypted
                assert doc.encryption.stream_method == method
                assert doc.allow == allow
                assert len(doc.pages) == 3 + lote * _added(grouping)
                assert doc.check_pdf_syntax() == []
            # La clave del propietario es la misma
            with pikepdf.open(pdf, password=OWNER["owner_pw"]) as doc:
                assert doc.owner_password_matched

    @encryptions
    @pytest.mark.parametrize("conformance", PDFA)
    @both_groupings
    def test_con_pdfa_se_rechaza(self, tmp_path, grouping, conformance, encryption):
        """Antes terminaba bien y quitaba la protección sin avisar."""
        data = _foreign_pdf(
            tmp_path / "out" / "B.pdf",
            attachment=False,
            encryption=encryption,
            **OWNER,
        )
        _assert_rejected(
            tmp_path,
            grouping,
            conformance,
            data,
            f"a PDF/A-{conformance[-2:]}: está protegido y PDF/A no admite cifrado",
        )

    @pytest.mark.parametrize("conformance", PDFA)
    @both_groupings
    def test_el_error_explica_como_seguir(self, tmp_path, grouping, conformance):
        """Cada salida que propone el mensaje funciona."""
        pdf = tmp_path / "out" / "B.pdf"
        original = _foreign_pdf(pdf, attachment=False, **AES_256, **OWNER)
        _, result = _transfer(tmp_path, grouping, conformance)
        [error] = [e for e in result.errors if "protegido" in e]
        for text in (
            "con la clave del propietario",
            "otro nombre de fichero",
            "«Conformidad PDF/A» en «Ninguna»",
            "Configurador → Transferencia",
        ):
            assert text in error

        # Otro nombre: sale un PDF/A nuevo y el protegido no cambia
        pattern = "otro_{separator}" if grouping == "document" else "otro_B"
        _, result = _transfer(tmp_path, grouping, conformance, filename_pattern=pattern)
        assert result.success, result.errors
        created = [p for p in pdf.parent.iterdir() if p.name.startswith("otro_")]
        assert created
        for path in created:
            assert pdfa.validate_written(path, conformance[-2:]).passed
        assert pdf.read_bytes() == original

        # Sin PDF/A: se amplía y conserva la protección
        _, result = _transfer(tmp_path, grouping, "None")
        assert result.success, result.errors
        assert pdf.read_bytes().startswith(original)
        with pikepdf.open(pdf) as doc:
            assert doc.is_encrypted

        # Sin la protección, quitada con la clave: se convierte a PDF/A
        with pikepdf.open(
            pdf, password=OWNER["owner_pw"], allow_overwriting_input=True
        ) as doc:
            doc.save(pdf, encryption=False)
        _, result = _transfer(tmp_path, grouping, conformance)
        assert result.success, result.errors
        assert pdfa.validate_written(pdf, conformance[-2:]).passed
        assert len(_sizes(pdf)) == 3 + 2 * _added(grouping)


class TestNoSePuedeAmpliar:
    @pytest.mark.parametrize("use_objstms", [0, 1], ids=["normal", "objstm"])
    @pytest.mark.parametrize("percent", [20, 50, 90])
    @all_conformances
    @both_groupings
    def test_truncado(self, tmp_path, grouping, conformance, percent, use_objstms):
        """MuPDF lo reparaba sin avisar, con las páginas 2 y 3 vacías."""
        data = _foreign_pdf(
            tmp_path / "out" / "B.pdf", attachment=False, use_objstms=use_objstms
        )
        data = data[: len(data) * percent // 100]
        _assert_rejected(tmp_path, grouping, conformance, data, "está dañado")

    @all_conformances
    @both_groupings
    def test_con_contrasena(self, tmp_path, grouping, conformance):
        data = _foreign_pdf(
            tmp_path / "out" / "B.pdf",
            attachment=False,
            user_pw="lector",
            **AES_256,
            **OWNER,
        )
        _assert_rejected(
            tmp_path, grouping, conformance, data, "pide contraseña para abrirlo"
        )

    @pytest.mark.parametrize("data", [b"", b"esto no es un PDF" * 20])
    @all_conformances
    @both_groupings
    def test_no_es_un_pdf(self, tmp_path, grouping, conformance, data):
        _assert_rejected(tmp_path, grouping, conformance, data, "no es un PDF")

    @all_conformances
    def test_sin_paginas(self, tmp_path, conformance):
        """Hay páginas, pero el PDF dice que no y MuPDF no las encuentra."""
        data = _foreign_pdf(tmp_path / "out" / "B.pdf", attachment=False)
        data = data.replace(b"/Count 3", b"/Count 0")
        _assert_rejected(tmp_path, "batch", conformance, data, "está dañado")

    @all_conformances
    def test_si_mupdf_lo_repara_al_guardar(self, tmp_path, conformance):
        """Al abrirlo no había visto ningún daño."""
        data = _foreign_pdf(tmp_path / "out" / "B.pdf", attachment=False)
        real, repaired = pymupdf.Document.saveIncr, []

        def guarda_y_repara(doc):
            real(doc)
            repaired.append(True)

        with (
            patch.object(pymupdf.Document, "saveIncr", guarda_y_repara),
            patch.object(
                pymupdf.Document, "is_repaired", property(lambda _: bool(repaired))
            ),
        ):
            _assert_rejected(tmp_path, "batch", conformance, data, "está dañado")
        assert repaired

    @all_conformances
    @both_groupings
    def test_un_objeto_roto_nunca_hace_perder_contenido(
        self, tmp_path, grouping, conformance
    ):
        """Se rechaza sin tocar el PDF, o se amplía y no se pierde nada.

        Antes podía faltar una página. Con PDF/A, también los marcadores.
        """
        pdf = tmp_path / "out" / "B.pdf"
        original = _foreign_pdf(pdf, attachment=False)
        rejected = 0
        for name, data in _broken_objects(original).items():
            pdf.write_bytes(data)
            (pdf.parent / "A.pdf").unlink(missing_ok=True)
            _, result = _transfer(tmp_path, grouping, conformance)
            now = pdf.read_bytes()
            if result.success:
                assert conformance != "None" or now.startswith(data), name
                assert _content(now, 3) == _content(data), name
                assert len(_sizes(pdf)) == 3 + _added(grouping), name
            else:
                rejected += 1
                assert now == data, name
                assert "B.pdf" in result.errors[0]
                assert ".tmp" not in result.errors[0]
                _assert_only(pdf.parent, "B.pdf")
        assert rejected

    @pytest.mark.parametrize(
        ("old", "new"),
        [
            (rb"(/Kids\[\d+ 0) R", rb"\1 /"),
            (rb"(/Title\(Portada\))>>", rb"\1xx"),
        ],
        ids=["una página", "los marcadores"],
    )
    @pytest.mark.parametrize("conformance", PDFA)
    @both_groupings
    def test_con_pdfa_tambien_lo_que_solo_detecta_qpdf(
        self, tmp_path, grouping, conformance, old, new
    ):
        """MuPDF no repara nada y el resultado sería un PDF/A conforme.

        Pero le faltaría ese contenido, que qpdf no puede leer.
        """
        data = _foreign_pdf(tmp_path / "out" / "B.pdf", attachment=False)
        data, count = re.subn(old, new, data)
        assert count == 1
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            assert not doc.is_repaired
        _assert_rejected(
            tmp_path, grouping, conformance, data, "a PDF/A-.b: el PDF está dañado"
        )


class TestFalloAMitad:
    """El PDF que ya existía vuelve a su contenido y no quedan temporales."""

    def _existing(self, tmp_path: Path, *names: str) -> dict[str, bytes]:
        return {
            name: _foreign_pdf(tmp_path / "out" / name, attachment=False)
            for name in names
        }

    def _assert_restored(self, tmp_path: Path, before: dict[str, bytes]) -> None:
        out = tmp_path / "out"
        _assert_only(out, *before)
        assert {name: (out / name).read_bytes() for name in before} == before

    @all_conformances
    def test_al_anadir_una_pagina(self, tmp_path, conformance):
        before = self._existing(tmp_path, "B.pdf")
        real, seen = image_lib.add_pdf_page, []

        def falla_en_la_segunda(*args, **kwargs):
            pdf = tmp_path / "out" / "B.pdf"
            # Mientras se escribe no se ve ningún otro .pdf, ni cambia este
            seen.append([p.name for p in pdf.parent.glob("*.pdf")])
            assert pdf.read_bytes() == before["B.pdf"]
            if len(seen) == 2:
                raise OSError("disco lleno")
            real(*args, **kwargs)

        with patch.object(image_lib, "add_pdf_page", falla_en_la_segunda):
            _, result = _transfer(tmp_path, "batch", conformance)
        assert seen == [["B.pdf"]] * 2
        assert "disco lleno" in result.errors[0]
        self._assert_restored(tmp_path, before)

    @all_conformances
    @both_groupings
    def test_al_guardar(self, tmp_path, grouping, conformance):
        """Con el fichero ya a medio escribir: solo se toca la copia."""
        before = self._existing(tmp_path, "B.pdf")
        real = pymupdf.Document.saveIncr

        def guarda_y_falla(doc):
            real(doc)
            raise OSError("disco lleno")

        with patch.object(pymupdf.Document, "saveIncr", guarda_y_falla):
            _, result = _transfer(tmp_path, grouping, conformance)
        assert not result.success
        assert "disco lleno" in result.errors[0]
        self._assert_restored(tmp_path, before)

    @pytest.mark.parametrize("conformance", PDFA)
    @both_groupings
    def test_al_convertir_a_pdfa(self, tmp_path, grouping, conformance):
        before = self._existing(tmp_path, "B.pdf")

        def escribe_y_falla(pdf, dst, *args, **kwargs):
            Path(dst).write_bytes(b"a medias")
            raise OSError("disco lleno")

        with patch.object(pdfa, "save", escribe_y_falla):
            _, result = _transfer(tmp_path, grouping, conformance)
        assert not result.success
        assert "disco lleno" in result.errors[0]
        self._assert_restored(tmp_path, before)

    @all_conformances
    def test_en_otro_documento(self, tmp_path, conformance):
        """``A.pdf`` ya estaba ampliado cuando falla ``B.pdf``, que está dañado."""
        before = self._existing(tmp_path, "A.pdf", "B.pdf")
        before["B.pdf"] = before["B.pdf"][: len(before["B.pdf"]) // 2]
        (tmp_path / "out" / "B.pdf").write_bytes(before["B.pdf"])
        grown = []

        result = TransferService().transfer(
            _pages(tmp_path, "document"),
            _config(tmp_path / "out", "document", conformance),
            on_page_callback=lambda index, ok: grown.append(
                (ok, len(_sizes(tmp_path / "out" / "A.pdf")))
            ),
        )

        assert grown == [(True, 4), (False, 4)]
        assert not result.success
        assert result.files_transferred == 0
        self._assert_restored(tmp_path, before)

    @all_conformances
    @both_groupings
    def test_despues_al_retirar_la_salida(self, tmp_path, grouping, conformance):
        before = self._existing(tmp_path, "B.pdf")
        engine = ScriptEngine()
        engine.compile_script(
            "on_transfer_advanced",
            "def on_transfer_advanced(app, batch, pages=None, result=None):\n"
            f"    data = Path({str(tmp_path / 'out' / 'B.pdf')!r}).read_bytes()\n"
            f"    raise RuntimeError('igual' if len(data) == "
            f"{len(before['B.pdf'])} else 'ampliado')\n",
        )
        result = execute_transfer(
            transfer_service=TransferService(),
            config=_config(tmp_path / "out", grouping, conformance),
            pages=_pages(tmp_path, grouping),
            batch_fields={},
            batch_id=7,
            script_engine=engine,
            contexts={"app": AppContext(id=1), "batch": BatchContext(id=7)},
        )
        assert not result.success
        assert any("ampliado" in error for error in result.errors), result.errors
        self._assert_restored(tmp_path, before)

    def test_retirar_restaura_tambien_la_proteccion(self, tmp_path):
        """Aunque la ampliación fuera correcta, quien llama puede retirarla."""
        pdf = tmp_path / "out" / "B.pdf"
        original = _foreign_pdf(pdf, **AES_256, **OWNER)
        journal = OutputJournal()
        result = TransferService().transfer(
            _pages(tmp_path, "batch"),
            _config(tmp_path / "out", "batch", "None"),
            journal=journal,
        )
        assert result.success, result.errors
        assert pdf.read_bytes() != original
        assert journal.rollback() == []
        assert pdf.read_bytes() == original
        _assert_only(pdf.parent, "B.pdf")


class TestMotivosDelRechazo:
    def test_no_muestran_los_ficheros_provisionales(self, tmp_path):
        """pikepdf pone en sus mensajes la ruta del que lee, también el suyo."""
        folder = tmp_path / "una carpeta (1)"
        src, dst = folder / ".mi doc.pdf.src.tmp", folder / ".mi doc.pdf.tmp"
        messages = [
            f"cannot read page content: {src} (object 5 0, offset 9)",
            f"cannot read ICC profile: {folder / f'.pikepdf.{dst.name}.0a1b2c'}: x",
        ]
        report = SimpleNamespace(
            findings=[SimpleNamespace(rule="r", message=m) for m in messages],
            verdict="fail",
        )
        assert pdfa_service._reasons(report, (src, dst), "mi doc.pdf") == (
            "r: cannot read page content: mi doc.pdf (object 5 0, offset 9); "
            "r: cannot read ICC profile: mi doc.pdf: x"
        )

    @pytest.mark.parametrize("conformance", PDFA)
    @both_groupings
    def test_en_una_transferencia(self, tmp_path, grouping, conformance):
        """El perfil de color no se puede descomprimir, pero el PDF está bien."""
        out = tmp_path / "out"
        data = _foreign_pdf(out / "B.pdf", attachment=False, deflate=True)
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            [profile] = {
                int(re.search(r"ICCBased (\d+) 0 R", text)[1])
                for text in (
                    doc.xref_object(xref, compressed=True)
                    for xref in range(1, doc.xref_length())
                )
                if "ICCBased" in text
            }
            raw = doc.xref_stream_raw(profile)
        damaged = raw[:20] + bytes(len(raw) - 20)
        data = data.replace(raw, damaged)
        (out / "B.pdf").write_bytes(data)

        pdf, result = _transfer(tmp_path, grouping, conformance)
        assert not result.success
        assert "B.pdf" in result.errors[0]
        assert ".tmp" not in result.errors[0]
        assert str(out) not in result.errors[0]
        assert pdf.read_bytes() == data
        _assert_only(out, "B.pdf")
