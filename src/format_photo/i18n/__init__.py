"""Localization catalogs and helpers for FormatPhoto (pt-BR, en, es, ja, zh-CN, ko)."""

from __future__ import annotations

from format_photo.i18n.contracts import (
    DEFAULT_LOCALE,
    SUPPORTED_LOCALES,
    TranslatorProtocol,
)
from format_photo.i18n.translator import (
    Translator,
    get_translator,
    load_catalog,
    normalize_locale,
)

__all__ = [
    "DEFAULT_LOCALE",
    "SUPPORTED_LOCALES",
    "Translator",
    "TranslatorProtocol",
    "get_translator",
    "load_catalog",
    "normalize_locale",
]
