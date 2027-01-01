"""Claude Desktop / MCP client manifest builder for FormatPhoto."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from format_photo.claude_plugin.security import ALLOWED_ROOTS_ENV_VAR
from format_photo.config.store import CONFIG_ENV_VAR
from format_photo.queue.journal import JOBS_DIR_ENV_VAR


def build_claude_desktop_config(
    *,
    project_dir: Path | None = None,
    allowed_roots: Sequence[Path] | None = None,
    config_path: Path | None = None,
    jobs_dir: Path | None = None,
) -> dict[str, Any]:
    """Build a ``claude_desktop_config.json`` / ``.mcp.json`` server definition."""
    if project_dir is not None:
        entry: dict[str, Any] = {
            "command": "uv",
            "args": ["--directory", str(project_dir), "run", "format-photo-mcp"],
        }
    else:
        entry = {
            "command": "format-photo-mcp",
            "args": [],
        }

    env: dict[str, str] = {}
    if allowed_roots:
        env[ALLOWED_ROOTS_ENV_VAR] = os.pathsep.join(str(root) for root in allowed_roots)
    if config_path is not None:
        env[CONFIG_ENV_VAR] = str(config_path)
    if jobs_dir is not None:
        env[JOBS_DIR_ENV_VAR] = str(jobs_dir)

    if env:
        entry["env"] = env

    return {"mcpServers": {"format-photo": entry}}
