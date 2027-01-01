"""Locale normalization, catalog loading, and message translation."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from functools import lru_cache
from importlib import resources
from types import MappingProxyType

from format_photo.i18n.contracts import DEFAULT_LOCALE, SUPPORTED_LOCALES

_FALLBACK_LOCALE = "en"
_LOCALE_TAG_RE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")
_SUPPORTED_SET: frozenset[str] = frozenset(SUPPORTED_LOCALES)
_SUPPORTED_LOWER: dict[str, str] = {loc.lower(): loc for loc in SUPPORTED_LOCALES}
_PRIMARY_TO_LOCALE: dict[str, str] = {}
for _locale in SUPPORTED_LOCALES:
    _PRIMARY_TO_LOCALE.setdefault(_locale.split("-", 1)[0].lower(), _locale)


def normalize_locale(locale: str | None) -> str:
    """Normalize a locale tag against ``SUPPORTED_LOCALES``.

    Accepts case-insensitive matches, underscores as separators, and regional
    variants (falling back to the primary language subtag). Returns
    ``DEFAULT_LOCALE`` for ``None``, empty strings, unsupported locales, or
    invalid/unsafe inputs.
    """
    if locale is None:
        return DEFAULT_LOCALE

    cleaned = locale.strip().replace("_", "-")
    if not cleaned or _LOCALE_TAG_RE.fullmatch(cleaned) is None:
        return DEFAULT_LOCALE

    lowered = cleaned.lower()
    if lowered in _SUPPORTED_LOWER:
        return _SUPPORTED_LOWER[lowered]

    primary = lowered.split("-", 1)[0]
    return _PRIMARY_TO_LOCALE.get(primary, DEFAULT_LOCALE)


@lru_cache(maxsize=len(SUPPORTED_LOCALES))
def _load_canonical_catalog(canonical: str) -> Mapping[str, str]:
    """Load and cache the immutable catalog for a validated canonical locale."""
    if canonical not in _SUPPORTED_SET:
        raise ValueError(f"Unsupported canonical locale: {canonical!r}")

    raw = (
        resources.files("format_photo.i18n.locales")
        .joinpath(f"{canonical}.json")
        .read_text(encoding="utf-8")
    )
    parsed: object = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError(f"Locale catalog {canonical!r} must be a JSON object.")

    catalog: dict[str, str] = {}
    for key, value in parsed.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError(
                f"Locale catalog {canonical!r} must contain only string keys and values."
            )
        catalog[key] = value

    return MappingProxyType(catalog)


def load_catalog(locale: str) -> Mapping[str, str]:
    """Load and cache the immutable translation catalog for ``locale``."""
    return _load_canonical_catalog(normalize_locale(locale))


class Translator:
    """Translator backed by JSON locale catalogs with English fallback."""

    def __init__(self, locale: str | None = None) -> None:
        self._locale = normalize_locale(locale)

    @property
    def locale(self) -> str:
        """Return the canonical locale code active for this translator."""
        return self._locale

    def t(self, key: str, **params: object) -> str:
        """Translate ``key`` and safely interpolate optional ``params``."""
        catalog = load_catalog(self._locale)
        template = catalog.get(key)
        if template is None and self._locale != _FALLBACK_LOCALE:
            template = load_catalog(_FALLBACK_LOCALE).get(key)
        if template is None:
            return key
        if not params:
            return template
        try:
            return template.format(**params)
        except (KeyError, ValueError, IndexError, TypeError):
            return template


def get_translator(locale: str | None = None) -> Translator:
    """Create a ``Translator`` for the normalized ``locale``."""
    return Translator(locale)
