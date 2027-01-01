# Wave 1B: Resumable checkpoint queue, adaptive workers, and CLI

- Date: 2027-01-01
- Order: none
- Version: Unreleased (CHANGELOG)
- ADRs: 0009

## Goal

Implement the persistent, resumable job queue and adaptive `spawn`-safe worker
pool (`queue/`), add collision-free `target_override` support on
`PngImageConverter`, and ship the localized stdlib CLI (`cli/`, registered as
`format-photo`).

## What was done

- **Core enhancement (`src/format_photo/core/converter.py`)**:
  - Added optional keyword-only `*, target_override: Path | None = None` to
    `PngImageConverter.convert()`, preserving original-file protection
    (`resolve()` + `os.path.samefile()`) and `CollisionPolicy.SKIP` checks.
  - Added `test_target_override_writes_reserved_path_and_protects_source` in
    `tests/unit/test_core.py`.
- **Wave 1B-1 (`queue/`)** by **Queue & Worker Pool Engineer**:
  - `journal.py`: `JobJournal` with `FORMAT_PHOTO_JOBS_DIR` / OS state dir
    defaults, strict `job_id` validation (regex, `..`, Windows reserved device
    names incl. `NAME.ext`, path containment), symlink/corrupt JSON skipping,
    `utf-8-sig` reads, and atomic `.fp-job-*.tmp` + `fsync` + `os.replace`.
  - `workers.py`: `resolve_worker_count()` (1 worker for `<= 2` cores, adaptive
    up to `min(cpu - 1, 8, item_count)`) and top-level string-only
    `spawn`-safe `convert_item_worker()`.
  - `manager.py`: `ConversionQueueManager` with partitioned `"thumbnails"`
    lane vs. conversion jobs, RAW+JPEG same-stem target reservation
    (`RENAME`) and sequential fallback for colliding `SKIP`/`OVERWRITE`,
    bounded submissions honoring `pause_event` / `cancel_event`, per-item
    checkpointing, failure isolation (`completed=False` for retry), and
    `INTERRUPTED` marking on `BaseException`.
  - Tests: `tests/unit/test_queue.py` and
    `tests/integration/test_resumable_pipeline.py` (removed `.gitkeep`; 31
    tests including fresh-manager resume and real `spawn`
    `ProcessPoolExecutor`).
- **Wave 1B-2 (`cli/`)** by **CLI Engineer**:
  - `cli/main.py`: pure stdlib `argparse` CLI (`scan`,
    `config show|set|schema`, `convert`, `resume`) with global/subcommand
    `--locale`, `--config`, and `--json`, localized via `i18n/`, non-mutating
    per-command `convert` overrides, exit codes `0` / `2` / `1`.
  - Registered `format-photo = "format_photo.cli.main:main"` in
    `pyproject.toml`.
  - Tests: `tests/unit/test_cli.py` (20 tests).
- **Gate 1B (`Reviewer-Architect & Security`, read-only)**:
  - Returned **`APPROVED WITH NON-BLOCKING NOTES`** (zero blocking issues).
  - Non-blocking items tracked for later hardening: symlink check in
    `Journal.load()`, suppressing secondary `OSError` when saving
    `INTERRUPTED`, rejecting concurrent `run_job()` on an active `job_id`,
    deferring translator init in `resume --list --json`.
- Recorded ADR `0009` and updated `CHANGELOG.md`.

## Tested

- Inside Docker (`format-photo-dev`):
  - `docker compose exec -T dev ruff check .` — `All checks passed!`
  - `docker compose exec -T dev ruff format --check .` —
    `51 files already formatted`
  - `docker compose exec -T dev mypy src` —
    `Success: no issues found in 26 source files`
  - `docker compose exec -T dev pytest` — `206 passed in 10.53s`
- On Windows host (`uv` + CPython 3.12):
  - `uv run pytest` — `206 passed in 8.91s` (includes real Windows `spawn`
    `ProcessPoolExecutor`).

## Left for later

- Wave 2 parallel pair: Windows `PySide6` desktop panel (`desktop/`) and local
  Claude MCP server (`claude_plugin/` using `mcp 2.x` `MCPServer`).
- Phase 3: Mateus's real-world validation on Windows.
- Phase 4: macOS/Linux builds, releases, and GitHub Pages site.

## Open questions

None.
