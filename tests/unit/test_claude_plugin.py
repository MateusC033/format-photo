"""Unit tests for the local FormatPhoto Claude MCP plugin."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from PIL import Image

pytest.importorskip("mcp")

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from format_photo.claude_plugin import (
    ALLOWED_ROOTS_ENV_VAR,
    PathAccessError,
    build_claude_desktop_config,
    create_mcp_server,
    validate_existing_file,
    validate_existing_folder,
    validate_local_path,
    validate_output_dir,
)
from format_photo.config.models import PRESET_NAMES, ImageConfig, MetadataPolicy
from format_photo.config.store import CONFIG_ENV_VAR, load_config
from format_photo.queue.contracts import ItemStatus, JobItem, JobRecord, JobStatus
from format_photo.queue.journal import JOBS_DIR_ENV_VAR, JobJournal

EXPECTED_TOOLS: frozenset[str] = frozenset(
    {
        "list_folder_images",
        "get_config",
        "update_config",
        "start_conversion_job",
        "resume_conversion_job",
        "list_jobs",
        "get_job_status",
    }
)


def _make_image(path: Path, color: tuple[int, int, int] = (20, 120, 220)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (16, 12), color=color)
    img.save(path)
    return path


def _call_tool(server: MCPServer, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = asyncio.run(server.call_tool(name, arguments))
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return structured
    content = getattr(result, "content", [])
    assert content, f"Tool {name!r} returned empty content"
    parsed: Any = json.loads(content[0].text)
    assert isinstance(parsed, dict)
    return parsed


def _make_server(
    tmp_path: Path,
    *,
    allowed_roots: list[Path] | None = None,
) -> tuple[MCPServer, Path, Path, Path]:
    config_path = tmp_path / "state" / "config.json"
    jobs_dir = tmp_path / "state" / "jobs"
    cache_dir = tmp_path / "state" / "cache"
    server = create_mcp_server(
        config_path=config_path,
        jobs_dir=jobs_dir,
        cache_dir=cache_dir,
        allowed_roots=allowed_roots,
    )
    return server, config_path, jobs_dir, cache_dir


def test_list_tools_registers_expected_seven_tools(tmp_path: Path) -> None:
    server, _, _, _ = _make_server(tmp_path)
    tools = asyncio.run(server.list_tools())
    assert {tool.name for tool in tools} == EXPECTED_TOOLS


def test_get_and_update_config_share_config_json(tmp_path: Path) -> None:
    root = tmp_path / "photos"
    root.mkdir()
    out_dir = root / "out"
    server, config_path, _, _ = _make_server(tmp_path, allowed_roots=[root])

    initial = _call_tool(server, "get_config", {})
    assert initial["config_path"] == str(config_path)
    assert initial["presets"] == list(PRESET_NAMES)
    assert "properties" in initial["json_schema"]
    assert initial["config"]["compress_level"] == 6
    assert initial["config"]["metadata_policy"] == "keep"

    updated = _call_tool(
        server,
        "update_config",
        {
            "preset": "share_safe_no_gps",
            "compress_level": 3,
            "optimize_png": False,
            "workers": 2,
            "output_dir": str(out_dir),
            "locale": "en",
        },
    )
    assert updated["config_path"] == str(config_path)
    assert config_path.exists()

    reloaded = load_config(config_path)
    assert reloaded.metadata_policy is MetadataPolicy.STRIP_GPS
    assert reloaded.compress_level == 3
    assert reloaded.optimize_png is False
    assert reloaded.workers == 2
    assert reloaded.output_dir == out_dir.resolve()
    assert reloaded.locale == "en"
    assert updated["config"] == reloaded.model_dump(mode="json")

    with pytest.raises(ToolError, match="Cannot set both"):
        _call_tool(server, "update_config", {"workers": 2, "auto_workers": True})

    reset_auto = _call_tool(server, "update_config", {"auto_workers": True})
    assert reset_auto["config"]["workers"] is None
    assert load_config(config_path).workers is None

    with pytest.raises(ToolError, match="Unknown preset"):
        _call_tool(server, "update_config", {"preset": "nonexistent"})


def test_list_folder_images_respects_recursive_flag(tmp_path: Path) -> None:
    root = tmp_path / "photos"
    top_img = _make_image(root / "a.jpg")
    nested_img = _make_image(root / "sub" / "b.jpeg")
    (root / "notes.txt").write_text("ignore me", encoding="utf-8")

    server, _, _, _ = _make_server(tmp_path, allowed_roots=[root])

    flat = _call_tool(server, "list_folder_images", {"folder": str(root), "recursive": False})
    assert flat["folder"] == str(root.resolve())
    assert flat["count"] == 1
    assert flat["images"][0]["path"] == str(top_img.resolve())
    assert flat["images"][0]["extension"] == ".jpg"
    assert flat["images"][0]["category"] == "standard"
    assert flat["images"][0]["size_bytes"] > 0

    deep = _call_tool(server, "list_folder_images", {"folder": str(root), "recursive": True})
    assert deep["count"] == 2
    assert {item["path"] for item in deep["images"]} == {
        str(top_img.resolve()),
        str(nested_img.resolve()),
    }


def test_start_conversion_job_preserves_originals_and_saved_config(tmp_path: Path) -> None:
    root = tmp_path / "photos"
    src_dir = root / "in"
    dest_dir = root / "out"
    img_a = _make_image(src_dir / "one.jpg", color=(10, 200, 30))
    img_b = _make_image(src_dir / "two.bmp", color=(240, 50, 80))
    orig_a = img_a.read_bytes()
    orig_b = img_b.read_bytes()

    server, config_path, _, _ = _make_server(tmp_path, allowed_roots=[root])
    _call_tool(server, "update_config", {"compress_level": 7, "metadata_policy": "keep"})
    saved_before = load_config(config_path)

    job = _call_tool(
        server,
        "start_conversion_job",
        {
            "sources": [str(img_a), str(src_dir)],
            "destination_dir": str(dest_dir),
            "preset": "clean_no_metadata",
            "overrides": {"compress_level": 1, "optimize_png": False},
            "use_processes": True,
        },
    )
    assert job["status"] == "completed"
    assert job["total_count"] == 2
    assert job["completed_count"] == 2
    assert job["pending_count"] == 0
    assert job["failed_count"] == 0
    assert job["destination_dir"] == str(dest_dir.resolve())
    assert set(job["workload"]) == {
        "task_count",
        "active_workers",
        "auto_workers",
        "total_bytes",
        "size_tier",
    }
    assert job["workload"]["task_count"] == 1
    assert job["workload"]["active_workers"] == 1
    assert job["workload"]["auto_workers"] is True
    assert job["workload"]["total_bytes"] == img_a.stat().st_size + img_b.stat().st_size
    assert job["workload"]["size_tier"] == "light"

    # Originals remain untouched
    assert img_a.read_bytes() == orig_a
    assert img_b.read_bytes() == orig_b

    # Outputs exist as valid PNGs
    for item in job["items"]:
        assert item["completed"] is True
        assert item["status"] == "done"
        out_path = Path(item["destination"])
        assert out_path.suffix == ".png"
        assert out_path.is_file()
        with Image.open(out_path) as out_img:
            assert out_img.format == "PNG"
            assert out_img.size == (16, 12)

    # Saved config.json was NOT mutated by job preset/overrides
    assert load_config(config_path) == saved_before

    # list_jobs and get_job_status match
    all_jobs = _call_tool(server, "list_jobs", {"resumable_only": False})
    assert all_jobs["count"] == 1
    assert all_jobs["jobs"][0]["job_id"] == job["job_id"]

    resumable = _call_tool(server, "list_jobs", {"resumable_only": True})
    assert resumable["count"] == 0

    status = _call_tool(server, "get_job_status", {"job_id": job["job_id"]})
    assert status == job

    with pytest.raises(ToolError, match="empty"):
        _call_tool(
            server,
            "start_conversion_job",
            {"sources": [], "destination_dir": str(dest_dir)},
        )

    empty_dir = root / "empty"
    empty_dir.mkdir()
    with pytest.raises(ToolError, match="No supported images"):
        _call_tool(
            server,
            "start_conversion_job",
            {"sources": [str(empty_dir)], "destination_dir": str(dest_dir)},
        )


def test_resume_conversion_job_leaves_completed_item_untouched(tmp_path: Path) -> None:
    root = tmp_path / "photos"
    dest_dir = root / "out"
    img_a = _make_image(root / "a.jpg", color=(1, 2, 3))
    img_b = _make_image(root / "b.jpg", color=(4, 5, 6))
    orig_b = img_b.read_bytes()

    dest_dir.mkdir(parents=True)
    sentinel_bytes = b"sentinel-already-converted-png"
    done_out = dest_dir / "a.png"
    done_out.write_bytes(sentinel_bytes)

    server, _, jobs_dir, _ = _make_server(tmp_path, allowed_roots=[root])
    journal = JobJournal(jobs_dir=jobs_dir)
    now = datetime.now(UTC)
    record = JobRecord(
        job_id="job-partial-resume",
        destination_dir=dest_dir,
        config=ImageConfig(),
        status=JobStatus.PAUSED,
        items=[
            JobItem(
                source=img_a,
                destination=done_out,
                completed=True,
                status=ItemStatus.DONE,
                source_bytes=img_a.stat().st_size,
                output_bytes=len(sentinel_bytes),
                updated_at=now,
            ),
            JobItem(source=img_b),
        ],
        created_at=now,
        updated_at=now,
    )
    journal.save(record)

    resumable = _call_tool(server, "list_jobs", {"resumable_only": True})
    assert resumable["count"] == 1
    assert resumable["jobs"][0]["job_id"] == "job-partial-resume"

    resumed = _call_tool(
        server,
        "resume_conversion_job",
        {"job_id": "job-partial-resume", "use_processes": True},
    )
    assert resumed["status"] == "completed"
    assert resumed["completed_count"] == 2
    assert resumed["pending_count"] == 0
    assert resumed["failed_count"] == 0

    # Completed item was never overwritten or re-encoded
    assert done_out.read_bytes() == sentinel_bytes

    # Pending item was converted cleanly while original stayed intact
    new_out = dest_dir / "b.png"
    assert new_out.is_file()
    with Image.open(new_out) as converted:
        assert converted.format == "PNG"
    assert img_b.read_bytes() == orig_b


def test_security_helpers_reject_invalid_and_escaped_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    regular_file = allowed / "file.txt"
    regular_file.write_text("x", encoding="utf-8")

    # Non-string, empty/whitespace, NUL byte
    with pytest.raises(PathAccessError):
        validate_local_path(cast(Any, 123), allowed_roots=[allowed])
    with pytest.raises(PathAccessError):
        validate_local_path("", allowed_roots=[allowed])
    with pytest.raises(PathAccessError):
        validate_local_path("   ", allowed_roots=[allowed])
    with pytest.raises(PathAccessError):
        validate_local_path(f"{allowed}\x00evil", allowed_roots=[allowed])

    # Outside allowed_roots and '..' traversal escape
    with pytest.raises(PathAccessError):
        validate_local_path(str(outside), allowed_roots=[allowed])
    with pytest.raises(PathAccessError):
        validate_local_path(str(allowed / ".." / "outside"), allowed_roots=[allowed])

    # Output dir pointing to an existing regular file
    with pytest.raises(PathAccessError):
        validate_output_dir(str(regular_file), allowed_roots=[allowed])

    # Existing folder / file checks
    assert validate_existing_folder(str(allowed), allowed_roots=[allowed]) == allowed.resolve()
    with pytest.raises(PathAccessError):
        validate_existing_folder(str(regular_file), allowed_roots=[allowed])
    with pytest.raises(PathAccessError):
        validate_existing_folder(str(allowed / "missing"), allowed_roots=[allowed])

    assert validate_existing_file(str(regular_file), allowed_roots=[allowed]) == (
        regular_file.resolve()
    )
    with pytest.raises(PathAccessError):
        validate_existing_file(str(allowed), allowed_roots=[allowed])
    with pytest.raises(PathAccessError):
        validate_existing_file(str(allowed / "missing.jpg"), allowed_roots=[allowed])

    # Symlink escape outside allowed_roots
    outside_img = _make_image(outside / "secret.jpg")
    symlink_path = allowed / "escape.jpg"
    try:
        os.symlink(outside_img, symlink_path)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are not permitted on this platform")

    with pytest.raises(PathAccessError):
        validate_local_path(str(symlink_path), allowed_roots=[allowed])

    # Environment allow-list parsing skips blanks
    monkeypatch.setenv(
        ALLOWED_ROOTS_ENV_VAR,
        f" {os.pathsep}{allowed}{os.pathsep}   ",
    )
    assert validate_existing_file(str(regular_file)) == regular_file.resolve()
    with pytest.raises(PathAccessError):
        validate_local_path(str(outside))

    # Explicitly set env var with zero non-empty entries fails closed
    for empty_env in ("", "   ", f"{os.pathsep}{os.pathsep}", f" {os.pathsep} "):
        monkeypatch.setenv(ALLOWED_ROOTS_ENV_VAR, empty_env)
        with pytest.raises(PathAccessError):
            validate_local_path(str(regular_file))

    # Unset env var leaves local filesystem unrestricted
    monkeypatch.delenv(ALLOWED_ROOTS_ENV_VAR, raising=False)
    assert validate_local_path(str(outside)) == outside.resolve()


def test_mcp_tools_enforce_path_security(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    img = _make_image(allowed / "ok.jpg")
    outside_img = _make_image(outside / "secret.jpg")
    existing_file = allowed / "not_a_dir.txt"
    existing_file.write_text("data", encoding="utf-8")

    server, _, _, _ = _make_server(tmp_path, allowed_roots=[allowed])

    for bad_folder in [
        "",
        f"{allowed}\x00bad",
        str(outside),
        str(allowed / ".." / "outside"),
    ]:
        with pytest.raises(ToolError):
            _call_tool(server, "list_folder_images", {"folder": bad_folder})

    with pytest.raises(ToolError):
        _call_tool(server, "update_config", {"output_dir": str(existing_file)})

    with pytest.raises(ToolError):
        _call_tool(server, "update_config", {"output_dir": str(outside)})

    with pytest.raises(ToolError):
        _call_tool(
            server,
            "start_conversion_job",
            {"sources": [str(img)], "destination_dir": str(existing_file)},
        )

    with pytest.raises(ToolError):
        _call_tool(
            server,
            "start_conversion_job",
            {"sources": [str(outside_img)], "destination_dir": str(allowed / "out")},
        )

    with pytest.raises(ToolError):
        _call_tool(
            server,
            "start_conversion_job",
            {
                "sources": [str(img)],
                "destination_dir": str(allowed / "out"),
                "overrides": {"output_dir": str(outside)},
            },
        )

    # Symlink escape inside a scanned folder must be hidden by list_folder_images
    # and rejected by start_conversion_job
    symlink_in_folder = allowed / "link.jpg"
    nested_symlink = allowed / "sub" / "nested_link.jpg"
    nested_symlink.parent.mkdir()
    try:
        os.symlink(outside_img, symlink_in_folder)
        os.symlink(outside_img, nested_symlink)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are not permitted on this platform")

    flat_listing = _call_tool(
        server,
        "list_folder_images",
        {"folder": str(allowed), "recursive": False},
    )
    assert flat_listing["count"] == 1
    assert [entry["path"] for entry in flat_listing["images"]] == [str(img.resolve())]

    deep_listing = _call_tool(
        server,
        "list_folder_images",
        {"folder": str(allowed), "recursive": True},
    )
    assert deep_listing["count"] == 1
    assert [entry["path"] for entry in deep_listing["images"]] == [str(img.resolve())]

    with pytest.raises(ToolError):
        _call_tool(
            server,
            "start_conversion_job",
            {"sources": [str(allowed)], "destination_dir": str(allowed / "out")},
        )


def test_mcp_tools_wrap_io_and_validation_errors_as_tool_error(tmp_path: Path) -> None:
    root = tmp_path / "photos"
    img = _make_image(root / "ok.jpg")
    config_path = tmp_path / "state" / "config.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("{not valid json", encoding="utf-8")

    # Make jobs_dir a regular file so manager.create_job raises OSError
    bad_jobs_dir = tmp_path / "state" / "jobs_file"
    bad_jobs_dir.write_text("blocker", encoding="utf-8")

    server = create_mcp_server(
        config_path=config_path,
        jobs_dir=bad_jobs_dir,
        cache_dir=tmp_path / "state" / "cache",
        allowed_roots=[root],
    )

    with pytest.raises(ToolError):
        _call_tool(server, "get_config", {})
    with pytest.raises(ToolError):
        _call_tool(server, "update_config", {"compress_level": 4})
    with pytest.raises(ToolError):
        _call_tool(
            server,
            "start_conversion_job",
            {"sources": [str(img)], "destination_dir": str(root / "out")},
        )
    assert _call_tool(server, "list_jobs", {}) == {"count": 0, "jobs": []}
    with pytest.raises(ToolError):
        _call_tool(server, "get_job_status", {"job_id": "missing-job"})
    with pytest.raises(ToolError):
        _call_tool(server, "resume_conversion_job", {"job_id": "missing-job"})

    # With a valid config, OSError from manager.create_job still maps to ToolError
    config_path.write_text(ImageConfig().model_dump_json(), encoding="utf-8")
    with pytest.raises(ToolError):
        _call_tool(
            server,
            "start_conversion_job",
            {"sources": [str(img)], "destination_dir": str(root / "out")},
        )


def test_build_claude_desktop_config_structure_and_env(tmp_path: Path) -> None:
    bare = build_claude_desktop_config()
    assert bare == {"mcpServers": {"format-photo": {"command": "format-photo-mcp", "args": []}}}
    assert "env" not in bare["mcpServers"]["format-photo"]

    empty_roots = build_claude_desktop_config(allowed_roots=[])
    assert "env" not in empty_roots["mcpServers"]["format-photo"]

    project_dir = tmp_path / "repo"
    root_a = tmp_path / "photos_a"
    root_b = tmp_path / "photos_b"
    cfg_path = tmp_path / "config.json"
    jobs_dir = tmp_path / "jobs"

    configured = build_claude_desktop_config(
        project_dir=project_dir,
        allowed_roots=[root_a, root_b],
        config_path=cfg_path,
        jobs_dir=jobs_dir,
    )
    entry = configured["mcpServers"]["format-photo"]
    assert entry["command"] == "uv"
    assert entry["args"] == ["--directory", str(project_dir), "run", "format-photo-mcp"]
    assert entry["env"] == {
        ALLOWED_ROOTS_ENV_VAR: os.pathsep.join([str(root_a), str(root_b)]),
        CONFIG_ENV_VAR: str(cfg_path),
        JOBS_DIR_ENV_VAR: str(jobs_dir),
    }
