"""Atomic lossless PNG converter implementing ImageConverterProtocol."""

from __future__ import annotations

import contextlib
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from format_photo.config.models import CollisionPolicy, ImageConfig
from format_photo.core.contracts import ConversionResult, ImageConverterProtocol
from format_photo.core.decoders import ImageDecodeError, decode_image
from format_photo.core.normalizer import normalize_image


def _elapsed_ms(start: float) -> int:
    return max(0, int((time.perf_counter() - start) * 1000))


def _is_same_file(candidate: Path, source: Path, source_resolved: Path) -> bool:
    if candidate.resolve() == source_resolved:
        return True
    return candidate.exists() and os.path.samefile(candidate, source)


def _resolve_target_path(
    source: Path,
    destination_dir: Path,
    policy: CollisionPolicy,
) -> tuple[Path | None, bool, str | None]:
    """Resolve output PNG path according to ``policy`` while protecting ``source``.

    Returns ``(target_path, skipped, error_code)``:
    - ``(target, False, None)`` -> proceed with writing to ``target``.
    - ``(target, True, None)`` -> skip without writing (``target`` already exists).
    - ``(None, False, error_code)`` -> refuse operation (e.g. ``source_equals_destination``).
    """
    source_resolved = source.resolve()
    base_target = destination_dir / f"{source.stem}.png"

    if policy is CollisionPolicy.SKIP:
        if base_target.exists():
            return base_target, True, None
        return base_target, False, None

    if policy is CollisionPolicy.OVERWRITE:
        if _is_same_file(base_target, source, source_resolved):
            return None, False, "source_equals_destination"
        return base_target, False, None

    candidate = base_target
    counter = 1
    while candidate.exists() or candidate.resolve() == source_resolved:
        candidate = destination_dir / f"{source.stem} ({counter}).png"
        counter += 1
    return candidate, False, None


class PngImageConverter(ImageConverterProtocol):
    """Core lossless PNG converter with atomic file writes and source protection."""

    def convert(
        self,
        source: Path,
        destination_dir: Path,
        config: ImageConfig,
        *,
        target_override: Path | None = None,
    ) -> ConversionResult:
        """Convert ``source`` to a lossless PNG file inside ``destination_dir``.

        When ``target_override`` is supplied (for example, pre-reserved by parallel
        queue workers to avoid RAW+JPEG same-stem races), original-file protection
        and ``CollisionPolicy.SKIP`` are still enforced.
        """
        start = time.perf_counter()
        source_bytes = 0

        try:
            if not source.is_file():
                return ConversionResult(
                    source=source,
                    succeeded=False,
                    error_code="file_not_found",
                    error_message=f"Source image not found: {source}",
                    duration_ms=_elapsed_ms(start),
                )

            source_bytes = source.stat().st_size
            if target_override is not None:
                source_resolved = source.resolve()
                if _is_same_file(target_override, source, source_resolved):
                    if config.collision_policy is CollisionPolicy.SKIP:
                        target, skipped, error_code = target_override, True, None
                    else:
                        target, skipped, error_code = None, False, "source_equals_destination"
                elif config.collision_policy is CollisionPolicy.SKIP and target_override.exists():
                    target, skipped, error_code = target_override, True, None
                else:
                    target, skipped, error_code = target_override, False, None
            else:
                target, skipped, error_code = _resolve_target_path(
                    source,
                    destination_dir,
                    config.collision_policy,
                )
            if error_code is not None:
                return ConversionResult(
                    source=source,
                    succeeded=False,
                    error_code=error_code,
                    error_message="Refusing to overwrite the source image file.",
                    source_bytes=source_bytes,
                    duration_ms=_elapsed_ms(start),
                )
            if target is None:
                return ConversionResult(
                    source=source,
                    succeeded=False,
                    error_code="io_error",
                    error_message="Could not resolve a destination file path.",
                    source_bytes=source_bytes,
                    duration_ms=_elapsed_ms(start),
                )
            if skipped:
                return ConversionResult(
                    source=source,
                    destination=target,
                    succeeded=True,
                    skipped=True,
                    source_bytes=source_bytes,
                    output_bytes=target.stat().st_size,
                    duration_ms=_elapsed_ms(start),
                )

            decoded = decode_image(source)
            normalized = normalize_image(decoded, config)

            destination_dir.mkdir(parents=True, exist_ok=True)
            save_kwargs: dict[str, Any] = {
                "format": "PNG",
                "compress_level": config.compress_level,
                "optimize": config.optimize_png,
            }
            if normalized.exif_bytes:
                save_kwargs["exif"] = normalized.exif_bytes
            else:
                normalized.image.info.pop("exif", None)
            if normalized.icc_profile:
                save_kwargs["icc_profile"] = normalized.icc_profile
            else:
                normalized.image.info.pop("icc_profile", None)

            tmp_path: Path | None = None
            output_bytes = 0
            try:
                with tempfile.NamedTemporaryFile(
                    mode="wb",
                    dir=destination_dir,
                    prefix=".fp-",
                    suffix=".tmp",
                    delete=False,
                ) as tmp:
                    tmp_path = Path(tmp.name)
                    normalized.image.save(tmp, **save_kwargs)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                output_bytes = tmp_path.stat().st_size
                os.replace(tmp_path, target)
                tmp_path = None
            finally:
                if tmp_path is not None:
                    with contextlib.suppress(OSError):
                        tmp_path.unlink(missing_ok=True)

            return ConversionResult(
                source=source,
                destination=target,
                succeeded=True,
                skipped=False,
                source_bytes=source_bytes,
                output_bytes=output_bytes,
                width=normalized.image.width,
                height=normalized.image.height,
                duration_ms=_elapsed_ms(start),
            )
        except ImageDecodeError as exc:
            return ConversionResult(
                source=source,
                succeeded=False,
                error_code=exc.error_code,
                error_message=exc.message,
                source_bytes=source_bytes,
                duration_ms=_elapsed_ms(start),
            )
        except PermissionError as exc:
            return ConversionResult(
                source=source,
                succeeded=False,
                error_code="permission_denied",
                error_message=str(exc),
                source_bytes=source_bytes,
                duration_ms=_elapsed_ms(start),
            )
        except (OSError, RuntimeError) as exc:
            return ConversionResult(
                source=source,
                succeeded=False,
                error_code="io_error",
                error_message=str(exc),
                source_bytes=source_bytes,
                duration_ms=_elapsed_ms(start),
            )
