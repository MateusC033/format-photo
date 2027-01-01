"""Strictly local stdio MCP server exposing FormatPhoto tools."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from format_photo.claude_plugin.security import (
    PathAccessError,
    validate_existing_file,
    validate_existing_folder,
    validate_local_path,
    validate_output_dir,
)
from format_photo.config.models import PRESET_NAMES, ImageConfig, get_preset
from format_photo.config.store import (
    default_config_path,
    export_json_schema,
    load_config,
    save_config,
)
from format_photo.core.scanner import scan_folder
from format_photo.queue.contracts import JobRecord
from format_photo.queue.journal import JobJournal
from format_photo.queue.manager import ConversionQueueManager
from format_photo.queue.workers import plan_items_workload
from format_photo.thumbnails.service import ThumbnailService

_SERVER_NAME = "format-photo"
_SERVER_INSTRUCTIONS = (
    "Local camera photo converter to lossless PNG. "
    "Never uploads images externally; shares ImageConfig with the desktop app and CLI."
)


def _serialize_job(record: JobRecord) -> dict[str, Any]:
    """Convert a ``JobRecord`` into a JSON-serializable summary dictionary."""
    plan = plan_items_workload(record.items, requested_workers=record.config.workers)
    return {
        "job_id": record.job_id,
        "status": record.status.value,
        "destination_dir": str(record.destination_dir),
        "total_count": record.total_count,
        "completed_count": record.completed_count,
        "pending_count": record.pending_count,
        "failed_count": record.failed_count,
        "workload": {
            "task_count": plan.task_count,
            "active_workers": plan.active_workers,
            "auto_workers": plan.auto_workers,
            "total_bytes": plan.total_bytes,
            "size_tier": plan.size_tier,
        },
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
        "items": [
            {
                "source": str(item.source),
                "destination": str(item.destination) if item.destination is not None else None,
                "completed": item.completed,
                "status": item.status.value,
                "source_bytes": item.source_bytes,
                "output_bytes": item.output_bytes,
                "error_code": item.error_code,
                "error_message": item.error_message,
            }
            for item in record.items
        ],
    }


def _load_base_config(config_path: Path | None, preset: str | None) -> ImageConfig:
    if preset is None:
        try:
            return load_config(config_path)
        except (OSError, ValidationError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
    try:
        return get_preset(preset)
    except KeyError as exc:
        raise ToolError(str(exc)) from exc


def create_mcp_server(
    *,
    config_path: Path | None = None,
    jobs_dir: Path | None = None,
    cache_dir: Path | None = None,
    allowed_roots: Sequence[Path] | None = None,
) -> MCPServer:
    """Create a local FormatPhoto ``MCPServer`` bound to shared local storage."""
    configured_roots: tuple[Path, ...] | None = (
        tuple(allowed_roots) if allowed_roots is not None else None
    )
    journal = JobJournal(jobs_dir=jobs_dir)
    thumbnail_service = ThumbnailService(cache_dir=cache_dir) if cache_dir is not None else None
    manager = ConversionQueueManager(journal=journal, thumbnail_service=thumbnail_service)

    server = MCPServer(
        name=_SERVER_NAME,
        instructions=_SERVER_INSTRUCTIONS,
    )

    @server.tool()
    def list_folder_images(folder: str, recursive: bool = False) -> dict[str, Any]:
        """List supported local camera/image files in ``folder`` without modifying them."""
        try:
            validated_folder = validate_existing_folder(folder, allowed_roots=configured_roots)
            found = scan_folder(validated_folder, recursive=recursive)
        except (PathAccessError, OSError) as exc:
            raise ToolError(str(exc)) from exc

        safe_images: list[dict[str, Any]] = []
        for item in found:
            try:
                validate_existing_file(str(item.path), allowed_roots=configured_roots)
            except PathAccessError:
                continue
            safe_images.append(
                {
                    "path": str(item.path),
                    "size_bytes": item.size_bytes,
                    "extension": item.extension,
                    "category": item.category.value,
                }
            )

        return {
            "folder": str(validated_folder),
            "count": len(safe_images),
            "images": safe_images,
        }

    @server.tool()
    def get_config() -> dict[str, Any]:
        """Return the shared ``ImageConfig``, its file path, available presets, and schema."""
        try:
            cfg = load_config(config_path)
        except (OSError, ValidationError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        resolved_path = default_config_path() if config_path is None else config_path
        return {
            "config": cfg.model_dump(mode="json"),
            "config_path": str(resolved_path),
            "presets": list(PRESET_NAMES),
            "json_schema": export_json_schema(),
        }

    @server.tool()
    def update_config(
        preset: str | None = None,
        compress_level: int | None = None,
        optimize_png: bool | None = None,
        metadata_policy: str | None = None,
        color_space: str | None = None,
        auto_orient_exif: bool | None = None,
        collision_policy: str | None = None,
        workers: int | None = None,
        auto_workers: bool = False,
        output_dir: str | None = None,
        locale: str | None = None,
    ) -> dict[str, Any]:
        """Update and atomically persist the shared ``ImageConfig`` file."""
        if auto_workers and workers is not None:
            raise ToolError("Cannot set both 'workers' and 'auto_workers=True'.")

        base = _load_base_config(config_path, preset)
        payload = base.model_dump(mode="python")

        scalar_updates: dict[str, Any] = {
            "compress_level": compress_level,
            "optimize_png": optimize_png,
            "metadata_policy": metadata_policy,
            "color_space": color_space,
            "auto_orient_exif": auto_orient_exif,
            "collision_policy": collision_policy,
            "workers": workers,
            "locale": locale,
        }
        for key, value in scalar_updates.items():
            if value is not None:
                payload[key] = value
        if auto_workers:
            payload["workers"] = None

        try:
            if output_dir is not None:
                payload["output_dir"] = validate_output_dir(
                    output_dir, allowed_roots=configured_roots
                )
            updated = ImageConfig.model_validate(payload)
            saved_path = save_config(updated, config_path)
        except (PathAccessError, ValidationError, ValueError, OSError) as exc:
            raise ToolError(str(exc)) from exc

        return {
            "config": updated.model_dump(mode="json"),
            "config_path": str(saved_path),
        }

    @server.tool()
    def start_conversion_job(
        sources: list[str],
        destination_dir: str,
        preset: str | None = None,
        overrides: dict[str, Any] | None = None,
        recursive: bool = False,
        use_processes: bool = True,
    ) -> dict[str, Any]:
        """Convert local image files or folders to lossless PNG without modifying originals."""
        if not sources:
            raise ToolError("sources must not be empty.")

        try:
            validated_dest = validate_output_dir(destination_dir, allowed_roots=configured_roots)
            resolved_sources: list[Path] = []
            for raw_source in sources:
                path = validate_local_path(raw_source, allowed_roots=configured_roots)
                if not path.exists():
                    raise PathAccessError(f"Source path does not exist: {path}")
                if path.is_dir():
                    for info in scan_folder(path, recursive=recursive):
                        resolved_sources.append(
                            validate_existing_file(str(info.path), allowed_roots=configured_roots)
                        )
                elif path.is_file():
                    resolved_sources.append(path)
                else:
                    raise PathAccessError(f"Source path is neither a file nor a directory: {path}")

            if not resolved_sources:
                raise ToolError("No supported images found in the provided sources.")

            base = _load_base_config(config_path, preset)
            payload = base.model_dump(mode="python")
            if overrides is not None:
                safe_overrides = dict(overrides)
                if "output_dir" in safe_overrides and safe_overrides["output_dir"] is not None:
                    safe_overrides["output_dir"] = validate_output_dir(
                        safe_overrides["output_dir"], allowed_roots=configured_roots
                    )
                payload.update(safe_overrides)
            job_config = ImageConfig.model_validate(payload)
        except ToolError:
            raise
        except (PathAccessError, ValidationError, ValueError, OSError) as exc:
            raise ToolError(str(exc)) from exc

        try:
            record = manager.create_job(resolved_sources, validated_dest, job_config)
            completed = manager.run_job(record.job_id, use_processes=use_processes)
        except (OSError, ValidationError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        return _serialize_job(completed)

    @server.tool()
    def resume_conversion_job(job_id: str, use_processes: bool = True) -> dict[str, Any]:
        """Resume a persisted conversion job without re-encoding already completed items."""
        try:
            record = manager.resume_job(job_id, use_processes=use_processes)
        except (OSError, ValidationError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        return _serialize_job(record)

    @server.tool()
    def list_jobs(resumable_only: bool = False) -> dict[str, Any]:
        """List persisted conversion jobs ordered newest-first."""
        try:
            records = manager.list_resumable_jobs() if resumable_only else manager.list_jobs()
        except OSError as exc:
            raise ToolError(str(exc)) from exc
        return {
            "count": len(records),
            "jobs": [_serialize_job(record) for record in records],
        }

    @server.tool()
    def get_job_status(job_id: str) -> dict[str, Any]:
        """Return the checkpoint status and item breakdown for ``job_id``."""
        try:
            record = manager.get_job(job_id)
        except (OSError, ValidationError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        return _serialize_job(record)

    return server


def main() -> None:
    """Run the FormatPhoto MCP server over local stdio transport."""
    create_mcp_server().run(transport="stdio")
