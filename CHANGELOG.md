# Changelog

All notable changes to this project are documented here.
Format: Keep a Changelog. Versioning: Semantic Versioning.

## [Unreleased]
### Added
- Initial repository setup: `src/format_photo/` package structure (`config`,
  `core`, `thumbnails`, `queue`, `i18n`, `cli`, `desktop`, `claude_plugin`),
  `tests/`, `site/`, `.github/workflows/`, `README.md`, `CHANGELOG.md`, and
  `.gitattributes`. ([log](docs/logs/2027-01-01_repository-setup.md))
- Apache License 2.0 (`LICENSE`), `NOTICE`, and `CONTRIBUTING.md`.
  ([log](docs/logs/2027-01-01_repository-setup.md))
- Python packaging and tool configuration (`pyproject.toml`, `uv.lock`) with
  `Pillow`, `pillow-heif`, `rawpy`, and `pydantic` core dependencies, optional
  `mcp` and `desktop` (`PySide6`) extras, and package smoke tests.
  ([log](docs/logs/2027-01-01_repository-setup.md))
- Foundational ADRs `0001`–`0005` covering licensing, modular architecture and
  shared config, v1 formats and lossless PNG pipeline, thumbnails and resumable
  adaptive worker queue, and `PySide6`/MCP/`i18n` phased rollout.
  ([log](docs/logs/2027-01-01_repository-setup.md))
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) running Ruff, mypy,
  and pytest on Windows and Ubuntu for Python 3.11 and 3.12.
  ([log](docs/logs/2027-01-01_repository-setup.md))
- Multi-stage Docker environment (`Dockerfile`, `docker-compose.yml`,
  `.dockerignore`) with non-root `app` user, isolated `/opt/venv`, `dev` and
  `runtime` targets, and ADR `0006` formalizing the Docker workflow and
  multi-agent team gates. ([log](docs/logs/2027-01-01_docker-and-workplan.md))
- Frozen Phase 0C contracts (`config`, `core`, `thumbnails`, `queue`, `i18n`):
  shared Pydantic `ImageConfig` with read-only presets, JSON Schema export, and
  atomic persistence; `SourceImageInfo` and `ConversionResult` invariants;
  `JobItem` / `JobRecord` resume semantics; thread-safe `ProgressEventBus`;
  ADR `0007`; and unit tests (`62 passed`).
  ([log](docs/logs/2027-01-01_phase0c-contracts.md))
- Wave 1A core foundation: multi-format PNG conversion engine (`core/`),
  sharded WebP/JPEG thumbnail service with RAW preview extraction
  (`thumbnails/`), `pt-BR`/`en`/`es` localization catalogs with allow-list
  translator (`i18n/`), and ADR `0008`.
  ([log](docs/logs/2027-01-01_wave-1a-core-thumbnails-i18n.md))
- Wave 1B orchestration and CLI: atomic checkpoint `JobJournal`,
  `spawn`-safe adaptive `ProcessPoolExecutor` workers,
  `ConversionQueueManager` with RAW+JPEG target reservation and separate
  thumbnail lane (`queue/`), `target_override` support on
  `PngImageConverter`, localized stdlib CLI (`format-photo`), and ADR `0009`.
  ([log](docs/logs/2027-01-01_wave-1b-queue-and-cli.md))
- Wave 2 surfaces: Windows-first `PySide6` desktop panel (`format-photo-desktop`
  with fast thumbnail grid, Explorer-style multi-selection, drag-and-drop,
  resumable banner, live `pt-BR`/`en`/`es` switching, and shared `ImageConfig`),
  local `mcp 2.4.1` Claude MCP server (`format-photo-mcp` with 7 tools and
  path-security guard), CI `--extra mcp`, and ADR `0010`.
  ([log](docs/logs/2027-01-01_wave-2-desktop-and-mcp.md))
- Workload-aware task-marker planner (`plan_workload`, `plan_items_workload`,
  `WorkloadTask`, `WorkloadPlan`, `measure_source_bytes`) partitioning batches
  by both file count and byte size independently of CPU-bounded automatic
  workers, surfaced in queue progress events, `DesktopController.preview_workload()`,
  and Claude MCP job summaries plus `update_config(auto_workers=True)`
  (ADR `0011`).
  ([log](docs/logs/2027-01-01_phase3-r2-workload-markers-and-ui-concept.md))
- Full Japanese (`ja`), Simplified Chinese (`zh-CN`), and Korean (`ko`)
  localization catalogs (70 keys each, 100% key and placeholder parity with
  `pt-BR`, `en`, and `es`) with expanded `SUPPORTED_LOCALES`, regional tag
  normalization, cache-identity tests, and interpolation coverage.
  ([log](docs/logs/2027-01-01_cjk-locales-ja-zh-ko.md))

### Fixed
- Magic-byte sniffing (`sniff_image_category`) and `rawpy` -> Pillow fallback
  so misnamed camera exports (such as Google Takeout JPEGs with `.CR2`
  extension) decode for both PNG conversion and thumbnails while preserving
  original `LibRawError` messages on corrupt RAW files.
  ([log](docs/logs/2027-01-01_phase3-etapa1-2-magic-bytes-and-dnd.md))
- Desktop panel now streams thumbnails progressively as `THUMBNAIL_READY`
  events arrive, appends dropped files/folders without clearing existing items,
  accepts drops on the empty state, and displays failure summaries and tooltip
  details on `COMPLETED_WITH_ERRORS`.
  ([log](docs/logs/2027-01-01_phase3-etapa1-2-magic-bytes-and-dnd.md))
- Hardened queue execution and journal loading: concurrent `run_job()` guard on
  active `job_id`, cross-platform `spawn` `ProcessPoolExecutor` (eliminating
  Linux `popen_fork` warnings in MCP runs), non-masking `OSError` logging when
  persisting `INTERRUPTED`, and symlink rejection in `JobJournal.load()`.
  ([log](docs/logs/2027-01-01_phase3-r2-workload-markers-and-ui-concept.md))
