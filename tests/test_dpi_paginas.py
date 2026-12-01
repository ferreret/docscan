"""Tests de los DPI reales de cada página, del escáner o el fichero al PDF.

Antes se perdían al escanear, importar y rotar, o se guardaba siempre 300: un
A4 a 200 DPI salía un tercio más pequeño en el PDF por página.
"""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pymupdf
import pytest
from PIL import Image

from app.db.database import create_db_engine, create_tables, get_session_factory
from app.models.application import Application
from app.models.image_config import ImageConfig
from app.models.page import Page
from app.services.batch_service import BatchService
from app.services.image_lib import (
    ImageLib,
    known_dpi,
    source_dpi,
    tiff_dpis,
    write_image,
)
from app.services.import_service import ImportService, import_dpis
from app.services.scanner_service import (
    SaneScanner,
    ScanConfig,
    ScanIncompleteError,
    TwainScanner,
    WiaScanner,
)
from app.services.transfer_service import TransferConfig, TransferService
from app.ui.workbench.workbench_window import WorkbenchWindow, read_dpi
from app.workers.scan_worker import ScanWorker
from docscan_worker.worker_main import _persist_processed_image, _process_files

FORMATS = ["tiff", "png", "jpg", "bmp"]


def _image(height: int = 120, width: int = 90, channels: int = 3) -> np.ndarray:
    shape = (height, width) if channels == 1 else (height, width, channels)
    img = np.full(shape, 240, np.uint8)
    img[10:60, 5:50] = 60
    return img


def _dpi(path: str | Path) -> tuple[int, int] | None:
    """Los DPI fiables, redondeados: un PNG a 300 se lee como 299,9994."""
    dpi = known_dpi(path)
    return (round(dpi[0]), round(dpi[1])) if dpi else None


@pytest.fixture
def session_factory(tmp_path):
    engine = create_db_engine(tmp_path / "db" / "docscan.db")
    create_tables(engine)
    yield get_session_factory(engine)
    engine.dispose()


@pytest.fixture
def app_record(session_factory) -> Application:
    with session_factory() as session:
        app = Application(name="App", output_format="tiff")
        session.add(app)
        session.commit()
        session.refresh(app)
        session.expunge(app)
    return app


class TestWriteImage:
    @pytest.mark.parametrize("ext", FORMATS)
    @pytest.mark.parametrize("channels", [1, 3, 4])
    @pytest.mark.parametrize("dpi", [(200.0, 200.0), (204.0, 98.0)])
    def test_guarda_los_dpi_sin_cambiar_la_imagen(self, tmp_path, ext, channels, dpi):
        image = _image(channels=channels)
        plain, stamped = tmp_path / f"a.{ext}", tmp_path / f"b.{ext}"
        assert cv2.imwrite(str(plain), image)
        write_image(image, stamped, dpi)

        assert _dpi(stamped) == dpi
        assert np.array_equal(
            cv2.imread(str(stamped), cv2.IMREAD_UNCHANGED),
            cv2.imread(str(plain), cv2.IMREAD_UNCHANGED),
        )
        with Image.open(stamped) as img:
            img.verify()  # comprueba también el CRC de los bloques de un PNG

    @pytest.mark.parametrize("ext", FORMATS)
    def test_sin_dpi_guarda_lo_mismo_que_opencv(self, tmp_path, ext):
        plain, path = tmp_path / f"a.{ext}", tmp_path / f"b.{ext}"
        assert cv2.imwrite(str(plain), _image())
        write_image(_image(), path, None)
        assert path.read_bytes() == plain.read_bytes()

    @pytest.mark.parametrize("ext", ["tiff", "png"])
    def test_conserva_los_16_bits(self, tmp_path, ext):
        """``ImageLib.save`` los deja en 8 y estropea la imagen."""
        image = np.linspace(0, 65535, 80 * 60, dtype=np.uint16).reshape(80, 60)
        path = tmp_path / f"p.{ext}"
        write_image(image, path, (300.0, 300.0))
        got = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        assert got.dtype == np.uint16
        assert np.array_equal(got, image)
        assert _dpi(path) == (300, 300)


class TestLectura:
    def test_cada_pagina_de_un_tiff_tiene_los_suyos(self, tmp_path):
        path = tmp_path / "multi.tiff"
        frames = [Image.fromarray(_image(channels=1)) for _ in range(3)]
        encoded = []
        for frame, dpi in zip(frames, [(200, 200), None, (400, 400)], strict=True):
            buffer = io.BytesIO()
            frame.save(buffer, "TIFF", **({"dpi": dpi} if dpi else {}))
            encoded.append(Image.open(buffer))
        # Un TIFF cuya segunda página no tiene DPI: no hereda los de la primera
        with patch.object(Image, "open") as opened:
            opened.return_value.__enter__.return_value = _FakeTiff(
                [img.info.get("dpi") for img in encoded]
            )
            dpis = tiff_dpis(path)
        assert dpis == [(200.0, 200.0), None, (400.0, 400.0)]

    def test_un_tiff_real_con_dpi_distintos(self, tmp_path):
        path = tmp_path / "multi.tiff"
        with Image.new("L", (30, 40), 200) as first:
            second = Image.new("L", (30, 40), 100)
            second.encoderinfo = {"dpi": (400, 400)}
            first.save(path, save_all=True, append_images=[second], dpi=(200, 200))
        with Image.open(path) as img:
            img.seek(1)
            expected = round(float(img.info["dpi"][0]))
        assert [round(d[0]) for d in tiff_dpis(path)] == [200, expected]

    def test_importar(self, tmp_path):
        png = tmp_path / "p.png"
        ImageLib.save(_image(), png, dpi=200)
        sin = tmp_path / "sin.jpg"
        assert cv2.imwrite(str(sin), _image())
        assert [_round(d) for d in import_dpis(png, 1, 300)] == [(200, 200)]
        assert import_dpis(sin, 1, 300) == [None]
        # Las páginas de un PDF se generan a los DPI que se piden
        assert import_dpis("x.PDF", 3, 150) == [(150, 150)] * 3
        assert import_dpis(tmp_path / "no_existe.tiff", 2, 300) == [None, None]

    def test_si_las_paginas_no_cuadran_no_se_adivina(self, tmp_path):
        path = tmp_path / "p.tiff"
        ImageLib.save(_image(), path, dpi=200)
        assert import_dpis(path, 2, 300) == [None, None]

    @pytest.mark.parametrize("dpi", [1, 49, 72, 96])
    def test_el_visor_no_ensena_los_que_no_son_fiables(self, tmp_path, dpi):
        path = tmp_path / "p.png"
        ImageLib.save(_image(), path, dpi=dpi)
        assert read_dpi(path) is None
        ImageLib.save(_image(), path, dpi=240)
        assert read_dpi(path) == 240


def _round(dpi: tuple[float, float] | None) -> tuple[int, int] | None:
    return (round(dpi[0]), round(dpi[1])) if dpi else None


class _FakeTiff:
    """TIFF de Pillow que, como el de verdad, conserva ``info`` al cambiar de página."""

    def __init__(self, dpis: list) -> None:
        self._dpis, self.n_frames, self.info = dpis, len(dpis), {}
        self.seek(0)

    def seek(self, frame: int) -> None:
        if self._dpis[frame]:
            self.info["dpi"] = self._dpis[frame]


class TestAddPages:
    def _add(self, session_factory, app_record, tmp_path, images, **kw) -> list[str]:
        with session_factory() as session:
            service = BatchService(session, tmp_path / "images")
            batch = service.create_batch(app_record.id)
            pages = service.add_pages(batch.id, images, **kw)
            session.commit()
            return [page.image_path for page in pages]

    @pytest.mark.parametrize("ext", FORMATS)
    @pytest.mark.parametrize("config", [False, True])
    def test_cada_pagina_guarda_los_suyos(
        self, session_factory, app_record, tmp_path, ext, config
    ):
        kw = {"image_config": ImageConfig(format=ext)} if config else {}
        paths = self._add(
            session_factory,
            app_record,
            tmp_path,
            [_image(), _image(), _image()],
            output_format=ext,
            dpis=[(200.0, 200.0), (600.0, 600.0), None],
            **kw,
        )
        # Sin saber los DPI, todo sigue como antes
        unknown = (300, 300) if config else None
        assert [_dpi(p) for p in paths] == [(200, 200), (600, 600), unknown]

    def test_sin_dpis_no_cambia_nada(self, session_factory, app_record, tmp_path):
        (path,) = self._add(session_factory, app_record, tmp_path, [_image()])
        assert _dpi(path) is None

    def test_si_no_cuadran_no_se_guarda_nada(
        self, session_factory, app_record, tmp_path
    ):
        with pytest.raises(ValueError, match="2 imágenes y 1 DPI"):
            self._add(
                session_factory,
                app_record,
                tmp_path,
                [_image(), _image()],
                dpis=[(200.0, 200.0)],
            )
        assert not (tmp_path / "images").exists()
        with session_factory() as session:
            assert session.query(Page).count() == 0


def _fake_scanimage(monkeypatch, page_dpis: list, returncode: int = 0) -> None:
    """``scanimage --batch`` falso: un PNG por página, con sus DPI o sin ellos."""

    class _Proc:
        def __init__(self, cmd, stdout=None, stderr=None):
            out = next(a for a in cmd if a.startswith("--batch="))
            for i, dpi in enumerate(page_dpis, start=1):
                path = Path(out.removeprefix("--batch=") % i)
                ImageLib.save(_image(), path, dpi=dpi)
            self.returncode = returncode
            stderr.write(b"scanimage: sane_start: Document feeder jammed")

        def poll(self):
            return self.returncode

    monkeypatch.setattr(subprocess, "Popen", _Proc)
    monkeypatch.setattr(SaneScanner, "_device_limits", lambda self, source: {})


def _bmp(dpi: tuple[int, int] | None) -> bytes:
    if dpi is None:  # Pillow escribiría 96; OpenCV deja el dato a 0
        return cv2.imencode(".bmp", _image())[1].tobytes()
    buffer = io.BytesIO()
    Image.fromarray(_image()).save(buffer, "BMP", dpi=dpi)
    return buffer.getvalue()


class TestEscaner:
    def test_sane_usa_los_del_escaner_y_no_los_pedidos(self, monkeypatch):
        """El escáner puede redondear los pedidos: ``scanimage`` anota los reales."""
        _fake_scanimage(monkeypatch, [288, 288])
        scanner = SaneScanner()
        seen = []
        config = ScanConfig(source_type="adf", extra_options={"resolution": 287.6})
        images = scanner.acquire(
            "dev", config, on_page=lambda img: seen.append(scanner.page_dpis[-1])
        )
        assert len(images) == 2
        assert [_round(d) for d in scanner.page_dpis] == [(288, 288)] * 2
        assert [_round(d) for d in seen] == [(288, 288)] * 2  # ya al entregarlas

    @pytest.mark.parametrize(
        ("extra", "expected"),
        [
            ({}, (150, 150)),
            ({"resolution": "240"}, (240, 240)),
            ({"resolution": "?"}, None),
        ],
    )
    def test_sane_sin_el_dato_usa_los_pedidos(self, monkeypatch, extra, expected):
        _fake_scanimage(monkeypatch, [None])
        scanner = SaneScanner()
        config = ScanConfig(resolution=150, source_type="adf", extra_options=extra)
        scanner.acquire("dev", config)
        assert [_round(d) for d in scanner.page_dpis] == [expected]

    def test_un_escaneo_no_hereda_los_del_anterior(self, monkeypatch):
        scanner = SaneScanner()
        for dpi in (600, 200):
            _fake_scanimage(monkeypatch, [dpi])
            scanner.acquire("dev", ScanConfig(source_type="adf"))
            assert [_round(d) for d in scanner.page_dpis] == [(dpi, dpi)]

    @pytest.mark.parametrize("dpi", [(240, 240), None])
    def test_twain_los_lee_de_la_imagen(self, monkeypatch, dpi):
        """Simulado: los elegidos en el diálogo del driver no están en la config."""

        class _Source:
            def set_capability(self, *args):
                pass

            def close(self):
                pass

            def acquire_natively(self, after, show_ui, modal):
                for more in (1, 0):
                    after(
                        SimpleNamespace(
                            save=lambda path: Path(path).write_bytes(_bmp(dpi)),
                            close=lambda: None,
                        ),
                        more,
                    )

        twain = MagicMock()
        twain.SourceManager.return_value.open_source.return_value = _Source()
        monkeypatch.setitem(sys.modules, "twain", twain)
        monkeypatch.setattr(TwainScanner, "_create_hwnd", staticmethod(lambda: 0))
        monkeypatch.setattr(TwainScanner, "_save_driver_caps", lambda self, src: None)

        scanner = TwainScanner()
        images = scanner.acquire("dev", ScanConfig(show_ui=True, resolution=300))
        assert len(images) == 2
        assert [_round(d) for d in scanner.page_dpis] == [dpi, dpi]

    @pytest.mark.parametrize("show_ui", [True, False])
    @pytest.mark.parametrize("dpi", [(240, 240), None])
    def test_wia_los_lee_de_la_imagen(self, monkeypatch, show_ui, dpi):
        """Simulado: con y sin el diálogo de Windows."""
        result = MagicMock()
        result.FileData.BinaryData = _bmp(dpi)
        item = MagicMock(Properties=[])
        item.Transfer.return_value = result
        info = MagicMock()
        info.Properties.return_value.Value = "dev"
        info.Connect.return_value.Items.return_value = item
        wia = MagicMock()
        wia.DeviceInfos.Count = 1
        wia.DeviceInfos.Item.return_value = info
        wia.ShowAcquireImage.return_value = result
        client = ModuleType("win32com.client")
        client.Dispatch = lambda name: wia
        package = ModuleType("win32com")
        package.client = client
        monkeypatch.setitem(sys.modules, "win32com", package)
        monkeypatch.setitem(sys.modules, "win32com.client", client)

        scanner = WiaScanner()
        assert len(scanner.acquire("dev", ScanConfig(show_ui=show_ui))) == 1
        assert [_round(d) for d in scanner.page_dpis] == [dpi]


class TestScanWorker:
    def _run(self, worker: ScanWorker) -> list[tuple[str, tuple[int, int] | None]]:
        """Ejecuta el worker en este hilo: (ruta de origen, DPI) por página."""
        got = []
        worker.page_acquired.connect(
            lambda index, image, source, dpi: got.append((source, _round(dpi)))
        )
        worker.run()
        return got

    def test_importar_varios_ficheros(self, qtbot, tmp_path):
        paths = [tmp_path / "a.png", tmp_path / "b.jpg", tmp_path / "c.pdf"]
        ImageLib.save(_image(), paths[0], dpi=200)
        assert cv2.imwrite(str(paths[1]), _image())
        ImageLib.merge_to_pdf([_image(), _image()], paths[2])
        worker = ScanWorker("import_files", paths, import_service=ImportService())
        assert self._run(worker) == [
            (str(paths[0]), (200, 200)),
            (str(paths[1]), None),
            (str(paths[2]), (300, 300)),
            (str(paths[2]), (300, 300)),
        ]

    @pytest.mark.parametrize("mode", ["import_file", "import_pdf"])
    def test_importar_un_fichero(self, qtbot, tmp_path, mode):
        path = tmp_path / ("a.pdf" if mode == "import_pdf" else "a.tiff")
        if mode == "import_pdf":
            ImageLib.merge_to_pdf([_image()], path)
        else:
            ImageLib.save(_image(), path, dpi=400)
        worker = ScanWorker(mode, str(path), import_service=ImportService(), dpi=150)
        expected = (150, 150) if mode == "import_pdf" else (400, 400)
        assert self._run(worker) == [(str(path), expected)]

    @pytest.mark.parametrize("jam", [False, True])
    def test_escanear_da_a_cada_pagina_los_suyos(self, qtbot, jam):
        """Dos páginas llegan al vuelo y la tercera, al final (o tras un atasco)."""
        dpis = [(200.0, 200.0), (300.0, 300.0), (600.0, 600.0)]

        class _Scanner:
            page_dpis: list = []

            def acquire(self, source, config, on_page=None, should_stop=None):
                self.page_dpis = []
                for dpi in dpis[:2]:
                    self.page_dpis.append(dpi)
                    on_page(_image())
                self.page_dpis.append(dpis[2])
                images = [_image()] * 3
                if jam:
                    raise ScanIncompleteError("atasco", images)
                return images

        worker = ScanWorker("scanner", "dev", scanner=_Scanner())
        assert self._run(worker) == [("", _round(dpi)) for dpi in dpis]

    def test_un_escaner_que_no_los_da_no_falla(self, qtbot):
        scanner = SimpleNamespace(page_dpis=(), acquire=lambda *a, **k: [_image()])
        assert self._run(ScanWorker("scanner", "dev", scanner=scanner)) == [("", None)]


class TestWorkbench:
    @pytest.fixture
    def window(self, qtbot, session_factory, app_record, tmp_path, monkeypatch):
        module = "app.ui.workbench.workbench_window"
        monkeypatch.setattr(f"{module}.APP_DATA_DIR", tmp_path)
        monkeypatch.setattr(f"{module}.APP_IMAGES_DIR", tmp_path / "images")
        window = WorkbenchWindow(app_id=app_record.id, session_factory=session_factory)
        qtbot.addWidget(window)
        # Parados: la ventana lo pregunta al cerrarse
        window._recognition_worker = MagicMock()
        window._recognition_worker.isRunning.return_value = False
        window._scan_worker = MagicMock(_mode="import_file")
        window._scan_worker.isRunning.return_value = False
        return window

    def _acquire(self, window, ext: str, dpi) -> Page:
        window._on_page_acquired(0, _image(), f"/origen/p.{ext}", dpi)
        return window._pages[-1]

    @pytest.mark.parametrize("ext", FORMATS)
    @pytest.mark.parametrize("dpi", [(204.0, 98.0), None])
    def test_adquirir_y_rotar(self, window, ext, dpi):
        """Al girar 90°, los DPI de cada eje se intercambian."""
        page = self._acquire(window, ext, dpi)
        before = cv2.imread(page.image_path, cv2.IMREAD_UNCHANGED)
        assert _dpi(page.image_path) == dpi

        window._current_page_index = 0
        window._on_rotate_90()
        after = cv2.imread(page.image_path, cv2.IMREAD_UNCHANGED)
        assert after.shape[:2] == before.shape[1::-1]
        assert _dpi(page.image_path) == (dpi and (98, 204))

        for _ in range(3):
            window._on_rotate_90()
        assert _dpi(page.image_path) == dpi

    @pytest.mark.parametrize("ext", FORMATS)
    @pytest.mark.parametrize("dpi", [(300.0, 300.0), (204.0, 98.0), None])
    @pytest.mark.parametrize("where", ["workbench", "worker"])
    def test_sustituir_la_imagen(self, window, ext, dpi, where):
        """Antes, sin DPI quedaba escrito 72, y un PNG a 300 pasaba a 299.

        En un BMP sin DPI, Pillow escribe 96, que tampoco es fiable.
        """
        page = self._acquire(window, ext, dpi)
        ctx = MagicMock(
            image_replaced=True,
            image=_image(),
            barcodes=[],
            fields={},
            ocr_text="",
        )
        for _ in range(2):
            if where == "worker":
                _persist_processed_image(page, ctx)
            else:
                self._persist(window, page, ctx)
        assert _dpi(page.image_path) == dpi
        assert source_dpi(page.image_path) == pytest.approx(dpi or (300, 300), abs=0.02)

    @staticmethod
    def _persist(window, page: Page, ctx: MagicMock) -> None:
        """Solo la parte de ``_persist_page_results`` que guarda la imagen."""
        with patch.object(
            window, "_get_blank_config", side_effect=StopIteration
        ) as reached:
            with pytest.raises(StopIteration):
                window._persist_page_results(page.page_index, ctx, page.id)
        assert reached.called


class TestHastaElPdf:
    """El worker desatendido importa, guarda la página y la transfiere."""

    @pytest.mark.parametrize("ext", ["tiff", "png", "jpg"])
    @pytest.mark.parametrize("output_format", ["tiff", "png", "jpg"])
    def test_un_a4_a_200_dpi_mide_lo_que_un_a4(
        self, tmp_path, session_factory, app_record, ext, output_format
    ):
        src = tmp_path / f"a4.{ext}"
        ImageLib.save(_image(2339, 1654), src, dpi=200)
        app_record.output_format = output_format
        app_record.auto_transfer = False
        _process_files(
            file_paths=[src],
            app_record=app_record,
            executor=MagicMock(),
            import_service=ImportService(),
            script_engine=MagicMock(),
            lifecycle_events={},
            session_factory=session_factory,
            images_dir=tmp_path / "images",
        )
        with session_factory() as session:
            (path,) = [page.image_path for page in session.query(Page)]
        assert _dpi(path) == (200, 200)

        out = tmp_path / "out"
        result = TransferService().transfer(
            [{"image_path": path, "page_index": 0, "fields": {}}],
            TransferConfig(
                destination=str(out),
                output_format="pdf",
                filename_pattern="doc",
                create_subdirs=False,
            ),
        )
        assert result.success, result.errors
        with pymupdf.open(out / "doc.pdf") as doc:
            rect = doc[0].rect
            assert (rect.width, rect.height) == pytest.approx((595.4, 842), abs=0.2)
            xref = doc[0].get_images(full=True)[0][0]
            assert doc.xref_get_key(xref, "Width")[1] == "1654"
