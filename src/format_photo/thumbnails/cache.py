"""Filesystem cache helpers for lightweight thumbnail storage."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Literal

THUMBNAIL_CACHE_ENV_VAR = "FORMAT_PHOTO_THUMB_CACHE_DIR"
_THUMBNAIL_EXTENSIONS: frozenset[str] = frozenset({".webp", ".jpg"})
_CACHE_KEY_RE = re.compile(r"[A-Za-z0-9_-]{2,128}")
_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def default_cache_dir() -> Path:
    """Return the platform-appropriate default thumbnail cache directory."""
    override = os.environ.get(THUMBNAIL_CACHE_ENV_VAR, "").strip()
    if override:
        return Path(override)

    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        return base / "FormatPhoto" / "thumbnails"

    xdg_cache_home = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg_cache_home) if xdg_cache_home else Path.home() / ".cache"
    return base / "format-photo" / "thumbnails"


def compute_cache_key(
    source: Path,
    size_bytes: int,
    mtime_ns: int,
    max_dim: int,
    fmt: Literal["webp", "jpeg"],
) -> str:
    """Compute a deterministic SHA-256 hex digest identifying a cached thumbnail."""
    payload = json.dumps(
        [str(source.resolve()), size_bytes, mtime_ns, max_dim, fmt],
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def cache_path_for(cache_dir: Path, key: str, fmt: Literal["webp", "jpeg"]) -> Path:
    """Return the sharded cache file path for a thumbnail key and format."""
    if _CACHE_KEY_RE.fullmatch(key) is None or key.upper() in _WINDOWS_RESERVED_NAMES:
        raise ValueError(f"Invalid thumbnail cache key: {key!r}")

    if fmt == "webp":
        ext = "webp"
    elif fmt == "jpeg":
        ext = "jpg"
    else:
        raise ValueError(f"Unsupported thumbnail format: {fmt!r}")

    return cache_dir / key[:2] / f"{key}.{ext}"


def clear_cache(cache_dir: Path) -> int:
    """Remove cached ``.webp`` and ``.jpg`` thumbnails and empty shard directories.

    Unrelated files and symlinks (including a symlinked cache root) are never deleted.
    Returns the number of removed thumbnail files.
    """
    if cache_dir.is_symlink() or not cache_dir.is_dir():
        return 0

    root = cache_dir.resolve()
    removed = 0

    for dir_path_str, _dirnames, filenames in os.walk(root, topdown=False, followlinks=False):
        dir_path = Path(dir_path_str)
        if not dir_path.resolve().is_relative_to(root):
            continue

        for filename in filenames:
            candidate = dir_path / filename
            if candidate.is_symlink():
                continue
            if candidate.suffix.lower() not in _THUMBNAIL_EXTENSIONS:
                continue
            try:
                if not candidate.resolve().is_relative_to(root) or not candidate.is_file():
                    continue
                candidate.unlink()
                removed += 1
            except FileNotFoundError:
                continue

        if dir_path != root:
            with contextlib.suppress(OSError):
                dir_path.rmdir()

    return removed
