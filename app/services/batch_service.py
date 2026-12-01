"""Servicio de gestión de lotes.

Orquesta la creación de lotes, añadido de páginas, transiciones
de estado y consultas agregadas.
"""

from __future__ import annotations

import json
import logging
import platform
from collections.abc import Sequence
from getpass import getuser
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from sqlalchemy import delete, event
from sqlalchemy.orm import Session

from app.models.barcode import Barcode
from app.models.batch import Batch, BATCH_STATES
from app.models.image_config import ImageConfig
from app.models.page import Page
from app.db.repositories.batch_repo import BatchRepository
from app.db.repositories.page_repo import PageRepository
from app.services.image_lib import FALLBACK_DPI, Dpi, ImageLib, write_image

log = logging.getLogger(__name__)


#: Motor con el que se guardan los barcodes añadidos a mano en el Workbench.
MANUAL_BARCODE_ENGINE = "manual"


def replace_pipeline_barcodes(
    session: Session,
    page_id: int,
    barcodes: Any,
) -> None:
    """Sustituye en BD los barcodes leídos por el pipeline en una página.

    Reprocesar una página volvía a insertar todo lo leído junto a lo de la
    pasada anterior, y la página acababa con cada código repetido (y con
    ``{first_barcode}`` apuntando al de la lectura vieja). Los añadidos a
    mano (motor ``manual``) se conservan: el pipeline no los produce.

    Args:
        session: Sesión abierta; quien llama hace el commit.
        page_id: ID de la página.
        barcodes: Barcodes del contexto de página tras el pipeline.
    """
    session.execute(
        delete(Barcode).where(
            Barcode.page_id == page_id,
            Barcode.engine != MANUAL_BARCODE_ENGINE,
        )
    )
    for bc in barcodes:
        session.add(
            Barcode(
                page_id=page_id,
                value=bc.value,
                symbology=bc.symbology,
                engine=bc.engine,
                step_id=bc.step_id,
                quality=bc.quality,
                pos_x=bc.pos_x,
                pos_y=bc.pos_y,
                pos_w=bc.pos_w,
                pos_h=bc.pos_h,
                role=bc.role,
            )
        )


class BatchService:
    """Servicio de lotes.

    Args:
        session: Sesión SQLAlchemy activa.
        images_dir: Directorio raíz para almacenar imágenes de páginas.
    """

    def __init__(self, session: Session, images_dir: Path) -> None:
        self._session = session
        self._images_dir = images_dir
        self._batch_repo = BatchRepository(session)
        self._page_repo = PageRepository(session)

    # ------------------------------------------------------------------
    # Creación
    # ------------------------------------------------------------------

    def create_batch(
        self,
        application_id: int,
        folder_path: str = "",
        fields: dict[str, str] | None = None,
    ) -> Batch:
        """Crea un lote nuevo en estado 'created'.

        Args:
            application_id: ID de la aplicación.
            folder_path: Ruta de origen (opcional).
            fields: Campos de lote iniciales.

        Returns:
            El lote recién creado.
        """
        batch = Batch(
            application_id=application_id,
            state="created",
            folder_path=folder_path,
            hostname=platform.node(),
            username=getuser(),
            fields_json=json.dumps(fields or {}),
        )
        self._batch_repo.save(batch)
        log.info("Lote %d creado para app %d", batch.id, application_id)
        return batch

    # ------------------------------------------------------------------
    # Páginas
    # ------------------------------------------------------------------

    def add_pages(
        self,
        batch_id: int,
        images: list[np.ndarray],
        output_format: str = "tiff",
        image_config: ImageConfig | None = None,
        dpis: Sequence[Dpi | None] | None = None,
    ) -> list[Page]:
        """Añade imágenes como páginas al lote.

        Guarda cada imagen en disco y crea los registros Page.

        Args:
            batch_id: ID del lote.
            images: Lista de imágenes (numpy arrays BGR).
            output_format: Formato de salida ('tiff', 'png', 'jpg').
            image_config: Configuración avanzada de imagen (tiene
                prioridad sobre output_format si se proporciona).
            dpis: DPI de cada imagen, que se guardan con la página; None si
                no se conocen.

        Returns:
            Lista de páginas creadas.
        """
        if dpis is None:
            dpis = [None] * len(images)
        elif len(dpis) != len(images):
            raise ValueError(f"Hay {len(images)} imágenes y {len(dpis)} DPI")
        batch = self._batch_repo.get_by_id(batch_id)
        if batch is None:
            raise ValueError(f"Lote {batch_id} no encontrado")

        batch_dir = self._batch_dir(batch)
        batch_dir.mkdir(parents=True, exist_ok=True)

        existing_count = self._page_repo.count_by_batch(batch_id)
        # Tras borrar una página intermedia, el recuento repite el índice de
        # la última: la página nueva compartía índice con ella y su fichero
        # page_NNNN la sobrescribía.
        first_index = self._page_repo.next_index(batch_id)
        pages: list[Page] = []

        if image_config:
            ext = f".{image_config.format.lower().strip('.')}"
        else:
            ext = f".{output_format.lower().strip('.')}"
        if ext == ".jpeg":
            ext = ".jpg"

        for i, (img, dpi) in enumerate(zip(images, dpis, strict=True)):
            page_index = first_index + i
            filepath = batch_dir / f"page_{page_index:04d}{ext}"
            # Reordenar cambia índices pero no nombres de fichero: nunca se
            # reutiliza uno que ya existe.
            suffix = 1
            while filepath.exists():
                filepath = batch_dir / f"page_{page_index:04d}_{suffix}{ext}"
                suffix += 1

            if image_config:
                self._save_with_config(img, filepath, image_config, dpi)
            else:
                write_image(img, filepath, dpi)

            page = Page(
                batch_id=batch_id,
                page_index=page_index,
                image_path=str(filepath),
            )
            pages.append(page)

        self._page_repo.save_all(pages)
        batch.page_count = existing_count + len(images)
        self._session.flush()

        log.info(
            "Añadidas %d páginas al lote %d (total: %d)",
            len(images),
            batch_id,
            batch.page_count,
        )
        return pages

    def _save_with_config(
        self,
        image: np.ndarray,
        filepath: Path,
        config: ImageConfig,
        dpi: Dpi | None,
    ) -> None:
        """Guarda imagen aplicando ImageConfig (color, calidad) con sus DPI."""
        # Conversión de modo de color
        if config.color_mode == "grayscale":
            image = ImageLib.to_grayscale(image)
        elif config.color_mode == "bw":
            image = ImageLib.to_bw(image, config.bw_threshold)

        ImageLib.save(
            image,
            filepath,
            quality=config.jpeg_quality,
            compression=config.tiff_compression,
            png_level=config.png_compression,
            dpi=dpi or FALLBACK_DPI,
        )

    def get_page_image(self, page: Page) -> np.ndarray | None:
        """Carga la imagen de una página desde disco."""
        if not page.image_path:
            return None
        img = cv2.imread(page.image_path, cv2.IMREAD_UNCHANGED)
        return img

    def remove_page(self, page_id: int) -> None:
        """Elimina una página y su imagen de disco.

        La imagen se borra **después** de que el llamador confirme la
        transacción. Si hace rollback, el fichero sigue en su sitio y la
        página permanece íntegra.
        """
        page = self._page_repo.get_by_id(page_id)
        if page is None:
            return
        image_path = page.image_path
        batch_id = page.batch_id
        self._page_repo.delete(page_id)
        self._session.flush()
        # Índices contiguos: el Workbench usa la posición en la lista como
        # índice de página, y un hueco hacía que el resultado del pipeline o
        # la marca de separador se guardaran en otra página.
        for new_index, remaining in enumerate(self._page_repo.get_by_batch(batch_id)):
            remaining.page_index = new_index
        self._session.flush()
        if image_path:
            self._delete_after_commit([Path(image_path)])

    def reorder_pages(self, batch_id: int, page_ids: list[int]) -> None:
        """Reordena las páginas según el orden dado de IDs."""
        pages = self._page_repo.get_by_batch(batch_id)
        id_to_page = {p.id: p for p in pages}
        for new_index, pid in enumerate(page_ids):
            if pid in id_to_page:
                id_to_page[pid].page_index = new_index
        self._session.flush()

    # ------------------------------------------------------------------
    # Estado
    # ------------------------------------------------------------------

    def transition_state(self, batch_id: int, new_state: str) -> Batch:
        """Cambia el estado de un lote.

        Args:
            batch_id: ID del lote.
            new_state: Nuevo estado (debe ser uno de BATCH_STATES).

        Returns:
            El lote actualizado.

        Raises:
            ValueError: Si el estado no es válido o el lote no existe.
        """
        if new_state not in BATCH_STATES:
            raise ValueError(
                f"Estado no válido: '{new_state}'. Válidos: {BATCH_STATES}"
            )

        batch = self._batch_repo.get_by_id(batch_id)
        if batch is None:
            raise ValueError(f"Lote {batch_id} no encontrado")

        old_state = batch.state
        batch.state = new_state
        self._session.flush()

        log.info("Lote %d: %s → %s", batch_id, old_state, new_state)
        return batch

    # ------------------------------------------------------------------
    # Consultas
    # ------------------------------------------------------------------

    def get_batch(self, batch_id: int) -> Batch | None:
        return self._batch_repo.get_by_id(batch_id)

    def get_batches_by_app(self, app_id: int) -> list[Batch]:
        return self._batch_repo.get_by_application(app_id)

    def get_batches_by_state(self, state: str) -> list[Batch]:
        return self._batch_repo.get_by_state(state)

    def get_pages(self, batch_id: int) -> list[Page]:
        return self._page_repo.get_by_batch(batch_id)

    def get_pages_needing_review(self, batch_id: int) -> list[Page]:
        return self._page_repo.get_needs_review(batch_id)

    def get_stats(self, batch_id: int) -> dict:
        """Devuelve estadísticas del lote."""
        pages = self._page_repo.get_by_batch(batch_id)
        return {
            "total_pages": len(pages),
            "needs_review": sum(1 for p in pages if p.needs_review),
            "excluded": sum(1 for p in pages if p.is_excluded),
            "blank": sum(1 for p in pages if p.is_blank),
            "with_errors": sum(1 for p in pages if p.processing_errors_json != "[]"),
        }

    # ------------------------------------------------------------------
    # Campos de lote
    # ------------------------------------------------------------------

    def get_fields(self, batch_id: int) -> dict[str, str]:
        """Devuelve los campos del lote."""
        batch = self._batch_repo.get_by_id(batch_id)
        if batch is None:
            return {}
        return json.loads(batch.fields_json)

    def set_fields(self, batch_id: int, fields: dict[str, str]) -> None:
        """Establece los campos del lote."""
        batch = self._batch_repo.get_by_id(batch_id)
        if batch is None:
            raise ValueError(f"Lote {batch_id} no encontrado")
        batch.fields_json = json.dumps(fields)
        self._session.flush()

    # ------------------------------------------------------------------
    # Eliminación
    # ------------------------------------------------------------------

    def delete_batch(self, batch_id: int) -> None:
        """Elimina un lote y sus imágenes de disco.

        El borrado en disco se difiere hasta que el llamador confirma la
        transacción: si el commit falla o se hace rollback, las imágenes
        siguen ahí y el lote se puede seguir explotando. El orden
        contrario (borrar primero, confirmar después) destruye datos de
        forma irrecuperable cuando la BD rechaza el borrado.
        """
        batch = self._batch_repo.get_by_id(batch_id)
        if batch is None:
            return

        batch_dir = self._batch_dir(batch)
        self._batch_repo.delete(batch_id)
        self._delete_after_commit([batch_dir])
        log.info("Lote %d marcado para eliminación", batch_id)

    def _delete_after_commit(self, paths: list[Path]) -> None:
        """Programa el borrado de ficheros o directorios tras el commit.

        Se engancha al evento ``after_commit`` de la sesión, de modo que
        nada se toca en disco mientras la transacción pueda revertirse.
        Si el llamador nunca confirma, los ficheros quedan huérfanos: es
        el fallo preferible frente a perder imágenes de un lote vivo.

        Args:
            paths: Ficheros o directorios a eliminar.
        """

        def _on_commit(session: Session) -> None:
            for path in paths:
                _delete_path(path)

        event.listen(self._session, "after_commit", _on_commit, once=True)

    # ------------------------------------------------------------------
    # Internos
    # ------------------------------------------------------------------

    def _batch_dir(self, batch: Batch) -> Path:
        """Directorio de imágenes del lote."""
        return self._images_dir / f"app_{batch.application_id}" / f"batch_{batch.id}"


def _delete_path(path: Path) -> None:
    """Elimina un fichero, o un directorio con sus ficheros.

    Best-effort: cualquier fallo se registra en el log y no interrumpe el
    borrado del resto. Llegados aquí la BD ya está confirmada, así que lo
    peor que puede pasar es dejar ficheros huérfanos.
    """
    try:
        if path.is_dir():
            for child in path.iterdir():
                if child.is_file():
                    child.unlink()
            path.rmdir()
        else:
            path.unlink(missing_ok=True)
    except OSError as e:
        log.warning("No se pudo eliminar '%s': %s", path, e)
