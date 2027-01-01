# 0005. PySide6 Desktop UI, Local Claude MCP Server, i18n, and Phased Rollout

- Date: 2027-01-01
- Status: Accepted
- Order: none

## Context

FormatPhoto must deliver an intuitive desktop panel supporting fast thumbnail
grids, native Windows-style multi-selection (`Ctrl`, `Shift`, `Ctrl+A`, rubber
band), drag-and-drop into destination folders, and continuous loading/progress
indicators—while also integrating locally with Claude via an MCP server and
supporting multiple languages from the start. Shipping all three operating
systems before stabilizing the engine and UI would slow down iteration.

## Decision

1. **Desktop UI stack (`desktop/`)**: **PySide6 (Qt 6)**, chosen for native
   high-performance model/view thumbnail grids, built-in multi-selection
   behaviors matching Windows Explorer, native drag-and-drop, and future
   cross-platform portability to macOS and Linux.
2. **Claude integration (`claude_plugin/`)**: official Python **`mcp` SDK**,
   exposing a strictly local MCP server (stdio) so users can inspect folders,
   update the shared `ImageConfig`, start/resume jobs, and check progress
   through Claude without uploading images to external services.
3. **Internationalization (`i18n/`)**: initial user-facing catalogs for
   Portuguese (`pt-BR`), English (`en`), and Spanish (`es`), structured with
   stable message keys so Asian locales (e.g. `ja`, `zh-CN`, `ko`) can be added
   later without refactoring UI or MCP code.
4. **Phased rollout**:
   - Phase 1: Core engine, shared config, thumbnail pipeline, resumable queue,
     and GitHub Actions CI (`ci.yml`).
   - Phase 2: Windows `PySide6` desktop panel and local Claude MCP server.
   - Phase 3: End-to-end validation and testing on Windows.
   - Phase 4: Cross-platform release builds (Windows, macOS, Linux) and public
     GitHub Pages launch (`site/`).

## Consequences

- Desktop interactions feel native and stay responsive under large image
  folders.
- Both the Windows desktop panel and Claude MCP server share the exact same
  core engine, checkpoint journal, and configuration module.
- `PySide6` increases packaged desktop binary size compared to minimal
  toolkits, which is accepted in exchange for grid performance, drag-and-drop,
  and Qt's cross-platform support.

## Alternatives considered

- **CustomTkinter**: smaller bundle size, but lacks robust virtualized
  thumbnail grids, native Explorer-style multi-selection, and mature
  drag-and-drop support.
- **Simultaneous Windows/macOS/Linux UI releases in Phase 1**: rejected to
  keep early iteration fast while the engine, UI layout, and website branding
  are refined.
