"""Lightweight thumbnail generation and caching service."""

from __future__ import annotations

import contextlib
import io
import os
import struct
import tempfile
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import rawpy
from PIL import Image, ImageOps, UnidentifiedImageError

from format_photo.core.contracts import ImageCategory, classify_extension
from format_photo.core.decoders import ensure_heif_registered, sniff_image_category
from format_photo.queue.contracts import EventKind, ProgressEvent, ProgressEventBus
from format_photo.thumbnails.cache import (
    cache_path_for,
    compute_cache_key,
    default_cache_dir,
)
from format_photo.thumbnails.contracts import ThumbnailResult

_MIN_THUMBNAIL_SIZE = 64
_MAX_THUMBNAIL_SIZE = 1024
_MAX_BATCH_WORKERS = 8
_JPEG_BACKGROUND_RGB = (32, 32, 32)
_WEBP_QUALITY = 75
_JPEG_QUALITY = 78


def _validate_params(size: int, fmt: str) -> None:
    """Validate requested thumbnail maximum dimension and output format."""
    if isinstance(size, bool) or not (_MIN_THUMBNAIL_SIZE <= size <= _MAX_THUMBNAIL_SIZE):
        raise ValueError(
            f"Thumbnail size must be between {_MIN_THUMBNAIL_SIZE} and "
            f"{_MAX_THUMBNAIL_SIZE}, got {size!r}."
        )
    if fmt not in ("webp", "jpeg"):
        raise ValueError(f"Thumbnail format must be 'webp' or 'jpeg', got {fmt!r}.")


def _elapsed_ms(start: float) -> int:
    return max(0, int((time.perf_counter() - start) * 1000))


def _read_cached_dimensions(cached: Path) -> tuple[int, int] | None:
    """Return ``(width, height)`` for a readable non-empty cached thumbnail, else None."""
    try:
        if not cached.is_file() or cached.stat().st_size <= 0:
            return None
        with Image.open(cached) as img:
            width, height = img.size
    except (OSError, UnidentifiedImageError, ValueError, SyntaxError):
        return None
    if width < 1 or height < 1:
        return None
    return (width, height)


def _postprocess_raw_half_size(raw: rawpy.RawPy) -> Image.Image:
    rgb = raw.postprocess(half_size=True, use_camera_wb=True, output_bps=8)
    return Image.fromarray(rgb)


def _load_raw_preview(source: Path) -> Image.Image:
    with rawpy.imread(str(source)) as raw:
        try:
            thumb = raw.extract_thumb()
        except (rawpy.LibRawNoThumbnailError, rawpy.LibRawUnsupportedThumbnailError):
            return _postprocess_raw_half_size(raw)

        if thumb.format == rawpy.ThumbFormat.JPEG and isinstance(thumb.data, bytes):
            with Image.open(io.BytesIO(thumb.data)) as thumb_img:
                thumb_img.load()
                return thumb_img.copy()
        if thumb.format == rawpy.ThumbFormat.BITMAP and not isinstance(thumb.data, bytes):
            return Image.fromarray(thumb.data)
        return _postprocess_raw_half_size(raw)


def _load_pillow_preview(source: Path, size: int, *, is_heif: bool) -> Image.Image:
    if is_heif:
        ensure_heif_registered()
    with Image.open(source) as img:
        if getattr(img, "is_animated", False) or getattr(img, "n_frames", 1) > 1:
            img.seek(0)
        if img.format == "JPEG":
            img.draft("RGB", (size, size))
        img.load()
        return img.copy()


def _prepare_mode(image: Image.Image, fmt: Literal["webp", "jpeg"]) -> Image.Image:
    has_alpha = image.mode in ("RGBA", "LA", "PA") or (
        image.mode == "P" and "transparency" in image.info
    )
    if fmt == "jpeg":
        if image.mode == "RGB":
            return image
        if has_alpha:
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, _JPEG_BACKGROUND_RGB)
            background.paste(rgba, mask=rgba.getchannel("A"))
            return background
        return image.convert("RGB")

    if image.mode in ("RGB", "RGBA"):
        return image
    if has_alpha:
        return image.convert("RGBA")
    return image.convert("RGB")


def _write_thumbnail_atomic(
    image: Image.Image,
    destination: Path,
    fmt: Literal["webp", "jpeg"],
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=destination.parent,
            prefix=".fp-thumb-",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            if fmt == "webp":
                image.save(tmp_file, format="WEBP", quality=_WEBP_QUALITY, method=0)
            else:
                image.save(tmp_file, format="JPEG", quality=_JPEG_QUALITY, optimize=False)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, destination)
    except BaseException:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)
        raise


def _emit_event(
    event_bus: ProgressEventBus | None,
    kind: EventKind,
    *,
    current: int,
    total: int,
    path: Path | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    if event_bus is None:
        return
    event_bus.emit(
        ProgressEvent(
            kind=kind,
            timestamp=datetime.now(UTC),
            current=current,
            total=total,
            path=path,
            detail={} if detail is None else detail,
        )
    )


class ThumbnailService:
    """Service that extracts, caches, and batches WebP/JPEG thumbnails."""

    def __init__(self, cache_dir: Path | None = None) -> None:
        self._cache_dir = cache_dir if cache_dir is not None else default_cache_dir()

    @property
    def cache_dir(self) -> Path:
        """Return the root directory used for cached thumbnails."""
        return self._cache_dir

    def get_or_create(
        self,
        source: Path,
        size: int = 256,
        fmt: Literal["webp", "jpeg"] = "webp",
    ) -> ThumbnailResult:
        """Return a cached or newly generated WebP/JPEG thumbnail."""
        _validate_params(size, fmt)
        start = time.perf_counter()

        try:
            if not source.is_file():
                return ThumbnailResult(
                    source=source,
                    thumbnail_path=None,
                    cache_hit=False,
                    duration_ms=_elapsed_ms(start),
                    error_message=f"Source image not found: {source}",
                )

            stat = source.stat()
            key = compute_cache_key(source, stat.st_size, stat.st_mtime_ns, size, fmt)
            cached = cache_path_for(self._cache_dir, key, fmt)

            cached_dims = _read_cached_dimensions(cached)
            if cached_dims is not None:
                return ThumbnailResult(
                    source=source,
                    thumbnail_path=cached,
                    cache_hit=True,
                    width=cached_dims[0],
                    height=cached_dims[1],
                    duration_ms=_elapsed_ms(start),
                )

            category = classify_extension(source)
            if category is ImageCategory.UNKNOWN:
                return ThumbnailResult(
                    source=source,
                    thumbnail_path=None,
                    cache_hit=False,
                    duration_ms=_elapsed_ms(start),
                    error_message=f"Unsupported format: {source.suffix}",
                )

            sniffed = sniff_image_category(source)
            effective = sniffed if sniffed is not None else category

            if effective is ImageCategory.RAW:
                try:
                    preview = _load_raw_preview(source)
                except rawpy.LibRawError as raw_exc:
                    try:
                        preview = _load_pillow_preview(source, size, is_heif=True)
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
            else:
                preview = _load_pillow_preview(
                    source,
                    size,
                    is_heif=(effective is ImageCategory.HEIF),
                )

            oriented = ImageOps.exif_transpose(preview)
            prepared = _prepare_mode(oriented, fmt)
            prepared.thumbnail((size, size), Image.Resampling.BILINEAR)
            _write_thumbnail_atomic(prepared, cached, fmt)

            return ThumbnailResult(
                source=source,
                thumbnail_path=cached,
                cache_hit=False,
                width=prepared.width,
                height=prepared.height,
                duration_ms=_elapsed_ms(start),
            )
        except (
            OSError,
            rawpy.LibRawError,
            UnidentifiedImageError,
            Image.DecompressionBombError,
            SyntaxError,
            EOFError,
            struct.error,
            RuntimeError,
            ValueError,
        ) as exc:
            return ThumbnailResult(
                source=source,
                thumbnail_path=None,
                cache_hit=False,
                duration_ms=_elapsed_ms(start),
                error_message=str(exc),
            )

    def generate_batch(
        self,
        sources: Sequence[Path],
        *,
        size: int = 256,
        fmt: Literal["webp", "jpeg"] = "webp",
        event_bus: ProgressEventBus | None = None,
        max_workers: int | None = None,
    ) -> list[ThumbnailResult]:
        """Generate thumbnails for multiple sources concurrently, preserving input order."""
        _validate_params(size, fmt)
        if max_workers is not None and (isinstance(max_workers, bool) or max_workers < 1):
            raise ValueError(f"max_workers must be >= 1, got {max_workers!r}.")

        total = len(sources)
        _emit_event(event_bus, EventKind.THUMBNAIL_BATCH_STARTED, current=0, total=total)
        if total == 0:
            _emit_event(event_bus, EventKind.THUMBNAIL_BATCH_COMPLETED, current=0, total=0)
            return []

        default_workers = os.cpu_count() or 2
        requested_workers = default_workers if max_workers is None else max_workers
        worker_count = min(requested_workers, _MAX_BATCH_WORKERS, total)

        results: list[ThumbnailResult | None] = [None] * total
        completed = 0
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = {
                executor.submit(self.get_or_create, source, size, fmt): index
                for index, source in enumerate(sources)
            }
            for future in as_completed(futures):
                index = futures[future]
                result = future.result()
                results[index] = result
                completed += 1
                if result.thumbnail_path is not None:
                    kind = EventKind.THUMBNAIL_READY
                    detail: dict[str, Any] = {"thumbnail_path": str(result.thumbnail_path)}
                else:
                    kind = EventKind.THUMBNAIL_FAILED
                    detail = (
                        {"error_message": result.error_message}
                        if result.error_message is not None
                        else {}
                    )
                _emit_event(
                    event_bus,
                    kind,
                    current=completed,
                    total=total,
                    path=result.source,
                    detail=detail,
                )

        _emit_event(event_bus, EventKind.THUMBNAIL_BATCH_COMPLETED, current=total, total=total)
        return [item for item in results if item is not None]
