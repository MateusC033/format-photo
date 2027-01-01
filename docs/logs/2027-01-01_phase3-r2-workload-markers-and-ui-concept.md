# Phase 3 R2: Workload-aware task markers and rectangular 3-zone UI concept

- Date: 2027-01-01
- Order: none
- Version: Unreleased (CHANGELOG)
- ADRs: 0011

## Goal

Implement workload-aware logical task-marker partitioning (driven by both file
count and file size) decoupled from CPU-bounded/AI-controllable worker
concurrency, harden `ConversionQueueManager` and `JobJournal`, expose workload
metadata to Claude MCP and `DesktopController`, and deliver an interactive
rectangular 3-zone HTML desktop UI concept mockup before modifying `PySide6`.

## What was done

- **`src/format_photo/queue/workers.py` & `__init__.py`**:
  - Added `DEFAULT_MAX_ITEMS_PER_TASK = 8`,
    `DEFAULT_TARGET_BYTES_PER_TASK = 24 MiB`, `MAX_TASK_MARKERS = 64`,
    `WorkloadTask`, `WorkloadPlan`, `measure_source_bytes()`,
    LPT-balanced `plan_workload()`, and `plan_items_workload()`.
  - Exported all new symbols in `format_photo.queue.__all__` while keeping
    `resolve_worker_count()` and `convert_item_worker()` backward-compatible.
- **`src/format_photo/queue/manager.py` & `journal.py`**:
  - Populated `source_bytes` in `create_job()` and added `plan_job_workload()`.
  - Added concurrent `run_job()` guard under `self._lock` with unified
    `try ... except BaseException ... finally` cleanup.
  - Switched `ProcessPoolExecutor` to `mp_context=multiprocessing.get_context("spawn")`.
  - Wrapped `INTERRUPTED` persistence in `try ... except OSError` logging so
    secondary disk errors never mask the original `BaseException`.
  - Emitted `task_count`, `active_workers`, `auto_workers`, `total_bytes`, and
    `size_tier` on `JOB_STARTED`/`JOB_RESUMED` and `task_id`/`task_count` on
    `ITEM_*` events.
  - Rejected symlinked `.json` files in `JobJournal.load()`.
- **`src/format_photo/claude_plugin/server.py` & `desktop/controller.py`**:
  - Added deterministic `"workload"` summary dict over `record.items` to
    `_serialize_job()`.
  - Added `auto_workers: bool = False` to `update_config()` (mutually
    exclusive with explicit `workers`).
  - Added `DesktopController.preview_workload(sources)` without modifying
    `main_window.py` or `widgets.py`.
- **Tests**:
  - Expanded `tests/unit/test_queue.py`, `tests/unit/test_claude_plugin.py`, and
    `tests/unit/test_desktop.py` covering all 4 workload quadrants, LPT
    invariants, CPU decoupling, event payloads, concurrency guard, symlink
    rejection, non-masking `OSError`, MCP `workload`/`auto_workers`, and
    `preview_workload()`.
- **Local HTML prototype (gitignored)**:
  - Built interactive rectangular 3-zone HTML concept mockup v1
    (`docs/planning/0002-desktop-ui-mockup.html`, ~117 KiB) with top-left menu
    bar (`Arquivo`, 4-tab `Configurações Avançadas`, `Idioma`), inline SVG
    country flags (`pt-BR`/`en`/`es`), left `+` add panel, center single-row
    mouse-wheel filmstrip with OS shortcuts and right-click menu plus 2-button
    empty state, right start/resume panel, bottom loading bar + segmented task
    markers + collapsible terminal log, and interactive workload simulator.
- **Independent review (`Phase 3 R2 Reviewer`)**:
  - Verdict: `APPROVED` (0 blockers; minor non-blocking notes recorded in ADR
    `0011` and kept for future polish).

## Tested

- Inside Docker (`dev` / `format-photo-dev`):
  - `uv run ruff check src tests` — `All checks passed!`
  - `uv run ruff format --check src tests` — `44 files already formatted`
  - `uv run mypy --cache-dir /tmp/mypy-cache src` —
    `Success: no issues found in 33 source files`
  - `uv run pytest -v` — `228 passed, 3 skipped in 17.79s` (0 warnings;
    prior Linux `popen_fork` deprecation warning eliminated)
- On Windows host (`uv` + `PySide6 6.12.1` + `mcp 2.4.1`):
  - `uv run ruff check src tests` — `All checks passed!`
  - `uv run ruff format --check src tests` — `44 files already formatted`
  - `uv run mypy src` — `Success: no issues found in 33 source files`
  - `uv run pytest -v` — `231 passed in 11.45s`

## Left for later

- Mateus's review and approval of the rectangular 3-zone HTML concept mockup.
- Implementing the approved redesign in `src/format_photo/desktop/`.
- Live Claude Desktop/Code MCP validation.
- Phase 4: Windows/macOS/Linux releases (`release.yml`) and GitHub Pages site.

## Open questions

None.
