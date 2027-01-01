# 0004. Fast Thumbnail Pipeline and Resumable Adaptive Worker Queue

- Date: 2027-01-01
- Status: Accepted
- Order: none

## Context

When a user opens a folder containing dozens or hundreds of RAW or HEIC
photos, generating full-resolution PNGs just to preview them would stall the
interface and waste disk space. Additionally, large batch conversions can be
interrupted (user cancellation, app closure, or power loss) and must resume
cleanly without redoing completed work or blocking UI feedback.

## Decision

FormatPhoto splits browsing and conversion into two coordinated lanes backed
by a decoupled progress event bus:

1. **Fast thumbnail lane (`thumbnails/`)**: browsing a folder never converts
   images to PNG. For RAW files, `rawpy.extract_thumb()` extracts embedded
   camera JPEG previews in milliseconds (falling back to fast downscaled decode
   if missing). Other formats are quickly downscaled into lightweight WebP/JPEG
   thumbnails (~256 px) stored in a local cache keyed by path, size, and
   modification time.
2. **Resumable job queue (`queue/`)**: each conversion request is persisted
   to a local checkpoint journal recording the job ID, destination directory,
   `ImageConfig` snapshot, and item list with explicit completion state
   (`completed: bool` plus status `pending | running | done | failed` and error
   detail). An item is marked `completed = True` only after its atomic
   `.tmp -> .png` commit succeeds. On restart or resume, already completed
   items are skipped automatically.
3. **Partitioned queues and adaptive worker pool**: logical queues are
   partitioned by workload/job (`thumbnails` kept separate from conversion
   jobs) so browsing never waits behind heavy conversions. Execution uses an
   adaptive `ProcessPoolExecutor` sized from CPU core count and safety limits
   (1–2 workers on modest machines; multi-core scaling on stronger machines to
   bypass Python's GIL).
4. **Progress event bus**: folder scanning, thumbnail loading, queuing, item
   start/completion, errors, pauses, and job summaries emit structured events
   consumed uniformly by the desktop UI progress bars, CLI output, and Claude
   MCP status tool.

## Consequences

- Folder previews appear quickly with minimal RAM/disk overhead.
- Interrupted batches recover deterministically without losing progress or
  corrupting outputs, and a single unreadable image fails in isolation without
  aborting the rest of the batch.
- Persisting checkpoints and managing worker processes adds modest
  orchestration complexity compared to a simple synchronous `for` loop, which
  is mitigated by keeping all state inside `queue/` and covering interruption
  recovery in automated tests.

## Alternatives considered

- **Converting directly to PNG for previews**: rejected as far too slow and
  disk-heavy for camera folders.
- **In-memory Python list with no persistence**: rejected because any crash or
  restart loses batch progress.
- **Thread-only pool (`ThreadPoolExecutor`)**: rejected as the sole executor
  because CPU-bound PNG encoding and RAW demosaicing benefit from separate
  processes under Python's GIL.
