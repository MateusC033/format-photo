"""Pydantic configuration models and presets for FormatPhoto."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class MetadataPolicy(StrEnum):
    """Policy controlling how image metadata (EXIF/IPTC/XMP) is handled."""

    KEEP = "keep"
    STRIP_GPS = "strip_gps"
    STRIP_ALL = "strip_all"


class CollisionPolicy(StrEnum):
    """Policy controlling how existing destination files are handled."""

    RENAME = "rename"
    SKIP = "skip"
    OVERWRITE = "overwrite"


class ColorSpace(StrEnum):
    """Policy controlling output color space conversion."""

    SRGB = "srgb"
    PRESERVE = "preserve"


class ResizeConfig(BaseModel):
    """Optional resize configuration applied before encoding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool = False
    max_width: int | None = Field(default=None, ge=1, le=65535)
    max_height: int | None = Field(default=None, ge=1, le=65535)
    preserve_aspect_ratio: bool = True

    @model_validator(mode="after")
    def _require_dimensions_when_enabled(self) -> ResizeConfig:
        if self.enabled and self.max_width is None and self.max_height is None:
            raise ValueError(
                "At least one of 'max_width' or 'max_height' must be set when resize is enabled."
            )
        return self


class ImageConfig(BaseModel):
    """Shared conversion and UI configuration persisted across frontends.

    ``locale`` validates a BCP-47-like tag pattern to remain forward-compatible with
    future locales; ``i18n/`` must allow-list against ``SUPPORTED_LOCALES`` and fall
    back to ``DEFAULT_LOCALE`` when a configured tag is unsupported.
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    schema_version: int = Field(default=1, ge=1)
    output_format: Literal["png"] = "png"
    compress_level: int = Field(default=6, ge=0, le=9)
    optimize_png: bool = True
    metadata_policy: MetadataPolicy = MetadataPolicy.KEEP
    color_space: ColorSpace = ColorSpace.SRGB
    auto_orient_exif: bool = True
    resize: ResizeConfig = Field(default_factory=ResizeConfig)
    collision_policy: CollisionPolicy = CollisionPolicy.RENAME
    workers: int | None = Field(default=None, ge=1, le=64)
    thumbnail_size: int = Field(default=256, ge=64, le=1024)
    thumbnail_format: Literal["webp", "jpeg"] = "webp"
    output_dir: Path | None = None
    locale: str = Field(
        default="pt-BR",
        min_length=2,
        max_length=16,
        pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$",
    )


class _FrozenImageConfig(ImageConfig):
    """Immutable view used inside the read-only PRESETS mapping."""

    model_config = ConfigDict(extra="forbid", frozen=True)


_PRESET_OVERRIDES: dict[str, dict[str, Any]] = {
    "lossless_default": {},
    "fast_lossless": {"compress_level": 1, "optimize_png": False},
    "share_safe_no_gps": {"metadata_policy": MetadataPolicy.STRIP_GPS},
    "clean_no_metadata": {"metadata_policy": MetadataPolicy.STRIP_ALL},
}

PRESET_NAMES: tuple[str, ...] = tuple(_PRESET_OVERRIDES)

PRESETS: Mapping[str, ImageConfig] = MappingProxyType(
    {
        name: _FrozenImageConfig.model_validate(overrides)
        for name, overrides in _PRESET_OVERRIDES.items()
    }
)


def get_preset(name: str) -> ImageConfig:
    """Return a fresh mutable ImageConfig initialized from the named preset."""
    if name not in _PRESET_OVERRIDES:
        available = ", ".join(sorted(_PRESET_OVERRIDES))
        raise KeyError(f"Unknown preset {name!r}. Available presets: {available}.")
    return ImageConfig.model_validate(_PRESET_OVERRIDES[name])
