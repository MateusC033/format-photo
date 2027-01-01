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

- `src/format_photo/config/`: shared Pydantic `ImageConfig` module and JSON
  Schema used by the desktop GUI, Claude MCP server/plugin, and CLI.
- `src/format_photo/core/`: PNG conversion engine (decoders, EXIF/ICC
  normalizer, lossless PNG encoder with atomic writes).
- `src/format_photo/thumbnails/`: fast lightweight thumbnail extraction and
  local cache for responsive folder browsing.
- `src/format_photo/queue/`: resumable checkpointed job queue, progress event
  bus, and adaptive worker pool.
- `src/format_photo/i18n/`: localization catalogs (`pt-BR`, `en`, `es`) and
  locale helpers.
- `src/format_photo/cli/`: command-line interface.
- `src/format_photo/desktop/`: local `PySide6` (Qt 6) desktop panel UI.
- `src/format_photo/claude_plugin/`: local Claude MCP server and plugin
  manifest.
- `tests/`: unit (`tests/unit/`) and integration (`tests/integration/`) test
  suites.
- `site/`: public GitHub Pages landing page.
- `.github/workflows/`: CI, GitHub Pages, and release workflows.
- `docs/adr/` and `docs/logs/`: architectural decision records and work logs.

## Running locally

Requires [`uv`](https://docs.astral.sh/uv/) and Python 3.11+ (3.12
recommended), or Docker Desktop for the containerized dev environment.

```bash
uv sync --python 3.12 --extra dev
```

Optional surface extras:

```bash
uv sync --python 3.12 --extra dev --extra mcp
uv sync --python 3.12 --extra dev --extra desktop
```

Using Docker (isolated `/opt/venv`, no collision with local `.venv`):

```bash
docker compose up -d dev
docker compose --profile runtime run --rm runtime
```

## Testing

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
```

Inside the running Docker dev container:

```bash
docker compose exec -T dev ruff check .
docker compose exec -T dev ruff format --check .
docker compose exec -T dev mypy src
docker compose exec -T dev pytest
```

## Deploying

FormatPhoto rolls out in phases via GitHub Actions (`.github/workflows/`):

1. Core engine, shared config, thumbnails, resumable queue, and CI checks
   (`.github/workflows/ci.yml`).
2. Windows `PySide6` desktop panel and local Claude MCP server integration.
3. End-to-end validation on Windows.
4. Automated Windows, macOS, and Linux release builds alongside the public
   GitHub Pages site (`site/`).

## Documentation

- Architecture decisions: `docs/adr/`
- Work logs: `docs/logs/`
- Release history: [CHANGELOG.md](CHANGELOG.md)
- Contributing guide: [CONTRIBUTING.md](CONTRIBUTING.md)
- License and notices: [LICENSE](LICENSE), [NOTICE](NOTICE)
