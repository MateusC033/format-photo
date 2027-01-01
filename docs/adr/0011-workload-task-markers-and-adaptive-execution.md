# 0011. Workload-Aware Task Markers and Adaptive Execution

- Date: 2027-01-01
- Status: Accepted
- Order: none

## Context

During Phase 3 validation on Windows, Mateus requested a clearer separation
between how a conversion batch is partitioned into logical units of work and
how many processes run concurrently on the host PC:

- Few small files should produce few tasks; few large files should produce more
  tasks; many small files should produce more tasks; and many large files
  should produce even more tasks.
- Logical tasks act as **markers** for grouping, progress tracking, and
  workload visibility — they must not force all tasks to execute
  simultaneously. Actual concurrency depends on host CPU capacity in Automatic
  mode (`workers=None`).
- Desktop users stay on Automatic mode by default (with an optional override
  inside grouped Advanced Settings), while AI callers (Claude MCP) retain full
  control to set explicit worker counts or reset back to Automatic mode.

We also identified several small reliability and security hardenings across
`queue/` during prior reviews: cross-platform `spawn` process pools (avoiding
Linux `popen_fork` deprecation warnings inside multi-threaded/asyncio callers
such as MCP), rejecting concurrent `run_job()` execution on the same active
`job_id`, preventing secondary `OSError` failures when saving `INTERRUPTED`
from masking the original `BaseException`, and rejecting symlinked `.json`
files in `JobJournal.load()`.

## Decision

1. **Decouple logical task markers (`WorkloadPlan`) from active concurrency
   (`src/format_photo/queue/workers.py`)**:
   - Introduce frozen Pydantic models `WorkloadTask` and `WorkloadPlan`,
     `measure_source_bytes()`, `plan_workload()`, and `plan_items_workload()`.
   - Default partitioning parameters: `DEFAULT_MAX_ITEMS_PER_TASK = 8`,
     `DEFAULT_TARGET_BYTES_PER_TASK = 24 MiB`, `MAX_TASK_MARKERS = 64`, with
     size tiers classified by average bytes (`< 3 MiB` light, `< 15 MiB`
     medium, `>= 15 MiB` heavy).
   - Task count combines both item count and byte pressure:
     `max(1, min(total_items, max_tasks, ceil(total_items / max_items_per_task) + total_bytes // target_bytes_per_task))`.
   - Partition items into `task_count` buckets using LPT (largest-first)
     greedy byte-balanced assignment with deterministic ascending index and
     bucket ordering.
   - Compute `active_workers` separately:
     - Automatic mode (`requested_workers=None`): capped by both host CPU
       capacity (`1` for `<= 2` cores, `min(cpu - 1, 8)` otherwise) and
       `min(task_count, total_items)`.
     - Explicit mode (`requested_workers` set): delegated to
       `resolve_worker_count(requested_workers, total_items)` (up to `64`).
   - Preserve `resolve_worker_count()` and `convert_item_worker()` unchanged.

2. **Preserve backward compatibility with existing checkpoints**:
   - Do not add required fields to `JobRecord` or `JobItem` (`extra="forbid"`).
   - Populate `JobItem.source_bytes` safely in `create_job()` and derive
     workload plans dynamically on demand via `plan_job_workload()` and
     `run_job()`.
   - Publish `task_count`, `active_workers`, `auto_workers`, `total_bytes`, and
     `size_tier` in `JOB_STARTED` / `JOB_RESUMED` event `detail`, plus
     `task_id` and `task_count` on `ITEM_STARTED`, `ITEM_COMPLETED`, and
     `ITEM_FAILED` events.

3. **Surface parity for Claude MCP and Desktop controller**:
   - Add deterministic `"workload"` summary fields over `record.items` in
     `claude_plugin/server.py` `_serialize_job()` so `start_conversion_job` and
     `get_job_status` agree.
   - Add `auto_workers: bool = False` to MCP `update_config()`, rejecting
     simultaneous `workers` and `auto_workers=True` with `ToolError` and
     resetting `workers` to `None` when `auto_workers=True`.
   - Add Qt-free `DesktopController.preview_workload(sources)` without modifying
     the existing `PySide6` UI while the HTML redesign prototype is finalized.

4. **Queue and journal hardening**:
   - Guard concurrent `run_job()` calls on an active `job_id` under
     `self._lock` before mutating status or saving to disk, with guaranteed
     cleanup in `finally:`.
   - Use `multiprocessing.get_context("spawn")` for `ProcessPoolExecutor`.
   - Suppress secondary `OSError` when persisting `JobStatus.INTERRUPTED` so
     the original `BaseException` is never masked.
   - Reject symlinked job files in `JobJournal.load()`.

## Consequences

- Light small batches stay single-worker (avoiding Windows `spawn` startup
  overhead), heavy or large batches surface clear granular task markers while
  keeping host CPU usage safely bounded, and Claude MCP retains full manual and
  automatic worker control.
- Existing persisted `JobRecord` JSON files continue to load without migration.
- Cross-platform `ProcessPoolExecutor` semantics are unified on `spawn`,
  eliminating Linux `popen_fork` deprecation warnings during MCP test runs.
- Non-blocking review notes (`bool`-as-`int` input checks, preserving recorded
  `source_bytes` on default failure results, narrow post-`finally` status save
  windows, and MCP `RuntimeError` wrapping) remain tracked for future polish.

## Alternatives considered

- **Persisting `WorkloadPlan` directly inside `JobRecord`**: rejected to avoid
  schema migration friction and stale plans when resuming after changing CPU
  hosts or `config.workers`.
- **Spawning one process per logical task marker**: rejected because large
  batches could saturate CPU/RAM with up to 64 simultaneous decoders.
- **Rewriting `PySide6` widgets immediately**: rejected until Mateus reviews
  and approves the interactive rectangular 3-zone HTML concept mockup.
