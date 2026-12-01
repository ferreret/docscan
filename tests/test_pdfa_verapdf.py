"""Valida con veraPDF los PDF/A que genera la transferencia.

veraPDF es el validador de referencia y es independiente de pikepdf, que es
quien los genera y los valida en la aplicación. Se ejecuta en el CI. En local::

    tools/install_verapdf.sh /tmp/verapdf
    DOCSCAN_VERAPDF=/tmp/verapdf/verapdf pytest tests/test_pdfa_verapdf.py
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from app.services.image_lib import ImageLib, add_pdf_page
from app.services.transfer_service import TransferConfig, TransferService
from tests.test_pdf_por_pagina import _foreign_pdf

VERAPDF = os.environ.get("DOCSCAN_VERAPDF", "")

# Solo se salta si no se pide. Con la variable definida, que falte veraPDF es
# un fallo: el CI no puede dar por buena una validación que no se ha hecho.
pytestmark = [
    pytest.mark.skipif(not VERAPDF, reason="DOCSCAN_VERAPDF no está definida"),
    pytest.mark.timeout(300),
]

LEVELS = [("PdfA1b", "1b"), ("PdfA2b", "2b")]


def _validate(level: str, *files: Path) -> dict[str, tuple[bool, list[str]]]:
    """Valida los ficheros con un nivel explícito, sin autodetectarlo.

    Returns:
        Para cada fichero, si es conforme y las reglas que incumple.
    """
    # 0 = todos conformes y 1 = alguno no; el resultado se lee del informe.
    process = subprocess.run(
        [VERAPDF, "-f", level, "--format", "json", *map(str, files)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=240,
        check=False,
    )
    assert process.returncode in (0, 1), process.stderr
    results = {}
    for job in json.loads(process.stdout)["report"]["jobs"]:
        [result] = job["validationResult"]
        assert result["profileName"].startswith(f"PDF/A-{level} ")
        rules = [
            f"{rule['clause']}-{rule['testNumber']}"
            for rule in result["details"]["ruleSummaries"]
        ]
        results[Path(job["itemDetails"]["name"]).name] = (result["compliant"], rules)
    assert set(results) == {path.name for path in files}
    return results


def _images() -> list[np.ndarray]:
    """Una página en color, otra en gris y otra en B/N puro, de un A4 a 100 DPI."""
    color = np.full((1169, 827, 3), 245, np.uint8)
    cv2.putText(color, "Pagina", (60, 200), 0, 3, (20, 20, 20), 5)
    color[400:700, 100:500] = (40, 90, 200)
    gray = cv2.cvtColor(color, cv2.COLOR_BGR2GRAY)
    return [color, gray, np.where(gray > 127, 255, 0).astype(np.uint8)]


def _pages(folder: Path, images: list[np.ndarray]) -> list[dict]:
    folder.mkdir(parents=True)
    pages = []
    for i, image in enumerate(images):
        path = folder / f"{i}.png"
        ImageLib.save(image, path)
        pages.append({"image_path": str(path), "page_index": i, "fields": {}})
    return pages


@pytest.mark.parametrize(("conformance", "level"), LEVELS)
def test_las_salidas_son_conformes(tmp_path, conformance, level):
    """Por lote y por documento, con varios DPI y ampliando el fichero."""
    images = _images()
    out = tmp_path / "out"
    service = TransferService()

    def transfer(folder: str, pages: list[dict], **kw) -> None:
        config = TransferConfig(
            mode="pdf",
            destination=str(out),
            pdf_conformance=conformance,
            filename_pattern=folder,
            **kw,
        )
        result = service.transfer(pages, config, batch_id=1)
        assert result.success, result.errors

    for dpi in (72, 200, 300, 600):
        pages = _pages(tmp_path / f"dpi{dpi}", images)
        transfer(f"lote_{dpi}", pages, pdf_dpi=dpi)

    pages = _pages(tmp_path / "doc", images)
    for page, value in zip(pages, "ABC", strict=True):
        page.update(is_separator=True, separator_value=value)
    transfer("documento_{separator}", pages, grouping="document")

    for n in range(5):
        pages = _pages(tmp_path / f"amp{n}", [images[n % 3]])
        transfer("ampliado", pages, collision_policy="merge")

    # Un PDF de una versión anterior (páginas JPEG, sin marcas) que se amplía
    with pymupdf.open() as doc:
        page = doc.new_page(width=595, height=842)
        jpeg = cv2.imencode(".jpg", images[0])[1].tobytes()
        page.insert_image(page.rect, stream=jpeg)
        doc.save(out / "anterior.pdf")
    transfer("anterior", _pages(tmp_path / "ant", images[2:]), collision_policy="merge")

    # PDF de otro programa, con enlaces, marcadores y metadatos: por lote y por
    # documento, dos veces cada uno
    for use_objstms in (0, 1):
        for grouping in ("batch", "document"):
            name = f"ajeno_{grouping}_{use_objstms}"
            _foreign_pdf(out / f"{name}.pdf", attachment=False, use_objstms=use_objstms)
            for n in range(2):
                pages = _pages(tmp_path / f"{name}_{n}", [images[n], images[2]])
                for page in pages if grouping == "document" else []:
                    page.update(is_separator=True, separator_value="X")
                transfer(name, pages, grouping=grouping, collision_policy="merge")

    files = sorted(out.glob("*.pdf"))
    assert len(files) == 4 + 3 + 1 + 1 + 4
    assert _validate(level, *files) == {path.name: (True, []) for path in files}


def test_control_un_pdf_normal_no_es_conforme(tmp_path):
    """Si esto pasara, la validación no estaría comprobando nada."""
    path = tmp_path / "normal.pdf"
    with pymupdf.open() as doc:
        add_pdf_page(doc, _images()[0], dpi=100, quality=85)
        doc.save(path)
    compliant, rules = _validate("2b", path)["normal.pdf"]
    assert not compliant
    assert "6.6.2.1-1" in rules  # faltan los metadatos XMP
