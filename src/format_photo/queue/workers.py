"""Adaptive worker sizing and spawn-safe worker entry points."""

from __future__ import annotations

import os
from pathlib import Path

from format_photo.config.models import ImageConfig
from format_photo.core.converter import PngImageConverter

_MAX_WORKERS = 64
_MAX_AUTO_WORKERS = 8


def resolve_worker_count(requested: int | None, item_count: int) -> int:
    """Resolve the effective worker count for a batch of ``item_count`` items."""
    if item_count <= 0:
        return 1
    if requested is not None:
        return max(1, min(requested, item_count, _MAX_WORKERS))
    cpu = os.cpu_count() or 2
    if cpu <= 2:
        return 1
    return min(max(1, cpu - 1), _MAX_AUTO_WORKERS, item_count)


def convert_item_worker(
    source_str: str,
    dest_dir_str: str,
    config_json: str,
    target_override_str: str | None,
) -> str:
    """Top-level Windows-spawn-safe worker converting one image to lossless PNG."""
    config = ImageConfig.model_validate_json(config_json)
    target_override = Path(target_override_str) if target_override_str is not None else None
    result = PngImageConverter().convert(
        Path(source_str),
        Path(dest_dir_str),
        config,
        target_override=target_override,
    )
    return result.model_dump_json()
