"""ImageLib — Librería de tratamiento de imágenes.

Clase con métodos estáticos para lectura, escritura, conversión,
merge/split, DPI y modo de color. Sin dependencias de servicios.
Disponible desde cualquier Script/Evento.
"""

from __future__ import annotations

import io
import logging
import shutil
import stat
import struct
import zlib
from collections.abc import Callable, Iterable
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image

log = logging.getLogger(__name__)

# Mapeo de compresión TIFF para Pillow
_TIFF_COMPRESSION = {
    "none": None,
    "lzw": "tiff_lzw",
    "zip": "tiff_deflate",
    "group4": "group4",
}

# Compresiones que solo admiten imágenes de 1 bit. Con otra profundidad,
# libtiff no lanza una excepción: tumba el proceso (segfault).
_BILEVEL_ONLY = frozenset({"group4"})
# Lo que se usa en su lugar para las páginas en gris o en color
_NON_BILEVEL_FALLBACK = "lzw"


_BILEVEL_VALUES = {0, 255, (0, 0, 0), (255, 255, 255)}

Dpi = tuple[float, float]  # (x, y)

# DPI que se suponen si los de la imagen faltan o no son fiables. Es el valor
# estándar de escáner, el mismo que usa ``resize_to_dpi``.
FALLBACK_DPI = 300
_MIN_PLAUSIBLE_DPI = 50
# Valores que se escriben cuando no se conocen (ver ``pil_dpi``)
_PLACEHOLDER_DPIS = frozenset({72, 96})


def pil_dpi(img: Image.Image) -> Dpi | None:
    """DPI de una imagen de Pillow, o None si faltan o no son fiables.

    No lo son:

    - Menos de 50: ``cv2.imwrite`` deja los TIFF con resolución 1.
    - 72: es lo que devuelve ``get_dpi`` si faltan. Hasta la v0.1.12, DocScan
      lo dejaba escrito al guardar la imagen que sustituye un script
      (``replace_image``).
    - 96: es el valor por defecto de Windows, y el que escribe Pillow en un
      BMP sin DPI.
    """
    try:
        dpi_x, dpi_y = (float(value) for value in img.info["dpi"])
    except KeyError, TypeError, ValueError:
        return None
    if all(
        v >= _MIN_PLAUSIBLE_DPI and round(v) not in _PLACEHOLDER_DPIS
        for v in (dpi_x, dpi_y)
    ):
        return (dpi_x, dpi_y)
    return None


def known_dpi(path: str | Path) -> Dpi | None:
    """DPI guardados en una imagen, o None si faltan o no son fiables.

    Solo lee la cabecera. Si no se puede, devuelve None.
    """
    dpis = tiff_dpis(path, first_only=True)
    return dpis[0] if dpis else None


def tiff_dpis(path: str | Path, *, first_only: bool = False) -> list[Dpi | None]:
    """DPI de cada página de un TIFF (ver ``pil_dpi``); vacío si no se puede leer."""
    try:
        with Image.open(path) as img:
            dpis = [pil_dpi(img)]
            frames = 1 if first_only else getattr(img, "n_frames", 1)
            for frame in range(1, frames):
                img.info.pop("dpi", None)  # que no herede los de la anterior
                img.seek(frame)
                dpis.append(pil_dpi(img))
            return dpis
    except Exception as e:  # Pillow lanza de todo; sin DPI se puede seguir
        log.debug("No se pudieron leer los DPI de %s: %s", path, e)
        return []


def source_dpi(path: str | Path) -> Dpi:
    """DPI con los que calcular el tamaño del papel de una imagen.

    Son los del fichero si son fiables (ver ``pil_dpi``) y, si no,
    ``FALLBACK_DPI``.
    """
    return known_dpi(path) or (FALLBACK_DPI, FALLBACK_DPI)


def write_image(image: np.ndarray, path: Path, dpi: Dpi | None) -> None:
    """Guarda una imagen como ``cv2.imwrite``, pero con sus DPI si se conocen.

    Se codifica igual y solo se añade el dato. No se usa ``ImageLib.save``: un
    PNG A4 en color tarda nueve veces más (el Workbench guarda las páginas en
    el hilo de la interfaz) y estropea las imágenes de 16 bits.
    """
    if dpi is None:
        cv2.imwrite(str(path), image)
        return
    dpi_x, dpi_y = round(dpi[0]), round(dpi[1])
    if path.suffix.lower() in (".tif", ".tiff"):
        params = [cv2.IMWRITE_TIFF_RESUNIT, 2]  # puntos por pulgada
        params += [cv2.IMWRITE_TIFF_XDPI, dpi_x, cv2.IMWRITE_TIFF_YDPI, dpi_y]
        cv2.imwrite(str(path), image, params)
        return
    ok, encoded = cv2.imencode(path.suffix, image)
    if not ok:
        raise ValueError(f"No se pudo codificar la imagen: {path}")
    path.write_bytes(_stamp_dpi(encoded.tobytes(), dpi_x, dpi_y))


def _stamp_dpi(data: bytes, dpi_x: int, dpi_y: int) -> bytes:
    """Escribe los DPI en la cabecera de un PNG, JPG o BMP hecho por OpenCV."""
    per_meter = round(dpi_x / 0.0254), round(dpi_y / 0.0254)
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        # El bloque pHYs va detrás de IHDR, que es siempre el primero (33 bytes
        # con la firma).
        body = b"pHYs" + struct.pack(">IIB", *per_meter, 1)
        chunk = struct.pack(">I", 9) + body + struct.pack(">I", zlib.crc32(body))
        return data[:33] + chunk + data[33:]
    if data.startswith(b"\xff\xd8\xff\xe0") and data[6:11] == b"JFIF\0":
        # Unidad (1 = puntos por pulgada) y densidad de la cabecera JFIF
        return data[:13] + struct.pack(">BHH", 1, dpi_x, dpi_y) + data[18:]
    if data.startswith(b"BM"):
        # biXPelsPerMeter y biYPelsPerMeter
        return data[:38] + struct.pack("<ii", *per_meter) + data[46:]
    return data


def _is_bilevel(pil_img: Image.Image) -> bool:
    """¿La imagen es blanco y negro puro?

    Cuenta el contenido, no el modo: una página B/N guardada en gris o en RGB
    (solo negro y blanco) también lo es.
    """
    if pil_img.mode == "1":
        return True
    if pil_img.mode not in ("L", "RGB"):
        return False
    colors = pil_img.getcolors(maxcolors=2)
    return colors is not None and all(value in _BILEVEL_VALUES for _, value in colors)


def _plan_tiff(
    pil_images: list[Image.Image], compression: str
) -> tuple[list[Image.Image], str]:
    """Imágenes y compresión efectivas para guardar un TIFF.

    Group4 es solo para blanco y negro, como el ExportConfig de FlexibarNET10
    (B/N en CCITT G4, gris y color en LZW): si todas las páginas son B/N se
    pasan a 1 bit y van en Group4; si alguna es gris o color, el fichero va
    en LZW y nada se binariza.
    """
    if compression not in _BILEVEL_ONLY:
        return pil_images, compression
    if all(_is_bilevel(img) for img in pil_images):
        return [
            img
            if img.mode == "1"
            else img.convert("L").convert("1", dither=Image.Dither.NONE)
            for img in pil_images
        ], compression
    log.debug("Hay páginas en gris o color: TIFF en LZW en lugar de Group4")
    return pil_images, _NON_BILEVEL_FALLBACK


def add_pdf_page(
    doc: pymupdf.Document,
    image: np.ndarray,
    *,
    dpi: float | Dpi,
    quality: int,
) -> None:
    """Añade al final de ``doc`` una página con la imagen.

    Paridad con FlexibarNET10: el blanco y negro puro va a 1 bit en CCITT G4,
    sin pérdida; el gris, en JPEG de un canal, y el color, en JPEG. Lo
    transparente queda en blanco, como el papel.

    Args:
        doc: PDF abierto.
        image: Imagen numpy (BGR, BGRA o gris).
        dpi: Resolución para calcular el tamaño de la página, o la de cada
            eje (x, y).
        quality: Calidad JPEG (1-100).
    """
    image = _flatten_alpha(image)
    h, w = image.shape[:2]
    dpi_x, dpi_y = dpi if isinstance(dpi, tuple) else (dpi, dpi)
    page = doc.new_page(width=w * 72.0 / dpi_x, height=h * 72.0 / dpi_y)
    gray = _single_channel(image)
    if gray is not None:
        pil_img = Image.fromarray(gray)
        if _is_bilevel(pil_img):
            page.insert_image(page.rect, xref=_add_group4_image(doc, pil_img))
            return
        image = gray
    ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("No se pudo codificar la página en JPEG")
    page.insert_image(page.rect, stream=encoded.tobytes())


def _flatten_alpha(image: np.ndarray) -> np.ndarray:
    """Pone sobre blanco una imagen BGRA de 8 bits con transparencia.

    JPEG y CCITT G4 no la admiten y, sin esto, se vería el color que hay
    debajo de lo transparente, que suele ser negro.
    """
    if image.ndim != 3 or image.shape[2] != 4 or image.dtype != np.uint8:
        return image
    alpha = image[:, :, 3:].astype(np.uint16)
    if alpha.min() == 255:
        return image
    blended = image[:, :, :3] * alpha + 255 * (255 - alpha)
    return ((blended + 127) // 255).astype(np.uint8)


def _single_channel(image: np.ndarray) -> np.ndarray | None:
    """Canal único de una imagen gris de 8 bits, o None si es de color."""
    if image.dtype != np.uint8:
        return None
    if image.ndim == 2:
        return np.ascontiguousarray(image)
    if image.shape[2] == 1:
        return np.ascontiguousarray(image[:, :, 0])
    if image.shape[2] < 3:
        return None
    b, g, r = image[:, :, 0], image[:, :, 1], image[:, :, 2]
    if np.array_equal(b, g) and np.array_equal(g, r):
        return np.ascontiguousarray(b)
    return None


def _add_group4_image(doc: pymupdf.Document, pil_img: Image.Image) -> int:
    """Crea en ``doc`` una imagen de 1 bit en CCITT G4 y devuelve su xref.

    ``insert_image`` descomprime los TIFF G4 y los guarda sin comprimir, así
    que el objeto se crea a mano con los datos que genera libtiff.
    """
    width, height = pil_img.size
    # En G4 el 0 es blanco: se invierte para que coincida con el PDF.
    bits = pil_img.point(lambda v: 0 if v else 255, mode="1")
    buffer = io.BytesIO()
    # Una sola tira: cada tira de un TIFF G4 se codifica por separado.
    bits.save(
        buffer,
        "TIFF",
        compression="group4",
        strip_size=((width + 7) // 8) * height,
    )
    data = buffer.getvalue()
    with Image.open(io.BytesIO(data)) as tiff:
        offsets = tiff.tag_v2[273]
        counts = tiff.tag_v2[279]
        fill_order = tiff.tag_v2.get(266, 1)
    if len(offsets) != 1 or len(counts) != 1 or fill_order != 1:
        raise ValueError("El TIFF G4 generado no tiene el formato esperado")

    xref = doc.get_new_xref()
    doc.update_object(
        xref,
        "<</Type/XObject/Subtype/Image"
        f"/Width {width}/Height {height}"
        "/BitsPerComponent 1/ColorSpace/DeviceGray>>",
    )
    doc.update_stream(xref, data[offsets[0] : offsets[0] + counts[0]], compress=False)
    # Después de update_stream, que quita el filtro del objeto.
    doc.xref_set_key(xref, "Filter", "/CCITTFaxDecode")
    doc.xref_set_key(xref, "DecodeParms", f"<</K -1/Columns {width}/Rows {height}>>")
    return xref


def write_pdf(
    images: Iterable[np.ndarray],
    path: Path,
    *,
    dpi: float | Dpi,
    quality: int,
    append: bool = False,
    convert: Callable[[Path, Path], None] | None = None,
) -> int:
    """Crea un PDF con las imágenes, o amplía uno existente, de forma atómica.

    Se trabaja en un temporal junto al destino, que lo sustituye al final: si
    algo falla, ``path`` queda como estaba.

    Al ampliar se hace un guardado incremental sobre una copia. El contenido
    anterior se conserva byte a byte (enlaces, metadatos, adjuntos, firmas) y
    también su protección, que un guardado completo quitaría. El resultado
    tiene los permisos del fichero ampliado.

    Args:
        images: Imágenes numpy, una por página.
        path: PDF de salida.
        dpi: Ver ``add_pdf_page``.
        quality: Calidad JPEG (1-100).
        append: Añadir las páginas al final de ``path``, que tiene que existir.
        convert: Con ``convert(src, dst)``, ``dst`` sustituye a ``path`` en
            lugar de ``src``, el PDF ya escrito o ampliado. Se usa para PDF/A.

    Returns:
        Páginas que tiene el PDF.

    Raises:
        ValueError: Si el PDF existente no es válido, está dañado o pide
            contraseña.
    """
    tmp = path.with_name(f".{path.name}.tmp")
    # Sin terminar en .pdf: un programa que vigile la carpeta podría recoger
    # el PDF sin convertir (en Windows, el punto inicial no lo oculta).
    src = path.with_name(f".{path.name}.src.tmp") if convert else tmp
    try:
        if append:
            mode = stat.S_IMODE(path.stat().st_mode)
            # La copia es privada desde antes de escribir en ella. Además, así
            # se puede ampliar un PDF de solo lectura.
            _discard(src)  # si quedó de un cierre inesperado
            src.touch(mode=0o600, exist_ok=False)
            shutil.copyfile(path, src)
        with _open_copy(src, path.name) if append else pymupdf.open() as doc:
            if append:
                if doc.needs_pass:
                    raise ValueError(
                        f"No se puede ampliar '{path.name}': pide contraseña "
                        "para abrirlo"
                    )
                _reject_damaged(doc, path.name)
            for image in images:
                add_pdf_page(doc, image, dpi=dpi, quality=quality)
            if append:
                doc.saveIncr()
                _reject_damaged(doc, path.name)
            else:
                doc.save(src)
            total = doc.page_count
        if convert:
            convert(src, tmp)
        if append:
            # Antes de sustituirlo: el PDF nunca tiene otros permisos y, si
            # esto falla, queda como estaba.
            tmp.chmod(mode)
        tmp.replace(path)
    finally:
        _discard(src)
        _discard(tmp)
    return total


def _discard(tmp: Path) -> None:
    """Borra un temporal, si existe, aunque sea de solo lectura."""
    try:
        tmp.unlink(missing_ok=True)
    except PermissionError:  # Windows no borra los de solo lectura
        tmp.chmod(stat.S_IWUSR)
        tmp.unlink()


def _open_copy(tmp: Path, name: str) -> pymupdf.Document:
    """Abre la copia del PDF ``name``, al que nombra si no se puede leer."""
    try:
        return pymupdf.open(tmp, filetype="pdf")
    except pymupdf.FileDataError as e:  # también si está vacío
        raise ValueError(
            f"No se puede ampliar '{name}': está dañado o no es un PDF"
        ) from e


def _reject_damaged(doc: pymupdf.Document, name: str) -> None:
    """Rechaza el PDF si MuPDF lo ha reparado o no encuentra sus páginas.

    MuPDF los repara sin avisar, al abrirlos, al cambiarlos o al guardarlos, y
    puede perder páginas: guardar el resultado sustituiría el original por uno
    incompleto.
    """
    if doc.is_repaired or not doc.page_count:
        raise ValueError(
            f"No se puede ampliar '{name}': el PDF está dañado y se podría "
            "perder parte de su contenido"
        )


class ImageLib:
    """Librería de tratamiento de imágenes con métodos estáticos.

    Disponible en scripts y eventos como ``ImageLib``.
    """

    # ------------------------------------------------------------------
    # Lectura / Escritura
    # ------------------------------------------------------------------

    @staticmethod
    def load(path: str | Path) -> list[np.ndarray]:
        """Carga imagen(es). PDF y TIFF multipágina devuelven lista.

        Args:
            path: Ruta al fichero.

        Returns:
            Lista de imágenes (numpy arrays BGR).
        """
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"Fichero no encontrado: {path}")

        suffix = path.suffix.lower()

        if suffix == ".pdf":
            return ImageLib._load_pdf(path)
        elif suffix in (".tiff", ".tif"):
            return ImageLib._load_tiff(path)
        else:
            img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
            if img is None:
                raise ValueError(f"No se pudo leer la imagen: {path}")
            return [img]

    @staticmethod
    def save(
        image: np.ndarray,
        path: str | Path,
        *,
        quality: int = 95,
        compression: str = "lzw",
        png_level: int = 6,
        dpi: float | Dpi | None = None,
    ) -> Path:
        """Guarda imagen. Formato inferido por extensión.

        Usa Pillow internamente para soporte de DPI y compresión. El PDF se
        escribe como en ``merge_to_pdf``: Pillow lo guarda siempre en JPEG y,
        sin DPI, calcula la página a 72.

        Args:
            image: Imagen numpy (BGR o gris).
            path: Ruta de salida (extensión determina formato).
            quality: Calidad JPEG (1-100), también dentro del PDF.
            compression: Compresión TIFF (none, lzw, zip, group4).
            png_level: Nivel de compresión PNG (0-9).
            dpi: Resolución en DPI, o la de cada eje (x, y). Se escribe en
                metadatos. En un PDF da el tamaño de la página; si falta, se
                suponen 300.

        Returns:
            La ruta del fichero guardado.
        """
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        suffix = path.suffix.lower()

        if suffix == ".pdf":
            write_pdf([image], path, dpi=dpi or FALLBACK_DPI, quality=quality)
            return path

        pil_img = ImageLib._ndarray_to_pil(image)

        save_kwargs: dict = {}
        if dpi:
            save_kwargs["dpi"] = dpi if isinstance(dpi, tuple) else (dpi, dpi)

        if suffix in (".jpg", ".jpeg"):
            save_kwargs["quality"] = quality
            save_kwargs["optimize"] = True
            # JPEG no soporta alpha
            if pil_img.mode == "RGBA":
                pil_img = pil_img.convert("RGB")
            elif pil_img.mode == "LA":
                pil_img = pil_img.convert("L")
            pil_img.save(str(path), "JPEG", **save_kwargs)

        elif suffix in (".tiff", ".tif"):
            [pil_img], compression = _plan_tiff([pil_img], compression)
            tiff_comp = _TIFF_COMPRESSION.get(compression)
            if tiff_comp:
                save_kwargs["compression"] = tiff_comp
            pil_img.save(str(path), "TIFF", **save_kwargs)

        elif suffix == ".png":
            save_kwargs["compress_level"] = png_level
            pil_img.save(str(path), "PNG", **save_kwargs)

        elif suffix == ".bmp":
            pil_img.save(str(path), "BMP", **save_kwargs)

        else:
            # Fallback: dejar que Pillow adivine
            pil_img.save(str(path), **save_kwargs)

        return path

    # ------------------------------------------------------------------
    # Conversión de formato
    # ------------------------------------------------------------------

    @staticmethod
    def convert(
        image: np.ndarray,
        target_format: str,
        output_path: str | Path,
        **save_kwargs,
    ) -> Path:
        """Convierte una imagen a otro formato.

        Args:
            image: Imagen numpy (BGR).
            target_format: Extensión destino (sin punto): 'jpg', 'png', etc.
            output_path: Ruta de salida.
            **save_kwargs: Argumentos adicionales para save().

        Returns:
            La ruta del fichero guardado.
        """
        output_path = Path(output_path)
        # Asegurar extensión correcta
        expected_ext = f".{target_format.lower().strip('.')}"
        if output_path.suffix.lower() != expected_ext:
            output_path = output_path.with_suffix(expected_ext)
        return ImageLib.save(image, output_path, **save_kwargs)

    # ------------------------------------------------------------------
    # Merge / Split
    # ------------------------------------------------------------------

    @staticmethod
    def merge_to_pdf(
        images: list[np.ndarray | str | Path],
        output_path: str | Path,
        *,
        dpi: int = 200,
        quality: int = 85,
        append: bool = False,
    ) -> Path:
        """Combina imágenes en un PDF.

        Args:
            images: Lista de imágenes (ndarray) o rutas.
            output_path: Ruta del PDF de salida.
            dpi: Resolución para calcular tamaño de página.
            quality: Calidad JPEG dentro del PDF. El blanco y negro puro va
                en CCITT G4, sin pérdida.
            append: Si True y el fichero ya existe, añade páginas al final y
                conserva lo que tenía. Si algo falla, queda como estaba.

        Returns:
            La ruta del PDF generado.

        Raises:
            ValueError: Con ``append``, si el PDF existente no es válido, está
                dañado o pide contraseña.
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        total_pages = write_pdf(
            (ImageLib._resolve_image(item) for item in images),
            output_path,
            dpi=dpi,
            quality=quality,
            append=append and output_path.exists(),
        )

        log.info("PDF generado: %s (%d páginas)", output_path, total_pages)
        return output_path

    @staticmethod
    def merge_to_tiff(
        images: list[np.ndarray | str | Path],
        output_path: str | Path,
        *,
        compression: str = "lzw",
        dpi: int | None = None,
    ) -> Path:
        """Combina imágenes en un TIFF multipágina.

        Args:
            images: Lista de imágenes (ndarray) o rutas.
            output_path: Ruta del TIFF de salida.
            compression: Compresión TIFF (none, lzw, zip, group4).
            dpi: Resolución en DPI.

        Returns:
            La ruta del TIFF generado.
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        pil_images: list[Image.Image] = []
        for item in images:
            img = ImageLib._resolve_image(item)
            pil_images.append(ImageLib._ndarray_to_pil(img))

        if not pil_images:
            raise ValueError("No hay imágenes para combinar")
        pil_images, compression = _plan_tiff(pil_images, compression)

        save_kwargs: dict = {}
        tiff_comp = _TIFF_COMPRESSION.get(compression)
        if tiff_comp:
            save_kwargs["compression"] = tiff_comp
        if dpi:
            save_kwargs["dpi"] = (dpi, dpi)

        first = pil_images[0]
        rest = pil_images[1:] if len(pil_images) > 1 else []
        first.save(
            str(output_path),
            "TIFF",
            save_all=True,
            append_images=rest,
            **save_kwargs,
        )

        # DEBUG: la transferencia escribe en un temporal y registra ella el
        # nombre final; en INFO el log enseñaba ".nombre.tif.tmp".
        log.debug("TIFF generado: %s (%d páginas)", output_path, len(images))
        return output_path

    @staticmethod
    def split(
        path: str | Path,
        output_dir: str | Path,
        *,
        format: str = "png",
        dpi: int = 300,
    ) -> list[Path]:
        """Separa un PDF o TIFF multipágina en imágenes individuales.

        Args:
            path: Ruta al fichero PDF o TIFF.
            output_dir: Directorio de salida.
            format: Formato de las imágenes de salida.
            dpi: DPI para renderizar PDF.

        Returns:
            Lista de rutas de las imágenes generadas.
        """
        path = Path(path)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        pages = ImageLib.load(path)
        ext = f".{format.lower().strip('.')}"
        result: list[Path] = []

        for i, img in enumerate(pages):
            out_path = output_dir / f"page_{i:04d}{ext}"
            ImageLib.save(img, out_path, dpi=dpi)
            result.append(out_path)

        log.info("Split %s: %d páginas → %s", path.name, len(result), output_dir)
        return result

    # ------------------------------------------------------------------
    # Resolución / DPI
    # ------------------------------------------------------------------

    @staticmethod
    def get_dpi(path: str | Path) -> tuple[float, float]:
        """Obtiene los DPI de un fichero de imagen.

        Args:
            path: Ruta al fichero.

        Returns:
            Tupla (dpi_x, dpi_y). Devuelve (72.0, 72.0) si no hay info.
        """
        try:
            with Image.open(str(path)) as img:
                info = img.info.get("dpi", (72.0, 72.0))
                return (float(info[0]), float(info[1]))
        except Exception:
            return (72.0, 72.0)

    @staticmethod
    def resize_to_dpi(
        image: np.ndarray,
        source_dpi: int,
        target_dpi: int,
    ) -> np.ndarray:
        """Redimensiona una imagen cambiando su resolución.

        Args:
            image: Imagen numpy.
            source_dpi: DPI original.
            target_dpi: DPI destino.

        Returns:
            Imagen redimensionada.
        """
        if source_dpi <= 0 or target_dpi <= 0:
            return image
        # DPI fuente inverosímil: asumir 300 (valor estándar de escáner)
        if source_dpi < 10:
            source_dpi = 300
        if source_dpi == target_dpi:
            return image

        scale = target_dpi / source_dpi
        h, w = image.shape[:2]
        new_w = int(w * scale)
        new_h = int(h * scale)

        interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_LANCZOS4
        return cv2.resize(image, (new_w, new_h), interpolation=interpolation)

    # ------------------------------------------------------------------
    # Modo de color
    # ------------------------------------------------------------------

    @staticmethod
    def to_grayscale(image: np.ndarray) -> np.ndarray:
        """Convierte a escala de grises.

        Args:
            image: Imagen numpy (BGR o ya gris).

        Returns:
            Imagen en escala de grises (1 canal).
        """
        if len(image.shape) == 2:
            return image
        if image.shape[2] == 4:
            return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    @staticmethod
    def to_color(image: np.ndarray) -> np.ndarray:
        """Convierte a color (BGR 3 canales).

        Args:
            image: Imagen numpy.

        Returns:
            Imagen en color (3 canales BGR).
        """
        if len(image.shape) == 2:
            return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        if image.shape[2] == 4:
            return cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
        return image

    @staticmethod
    def to_bw(image: np.ndarray, threshold: int = 128) -> np.ndarray:
        """Convierte a blanco y negro (umbralización).

        Args:
            image: Imagen numpy.
            threshold: Umbral (0-255).

        Returns:
            Imagen binaria (1 canal, 0 o 255).
        """
        gray = ImageLib.to_grayscale(image)
        if gray.dtype == bool:
            return gray.astype(np.uint8) * 255
        _, bw = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)
        return bw

    @staticmethod
    def get_color_mode(image: np.ndarray) -> str:
        """Detecta el modo de color de una imagen.

        Returns:
            'color', 'grayscale' o 'bw'.
        """
        if len(image.shape) == 2:
            # Verificar si es binaria (solo 0 y 255)
            unique = np.unique(image)
            if len(unique) <= 2 and all(v in (0, 255) for v in unique):
                return "bw"
            return "grayscale"

        if image.shape[2] >= 3:
            # Verificar si todos los canales son iguales (gris en formato BGR)
            b, g, r = image[:, :, 0], image[:, :, 1], image[:, :, 2]
            if np.array_equal(b, g) and np.array_equal(g, r):
                unique = np.unique(b)
                if len(unique) <= 2 and all(v in (0, 255) for v in unique):
                    return "bw"
                return "grayscale"
            return "color"

        return "grayscale"

    # ------------------------------------------------------------------
    # Internos
    # ------------------------------------------------------------------

    @staticmethod
    def _ndarray_to_pil(image: np.ndarray) -> Image.Image:
        """Convierte ndarray BGR a PIL Image RGB."""
        if len(image.shape) == 2:
            return Image.fromarray(image, mode="L")
        if image.shape[2] == 4:
            rgb = cv2.cvtColor(image, cv2.COLOR_BGRA2RGBA)
            return Image.fromarray(rgb, mode="RGBA")
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        return Image.fromarray(rgb, mode="RGB")

    @staticmethod
    def _load_pdf(path: Path, dpi: int = 300) -> list[np.ndarray]:
        """Extrae cada página de un PDF como imagen."""
        images: list[np.ndarray] = []
        doc = pymupdf.open(str(path))
        try:
            for page_num in range(len(doc)):
                page = doc[page_num]
                pix = page.get_pixmap(dpi=dpi)
                img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                    pix.height,
                    pix.width,
                    pix.n,
                )
                if pix.n == 3:
                    img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
                elif pix.n == 4:
                    img = cv2.cvtColor(img, cv2.COLOR_RGBA2BGRA)
                images.append(img.copy())
        finally:
            doc.close()
        return images

    @staticmethod
    def _load_tiff(path: Path) -> list[np.ndarray]:
        """Carga TIFF (soporta multipágina)."""
        success, frames = cv2.imreadmulti(str(path))
        if success and frames:
            return list(frames)
        img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if img is not None:
            return [img]
        raise ValueError(f"No se pudo leer el TIFF: {path}")

    @staticmethod
    def _resolve_image(item: np.ndarray | str | Path) -> np.ndarray:
        """Resuelve un item a ndarray: carga si es ruta."""
        if isinstance(item, np.ndarray):
            return item
        imgs = ImageLib.load(item)
        if not imgs:
            raise ValueError(f"No se pudo cargar: {item}")
        return imgs[0]
