"""Local path validation and optional root allow-listing for the MCP server."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

ALLOWED_ROOTS_ENV_VAR = "FORMAT_PHOTO_ALLOWED_ROOTS"


class PathAccessError(ValueError):
    """Raised when a supplied filesystem path is invalid or outside allowed roots."""


def _resolve_candidate(raw: str | Path) -> Path:
    try:
        return Path(raw).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise PathAccessError(f"Failed to resolve local path {raw!r}: {exc}") from exc


def resolve_allowed_roots(allowed_roots: Sequence[Path] | None = None) -> tuple[Path, ...]:
    """Return resolved allowed root directories from explicit args or environment."""
    if allowed_roots is not None:
        return tuple(_resolve_candidate(entry) for entry in allowed_roots)

    if ALLOWED_ROOTS_ENV_VAR not in os.environ:
        return ()

    raw_env = os.environ[ALLOWED_ROOTS_ENV_VAR]
    entries = [part.strip() for part in raw_env.split(os.pathsep) if part.strip()]
    if not entries:
        raise PathAccessError(
            f"{ALLOWED_ROOTS_ENV_VAR} is set but contains no valid root directories."
        )
    return tuple(_resolve_candidate(entry) for entry in entries)


def validate_local_path(
    raw: str,
    *,
    allowed_roots: Sequence[Path] | None = None,
) -> Path:
    """Validate and resolve a local path, enforcing optional ``allowed_roots``."""
    if not isinstance(raw, str):
        raise PathAccessError(f"Path must be a string, got {type(raw).__name__}.")
    if not raw.strip():
        raise PathAccessError("Path must not be empty or whitespace.")
    if "\x00" in raw:
        raise PathAccessError("Path must not contain NUL bytes.")

    resolved = _resolve_candidate(raw)
    effective_roots = resolve_allowed_roots(allowed_roots)
    if effective_roots and not any(resolved.is_relative_to(root) for root in effective_roots):
        roots_display = ", ".join(str(root) for root in effective_roots)
        raise PathAccessError(f"Path {resolved} is outside allowed local roots ({roots_display}).")
    return resolved


def validate_existing_folder(
    raw: str,
    *,
    allowed_roots: Sequence[Path] | None = None,
) -> Path:
    """Validate that ``raw`` resolves to an existing directory inside allowed roots."""
    path = validate_local_path(raw, allowed_roots=allowed_roots)
    if not path.exists():
        raise PathAccessError(f"Folder does not exist: {path}")
    if not path.is_dir():
        raise PathAccessError(f"Path is not a directory: {path}")
    return path


def validate_existing_file(
    raw: str,
    *,
    allowed_roots: Sequence[Path] | None = None,
) -> Path:
    """Validate that ``raw`` resolves to an existing regular file inside allowed roots."""
    path = validate_local_path(raw, allowed_roots=allowed_roots)
    if not path.exists():
        raise PathAccessError(f"File does not exist: {path}")
    if not path.is_file():
        raise PathAccessError(f"Path is not a regular file: {path}")
    return path


def validate_output_dir(
    raw: str,
    *,
    allowed_roots: Sequence[Path] | None = None,
) -> Path:
    """Validate that ``raw`` is a safe destination directory path inside allowed roots."""
    path = validate_local_path(raw, allowed_roots=allowed_roots)
    if path.exists() and not path.is_dir():
        raise PathAccessError(f"Output directory path is already an existing file: {path}")
    return path
