"""Localization constants and translator protocol for FormatPhoto."""

from __future__ import annotations

from typing import Protocol

DEFAULT_LOCALE = "pt-BR"
SUPPORTED_LOCALES: tuple[str, ...] = ("pt-BR", "en", "es", "ja", "zh-CN", "ko")


class TranslatorProtocol(Protocol):
    """Protocol implemented by localization translators."""

    def t(self, key: str, **params: object) -> str: ...
