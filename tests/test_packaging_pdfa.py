"""Tests de que los paquetes llevan lo que necesita pikepdf para PDF/A.

pikepdf lee el perfil sRGB, las reglas y los esquemas de sus ficheros de datos,
que PyInstaller no incluye solo. Sin ellos, la aplicación arranca bien, pero
fallan todas las transferencias con PDF/A.
"""

from __future__ import annotations

import importlib.util
import pkgutil
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPECS = ["docscan-linux.spec", "docscan-windows.spec"]


def _package_dir(package: str) -> Path:
    """Carpeta instalada de ``package``."""
    spec = importlib.util.find_spec(package)
    return Path(spec.submodule_search_locations[0])


def _data_files(package: str) -> set[Path]:
    return {
        path
        for path in _package_dir(package).rglob("*")
        if path.is_file() and path.suffix in {".icc", ".json"}
    }


def _fake_hooks() -> types.ModuleType:
    """Sustituto de ``PyInstaller.utils.hooks``: el CI no instala PyInstaller."""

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


@pytest.mark.parametrize("spec_name", SPECS)
class TestSpecs:
    @pytest.mark.parametrize("package", ["pikepdf", "jsonschema_specifications"])
    def test_incluye_los_datos_en_su_sitio(self, hooks, spec_name, package) -> None:
        root = _package_dir(package)
        expected = {
            path.relative_to(root.parent).as_posix() for path in _data_files(package)
        }
        packaged = {
            (Path(dest.replace("\\", "/")) / Path(source).name).as_posix()
            for source, dest in _analysis_args(spec_name)["datas"]
        }
        assert expected
        assert expected <= packaged

    def test_incluye_el_perfil_y_las_reglas(self, hooks, spec_name) -> None:
        names = {Path(src).name for src, _ in _analysis_args(spec_name)["datas"]}
        assert {"sRGB.icc", "verapdf_rules.json"} <= names

    def test_incluye_las_licencias(self, hooks, spec_name) -> None:
        """Las reglas de veraPDF que usa pikepdf son CC BY 4.0."""
        names = {Path(src).name for src, _ in _analysis_args(spec_name)["datas"]}
        assert {
            "LICENSE.txt",
            "CC-BY-4.0-veraPDF.txt",
            "sRGB-icc-profile.txt",
        } <= names

    def test_incluye_los_modulos(self, hooks, spec_name) -> None:
        args = _analysis_args(spec_name)
        modules = set(args["hiddenimports"])
        assert {
            "pikepdf.pdfa",
            "pikepdf.pdfa._prepare",
            "pikepdf.pdfa._engine",
            "jsonschema",
            "referencing",
            "fontTools",
        } <= modules
        assert not modules & set(args["excludes"])
