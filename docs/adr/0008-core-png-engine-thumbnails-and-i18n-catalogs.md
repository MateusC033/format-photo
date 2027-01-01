# 0008. Core PNG Engine, Sharded Thumbnail Cache, and i18n Catalogs

- Date: 2027-01-01
- Status: Accepted
- Order: none

## Context

Wave 1A implements the three independent foundation packages against the
frozen Phase 0C contracts (ADR `0007`): the lossless PNG conversion engine
(`core/`), the lightweight thumbnail browsing service (`thumbnails/`), and the
`pt-BR`/`en`/`es` localization catalogs (`i18n/`).

## Decision

1. **Core PNG Engine (`src/format_photo/core/`)**:
   - `scanner.py` uses deterministic case-insensitive sorting and
     `os.walk(..., followlinks=False)` for recursive scans so unreadable
     subdirectories skip cleanly without truncating the remainder of a folder,
     emitting `FOLDER_SCAN_*` events on `ProgressEventBus`.
   - `decoders.py` provides a single thread-safe, idempotent
     `ensure_heif_registered()` helper (reused by `thumbnails/`), decodes RAW
     via `rawpy` (camera WB, 8-bit sRGB), and copies Pillow images in memory
     inside `with Image.open(...)` so file handles close immediately on
     Windows. Malformed headers, decompression bombs, and codec errors map to
     `ImageDecodeError("decode_error", ...)`.
   - `normalizer.py` applies EXIF auto-orient transpose and resets tag `274`
     to `1`, converts embedded ICC profiles to sRGB while preserving alpha
     (`RGBA`/`LA`), clears stale `img.info["icc_profile"]` / `img.info["exif"]`
     whenever outputs drop them (preventing Pillow 13's PNG saver from leaking
     stale profiles), supports non-upscaling proportional resize, and honors
     `MetadataPolicy` (`KEEP`, `STRIP_GPS` removing tag `34853`, `STRIP_ALL`).
   - `converter.py` (`PngImageConverter`) enforces original-file safety via
     both `resolve()` equality and `os.path.samefile()` (blocking same-file,
     case-insensitive, symlink, and hardlink overwrites), uses a short fixed
     `.fp-` temp prefix with `flush` + `os.fsync` + closed handle before
     `os.replace`, and unlinks `.tmp` on any failure.

2. **Lightweight Thumbnail Service (`src/format_photo/thumbnails/`)**:
   - Strictly generates `webp` or `jpeg` thumbnails (`64 <= size <= 1024`),
     never PNG, stored in a sharded SHA-256 cache (`key[:2]/<key>.<ext>`)
     under `FORMAT_PHOTO_THUMB_CACHE_DIR` or OS cache directories.
   - `cache_path_for()` strictly validates keys with `^[A-Za-z0-9_-]{2,128}$`
     and rejects Windows reserved device names; `clear_cache()` refuses
     symlinked roots and removes only non-symlink `.webp`/`.jpg` files.
   - RAW previews use `rawpy.extract_thumb()` first with fallback to
     `postprocess(half_size=True)`. `generate_batch()` uses a bounded
     `ThreadPoolExecutor`, emits monotonic `THUMBNAIL_*` events, and preserves
     input ordering.

3. **Localization Catalogs (`src/format_photo/i18n/`)**:
   - Ships `pt-BR.json`, `en.json`, and `es.json` (70 sorted dot-namespaced
     keys with enforced 100% key and `{placeholder}` parity) loaded via
     `importlib.resources`.
   - `normalize_locale()` strictly allow-lists against `SUPPORTED_LOCALES`
     with fallback to `DEFAULT_LOCALE` (`pt-BR`); LRU caching keys strictly
     on the canonical locale to prevent cache thrashing; `load_catalog()`
     returns an immutable `MappingProxyType`; `Translator.t()` falls back to
     `en`, then key, and returns the raw template on formatting errors.

## Consequences

- Original camera files stay safe against overwrites, hardlinks, and Windows
  handle locking.
- Invalid/corrupt ICC bytes never leak silently into converted PNGs.
- Thumbnail browsing stays fast and strictly isolated from PNG encoding.
- Wave 1B (`queue/` and `cli/`) can build directly on tested, reviewed
  implementations with zero duplicated HEIF registration or message strings.

## Alternatives considered

- **Using `Path.rglob()` for recursive scanning**: rejected because an
  unreadable subdirectory terminates the generator and silently drops
  remaining folders.
- **Separate HEIF opener guards in `core/` and `thumbnails/`**: rejected in
  favor of reusing `ensure_heif_registered()` from `core.decoders`.
- **Unvalidated key strings in `cache_path_for()`**: rejected after Gate 1A
  demonstrated a Windows drive-relative path escape via `:`.
