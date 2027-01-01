"""Unit tests for the resumable job journal, worker pool, and queue manager."""

from __future__ import annotations

import logging
import os
import re
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Literal

import pytest
from PIL import Image

import format_photo.queue as queue_pkg
from format_photo.config.models import CollisionPolicy, ImageConfig
from format_photo.core.contracts import ConversionResult
from format_photo.core.converter import PngImageConverter
from format_photo.queue import (
    JOBS_DIR_ENV_VAR,
    ConversionQueueManager,
    EventKind,
    ItemStatus,
    JobItem,
    JobJournal,
    JobRecord,
    JobStatus,
    ProgressEvent,
    ProgressEventBus,
    default_jobs_dir,
    measure_source_bytes,
    plan_items_workload,
    plan_workload,
    resolve_worker_count,
)
from format_photo.queue import journal as journal_module
from format_photo.thumbnails.contracts import ThumbnailResult
from format_photo.thumbnails.service import ThumbnailService


def _make_record(
    job_id: str,
    *,
    status: JobStatus = JobStatus.PENDING,
    items: list[JobItem] | None = None,
    updated_at: datetime | None = None,
    destination_dir: Path = Path("/tmp/out"),
) -> JobRecord:
    ts = updated_at if updated_at is not None else datetime.now(UTC)
    return JobRecord(
        job_id=job_id,
        destination_dir=destination_dir,
        config=ImageConfig(),
        status=status,
        items=items if items is not None else [JobItem(source=Path("/tmp/in/a.jpg"))],
        created_at=ts,
        updated_at=ts,
    )


def _save_image(path: Path, color: tuple[int, int, int] = (40, 100, 180)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fmt = "JPEG" if path.suffix.lower() in {".jpg", ".jpeg"} else path.suffix.lstrip(".").upper()
    Image.new("RGB", (32, 24), color).save(path, format=fmt)
    return path


class _ThreeArgConverter:
    """Minimal ImageConverterProtocol implementation without target_override."""

    def __init__(self, *, fail_names: set[str] | None = None, raise_on: set[str] | None = None):
        self.calls: list[Path] = []
        self._fail_names = fail_names or set()
        self._raise_on = raise_on or set()
        self._lock = threading.Lock()

    def convert(
        self,
        source: Path,
        destination_dir: Path,
        config: ImageConfig,
    ) -> ConversionResult:
        with self._lock:
            self.calls.append(source)
        if source.name in self._raise_on:
            raise RuntimeError(f"boom on {source.name}")
        if source.name in self._fail_names:
            return ConversionResult(
                source=source,
                succeeded=False,
                error_code="decode_failed",
                error_message="Simulated decode failure",
            )
        destination_dir.mkdir(parents=True, exist_ok=True)
        target = destination_dir / f"{source.stem}.png"
        target.write_bytes(b"png")
        return ConversionResult(
            source=source,
            destination=target,
            succeeded=True,
            skipped=False,
            source_bytes=10,
            output_bytes=3,
        )


def test_queue_exports_preserved() -> None:
    expected = {
        "DEFAULT_MAX_ITEMS_PER_TASK",
        "DEFAULT_TARGET_BYTES_PER_TASK",
        "MAX_TASK_MARKERS",
        "EventKind",
        "EventListener",
        "ItemStatus",
        "JobItem",
        "JobRecord",
        "JobStatus",
        "ProgressEvent",
        "ProgressEventBus",
        "WorkloadPlan",
        "WorkloadTask",
        "JOBS_DIR_ENV_VAR",
        "default_jobs_dir",
        "JobJournal",
        "measure_source_bytes",
        "plan_items_workload",
        "plan_workload",
        "resolve_worker_count",
        "convert_item_worker",
        "ConversionQueueManager",
    }
    assert expected.issubset(set(queue_pkg.__all__))
    for name in expected:
        assert hasattr(queue_pkg, name)


def test_default_jobs_dir_env_override_and_whitespace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    override = tmp_path / "custom-jobs"
    monkeypatch.setenv(JOBS_DIR_ENV_VAR, str(override))
    assert default_jobs_dir() == override

    monkeypatch.setenv(JOBS_DIR_ENV_VAR, "   ")
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(journal_module, "Path", PurePosixPath)
    monkeypatch.setenv("XDG_STATE_HOME", "/tmp/state")
    assert default_jobs_dir() == PurePosixPath("/tmp/state/format-photo/jobs")


def test_default_jobs_dir_platform_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeWindowsPath(PureWindowsPath):
        @classmethod
        def home(cls) -> _FakeWindowsPath:
            return cls(r"C:\Users\alice")

    class _FakePosixPath(PurePosixPath):
        @classmethod
        def home(cls) -> _FakePosixPath:
            return cls("/home/alice")

    monkeypatch.delenv(JOBS_DIR_ENV_VAR, raising=False)

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(journal_module, "Path", _FakeWindowsPath)
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\alice\AppData\Local")
    assert default_jobs_dir() == _FakeWindowsPath(r"C:\Users\alice\AppData\Local\FormatPhoto\jobs")

    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert default_jobs_dir() == _FakeWindowsPath(r"C:\Users\alice\AppData\Local\FormatPhoto\jobs")

    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(journal_module, "Path", _FakePosixPath)
    monkeypatch.setenv("XDG_STATE_HOME", "/var/tmp/xdg-state")
    assert default_jobs_dir() == _FakePosixPath("/var/tmp/xdg-state/format-photo/jobs")

    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    assert default_jobs_dir() == _FakePosixPath("/home/alice/.local/state/format-photo/jobs")


def test_journal_save_load_delete_and_bom(tmp_path: Path) -> None:
    jobs_dir = tmp_path / "jobs"
    journal = JobJournal(jobs_dir)
    assert journal.jobs_dir == jobs_dir
    assert journal.list_jobs() == []

    record = _make_record("job-roundtrip")
    saved = journal.save(record)
    assert saved == jobs_dir / "job-roundtrip.json"
    assert not list(jobs_dir.glob(".fp-job-*.tmp"))

    loaded = journal.load("job-roundtrip")
    assert loaded == record

    # Ensure UTF-8 with BOM is handled cleanly.
    saved.write_text(saved.read_text(encoding="utf-8"), encoding="utf-8-sig")
    assert journal.load("job-roundtrip") == record

    assert journal.delete("job-roundtrip") is True
    assert journal.delete("job-roundtrip") is False
    with pytest.raises(FileNotFoundError):
        journal.load("job-roundtrip")


def test_journal_cleans_temp_file_on_replace_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    jobs_dir = tmp_path / "jobs"
    journal = JobJournal(jobs_dir)

    def _boom(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(OSError, match="disk full"):
        journal.save(_make_record("job-fail"))

    assert not list(jobs_dir.glob(".fp-job-*.tmp"))
    assert not (jobs_dir / "job-fail.json").exists()


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "../escape",
        "a/b",
        r"a\b",
        "a..b",
        ".hidden",
        "CON",
        "con.backup",
        "NUL",
        "COM1",
        "LPT9",
        "job\n",
        "a" * 129,
    ],
)
def test_journal_rejects_invalid_job_ids(tmp_path: Path, bad_id: str) -> None:
    journal = JobJournal(tmp_path / "jobs")
    with pytest.raises(ValueError):
        journal.load(bad_id)
    with pytest.raises(ValueError):
        journal.delete(bad_id)


def test_journal_rejects_reserved_id_on_save(tmp_path: Path) -> None:
    journal = JobJournal(tmp_path / "jobs")
    record = _make_record("AUX")
    with pytest.raises(ValueError, match="reserved"):
        journal.save(record)


def test_journal_list_ordering_resumable_and_corrupt_skip(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    jobs_dir = tmp_path / "jobs"
    journal = JobJournal(jobs_dir)
    base = datetime(2027, 1, 1, 12, 0, 0, tzinfo=UTC)

    older = _make_record(
        "job-older",
        status=JobStatus.PAUSED,
        updated_at=base,
    )
    middle_cancelled = _make_record(
        "job-cancelled",
        status=JobStatus.CANCELLED,
        updated_at=base + timedelta(minutes=5),
    )
    newest_done = _make_record(
        "job-done",
        status=JobStatus.COMPLETED,
        items=[JobItem(source=Path("/tmp/in/a.jpg"), completed=True, status=ItemStatus.DONE)],
        updated_at=base + timedelta(minutes=10),
    )
    journal.save(older)
    journal.save(middle_cancelled)
    journal.save(newest_done)

    # Corrupt JSON, invalid schema, and a directory masquerading as a .json file.
    (jobs_dir / "corrupt.json").write_text("{not json", encoding="utf-8")
    (jobs_dir / "wrong-schema.json").write_text('{"foo": "bar"}', encoding="utf-8")
    (jobs_dir / "dir-entry.json").mkdir()

    with caplog.at_level(logging.WARNING):
        listed = journal.list_jobs()

    assert [job.job_id for job in listed] == ["job-done", "job-cancelled", "job-older"]
    assert "corrupt.json" in caplog.text
    assert "wrong-schema.json" in caplog.text

    resumable = journal.list_resumable()
    assert [job.job_id for job in resumable] == ["job-older"]


def test_resolve_worker_count(monkeypatch: pytest.MonkeyPatch) -> None:
    assert resolve_worker_count(None, 0) == 1
    assert resolve_worker_count(4, 0) == 1
    assert resolve_worker_count(4, 2) == 2
    assert resolve_worker_count(10, 100) == 10
    assert resolve_worker_count(64, 100) == 64
    assert resolve_worker_count(99, 100) == 64

    monkeypatch.setattr(os, "cpu_count", lambda: None)
    assert resolve_worker_count(None, 10) == 1

    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    assert resolve_worker_count(None, 10) == 1

    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    assert resolve_worker_count(None, 10) == 3
    assert resolve_worker_count(None, 2) == 2

    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    assert resolve_worker_count(None, 20) == 8
    assert resolve_worker_count(None, 5) == 5


def test_manager_create_job_deduplicates_and_emits_event(tmp_path: Path) -> None:
    src_a = _save_image(tmp_path / "in" / "a.jpg")
    src_b = _save_image(tmp_path / "in" / "b.jpg")
    dup_a = tmp_path / "in" / "." / "a.jpg"

    events: list[ProgressEvent] = []
    bus = ProgressEventBus()
    bus.subscribe(events.append)
    journal = JobJournal(tmp_path / "jobs")
    manager = ConversionQueueManager(journal=journal, event_bus=bus)

    assert manager.journal is journal
    assert manager.event_bus is bus

    record = manager.create_job([src_a, src_b, dup_a], tmp_path / "out", ImageConfig())
    assert re.fullmatch(r"job-\d{8}-\d{6}-[0-9a-f]{8}", record.job_id) is not None
    assert [item.source for item in record.items] == [src_a, src_b]
    assert record.status is JobStatus.PENDING
    assert manager.get_job(record.job_id).total_count == 2
    assert len(manager.list_jobs()) == 1
    assert [e.kind for e in events] == [EventKind.JOB_CREATED]
    assert events[0].total == 2
    assert events[0].job_id == record.job_id

    with pytest.raises(ValueError, match="reserved"):
        manager.create_job([src_a], tmp_path / "out", ImageConfig(), job_id="thumbnails")


def test_manager_pause_cancel_and_no_resume_after_cancel(tmp_path: Path) -> None:
    sources = [_save_image(tmp_path / "in" / f"img_{i}.jpg") for i in range(4)]
    out_dir = tmp_path / "out"
    config = ImageConfig(workers=1)

    # Pause after first completion.
    pause_events: list[ProgressEvent] = []
    pause_flag = threading.Event()
    pause_bus = ProgressEventBus()
    pause_bus.subscribe(pause_events.append)

    def _pause_after_one(event: ProgressEvent) -> None:
        if event.kind is EventKind.ITEM_COMPLETED and event.current == 1:
            pause_flag.set()

    pause_bus.subscribe(_pause_after_one)
    manager = ConversionQueueManager(
        journal=JobJournal(tmp_path / "jobs"),
        converter=_ThreeArgConverter(),
        event_bus=pause_bus,
    )
    paused_job = manager.create_job(sources, out_dir, config, job_id="job-pause-me")
    after_pause = manager.run_job(paused_job.job_id, use_processes=False, pause_event=pause_flag)
    assert after_pause.status is JobStatus.PAUSED
    assert after_pause.completed_count == 1
    assert after_pause.pending_count == 3
    assert pause_events[-1].kind is EventKind.JOB_PAUSED
    assert manager.active_lane_names() == []

    # Cancel after second completion.
    cancel_events: list[ProgressEvent] = []
    cancel_flag = threading.Event()
    cancel_bus = ProgressEventBus()
    cancel_bus.subscribe(cancel_events.append)

    def _cancel_after_two(event: ProgressEvent) -> None:
        if event.kind is EventKind.ITEM_COMPLETED and event.current == 2:
            cancel_flag.set()

    cancel_bus.subscribe(_cancel_after_two)
    cancel_manager = ConversionQueueManager(
        journal=JobJournal(tmp_path / "jobs"),
        converter=_ThreeArgConverter(),
        event_bus=cancel_bus,
    )
    after_cancel = cancel_manager.resume_job(
        paused_job.job_id, use_processes=False, cancel_event=cancel_flag
    )
    assert after_cancel.status is JobStatus.CANCELLED
    assert after_cancel.completed_count == 2
    assert after_cancel.pending_count == 2
    assert cancel_events[0].kind is EventKind.JOB_RESUMED
    assert EventKind.JOB_PAUSED not in [e.kind for e in cancel_events]
    assert EventKind.JOB_COMPLETED not in [e.kind for e in cancel_events]

    with pytest.raises(ValueError, match="cancelled"):
        cancel_manager.resume_job(paused_job.job_id, use_processes=False)


def test_manager_events_error_isolation_and_zero_pending(tmp_path: Path) -> None:
    src_ok = _save_image(tmp_path / "in" / "ok.jpg")
    src_fail = _save_image(tmp_path / "in" / "fail.jpg")
    src_raise = _save_image(tmp_path / "in" / "raise.jpg")

    events: list[ProgressEvent] = []
    bus = ProgressEventBus()
    bus.subscribe(events.append)
    converter = _ThreeArgConverter(fail_names={"fail.jpg"}, raise_on={"raise.jpg"})
    manager = ConversionQueueManager(
        journal=JobJournal(tmp_path / "jobs"),
        converter=converter,
        event_bus=bus,
    )

    job = manager.create_job(
        [src_ok, src_fail, src_raise],
        tmp_path / "out",
        ImageConfig(workers=1),
        job_id="job-errors",
    )
    result = manager.run_job(job.job_id, use_processes=False)
    assert result.status is JobStatus.COMPLETED_WITH_ERRORS
    assert result.completed_count == 1
    assert result.failed_count == 2
    assert result.items[2].error_code == "worker_error"

    kinds = [event.kind for event in events]
    assert kinds == [
        EventKind.JOB_CREATED,
        EventKind.JOB_STARTED,
        EventKind.ITEM_STARTED,
        EventKind.ITEM_COMPLETED,
        EventKind.ITEM_STARTED,
        EventKind.ITEM_FAILED,
        EventKind.ITEM_STARTED,
        EventKind.ITEM_FAILED,
        EventKind.JOB_COMPLETED,
    ]
    progress_values = [
        e.current for e in events if e.kind in {EventKind.ITEM_COMPLETED, EventKind.ITEM_FAILED}
    ]
    assert progress_values == [1, 2, 3]

    # Running a job with zero pending items finalizes immediately.
    empty_job = manager.create_job([], tmp_path / "out", ImageConfig(), job_id="job-empty")
    finished_empty = manager.run_job(empty_job.job_id, use_processes=False)
    assert finished_empty.status is JobStatus.COMPLETED


def test_manager_interrupted_on_base_exception(tmp_path: Path) -> None:
    src = _save_image(tmp_path / "in" / "a.jpg")

    class _InterruptConverter:
        def convert(
            self,
            source: Path,
            destination_dir: Path,
            config: ImageConfig,
        ) -> ConversionResult:
            raise KeyboardInterrupt("stop")

    manager = ConversionQueueManager(
        journal=JobJournal(tmp_path / "jobs"),
        converter=_InterruptConverter(),
    )
    job = manager.create_job([src], tmp_path / "out", ImageConfig(workers=1), job_id="job-int")
    with pytest.raises(KeyboardInterrupt):
        manager.run_job(job.job_id, use_processes=False)

    reloaded = manager.get_job("job-int")
    assert reloaded.status is JobStatus.INTERRUPTED
    assert manager.active_lane_names() == []


def test_manager_skip_same_stem_collision_is_deterministic(tmp_path: Path) -> None:
    src_jpg = _save_image(tmp_path / "in" / "photo.jpg", color=(200, 10, 10))
    src_bmp = _save_image(tmp_path / "in" / "photo.bmp", color=(10, 200, 10))
    out_dir = tmp_path / "out"

    manager = ConversionQueueManager(journal=JobJournal(tmp_path / "jobs"))
    job = manager.create_job(
        [src_jpg, src_bmp],
        out_dir,
        ImageConfig(workers=2, collision_policy=CollisionPolicy.SKIP),
        job_id="job-skip-collision",
    )
    done = manager.run_job(job.job_id, use_processes=False)
    assert done.status is JobStatus.COMPLETED
    assert [item.status for item in done.items] == [ItemStatus.DONE, ItemStatus.SKIPPED]
    assert (out_dir / "photo.png").is_file()


def test_manager_request_thumbnails_uses_separate_lane(tmp_path: Path) -> None:
    src = _save_image(tmp_path / "in" / "thumb.jpg")
    observed_lanes: list[list[str]] = []
    events: list[ProgressEvent] = []
    bus = ProgressEventBus()
    bus.subscribe(events.append)

    class _LaneInspectingThumbService:
        def get_or_create(
            self,
            source: Path,
            size: int = 256,
            fmt: Literal["webp", "jpeg"] = "webp",
        ) -> ThumbnailResult:
            observed_lanes.append(manager.active_lane_names())
            return ThumbnailResult(
                source=source,
                thumbnail_path=tmp_path / "thumb.webp",
                width=32,
                height=24,
            )

    manager = ConversionQueueManager(
        journal=JobJournal(tmp_path / "jobs"),
        thumbnail_service=_LaneInspectingThumbService(),
        event_bus=bus,
    )
    results = manager.request_thumbnails([src], size=128, fmt="webp")
    assert len(results) == 1
    assert observed_lanes == [["thumbnails"]]
    assert manager.active_lane_names() == []
    assert [event.kind for event in events] == [
        EventKind.THUMBNAIL_BATCH_STARTED,
        EventKind.THUMBNAIL_READY,
        EventKind.THUMBNAIL_BATCH_COMPLETED,
    ]

    # Also exercise the real ThumbnailService code path.
    real_manager = ConversionQueueManager(
        journal=JobJournal(tmp_path / "jobs-real"),
        thumbnail_service=ThumbnailService(cache_dir=tmp_path / "thumbs"),
    )
    real_results = real_manager.request_thumbnails([src], size=128, fmt="webp")
    assert real_results[0].thumbnail_path is not None
    assert real_results[0].thumbnail_path.is_file()
    assert real_manager.active_lane_names() == []
    assert isinstance(PngImageConverter(), PngImageConverter)


_MIB = 1024 * 1024


def test_plan_workload_four_quadrants_and_invariants() -> None:
    small_few = plan_workload([1 * _MIB] * 4, cpu_count=8)
    large_few = plan_workload([25 * _MIB] * 4, cpu_count=8)
    small_many = plan_workload([1 * _MIB] * 40, cpu_count=8)
    large_many = plan_workload([25 * _MIB] * 40, cpu_count=8)

    assert small_few.task_count == 1
    assert small_few.size_tier == "light"
    assert small_few.active_workers == 1
    assert small_few.auto_workers is True

    assert large_few.task_count == 4
    assert large_few.size_tier == "heavy"
    assert large_few.active_workers == 4

    assert small_many.task_count == 6
    assert small_many.size_tier == "light"

    assert large_many.task_count == 40
    assert large_many.size_tier == "heavy"

    assert small_few.task_count < large_few.task_count
    assert small_few.task_count < small_many.task_count
    assert large_many.task_count > large_few.task_count
    assert large_many.task_count > small_many.task_count

    # Empty, single, medium, and max_tasks cap.
    empty = plan_workload([])
    assert empty.size_tier == "empty"
    assert empty.task_count == 0
    assert empty.active_workers == 1
    assert empty.auto_workers is True
    assert empty.tasks == ()

    single = plan_workload([10 * _MIB], cpu_count=8)
    assert single.task_count == 1
    assert single.size_tier == "medium"
    assert single.active_workers == 1

    capped = plan_workload([30 * _MIB] * 200, cpu_count=16)
    assert capped.task_count == 64
    assert capped.active_workers == 8

    # Validation errors.
    with pytest.raises(ValueError, match=">= 0"):
        plan_workload([-1])
    with pytest.raises(ValueError, match="max_items_per_task"):
        plan_workload([_MIB], max_items_per_task=0)
    with pytest.raises(ValueError, match="target_bytes_per_task"):
        plan_workload([_MIB], target_bytes_per_task=0)
    with pytest.raises(ValueError, match="max_tasks"):
        plan_workload([_MIB], max_tasks=0)

    # LPT partition invariants and spreading heavy items across buckets.
    mixed_sizes = [
        30 * _MIB,
        2 * _MIB,
        28 * _MIB,
        2 * _MIB,
        26 * _MIB,
        2 * _MIB,
        2 * _MIB,
        2 * _MIB,
    ]
    mixed = plan_workload(mixed_sizes, cpu_count=8)
    assert mixed.task_count >= 3
    seen_indices: list[int] = []
    first_indices: list[int] = []
    for expected_id, task in enumerate(mixed.tasks, start=1):
        assert task.task_id == expected_id
        assert task.item_count == len(task.item_indices)
        assert list(task.item_indices) == sorted(task.item_indices)
        assert task.total_bytes == sum(mixed_sizes[i] for i in task.item_indices)
        seen_indices.extend(task.item_indices)
        first_indices.append(task.item_indices[0])
    assert sorted(seen_indices) == list(range(len(mixed_sizes)))
    assert first_indices == sorted(first_indices)
    # The three largest files (indices 0, 2, 4) should land in distinct buckets.
    heavy_buckets = {
        task.task_id for task in mixed.tasks if any(idx in {0, 2, 4} for idx in task.item_indices)
    }
    assert len(heavy_buckets) == 3


def test_plan_workload_decouples_task_count_from_active_workers() -> None:
    sizes_heavy = [25 * _MIB] * 40
    plan_2c = plan_workload(sizes_heavy, cpu_count=2)
    plan_4c = plan_workload(sizes_heavy, cpu_count=4)
    plan_16c = plan_workload(sizes_heavy, cpu_count=16)

    assert plan_2c.task_count == 40
    assert plan_2c.active_workers == 1
    assert plan_2c.auto_workers is True

    assert plan_4c.task_count == 40
    assert plan_4c.active_workers == 3
    assert plan_4c.auto_workers is True

    assert plan_16c.task_count == 40
    assert plan_16c.active_workers == 8
    assert plan_16c.auto_workers is True

    light_16c = plan_workload([1 * _MIB] * 4, cpu_count=16)
    assert light_16c.task_count == 1
    assert light_16c.active_workers == 1
    assert light_16c.auto_workers is True

    manual = plan_workload([1 * _MIB] * 4, requested_workers=4, cpu_count=16)
    assert manual.auto_workers is False
    assert manual.active_workers == 4


def test_measure_source_bytes_and_plan_job_workload(tmp_path: Path) -> None:
    img_a = _save_image(tmp_path / "in" / "a.jpg")
    img_b = _save_image(tmp_path / "in" / "b.jpg")
    missing = tmp_path / "in" / "missing.jpg"

    assert measure_source_bytes(img_a, recorded_bytes=1234) == 1234
    assert measure_source_bytes(img_a) == img_a.stat().st_size
    assert measure_source_bytes(missing) == 0

    items = [
        JobItem(source=img_a, source_bytes=25 * _MIB, completed=True, status=ItemStatus.DONE),
        JobItem(source=img_b, source_bytes=25 * _MIB),
    ]
    direct_plan = plan_items_workload(items, cpu_count=8)
    assert direct_plan.total_items == 2
    assert direct_plan.total_bytes == 50 * _MIB
    assert direct_plan.task_count == 2

    manager = ConversionQueueManager(journal=JobJournal(tmp_path / "jobs"))
    record = _make_record("job-plan", items=items)
    pending_plan = manager.plan_job_workload(record, pending_only=True)
    full_plan = manager.plan_job_workload(record, pending_only=False)
    assert pending_plan.total_items == 1
    assert pending_plan.total_bytes == 25 * _MIB
    assert full_plan.total_items == 2
    assert full_plan.total_bytes == 50 * _MIB


def test_manager_emits_workload_and_task_marker_details(tmp_path: Path) -> None:
    src_ok = _save_image(tmp_path / "in" / "ok.jpg")
    src_fail = _save_image(tmp_path / "in" / "fail.jpg")
    src_done = _save_image(tmp_path / "in" / "done.jpg")
    out_dir = tmp_path / "out"

    events: list[ProgressEvent] = []
    bus = ProgressEventBus()
    bus.subscribe(events.append)
    converter = _ThreeArgConverter(fail_names={"fail.jpg"})
    manager = ConversionQueueManager(
        journal=JobJournal(tmp_path / "jobs"),
        converter=converter,
        event_bus=bus,
    )

    job = manager.create_job(
        [src_ok, src_fail],
        out_dir,
        ImageConfig(workers=1),
        job_id="job-workload-events",
    )
    assert all(item.source_bytes > 0 for item in job.items)
    manager.run_job(job.job_id, use_processes=False)

    started_event = next(e for e in events if e.kind is EventKind.JOB_STARTED)
    assert set(started_event.detail) == {
        "task_count",
        "active_workers",
        "auto_workers",
        "total_bytes",
        "size_tier",
    }
    assert started_event.detail["task_count"] == 1
    assert started_event.detail["active_workers"] == 1
    assert started_event.detail["auto_workers"] is False
    assert started_event.detail["total_bytes"] == sum(item.source_bytes for item in job.items)
    assert started_event.detail["size_tier"] == "light"

    for ev in events:
        if ev.kind in {EventKind.ITEM_STARTED, EventKind.ITEM_COMPLETED, EventKind.ITEM_FAILED}:
            assert ev.detail["task_id"] == 1
            assert ev.detail["task_count"] == 1

    # Also verify JOB_RESUMED carries workload metadata.
    resume_events: list[ProgressEvent] = []
    resume_bus = ProgressEventBus()
    resume_bus.subscribe(resume_events.append)
    resume_manager = ConversionQueueManager(
        journal=JobJournal(tmp_path / "jobs"),
        converter=_ThreeArgConverter(),
        event_bus=resume_bus,
    )
    resumed_record = _make_record(
        "job-resumed-workload",
        status=JobStatus.PAUSED,
        destination_dir=out_dir,
        items=[
            JobItem(
                source=src_done,
                destination=out_dir / "done.png",
                completed=True,
                status=ItemStatus.DONE,
                source_bytes=src_done.stat().st_size,
            ),
            JobItem(source=src_ok, source_bytes=src_ok.stat().st_size),
        ],
    )
    resume_manager.journal.save(resumed_record)
    resume_manager.resume_job("job-resumed-workload", use_processes=False)
    resumed_ev = next(e for e in resume_events if e.kind is EventKind.JOB_RESUMED)
    assert resumed_ev.detail["task_count"] == 1
    assert resumed_ev.detail["active_workers"] == 1
    assert resumed_ev.detail["auto_workers"] is True
    assert resumed_ev.detail["total_bytes"] == src_ok.stat().st_size
    assert resumed_ev.detail["size_tier"] == "light"


def test_manager_rejects_concurrent_run_job(tmp_path: Path) -> None:
    src = _save_image(tmp_path / "in" / "slow.jpg")
    started = threading.Event()
    release = threading.Event()

    class _BlockingConverter:
        def convert(
            self,
            source: Path,
            destination_dir: Path,
            config: ImageConfig,
        ) -> ConversionResult:
            started.set()
            release.wait(timeout=5.0)
            destination_dir.mkdir(parents=True, exist_ok=True)
            target = destination_dir / f"{source.stem}.png"
            target.write_bytes(b"png")
            return ConversionResult(
                source=source,
                destination=target,
                succeeded=True,
                source_bytes=10,
                output_bytes=3,
            )

    manager = ConversionQueueManager(
        journal=JobJournal(tmp_path / "jobs"),
        converter=_BlockingConverter(),
    )
    job = manager.create_job([src], tmp_path / "out", ImageConfig(workers=1), job_id="job-conc")

    errors: list[BaseException] = []

    def _run_first() -> None:
        try:
            manager.run_job(job.job_id, use_processes=False)
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=_run_first)
    thread.start()
    try:
        assert started.wait(timeout=5.0)
        with pytest.raises(RuntimeError, match="already running"):
            manager.run_job(job.job_id, use_processes=False)
    finally:
        release.set()
        thread.join(timeout=5.0)

    assert not errors
    assert manager.get_job(job.job_id).status is JobStatus.COMPLETED
    assert manager.active_lane_names() == []


def test_journal_load_rejects_symlink(tmp_path: Path) -> None:
    jobs_dir = tmp_path / "jobs"
    journal = JobJournal(jobs_dir)
    real_record = _make_record("job-real")
    real_path = journal.save(real_record)
    link_path = jobs_dir / "job-link.json"
    try:
        os.symlink(real_path, link_path)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are not permitted on this platform")

    with pytest.raises(ValueError, match="symlinked"):
        journal.load("job-link")


def test_manager_interrupted_save_oserror_does_not_mask_base_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    src = _save_image(tmp_path / "in" / "a.jpg")

    class _InterruptConverter:
        def convert(
            self,
            source: Path,
            destination_dir: Path,
            config: ImageConfig,
        ) -> ConversionResult:
            raise KeyboardInterrupt("original interrupt")

    journal = JobJournal(tmp_path / "jobs")
    manager = ConversionQueueManager(journal=journal, converter=_InterruptConverter())
    job = manager.create_job(
        [src], tmp_path / "out", ImageConfig(workers=1), job_id="job-mask-test"
    )

    real_save = journal.save

    def _failing_save(record: JobRecord) -> Path:
        if record.status is JobStatus.INTERRUPTED:
            raise OSError("disk full during interrupt save")
        return real_save(record)

    monkeypatch.setattr(journal, "save", _failing_save)

    with (
        caplog.at_level(logging.ERROR),
        pytest.raises(KeyboardInterrupt, match="original interrupt"),
    ):
        manager.run_job(job.job_id, use_processes=False)

    assert "Failed to persist INTERRUPTED status" in caplog.text
    assert manager.active_lane_names() == []
