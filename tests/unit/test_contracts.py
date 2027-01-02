"""Unit tests for core, thumbnail, queue, and i18n contracts."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from format_photo.config import ImageConfig
from format_photo.core import (
    ALL_SUPPORTED_EXTENSIONS,
    SUPPORTED_HEIF_EXTENSIONS,
    SUPPORTED_RAW_EXTENSIONS,
    SUPPORTED_STANDARD_EXTENSIONS,
    ConversionResult,
    ImageCategory,
    ImageConverterProtocol,
    SourceImageInfo,
    classify_extension,
    is_supported_image,
)
from format_photo.i18n import DEFAULT_LOCALE, SUPPORTED_LOCALES, TranslatorProtocol
from format_photo.queue import (
    EventKind,
    ItemStatus,
    JobItem,
    JobRecord,
    JobStatus,
    ProgressEvent,
    ProgressEventBus,
)
from format_photo.thumbnails import ThumbnailResult, ThumbnailServiceProtocol


def test_extension_sets_are_disjoint_and_complete() -> None:
    assert SUPPORTED_RAW_EXTENSIONS.isdisjoint(SUPPORTED_HEIF_EXTENSIONS)
    assert SUPPORTED_RAW_EXTENSIONS.isdisjoint(SUPPORTED_STANDARD_EXTENSIONS)
    assert SUPPORTED_HEIF_EXTENSIONS.isdisjoint(SUPPORTED_STANDARD_EXTENSIONS)
    assert ALL_SUPPORTED_EXTENSIONS == (
        SUPPORTED_RAW_EXTENSIONS | SUPPORTED_HEIF_EXTENSIONS | SUPPORTED_STANDARD_EXTENSIONS
    )


@pytest.mark.parametrize(
    ("filename", "expected_category", "expected_supported"),
    [
        ("IMG_0001.CR2", ImageCategory.RAW, True),
        ("photo.dng", ImageCategory.RAW, True),
        ("shot.RAF", ImageCategory.RAW, True),
        ("clip.HeIc", ImageCategory.HEIF, True),
        ("frame.hif", ImageCategory.HEIF, True),
        ("pic.JPG", ImageCategory.STANDARD, True),
        ("pic.Png", ImageCategory.STANDARD, True),
        ("pic.avif", ImageCategory.STANDARD, True),
        ("notes.txt", ImageCategory.UNKNOWN, False),
        ("no_extension", ImageCategory.UNKNOWN, False),
    ],
)
def test_classify_extension_case_insensitive(
    filename: str, expected_category: ImageCategory, expected_supported: bool
) -> None:
    path = Path(filename)
    assert classify_extension(path) == expected_category
    assert is_supported_image(path) is expected_supported


def test_source_image_info_and_results_validation() -> None:
    info = SourceImageInfo(
        path=Path("/photos/a.NEF"),
        size_bytes=1234,
        mtime_ns=-1_000_000,
        extension=".NEF",
        category=ImageCategory.RAW,
    )
    assert info.category == ImageCategory.RAW
    assert info.mtime_ns == -1_000_000
    assert info.extension == ".nef"
    assert (
        SourceImageInfo(
            path=Path("/photos/no_ext"),
            size_bytes=0,
            mtime_ns=0,
            extension="",
            category=ImageCategory.UNKNOWN,
        ).extension
        == ""
    )
    with pytest.raises(ValidationError):
        info.size_bytes = 0  # type: ignore[misc]
    with pytest.raises(ValidationError):
        SourceImageInfo(
            path=Path("a.jpg"),
            size_bytes=-1,
            mtime_ns=0,
            extension=".jpg",
            category=ImageCategory.STANDARD,
        )
    with pytest.raises(ValidationError, match="start with '.'"):
        SourceImageInfo(
            path=Path("a.nef"),
            size_bytes=10,
            mtime_ns=0,
            extension="nef",
            category=ImageCategory.RAW,
        )

    conv = ConversionResult(
        source=Path("/photos/a.NEF"),
        destination=Path("/out/a.png"),
        succeeded=True,
        source_bytes=1234,
        output_bytes=2345,
        width=4000,
        height=3000,
        duration_ms=42,
    )
    assert conv.succeeded is True
    assert conv.skipped is False

    skipped = ConversionResult(
        source=Path("/photos/a.NEF"),
        succeeded=True,
        skipped=True,
    )
    assert skipped.destination is None

    failed = ConversionResult(
        source=Path("/photos/a.NEF"),
        succeeded=False,
        error_code="DECODE_ERROR",
    )
    assert failed.skipped is False

    with pytest.raises(ValidationError):
        ConversionResult(
            source=Path("a.jpg"),
            destination=Path("/out/a.png"),
            succeeded=True,
            width=0,
        )
    with pytest.raises(ValidationError, match="destination"):
        ConversionResult(source=Path("a.jpg"), succeeded=True, skipped=False)
    with pytest.raises(ValidationError, match="skipped=True"):
        ConversionResult(
            source=Path("a.jpg"),
            succeeded=False,
            skipped=True,
            error_code="ERR",
        )
    with pytest.raises(ValidationError, match="error_code"):
        ConversionResult(source=Path("a.jpg"), succeeded=False)
    with pytest.raises(ValidationError, match="error_code"):
        ConversionResult(source=Path("a.jpg"), succeeded=False, error_code="   ")

    thumb = ThumbnailResult(
        source=Path("/photos/a.NEF"),
        thumbnail_path=Path("/cache/a.webp"),
        cache_hit=True,
        width=256,
        height=192,
        duration_ms=5,
    )
    assert thumb.cache_hit is True
    with pytest.raises(ValidationError):
        ThumbnailResult(source=Path("a.jpg"), height=0)


@pytest.mark.parametrize(
    ("completed", "status"),
    [
        (True, ItemStatus.PENDING),
        (True, ItemStatus.RUNNING),
        (True, ItemStatus.FAILED),
        (False, ItemStatus.DONE),
        (False, ItemStatus.SKIPPED),
    ],
)
def test_job_item_completed_status_invariants(completed: bool, status: ItemStatus) -> None:
    with pytest.raises(ValidationError, match="Inconsistent JobItem state"):
        JobItem(source=Path("/in/a.jpg"), completed=completed, status=status)


@pytest.mark.parametrize(
    "bad_job_id",
    ["", "../bad", "a/b", "a\\b", "foo..bar", ".hidden", "a" * 129],
)
def test_job_record_rejects_unsafe_job_id(bad_job_id: str) -> None:
    now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
    with pytest.raises(ValidationError):
        JobRecord(
            job_id=bad_job_id,
            destination_dir=Path("/out"),
            config=ImageConfig(),
            created_at=now,
            updated_at=now,
        )


def test_job_record_resume_semantics_and_json_round_trip() -> None:
    now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
    cfg = ImageConfig(compress_level=4, output_dir=Path("/out"), locale="en")
    record = JobRecord(
        job_id="job-001",
        destination_dir=Path("/out"),
        config=cfg,
        status=JobStatus.INTERRUPTED,
        items=[
            JobItem(
                source=Path("/in/1.CR2"),
                destination=Path("/out/1.png"),
                completed=True,
                status=ItemStatus.DONE,
                source_bytes=100,
                output_bytes=200,
                updated_at=now,
            ),
            JobItem(
                source=Path("/in/2.HEIC"),
                completed=True,
                status=ItemStatus.SKIPPED,
                source_bytes=150,
                updated_at=now,
            ),
            JobItem(
                source=Path("/in/3.NEF"),
                completed=False,
                status=ItemStatus.FAILED,
                error_code="DECODE_ERROR",
                error_message="corrupt file",
                updated_at=now,
            ),
            JobItem(
                source=Path("/in/4.DNG"),
                completed=False,
                status=ItemStatus.RUNNING,
                updated_at=now,
            ),
            JobItem(source=Path("/in/5.JPG")),
        ],
        created_at=now,
        updated_at=now,
    )

    assert record.total_count == 5
    assert record.completed_count == 2
    assert record.pending_count == 3
    assert record.failed_count == 1
    assert [item.source for item in record.pending_items] == [
        Path("/in/3.NEF"),
        Path("/in/4.DNG"),
        Path("/in/5.JPG"),
    ]

    restored = JobRecord.model_validate_json(record.model_dump_json())
    assert restored == record
    assert isinstance(restored.destination_dir, Path)
    assert isinstance(restored.config, ImageConfig)
    assert restored.config.output_dir == Path("/out")
    assert restored.pending_items == record.pending_items


def test_progress_event_bus_subscribe_dedupe_unsubscribe_and_fault_isolation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bus = ProgressEventBus()
    received: list[ProgressEvent] = []
    unsub_called = False

    def good_listener(event: ProgressEvent) -> None:
        received.append(event)

    def bad_listener(_event: ProgressEvent) -> None:
        raise RuntimeError("boom")

    def self_unsubscribing_listener(event: ProgressEvent) -> None:
        nonlocal unsub_called
        if not unsub_called:
            unsub_called = True
            bus.unsubscribe(self_unsubscribing_listener)
        received.append(event)

    # Duplicate subscribe is ignored; unsubscribing an absent listener is a no-op.
    bus.unsubscribe(good_listener)
    bus.subscribe(bad_listener)
    bus.subscribe(self_unsubscribing_listener)
    bus.subscribe(good_listener)
    bus.subscribe(good_listener)

    event = ProgressEvent(
        kind=EventKind.ITEM_COMPLETED,
        timestamp=datetime(2027, 1, 1, 12, 0, tzinfo=UTC),
        job_id="job-1",
        current=1,
        total=2,
        path=Path("/in/1.jpg"),
        message_key="job.item.completed",
        detail={"ok": True},
    )

    with caplog.at_level(logging.ERROR):
        bus.emit(event)

    assert "boom" in caplog.text
    assert len(received) == 2
    assert received == [event, event]

    received.clear()
    bus.emit(event)
    assert len(received) == 1

    bus.unsubscribe(good_listener)
    bus.unsubscribe(good_listener)
    received.clear()
    bus.emit(event)
    assert received == []


def test_progress_event_bus_multithreaded_emit() -> None:
    bus = ProgressEventBus()
    lock = threading.Lock()
    count = 0

    def listener(_event: ProgressEvent) -> None:
        nonlocal count
        with lock:
            count += 1

    bus.subscribe(listener)
    now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)

    def worker(thread_id: int) -> None:
        for i in range(50):
            bus.emit(
                ProgressEvent(
                    kind=EventKind.FOLDER_SCAN_PROGRESS,
                    timestamp=now,
                    current=i,
                    total=50,
                    detail={"thread": thread_id},
                )
            )

    threads = [threading.Thread(target=worker, args=(idx,)) for idx in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert count == 400


def test_progress_event_bus_concurrent_subscribe_unsubscribe_and_emit() -> None:
    bus = ProgressEventBus()
    lock = threading.Lock()
    events_seen = 0
    errors: list[BaseException] = []
    now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)

    def churner(thread_id: int) -> None:
        nonlocal events_seen

        def listener(_event: ProgressEvent) -> None:
            nonlocal events_seen
            with lock:
                events_seen += 1

        try:
            for i in range(60):
                bus.subscribe(listener)
                bus.emit(
                    ProgressEvent(
                        kind=EventKind.THUMBNAIL_READY,
                        timestamp=now,
                        current=i,
                        total=60,
                        detail={"thread": thread_id},
                    )
                )
                bus.unsubscribe(listener)
        except BaseException as exc:  # pragma: no cover - captured for assertion
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=churner, args=(idx,)) for idx in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert events_seen >= 8 * 60


def test_i18n_constants_and_protocols_exist() -> None:
    assert DEFAULT_LOCALE == "pt-BR"
    assert SUPPORTED_LOCALES == ("pt-BR", "en", "es", "ja", "zh-CN", "ko")
    assert ImageConverterProtocol is not None
    assert ThumbnailServiceProtocol is not None
    assert TranslatorProtocol is not None
