# 0002. Modular Package Layout and Shared Image Configuration

- Date: 2027-01-01
- Status: Accepted
- Order: none

## Context

FormatPhoto exposes three distinct user-facing surfaces: a desktop panel GUI
(`PySide6`), a local Claude MCP server/plugin, and a command-line interface
(CLI). If each surface defines its own configuration flags, defaults, or
validation rules, conversion behavior will drift between the desktop panel and
Claude automation, complicating testing and maintenance.

## Decision

The codebase uses a `src/` layout under `src/format_photo/` separated into
focused subpackages:

- `config/`: single shared image configuration module (`ImageConfig`) built
  with Pydantic, exporting validated defaults, presets, JSON persistence, and
  JSON Schema.
- `core/`: multi-format decoding, normalization, and lossless PNG encoding.
- `thumbnails/`: fast lightweight thumbnail extraction and local caching.
- `queue/`: resumable checkpointed job queue, progress event bus, and adaptive
  worker pool.
- `i18n/`: localization catalogs (`pt-BR`, `en`, `es`) and lookup helpers.
- `cli/`: command-line entrypoint.
- `desktop/`: `PySide6` (Qt 6) desktop panel UI.
- `claude_plugin/`: local MCP server and Claude plugin manifest.

All three surfaces (`desktop`, `claude_plugin`, and `cli`) consume
`format_photo.config` as the single source of truth for conversion settings
(compression level, metadata policy, color handling, collision policy, optional
resize, destination directory, and worker count). Optional heavy dependencies
(`mcp` and `PySide6`) are declared as package extras so the core engine and CI
stay lightweight.

## Consequences

- Identical validation, defaults, and JSON Schema power GUI forms, MCP tool
  arguments, and CLI options without duplicated rules.
- Core engine unit tests run quickly without installing Qt or MCP runtimes.
- Changing a field in `ImageConfig` affects all surfaces at once, so changes
  must remain backwards-compatible or versioned in saved job checkpoints.

## Alternatives considered

- **Separate configs per surface (GUI settings vs. MCP arguments)**: rejected
  because behavior would diverge between desktop and Claude conversions.
- **Flat single-module package**: rejected because mixing UI, MCP protocol,
  thumbnail caching, and multiprocessing queue logic makes boundaries harder
  to test and package independently.
