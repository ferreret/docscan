"""La transferencia rechaza las opciones con un valor desconocido.

Antes las trataba como otro valor sin avisar: con ``collision_policy: "skip"``
creaba copias, y con ``separator_page: "excluir"`` exportaba las hojas
separadoras.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from app.models.application import Application
from app.services.ai_mode_assistant import _APP_CONFIG_PROPERTIES
from app.services.image_lib import _TIFF_COMPRESSION
from app.services.script_engine import ScriptEngine
from app.services.transfer_flow import execute_transfer
from app.services.transfer_service import (
    TRANSFER_OPTIONS,
    TransferResult,
    TransferService,
    parse_transfer_config,
)
from app.ui.configurator.tabs.tab_transfer import TransferTab

UNKNOWN = "desconocido"

# Para cada opción, las configuraciones en las que la transferencia la usa.
USED = [
    ("grouping", {"mode": "pdf"}),
    ("grouping", {"mode": "tiff"}),
    *[
        (key, {"mode": mode})
        for key in ("separator_page", "name_mode", "collision_policy")
        for mode in ("folder", "pdf", "tiff")
    ],
    ("output_color_mode", {"mode": "folder", "output_format": "png"}),
    ("output_color_mode", {"mode": "pdf"}),
    ("output_color_mode", {"mode": "tiff"}),
    ("output_tiff_compression", {"mode": "folder", "output_format": "tiff"}),
    ("output_tiff_compression", {"mode": "folder", "output_format": "tif"}),
    ("output_tiff_compression", {"mode": "folder", "collision_policy": "merge"}),
    ("output_tiff_compression", {"mode": "tiff"}),
]

# Y las configuraciones en las que no influye: no deben hacerla fallar.
UNUSED = [
    ("grouping", {"mode": "folder"}),
    ("output_color_mode", {"mode": "folder"}),
    ("output_tiff_compression", {"mode": "folder"}),
    ("output_tiff_compression", {"mode": "folder", "output_format": "png"}),
    (
        "output_tiff_compression",
        {"mode": "folder", "output_format": "png", "collision_policy": "merge"},
    ),
    ("output_tiff_compression", {"mode": "pdf"}),
    *[(key, {"mode": "csv"}) for key in TRANSFER_OPTIONS],
]


def _pages(tmp_path: Path, suffix: str = ".tif") -> list[dict[str, Any]]:
    """Dos páginas de color; la primera es separadora."""
    pages = []
    for index in range(2):
        path = tmp_path / f"pagina_{index}{suffix}"
        pixels = np.full((20, 30, 3), (200, 90 * index, 40), dtype=np.uint8)
        Image.fromarray(pixels).save(path)
        pages.append(
            {
                "image_path": str(path),
                "page_index": index,
                "fields": {"ref": str(index)},
                "is_separator": index == 0,
                "separator_value": "A1" if index == 0 else "",
            }
        )
    return pages


def _transfer(
    tmp_path: Path, transfer: dict[str, Any], suffix: str = ".tif"
) -> tuple[TransferResult, Path]:
    dest = tmp_path / "salida"
    config = parse_transfer_config(
        json.dumps({"destination": str(dest), "create_subdirs": False, **transfer})
    )
    result = TransferService().transfer(_pages(tmp_path, suffix), config, batch_id=1)
    return result, dest


class TestOpcionDesconocida:
    @pytest.mark.parametrize(("key", "transfer"), USED)
    def test_si_se_usa_falla_sin_escribir_nada(self, tmp_path, key, transfer):
        result, dest = _transfer(tmp_path, {**transfer, key: UNKNOWN})
        assert not result.success
        assert result.files_transferred == 0
        assert not dest.exists()
        [error] = result.errors
        assert f"({key}): '{UNKNOWN}'" in error
        assert TRANSFER_OPTIONS[key].label in error
        assert "Configurador → Transferencia" in error

    @pytest.mark.parametrize(("key", "transfer"), UNUSED)
    def test_si_no_se_usa_se_transfiere(self, tmp_path, key, transfer):
        result, _ = _transfer(tmp_path, {**transfer, key: UNKNOWN})
        assert result.success, result.errors

    def test_la_compresion_no_influye_al_fusionar_si_las_paginas_no_son_tiff(
        self, tmp_path
    ):
        result, _ = _transfer(
            tmp_path,
            {"collision_policy": "merge", "output_tiff_compression": UNKNOWN},
            suffix=".png",
        )
        assert result.success, result.errors

    @pytest.mark.parametrize("value", ["Script", "SCRIPT", " script", 3, ["script"]])
    def test_el_valor_tiene_que_ser_exacto(self, tmp_path, value):
        result, dest = _transfer(tmp_path, {"name_mode": value})
        assert not result.success
        assert f"{value!r}" in result.errors[0]
        assert not dest.exists()

    def test_se_informa_de_todas_a_la_vez(self, tmp_path):
        result, _ = _transfer(
            tmp_path,
            {"mode": "tiff", "grouping": "x1", "collision_policy": "x2"},
        )
        [error] = result.errors
        assert "«Agrupación» (grouping): 'x1'" in error
        assert "«Si ya existe» (collision_policy): 'x2'" in error

    def test_no_toca_lo_que_ya_hay_en_el_destino(self, tmp_path):
        dest = tmp_path / "salida"
        dest.mkdir()
        previous = dest / "1_0000.tif"
        previous.write_bytes(b"anterior")
        result, _ = _transfer(tmp_path, {"collision_policy": "skip"})
        assert not result.success
        assert [p.name for p in dest.iterdir()] == [previous.name]
        assert previous.read_bytes() == b"anterior"

    @pytest.mark.parametrize("value", ["", None])
    @pytest.mark.parametrize(("key", "transfer"), USED)
    def test_vacio_o_nulo_se_transfiere_como_antes(
        self, tmp_path, key, transfer, value
    ):
        result, _ = _transfer(tmp_path, {**transfer, key: value})
        assert result.success, result.errors


class TestValoresValidos:
    @pytest.mark.parametrize(
        ("key", "value", "transfer"),
        [
            (key, value, transfer)
            for key, transfer in USED
            for value in TRANSFER_OPTIONS[key].values
        ],
    )
    def test_todos_se_transfieren(self, tmp_path, key, value, transfer):
        result, _ = _transfer(tmp_path, {**transfer, key: value})
        assert result.success, result.errors

    @pytest.mark.parametrize("key", TRANSFER_OPTIONS)
    def test_son_los_del_ai_mode(self, key):
        enum = _APP_CONFIG_PROPERTIES["transfer"]["properties"][key]["enum"]
        assert set(TRANSFER_OPTIONS[key].values) == set(enum) - {""}

    def test_la_compresion_es_la_de_image_lib(self):
        values = TRANSFER_OPTIONS["output_tiff_compression"].values
        assert set(values) == set(_TIFF_COMPRESSION)

    @pytest.mark.parametrize(
        ("key", "combo_name"),
        [
            ("grouping", "_grouping_combo"),
            ("separator_page", "_separator_page_combo"),
            ("name_mode", "_name_mode_combo"),
            ("collision_policy", "_collision_combo"),
            ("output_color_mode", "_out_color_combo"),
            ("output_tiff_compression", "_out_tiff_comp"),
        ],
    )
    def test_todo_lo_que_ofrece_el_configurador_vale(self, qtbot, key, combo_name):
        tab = TransferTab(Application(name="App", transfer_json="{}"))
        qtbot.addWidget(tab)
        combo = getattr(tab, combo_name)
        offered = {combo.itemData(i) for i in range(combo.count())}
        assert offered - {""} <= set(TRANSFER_OPTIONS[key].values)


class TestFlujoDeTransferencia:
    """El flujo común del Workbench, el worker y --direct-mode."""

    @staticmethod
    def _execute(tmp_path: Path, transfer: dict[str, Any]) -> tuple[Any, Path]:
        marker = tmp_path / "avanzado.txt"
        engine = ScriptEngine()
        engine.compile_script(
            "on_transfer_advanced",
            "def on_transfer_advanced(app, batch, pages, result):\n"
            f"    Path({str(marker)!r}).write_text('ejecutado')\n",
            "on_transfer_advanced",
        )
        config = parse_transfer_config(
            json.dumps({"destination": str(tmp_path / "salida"), **transfer})
        )
        result = execute_transfer(
            transfer_service=TransferService(),
            config=config,
            pages=_pages(tmp_path),
            batch_fields={},
            batch_id=1,
            script_engine=engine,
            contexts={"app": None, "batch": None},
        )
        return result, marker

    def test_si_se_rechaza_no_se_ejecuta_el_script_avanzado(self, tmp_path):
        result, marker = self._execute(tmp_path, {"collision_policy": "skip"})
        assert not result.success
        assert not marker.exists()

    def test_sin_transferencia_estandar_no_se_comprueba(self, tmp_path):
        """Esas opciones solo las usa la transferencia estándar."""
        result, marker = self._execute(
            tmp_path, {"standard_enabled": False, "collision_policy": "skip"}
        )
        assert result.success, result.errors
        assert marker.exists()


class TestSePuedeCorregirEnElConfigurador:
    @pytest.mark.parametrize(
        ("key", "combo_name", "transfer"),
        [
            ("output_color_mode", "_out_color_combo", {"mode": "pdf"}),
            (
                "output_tiff_compression",
                "_out_tiff_comp",
                {"mode": "folder", "collision_policy": "merge"},
            ),
            (
                "output_tiff_compression",
                "_out_tiff_comp",
                {"mode": "folder", "output_format": "tif"},
            ),
        ],
    )
    def test_el_error_explica_como_cambiar_una_opcion_que_no_se_ve(
        self, qtbot, tmp_path, key, combo_name, transfer
    ):
        transfer = {**transfer, key: UNKNOWN}
        result, _ = _transfer(tmp_path, transfer)
        assert "cambia el modo a «tiff»" in result.errors[0]

        app = Application(name="App", transfer_json=json.dumps(transfer))
        tab = TransferTab(app)
        qtbot.addWidget(tab)
        combo = getattr(tab, combo_name)
        hidden = combo.isHidden() or tab._output_group.isHidden()
        assert hidden

        # Los pasos que indica el error
        tab._mode_combo.setCurrentText("tiff")
        assert not combo.isHidden()
        assert not tab._output_group.isHidden()
        combo.setCurrentIndex(0)
        tab._mode_combo.setCurrentText(transfer["mode"])
        tab.apply_to(app)

        saved = json.loads(app.transfer_json)
        assert {k: saved[k] for k in transfer if k != key} == {
            k: v for k, v in transfer.items() if k != key
        }
        result, _ = _transfer(tmp_path, saved | {"destination": str(tmp_path / "s")})
        assert result.success, result.errors

    def test_si_la_opcion_se_ve_el_error_no_habla_de_cambiar_de_modo(self, tmp_path):
        result, _ = _transfer(
            tmp_path,
            {
                "mode": "folder",
                "output_format": "tiff",
                "output_tiff_compression": UNKNOWN,
                "collision_policy": UNKNOWN,
            },
        )
        assert "cambia el modo" not in result.errors[0]
