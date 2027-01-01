# 0009. Resumable Checkpoint Queue, Adaptive Workers, and CLI

- Date: 2027-01-01
- Status: Accepted
- Order: none

## Context

Wave 1B connects the Wave 1A engine (`core/`, `thumbnails/`, `i18n/`) into a
persistent, crash-resumable job orchestrator (`queue/`) and a scriptable
command-line surface (`cli/`). The queue must honor `JobItem.completed` resume
semantics, avoid races when parallel workers process same-stem RAW+JPEG pairs,
keep thumbnail browsing separate from heavy conversions, and run safely on
Windows (`spawn` multiprocessing).

## Decision

1. **Persistent checkpoint journal (`src/format_photo/queue/journal.py`)**:
   - Stores one JSON checkpoint per job under `FORMAT_PHOTO_JOBS_DIR` or the
     OS state directory (`%LOCALAPPDATA%\FormatPhoto\jobs` on Windows,
     `$XDG_STATE_HOME/format-photo/jobs` on POSIX).
   - Strictly validates `job_id` (regex, no `..`, rejects Windows reserved
     device names including `NAME.ext`, path containment inside
     `jobs_dir.resolve()`), reads with `utf-8-sig`, skips symlinks and corrupt
     JSON safely, and writes atomically (`.fp-job-*.tmp` + `fsync` + closed
     handle before `os.replace`).

2. **Adaptive `spawn`-safe worker pool (`workers.py` + `manager.py`)**:
   - `resolve_worker_count()` uses `1` worker on modest machines (`<= 2`
     cores) and scales adaptively (`min(cpu - 1, 8, item_count)`) on stronger
     machines, or honors explicit `config.workers` bounded to `[1, 64]`.
   - `convert_item_worker()` is a top-level string-only function compatible
     with Windows `spawn` `ProcessPoolExecutor`.
   - `ConversionQueueManager` partitions logical lanes (`"thumbnails"` kept
     separate from conversion job IDs), pre-reserves collision-free paths via
     `PngImageConverter.convert(..., target_override=...)` under `RENAME`
     (falling back to sequential execution for colliding `SKIP`/`OVERWRITE`
     targets), checkpoints immediately after every completed or failed item,
     isolates per-item failures (`completed=False` for retry), honors
     `pause_event` / `cancel_event`, and marks `INTERRUPTED` on
     `BaseException`.

3. **Stdlib CLI (`src/format_photo/cli/main.py`)**:
   - Zero extra runtime dependencies (`argparse`), registered as
     `format-photo`.
   - Exposes `scan`, `config show|set|schema`, `convert`, and `resume`, all
     supporting `--locale`, `--config`, and `--json`.
   - `convert` applies per-command overrides in memory without mutating the
     saved `config.json`; returns `0` (`COMPLETED`), `2`
     (`COMPLETED_WITH_ERRORS`), or `1` (errors).

## Consequences

- Interrupted or partially failed batches resume deterministically without
  reprocessing completed items or corrupting outputs.
- Same-stem RAW+JPEG batches convert in parallel safely on both Linux and
  Windows without racing on output filenames.
- Both Wave 2 surfaces (Windows `PySide6` desktop panel and local Claude MCP
  server) can reuse `ConversionQueueManager` and `JobJournal` verbatim.

## Alternatives considered

- **SQLite checkpoint database**: rejected for v1 in favor of human-readable
  atomic JSON job files that are trivial to inspect, test, and back up.
- **Unreserved parallel destination naming**: rejected because simultaneous
  RAW+JPEG conversions race on `IMG_001.png` under `RENAME` or `SKIP`.
- **Adding Click/Typer dependency**: rejected to keep core/CLI dependencies
  minimal using standard-library `argparse`.
