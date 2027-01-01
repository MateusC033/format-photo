# FormatPhoto

Local camera photo converter to lossless PNG. FormatPhoto runs 100% locally in
Python and converts camera RAW (`CR2`, `CR3`, `NEF`, `ARW`, `DNG`, `RAF`,
`ORF`, `RW2`), `HEIC`/`HEIF`, and standard/web formats (`JPEG`, `WebP`, `TIFF`,
`BMP`, `GIF`, `AVIF`, `PNG`) into lossless PNG while keeping source files
untouched. A single shared image configuration module drives the `PySide6`
desktop panel, the local Claude MCP server/plugin, and the CLI. Initial UI
languages are Portuguese (`pt-BR`), English (`en`), and Spanish (`es`), with
an `i18n` layout ready for additional locales. Licensed under
[Apache License 2.0](LICENSE).

## Structure

- `src/format_photo/config/`: shared Pydantic `ImageConfig` module, presets,
  atomic JSON persistence, and JSON Schema.
- `src/format_photo/core/`: scanner, multi-format decoders, EXIF/ICC/resize
  normalizer, and atomic lossless PNG converter.
- `src/format_photo/thumbnails/`: sharded SHA-256 WebP/JPEG thumbnail cache
  and fast RAW preview extraction service.
- `src/format_photo/queue/`: atomic checkpoint `JobJournal`, `spawn`-safe
  adaptive worker pool, and `ConversionQueueManager`.
- `src/format_photo/i18n/`: `pt-BR`, `en`, and `es` localization catalogs and
  allow-list translator.
- `src/format_photo/cli/`: stdlib CLI (`format-photo`).
- `src/format_photo/desktop/`: Windows-first `PySide6` (Qt 6) desktop panel
  (`format-photo-desktop`).
- `src/format_photo/claude_plugin/`: local `mcp 2.x` stdio server and manifest
  helper (`format-photo-mcp`).
- `tests/`: unit (`tests/unit/`) and integration (`tests/integration/`) test
  suites.
- `site/`: public GitHub Pages landing page.
- `.github/workflows/`: CI workflow (`ci.yml`), plus Phase 4 Pages/release
  workflows.
- `docs/adr/` and `docs/logs/`: architectural decision records and work logs.

## Running locally

> **End users vs. developers:** Windows end users will download a standalone
> installer/executable from GitHub Releases (Phase 4) with **no Docker or
> Python required**. Docker is only for developers, QA, and contributors.

Using [`uv`](https://docs.astral.sh/uv/) (Python 3.11+, 3.12 recommended):

```bash
# Desktop panel (Windows) + Claude MCP server + CLI
uv sync --python 3.12 --extra dev --extra mcp --extra desktop
uv run format-photo-desktop

# CLI examples
uv run format-photo scan ./photos
uv run format-photo convert ./photos --out ./pngs
uv run format-photo resume --list
```

Local Claude MCP server snippet (`claude_desktop_config.json` or `.mcp.json`):

```json
{
  "mcpServers": {
    "format-photo": {
      "command": "uv",
      "args": ["--directory", "/path/to/format-photo", "run", "format-photo-mcp"]
    }
  }
}
```

Using Docker for reproducible engine/CLI/MCP development (isolated `/opt/venv`):

```bash
docker compose up -d dev
docker compose --profile runtime run --rm runtime
```

## Testing

```bash
# On host (includes headless PySide6 desktop tests)
QT_QPA_PLATFORM=offscreen uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src

# Inside Docker dev container (engine, CLI, MCP, QA)
docker compose exec -T dev ruff check .
docker compose exec -T dev ruff format --check .
docker compose exec -T dev mypy src
docker compose exec -T dev pytest
```

## Deploying

FormatPhoto rolls out in phases via GitHub Actions (`.github/workflows/`):

1. Core engine, shared config, thumbnails, resumable queue, CLI, and CI checks
   (done).
2. Windows `PySide6` desktop panel and local Claude MCP server (done).
3. End-to-end validation on Windows (current).
4. Automated Windows, macOS, and Linux release builds alongside the public
   GitHub Pages site (`site/`).

## Documentation

- Architecture decisions: `docs/adr/`
- Work logs: `docs/logs/`
- Release history: [CHANGELOG.md](CHANGELOG.md)
- Contributing guide: [CONTRIBUTING.md](CONTRIBUTING.md)
- License and notices: [LICENSE](LICENSE), [NOTICE](NOTICE)
