"""Worker de escaneo/importación en hilo secundario.

Ejecuta la adquisición de imágenes (escáner o importación) sin bloquear
la UI. Emite una señal por cada página adquirida para procesamiento
inmediato en el RecognitionWorker.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
from PySide6.QtCore import QThread, Signal

from app.services.image_lib import Dpi
from app.services.import_service import import_dpis
from app.services.scanner_service import ScanIncompleteError, ScannerGoneError

log = logging.getLogger(__name__)


class ScanWorker(QThread):
    """Hilo de adquisición de imágenes.

    Signals:
        page_acquired: (page_index, image, source_path, dpi) por cada
            página. ``dpi`` es (x, y) o None si no se conocen.
        finished_scanning: total de páginas adquiridas. **Solo** si la
            adquisición terminó entera.
        cancelled: páginas emitidas antes de interrumpir. Excluyente con
            finished_scanning: quien cancela no recibe "terminado".
        error_occurred: mensaje de error. Si el escáner falla a mitad de
            lote, llega después de las páginas ya capturadas y en lugar
            de finished_scanning.
        source_relocated: (nombre antiguo, nombre nuevo) cuando el escáner
            USB ha cambiado de dirección y se ha vuelto a localizar; el
            escaneo sigue con el nombre nuevo.
        scanner_gone: (nombre, dispositivos encontrados o None) del escáner
            que ya no está en su dirección y no se ha podido localizar.
            Sustituye a error_occurred.
    """

    # (index, np.ndarray, source_path, Dpi | None)
    page_acquired = Signal(int, object, str, object)
    finished_scanning = Signal(int)
    cancelled = Signal(int)
    error_occurred = Signal(str)
    source_relocated = Signal(str, str)
    scanner_gone = Signal(str, object)  # (nombre, dispositivos o None)

    def __init__(
        self,
        mode: str,
        source: str | list[str] = "",
        scanner: Any = None,
        import_service: Any = None,
        scan_config: Any = None,
        dpi: int = 300,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self._emitidas = 0
        self._mode = mode  # "scanner", "import_file", "import_files", "import_folder", "import_pdf"
        self._source = source
        self._scanner = scanner
        self._import_service = import_service
        self._scan_config = scan_config
        self._dpi = dpi

    def run(self) -> None:
        """Ejecuta la adquisición según el modo configurado.

        Al interrumpirse emite ``cancelled`` con las páginas realmente
        entregadas, nunca ``finished_scanning``: informar del total
        completo tras una cancelación hace creer al consumidor que tiene
        páginas que jamás le llegaron.

        Con escáner, las páginas se emiten en cuanto el backend las entrega
        (si lo admite) y cancelar **conserva** las ya capturadas: el papel
        ya ha pasado por el escáner (FlexibarNET10 v1.27).
        """
        self._emitidas = 0
        error = ""
        try:
            try:
                results = self._acquire()
            except ScanIncompleteError as e:
                # Atasco o doble alimentación a mitad de lote: las páginas
                # ya capturadas se entregan, pero el lote no está completo.
                results = [(img, "", None) for img in e.images]
                error = str(e)
            if self._mode == "scanner":
                # Las que ya llegaron por on_page no se repiten.
                for img, _, _ in results[self._emitidas :]:
                    self._emit_scanned(img)
                if self.isInterruptionRequested():
                    log.info(
                        "Escaneo cancelado: %d páginas conservadas", self._emitidas
                    )
                    self.cancelled.emit(self._emitidas)
                    return
                results = []
            for img, src, dpi in results:
                if self.isInterruptionRequested():
                    log.info(
                        "Importación interrumpida en la página %d de %d",
                        self._emitidas,
                        len(results),
                    )
                    self.cancelled.emit(self._emitidas)
                    return
                self._emit(img, src, dpi)
            if error:
                self.error_occurred.emit(error)
                return
            self.finished_scanning.emit(self._emitidas)
        except ScannerGoneError as e:
            log.warning("Escáner no localizado: %s", e)
            self.scanner_gone.emit(e.source, e.sources)
        except Exception as e:
            log.error("Error en ScanWorker: %s", e)
            self.error_occurred.emit(str(e))

    def _emit(self, image: np.ndarray, source_path: str, dpi: Dpi | None) -> None:
        """Entrega una página y la cuenta."""
        self.page_acquired.emit(self._emitidas, image, source_path, dpi)
        self._emitidas += 1

    def _emit_scanned(self, image: np.ndarray) -> None:
        """Entrega una página del escáner con sus DPI."""
        dpis = self._scanner.page_dpis
        dpi = dpis[self._emitidas] if self._emitidas < len(dpis) else None
        self._emit(image, "", dpi)

    def _import(self, path: str) -> list[tuple[np.ndarray, str, Dpi | None]]:
        """Importa un fichero: una tupla como las de ``_acquire`` por página."""
        images = self._import_service.import_file(path, dpi=self._dpi)
        dpis = import_dpis(path, len(images), self._dpi)
        return [(img, path, dpi) for img, dpi in zip(images, dpis, strict=True)]

    def _acquire(self) -> list[tuple[np.ndarray, str, Dpi | None]]:
        """Delega la adquisición al servicio correspondiente.

        Returns:
            Lista de tuplas (imagen, ruta_origen, dpi). Las del escáner van
            sin ruta ni DPI, que se leen de ``page_dpis`` al entregarlas; las
            de una carpeta, sin DPI.
        """
        match self._mode:
            case "scanner":
                if self._scanner is None:
                    raise RuntimeError("No hay escáner configurado")
                try:
                    images = self._scan(self._source)
                except ScannerGoneError:
                    # Reconectado en otra dirección USB: no ha pasado papel,
                    # así que se busca de nuevo y se repite una vez.
                    new = self._scanner.resolve_source(self._source, force=True)
                    if new == self._source:
                        raise
                    self.source_relocated.emit(self._source, new)
                    self._source = new
                    images = self._scan(new)
                return [(img, "", None) for img in images]
            case "import_file" | "import_pdf":
                if self._import_service is None:
                    raise RuntimeError("ImportService no disponible")
                return self._import(str(self._source))
            case "import_files":
                if self._import_service is None:
                    raise RuntimeError("ImportService no disponible")
                return [
                    page for path in self._source for page in self._import(str(path))
                ]
            case "import_folder":
                if self._import_service is None:
                    raise RuntimeError("ImportService no disponible")
                images = self._import_service.import_folder(
                    self._source,
                    dpi=self._dpi,
                )
                folder = str(self._source)
                return [(img, folder, None) for img in images]
            case _:
                raise ValueError(f"Modo de adquisición desconocido: '{self._mode}'")

    def _scan(self, source: str) -> list[np.ndarray]:
        """Una pasada del escáner, entregando cada página al llegar."""
        return self._scanner.acquire(
            source,
            self._scan_config,
            on_page=self._emit_scanned,
            should_stop=self.isInterruptionRequested,
        )
