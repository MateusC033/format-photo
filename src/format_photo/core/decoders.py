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


def decode_image(source: Path) -> DecodedImage:
    """Decode ``source`` into an independent in-memory Pillow image."""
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

    try:
        if category is ImageCategory.RAW:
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

        if category is ImageCategory.HEIF:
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
