"""Resumable job queue, checkpoint recorder, and adaptive worker pool."""

from format_photo.queue.contracts import (
    EventKind,
    EventListener,
    ItemStatus,
    JobItem,
    JobRecord,
    JobStatus,
    ProgressEvent,
    ProgressEventBus,
)
from format_photo.queue.journal import JOBS_DIR_ENV_VAR, JobJournal, default_jobs_dir
from format_photo.queue.manager import ConversionQueueManager
from format_photo.queue.workers import (
    DEFAULT_MAX_ITEMS_PER_TASK,
    DEFAULT_TARGET_BYTES_PER_TASK,
    MAX_TASK_MARKERS,
    WorkloadPlan,
    WorkloadTask,
    convert_item_worker,
    measure_source_bytes,
    plan_items_workload,
    plan_workload,
    resolve_worker_count,
)

__all__ = [
    "DEFAULT_MAX_ITEMS_PER_TASK",
    "DEFAULT_TARGET_BYTES_PER_TASK",
    "JOBS_DIR_ENV_VAR",
    "MAX_TASK_MARKERS",
    "ConversionQueueManager",
    "EventKind",
    "EventListener",
    "ItemStatus",
    "JobItem",
    "JobJournal",
    "JobRecord",
    "JobStatus",
    "ProgressEvent",
    "ProgressEventBus",
    "WorkloadPlan",
    "WorkloadTask",
    "convert_item_worker",
    "default_jobs_dir",
    "measure_source_bytes",
    "plan_items_workload",
    "plan_workload",
    "resolve_worker_count",
]
