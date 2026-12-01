"""Tests de la carpeta de destino de la transferencia.

El destino tiene que ser una ruta absoluta o empezar por ``~`` (la carpeta
personal). Con una ruta relativa, la salida depende de la carpeta desde la
que se arranca DocScan, y la transferencia devolvía ``success=True``. Le
pasaba a ``Path("~/salida")``, que acababa en una carpeta llamada ``~``, y en
Linux le pasa a las rutas de Windows.

Todos los tests usan un HOME y un directorio de trabajo temporales.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from app.models.application import Application
from app.pipeline.page_context import AppContext, BatchContext
from app.services import transfer_service
from app.services.output_journal import OutputJournal
from app.services.script_engine import ScriptEngine
from app.services.transfer_flow import execute_transfer
from app.services.transfer_service import TransferConfig, TransferService

# Usuario que no existe: ``~usuario`` no se puede resolver.
SIN_HOME = "~usuario-que-no-existe-docscan/salida"

# Dependen de la carpeta desde la que se arranca DocScan.
RELATIVAS = [
    "salida",
    "salida/",
    "./salida",
    "../salida",
    "./~/salida",
    "a/~/b",
    "$HOME/salida",
    "%USERPROFILE%/salida",
    " /salida",
]
if os.name != "nt":
    # Rutas de Windows (p. ej. en una App importada): en Linux son relativas.
    RELATIVAS += ["W:\\", "C:\\Salida\\docs", "\\\\servidor\\compartido"]

MODOS = [
    ("folder", "doc.png"),
    ("pdf", "doc.pdf"),
    ("pdfa", "doc.pdf"),
    ("tiff", "doc.tif"),
    ("csv", "doc.csv"),
]


@pytest.fixture
def entorno(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """HOME y directorio de trabajo temporales, vacíos y separados."""
    # resolve(): la transferencia devuelve la ruta real si hay enlaces.
    home = tmp_path.resolve() / "home"
    cwd = tmp_path.resolve() / "cwd"
    home.mkdir()
    cwd.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))  # Windows
    monkeypatch.chdir(cwd)
    return SimpleNamespace(home=home, cwd=cwd)


@pytest.fixture
def paginas(tmp_path: Path) -> list[dict]:
    """Una página con imagen, fuera del HOME y del directorio de trabajo."""
    path = tmp_path / "origen" / "p0.png"
    path.parent.mkdir()
    cv2.imwrite(str(path), np.full((20, 20, 3), 255, np.uint8))
    return [{"image_path": str(path), "page_index": 0, "fields": {"nhc": "H0"}}]


def _config(destination: str, **kw) -> TransferConfig:
    return TransferConfig(
        destination=destination,
        filename_pattern="doc",
        create_subdirs=False,
        **kw,
    )


def _engine(source: str) -> ScriptEngine:
    engine = ScriptEngine()
    engine.compile_script("on_transfer_advanced", source)
    return engine


# ------------------------------------------------------------------
# TransferService: los tres caminos (carpeta, multipágina y CSV)
# ------------------------------------------------------------------


class TestModos:
    @pytest.mark.parametrize(("mode", "filename"), MODOS)
    def test_escribe_en_el_home(
        self,
        entorno: SimpleNamespace,
        paginas: list[dict],
        mode: str,
        filename: str,
    ) -> None:
        result = TransferService().transfer(
            paginas, _config("~/Documents/docscan/export/", mode=mode), batch_id=1
        )

        assert result.success is True, result.errors
        export = entorno.home / "Documents" / "docscan" / "export"
        assert [p.name for p in export.iterdir()] == [filename]
        assert Path(result.output_path).is_relative_to(export)
        # Nada en el directorio de trabajo: ni la carpeta «~» ni otra cosa.
        assert list(entorno.cwd.iterdir()) == []

    @pytest.mark.parametrize("mode", [mode for mode, _ in MODOS])
    @pytest.mark.parametrize("destination", [SIN_HOME, SIN_HOME.split("/")[0]])
    def test_sin_resolver_falla_sin_escribir(
        self,
        entorno: SimpleNamespace,
        paginas: list[dict],
        mode: str,
        destination: str,
    ) -> None:
        journal = OutputJournal()
        result = TransferService().transfer(
            paginas, _config(destination, mode=mode), batch_id=1, journal=journal
        )

        assert result.success is False
        assert result.files_transferred == 0
        assert len(result.errors) == 1
        assert destination in result.errors[0]
        assert "ruta absoluta" in result.errors[0]
        assert journal.is_empty
        assert list(entorno.cwd.iterdir()) == []
        assert list(entorno.home.iterdir()) == []

    @pytest.mark.parametrize("mode", [mode for mode, _ in MODOS])
    def test_home_relativo_falla_sin_escribir(
        self,
        entorno: SimpleNamespace,
        paginas: list[dict],
        monkeypatch: pytest.MonkeyPatch,
        mode: str,
    ) -> None:
        """Un HOME relativo volvería a escribir en el directorio de trabajo."""
        monkeypatch.setenv("HOME", "relativo")
        monkeypatch.setenv("USERPROFILE", "relativo")

        result = TransferService().transfer(
            paginas, _config("~/salida", mode=mode), batch_id=1
        )

        assert result.success is False
        assert list(entorno.cwd.iterdir()) == []

    @pytest.mark.parametrize("mode", [mode for mode, _ in MODOS])
    @pytest.mark.parametrize("destination", RELATIVAS)
    def test_relativa_falla_sin_escribir(
        self,
        entorno: SimpleNamespace,
        paginas: list[dict],
        mode: str,
        destination: str,
    ) -> None:
        antes = sorted(entorno.cwd.parent.rglob("*"))
        journal = OutputJournal()
        result = TransferService().transfer(
            paginas, _config(destination, mode=mode), batch_id=1, journal=journal
        )

        assert result.success is False
        assert result.files_transferred == 0
        assert len(result.errors) == 1
        assert f"'{destination}'" in result.errors[0]
        assert "Indica una ruta absoluta" in result.errors[0]
        assert journal.is_empty
        # También por encima del directorio de trabajo («../salida»).
        assert sorted(entorno.cwd.parent.rglob("*")) == antes

    @pytest.mark.parametrize("mode", [mode for mode, _ in MODOS])
    @pytest.mark.parametrize("destination", ["", "   "])
    def test_vacio_falla_sin_escribir(
        self,
        entorno: SimpleNamespace,
        paginas: list[dict],
        mode: str,
        destination: str,
    ) -> None:
        result = TransferService().transfer(
            paginas, _config(destination, mode=mode), batch_id=1
        )

        assert result.success is False
        assert result.errors == ["Falta la carpeta de destino de la transferencia"]
        assert list(entorno.cwd.iterdir()) == []

    @pytest.mark.parametrize(("mode", "filename"), MODOS)
    def test_absoluta_no_cambia(
        self,
        entorno: SimpleNamespace,
        paginas: list[dict],
        mode: str,
        filename: str,
    ) -> None:
        destination = f"{entorno.home}/salida/"
        assert transfer_service.resolve_destination(destination) == destination

        result = TransferService().transfer(
            paginas, _config(destination, mode=mode), batch_id=1
        )
        assert result.success is True, result.errors
        assert (entorno.home / "salida" / filename).is_file()


# ------------------------------------------------------------------
# Flujo compartido (Workbench, worker desatendido y --direct-mode)
# ------------------------------------------------------------------


class TestFlujo:
    def _execute(self, paginas: list[dict], config: TransferConfig, **kw):
        return execute_transfer(
            transfer_service=TransferService(),
            config=config,
            pages=paginas,
            batch_fields={},
            batch_id=7,
            **kw,
        )

    def test_el_script_avanzado_recibe_la_ruta_real(
        self, entorno: SimpleNamespace, paginas: list[dict]
    ) -> None:
        engine = _engine(
            "def on_transfer_advanced(app, batch, pages=None, result=None):\n"
            "    return Path(result.output_path).is_file()\n"
        )
        result = self._execute(
            paginas,
            _config("~/salida", mode="pdf"),
            script_engine=engine,
            contexts={"app": AppContext(id=1), "batch": BatchContext(id=7)},
        )

        assert result.success is True, result.errors
        assert result.output_path == str(entorno.home / "salida" / "doc.pdf")

    @pytest.mark.parametrize("standard_enabled", [True, False])
    @pytest.mark.parametrize("destination", [SIN_HOME, *RELATIVAS])
    def test_sin_resolver_no_ejecuta_el_script_avanzado(
        self,
        entorno: SimpleNamespace,
        paginas: list[dict],
        destination: str,
        standard_enabled: bool,
    ) -> None:
        """Tampoco si toda la salida la hace el script: usaría ese destino."""
        engine = _engine(
            "def on_transfer_advanced(app, batch, pages=None, result=None):\n"
            "    Path('ejecutado').mkdir()\n"
            "    return True\n"
        )
        result = self._execute(
            paginas,
            _config(destination, mode="pdf", standard_enabled=standard_enabled),
            script_engine=engine,
            contexts={"app": AppContext(id=1), "batch": BatchContext(id=7)},
        )

        assert result.success is False
        assert any("ruta absoluta" in e for e in result.errors)
        assert list(entorno.cwd.iterdir()) == []

    @pytest.mark.parametrize("destination", ["", "   ", None])
    def test_solo_script_sin_destino_sigue_funcionando(
        self, entorno: SimpleNamespace, paginas: list[dict], destination: str | None
    ) -> None:
        engine = _engine(
            "def on_transfer_advanced(app, batch, pages=None, result=None):\n"
            "    return True\n"
        )
        result = self._execute(
            paginas,
            TransferConfig(standard_enabled=False, destination=destination),
            script_engine=engine,
            contexts={"app": AppContext(id=1), "batch": BatchContext(id=7)},
        )
        assert result.success is True, result.errors

    def test_solo_script_escribe_en_el_home(
        self, entorno: SimpleNamespace, paginas: list[dict]
    ) -> None:
        """El script ve en ``app.transfer_config`` el destino ya resuelto."""
        transfer = {"standard_enabled": False, "destination": "~/salida/"}
        engine = _engine(
            "def on_transfer_advanced(app, batch, pages=None, result=None):\n"
            "    dest = Path(app.transfer_config['destination'])\n"
            "    dest.mkdir(parents=True)\n"
            "    (dest / 'doc.txt').write_text('ok')\n"
            "    return True\n"
        )
        app = Application(id=1, name="A", transfer_json=json.dumps(transfer))
        result = self._execute(
            paginas,
            TransferConfig(**transfer),
            script_engine=engine,
            contexts={
                "app": AppContext.from_application(app),
                "batch": BatchContext(id=7),
            },
        )

        assert result.success is True, result.errors
        assert (entorno.home / "salida" / "doc.txt").is_file()
        assert list(entorno.cwd.iterdir()) == []


# ------------------------------------------------------------------
# Contexto de los scripts
# ------------------------------------------------------------------


class TestContextoDeScripts:
    def _destination(self, destination: object) -> object:
        app = Application(
            id=1, name="A", transfer_json=json.dumps({"destination": destination})
        )
        return AppContext.from_application(app).transfer_config["destination"]

    def test_resuelve_la_tilde(self, entorno: SimpleNamespace) -> None:
        # Conserva la barra final: hay scripts que concatenan el nombre.
        assert self._destination("~/salida/") == f"{entorno.home}/salida/"

    @pytest.mark.parametrize(
        "destination", ["", "/abs/salida/", SIN_HOME, None, *RELATIVAS]
    )
    def test_el_resto_llega_tal_cual(
        self, entorno: SimpleNamespace, destination: object
    ) -> None:
        assert self._destination(destination) == destination
