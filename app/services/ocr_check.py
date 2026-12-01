"""Comprobación de que el OCR principal funciona en este ejecutable.

RapidOCR carga sus modelos y sus etapas por los nombres que lee de su
``config.yaml``, así que PyInstaller no los ve: un paquete sin ellos arranca
con normalidad, pero el paso OCR falla en todas las páginas. El proceso de
release ejecuta ``--check-ocr`` dentro de cada paquete antes de crear el
instalador.
"""

from __future__ import annotations

import logging
import traceback
from pathlib import Path

import cv2
import numpy as np

from app.services.ocr_service import OcrService

log = logging.getLogger(__name__)

CHECK_TEXT = "DocScan 12345"


def _text_image(text: str) -> np.ndarray:
    """Dibuja ``text`` en negro sobre blanco, con margen."""
    font, scale, thickness = cv2.FONT_HERSHEY_SIMPLEX, 2.0, 3
    (width, height), _ = cv2.getTextSize(text, font, scale, thickness)
    image = np.full((height + 80, width + 80, 3), 255, dtype=np.uint8)
    cv2.putText(
        image,
        text,
        (40, height + 40),
        font,
        scale,
        (0, 0, 0),
        thickness,
        cv2.LINE_AA,
    )
    return image


def run_ocr_check(report_path: Path) -> int:
    """Lee un texto de prueba con RapidOCR y escribe el resultado.

    El resultado va a un fichero porque el ejecutable de Windows no tiene
    consola y, si no, el motivo de un fallo se perdería.

    Args:
        report_path: Fichero (UTF-8) donde se escribe el resultado.

    Returns:
        0 si el texto leído es el esperado; 1 en cualquier otro caso.
    """
    try:
        text = OcrService().recognize(_text_image(CHECK_TEXT), engine="rapidocr").text
    except Exception:
        ok = False
        report = f"ERROR: el OCR ha fallado\n{traceback.format_exc()}"
    else:
        ok = "".join(text.split()) == "".join(CHECK_TEXT.split())
        status = "OK" if ok else "ERROR"
        report = f"{status}: esperado {CHECK_TEXT!r}, leído {text!r}\n"

    log.log(logging.INFO if ok else logging.ERROR, "Comprobación del OCR: %s", report)
    try:
        report_path.write_text(report, encoding="utf-8")
    except OSError as exc:
        log.error("No se pudo escribir el resultado en %s: %s", report_path, exc)
        return 1
    return 0 if ok else 1
