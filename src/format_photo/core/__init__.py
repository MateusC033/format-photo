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
from format_photo.core.converter import PngImageConverter
from format_photo.core.decoders import (
    DecodedImage,
    ImageDecodeError,
    decode_image,
    ensure_heif_registered,
    sniff_image_category,
)
from format_photo.core.normalizer import NormalizedImage, normalize_image
from format_photo.core.scanner import scan_folder

__all__ = [
    "ALL_SUPPORTED_EXTENSIONS",
    "SUPPORTED_HEIF_EXTENSIONS",
    "SUPPORTED_RAW_EXTENSIONS",
    "SUPPORTED_STANDARD_EXTENSIONS",
    "ConversionResult",
    "DecodedImage",
    "ImageCategory",
    "ImageConverterProtocol",
    "ImageDecodeError",
    "NormalizedImage",
    "PngImageConverter",
    "SourceImageInfo",
    "classify_extension",
    "decode_image",
    "ensure_heif_registered",
    "is_supported_image",
    "normalize_image",
    "scan_folder",
    "sniff_image_category",
]
