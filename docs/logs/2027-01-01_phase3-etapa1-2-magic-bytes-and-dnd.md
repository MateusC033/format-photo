# Phase 3 (Etapa 1 & 2): Magic-byte sniffing, streaming thumbnails, and additive drag-and-drop

- Date: 2027-01-01
- Order: none
- Version: Unreleased (CHANGELOG)
- ADRs: none

## Goal

Fix the real-world failures discovered during Mateus's first Windows test on
Google Takeout `.CR2` exports (`takeout-1-001\IMG_7296.CR2`), stream thumbnails
into the desktop grid as each finishes, make drag-and-drop additive (preserving
existing items), enable dropping on the empty initial state, and surface clear
error details when a job finishes with errors.

## What was done

- **`src/format_photo/core/decoders.py` & `__init__.py`**:
  - Added `sniff_image_category()` reading at most 32 bytes (read-only) to
    detect JPEG, PNG, GIF, WebP, BMP, HEIF/HEIC, AVIF, and CRX headers while
    leaving ambiguous TIFF headers to extension dispatch.
  - Added `_decode_with_pillow()` and `rawpy.LibRawError` -> Pillow fallback
    in `decode_image()`, re-raising the original `LibRawError` if Pillow also
    fails so genuinely corrupt RAW files keep their descriptive error.
- **`src/format_photo/thumbnails/service.py`**:
  - Reused `sniff_image_category()` and added `rawpy.LibRawError` -> Pillow
    fallback (preserving the original `LibRawError` on double failure).
  - Enriched `THUMBNAIL_READY` and `THUMBNAIL_FAILED` event `detail` payloads
    with `thumbnail_path` / `error_message` for live UI updates.
- **`src/format_photo/desktop/widgets.py` & `main_window.py`**:
  - Added `EmptyStateDropLabel` so dropping files/folders onto the empty
    window works immediately.
  - Added `ThumbnailGridWidget.append_images()` (deduplicated, preserving
    existing items and selection) and `mark_item_error()` (tooltip error info).
  - Painted thumbnails immediately upon `EventKind.THUMBNAIL_READY` inside
    `_on_progress_event`.
  - Switched drag-and-drop to additive (`scan_finished(int, list, bool)` with
    `append=True` and main-thread `existing_keys` snapshot), generating
    thumbnails only for newly added items.
  - Surfaced `cli.convert_summary` plus first failed filename/reason in
    `activity_bar.detail_label` on `JobStatus.COMPLETED_WITH_ERRORS`.
- Added regression tests in `tests/unit/test_core.py`,
  `tests/unit/test_thumbnails.py`, and `tests/unit/test_desktop.py`.
- Independent read-only review verified original-file safety, thread-safety,
  and contract preservation; both flagged blockers (`_make_rgb_image` typo and
  `LibRawError` message preservation) were fixed and verified.

## Tested

- Inside Docker (`format-photo-dev`):
  - `ruff check .` — `All checks passed!`
  - `ruff format --check .` — `64 files already formatted`
  - `mypy --cache-dir /tmp/mypy-cache src` —
    `Success: no issues found in 33 source files`
  - `pytest` — `220 passed, 3 skipped, 2 warnings in 14.81s`
- On Windows host (`uv` + `PySide6 6.12.1` + `mcp 2.4.1`,
  `QT_QPA_PLATFORM=offscreen`):
  - `uv run ruff check .` — `All checks passed!`
  - `uv run mypy src` — `Success: no issues found in 33 source files`
  - `uv run pytest` — `223 passed in 16.53s`
- Read-only smoke check on real `IMG_7296.CR2` (output in temp dir, deleted
  afterwards; original byte size unchanged):
  - `sniff: standard`
  - `convert: True 4000 6000 9230461 None None`
  - `thumb: True 171 256 None`
  - `SMOKE_OK`

## Left for later

- Mateus's re-test on Windows (including resuming the previous `4/4` job if
  desired) and sharing thumbnail ideas.
- Phase 3 Etapa 3: visual redesign of the PySide6 desktop panel.
- Phase 3 Etapa 4: live Claude Desktop/Code MCP validation.
- Phase 4: Windows/macOS/Linux releases (`release.yml`) and GitHub Pages site.

## Open questions

None.
