"""Contracts for resumable jobs, progress events, and the event bus."""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from format_photo.config.models import ImageConfig

_logger = logging.getLogger(__name__)


class JobStatus(StrEnum):
    """Lifecycle states of a conversion job."""

    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    INTERRUPTED = "interrupted"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    CANCELLED = "cancelled"


class ItemStatus(StrEnum):
    """Lifecycle states of an individual item within a job."""

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    SKIPPED = "skipped"
    FAILED = "failed"


_COMPLETED_ITEM_STATUSES: frozenset[ItemStatus] = frozenset({ItemStatus.DONE, ItemStatus.SKIPPED})


class JobItem(BaseModel):
    """Checkpoint state for a single image within a conversion job.

    ``updated_at`` is expected to be a UTC-aware ``datetime`` when set.
    ``completed`` must be ``True`` if and only if ``status`` is ``DONE`` or ``SKIPPED``.
    """

    model_config = ConfigDict(extra="forbid")

    source: Path
    destination: Path | None = None
    completed: bool = False
    status: ItemStatus = ItemStatus.PENDING
    source_bytes: int = Field(default=0, ge=0)
    output_bytes: int = Field(default=0, ge=0)
    error_code: str | None = None
    error_message: str | None = None
    updated_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_completed_matches_status(self) -> JobItem:
        expected = self.status in _COMPLETED_ITEM_STATUSES
        if self.completed != expected:
            raise ValueError(
                f"Inconsistent JobItem state: completed={self.completed} "
                f"is invalid for status={self.status.value!r}."
            )
        return self


class JobRecord(BaseModel):
    """Serializable checkpoint record for a resumable conversion job.

    ``created_at`` and ``updated_at`` are expected to be UTC-aware ``datetime`` values.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(default=1, ge=1)
    job_id: str = Field(min_length=1, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
    destination_dir: Path
    config: ImageConfig
    status: JobStatus = JobStatus.PENDING
    items: list[JobItem] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    @field_validator("job_id")
    @classmethod
    def _reject_parent_traversal(cls, value: str) -> str:
        if ".." in value:
            raise ValueError("job_id must not contain '..'.")
        return value

    @property
    def total_count(self) -> int:
        """Return total number of items recorded in the job."""
        return len(self.items)

    @property
    def completed_count(self) -> int:
        """Return number of items marked as completed."""
        return sum(1 for item in self.items if item.completed)

    @property
    def pending_count(self) -> int:
        """Return number of items not yet completed (PENDING, interrupted RUNNING, FAILED)."""
        return sum(1 for item in self.items if not item.completed)

    @property
    def failed_count(self) -> int:
        """Return number of items whose status is FAILED."""
        return sum(1 for item in self.items if item.status == ItemStatus.FAILED)

    @property
    def pending_items(self) -> list[JobItem]:
        """Return items not yet completed (includes PENDING, interrupted RUNNING, and FAILED)."""
        return [item for item in self.items if not item.completed]


class EventKind(StrEnum):
    """Kinds of progress events emitted across scanning, thumbnails, and jobs."""

    FOLDER_SCAN_STARTED = "folder_scan_started"
    FOLDER_SCAN_PROGRESS = "folder_scan_progress"
    FOLDER_SCAN_COMPLETED = "folder_scan_completed"
    THUMBNAIL_BATCH_STARTED = "thumbnail_batch_started"
    THUMBNAIL_READY = "thumbnail_ready"
    THUMBNAIL_FAILED = "thumbnail_failed"
    THUMBNAIL_BATCH_COMPLETED = "thumbnail_batch_completed"
    JOB_CREATED = "job_created"
    JOB_STARTED = "job_started"
    JOB_RESUMED = "job_resumed"
    ITEM_STARTED = "item_started"
    ITEM_COMPLETED = "item_completed"
    ITEM_FAILED = "item_failed"
    JOB_PAUSED = "job_paused"
    JOB_COMPLETED = "job_completed"


class ProgressEvent(BaseModel):
    """Immutable progress notification published on ProgressEventBus.

    ``timestamp`` is expected to be a UTC-aware ``datetime``. ``detail`` must contain
    JSON-serializable values and must be treated as read-only by event listeners.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: EventKind
    timestamp: datetime
    job_id: str | None = None
    current: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)
    path: Path | None = None
    message_key: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


EventListener = Callable[[ProgressEvent], None]


class ProgressEventBus:
    """Thread-safe publish/subscribe bus for ProgressEvent notifications."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._listeners: list[EventListener] = []

    def subscribe(self, listener: EventListener) -> None:
        """Register a listener, ignoring duplicate registrations."""
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def unsubscribe(self, listener: EventListener) -> None:
        """Unregister a listener if present (idempotent)."""
        with self._lock, contextlib.suppress(ValueError):
            self._listeners.remove(listener)

    def emit(self, event: ProgressEvent) -> None:
        """Publish an event to a snapshot of listeners outside the lock."""
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                _logger.exception("Progress event listener failed for event %s", event.kind)
