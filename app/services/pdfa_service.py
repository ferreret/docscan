"""Conformidad PDF/A (ISO 19005) de los PDF de salida.

PyMuPDF no genera PDF/A: el PDF se escribe como siempre y pikepdf lo prepara,
lo guarda y valida los bytes guardados. Paridad con FlexibarNET10: si el
resultado no es conforme, la transferencia falla a la vista; nunca se entrega
un PDF corriente en lugar del PDF/A prometido.

pikepdf solo aprueba lo que sabe comprobar: puede rechazar un PDF válido
(formularios, adjuntos…). No sustituye a veraPDF, el validador de referencia,
que valida las salidas en el CI (``tests/test_pdfa_verapdf.py``).
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Valores de ``pdf_conformance``, los mismos que en FlexibarNET10.
NO_CONFORMANCE = "None"
PDFA_LEVELS = {"PdfA1b": "1b", "PdfA2b": "2b"}
# Nivel de las Apps con el antiguo modo "pdfa", que no elegía ninguno.
LEGACY_PDFA_CONFORMANCE = "PdfA2b"

_MAX_REASONS = 3
_MAX_REASONS_LENGTH = 500


class PdfAConformanceError(Exception):
    """El PDF no se ha podido guardar como PDF/A conforme."""


def normalize_conformance(value: Any) -> str:
    """Devuelve el valor canónico de ``pdf_conformance``, sin mirar mayúsculas.

    Si falta, es ``"None"``. Uno desconocido se devuelve tal cual para que la
    transferencia lo rechace: tratarlo como ``"None"`` entregaría un PDF
    corriente en lugar del PDF/A pedido.
    """
    text = "" if value is None else str(value).strip()
    if not text:
        return NO_CONFORMANCE
    for known in (NO_CONFORMANCE, *PDFA_LEVELS):
        if text.lower() == known.lower():
            return known
    return text


def upgrade_pdf_mode(mode: str, conformance: Any) -> tuple[str, str]:
    """Traduce el antiguo modo ``"pdfa"`` a ``"pdf"`` con su conformidad.

    Returns:
        El modo y el valor de ``pdf_conformance`` que hay que usar.
    """
    conformance = normalize_conformance(conformance)
    if mode != "pdfa":
        return mode, conformance
    if conformance == NO_CONFORMANCE:
        conformance = LEGACY_PDFA_CONFORMANCE
    return "pdf", conformance


def conformance_label(conformance: str) -> str:
    """Nombre del nivel para mostrarlo (``"PDF/A-2b"``)."""
    return f"PDF/A-{PDFA_LEVELS[conformance]}"


def save_as_pdfa(src: Path, dst: Path, conformance: str, name: str) -> None:
    """Guarda ``src`` como PDF/A en ``dst`` y valida el fichero guardado.

    Args:
        src: PDF de entrada, que no se modifica.
        dst: PDF/A de salida. Solo se escribe si es conforme.
        conformance: Valor de ``pdf_conformance`` (una clave de
            ``PDFA_LEVELS``).
        name: Nombre final del fichero, para el log y los errores.

    Raises:
        PdfAConformanceError: Si falta pikepdf, ``src`` está protegido o
            dañado, o el resultado no es conforme.
    """
    label = conformance_label(conformance)
    try:
        import pikepdf
        from pikepdf import pdfa
    except ImportError as e:
        raise PdfAConformanceError(
            f"No se puede generar {label}: falta un componente de pikepdf [{e}]"
        ) from e

    with pikepdf.open(src) as pdf:
        _reject_protected(pdf, label, name)
        _reject_damaged(pdf, label, name)
        _drop_mupdf_banner(pdf, pikepdf)
        try:
            report = pdfa.save(pdf, dst, PDFA_LEVELS[conformance])
        except pdfa.PdfaError as e:
            raise PdfAConformanceError(
                f"El resultado no cumple {label} "
                f"[{_reasons(e.report, (src, dst), name)}]"
            ) from e

    removed = _removed_content(report.prepared)
    if removed:
        log.warning(
            "%s: para cumplir %s se ha quitado: %s", name, label, ", ".join(removed)
        )


def _reject_protected(pdf: Any, label: str, name: str) -> None:
    """Rechaza un PDF cifrado, aunque se abra sin contraseña.

    PDF/A no admite cifrado y pikepdf lo quita al convertir, con lo que se
    pierden las restricciones. Decisión de Nicolás (2026-12-01): no se quita
    la protección que puso otra persona.
    """
    if pdf.is_encrypted:
        raise PdfAConformanceError(
            f"No se puede convertir '{name}' a {label}: está protegido y PDF/A "
            "no admite cifrado. Quita la protección con la clave del "
            "propietario, usa otro nombre de fichero o, para ampliarlo sin "
            "PDF/A, deja «Conformidad PDF/A» en «Ninguna» en Configurador → "
            "Transferencia"
        )


def _reject_damaged(pdf: Any, label: str, name: str) -> None:
    """Rechaza el PDF si qpdf ha tenido que reparar algo al leerlo.

    Al convertirlo se escribe entero, y lo que no se puede leer desaparece: el
    resultado puede ser un PDF/A conforme sin algunas páginas o sin los
    marcadores. MuPDF no detecta todos estos daños.
    """
    len(pdf.objects)  # carga todos los objetos: si no, faltan avisos
    warnings = pdf.get_warnings()
    if not warnings:
        return
    log.debug("%s: avisos de qpdf: %s", name, warnings[:_MAX_REASONS])
    raise PdfAConformanceError(
        f"No se puede convertir '{name}' a {label}: el PDF está dañado y se "
        "podría perder parte de su contenido"
    )


def _drop_mupdf_banner(pdf: Any, pikepdf: Any) -> None:
    """Quita del catálogo el ``/Info`` con el sello de MuPDF.

    MuPDF lo añade a todos los PDF que crea, en un sitio que la norma no
    define, y pikepdf no aprueba claves que no conoce. Solo se quita si no
    contiene nada más que el sello.
    """
    info = pdf.Root.get("/Info")
    if (
        isinstance(info, pikepdf.Dictionary)
        and list(info.keys()) == ["/Producer"]
        and str(info["/Producer"]).startswith("MuPDF ")
    ):
        del pdf.Root["/Info"]


def _reasons(report: Any, temporaries: tuple[Path, ...] = (), name: str = "") -> str:
    """Primeros motivos distintos del rechazo, con longitud acotada.

    Donde pikepdf pone la ruta de un fichero provisional se pone ``name``.
    También la del suyo, ``.pikepdf.{nombre}.{token}``.
    """
    found = list(dict.fromkeys(f"{f.rule}: {f.message}" for f in report.findings))
    text = "; ".join(found[:_MAX_REASONS]) or report.verdict
    for path in temporaries:
        pattern = (
            rf"({re.escape(str(path.parent) + os.sep)})?"
            rf"(\.pikepdf\.)?{re.escape(path.name)}(\.[0-9a-f]+)?"
        )
        text = re.sub(pattern, lambda _: name, text)
    if len(found) > _MAX_REASONS:
        text += f"; y {len(found) - _MAX_REASONS} más"
    if len(text) > _MAX_REASONS_LENGTH:
        text = text[:_MAX_REASONS_LENGTH] + "…"
    return text


def _removed_content(prepared: Any) -> list[str]:
    """Contenido del documento que se ha quitado para cumplir la norma."""
    removed = []
    if prepared.annotations_removed:
        total = sum(prepared.annotations_removed.values())
        removed.append(f"anotaciones ocultas ({total})")
    if prepared.document_javascript_removed:
        removed.append("JavaScript del documento")
    if prepared.alternate_presentations_removed:
        removed.append("presentaciones alternativas")
    if prepared.xmp_dropped:
        removed.append(
            "metadatos XMP no admitidos (" + ", ".join(prepared.xmp_dropped[:5]) + ")"
        )
    if prepared.xmp_unreadable:
        removed.append("metadatos XMP que no se podían leer")
    return removed
