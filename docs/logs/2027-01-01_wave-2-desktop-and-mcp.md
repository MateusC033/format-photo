# Wave 2: Windows PySide6 desktop panel and local Claude MCP server

- Date: 2027-01-01
- Order: none
- Version: Unreleased (CHANGELOG)
- ADRs: 0010

## Goal

Deliver the two primary interactive surfaces ahead of Phase 3 hands-on
validation on Windows: the `PySide6` (Qt 6) desktop panel (`desktop/`) and the
strictly local `mcp 2.x` stdio server (`claude_plugin/`), sharing the exact
same `ImageConfig`, `JobJournal`, and `ConversionQueueManager`.

## What was done

- **Wave 2A (`desktop/`)** by **Windows PySide6 Desktop Engineer**:
  - `controller.py`: Qt-free `DesktopController` wrapping `load_config` /
    `save_config`, `Translator`, `ProgressEventBus`, `ThumbnailService`, and
    `ConversionQueueManager` (including `expand_dropped_paths` and
    `resumable_jobs`).
  - `widgets.py`: `ThumbnailGridWidget` (`IconMode`, `ExtendedSelection`,
    external drop + URL drag-out), `DestinationDropZone` (folder drops set
    destination; image drops convert directly), `ConfigPanel` (live shared
    `ImageConfig` editing + lossless size notice), `ActivityProgressBar`
    (indeterminate scan, determinate thumbnails/conversion, pause/resume/cancel),
    and `open_folder_in_os` (no `shell=True`).
  - `main_window.py`: dark-themed `FormatPhotoMainWindow` with toolbar,
    startup resumable-job banner, live `pt-BR`/`en`/`es` retranslation,
    daemon worker threads bridged via Qt signals (`_EventBridge`),
    `_scan_generation` guarding against stale scan races, scoped `Ctrl+A` on
    `thumbnail_grid`, and bounded `closeEvent` shutdown (`join(timeout=5.0)`).
  - `app.py`: `launch_desktop()` and `main()` (`format-photo-desktop`).
  - Tests: `tests/unit/test_desktop.py` (2 pure controller tests + 2 headless
    offscreen Qt widget tests).
- **Wave 2B (`claude_plugin/`)** by **Claude MCP Server Engineer**:
  - `security.py`: `FORMAT_PHOTO_ALLOWED_ROOTS` (fail-closed when explicitly
    set empty/separators), NUL/empty/traversal/symlink containment validation.
  - `server.py`: `create_mcp_server()` on `mcp==2.4.1` `MCPServer` (local
    `stdio`), 7 tools (`list_folder_images`, `get_config`, `update_config`,
    `start_conversion_job`, `resume_conversion_job`, `list_jobs`,
    `get_job_status`), `ToolError` wrapping, and `format-photo-mcp` entrypoint.
  - `manifest.py`: `build_claude_desktop_config()` emitting the ready-to-paste
    `mcpServers.format-photo` JSON config.
  - Tests: `tests/unit/test_claude_plugin.py` (9 tests).
- **Gate 2 (`Reviewer-Architect & Security`, read-only)**:
  - Round 1 returned `BLOCKED` on 1 MCP security gap (`list_folder_images` did
    not filter out-of-root symlinked files returned by `scan_folder`) plus
    error-wrapping and Windows desktop polish items.
  - Round 1 fixes applied across both packages (including removing all 7
    cross-platform `# type: ignore` comments via narrow
    `disallow_subclassing_any = false` override for `format_photo.desktop.*`),
    and focused re-review returned **`APPROVED`**.
- Updated `pyproject.toml` (`[project.scripts]` for all 3 entrypoints and
  narrow `PySide6` mypy override), `.github/workflows/ci.yml` (`--extra mcp`),
  `README.md`, `CHANGELOG.md`, and ADR `0010`.
- Rebuilt `format-photo-dev` Docker image cleanly (`healthy`).

## Tested

- Inside rebuilt Docker (`format-photo-dev`, `Up (healthy)`):
  - `docker compose exec -T dev ruff check .` — `All checks passed!`
  - `docker compose exec -T dev ruff format --check .` —
    `63 files already formatted`
  - `docker compose exec -T dev mypy --cache-dir /tmp/mypy-cache src` —
    `Success: no issues found in 33 source files`
  - `docker compose exec -T dev pytest` — `217 passed, 2 skipped, 2 warnings
    in 27.11s` (`popen_fork` deprecation warning under Linux asyncio; PySide6
    widget tests cleanly skipped)
  - `docker compose exec -T dev format-photo --help` — OK
- On Windows host (`uv` + CPython 3.12 + `PySide6 6.12.1` + `mcp 2.4.1`,
  `QT_QPA_PLATFORM=offscreen`):
  - `uv run ruff check .` — `All checks passed!`
  - `uv run mypy src` — `Success: no issues found in 33 source files`
  - `uv run pytest` — `219 passed in 29.64s`
  - `uv run format-photo --help` — OK

## Left for later

- **Phase 3 (current):** Mateus's real-world validation on Windows (desktop
  panel with real camera photos, pause/close/resume, drag-and-drop, PT/EN/ES
  switching, and live Claude Desktop/Code MCP integration).
- **Phase 4 (after Phase 3 approval):** automated Windows/macOS/Linux release
  builds (`release.yml` + `THIRD_PARTY_LICENSES.md` + SHA-256) and public
  GitHub Pages deployment (`pages.yml` + `site/`).

## Open questions

None.
