# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec para DocScan Studio — Windows.

Uso:
    pyinstaller build/docscan-windows.spec

Genera dist/docscan/ con el binario principal y dependencias.
"""

import sys
from importlib.metadata import distribution
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

ROOT = Path(SPECPATH).parent

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "resources"), "resources"),
        (str(ROOT / "alembic"), "alembic"),
        (str(ROOT / "alembic.ini"), "."),
        # OCR: config.yaml y modelos .onnx de RapidOCR
        *collect_data_files("rapidocr_onnxruntime"),
        # PDF/A: perfil sRGB, esquemas y reglas de pikepdf, y los esquemas
        # JSON con los que los comprueba
        *collect_data_files("pikepdf"),
        *collect_data_files("jsonschema_specifications"),
        # Licencias de pikepdf y de lo que incluye (las reglas de veraPDF son
        # CC BY 4.0 y piden atribución)
        *(
            (str(file.locate()), str(file.parent))
            for file in distribution("pikepdf").files
            if "licenses" in file.parts
        ),
    ],
    hiddenimports=[
        # PySide6
        "PySide6.QtSvg",
        "PySide6.QtSvgWidgets",
        # SQLAlchemy dialects
        "sqlalchemy.dialects.sqlite",
        # Alembic (migraciones al arrancar; DDL resuelto dinámicamente)
        "alembic",
        "alembic.runtime.migration",
        "alembic.ddl.sqlite",
        # Stdlib cargado dinámicamente por alembic/env.py (no visible al análisis
        # estático porque env.py se importa por ruta vía importlib)
        "logging.config",
        # Pipeline (importado dinámicamente)
        "app.pipeline.steps",
        "app.pipeline.context",
        "app.pipeline.executor",
        "app.pipeline.serializer",
        # Servicios
        "app.services.script_engine",
        "app.services.barcode_service",
        "app.services.image_pipeline",
        "app.services.ocr_service",
        "app.services.scanner_service",
        "app.services.update_service",
        "app.services.transfer_service",
        "app.services.batch_service",
        "app.services.import_service",
        "app.services.notification_service",
        "app.services.app_export_service",
        "app.services.image_lib",
        # OCR. RapidOCR importa sus etapas (detección, orientación y
        # reconocimiento) por el nombre que lee de config.yaml: el análisis
        # estático no las ve, ni tampoco pyclipper y shapely, que usan ellas.
        *collect_submodules("rapidocr_onnxruntime"),
        "pytesseract",
        # Barcode
        "pyzbar",
        "zxingcpp",
        # Image
        "cv2",
        "PIL",
        # PDF
        "fitz",
        # PDF/A (pikepdf solo lo importa al usarlo)
        *collect_submodules("pikepdf"),
        "jsonschema",
        "referencing",
        "fontTools",
        # Config
        "pydantic_settings",
        "platformdirs",
        # HTTP
        "httpx",
        "httpcore",
        "h11",
        "anyio",
        "sniffio",
        # Crypto
        "cryptography",
        # Automation
        "watchdog",
        "apscheduler",
        # Version comparison
        "packaging",
        "packaging.version",
        # Scanner Windows
        "pytwain",
        "win32api",
        "win32com",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Linux-only
        "sane",
        "python-sane",
        # Dev/test
        "pytest",
        "pytest_qt",
        # Unused AI
        "torch",
        "torchvision",
        "easyocr",
        # Heavy unused
        "matplotlib",
        "scipy",
        "pandas",
        "notebook",
        "IPython",
        "tkinter",
    ],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DocScan Studio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=str(ROOT / "resources" / "icons" / "docscan.ico"),
    # UAC: no requiere admin
    uac_admin=False,
    version_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="docscan",
)
