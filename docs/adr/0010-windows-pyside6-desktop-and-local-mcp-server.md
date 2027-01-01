# 0010. Windows PySide6 Desktop Panel and Local Claude MCP Server

- Date: 2027-01-01
- Status: Accepted
- Order: none

## Context

Wave 2 delivers the two primary interactive surfaces specified by Mateus
before Phase 3 hands-on Windows validation: a simple local desktop panel for
browsing thumbnails, selecting photos, dragging them to a destination folder,
and tracking loading/conversion progress; and a strictly local Claude MCP
server sharing the exact same `ImageConfig` and resumable `ConversionQueueManager`.

## Decision

1. **Windows-first `PySide6` desktop panel (`src/format_photo/desktop/`)**:
   - `controller.py` stays 100% Qt-free so core orchestration tests run in
     headless Linux containers and CI without installing Qt.
   - `widgets.py` provides `ThumbnailGridWidget` (`IconMode`,
     `ExtendedSelection` matching Windows Explorer click/`Ctrl`/`Shift`/`Ctrl+A`/rubber-band
     selection, external drop support, and dragging selected file URLs out),
     `DestinationDropZone` (folder drops set destination; dragged image drops
     start conversion straight into destination), `ConfigPanel` (persists
     shared `ImageConfig` live), and `ActivityProgressBar` (indeterminate
     during folder scan, determinate during thumbnails and conversion, with
     Pause/Resume/Cancel controls).
   - `main_window.py` keeps UI responsive with daemon worker threads bridging
     `ProgressEventBus` through Qt signals, shows a startup resumable-job
     banner whenever incomplete checkpoints exist, supports live `pt-BR`/`en`/`es`
     retranslation, and pauses cleanly in `closeEvent`.
   - Registered as `format-photo-desktop`.

2. **Local Claude MCP server (`src/format_photo/claude_plugin/`)**:
   - Built on official **`mcp` SDK v2 (`mcp.server.mcpserver.MCPServer`)**
     using local `stdio` transport (zero outbound HTTP/network traffic).
   - `security.py` rejects empty/non-string/NUL inputs and enforces optional
     `FORMAT_PHOTO_ALLOWED_ROOTS` directory containment (including blocking
     `..` and symlink escapes, including inside scanned directories).
   - `server.py` exposes 7 tools: `list_folder_images`, `get_config`,
     `update_config`, `start_conversion_job` (non-mutating overrides),
     `resume_conversion_job`, `list_jobs`, and `get_job_status`.
   - `manifest.py` generates the ready-to-paste `mcpServers.format-photo`
     JSON snippet for Claude Desktop / Claude Code.
   - Registered as `format-photo-mcp`.

3. **CI and optional typing boundary**:
   - `.github/workflows/ci.yml` installs `--extra dev --extra mcp` so MCP
     protocol and security tests execute on Windows and Ubuntu.
   - `pyproject.toml` sets `ignore_missing_imports = true` for `PySide6.*` so
     `mypy --strict` verifies the entire `src/` tree inside Docker and CI even
     without Qt installed; full headless Qt widget tests run on Windows.

## Consequences

- Desktop GUI, Claude MCP server, and CLI all read and write the exact same
  `config.json` and `JobJournal` checkpoints.
- Interactive Windows validation (Phase 3) can start immediately while keeping
  Docker and CI fast and lightweight.
- macOS and Linux desktop packaging remain cleanly gated for Phase 4 after
  Mateus validates Windows.

## Alternatives considered

- **Separate MCP configuration schema**: rejected because it violates the
  shared-config invariant (ADR `0002`).
- **Using `mcp<2` `FastMCP` API**: rejected to stay current on the installed
  `mcp 2.4.1` `MCPServer` API.
- **Installing full `PySide6` inside headless Linux CI/Docker**: rejected to
  keep container images and CI fast while testing Qt widgets on Windows.
