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
from format_photo.queue.workers import convert_item_worker, resolve_worker_count

__all__ = [
    "JOBS_DIR_ENV_VAR",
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
    "convert_item_worker",
    "default_jobs_dir",
    "resolve_worker_count",
]
