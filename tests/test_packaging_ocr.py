"""Tests de que los paquetes llevan todo lo que necesita RapidOCR.

Regresión del 2026-12-01: con el ``.spec`` de Linux, el OCR principal fallaba
en el paquete por dos motivos seguidos. Faltaban ``config.yaml`` y los modelos
``.onnx`` y, una vez añadidos, los módulos de cada etapa, que RapidOCR importa
por el nombre que lee de ``config.yaml`` y PyInstaller no ve.
"""

from __future__ import annotations

import importlib.util
import pkgutil
import sys
import types
from pathlib import Path, PurePosixPath
from typing import Any

import pytest
import yaml

import main as main_mod
from app.services import ocr_check
from app.services.ocr_service import OcrResult, OcrService

ROOT = Path(__file__).resolve().parent.parent
SPECS = ["docscan-linux.spec", "docscan-windows.spec"]
PACKAGE = "rapidocr_onnxruntime"


def _package_dir(package: str) -> Path:
    """Carpeta instalada de ``package``."""
    spec = importlib.util.find_spec(package)
    return Path(spec.submodule_search_locations[0])


def _fake_hooks() -> types.ModuleType:
    """Sustituto mínimo de ``PyInstaller.utils.hooks``.

    El CI no instala PyInstaller. Solo admite las llamadas sin filtros que
    usan los ``.spec``: con cualquier otra, el test falla en vez de dar por
    buenos unos datos que no sabe calcular.
    """

    def collect_data_files(package: str) -> list[tuple[str, str]]:
        root = _package_dir(package)
        return [
            (str(path), str(path.parent.relative_to(root.parent)))
            for path in root.rglob("*")
            if path.is_file() and path.suffix not in {".py", ".pyc"}
        ]

    def collect_submodules(package: str) -> list[str]:
        root = _package_dir(package)
        modules = pkgutil.walk_packages([str(root)], f"{package}.")
        return [package, *(module.name for module in modules)]

    hooks = types.ModuleType("PyInstaller.utils.hooks")
    hooks.collect_data_files = collect_data_files
    hooks.collect_submodules = collect_submodules
    return hooks


@pytest.fixture(params=["pyinstaller", "sustituto"])
def hooks(request, monkeypatch) -> None:
    """Evalúa los ``.spec`` con PyInstaller, si está instalado, y sin él."""
    if request.param == "pyinstaller":
        pytest.importorskip("PyInstaller", reason="PyInstaller no está instalado")
    else:
        monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", _fake_hooks())


def _analysis_args(spec_name: str) -> dict[str, Any]:
    """Ejecuta un ``.spec`` sin compilar nada y devuelve lo que pasa a Analysis."""
    captured: dict[str, Any] = {}

    def analysis(scripts: list[str], **kwargs: Any) -> types.SimpleNamespace:
        captured.update(kwargs)
        return types.SimpleNamespace(
            pure=[], zipped_data=[], scripts=[], binaries=[], datas=[]
        )

    path = ROOT / "build" / spec_name
    namespace = {
        "SPECPATH": str(path.parent),
        "Analysis": analysis,
        "PYZ": lambda *args, **kwargs: None,
        "EXE": lambda *args, **kwargs: None,
        "COLLECT": lambda *args, **kwargs: None,
    }
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), namespace)
    return captured


def _rapidocr_stages() -> list[dict[str, Any]]:
    """Etapas de RapidOCR según el ``config.yaml`` que lee al arrancar."""
    config = yaml.safe_load(
        (_package_dir(PACKAGE) / "config.yaml").read_text(encoding="utf-8")
    )
    stages = [section for section in config.values() if "model_path" in section]
    assert len(stages) == 3, "detección, orientación y reconocimiento"
    return stages


@pytest.mark.parametrize("spec_name", SPECS)
class TestSpecs:
    def test_incluye_los_datos_de_rapidocr(self, hooks, spec_name) -> None:
        """Todos los ``.yaml`` y ``.onnx``, en la ruta donde los busca RapidOCR."""
        root = _package_dir(PACKAGE)
        expected = {
            path.relative_to(root.parent).as_posix()
            for pattern in ("*.yaml", "*.onnx")
            for path in root.rglob(pattern)
        }
        assert f"{PACKAGE}/config.yaml" in expected
        for stage in _rapidocr_stages():
            assert f"{PACKAGE}/{stage['model_path']}" in expected

        packaged = {
            str(PurePosixPath(dest.replace("\\", "/")) / Path(source).name)
            for source, dest in _analysis_args(spec_name)["datas"]
            if Path(source).is_file()
        }

        assert expected - packaged == set()

    def test_incluye_los_modulos_de_cada_etapa(self, hooks, spec_name) -> None:
        """Los que RapidOCR importa por nombre, invisibles para PyInstaller."""
        expected = {f"{PACKAGE}.{stage['module_name']}" for stage in _rapidocr_stages()}

        hidden = set(_analysis_args(spec_name)["hiddenimports"])

        assert expected - hidden == set()


class TestCheckOcr:
    def test_lee_el_texto_sin_abrir_la_base_de_datos(
        self, tmp_path, monkeypatch
    ) -> None:
        """``--check-ocr`` usa RapidOCR de verdad y no toca los datos."""

        def _no_db():
            raise AssertionError("--check-ocr no debe abrir la base de datos")

        report = tmp_path / "ocr.txt"
        monkeypatch.setattr(main_mod, "create_db_engine", _no_db)
        monkeypatch.setattr(main_mod, "setup_logging", lambda settings: None)
        monkeypatch.setattr("sys.argv", ["docscan", "--check-ocr", str(report)])

        assert main_mod.main() == 0
        assert report.read_text(encoding="utf-8").startswith("OK: ")

    def test_si_el_ocr_falla_devuelve_1_con_el_motivo(
        self, tmp_path, monkeypatch
    ) -> None:
        def _boom(self, image, **kwargs):
            raise FileExistsError("config.yaml does not exist!")

        report = tmp_path / "ocr.txt"
        monkeypatch.setattr(OcrService, "recognize", _boom)

        assert ocr_check.run_ocr_check(report) == 1
        text = report.read_text(encoding="utf-8")
        assert text.startswith("ERROR: ")
        assert "config.yaml does not exist!" in text

    @pytest.mark.parametrize("read", ["", "DocScan", "DocScan 1234"])
    def test_si_lee_otra_cosa_devuelve_1(self, tmp_path, monkeypatch, read) -> None:
        """Un OCR que carga pero no lee bien tampoco vale."""
        report = tmp_path / "ocr.txt"
        monkeypatch.setattr(
            OcrService, "recognize", lambda self, image, **kwargs: OcrResult(text=read)
        )

        assert ocr_check.run_ocr_check(report) == 1
        assert report.read_text(encoding="utf-8").startswith("ERROR: ")

    def test_si_no_puede_escribir_el_informe_devuelve_1(self, tmp_path) -> None:
        assert ocr_check.run_ocr_check(tmp_path / "no-existe" / "ocr.txt") == 1
