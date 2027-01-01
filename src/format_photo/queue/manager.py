"""Resumable conversion queue manager with partitioned logical lanes."""

from __future__ import annotations

import inspect
import logging
import multiprocessing
import os
import threading
import uuid
from collections.abc import Mapping, Sequence
from concurrent.futures import (
    FIRST_COMPLETED,
    Executor,
    Future,
    ProcessPoolExecutor,
    ThreadPoolExecutor,
    wait,
)
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from format_photo.config.models import CollisionPolicy, ImageConfig
from format_photo.core.contracts import ConversionResult, ImageConverterProtocol
from format_photo.core.converter import PngImageConverter
from format_photo.queue.contracts import (
    EventKind,
    ItemStatus,
    JobItem,
    JobRecord,
    JobStatus,
    ProgressEvent,
    ProgressEventBus,
)
from format_photo.queue.journal import JobJournal
from format_photo.queue.workers import (
    WorkloadPlan,
    convert_item_worker,
    measure_source_bytes,
    plan_items_workload,
)
from format_photo.thumbnails.contracts import ThumbnailResult, ThumbnailServiceProtocol
from format_photo.thumbnails.service import ThumbnailService

_THUMBNAIL_LANE = "thumbnails"
_logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _generate_job_id() -> str:
    stamp = _utc_now().strftime("%Y%m%d-%H%M%S")
    return f"job-{stamp}-{uuid.uuid4().hex[:8]}"


def _norm_path_key(path: Path) -> str:
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        resolved = path
    return os.path.normcase(str(resolved))


def _converter_accepts_target_override(converter: ImageConverterProtocol) -> bool:
    if isinstance(converter, PngImageConverter):
        return True
    try:
        signature = inspect.signature(converter.convert)
    except (TypeError, ValueError):
        return False
    if "target_override" in signature.parameters:
        return True
    return any(
        param.kind is inspect.Parameter.VAR_KEYWORD for param in signature.parameters.values()
    )


def _reserve_targets(
    items: Sequence[JobItem],
    pending_indices: Sequence[int],
    destination_dir: Path,
    policy: CollisionPolicy,
) -> dict[int, Path | None]:
    """Pre-reserve collision-free output paths for pending items in a batch."""
    reserved: set[str] = {
        _norm_path_key(item.destination)
        for item in items
        if item.completed and item.destination is not None
    }
    targets: dict[int, Path | None] = {}

    for idx in pending_indices:
        source = items[idx].source
        base_target = destination_dir / f"{source.stem}.png"

        if policy is CollisionPolicy.RENAME:
            source_key = _norm_path_key(source)
            candidate = base_target
            counter = 1
            while (
                candidate.exists()
                or _norm_path_key(candidate) == source_key
                or _norm_path_key(candidate) in reserved
            ):
                candidate = destination_dir / f"{source.stem} ({counter}).png"
                counter += 1
            reserved.add(_norm_path_key(candidate))
            targets[idx] = candidate
        else:
            reserved.add(_norm_path_key(base_target))
            targets[idx] = base_target

    return targets


def _has_target_collisions(targets: dict[int, Path | None]) -> bool:
    keys = [_norm_path_key(path) for path in targets.values() if path is not None]
    return len(keys) != len(set(keys))


def _stop_reason(
    pause_event: threading.Event | None,
    cancel_event: threading.Event | None,
) -> Literal["cancel", "pause"] | None:
    if cancel_event is not None and cancel_event.is_set():
        return "cancel"
    if pause_event is not None and pause_event.is_set():
        return "pause"
    return None


def _task_detail(
    index_to_task_id: Mapping[int, int] | None,
    idx: int,
    task_count: int | None,
) -> dict[str, Any]:
    if index_to_task_id is None or task_count is None:
        return {}
    task_id = index_to_task_id.get(idx)
    if task_id is None:
        return {}
    return {"task_id": task_id, "task_count": task_count}


class ConversionQueueManager:
    """Coordinates resumable PNG conversion jobs and a separate thumbnail lane."""

    def __init__(
        self,
        *,
        journal: JobJournal | None = None,
        converter: ImageConverterProtocol | None = None,
        thumbnail_service: ThumbnailServiceProtocol | None = None,
        event_bus: ProgressEventBus | None = None,
    ) -> None:
        self._journal = journal if journal is not None else JobJournal()
        self._custom_converter = converter
        self._thumbnail_service: ThumbnailServiceProtocol = (
            thumbnail_service if thumbnail_service is not None else ThumbnailService()
        )
        self._event_bus = event_bus if event_bus is not None else ProgressEventBus()
        self._lock = threading.RLock()
        self._active_queues: dict[str, list[Path]] = {}
        self._thumbnail_lane_depth = 0

    @property
    def journal(self) -> JobJournal:
        """Return the persistent job journal used by this manager."""
        return self._journal

    @property
    def event_bus(self) -> ProgressEventBus:
        """Return the progress event bus published to by this manager."""
        return self._event_bus

    def active_lane_names(self) -> list[str]:
        """Return a snapshot of currently active logical queue lane names."""
        with self._lock:
            return list(self._active_queues)

    def _emit(
        self,
        kind: EventKind,
        *,
        job_id: str | None = None,
        current: int = 0,
        total: int = 0,
        path: Path | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        self._event_bus.emit(
            ProgressEvent(
                kind=kind,
                timestamp=_utc_now(),
                job_id=job_id,
                current=current,
                total=total,
                path=path,
                detail=detail if detail is not None else {},
            )
        )

    def _invoke_converter(
        self,
        converter: ImageConverterProtocol,
        source: Path,
        destination_dir: Path,
        config: ImageConfig,
        target_override: Path | None,
        *,
        pass_target_override: bool,
    ) -> ConversionResult:
        if isinstance(converter, PngImageConverter):
            return converter.convert(
                source,
                destination_dir,
                config,
                target_override=target_override,
            )
        if pass_target_override:
            return cast(
                ConversionResult,
                cast(Any, converter).convert(
                    source,
                    destination_dir,
                    config,
                    target_override=target_override,
                ),
            )
        return converter.convert(source, destination_dir, config)

    def plan_job_workload(self, record: JobRecord, *, pending_only: bool = True) -> WorkloadPlan:
        """Compute a workload task-marker plan for ``record``."""
        items = record.pending_items if pending_only else record.items
        return plan_items_workload(items, requested_workers=record.config.workers)

    def _apply_result(
        self,
        record: JobRecord,
        idx: int,
        result: ConversionResult,
        processed_count: int,
        *,
        index_to_task_id: Mapping[int, int] | None = None,
        task_count: int | None = None,
    ) -> None:
        now = _utc_now()
        source = record.items[idx].source
        if result.succeeded:
            status = ItemStatus.SKIPPED if result.skipped else ItemStatus.DONE
            updated = JobItem(
                source=source,
                destination=result.destination,
                completed=True,
                status=status,
                source_bytes=result.source_bytes,
                output_bytes=result.output_bytes,
                updated_at=now,
            )
            event_kind = EventKind.ITEM_COMPLETED
            detail: dict[str, Any] = {"status": status.value}
        else:
            updated = JobItem(
                source=source,
                destination=None,
                completed=False,
                status=ItemStatus.FAILED,
                source_bytes=result.source_bytes,
                output_bytes=0,
                error_code=result.error_code,
                error_message=result.error_message,
                updated_at=now,
            )
            event_kind = EventKind.ITEM_FAILED
            detail = {"status": ItemStatus.FAILED.value}
            if result.error_code is not None:
                detail["error_code"] = result.error_code

        detail.update(_task_detail(index_to_task_id, idx, task_count))
        record.items[idx] = updated
        record.updated_at = now
        self._journal.save(record)
        self._emit(
            event_kind,
            job_id=record.job_id,
            current=processed_count,
            total=record.total_count,
            path=source,
            detail=detail,
        )

    def _failure_from_exception(self, source: Path, exc: Exception) -> ConversionResult:
        return ConversionResult(
            source=source,
            succeeded=False,
            error_code="worker_error",
            error_message=str(exc) or exc.__class__.__name__,
        )

    def create_job(
        self,
        sources: Sequence[Path],
        destination_dir: Path,
        config: ImageConfig,
        *,
        job_id: str | None = None,
    ) -> JobRecord:
        """Create and persist a new pending conversion job with deduplicated sources."""
        resolved_job_id = _generate_job_id() if job_id is None else job_id
        if resolved_job_id == _THUMBNAIL_LANE:
            raise ValueError(f"job_id {_THUMBNAIL_LANE!r} is reserved for the thumbnail lane.")

        seen: set[str] = set()
        items: list[JobItem] = []
        for source in sources:
            key = _norm_path_key(source)
            if key in seen:
                continue
            seen.add(key)
            items.append(JobItem(source=source, source_bytes=measure_source_bytes(source)))

        now = _utc_now()
        record = JobRecord(
            job_id=resolved_job_id,
            destination_dir=destination_dir,
            config=config.model_copy(deep=True),
            status=JobStatus.PENDING,
            items=items,
            created_at=now,
            updated_at=now,
        )
        self._journal.save(record)
        self._emit(
            EventKind.JOB_CREATED,
            job_id=record.job_id,
            current=0,
            total=record.total_count,
        )
        return record

    def _execute_sequential(
        self,
        record: JobRecord,
        pending_indices: Sequence[int],
        targets: dict[int, Path | None],
        converter: ImageConverterProtocol,
        pass_target_override: bool,
        *,
        processed_count: int,
        pause_event: threading.Event | None,
        cancel_event: threading.Event | None,
        index_to_task_id: Mapping[int, int] | None = None,
        task_count: int | None = None,
    ) -> Literal["cancel", "pause"] | None:
        stop: Literal["cancel", "pause"] | None = None
        for idx in pending_indices:
            stop = _stop_reason(pause_event, cancel_event)
            if stop is not None:
                break
            source = record.items[idx].source
            self._emit(
                EventKind.ITEM_STARTED,
                job_id=record.job_id,
                current=processed_count,
                total=record.total_count,
                path=source,
                detail=_task_detail(index_to_task_id, idx, task_count),
            )
            try:
                result = self._invoke_converter(
                    converter,
                    source,
                    record.destination_dir,
                    record.config,
                    targets[idx],
                    pass_target_override=pass_target_override,
                )
            except Exception as exc:
                result = self._failure_from_exception(source, exc)
            processed_count += 1
            self._apply_result(
                record,
                idx,
                result,
                processed_count,
                index_to_task_id=index_to_task_id,
                task_count=task_count,
            )
        return stop

    def _execute_parallel(
        self,
        record: JobRecord,
        pending_indices: Sequence[int],
        targets: dict[int, Path | None],
        worker_count: int,
        *,
        use_processes: bool,
        converter: ImageConverterProtocol,
        pass_target_override: bool,
        processed_count: int,
        pause_event: threading.Event | None,
        cancel_event: threading.Event | None,
        index_to_task_id: Mapping[int, int] | None = None,
        task_count: int | None = None,
    ) -> Literal["cancel", "pause"] | None:
        config_json = record.config.model_dump_json()
        pending_iter = iter(pending_indices)
        in_flight: dict[Future[Any], int] = {}
        stop: Literal["cancel", "pause"] | None = None

        executor: Executor
        if use_processes:
            executor = ProcessPoolExecutor(
                max_workers=worker_count,
                mp_context=multiprocessing.get_context("spawn"),
            )
        else:
            executor = ThreadPoolExecutor(max_workers=worker_count)

        def _submit_next() -> bool:
            try:
                next_idx = next(pending_iter)
            except StopIteration:
                return False
            source = record.items[next_idx].source
            target_override = targets[next_idx]
            self._emit(
                EventKind.ITEM_STARTED,
                job_id=record.job_id,
                current=processed_count,
                total=record.total_count,
                path=source,
                detail=_task_detail(index_to_task_id, next_idx, task_count),
            )
            future: Future[Any]
            if use_processes:
                future = executor.submit(
                    convert_item_worker,
                    str(source),
                    str(record.destination_dir),
                    config_json,
                    str(target_override) if target_override is not None else None,
                )
            else:
                future = executor.submit(
                    self._invoke_converter,
                    converter,
                    source,
                    record.destination_dir,
                    record.config,
                    target_override,
                    pass_target_override=pass_target_override,
                )
            in_flight[future] = next_idx
            return True

        with executor:
            while len(in_flight) < worker_count:
                stop = _stop_reason(pause_event, cancel_event)
                if stop is not None:
                    break
                if not _submit_next():
                    break

            while in_flight:
                done, _ = wait(in_flight.keys(), return_when=FIRST_COMPLETED)
                for future in done:
                    idx = in_flight.pop(future)
                    source = record.items[idx].source
                    try:
                        raw_result = future.result()
                        if use_processes:
                            result = ConversionResult.model_validate_json(cast(str, raw_result))
                        else:
                            result = cast(ConversionResult, raw_result)
                    except Exception as exc:
                        result = self._failure_from_exception(source, exc)
                    processed_count += 1
                    self._apply_result(
                        record,
                        idx,
                        result,
                        processed_count,
                        index_to_task_id=index_to_task_id,
                        task_count=task_count,
                    )

                if stop is None:
                    stop = _stop_reason(pause_event, cancel_event)
                while stop is None and len(in_flight) < worker_count:
                    if not _submit_next():
                        break
                    stop = _stop_reason(pause_event, cancel_event)

        return stop

    def run_job(
        self,
        job_id: str,
        *,
        use_processes: bool = True,
        pause_event: threading.Event | None = None,
        cancel_event: threading.Event | None = None,
    ) -> JobRecord:
        """Execute or resume a persisted conversion job."""
        record = self._journal.load(job_id)
        if record.status is JobStatus.CANCELLED:
            raise ValueError(f"Job {job_id!r} is cancelled and cannot be resumed.")

        is_resume = any(item.completed for item in record.items) or record.status in {
            JobStatus.PAUSED,
            JobStatus.INTERRUPTED,
            JobStatus.RUNNING,
            JobStatus.COMPLETED_WITH_ERRORS,
        }
        pending_indices = [idx for idx, item in enumerate(record.items) if not item.completed]
        if not pending_indices:
            record.status = (
                JobStatus.COMPLETED if record.failed_count == 0 else JobStatus.COMPLETED_WITH_ERRORS
            )
            record.updated_at = _utc_now()
            self._journal.save(record)
            self._emit(
                EventKind.JOB_COMPLETED,
                job_id=job_id,
                current=record.completed_count,
                total=record.total_count,
            )
            return record

        initial_completed = record.completed_count
        pending_sources = [record.items[idx].source for idx in pending_indices]

        with self._lock:
            if job_id in self._active_queues:
                raise RuntimeError(f"Job {job_id!r} is already running.")
            self._active_queues[job_id] = pending_sources

        try:
            record.status = JobStatus.RUNNING
            record.updated_at = _utc_now()
            self._journal.save(record)

            workload_plan = plan_items_workload(
                [record.items[idx] for idx in pending_indices],
                requested_workers=record.config.workers,
            )
            index_to_task_id: dict[int, int] = {}
            for task in workload_plan.tasks:
                for pos in task.item_indices:
                    index_to_task_id[pending_indices[pos]] = task.task_id
            worker_count = workload_plan.active_workers

            self._emit(
                EventKind.JOB_RESUMED if is_resume else EventKind.JOB_STARTED,
                job_id=job_id,
                current=initial_completed,
                total=record.total_count,
                detail={
                    "task_count": workload_plan.task_count,
                    "active_workers": workload_plan.active_workers,
                    "auto_workers": workload_plan.auto_workers,
                    "total_bytes": workload_plan.total_bytes,
                    "size_tier": workload_plan.size_tier,
                },
            )

            targets = _reserve_targets(
                record.items,
                pending_indices,
                record.destination_dir,
                record.config.collision_policy,
            )
            target_collision = _has_target_collisions(targets)

            converter: ImageConverterProtocol = (
                self._custom_converter
                if self._custom_converter is not None
                else PngImageConverter()
            )
            pass_target_override = _converter_accepts_target_override(converter)
            run_sequential = worker_count == 1 or target_collision
            run_processes = not run_sequential and use_processes and self._custom_converter is None

            if run_sequential:
                stop = self._execute_sequential(
                    record,
                    pending_indices,
                    targets,
                    converter,
                    pass_target_override,
                    processed_count=initial_completed,
                    pause_event=pause_event,
                    cancel_event=cancel_event,
                    index_to_task_id=index_to_task_id,
                    task_count=workload_plan.task_count,
                )
            else:
                stop = self._execute_parallel(
                    record,
                    pending_indices,
                    targets,
                    worker_count,
                    use_processes=run_processes,
                    converter=converter,
                    pass_target_override=pass_target_override,
                    processed_count=initial_completed,
                    pause_event=pause_event,
                    cancel_event=cancel_event,
                    index_to_task_id=index_to_task_id,
                    task_count=workload_plan.task_count,
                )
        except BaseException:
            record.status = JobStatus.INTERRUPTED
            record.updated_at = _utc_now()
            try:
                self._journal.save(record)
            except OSError:
                _logger.exception("Failed to persist INTERRUPTED status for job %s", job_id)
            raise
        finally:
            with self._lock:
                self._active_queues.pop(job_id, None)

        record.updated_at = _utc_now()
        if stop == "cancel" and record.pending_count > 0:
            record.status = JobStatus.CANCELLED
            self._journal.save(record)
            return record

        if stop == "pause" and record.pending_count > 0:
            record.status = JobStatus.PAUSED
            self._journal.save(record)
            self._emit(
                EventKind.JOB_PAUSED,
                job_id=job_id,
                current=record.completed_count,
                total=record.total_count,
            )
            return record

        record.status = (
            JobStatus.COMPLETED if record.failed_count == 0 else JobStatus.COMPLETED_WITH_ERRORS
        )
        self._journal.save(record)
        self._emit(
            EventKind.JOB_COMPLETED,
            job_id=job_id,
            current=record.completed_count,
            total=record.total_count,
        )
        return record

    def resume_job(
        self,
        job_id: str,
        *,
        use_processes: bool = True,
        pause_event: threading.Event | None = None,
        cancel_event: threading.Event | None = None,
    ) -> JobRecord:
        """Resume a pending, paused, interrupted, or partially failed job."""
        return self.run_job(
            job_id,
            use_processes=use_processes,
            pause_event=pause_event,
            cancel_event=cancel_event,
        )

    def get_job(self, job_id: str) -> JobRecord:
        """Return a persisted job record by ``job_id``."""
        return self._journal.load(job_id)

    def list_jobs(self) -> list[JobRecord]:
        """Return all persisted jobs ordered newest-first."""
        return self._journal.list_jobs()

    def list_resumable_jobs(self) -> list[JobRecord]:
        """Return all non-cancelled jobs that have pending items."""
        return self._journal.list_resumable()

    def request_thumbnails(
        self,
        sources: Sequence[Path],
        *,
        size: int = 256,
        fmt: Literal["webp", "jpeg"] = "webp",
        max_workers: int | None = None,
    ) -> list[ThumbnailResult]:
        """Generate thumbnails on a dedicated logical lane separate from conversion jobs."""
        source_list = list(sources)
        with self._lock:
            self._thumbnail_lane_depth += 1
            self._active_queues[_THUMBNAIL_LANE] = source_list
        try:
            if isinstance(self._thumbnail_service, ThumbnailService):
                return self._thumbnail_service.generate_batch(
                    source_list,
                    size=size,
                    fmt=fmt,
                    event_bus=self._event_bus,
                    max_workers=max_workers,
                )

            total = len(source_list)
            self._emit(EventKind.THUMBNAIL_BATCH_STARTED, current=0, total=total)
            results: list[ThumbnailResult] = []
            for idx, source in enumerate(source_list, start=1):
                result = self._thumbnail_service.get_or_create(source, size=size, fmt=fmt)
                results.append(result)
                kind = (
                    EventKind.THUMBNAIL_READY
                    if result.thumbnail_path is not None
                    else EventKind.THUMBNAIL_FAILED
                )
                self._emit(kind, current=idx, total=total, path=result.source)
            self._emit(EventKind.THUMBNAIL_BATCH_COMPLETED, current=total, total=total)
            return results
        finally:
            with self._lock:
                self._thumbnail_lane_depth -= 1
                if self._thumbnail_lane_depth == 0:
                    self._active_queues.pop(_THUMBNAIL_LANE, None)
