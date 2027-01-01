"""Image decoders for RAW, HEIF/HEIC, and standard Pillow formats."""

from __future__ import annotations

import struct
import threading
from dataclasses import dataclass
from pathlib import Path

import pillow_heif
import rawpy
from PIL import Image, UnidentifiedImageError

from format_photo.core.contracts import ImageCategory, classify_extension

_heif_lock = threading.Lock()
_heif_registered = False

_HEIF_BRANDS: frozenset[bytes] = frozenset({b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"})
_AVIF_BRANDS: frozenset[bytes] = frozenset({b"avif", b"avis"})
_CRX_BRAND: bytes = b"crx "
_SNIFF_HEADER_SIZE = 32


def ensure_heif_registered() -> None:
    """Register the pillow-heif opener with Pillow once in a thread-safe manner."""
    global _heif_registered
    if _heif_registered:
        return
    with _heif_lock:
        if _heif_registered:
            return
        pillow_heif.register_heif_opener()
        _heif_registered = True


def sniff_image_category(source: Path) -> ImageCategory | None:
    """Infer an unambiguous decoder category from the file's leading magic bytes.

    Returns ``None`` when the header is ambiguous (for example TIFF headers shared by
    standard TIFF and camera RAW formats such as CR2, NEF, DNG, or ARW) or unreadable.
    """
    try:
        with source.open("rb") as handle:
            header = handle.read(_SNIFF_HEADER_SIZE)
    except OSError:
        return None

    if len(header) < 2:
        return None
    if header.startswith(b"\xff\xd8\xff"):
        return ImageCategory.STANDARD
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return ImageCategory.STANDARD
    if header.startswith((b"GIF87a", b"GIF89a")):
        return ImageCategory.STANDARD
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return ImageCategory.STANDARD
    if header.startswith(b"BM"):
        return ImageCategory.STANDARD
    if len(header) >= 12 and header[4:8] == b"ftyp":
        brand = header[8:12]
        if brand in _HEIF_BRANDS:
            return ImageCategory.HEIF
        if brand in _AVIF_BRANDS:
            return ImageCategory.STANDARD
        if brand == _CRX_BRAND:
            return ImageCategory.RAW
    return None


class ImageDecodeError(Exception):
    """Exception raised when an image cannot be decoded into memory."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


@dataclass(frozen=True)
class DecodedImage:
    """In-memory decoded image detached from any open source file handle."""

    image: Image.Image
    exif_bytes: bytes | None
    icc_profile: bytes | None
    category: ImageCategory


def _decode_with_pillow(
    source: Path,
    category: ImageCategory,
    *,
    register_heif: bool,
) -> DecodedImage:
    if register_heif:
        ensure_heif_registered()

    with Image.open(source) as img:
        if getattr(img, "n_frames", 1) > 1:
            img.seek(0)
        img.load()
        raw_exif = img.info.get("exif")
        exif_bytes = raw_exif if isinstance(raw_exif, bytes) else None
        raw_icc = img.info.get("icc_profile")
        icc_profile = raw_icc if isinstance(raw_icc, bytes) else None
        detached = img.copy()

    return DecodedImage(
        image=detached,
        exif_bytes=exif_bytes,
        icc_profile=icc_profile,
        category=category,
    )


def decode_image(source: Path) -> DecodedImage:
    """Decode ``source`` into an independent in-memory Pillow image.

    Inspects leading magic bytes so misnamed exports (such as Google Takeout JPEGs
    carrying a ``.CR2`` extension) decode with Pillow instead of failing in ``rawpy``.
    """
    try:
        exists_as_file = source.is_file()
    except OSError as exc:
        raise ImageDecodeError("decode_error", str(exc)) from exc

    if not exists_as_file:
        raise ImageDecodeError("file_not_found", f"Source image not found: {source}")

    category = classify_extension(source)
    if category is ImageCategory.UNKNOWN:
        raise ImageDecodeError(
            "unsupported_format",
            f"Unsupported image extension: {source.suffix!r}",
        )

    sniffed = sniff_image_category(source)
    effective = sniffed if sniffed is not None else category

    try:
        if effective is ImageCategory.RAW:
            try:
                with rawpy.imread(str(source)) as raw:
                    rgb = raw.postprocess(
                        use_camera_wb=True,
                        no_auto_bright=False,
                        output_bps=8,
                        output_color=rawpy.ColorSpace.sRGB,
                    )
                image = Image.fromarray(rgb, mode="RGB")
                return DecodedImage(
                    image=image,
                    exif_bytes=None,
                    icc_profile=None,
                    category=ImageCategory.RAW,
                )
            except rawpy.LibRawError as raw_exc:
                try:
                    return _decode_with_pillow(
                        source,
                        ImageCategory.STANDARD,
                        register_heif=True,
                    )
                except (
                    OSError,
                    UnidentifiedImageError,
                    Image.DecompressionBombError,
                    SyntaxError,
                    EOFError,
                    struct.error,
                    ValueError,
                ):
                    raise raw_exc from None

        return _decode_with_pillow(
            source,
            effective,
            register_heif=(effective is ImageCategory.HEIF),
        )
    except ImageDecodeError:
        raise
    except (
        OSError,
        rawpy.LibRawError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
        SyntaxError,
        EOFError,
        struct.error,
        ValueError,
    ) as exc:
        raise ImageDecodeError("decode_error", str(exc)) from exc
