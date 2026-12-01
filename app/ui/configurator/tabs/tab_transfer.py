"""Pestaña Transferencia del configurador."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.models.application import Application
from app.services.external_editor_service import detect_editor, edit_script
from app.services.pdfa_service import (
    NO_CONFORMANCE,
    PDFA_LEVELS,
    conformance_label,
    upgrade_pdf_mode,
)
from app.services.transfer_service import OUTPUT_FORMATS, normalize_output_format
from app.ui.widgets.code_editor import CodeEditor

_SENTINEL_ORIGINAL = "(original)"

# Plantilla del script de nombre de fichero (TransferConfig.file_name_script)
FILE_NAME_TEMPLATE = """def file_name(page, document, batch, app):
    # page: página (page_index, fields, barcodes, is_separator, separator_value)
    # document: documento de la página (index, separator_value, pages, fields)
    # batch.fields: campos del lote
    # Devuelve la subruta SIN extensión ("20261027/12345678"),
    # o None para usar el patrón.
    return None
"""


def _select_data(combo: QComboBox, value: Any) -> None:
    """Selecciona ``value`` y, si no está en la lista, lo añade.

    Así un valor desconocido se ve y no cambia al guardar: la transferencia
    puede rechazarlo, en lugar de usar el primero de la lista sin avisar. Lo
    que no es texto se muestra como en el JSON (``null``).
    """
    index = combo.findData(value) if isinstance(value, str) else -1
    if index < 0:
        combo.addItem(value if isinstance(value, str) else json.dumps(value), value)
        index = combo.count() - 1
    combo.setCurrentIndex(index)


def _set_number(spin: QSpinBox, value: int) -> None:
    """Muestra ``value`` y, si se sale del rango del control, lo amplía.

    Si se viera el límite en lugar del valor guardado, elegir ese límite no
    contaría como un cambio y no se podría guardar.
    """
    spin.setRange(min(spin.minimum(), value), max(spin.maximum(), value))
    spin.setValue(value)


def _split_fields(text: str) -> list[str]:
    """Convierte ``"ref, tipo"`` en ``["ref", "tipo"]``."""
    return [name.strip() for name in text.split(",") if name.strip()]


# Cómo se guarda un texto editado. Lo que no se edita se conserva tal cual:
# un campo del CSV puede llevar comas ("Apellidos, nombre").
_TEXT_PARSERS = {
    "destination": str.strip,
    "filename_pattern": str.strip,
    "csv_fields": _split_fields,
}


class _EditorWorker(QThread):
    """Edición bloqueante en VS Code (espera a que se cierre la pestaña)."""

    finished = Signal(object)  # str | None

    def __init__(self, code: str) -> None:
        super().__init__()
        self._code = code

    def run(self) -> None:
        self.finished.emit(edit_script(self._code, "file_name"))


class TransferTab(QWidget):
    """Configuración de transferencia de lotes."""

    def __init__(self, app: Application, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._setup_ui()
        self._load_from_app(app)

    def _setup_ui(self) -> None:
        # Con scroll, como la pestaña General: con el script de nombre la
        # pestaña no cabe y Qt aplastaba los controles unos sobre otros.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll)
        main_layout = QVBoxLayout(content)

        # ── Grupo: Configuración general ──
        general_group = QGroupBox(self.tr("Configuración general"))
        gen_form = QFormLayout(general_group)
        gen_form.setVerticalSpacing(8)
        gen_form.setContentsMargins(12, 12, 12, 12)

        self._enabled_check = QCheckBox(self.tr("Habilitar transferencia estándar"))
        self._enabled_check.setToolTip(
            self.tr(
                "Si está desmarcado, solo se ejecutará el evento\n"
                "on_transfer_advanced (si está definido).\n"
                "Útil cuando la transferencia se gestiona íntegramente por script."
            )
        )
        self._enabled_check.setChecked(True)
        self._enabled_check.toggled.connect(self._on_enabled_changed)
        gen_form.addRow("", self._enabled_check)

        self._mode_combo = QComboBox()
        for mode in ("folder", "pdf", "tiff", "csv"):
            self._mode_combo.addItem(mode, mode)
        self._mode_combo.setToolTip(
            self.tr(
                "folder = un fichero por página en la carpeta destino\n"
                "pdf = PDF multipágina (por lote o por documento),\n"
                "con conformidad PDF/A opcional\n"
                "tiff = TIFF multipágina (por lote o por documento)\n"
                "csv = exporta índices a fichero CSV"
            )
        )
        gen_form.addRow(self.tr("Modo:"), self._mode_combo)

        dest_row = QWidget()
        dest_layout = QHBoxLayout(dest_row)
        dest_layout.setContentsMargins(0, 0, 0, 0)
        dest_layout.setSpacing(4)
        self._dest_edit = QLineEdit()
        self._dest_edit.setPlaceholderText("/ruta/destino/transferencia")
        self._dest_edit.setToolTip(
            self.tr("Carpeta donde se depositan los archivos transferidos")
        )
        dest_layout.addWidget(self._dest_edit)
        btn_browse = QPushButton(self.tr("Examinar…"))
        btn_browse.setFixedWidth(90)
        btn_browse.setToolTip(self.tr("Seleccionar carpeta de destino"))
        btn_browse.clicked.connect(self._browse_destination)
        dest_layout.addWidget(btn_browse)
        gen_form.addRow(self.tr("Destino:"), dest_row)

        self._subdirs = QCheckBox(self.tr("Crear subdirectorios por lote"))
        self._subdirs.setToolTip(
            self.tr("Crea una subcarpeta por cada lote (ej: batch_123/)")
        )
        gen_form.addRow("", self._subdirs)

        self._metadata = QCheckBox(self.tr("Incluir metadatos JSON"))
        self._metadata.setToolTip(
            self.tr(
                "Genera un fichero .json junto a cada archivo\n"
                "con barcodes, texto OCR y campos de indexación."
            )
        )
        gen_form.addRow("", self._metadata)

        self._collision_combo = QComboBox()
        self._collision_combo.addItem(
            self.tr("Sufijo numérico (archivo_1, archivo_2…)"),
            "suffix",
        )
        self._collision_combo.addItem(
            self.tr("Sobrescribir el existente"),
            "overwrite",
        )
        self._collision_combo.addItem(
            self.tr("Fusionar (multi-página TIFF/PDF)"),
            "merge",
        )
        self._collision_combo.setToolTip(
            self.tr(
                "Qué hacer si el fichero destino ya existe:\n"
                "• Sufijo: crea archivo_1.tiff, archivo_2.tiff…\n"
                "• Sobrescribir: reemplaza el fichero existente\n"
                "• Fusionar: añade como nueva página al TIFF/PDF existente\n"
                "  (para JPG/PNG usa sufijo como fallback)"
            )
        )
        gen_form.addRow(self.tr("Si ya existe:"), self._collision_combo)

        main_layout.addWidget(general_group)

        # ── Grupo: Nombre de los ficheros (patrón o script) ──
        name_group = QGroupBox(self.tr("Nombre de los ficheros"))
        name_form = QFormLayout(name_group)
        name_form.setVerticalSpacing(8)
        name_form.setContentsMargins(12, 12, 12, 12)
        # Primero cómo se nombra; debajo, el patrón o el script.
        self._pattern_edit = QLineEdit()
        self._pattern_edit.setPlaceholderText("{batch_id}_{page_index:04d}")
        self._pattern_edit.setToolTip(
            self.tr(
                "Plantilla para nombrar los archivos.\n"
                "Variables disponibles:\n"
                "  {batch_id} — ID del lote\n"
                "  {page_index} — Índice de página (base 0)\n"
                "  {first_barcode} — Valor del primer barcode detectado\n"
                "  {nombre_campo} — Campo de lote (espacios → guiones bajos)\n"
                "  :04d — Rellena con ceros (ej: 0001)\n"
                "  / — Crea subdirectorios\n\n"
                "Ejemplo: {fecha_lote}/{first_barcode}_{page_index:04d}"
            )
        )

        self._name_mode_combo = QComboBox()
        self._name_mode_combo.addItem(self.tr("Patrón"), "pattern")
        self._name_mode_combo.addItem(self.tr("Script"), "script")
        self._name_mode_combo.setToolTip(
            self.tr(
                "Script: una función file_name(page, document, batch, app) "
                "calcula la subruta y el nombre. Si devuelve None se usa el "
                "patrón; si falla, la transferencia no se hace."
            )
        )
        name_form.addRow(self.tr("Nombre por:"), self._name_mode_combo)
        name_form.addRow(self.tr("Patrón:"), self._pattern_edit)

        # «Abrir en VS Code», como en Eventos y en los pasos Script
        self._btn_vscode = QPushButton(self.tr("Abrir en VS Code"))
        self._btn_vscode.setToolTip(
            self.tr("Editar el script en VS Code con autocompletado y sintaxis")
        )
        self._btn_vscode.clicked.connect(self._open_in_vscode)
        self._editor_worker: _EditorWorker | None = None
        vscode_bar = QHBoxLayout()
        vscode_bar.addStretch()
        vscode_bar.addWidget(self._btn_vscode)
        self._vscode_bar = QWidget()
        self._vscode_bar.setLayout(vscode_bar)
        vscode_bar.setContentsMargins(0, 0, 0, 0)
        name_form.addRow(self._vscode_bar)

        self._name_script_edit = CodeEditor()
        self._name_script_edit.setMinimumHeight(320)
        self._name_script_edit.setPlaceholderText(FILE_NAME_TEMPLATE)
        name_form.addRow(self._name_script_edit)
        self._name_mode_combo.currentIndexChanged.connect(self._on_name_mode_changed)

        main_layout.addWidget(name_group)

        # ── Grupo: Documentos (separadores) ──
        self._documents_group = QGroupBox(self.tr("Documentos"))
        doc_form = QFormLayout(self._documents_group)
        doc_form.setVerticalSpacing(8)
        doc_form.setContentsMargins(12, 12, 12, 12)

        self._grouping_combo = QComboBox()
        self._grouping_combo.addItem(self.tr("Un fichero por lote"), "batch")
        self._grouping_combo.addItem(self.tr("Un fichero por documento"), "document")
        self._grouping_combo.setToolTip(
            self.tr(
                "Un documento va de una página separadora a la siguiente. "
                "Sin separadores, el lote entero es un documento."
            )
        )
        self._grouping_label = QLabel(self.tr("Agrupación:"))
        doc_form.addRow(self._grouping_label, self._grouping_combo)

        self._separator_page_combo = QComboBox()
        self._separator_page_combo.addItem(
            self.tr("Se incluye (es la portada del documento)"), "include"
        )
        self._separator_page_combo.addItem(
            self.tr("Se descarta (hoja separadora)"), "exclude"
        )
        doc_form.addRow(self.tr("Página separadora:"), self._separator_page_combo)

        tokens_hint = QLabel(
            self.tr(
                "Variables de documento en el patrón: {separator}, "
                "{document_index} y {document_id}."
            )
        )
        tokens_hint.setObjectName("hint_label")
        tokens_hint.setWordWrap(True)
        doc_form.addRow(tokens_hint)

        main_layout.addWidget(self._documents_group)

        # ── Grupo: Formato de salida (solo modo carpeta) ──
        self._output_group = QGroupBox(self.tr("Imágenes de salida"))
        out_form = QFormLayout(self._output_group)
        out_form.setVerticalSpacing(8)
        out_form.setContentsMargins(12, 12, 12, 12)

        out_hint = QLabel(
            self.tr(
                "Convierte las imágenes al copiarlas a la carpeta destino.\n"
                "Selecciona (original) para copiar sin modificar."
            )
        )
        out_hint.setObjectName("hint_label")
        out_hint.setWordWrap(True)
        out_form.addRow(out_hint)

        self._out_format_combo = QComboBox()
        self._out_format_combo.addItem(_SENTINEL_ORIGINAL, "")
        for output_format in OUTPUT_FORMATS:
            self._out_format_combo.addItem(output_format, output_format)
        self._out_format_combo.setToolTip(
            self.tr(
                "(original) = se mantiene el formato almacenado\n"
                "Seleccionar otro formato convierte al transferir\n"
                "pdf = un PDF de una página por cada página, sin PDF/A"
            )
        )
        self._out_format_combo.currentTextChanged.connect(self._on_out_format_changed)
        self._out_format_label = QLabel(self.tr("Formato:"))
        out_form.addRow(self._out_format_label, self._out_format_combo)

        self._out_dpi_spin = QSpinBox()
        self._out_dpi_spin.setRange(0, 1200)
        self._out_dpi_spin.setValue(0)
        self._out_dpi_spin.setSpecialValueText(_SENTINEL_ORIGINAL)
        self._out_dpi_spin.setSuffix(" DPI")
        self._out_dpi_spin.setToolTip(
            self.tr(
                "0 = mantener resolución original\n"
                "Otro valor redimensiona la imagen proporcionalmente"
            )
        )
        out_form.addRow(self.tr("DPI:"), self._out_dpi_spin)

        self._out_color_combo = QComboBox()
        self._out_color_combo.addItem(_SENTINEL_ORIGINAL, "")
        for color_mode in ("grayscale", "bw"):
            self._out_color_combo.addItem(color_mode, color_mode)
        self._out_color_combo.setToolTip(
            self.tr(
                "(original) = sin conversión de color\n"
                "grayscale = escala de grises\n"
                "bw = blanco y negro (binario)"
            )
        )
        out_form.addRow(self.tr("Color:"), self._out_color_combo)

        color_hint = QLabel(
            self.tr(
                "Solo reduce: color → gris → B/N. "
                "No es posible recuperar color a partir de gris o B/N."
            )
        )
        color_hint.setObjectName("hint_label")
        color_hint.setWordWrap(True)
        out_form.addRow(color_hint)

        self._out_quality_spin = QSpinBox()
        self._out_quality_spin.setRange(1, 100)
        self._out_quality_spin.setValue(85)
        self._out_quality_spin.setToolTip(self.tr("Calidad JPEG de salida (1-100)"))
        self._out_quality_label = QLabel(self.tr("Calidad JPEG:"))
        out_form.addRow(self._out_quality_label, self._out_quality_spin)

        self._out_tiff_comp = QComboBox()
        for compression in ("lzw", "zip", "none", "group4"):
            self._out_tiff_comp.addItem(compression, compression)
        self._out_tiff_comp_label = QLabel(self.tr("Compresión TIFF:"))
        out_form.addRow(self._out_tiff_comp_label, self._out_tiff_comp)

        self._out_png_comp = QSpinBox()
        self._out_png_comp.setRange(0, 9)
        self._out_png_comp.setValue(6)
        self._out_png_comp_label = QLabel(self.tr("Compresión PNG:"))
        out_form.addRow(self._out_png_comp_label, self._out_png_comp)

        main_layout.addWidget(self._output_group)

        # ── Grupo: Opciones PDF (modo pdf; con un PDF por página, solo la
        # conformidad que haya que quitar) ──
        self._pdf_group = QGroupBox(self.tr("Opciones PDF"))
        pdf_form = self._pdf_form = QFormLayout(self._pdf_group)
        pdf_form.setVerticalSpacing(8)
        pdf_form.setContentsMargins(12, 12, 12, 12)

        self._pdf_dpi = QSpinBox()
        self._pdf_dpi.setRange(72, 600)
        self._pdf_dpi.setValue(200)
        self._pdf_dpi.setSuffix(" DPI")
        self._pdf_dpi.setToolTip(
            self.tr("Resolución al generar páginas PDF desde imágenes")
        )
        pdf_form.addRow(self.tr("DPI del PDF:"), self._pdf_dpi)

        self._pdf_jpeg_quality_spin = QSpinBox()
        self._pdf_jpeg_quality_spin.setRange(1, 100)
        self._pdf_jpeg_quality_spin.setValue(85)
        self._pdf_jpeg_quality_spin.setToolTip(
            self.tr(
                "Calidad JPEG al codificar imágenes dentro del PDF (1-100)\n"
                "Menor = fichero más pequeño, peor calidad"
            )
        )
        pdf_form.addRow(self.tr("Calidad JPEG:"), self._pdf_jpeg_quality_spin)

        self._pdf_conformance_combo = QComboBox()
        self._pdf_conformance_combo.addItem(self.tr("Ninguna"), NO_CONFORMANCE)
        for conformance in PDFA_LEVELS:
            self._pdf_conformance_combo.addItem(
                conformance_label(conformance), conformance
            )
        self._pdf_conformance_combo.setToolTip(
            self.tr(
                "PDF/A (ISO 19005) es el PDF para archivo a largo plazo.\n"
                "PDF/A-1b: el más exigido en licitaciones. No admite\n"
                "transparencias.\n"
                "PDF/A-2b: más flexible al ampliar ficheros con «Fusionar».\n"
                "Si el fichero no cumple el nivel, la transferencia falla."
            )
        )
        self._pdf_conformance_combo.currentIndexChanged.connect(
            self._update_per_page_pdfa_warning
        )
        pdf_form.addRow(self.tr("Conformidad PDF/A:"), self._pdf_conformance_combo)

        self._per_page_pdfa_warning = QLabel(
            self.tr(
                "PDF/A no está disponible con un PDF por página: la "
                "transferencia fallará. Elige «Ninguna» o cambia al modo «pdf»."
            )
        )
        self._per_page_pdfa_warning.setObjectName("error_label")
        self._per_page_pdfa_warning.setWordWrap(True)
        pdf_form.addRow(self._per_page_pdfa_warning)

        main_layout.addWidget(self._pdf_group)

        # ── Grupo: Opciones CSV (solo modo csv) ──
        self._csv_group = QGroupBox(self.tr("Opciones CSV"))
        csv_form = QFormLayout(self._csv_group)
        csv_form.setVerticalSpacing(8)
        csv_form.setContentsMargins(12, 12, 12, 12)

        self._csv_sep = QLineEdit(";")
        self._csv_sep.setMaximumWidth(50)
        self._csv_sep.setToolTip(self.tr("Carácter delimitador del fichero CSV"))
        csv_form.addRow(self.tr("Separador:"), self._csv_sep)

        self._csv_fields_edit = QLineEdit()
        self._csv_fields_edit.setPlaceholderText(
            self.tr("campo1, campo2 (vacío = auto)")
        )
        self._csv_fields_edit.setToolTip(
            self.tr(
                "Campos a exportar en el CSV, separados por coma.\n"
                "Vacío = exporta todos los campos automáticamente."
            )
        )
        csv_form.addRow(self.tr("Campos:"), self._csv_fields_edit)

        main_layout.addWidget(self._csv_group)

        main_layout.addStretch()

        # Conectar visibilidad según modo
        self._mode_combo.currentTextChanged.connect(self._on_mode_changed)
        self._out_format_combo.currentTextChanged.connect(
            lambda _t: self._on_mode_changed(self._mode_combo.currentText())
        )
        self._on_mode_changed(self._mode_combo.currentText())
        self._on_name_mode_changed()

    def _on_enabled_changed(self, enabled: bool) -> None:
        """Habilita/deshabilita los controles de transferencia estándar."""
        self._mode_combo.setEnabled(enabled)
        self._dest_edit.setEnabled(enabled)
        self._pattern_edit.setEnabled(enabled)
        self._subdirs.setEnabled(enabled)
        self._metadata.setEnabled(enabled)
        self._output_group.setEnabled(enabled)
        self._pdf_group.setEnabled(enabled)
        self._csv_group.setEnabled(enabled)
        self._documents_group.setEnabled(enabled)
        self._name_mode_combo.setEnabled(enabled)
        self._name_script_edit.setEnabled(enabled)
        self._btn_vscode.setEnabled(enabled)

    def _on_mode_changed(self, mode: str) -> None:
        """Muestra/oculta grupos según el modo de transferencia."""
        is_folder = mode == "folder"
        is_pdf = mode == "pdf"
        is_tiff = mode == "tiff"
        is_csv = mode == "csv"
        # En TIFF multipágina valen color, DPI y compresión, no el formato.
        self._output_group.setVisible(is_folder or is_tiff)
        self._out_format_combo.setVisible(is_folder)
        self._out_format_label.setVisible(is_folder)
        # Con un PDF por página solo se muestra la conformidad, y solo si hay
        # alguna: no está disponible ahí, pero hay que poder quitarla.
        self._pdf_group.setVisible(is_pdf or self._is_per_page_pdfa())
        self._pdf_form.setRowVisible(self._pdf_dpi, is_pdf)
        self._pdf_form.setRowVisible(self._pdf_jpeg_quality_spin, is_pdf)
        self._update_per_page_pdfa_warning()
        self._csv_group.setVisible(is_csv)
        self._documents_group.setVisible(not is_csv)
        self._grouping_combo.setVisible(is_pdf or is_tiff)
        self._grouping_label.setVisible(is_pdf or is_tiff)
        self._on_out_format_changed(
            "tiff" if is_tiff else self._out_format_combo.currentText()
        )

    def _is_per_page_pdfa(self) -> bool:
        """¿Un PDF por página con conformidad? La transferencia lo rechaza."""
        return (
            self._mode_combo.currentText() == "folder"
            and self._out_format_combo.currentData() == "pdf"
            and self._pdf_conformance_combo.currentData() != NO_CONFORMANCE
        )

    def _update_per_page_pdfa_warning(self) -> None:
        """Muestra el aviso. El grupo no se oculta al elegir «Ninguna»."""
        self._per_page_pdfa_warning.setVisible(self._is_per_page_pdfa())

    def _on_name_mode_changed(self) -> None:
        is_script = self._name_mode_combo.currentData() == "script"
        self._name_script_edit.setVisible(is_script)
        self._vscode_bar.setVisible(is_script and detect_editor() is not None)
        if is_script and not self._name_script_edit.toPlainText().strip():
            self._name_script_edit.setPlainText(FILE_NAME_TEMPLATE)

    def _open_in_vscode(self) -> None:
        """Abre el script de nombre en VS Code, en un hilo aparte."""
        self._btn_vscode.setEnabled(False)
        self._btn_vscode.setText(self.tr("Editando en VS Code..."))
        self._editor_worker = _EditorWorker(self._name_script_edit.toPlainText())
        self._editor_worker.finished.connect(self._on_editor_done)
        self._editor_worker.start()

    def _on_editor_done(self, result: str | None) -> None:
        """Recoge el script al cerrar la pestaña de VS Code."""
        self._btn_vscode.setEnabled(True)
        self._btn_vscode.setText(self.tr("Abrir en VS Code"))
        if result is not None:
            self._name_script_edit.setPlainText(result)

    def _on_out_format_changed(self, fmt: str) -> None:
        """Muestra/oculta opciones de formato de salida."""
        is_jpg = fmt == "jpg"
        is_tiff = fmt == "tiff"
        is_png = fmt == "png"
        self._out_quality_label.setVisible(is_jpg)
        self._out_quality_spin.setVisible(is_jpg)
        self._out_tiff_comp_label.setVisible(is_tiff)
        self._out_tiff_comp.setVisible(is_tiff)
        self._out_png_comp_label.setVisible(is_png)
        self._out_png_comp.setVisible(is_png)

    def _browse_destination(self) -> None:
        """Abre diálogo para seleccionar carpeta de destino."""
        current = self._dest_edit.text().strip()
        folder = QFileDialog.getExistingDirectory(
            self,
            self.tr("Seleccionar carpeta de destino"),
            current,
        )
        if folder:
            self._dest_edit.setText(folder)

    def _load_from_app(self, app: Application) -> None:
        try:
            config = json.loads(app.transfer_json) if app.transfer_json else {}
        except Exception:
            config = {}

        mode, conformance = upgrade_pdf_mode(
            config.get("mode", "folder"), config.get("pdf_conformance")
        )
        output_format = normalize_output_format(config.get("output_format"))
        # Se guarda lo leído, con estas conversiones ya hechas: apply_to parte
        # de aquí y no del estado de los controles.
        self._stored: dict[str, Any] = {
            **config,
            "mode": mode,
            "pdf_conformance": conformance,
            "output_format": output_format,
        }

        self._enabled_check.setChecked(config.get("standard_enabled", True))
        _select_data(self._mode_combo, mode)
        _select_data(self._pdf_conformance_combo, conformance)
        self._dest_edit.setText(config.get("destination", ""))
        self._pattern_edit.setText(
            config.get("filename_pattern", "{batch_id}_{page_index:04d}")
        )
        self._subdirs.setChecked(config.get("create_subdirs", True))
        # Como parse_transfer_config: el script solo se elige si falta la
        # clave. Con "" o null, la transferencia usa el patrón.
        has_script = bool(str(config.get("file_name_script", "")).strip())
        _select_data(
            self._name_mode_combo,
            config.get("name_mode", "script" if has_script else "pattern"),
        )
        self._name_script_edit.setPlainText(config.get("file_name_script", ""))
        _select_data(self._grouping_combo, config.get("grouping", "batch"))
        _select_data(
            self._separator_page_combo, config.get("separator_page", "include")
        )
        _set_number(self._pdf_dpi, config.get("pdf_dpi", 200))
        self._csv_sep.setText(config.get("csv_separator", ";"))
        self._csv_fields_edit.setText(", ".join(config.get("csv_fields", [])))
        self._metadata.setChecked(config.get("include_metadata", False))
        _select_data(self._collision_combo, config.get("collision_policy", "suffix"))

        # Formato de salida
        _select_data(self._out_format_combo, output_format)
        _set_number(self._out_dpi_spin, config.get("output_dpi", 0))
        _select_data(self._out_color_combo, config.get("output_color_mode", ""))
        _set_number(self._out_quality_spin, config.get("output_jpeg_quality", 85))
        _select_data(self._out_tiff_comp, config.get("output_tiff_compression", "lzw"))
        _set_number(self._out_png_comp, config.get("output_png_compression", 6))
        _set_number(self._pdf_jpeg_quality_spin, config.get("pdf_jpeg_quality", 85))

        self._loaded = self._control_values()

    def _control_values(self) -> dict[str, Any]:
        """Lo que muestra cada control, con los textos tal como están escritos."""
        return {
            "standard_enabled": self._enabled_check.isChecked(),
            "mode": self._mode_combo.currentData(),
            "destination": self._dest_edit.text(),
            "filename_pattern": self._pattern_edit.text(),
            "name_mode": self._name_mode_combo.currentData(),
            "file_name_script": self._name_script_edit.toPlainText(),
            "grouping": self._grouping_combo.currentData(),
            "separator_page": self._separator_page_combo.currentData(),
            "create_subdirs": self._subdirs.isChecked(),
            "pdf_dpi": self._pdf_dpi.value(),
            "csv_separator": self._csv_sep.text(),
            "csv_fields": self._csv_fields_edit.text(),
            "include_metadata": self._metadata.isChecked(),
            "collision_policy": self._collision_combo.currentData(),
            "output_format": self._out_format_combo.currentData(),
            "output_dpi": self._out_dpi_spin.value(),
            "output_color_mode": self._out_color_combo.currentData(),
            "output_jpeg_quality": self._out_quality_spin.value(),
            "output_tiff_compression": self._out_tiff_comp.currentData(),
            "output_png_compression": self._out_png_comp.value(),
            "pdf_jpeg_quality": self._pdf_jpeg_quality_spin.value(),
            "pdf_conformance": self._pdf_conformance_combo.currentData(),
        }

    def apply_to(self, app: Application) -> None:
        """Guarda en ``app`` solo lo que ha cambiado en la pestaña.

        Lo demás queda como estaba: las claves sin control
        (``output_bw_threshold``, las propias que leen los scripts en
        ``app.transfer_config``) y los valores que un control no puede
        representar. Las claves con control que faltaban se añaden.
        """
        config = dict(self._stored)
        for key, value in self._control_values().items():
            if key not in config or value != self._loaded[key]:
                parse = _TEXT_PARSERS.get(key)
                config[key] = parse(value) if parse else value
        app.transfer_json = json.dumps(config)
