"""Persistent JSON storage and JSON Schema export for ImageConfig."""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path
from typing import Any

from format_photo.config.models import ImageConfig

CONFIG_ENV_VAR = "FORMAT_PHOTO_CONFIG_PATH"


def default_config_path() -> Path:
    """Return the platform-appropriate default configuration file path."""
    override = os.environ.get(CONFIG_ENV_VAR)
    if override:
        return Path(override)

    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "FormatPhoto" / "config.json"

    xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config_home) if xdg_config_home else Path.home() / ".config"
    return base / "format-photo" / "config.json"


def load_config(path: Path | None = None) -> ImageConfig:
    """Load ImageConfig from UTF-8 (or UTF-8 BOM) JSON, returning defaults if absent."""
    target = default_config_path() if path is None else path
    if not target.exists():
        return ImageConfig()
    return ImageConfig.model_validate_json(target.read_text(encoding="utf-8-sig"))


def save_config(config: ImageConfig, path: Path | None = None) -> Path:
    """Atomically save ImageConfig as UTF-8 JSON and return the target path."""
    target = default_config_path() if path is None else path
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = config.model_dump_json(indent=2) + "\n"

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            tmp_file.write(payload)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)
        raise

    return target


def export_json_schema() -> dict[str, Any]:
    """Export the JSON Schema dictionary for ImageConfig."""
    return ImageConfig.model_json_schema()
