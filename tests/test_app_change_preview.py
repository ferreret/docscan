"""Tests de la vista previa de las propuestas del AI Mode."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtWidgets import QLabel

from app.ui.launcher.app_change_preview import AppChangePreview


def _lines(qtbot: Any, tool_name: str, **tool_input: Any) -> list[str]:
    """Líneas de texto que ve el usuario en la tarjeta de la propuesta."""
    preview = AppChangePreview(tool_name, tool_input)
    qtbot.addWidget(preview)
    labels = preview.findChildren(QLabel)
    return [line for label in labels for line in label.text().splitlines()]


class TestTransferencia:
    @pytest.mark.parametrize(
        "tool_name",
        ["create_application", "update_application", "duplicate_application"],
    )
    def test_muestra_modo_y_destino(self, qtbot: Any, tool_name: str) -> None:
        lines = _lines(
            qtbot,
            tool_name,
            name="Code128 a PDF",
            transfer={
                "mode": "pdf",
                "destination": "~/Documents/docscan/export/",
                "grouping": "batch",
            },
        )
        assert "Transferencia: modo=pdf, destino=~/Documents/docscan/export/" in lines

    @pytest.mark.parametrize(
        ("transfer", "expected"),
        [
            ({"mode": "csv"}, "Transferencia: modo=csv"),
            ({"destination": "/salida"}, "Transferencia: destino=/salida"),
        ],
    )
    def test_solo_lo_que_incluye_la_propuesta(
        self, qtbot: Any, transfer: dict[str, Any], expected: str
    ) -> None:
        lines = _lines(qtbot, "update_application", app_name="A", transfer=transfer)
        assert expected in lines

    @pytest.mark.parametrize(
        "tool_input", [{}, {"transfer": {}}, {"transfer": {"pdf_dpi": 300}}]
    )
    def test_sin_modo_ni_destino_no_aparece(
        self, qtbot: Any, tool_input: dict[str, Any]
    ) -> None:
        lines = _lines(qtbot, "update_application", app_name="A", **tool_input)
        assert not any("Transferencia" in line for line in lines)

    def test_una_ruta_larga_no_ensancha_la_tarjeta(self, qtbot: Any) -> None:
        """Qt no parte las líneas en «\\»: los botones se salían del panel."""

        def preview(destination: str) -> AppChangePreview:
            widget = AppChangePreview(
                "create_application",
                {"name": "A", "transfer": {"destination": destination}},
            )
            qtbot.addWidget(widget)
            return widget

        larga = "C:\\" + "\\".join(["carpeta"] * 30)
        tarjeta = preview(larga)
        assert (
            tarjeta.minimumSizeHint().width()
            == preview("C:\\salida").minimumSizeHint().width()
        )
        assert any(larga in label.toolTip() for label in tarjeta.findChildren(QLabel))
