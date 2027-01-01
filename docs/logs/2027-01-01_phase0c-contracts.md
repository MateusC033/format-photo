# Phase 0C: Shared ImageConfig and frozen module contracts

- Date: 2027-01-01
- Order: none
- Version: Unreleased (CHANGELOG)
- ADRs: 0007

## Goal

Freeze the shared configuration schema (`ImageConfig`), module protocols,
checkpoint/resume data models, and thread-safe progress event bus before
launching parallel Phase 1A (`core/`, `thumbnails/`, `i18n/`), Phase 1B
(`queue/`, `cli/`), and Phase 2 (`desktop/`, `claude_plugin/`) agents.

## What was done

- Built by **Foundation Contract Engineer** subagent and reviewed by
  independent read-only **Reviewer-Architect & Security** (Gate 0):
  - `src/format_photo/config/models.py`, `store.py`, `__init__.py`: strict
    Pydantic v2 `ImageConfig`, `ResizeConfig`, enums, read-only `PRESETS`
    (`MappingProxyType` of frozen instances) + `PRESET_NAMES`, mutable copy
    `get_preset()`, `FORMAT_PHOTO_CONFIG_PATH` override, `utf-8-sig` read,
    atomic `.tmp` + `fsync` + `os.replace` writes with cleanup, and
    `export_json_schema()`.
  - `src/format_photo/core/contracts.py`, `__init__.py`: supported RAW, HEIF,
    and standard extensions, `classify_extension()`, `is_supported_image()`,
    `SourceImageInfo` (allows negative `mtime_ns`, normalizes `extension`
    lowercase), `ConversionResult` (enforced skip/success/failure invariants),
    and `ImageConverterProtocol`.
  - `src/format_photo/thumbnails/contracts.py`, `__init__.py`:
    `ThumbnailResult` and `ThumbnailServiceProtocol` (`[64, 1024]` range
    documented).
  - `src/format_photo/queue/contracts.py`, `__init__.py`: `JobStatus`,
    `ItemStatus`, `JobItem` (`completed == (status in {DONE, SKIPPED})`
    invariant), `JobRecord` (path-safe `job_id`, resume helpers), `EventKind`,
    `ProgressEvent`, and thread-safe fault-isolated `ProgressEventBus`.
  - `src/format_photo/i18n/contracts.py`, `__init__.py`: `DEFAULT_LOCALE`,
    `SUPPORTED_LOCALES`, and `TranslatorProtocol`.
  - Unit tests in `tests/unit/test_config.py` and
    `tests/unit/test_contracts.py`.
- Gate 0 caught 4 blocking defects in the initial pass (mutable `PRESETS`,
  unconstrained `JobItem.completed`/`status`, ambiguous
  `ConversionResult.succeeded`/`skipped`, and `SourceImageInfo.mtime_ns` /
  `extension` normalization). All 4 plus hardening (`locale` BCP-47 regex,
  `job_id` traversal guard, `utf-8-sig`, extra tests) were fixed in Round 1
  and re-reviewed with verdict **`APPROVED`**.
- Added ADR `0007` and updated `CHANGELOG.md`.
- Added local-only counterpoint progress timeline at
  `docs/progress/progresso.html` (excluded from Git via `.gitignore`).

## Tested

- Inside Docker (`format-photo-dev`):
  - `docker compose exec -T dev ruff check .` — `All checks passed!`
  - `docker compose exec -T dev ruff format --check .` —
    `30 files already formatted`
  - `docker compose exec -T dev mypy src` —
    `Success: no issues found in 15 source files`
  - `docker compose exec -T dev pytest` — `62 passed in 2.55s`
- On Windows host (`uv` + CPython 3.12):
  - `uv run pytest` — `62 passed in 2.78s`
- Verified `docs/progress/progresso.html` is ignored by `.gitignore`.

## Left for later

- Phase 1A parallel wave (3 agents): `core/`, `thumbnails/`, and `i18n/`
  catalogs (`pt-BR`, `en`, `es`).
- Phase 1B parallel wave (2 agents): `queue/` and `cli/`.
- Phase 2 parallel wave (2 agents): Windows `PySide6` desktop panel and local
  Claude MCP server.

## Open questions

None.
