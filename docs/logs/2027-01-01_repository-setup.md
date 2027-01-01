# Repository setup

- Date: 2027-01-01
- Order: none
- Version: Unreleased (CHANGELOG)
- ADRs: 0001, 0002, 0003, 0004, 0005

## Goal

Establish the initial directory layout, documentation scaffolding, Apache 2.0
licensing, foundational ADRs, Python packaging, CI workflow, and local Git
configuration for `format-photo`, following the documentation standard of
`new-job` while keeping documentation-rule files, `docs/planning/`,
`docs/study/`, and root animation drafts out of GitHub via `.gitignore`.

## What was done

- Created the `src/format_photo/` Python package structure with module
  entrypoints for `config`, `core`, `thumbnails`, `queue`, `i18n` (with
  `locales/`), `cli`, `desktop`, and `claude_plugin`.
- Created placeholder directories for `tests/unit/`, `tests/integration/`,
  `site/`, `.github/workflows/`, `docs/planning/`, and `docs/study/`.
- Added Apache License 2.0 (`LICENSE`, fetched verbatim from apache.org with
  `Copyright 2027 Mateus Caldeira`), `NOTICE`, and `CONTRIBUTING.md`.
- Added `README.md`, `CHANGELOG.md`, `.gitattributes` (LF normalization and
  binary image/font markers), and `.gitignore`.
- Added local documentation scaffolding mirroring `new-job`: `CLAUDE.md`,
  `docs/README.md`, `docs/conventions.md`, `docs/architecture/README.md`,
  `docs/adr/README.md`, and `docs/logs/README.md`. All documentation-rule
  files, `docs/planning/`, `docs/study/`, and root animation drafts
  (`/ROTEIRO_CENAS.md`, `/cena_*.gif`) are excluded via `.gitignore`.
- Recorded foundational ADRs `0001`–`0005` covering licensing and third-party
  compliance, modular layout and shared `ImageConfig`, v1 camera formats and
  lossless PNG pipeline, fast thumbnail extraction and resumable adaptive
  worker queue, and `PySide6`/MCP/`i18n` phased OS rollout.
- Added `pyproject.toml`, generated `uv.lock` (Python 3.11+ / CPython 3.12.16
  locally), added `tests/unit/test_package_smoke.py`, and configured GitHub
  Actions CI (`.github/workflows/ci.yml`) for Windows and Ubuntu across Python
  3.11 and 3.12.
- Initialized the local Git repository on branch `main`, committed the public
  files, and prepared the public GitHub repository `MateusC033/format-photo`.

## Tested

- `uv sync --python 3.12 --extra dev` — passed (CPython 3.12.16; resolved 57
  packages, installed 24 packages including `pillow==13.0.0`,
  `pillow-heif==1.9.0`, `rawpy==0.28.0`, `pydantic==2.14.4`, `pytest==9.2.0`,
  `ruff==0.17.8`, `mypy==2.5.0`).
- `uv run ruff check .` — `All checks passed!`
- `uv run ruff format --check .` — `19 files already formatted`
- `uv run mypy src` — `Success: no issues found in 9 source files`
- `uv run pytest` — `2 passed in 0.10s`
- Verified `.gitignore` exclusions with `git status --ignored -uall --short`.

## Left for later

- Phase 1 implementation: `format_photo.config`, `format_photo.core`,
  `format_photo.thumbnails`, `format_photo.queue`, and `format_photo.i18n`
  catalogs (`pt-BR`, `en`, `es`).
- Phase 2 implementation: Windows `PySide6` desktop panel and local Claude MCP
  server integration.
- Phase 3: End-to-end validation on Windows.
- Phase 4: Cross-platform release workflows (Windows, macOS, Linux) and public
  GitHub Pages deployment (`site/`).

## Open questions

None.
