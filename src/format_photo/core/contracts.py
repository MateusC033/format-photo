"""Contracts and extension helpers for the core PNG conversion engine."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from format_photo.config.models import ImageConfig

SUPPORTED_RAW_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".cr2",
        ".cr3",
        ".nef",
        ".nrw",
        ".arw",
        ".sr2",
        ".srf",
        ".dng",
        ".raf",
        ".orf",
        ".rw2",
        ".pef",
        ".srw",
        ".erf",
        ".mrw",
    }
)

SUPPORTED_HEIF_EXTENSIONS: frozenset[str] = frozenset({".heic", ".heif", ".hif"})

SUPPORTED_STANDARD_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".webp",
        ".tif",
        ".tiff",
        ".bmp",
        ".gif",
        ".avif",
        ".png",
    }
)

ALL_SUPPORTED_EXTENSIONS: frozenset[str] = (
    SUPPORTED_RAW_EXTENSIONS | SUPPORTED_HEIF_EXTENSIONS | SUPPORTED_STANDARD_EXTENSIONS
)


class ImageCategory(StrEnum):
    """High-level decoder category derived from a file extension."""

    RAW = "raw"
    HEIF = "heif"
    STANDARD = "standard"
    UNKNOWN = "unknown"


def classify_extension(path: Path) -> ImageCategory:
    """Classify an image path by its file extension (case-insensitive)."""
    suffix = path.suffix.lower()
    if suffix in SUPPORTED_RAW_EXTENSIONS:
        return ImageCategory.RAW
    if suffix in SUPPORTED_HEIF_EXTENSIONS:
        return ImageCategory.HEIF
    if suffix in SUPPORTED_STANDARD_EXTENSIONS:
        return ImageCategory.STANDARD
    return ImageCategory.UNKNOWN


def is_supported_image(path: Path) -> bool:
    """Return True if the path has a supported image file extension."""
    return classify_extension(path) is not ImageCategory.UNKNOWN


class SourceImageInfo(BaseModel):
    """Immutable metadata describing a discovered source image.

    ``mtime_ns`` permits negative values for pre-1970 UNIX timestamps.
    ``extension`` is normalized to lowercase and must start with ``'.'`` if non-empty.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: Path
    size_bytes: int = Field(ge=0)
    mtime_ns: int
    extension: str
    category: ImageCategory

    @field_validator("extension")
    @classmethod
    def _normalize_extension(cls, value: str) -> str:
        normalized = value.lower()
        if normalized and not normalized.startswith("."):
            raise ValueError("Extension must start with '.' when non-empty.")
        return normalized


class ConversionResult(BaseModel):
    """Immutable outcome produced by converting a single source image.

    Outcome invariants:
    - ``CollisionPolicy.SKIP`` -> ``succeeded=True, skipped=True`` (nothing written).
    - Non-skipped success (``succeeded=True, skipped=False``) -> requires ``destination``.
    - Failure (``succeeded=False``) -> requires ``skipped=False`` and a non-empty
      ``error_code`` or ``error_message``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: Path
    destination: Path | None = None
    succeeded: bool
    skipped: bool = False
    source_bytes: int = Field(default=0, ge=0)
    output_bytes: int = Field(default=0, ge=0)
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
    duration_ms: int = Field(default=0, ge=0)
    error_code: str | None = None
    error_message: str | None = None

    @model_validator(mode="after")
    def _validate_outcome_invariants(self) -> ConversionResult:
        if self.succeeded:
            if not self.skipped and self.destination is None:
                raise ValueError(
                    "Non-skipped successful ConversionResult requires a non-None 'destination'."
                )
            return self
        if self.skipped:
            raise ValueError("Failed ConversionResult cannot have 'skipped=True'.")
        has_error_code = bool(self.error_code and self.error_code.strip())
        has_error_message = bool(self.error_message and self.error_message.strip())
        if not (has_error_code or has_error_message):
            raise ValueError(
                "Failed ConversionResult requires a non-empty 'error_code' or 'error_message'."
            )
        return self


class ImageConverterProtocol(Protocol):
    """Protocol implemented by the core PNG conversion engine."""

    def convert(
        self,
        source: Path,
        destination_dir: Path,
        config: ImageConfig,
    ) -> ConversionResult: ...
