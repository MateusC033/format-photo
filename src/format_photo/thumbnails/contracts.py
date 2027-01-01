"""Contracts for lightweight thumbnail extraction and caching."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class ThumbnailResult(BaseModel):
    """Immutable outcome produced when resolving or generating a thumbnail."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: Path
    thumbnail_path: Path | None = None
    cache_hit: bool = False
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
    duration_ms: int = Field(default=0, ge=0)
    error_message: str | None = None


class ThumbnailServiceProtocol(Protocol):
    """Protocol implemented by thumbnail extraction and caching services."""

    def get_or_create(
        self,
        source: Path,
        size: int = 256,
        fmt: Literal["webp", "jpeg"] = "webp",
    ) -> ThumbnailResult:
        """Return a cached or newly generated thumbnail.

        Implementations expect ``size`` within ``[64, 1024]`` pixels (matching
        ``ImageConfig.thumbnail_size``).
        """
        ...
