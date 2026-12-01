"""Punto de entrada de DocScan Studio.

Modos de ejecución:
    python main.py                          # Launcher (UI)
    python main.py "App Name"               # Abre workbench directamente
    python main.py --direct-mode "App Name" # Headless: escanea y transfiere
    python main.py --check-ocr informe.txt  # Comprueba el OCR y termina
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from config.settings import get_settings, APP_IMAGES_DIR
from app.utils.crash_logging import install_exception_hooks, log_startup
from app.db.database import create_db_engine, run_migrations, get_session_factory

# Importar todos los modelos para que SQLAlchemy registre las relaciones
from app.models.application import Application  # noqa: F401
from app.models.batch import Batch  # noqa: F401
from app.models.page import Page  # noqa: F401
from app.models.barcode import Barcode  # noqa: F401
from app.models.template import Template  # noqa: F401
from app.models.operation_history import OperationHistory  # noqa: F401

# Nombre del .desktop (sin extensión): app_id de las ventanas en Wayland
DESKTOP_FILE_NAME = "docscan"


def setup_logging(settings) -> None:
    """Configura el logging según settings."""
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    install_exception_hooks()
    log_startup("DocScan Studio")


def _parse_args() -> argparse.Namespace:
    """Parsea argumentos de línea de comandos."""
    parser = argparse.ArgumentParser(
        description="DocScan Studio",
        # Permitir args desconocidos para Qt
    )
    parser.add_argument(
        "app_name",
        nargs="?",
        default=None,
        help="Nombre de la aplicación a abrir directamente",
    )
    parser.add_argument(
        "--direct-mode",
        action="store_true",
        help="Modo directo: escanea y transfiere sin interfaz (LCH-09)",
    )
    parser.add_argument(
        "--check-ocr",
        type=Path,
        metavar="INFORME",
        help="Lee un texto de prueba con el OCR principal, escribe el resultado "
        "en INFORME y termina (0 si lo ha leído bien, 1 si no)",
    )
    # Parsear solo args conocidos; el resto va a Qt
    args, _qt_args = parser.parse_known_args()
    return args


def _run_direct_mode(app_name: str, session_factory) -> int:
    """Ejecuta modo directo: escanea, procesa pipeline y transfiere.

    Sin interfaz gráfica. Usa el escáner configurado para adquirir
    imágenes, ejecuta el pipeline completo y transfiere.
    """
    from app.services.script_engine import create_script_engine

    settings = get_settings()
    script_engine = create_script_engine(settings)
    try:
        return _direct_mode(app_name, session_factory, script_engine, settings)
    finally:
        script_engine.shutdown()


def _direct_mode(app_name: str, session_factory, script_engine, settings) -> int:
    """Cuerpo del modo directo con el ScriptEngine ya creado."""
    log = logging.getLogger(__name__)

    from app.db.repositories.application_repo import ApplicationRepository
    from app.pipeline.executor import PipelineExecutor
    from app.pipeline.serializer import deserialize
    from app.pipeline.steps import ScriptStep
    from app.services.batch_service import BatchService
    from app.services.image_pipeline import ImagePipelineService
    from app.services.transfer_service import TransferService, parse_transfer_config
    from app.workers.recognition_worker import (
        AppContext,
        BatchContext,
        PageContext,
    )
    from app.pipeline.page_context import persist_separator, separator_state

    # Cargar aplicación
    with session_factory() as session:
        repo = ApplicationRepository(session)
        app_record = repo.get_by_name(app_name)
        if app_record is None:
            log.error("Aplicación no encontrada: '%s'", app_name)
            return 1
        if not app_record.active:
            log.error("Aplicación '%s' está desactivada", app_name)
            return 1
        session.expunge(app_record)

    log.info("Modo directo: app='%s'", app_record.name)

    # Construir servicios
    steps = deserialize(app_record.pipeline_json)
    for step in steps:
        if isinstance(step, ScriptStep) and step.script:
            try:
                script_engine.compile_step(step)
            except Exception as exc:
                log.error("Error compilando script '%s': %s", step.label, exc)

    from app.services.barcode_service import BarcodeService
    from app.services.ocr_service import OcrService

    executor = PipelineExecutor(
        steps=steps,
        image_service=ImagePipelineService(),
        script_engine=script_engine,
        barcode_service=BarcodeService(),
        ocr_service=OcrService(),
        max_repeats=settings.pipeline.max_step_repeats,
    )
    images_dir = APP_IMAGES_DIR
    images_dir.mkdir(parents=True, exist_ok=True)

    # Escanear usando el backend configurado
    try:
        from app.services.scanner_service import create_scanner

        scanner = create_scanner(app_record.scanner_backend)
        log.info("Escaneando con backend '%s'...", app_record.scanner_backend)
        images = scanner.scan()
    except Exception as exc:
        log.error("Error al escanear: %s", exc)
        return 1

    if not images:
        log.warning("No se obtuvieron imágenes del escáner")
        return 1

    # Crear lote, procesar y transferir
    with session_factory() as session:
        batch_svc = BatchService(session, images_dir)
        batch = batch_svc.create_batch(application_id=app_record.id)
        pages_db = batch_svc.add_pages(
            batch.id,
            images,
            app_record.output_format,
        )
        batch_svc.transition_state(batch.id, "read")
        session.commit()

        app_ctx = AppContext.from_application(app_record)
        batch_ctx = BatchContext(id=batch.id, state="read")

        t_start = time.monotonic()
        for page_db, image in zip(pages_db, images):
            page_ctx = PageContext(
                page_index=page_db.page_index,
                image=image,
                **separator_state(page_db),
            )
            try:
                executor.execute(page=page_ctx, batch=batch_ctx, app=app_ctx)
            except Exception as exc:
                log.error("Error pipeline página %d: %s", page_db.page_index, exc)

            page_db.ocr_text = page_ctx.ocr_text
            page_db.index_fields_json = json.dumps(page_ctx.fields)
            page_db.needs_review = page_ctx.flags.needs_review
            persist_separator(page_ctx, page_db)
            page_db.processing_errors_json = json.dumps(
                page_ctx.flags.processing_errors,
            )

        batch_svc.transition_state(batch.id, "ready_to_export")
        session.commit()

        duration = time.monotonic() - t_start
        log.info(
            "Pipeline completado: %d páginas en %.1fs",
            len(pages_db),
            duration,
        )

        # Transferir
        config = parse_transfer_config(app_record.transfer_json)
        if config.destination:
            from app.services.transfer_flow import (
                compile_transfer_scripts,
                execute_transfer,
                transfer_page_dict,
            )

            compile_transfer_scripts(script_engine, config)
            pages_data = [transfer_page_dict(p) for p in pages_db if not p.is_excluded]
            result = execute_transfer(
                transfer_service=TransferService(),
                config=config,
                pages=pages_data,
                batch_fields=batch_svc.get_fields(batch.id),
                batch_id=batch.id,
                contexts={"app": app_ctx, "batch": batch_ctx},
                name_engine=script_engine,
            )
            if result.success:
                batch_svc.transition_state(batch.id, "exported")
                log.info("Transferido: %s", result.output_path)
            else:
                batch_svc.transition_state(batch.id, "error_export")
                log.error("Error de transferencia: %s", result.errors)
            session.commit()
        else:
            log.warning("Sin destino de transferencia configurado")

    return 0


def _run_init_global(session_factory) -> None:
    """Busca y ejecuta init_global en las aplicaciones configuradas."""
    _log = logging.getLogger(__name__)
    from app.db.repositories.application_repo import ApplicationRepository
    from app.services.event_config import active_event_sources
    from app.services.script_engine import create_script_engine

    with session_factory() as session:
        repo = ApplicationRepository(session)
        apps = repo.get_all()
        for app_record in apps:
            if not app_record.active:
                continue
            events = active_event_sources(app_record.events_json)
            source = events.get("init_global", "")
            if source and source.strip():
                engine = create_script_engine()
                try:
                    engine.compile_script("init_global", source, "init_global")
                    engine.run_event(
                        script_id="init_global",
                        entry_point="init_global",
                    )
                    _log.info(
                        "init_global ejecutado desde app '%s'",
                        app_record.name,
                    )
                except Exception as e:
                    _log.error("Error en init_global: %s", e)
                finally:
                    engine.shutdown()
                return  # Solo ejecutar una vez


def main() -> int:
    settings = get_settings()
    setup_logging(settings)
    log = logging.getLogger(__name__)

    args = _parse_args()

    # Antes de abrir la base de datos: el proceso de release lo ejecuta dentro
    # del paquete y no debe tocar los datos de nadie.
    if args.check_ocr is not None:
        from app.services.ocr_check import run_ocr_check

        return run_ocr_check(args.check_ocr)

    log.info("Iniciando %s", settings.app_name)

    # Base de datos: aplica migraciones alembic al arrancar (robusto a BD nueva,
    # versionada o legacy creada con create_all). Ver app/db/database.py.
    engine = create_db_engine()
    run_migrations(engine)
    session_factory = get_session_factory(engine)

    # ------------------------------------------------------------------
    # Modo directo (LCH-09): sin UI
    # ------------------------------------------------------------------
    if args.direct_mode:
        if not args.app_name:
            log.error("--direct-mode requiere nombre de aplicación")
            return 1
        return _run_direct_mode(args.app_name, session_factory)

    # ------------------------------------------------------------------
    # Modo UI (launcher o workbench directo)
    # ------------------------------------------------------------------

    # Windows: AppUserModelID propio para que la barra de tareas
    # muestre el icono de DocScan en vez del de Python
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "nicolasbarcelo.docscan.studio",
        )

    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QIcon

    # En Wayland el escritorio ignora setWindowIcon: busca el icono en el
    # .desktop cuyo nombre coincide con el app_id de la ventana. Sin esto el
    # app_id es el del intérprete y sale un icono genérico. «docscan» es el
    # docscan.desktop del AppImage (y el de tools/install_desktop_entry.py).
    # Antes de crear la aplicación: Qt registra el app_id en el portal al
    # construirla, y cambiarlo después falla («Connection already associated»).
    QApplication.setDesktopFileName(DESKTOP_FILE_NAME)
    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName(settings.app_name)

    from app.ui.fonts import register_fonts

    register_fonts()

    icon_path = Path(__file__).parent / "resources" / "icons" / "docscan.svg"
    if icon_path.exists():
        qt_app.setWindowIcon(QIcon(str(icon_path)))

    # H1: Liberar engine al salir
    qt_app.aboutToQuit.connect(lambda: engine.dispose())

    # Splash screen
    from app.ui.splash_screen import SplashScreen

    splash = SplashScreen()
    splash.show()
    qt_app.processEvents()

    # Cargar traducciones según preferencia de idioma
    splash.set_status("Cargando traducciones...")
    splash.set_progress(20)
    qt_app.processEvents()

    from app.i18n import get_language_preference, load_language

    load_language(get_language_preference(), qt_app)

    # Aplicar tema (restaura preferencias guardadas)
    splash.set_status("Aplicando tema...")
    splash.set_progress(40)
    qt_app.processEvents()

    from app.ui.theme_manager import ThemeManager

    theme_mgr = ThemeManager()
    theme_mgr.apply_theme(theme_mgr.current_theme)

    # Ejecutar init_global si alguna aplicación lo define
    splash.set_status("Inicializando scripts globales...")
    splash.set_progress(60)
    qt_app.processEvents()

    _run_init_global(session_factory)

    # Launcher
    splash.set_status("Cargando aplicaciones...")
    splash.set_progress(80)
    qt_app.processEvents()

    from app.ui.launcher.launcher_window import LauncherWindow

    launcher = LauncherWindow(session_factory=session_factory)

    # Auto-check de actualizaciones (en segundo plano, no bloquea)
    from app.workers.update_worker import UpdateCheckWorker

    _update_checker = UpdateCheckWorker(parent=launcher)
    _update_checker.update_available.connect(launcher.show_update_banner)

    splash.set_progress(100)
    qt_app.processEvents()

    _workbenches: list = []  # Mantener referencia para evitar GC

    def on_app_opened(app_id: int):
        from app.ui.workbench.workbench_window import WorkbenchWindow

        log.info("Abriendo workbench para app %d", app_id)
        try:
            workbench = WorkbenchWindow(app_id, session_factory)
            workbench.closed.connect(launcher.show)
            workbench.closed.connect(
                lambda w=workbench: (
                    _workbenches.remove(w) if w in _workbenches else None
                )
            )
            _workbenches.append(workbench)
            launcher.hide()
            workbench.show()
        except Exception as e:
            log.error("Error abriendo workbench: %s", e)
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.critical(
                launcher,
                "Error",
                f"No se pudo abrir la aplicación:\n{e}",
            )

    def on_app_configure(app_id: int):
        from app.db.repositories.application_repo import ApplicationRepository
        from app.ui.configurator.app_configurator import AppConfigurator

        with session_factory() as session:
            repo = ApplicationRepository(session)
            app = repo.get_by_id(app_id)
            if app is None:
                log.error("App %d no encontrada", app_id)
                return
            # Expunge para que sea independiente de la sesión
            session.expunge(app)

        dialog = AppConfigurator(app, session_factory, parent=launcher)
        dialog.exec()
        launcher._load_apps()  # Refrescar la lista

    _batch_managers: list = []  # Mantener referencia para evitar GC

    def on_open_batch(app_id: int, batch_id: int):
        from app.ui.workbench.workbench_window import WorkbenchWindow

        log.info("Abriendo lote %d de app %d", batch_id, app_id)
        try:
            workbench = WorkbenchWindow(
                app_id,
                session_factory,
                batch_id=batch_id,
            )
            workbench.closed.connect(launcher.show)
            workbench.closed.connect(
                lambda w=workbench: (
                    _workbenches.remove(w) if w in _workbenches else None
                )
            )
            _workbenches.append(workbench)
            launcher.hide()
            workbench.show()
        except Exception as e:
            log.error("Error abriendo lote: %s", e)
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.critical(
                launcher,
                "Error",
                f"No se pudo abrir el lote:\n{e}",
            )

    def on_batch_manager():
        from app.ui.batch_manager.batch_manager_window import BatchManagerWindow

        log.info("Abriendo gestor de lotes")
        bm = BatchManagerWindow(session_factory)
        bm.closed.connect(lambda: log.info("Gestor de lotes cerrado"))
        bm.closed.connect(
            lambda b=bm: _batch_managers.remove(b) if b in _batch_managers else None
        )
        bm.open_batch_requested.connect(on_open_batch)
        _batch_managers.append(bm)
        bm.show()

    launcher.app_opened.connect(on_app_opened)
    launcher.app_configure.connect(on_app_configure)
    launcher.batch_manager_requested.connect(on_batch_manager)

    # Lanzar workbench directo si se pasa nombre de app (LCH-08)
    if args.app_name:
        from app.db.repositories.application_repo import ApplicationRepository

        with session_factory() as session:
            repo = ApplicationRepository(session)
            app_record = repo.get_by_name(args.app_name)
            if app_record is None:
                log.error("Aplicación no encontrada: '%s'", args.app_name)
                splash.finish(launcher)
                launcher.show()
            else:
                splash.close()
                on_app_opened(app_record.id)
    else:
        splash.finish(launcher)
        launcher.show()

    # Lanzar comprobación de actualizaciones tras mostrar la UI
    _update_checker.start()

    return qt_app.exec()


if __name__ == "__main__":
    sys.exit(main())
