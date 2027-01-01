"""Integration tests for resumable checkpoints, retries, and parallel conversion."""

from __future__ import annotations

import multiprocessing
import threading
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image

from format_photo.config.models import CollisionPolicy, ImageConfig
from format_photo.core.contracts import ConversionResult
from format_photo.core.converter import PngImageConverter
from format_photo.queue import (
    ConversionQueueManager,
    EventKind,
    ItemStatus,
    JobJournal,
    JobStatus,
    ProgressEvent,
    ProgressEventBus,
    convert_item_worker,
)


def _create_image(
    path: Path, color: tuple[int, int, int], size: tuple[int, int] = (48, 36)
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    suffix = path.suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        fmt = "JPEG"
    elif suffix == ".bmp":
        fmt = "BMP"
    else:
        fmt = "PNG"
    Image.new("RGB", size, color).save(path, format=fmt)
    return path


class _SpyConverter:
    def __init__(self) -> None:
        self._inner = PngImageConverter()
        self.called_sources: list[Path] = []
        self._lock = threading.Lock()

    def convert(
        self,
        source: Path,
        destination_dir: Path,
        config: ImageConfig,
        *,
        target_override: Path | None = None,
    ) -> ConversionResult:
        with self._lock:
            self.called_sources.append(source)
        return self._inner.convert(
            source,
            destination_dir,
            config,
            target_override=target_override,
        )


def test_interrupted_batch_resumes_across_fresh_manager_without_reconverting(
    tmp_path: Path,
) -> None:
    src_dir = tmp_path / "photos"
    out_dir = tmp_path / "out"
    jobs_dir = tmp_path / "jobs"
    sources = [_create_image(src_dir / f"photo_{i}.jpg", color=(20 * i, 80, 160)) for i in range(5)]

    pause_event = threading.Event()
    bus = ProgressEventBus()

    def _pause_after_two(event: ProgressEvent) -> None:
        if event.kind is EventKind.ITEM_COMPLETED and event.current == 2:
            pause_event.set()

    bus.subscribe(_pause_after_two)

    first_spy = _SpyConverter()
    first_manager = ConversionQueueManager(
        journal=JobJournal(jobs_dir),
        converter=first_spy,
        event_bus=bus,
    )
    job = first_manager.create_job(
        sources,
        out_dir,
        ImageConfig(workers=1),
        job_id="job-resume-batch",
    )
    paused = first_manager.run_job(job.job_id, use_processes=False, pause_event=pause_event)

    assert paused.status is JobStatus.PAUSED
    assert paused.completed_count == 2
    assert paused.pending_count == 3
    assert first_spy.called_sources == sources[:2]

    # Simulate app restart with a brand-new manager and journal instance.
    resume_events: list[ProgressEvent] = []
    resume_bus = ProgressEventBus()
    resume_bus.subscribe(resume_events.append)
    second_spy = _SpyConverter()
    second_manager = ConversionQueueManager(
        journal=JobJournal(jobs_dir),
        converter=second_spy,
        event_bus=resume_bus,
    )

    resumable = second_manager.list_resumable_jobs()
    assert len(resumable) == 1
    assert resumable[0].job_id == "job-resume-batch"
    assert resumable[0].completed_count == 2
    assert resumable[0].pending_count == 3

    finished = second_manager.resume_job("job-resume-batch", use_processes=False)
    assert finished.status is JobStatus.COMPLETED
    assert finished.completed_count == 5
    assert finished.pending_count == 0
    assert second_spy.called_sources == sources[2:]
    assert resume_events[0].kind is EventKind.JOB_RESUMED
    assert resume_events[-1].kind is EventKind.JOB_COMPLETED

    for item in finished.items:
        assert item.completed is True
        assert item.status is ItemStatus.DONE
        assert item.destination is not None
        with Image.open(item.destination) as converted:
            assert converted.format == "PNG"
            assert converted.size == (48, 36)


def test_isolated_failure_retries_only_failed_item_on_resume(tmp_path: Path) -> None:
    src_dir = tmp_path / "photos"
    out_dir = tmp_path / "out"
    jobs_dir = tmp_path / "jobs"

    sources = [
        _create_image(src_dir / "img_0.jpg", color=(10, 20, 30)),
        _create_image(src_dir / "img_1.jpg", color=(40, 50, 60)),
        src_dir / "img_2.jpg",
        _create_image(src_dir / "img_3.jpg", color=(70, 80, 90)),
    ]
    sources[2].write_bytes(b"corrupt-jpeg-payload")

    first_manager = ConversionQueueManager(journal=JobJournal(jobs_dir))
    job = first_manager.create_job(
        sources,
        out_dir,
        ImageConfig(workers=1),
        job_id="job-retry-failed",
    )
    partial = first_manager.run_job(job.job_id, use_processes=False)

    assert partial.status is JobStatus.COMPLETED_WITH_ERRORS
    assert partial.completed_count == 3
    assert partial.failed_count == 1
    assert partial.items[2].status is ItemStatus.FAILED
    assert partial.items[2].completed is False
    assert [item.status for item in partial.items if item.completed] == [
        ItemStatus.DONE,
        ItemStatus.DONE,
        ItemStatus.DONE,
    ]

    # Repair the corrupt file and retry with a fresh manager + spy.
    _create_image(sources[2], color=(200, 120, 40))
    retry_spy = _SpyConverter()
    second_manager = ConversionQueueManager(
        journal=JobJournal(jobs_dir),
        converter=retry_spy,
    )
    retried = second_manager.resume_job("job-retry-failed", use_processes=False)

    assert retried.status is JobStatus.COMPLETED
    assert retried.completed_count == 4
    assert retried.failed_count == 0
    assert retry_spy.called_sources == [sources[2]]

    for i in range(4):
        png_path = out_dir / f"img_{i}.png"
        assert png_path.is_file()
        with Image.open(png_path) as converted:
            assert converted.format == "PNG"


def test_process_pool_parallel_same_stem_rename_has_no_race(tmp_path: Path) -> None:
    src_dir = tmp_path / "pair"
    out_dir = tmp_path / "out"
    jobs_dir = tmp_path / "jobs"

    src_jpg = _create_image(src_dir / "photo.jpg", color=(255, 0, 0), size=(64, 48))
    src_bmp = _create_image(src_dir / "photo.bmp", color=(0, 255, 0), size=(64, 48))

    manager = ConversionQueueManager(journal=JobJournal(jobs_dir))
    job = manager.create_job(
        [src_jpg, src_bmp],
        out_dir,
        ImageConfig(workers=2, collision_policy=CollisionPolicy.RENAME),
        job_id="job-process-pair",
    )
    finished = manager.run_job(job.job_id, use_processes=True)

    assert finished.status is JobStatus.COMPLETED
    assert finished.completed_count == 2
    first_png = out_dir / "photo.png"
    second_png = out_dir / "photo (1).png"
    assert first_png.is_file()
    assert second_png.is_file()

    with Image.open(first_png) as img_one, Image.open(second_png) as img_two:
        assert img_one.format == "PNG"
        assert img_two.format == "PNG"
        p1 = img_one.convert("RGB").getpixel((10, 10))
        p2 = img_two.convert("RGB").getpixel((10, 10))
        assert isinstance(p1, tuple) and isinstance(p2, tuple)
        # First is reddish (JPEG), second is pure green (BMP).
        assert p1[0] > 200 and p1[1] < 50
        assert p2 == (0, 255, 0)


def test_convert_item_worker_is_spawn_safe(tmp_path: Path) -> None:
    src = _create_image(tmp_path / "spawn_in" / "sample.bmp", color=(12, 34, 56), size=(20, 20))
    out_dir = tmp_path / "spawn_out"
    target = out_dir / "custom.png"
    config_json = ImageConfig().model_dump_json()

    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=1, mp_context=ctx) as pool:
        future = pool.submit(
            convert_item_worker,
            str(src),
            str(out_dir),
            config_json,
            str(target),
        )
        raw_result = future.result()

    parsed = ConversionResult.model_validate_json(raw_result)
    assert parsed.succeeded is True
    assert parsed.destination == target
    assert target.is_file()
