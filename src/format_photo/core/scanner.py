"""Deterministic folder scanning for supported source images."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

from format_photo.core.contracts import (
    SourceImageInfo,
    classify_extension,
    is_supported_image,
)
from format_photo.queue.contracts import EventKind, ProgressEvent, ProgressEventBus


def _emit(
    event_bus: ProgressEventBus | None,
    kind: EventKind,
    *,
    current: int = 0,
    total: int = 0,
    path: Path | None = None,
) -> None:
    if event_bus is None:
        return
    event_bus.emit(
        ProgressEvent(
            kind=kind,
            timestamp=datetime.now(UTC),
            current=current,
            total=total,
            path=path,
        )
    )


def _ignore_walk_error(_exc: OSError) -> None:
    """Ignore unreadable subdirectories during recursive folder scans."""


def scan_folder(
    root: Path,
    *,
    recursive: bool = False,
    event_bus: ProgressEventBus | None = None,
) -> list[SourceImageInfo]:
    """Scan ``root`` for supported image files in deterministic sorted order.

    Unreadable or broken directory entries are skipped without aborting the scan.
    """
    if not root.exists():
        raise FileNotFoundError(f"Folder not found: {root}")
    if not root.is_dir():
        raise NotADirectoryError(f"Path is not a directory: {root}")

    candidates: list[Path] = []
    if recursive:
        for dirpath, _dirnames, filenames in os.walk(
            root,
            onerror=_ignore_walk_error,
            followlinks=False,
        ):
            base = Path(dirpath)
            for filename in filenames:
                entry = base / filename
                try:
                    if is_supported_image(entry) and entry.is_file():
                        candidates.append(entry)
                except OSError:
                    continue
    else:
        iterator = root.iterdir()
        while True:
            try:
                entry = next(iterator)
            except StopIteration:
                break
            except OSError:
                continue
            try:
                if is_supported_image(entry) and entry.is_file():
                    candidates.append(entry)
            except OSError:
                continue

    candidates.sort(key=lambda p: str(p).lower())
    total = len(candidates)
    _emit(event_bus, EventKind.FOLDER_SCAN_STARTED, current=0, total=total)

    results: list[SourceImageInfo] = []
    for index, path in enumerate(candidates, start=1):
        try:
            st = path.stat()
        except OSError:
            continue
        results.append(
            SourceImageInfo(
                path=path,
                size_bytes=st.st_size,
                mtime_ns=st.st_mtime_ns,
                extension=path.suffix,
                category=classify_extension(path),
            )
        )
        _emit(
            event_bus,
            EventKind.FOLDER_SCAN_PROGRESS,
            current=index,
            total=total,
            path=path,
        )

    _emit(
        event_bus,
        EventKind.FOLDER_SCAN_COMPLETED,
        current=len(results),
        total=len(results),
    )
    return results
