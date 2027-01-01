"""PNG conversion engine: decoders, normalizer, and lossless PNG encoder."""

from format_photo.core.contracts import (
    ALL_SUPPORTED_EXTENSIONS,
    SUPPORTED_HEIF_EXTENSIONS,
    SUPPORTED_RAW_EXTENSIONS,
    SUPPORTED_STANDARD_EXTENSIONS,
    ConversionResult,
    ImageCategory,
    ImageConverterProtocol,
    SourceImageInfo,
    classify_extension,
    is_supported_image,
)

__all__ = [
    "ALL_SUPPORTED_EXTENSIONS",
    "SUPPORTED_HEIF_EXTENSIONS",
    "SUPPORTED_RAW_EXTENSIONS",
    "SUPPORTED_STANDARD_EXTENSIONS",
    "ConversionResult",
    "ImageCategory",
    "ImageConverterProtocol",
    "SourceImageInfo",
    "classify_extension",
    "is_supported_image",
]
