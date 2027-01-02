# CJK Localization: Japanese, Simplified Chinese, and Korean

- Date: 2027-01-01
- Order: none
- Version: Unreleased (CHANGELOG)
- ADRs: none

## Goal

Promote the three planned Asian locales — Japanese (`ja`), Simplified Chinese
(`zh-CN`), and Korean (`ko`) — from "coming soon" to full supported catalogs
across FormatPhoto with 100% key and placeholder parity, allow-list security,
and verified test coverage.

## What was done

- **`src/format_photo/i18n/contracts.py` & `__init__.py`**:
  - Expanded `SUPPORTED_LOCALES` to `("pt-BR", "en", "es", "ja", "zh-CN", "ko")`.
  - Updated package docstring to list all 6 supported locales.
- **New sorted UTF-8 JSON catalogs (no BOM, LF, 2-space indent, trailing newline,
  70 keys each)**:
  - `src/format_photo/i18n/locales/ja.json`
  - `src/format_photo/i18n/locales/zh-CN.json`
  - `src/format_photo/i18n/locales/ko.json`
  - Preserved `FormatPhoto`, `'format-photo --help'`, technical acronyms
    (`PNG`, `JPEG`, `HEIC`, `GPS`, `sRGB`, `MCP`), and exact `{placeholder}`
    names verbatim.
  - Verified `translator.py`, `desktop/main_window.py`, and
    `desktop/widgets.py` already consume `SUPPORTED_LOCALES` dynamically.
- **Tests (`tests/unit/test_contracts.py`, `tests/unit/test_i18n.py`)**:
  - Updated `SUPPORTED_LOCALES` assertion to all 6 locales.
  - Extended `test_normalize_locale` with `ja`/`ja-JP`/`ja_jp`,
    `zh-CN`/`zh_cn`/`zh`/`zh-TW`, `ko`/`ko-KR`/`ko_kr`, and `de-DE` fallback.
  - Updated `test_load_catalog_invalid_locale_falls_back_to_default` to assert
    distinct non-default CJK catalogs and canonical cache identity (`is`) for
    regional tags.
  - Added `test_translator_interpolation_cjk_locales`.
- **Independent review (`i18n CJK Reviewer`)**:
  - Verdict: `APPROVED` (0 blockers; verified translation accuracy, safety
    strings, UTF-8/LF/no-BOM encoding, allow-list security, and `lru_cache`
    sizing `maxsize=6`).
- **Local UI prototype (gitignored)**:
  - Updated `docs/planning/prototipo-ui.html` (R3) with all 6 live locales and
    inline SVG flags alongside pure 1:1 square thumbnails, lime-green converted
    borders, open-folder-on-click, `Abrir pasta ao terminar` dot toggle, and
    progressive 4px-blur -> sharp thumbnail loading (`US` and `UX/UI` reviewers
    both `APPROVED`).

## Tested

- Inside Docker (`dev` / `format-photo-dev`):
  - `uv run ruff check src tests` — `All checks passed!`
  - `uv run ruff format --check src tests` — `44 files already formatted`
  - `uv run mypy --cache-dir /tmp/mypy-cache src` —
    `Success: no issues found in 33 source files`
  - `uv run pytest -v` — `239 passed, 3 skipped in 19.31s` (0 warnings)
- On Windows host (`uv` + `PySide6 6.12.1` + `mcp 2.4.1`):
  - `uv run ruff check src tests` — `All checks passed!`
  - `uv run ruff format --check src tests` — `44 files already formatted`
  - `uv run mypy src` — `Success: no issues found in 33 source files`
  - `uv run pytest -v` — `242 passed in 15.68s` (0 warnings)

## Left for later

- Minor phrasing/polish suggestions from `i18n CJK Reviewer` (e.g.,
  `zh-CN.json` `config.workers` wording, parenthesis width consistency,
  CLI `--locale` help example text in `src/format_photo/cli/main.py`).
- Applying the approved `prototipo-ui.html` design to `src/format_photo/desktop/`.
- Phase 4: Windows/macOS/Linux releases (`release.yml`) and GitHub Pages site.

## Open questions

None.
