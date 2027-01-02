"""Unit tests for FormatPhoto localization catalogs and translator."""

from __future__ import annotations

import json
import string
from importlib import resources
from types import MappingProxyType
from typing import Any

import pytest

from format_photo.i18n import (
    DEFAULT_LOCALE,
    SUPPORTED_LOCALES,
    Translator,
    TranslatorProtocol,
    get_translator,
    load_catalog,
    normalize_locale,
)
from format_photo.i18n import translator as translator_module

_REQUIRED_KEYS: frozenset[str] = frozenset(
    {
        "app.name",
        "app.subtitle",
        "app.local_only_notice",
        "status.idle",
        "status.scanning",
        "status.loading_thumbnails",
        "status.queued",
        "status.converting",
        "status.paused",
        "status.interrupted",
        "status.completed",
        "status.completed_with_errors",
        "status.cancelled",
        "status.failed",
        "status.skipped",
        "status.done",
        "status.pending",
        "status.running",
        "config.compress_level",
        "config.optimize_png",
        "config.metadata_policy",
        "config.metadata_keep",
        "config.metadata_strip_gps",
        "config.metadata_strip_all",
        "config.color_space",
        "config.color_srgb",
        "config.color_preserve",
        "config.collision_policy",
        "config.collision_rename",
        "config.collision_skip",
        "config.collision_overwrite",
        "config.workers",
        "config.workers_auto",
        "config.resize",
        "config.output_dir",
        "config.locale",
        "config.preset_lossless_default",
        "config.preset_fast_lossless",
        "config.preset_share_safe_no_gps",
        "config.preset_clean_no_metadata",
        "error.file_not_found",
        "error.unsupported_format",
        "error.decode_error",
        "error.source_equals_destination",
        "error.permission_denied",
        "error.io_error",
        "error.unknown_error",
        "events.scan_progress",
        "events.thumb_progress",
        "events.job_progress",
        "events.job_resumed",
        "cli.usage_hint",
        "cli.scan_summary",
        "cli.convert_summary",
        "cli.no_incomplete_jobs",
        "cli.config_saved",
        "desktop.open_folder",
        "desktop.select_all",
        "desktop.clear_selection",
        "desktop.drag_drop_hint",
        "desktop.destination_folder",
        "desktop.convert_selected",
        "desktop.resume_job",
        "desktop.open_output_folder",
        "desktop.empty_folder",
        "desktop.lossless_size_note",
        "mcp.server_description",
        "mcp.local_only_hint",
        "mcp.job_started",
        "mcp.job_resumed",
    }
)


def _extract_placeholders(template: str) -> set[str]:
    formatter = string.Formatter()
    return {field_name for _, field_name, _, _ in formatter.parse(template) if field_name}


def test_catalog_key_parity_and_required_keys() -> None:
    catalogs = {locale: load_catalog(locale) for locale in SUPPORTED_LOCALES}
    reference_keys = set(catalogs[DEFAULT_LOCALE])

    assert reference_keys >= _REQUIRED_KEYS
    for locale, catalog in catalogs.items():
        assert set(catalog) == reference_keys, f"Key mismatch for locale {locale!r}"


def test_catalogs_are_sorted_json_with_trailing_newline() -> None:
    locales_dir = resources.files("format_photo.i18n.locales")
    for locale in SUPPORTED_LOCALES:
        raw = locales_dir.joinpath(f"{locale}.json").read_text(encoding="utf-8")
        assert raw.endswith("\n"), f"{locale}.json must end with a trailing newline"
        parsed = json.loads(raw)
        assert isinstance(parsed, dict)
        assert list(parsed) == sorted(parsed), f"{locale}.json keys must be sorted"


def test_catalogs_have_no_empty_or_whitespace_translations() -> None:
    for locale in SUPPORTED_LOCALES:
        catalog = load_catalog(locale)
        for key, value in catalog.items():
            assert value.strip(), f"Empty translation for {locale}:{key}"


def test_catalog_placeholder_parity() -> None:
    catalogs = {locale: load_catalog(locale) for locale in SUPPORTED_LOCALES}
    reference = catalogs[DEFAULT_LOCALE]

    for key, ref_template in reference.items():
        expected_placeholders = _extract_placeholders(ref_template)
        for locale, catalog in catalogs.items():
            actual_placeholders = _extract_placeholders(catalog[key])
            assert actual_placeholders == expected_placeholders, (
                f"Placeholder mismatch for {key} in {locale}: "
                f"{actual_placeholders!r} != {expected_placeholders!r}"
            )


@pytest.mark.parametrize(
    ("raw_locale", "expected"),
    [
        ("pt-BR", "pt-BR"),
        ("en", "en"),
        ("es", "es"),
        ("pt-br", "pt-BR"),
        ("EN", "en"),
        ("ES", "es"),
        ("  pt-Br  ", "pt-BR"),
        ("pt_BR", "pt-BR"),
        ("en_US", "en"),
        ("es_MX", "es"),
        ("es-mx", "es"),
        ("es-AR", "es"),
        ("en-GB", "en"),
        ("pt", "pt-BR"),
        ("pt-PT", "pt-BR"),
        ("ja", "ja"),
        ("ja-JP", "ja"),
        ("ja_jp", "ja"),
        ("zh-CN", "zh-CN"),
        ("zh_cn", "zh-CN"),
        ("zh", "zh-CN"),
        ("zh-TW", "zh-CN"),
        ("ko", "ko"),
        ("ko-KR", "ko"),
        ("ko_kr", "ko"),
        ("fr-FR", DEFAULT_LOCALE),
        ("de-DE", DEFAULT_LOCALE),
        (None, DEFAULT_LOCALE),
        ("", DEFAULT_LOCALE),
        ("   ", DEFAULT_LOCALE),
        ("../en", DEFAULT_LOCALE),
        ("../../etc/passwd", DEFAULT_LOCALE),
        ("en/../../secret", DEFAULT_LOCALE),
        ("en-../secret", DEFAULT_LOCALE),
        ("..\\en", DEFAULT_LOCALE),
        ("pt-BR\x00", DEFAULT_LOCALE),
    ],
)
def test_normalize_locale(raw_locale: str | None, expected: str) -> None:
    assert normalize_locale(raw_locale) == expected


def test_load_catalog_returns_immutable_mapping() -> None:
    catalog = load_catalog("en")
    mutable_view: Any = catalog
    with pytest.raises(TypeError):
        mutable_view["app.name"] = "Mutated"


def test_load_catalog_invalid_locale_falls_back_to_default() -> None:
    default_catalog = load_catalog(DEFAULT_LOCALE)
    assert load_catalog("../en") is default_catalog
    assert load_catalog("pt_br") is default_catalog
    assert load_catalog("fr-FR") is default_catalog
    assert load_catalog("de-DE") is default_catalog

    ja_catalog = load_catalog("ja")
    zh_cn_catalog = load_catalog("zh-CN")
    ko_catalog = load_catalog("ko")

    assert ja_catalog is not default_catalog
    assert zh_cn_catalog is not default_catalog
    assert ko_catalog is not default_catalog
    assert ja_catalog != zh_cn_catalog
    assert ja_catalog != ko_catalog
    assert zh_cn_catalog != ko_catalog
    assert load_catalog("ja-JP") is ja_catalog
    assert load_catalog("zh_cn") is zh_cn_catalog
    assert load_catalog("ko-KR") is ko_catalog


def test_translator_interpolation_and_protocol() -> None:
    translator: TranslatorProtocol = get_translator("es_MX")
    assert isinstance(translator, Translator)
    assert translator.locale == "es"
    assert translator.t("events.job_progress", current=2, total=5, filename="IMG_001.CR3") == (
        "Convirtiendo 2/5: IMG_001.CR3"
    )
    assert translator.t("app.name") == "FormatPhoto"


@pytest.mark.parametrize(
    ("raw_locale", "expected_locale", "expected_progress", "expected_summary"),
    [
        (
            "ja-JP",
            "ja",
            "変換中 2/5: IMG_001.CR3",
            "変換完了: 成功 3 件、失敗 1 件、スキップ 2 件。",
        ),
        (
            "zh_cn",
            "zh-CN",
            "正在转换 2/5：IMG_001.CR3",
            "转换完成：3 个成功，1 个失败，2 个已跳过。",
        ),
        (
            "ko-KR",
            "ko",
            "변환 중 2/5: IMG_001.CR3",
            "변환 완료: 성공 3개, 실패 1개, 건너뜀 2개.",
        ),
    ],
)
def test_translator_interpolation_cjk_locales(
    raw_locale: str,
    expected_locale: str,
    expected_progress: str,
    expected_summary: str,
) -> None:
    translator = get_translator(raw_locale)
    assert translator.locale == expected_locale
    assert translator.t("app.name") == "FormatPhoto"
    assert (
        translator.t("events.job_progress", current=2, total=5, filename="IMG_001.CR3")
        == expected_progress
    )
    assert translator.t("cli.convert_summary", done=3, failed=1, skipped=2) == expected_summary


def test_translator_missing_key_returns_key() -> None:
    translator = Translator("en")
    assert translator.t("nonexistent.key") == "nonexistent.key"
    assert translator.t("nonexistent.key", count=3) == "nonexistent.key"


def test_translator_falls_back_to_english_when_active_catalog_misses_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_catalogs = {
        "pt-BR": MappingProxyType({"app.name": "FormatPhoto"}),
        "en": MappingProxyType(
            {
                "app.name": "FormatPhoto",
                "events.scan_progress": "Scanning files: {current}/{total}",
            }
        ),
    }
    monkeypatch.setattr(translator_module, "load_catalog", fake_catalogs.__getitem__)

    translator = Translator("pt-BR")
    assert translator.t("events.scan_progress", current=1, total=4) == "Scanning files: 1/4"
    assert translator.t("still.missing") == "still.missing"


def test_translator_safe_on_missing_or_bad_format_params(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _BadFormat:
        def __format__(self, _spec: str) -> str:
            raise TypeError("cannot format")

    translator = Translator("en")
    template = load_catalog("en")["events.job_progress"]
    assert translator.t("events.job_progress", current=1) == template

    bad_catalog = MappingProxyType(
        {
            "bad.spec": "Value: {count:d}",
            "positional": "Item: {0}",
            "type.error": "Value: {item}",
        }
    )
    monkeypatch.setattr(translator_module, "load_catalog", lambda _loc: bad_catalog)

    assert translator.t("bad.spec", count="not-an-int") == "Value: {count:d}"
    assert translator.t("positional", count=1) == "Item: {0}"
    assert translator.t("type.error", item=_BadFormat()) == "Value: {item}"
