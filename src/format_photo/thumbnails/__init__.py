"""Fast, lightweight thumbnail extraction and local cache."""

from format_photo.thumbnails.cache import (
    THUMBNAIL_CACHE_ENV_VAR,
    cache_path_for,
    clear_cache,
    compute_cache_key,
    default_cache_dir,
)
from format_photo.thumbnails.contracts import ThumbnailResult, ThumbnailServiceProtocol
from format_photo.thumbnails.service import ThumbnailService

__all__ = [
    "THUMBNAIL_CACHE_ENV_VAR",
    "ThumbnailResult",
    "ThumbnailService",
    "ThumbnailServiceProtocol",
    "cache_path_for",
    "clear_cache",
    "compute_cache_key",
    "default_cache_dir",
]
