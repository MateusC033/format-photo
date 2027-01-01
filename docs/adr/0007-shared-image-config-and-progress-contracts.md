# 0007. Shared ImageConfig Schema, Event Bus, and Module Contracts

- Date: 2027-01-01
- Status: Accepted
- Order: none

## Context

Phase 0C freezes the shared contracts before Phase 1A (`core/`, `thumbnails/`,
`i18n/`), Phase 1B (`queue/`, `cli/`), and Phase 2 (`desktop/`,
`claude_plugin/`) proceed in parallel waves. Every surface must share one
validated configuration schema, consistent outcome/resume semantics, and a
thread-safe progress event model without pulling heavy native codecs or UI
frameworks into contract modules.

## Decision

1. **Shared `ImageConfig` (`format_photo.config`)**:
   - Implemented with strict Pydantic v2 models (`extra="forbid"`,
     `validate_assignment=True`) covering `output_format="png"`,
     `compress_level` (0–9), `optimize_png`, `metadata_policy` (`keep`,
     `strip_gps`, `strip_all`), `color_space` (`srgb`, `preserve`),
     `auto_orient_exif`, frozen `ResizeConfig`, `collision_policy` (`rename`,
     `skip`, `overwrite`), `workers` (`None` = auto), `thumbnail_size`
     (64–1024), `thumbnail_format` (`webp` | `jpeg`), `output_dir`, and
     BCP-47-validated `locale` (open for future Asian locales; `i18n/`
     allow-lists against `SUPPORTED_LOCALES` and falls back to `DEFAULT_LOCALE`).
   - Built-in presets (`lossless_default`, `fast_lossless`,
     `share_safe_no_gps`, `clean_no_metadata`) are exposed read-only via
     `MappingProxyType` holding frozen instances (`PRESETS`, `PRESET_NAMES`);
     `get_preset(name)` always returns a fresh mutable `ImageConfig`.
   - `load_config` / `save_config` use UTF-8 (`utf-8-sig` on read for Windows
     BOM compatibility), `FORMAT_PHOTO_CONFIG_PATH` override, and atomic
     sibling `.tmp` + `fsync` + `os.replace` writes with cleanup on error.
   - `export_json_schema()` emits the JSON Schema shared by GUI forms and MCP
     tool descriptions.

2. **Frozen module contracts (pure Pydantic + stdlib, zero heavy imports)**:
   - `core/contracts.py`: supported RAW/HEIF/standard extension sets,
     case-insensitive `classify_extension`, `SourceImageInfo` (allows negative
     `mtime_ns`, normalizes `extension` lowercase), `ConversionResult`
     enforcing unambiguous invariants (`SKIP` => `succeeded=True,
     skipped=True`; non-skipped success requires `destination`; failure
     requires `skipped=False` plus non-empty error code/message), and
     `ImageConverterProtocol`.
   - `thumbnails/contracts.py`: `ThumbnailResult` and
     `ThumbnailServiceProtocol` (expected size range `[64, 1024]`).
   - `queue/contracts.py`: `JobStatus`, `ItemStatus`, `JobItem` enforcing
     `completed == (status in {DONE, SKIPPED})`, `JobRecord` with path-safe
     `job_id` validation (`".." not in job_id`, rejecting path separators) and
     `pending_count` / `pending_items` covering all non-completed items
     (`PENDING`, interrupted `RUNNING`, retryable `FAILED`), plus
     `ProgressEvent` and thread-safe, fault-isolated `ProgressEventBus`.
   - `i18n/contracts.py`: `DEFAULT_LOCALE = "pt-BR"`,
     `SUPPORTED_LOCALES = ("pt-BR", "en", "es")`, and `TranslatorProtocol`.

## Consequences

- Parallel Phase 1A/1B/2 agents build against locked, tested, strictly typed
  contracts with zero risk of drifting `ImageConfig` or outcome semantics.
- Invalid checkpoint states, mutable preset poisoning, and unsafe `job_id`
  values are rejected at validation time.
- Any future contract change requires a coordinated update or a superseding
  ADR plus bumping `schema_version` when serialized formats change.

## Alternatives considered

- **Plain dataclasses or TypedDicts**: rejected because they lack runtime
  validation, JSON round-tripping, and automatic JSON Schema generation needed
  by the GUI and Claude MCP server.
- **Unconstrained booleans on `JobItem` and `ConversionResult`**: rejected
  after Gate 0 review flagged contradictory resume/skip states.
