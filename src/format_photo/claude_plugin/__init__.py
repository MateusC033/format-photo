"""Local MCP server and Claude plugin manifest for Format Photo."""

from __future__ import annotations

from format_photo.claude_plugin.manifest import build_claude_desktop_config
from format_photo.claude_plugin.security import (
    ALLOWED_ROOTS_ENV_VAR,
    PathAccessError,
    validate_existing_file,
    validate_existing_folder,
    validate_local_path,
    validate_output_dir,
)
from format_photo.claude_plugin.server import create_mcp_server, main

__all__ = [
    "ALLOWED_ROOTS_ENV_VAR",
    "PathAccessError",
    "build_claude_desktop_config",
    "create_mcp_server",
    "main",
    "validate_existing_file",
    "validate_existing_folder",
    "validate_local_path",
    "validate_output_dir",
]
