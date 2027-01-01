"""Shared image configuration module for Desktop GUI, Claude plugin/MCP, and CLI."""

from format_photo.config.models import (
    PRESET_NAMES,
    PRESETS,
    CollisionPolicy,
    ColorSpace,
    ImageConfig,
    MetadataPolicy,
    ResizeConfig,
    get_preset,
)
from format_photo.config.store import (
    CONFIG_ENV_VAR,
    default_config_path,
    export_json_schema,
    load_config,
    save_config,
)

__all__ = [
    "CONFIG_ENV_VAR",
    "PRESETS",
    "PRESET_NAMES",
    "CollisionPolicy",
    "ColorSpace",
    "ImageConfig",
    "MetadataPolicy",
    "ResizeConfig",
    "default_config_path",
    "export_json_schema",
    "get_preset",
    "load_config",
    "save_config",
]
