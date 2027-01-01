"""Adaptive worker sizing, workload partitioning, and spawn-safe worker entry points."""

from __future__ import annotations

import math
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from format_photo.config.models import ImageConfig
from format_photo.core.converter import PngImageConverter
from format_photo.queue.contracts import JobItem

_MAX_WORKERS = 64
_MAX_AUTO_WORKERS = 8

DEFAULT_MAX_ITEMS_PER_TASK = 8
DEFAULT_TARGET_BYTES_PER_TASK = 24 * 1024 * 1024
MAX_TASK_MARKERS = 64
_LIGHT_AVG_BYTES = 3 * 1024 * 1024
_HEAVY_AVG_BYTES = 15 * 1024 * 1024


class WorkloadTask(BaseModel):
    """Logical task marker grouping one or more batch items."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: int = Field(ge=1)
    item_indices: tuple[int, ...] = Field(min_length=1)
    total_bytes: int = Field(ge=0)
    item_count: int = Field(ge=1)


class WorkloadPlan(BaseModel):
    """Workload-aware task-marker partition paired with CPU-bounded worker sizing."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    total_items: int = Field(ge=0)
    total_bytes: int = Field(ge=0)
    task_count: int = Field(ge=0)
    active_workers: int = Field(ge=1)
    auto_workers: bool
    size_tier: Literal["empty", "light", "medium", "heavy"]
    tasks: tuple[WorkloadTask, ...]


def measure_source_bytes(path: Path, recorded_bytes: int = 0) -> int:
    """Return ``recorded_bytes`` if positive, otherwise safely stat ``path``."""
    if recorded_bytes > 0:
        return recorded_bytes
    try:
        return path.stat().st_size
    except OSError:
        return 0


def plan_workload(
    item_sizes: Sequence[int],
    *,
    requested_workers: int | None = None,
    cpu_count: int | None = None,
    max_items_per_task: int = DEFAULT_MAX_ITEMS_PER_TASK,
    target_bytes_per_task: int = DEFAULT_TARGET_BYTES_PER_TASK,
    max_tasks: int = MAX_TASK_MARKERS,
) -> WorkloadPlan:
    """Partition ``item_sizes`` into byte-balanced task markers and bound active workers."""
    if max_items_per_task < 1:
        raise ValueError("max_items_per_task must be >= 1.")
    if target_bytes_per_task < 1:
        raise ValueError("target_bytes_per_task must be >= 1.")
    if max_tasks < 1:
        raise ValueError("max_tasks must be >= 1.")
    if any(size < 0 for size in item_sizes):
        raise ValueError("All item sizes must be >= 0.")

    total_items = len(item_sizes)
    if total_items == 0:
        return WorkloadPlan(
            total_items=0,
            total_bytes=0,
            task_count=0,
            active_workers=1,
            auto_workers=requested_workers is None,
            size_tier="empty",
            tasks=(),
        )

    total_bytes = sum(item_sizes)
    count_pressure = math.ceil(total_items / max_items_per_task)
    size_pressure = total_bytes // target_bytes_per_task
    task_count = max(1, min(total_items, max_tasks, count_pressure + size_pressure))

    bucket_bytes = [0] * task_count
    bucket_indices: list[list[int]] = [[] for _ in range(task_count)]

    ordered_items = sorted(enumerate(item_sizes), key=lambda entry: (-entry[1], entry[0]))
    for idx, size in ordered_items:
        target_bucket = min(
            range(task_count),
            key=lambda b: (bucket_bytes[b], len(bucket_indices[b]), b),
        )
        bucket_indices[target_bucket].append(idx)
        bucket_bytes[target_bucket] += size

    raw_buckets = [
        (sorted(indices), total)
        for indices, total in zip(bucket_indices, bucket_bytes, strict=True)
    ]
    raw_buckets.sort(key=lambda bucket: bucket[0][0])

    tasks = tuple(
        WorkloadTask(
            task_id=task_id,
            item_indices=tuple(indices),
            total_bytes=total,
            item_count=len(indices),
        )
        for task_id, (indices, total) in enumerate(raw_buckets, start=1)
    )

    if requested_workers is not None:
        auto_workers = False
        active_workers = resolve_worker_count(requested_workers, total_items)
    else:
        auto_workers = True
        detected_cpu = os.cpu_count() if cpu_count is None else cpu_count
        cpu = detected_cpu if detected_cpu is not None and detected_cpu > 0 else 2
        cpu_capacity = 1 if cpu <= 2 else min(max(1, cpu - 1), _MAX_AUTO_WORKERS)
        active_workers = max(1, min(cpu_capacity, task_count, total_items))

    avg_bytes = total_bytes / total_items
    size_tier: Literal["light", "medium", "heavy"]
    if avg_bytes < _LIGHT_AVG_BYTES:
        size_tier = "light"
    elif avg_bytes < _HEAVY_AVG_BYTES:
        size_tier = "medium"
    else:
        size_tier = "heavy"

    return WorkloadPlan(
        total_items=total_items,
        total_bytes=total_bytes,
        task_count=task_count,
        active_workers=active_workers,
        auto_workers=auto_workers,
        size_tier=size_tier,
        tasks=tasks,
    )


def plan_items_workload(
    items: Sequence[JobItem],
    *,
    requested_workers: int | None = None,
    cpu_count: int | None = None,
) -> WorkloadPlan:
    """Compute a ``WorkloadPlan`` from ``JobItem`` entries using recorded or on-disk sizes."""
    sizes = [measure_source_bytes(item.source, item.source_bytes) for item in items]
    return plan_workload(sizes, requested_workers=requested_workers, cpu_count=cpu_count)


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
