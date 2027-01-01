# Wave 1A: Core PNG engine, fast thumbnails, and i18n catalogs

- Date: 2027-01-01
- Order: none
- Version: Unreleased (CHANGELOG)
- ADRs: 0008

## Goal

Implement the three disjoint foundation packages in parallel against the
frozen Phase 0C contracts: `core/` (lossless multi-format PNG conversion
engine), `thumbnails/` (fast sharded WebP/JPEG preview service), and `i18n/`
(`pt-BR`, `en`, `es` localization catalogs and allow-list translator).

## What was done

- **Wave 1A-1 (`core/`)** by **Core PNG Engine Engineer**:
  - `scanner.py`: sorted folder discovery using `os.walk(..., followlinks=False)`
    for recursive scans (unreadable subdirectories skip cleanly) and
    `FOLDER_SCAN_*` progress events.
  - `decoders.py`: single idempotent `ensure_heif_registered()`, `rawpy` RAW
    decoding, Pillow multi-format decoding copied in memory before closing file
    handles, and mapped `ImageDecodeError` (including `DecompressionBombError`,
    `SyntaxError`, `EOFError`, `struct.error`).
  - `normalizer.py`: EXIF auto-orient transpose + tag `274 -> 1` reset,
    alpha-preserving ICC-to-sRGB conversion, stale `img.info["icc_profile"]`
    and `img.info["exif"]` cleanup, non-upscaling proportional resize, and
    `MetadataPolicy` (`KEEP`, `STRIP_GPS` removing tag `34853`, `STRIP_ALL`).
  - `converter.py`: `PngImageConverter` with `resolve()` + `os.path.samefile()`
    source-overwrite guard, short `.fp-` temp prefix, atomic
    `flush` + `os.fsync` + closed-handle `os.replace`, and `.tmp` cleanup.
  - Tests: `tests/unit/test_core.py` (35 tests).
- **Wave 1A-2 (`thumbnails/`)** by **Thumbnail Pipeline Engineer**:
  - `cache.py`: sharded SHA-256 cache (`key[:2]/<key>.<ext>`), strict key
    regex `^[A-Za-z0-9_-]{2,128}$` + Windows reserved device-name rejection,
    symlink-safe `clear_cache()`.
  - `service.py`: `ThumbnailService` (WebP/JPEG only, never PNG),
    `rawpy.extract_thumb()` fast path + `half_size=True` fallback, shared
    `ensure_heif_registered()`, atomic `.fp-thumb-` writes, hardened exception
    handling, and bounded `ThreadPoolExecutor` `generate_batch()` preserving
    input order with monotonic `THUMBNAIL_*` events.
  - Tests: `tests/unit/test_thumbnails.py` (19 tests).
- **Wave 1A-3 (`i18n/`)** by **Localization i18n Engineer**:
  - `locales/{pt-BR,en,es}.json`: 70 sorted dot-namespaced keys with 100% key
    and `{placeholder}` parity (removed `.gitkeep`).
  - `translator.py`: strict allow-list `normalize_locale()`, canonical-keyed
    `@lru_cache`, immutable `MappingProxyType` catalogs, `en` fallback, and
    safe format fallback (catching `KeyError`, `ValueError`, `IndexError`,
    `TypeError`).
  - Tests: `tests/unit/test_i18n.py` (38 tests).
- **Gate 1A (`Reviewer-Architect & Security`, read-only)**:
  - Round 1 returned `BLOCKED` on 2 empirically verified defects: stale
    `img.info["icc_profile"]` leaking into Pillow 13 saved PNGs, and `:` /
    Windows reserved names accepted by `cache_path_for()`.
  - All 3 packages received targeted Round 1 fixes + hardening (`os.walk`,
    `samefile`, decompression bomb handling, short temp prefixes, canonical
    LRU cache) and passed focused re-review with verdict **`APPROVED`**.
- Fixed 2 Windows-only test portability issues caught by host `uv run pytest`
  (`MAX_PATH` stem length + `NamedTemporaryFile` prefix spy in `test_core.py`,
  and `PurePosixPath` mock in `test_thumbnails.py`).
- Recorded ADR `0008` and updated `CHANGELOG.md`.

## Tested

- Inside Docker (`format-photo-dev`):
  - `docker compose exec -T dev ruff check .` — `All checks passed!`
  - `docker compose exec -T dev ruff format --check .` —
    `42 files already formatted`
  - `docker compose exec -T dev mypy src` —
    `Success: no issues found in 22 source files`
  - `docker compose exec -T dev pytest` — `154 passed in 5.47s`
- On Windows host (`uv` + CPython 3.12):
  - `uv run pytest` — `154 passed in 2.94s`

## Left for later

- Wave 1B parallel pair: `queue/` (resumable checkpoint journal with
  `completed: bool`, RAW+JPEG destination reservation under parallel workers,
  partitioned queues, adaptive `ProcessPoolExecutor`) and `cli/` (`scan`,
  `config`, `convert`, `resume`).
- Phase 2 parallel pair: Windows `PySide6` desktop panel and local Claude MCP
  server.

## Open questions

None.
