"""Unit tests for the FormatPhoto command-line interface."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from format_photo.cli import build_parser, main
from format_photo.config.models import (
    CollisionPolicy,
    ColorSpace,
    ImageConfig,
    MetadataPolicy,
)
from format_photo.queue.contracts import ItemStatus, JobItem, JobRecord, JobStatus
from format_photo.queue.journal import JobJournal


def _write_rgb_image(
    path: Path,
    *,
    size: tuple[int, int] = (16, 12),
    color: tuple[int, int, int] = (20, 120, 220),
    fmt: str = "JPEG",
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color=color)
    img.save(path, format=fmt)
    return path


def _read_json(output: str) -> Any:
    return json.loads(output)


class TestBuildParser:
    def test_exposes_expected_subcommands(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["scan", "photos", "--recursive", "--json"])
        assert args.command == "scan"
        assert args.folder == Path("photos")
        assert args.recursive is True
        assert args.json is True


class TestScanCommand:
    def test_scan_text_and_recursive(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        photos = tmp_path / "photos"
        top = _write_rgb_image(photos / "alpha.jpg")
        nested = _write_rgb_image(photos / "nested" / "beta.jpg")
        (photos / "notes.txt").write_text("ignore", encoding="utf-8")

        exit_code = main(["--locale", "en", "scan", str(photos)])
        captured = capsys.readouterr()
        assert exit_code == 0
        assert "Found 1 photo(s)" in captured.out
        assert str(top) in captured.out
        assert str(nested) not in captured.out

        exit_code = main(["scan", str(photos), "--recursive", "--locale", "en"])
        captured = capsys.readouterr()
        assert exit_code == 0
        assert "Found 2 photo(s)" in captured.out
        assert str(top) in captured.out
        assert str(nested) in captured.out

    def test_scan_json_outputs_source_image_info_list(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        photos = tmp_path / "photos"
        img = _write_rgb_image(photos / "photo.JPG")

        exit_code = main(["scan", str(photos), "--json"])
        captured = capsys.readouterr()
        assert exit_code == 0
        payload = _read_json(captured.out)
        assert isinstance(payload, list)
        assert len(payload) == 1
        assert Path(payload[0]["path"]) == img
        assert payload[0]["extension"] == ".jpg"
        assert payload[0]["category"] == "standard"
        assert payload[0]["size_bytes"] > 0

    def test_scan_missing_folder_returns_1(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        missing = tmp_path / "does-not-exist"
        exit_code = main(["scan", str(missing)])
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "Error:" in captured.err

    def test_scan_file_instead_of_folder_returns_1(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        img = _write_rgb_image(tmp_path / "single.jpg")
        exit_code = main(["scan", str(img)])
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "Error:" in captured.err


class TestConfigCommands:
    def test_config_show_text_and_json(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        cfg_path = tmp_path / "config.json"

        exit_code = main(["--config", str(cfg_path), "config", "show", "--json"])
        captured = capsys.readouterr()
        assert exit_code == 0
        payload = _read_json(captured.out)
        assert payload["output_format"] == "png"
        assert payload["compress_level"] == 6
        assert payload["locale"] == "pt-BR"

        exit_code = main(["--config", str(cfg_path), "--locale", "en", "config", "show"])
        captured = capsys.readouterr()
        assert exit_code == 0
        assert "PNG compression level: 6" in captured.out
        assert "Parallel workers: Auto" in captured.out

    def test_config_set_preset_and_overrides_persist(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        cfg_path = tmp_path / "nested" / "config.json"
        out_dir = tmp_path / "exports"

        exit_code = main(
            [
                "config",
                "set",
                "--config",
                str(cfg_path),
                "--preset",
                "fast_lossless",
                "--compress-level",
                "3",
                "--optimize-png",
                "--metadata",
                "strip_gps",
                "--color-space",
                "preserve",
                "--collision",
                "skip",
                "--workers",
                "4",
                "--output-dir",
                str(out_dir),
                "--locale",
                "en",
            ]
        )
        captured = capsys.readouterr()
        assert exit_code == 0
        assert f"Configuration saved to {cfg_path}." in captured.out
        assert cfg_path.is_file()

        saved = ImageConfig.model_validate_json(cfg_path.read_text(encoding="utf-8"))
        assert saved.compress_level == 3
        assert saved.optimize_png is True
        assert saved.metadata_policy is MetadataPolicy.STRIP_GPS
        assert saved.color_space is ColorSpace.PRESERVE
        assert saved.collision_policy is CollisionPolicy.SKIP
        assert saved.workers == 4
        assert saved.output_dir == out_dir
        assert saved.locale == "en"

        exit_code = main(
            [
                "--config",
                str(cfg_path),
                "config",
                "set",
                "--no-optimize-png",
                "--workers-auto",
                "--json",
            ]
        )
        captured = capsys.readouterr()
        assert exit_code == 0
        updated = _read_json(captured.out)
        assert updated["optimize_png"] is False
        assert updated["workers"] is None
        assert updated["compress_level"] == 3

    def test_config_set_invalid_value_returns_1(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        cfg_path = tmp_path / "config.json"
        exit_code = main(["--config", str(cfg_path), "config", "set", "--compress-level", "99"])
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "Error:" in captured.err
        assert not cfg_path.exists()

    def test_config_schema_outputs_valid_json_schema(
        self,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        exit_code = main(["config", "schema"])
        captured = capsys.readouterr()
        assert exit_code == 0
        schema = _read_json(captured.out)
        assert schema["type"] == "object"
        assert "compress_level" in schema["properties"]
        assert "metadata_policy" in schema["properties"]
        assert "locale" in schema["properties"]


class TestConvertCommand:
    def test_convert_images_and_json_output(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        src_dir = tmp_path / "in"
        out_dir = tmp_path / "out"
        jobs_dir = tmp_path / "jobs"
        cfg_path = tmp_path / "config.json"
        _write_rgb_image(src_dir / "one.jpg", color=(255, 0, 0))
        _write_rgb_image(src_dir / "sub" / "two.bmp", color=(0, 255, 0), fmt="BMP")

        exit_code = main(
            [
                "--config",
                str(cfg_path),
                "convert",
                str(src_dir),
                "--recursive",
                "--out",
                str(out_dir),
                "--jobs-dir",
                str(jobs_dir),
                "--no-processes",
                "--json",
            ]
        )
        captured = capsys.readouterr()
        assert exit_code == 0
        payload = _read_json(captured.out)
        assert payload["status"] == JobStatus.COMPLETED.value
        assert len(payload["items"]) == 2
        assert (out_dir / "one.png").is_file()
        assert (out_dir / "two.png").is_file()
        with Image.open(out_dir / "one.png") as converted:
            assert converted.format == "PNG"
            assert converted.size == (16, 12)

    def test_convert_text_summary_and_config_not_mutated(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        cfg_path = tmp_path / "config.json"
        initial = ImageConfig(compress_level=8, optimize_png=True, locale="en")
        cfg_path.write_text(initial.model_dump_json(indent=2), encoding="utf-8")
        before = cfg_path.read_text(encoding="utf-8")

        img = _write_rgb_image(tmp_path / "photo.jpg")
        out_dir = tmp_path / "out"
        jobs_dir = tmp_path / "jobs"

        exit_code = main(
            [
                "--config",
                str(cfg_path),
                "convert",
                str(img),
                "--out",
                str(out_dir),
                "--preset",
                "fast_lossless",
                "--compress-level",
                "1",
                "--no-optimize-png",
                "--metadata",
                "strip_all",
                "--workers",
                "1",
                "--jobs-dir",
                str(jobs_dir),
                "--no-processes",
            ]
        )
        captured = capsys.readouterr()
        assert exit_code == 0
        assert "Conversion finished: 1 done, 0 failed, 0 skipped." in captured.out
        assert cfg_path.read_text(encoding="utf-8") == before
        assert (out_dir / "photo.png").is_file()

    def test_convert_corrupt_image_returns_exit_code_2(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        good = _write_rgb_image(tmp_path / "good.jpg")
        corrupt = tmp_path / "corrupt.jpg"
        corrupt.write_bytes(b"not a valid jpeg image")
        out_dir = tmp_path / "out"
        jobs_dir = tmp_path / "jobs"

        exit_code = main(
            [
                "--locale",
                "en",
                "convert",
                str(good),
                str(corrupt),
                "--out",
                str(out_dir),
                "--jobs-dir",
                str(jobs_dir),
                "--no-processes",
            ]
        )
        captured = capsys.readouterr()
        assert exit_code == 2
        assert "1 done, 1 failed, 0 skipped." in captured.out
        assert (out_dir / "good.png").is_file()

    def test_convert_missing_input_returns_1(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        missing = tmp_path / "missing.jpg"
        exit_code = main(
            [
                "convert",
                str(missing),
                "--out",
                str(tmp_path / "out"),
                "--jobs-dir",
                str(tmp_path / "jobs"),
                "--no-processes",
            ]
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "Error:" in captured.err


class TestResumeCommand:
    def test_resume_empty_list_and_default(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        jobs_dir = tmp_path / "jobs"

        exit_code = main(["--locale", "en", "resume", "--list", "--jobs-dir", str(jobs_dir)])
        captured = capsys.readouterr()
        assert exit_code == 0
        assert "No incomplete jobs found." in captured.out

        exit_code = main(["resume", "--list", "--jobs-dir", str(jobs_dir), "--json"])
        captured = capsys.readouterr()
        assert exit_code == 0
        assert _read_json(captured.out) == {"resumable": []}

        exit_code = main(["--locale", "en", "resume", "--jobs-dir", str(jobs_dir)])
        captured = capsys.readouterr()
        assert exit_code == 0
        assert "No incomplete jobs found." in captured.out

        exit_code = main(["resume", "--jobs-dir", str(jobs_dir), "--json"])
        captured = capsys.readouterr()
        assert exit_code == 0
        assert _read_json(captured.out) == {"resumable": []}

    def test_resume_list_and_specific_job_skips_completed_item(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        jobs_dir = tmp_path / "jobs"
        out_dir = tmp_path / "out"
        out_dir.mkdir(parents=True)
        done_src = _write_rgb_image(tmp_path / "done.jpg")
        pending_src = _write_rgb_image(tmp_path / "pending.jpg")
        sentinel_out = out_dir / "done.png"
        sentinel_out.write_bytes(b"already-converted-sentinel")

        now = datetime.now(UTC)
        journal = JobJournal(jobs_dir)
        record = JobRecord(
            job_id="job-partial-1",
            destination_dir=out_dir,
            config=ImageConfig(locale="en", workers=1),
            status=JobStatus.PAUSED,
            items=[
                JobItem(
                    source=done_src,
                    destination=sentinel_out,
                    completed=True,
                    status=ItemStatus.DONE,
                    source_bytes=done_src.stat().st_size,
                    output_bytes=len(b"already-converted-sentinel"),
                    updated_at=now,
                ),
                JobItem(source=pending_src),
            ],
            created_at=now,
            updated_at=now,
        )
        journal.save(record)

        exit_code = main(["--locale", "en", "resume", "--list", "--jobs-dir", str(jobs_dir)])
        captured = capsys.readouterr()
        assert exit_code == 0
        assert "job-partial-1" in captured.out
        assert "1/2 pending" in captured.out

        exit_code = main(["resume", "--list", "--jobs-dir", str(jobs_dir), "--json"])
        captured = capsys.readouterr()
        assert exit_code == 0
        listed = _read_json(captured.out)
        assert [item["job_id"] for item in listed["resumable"]] == ["job-partial-1"]

        exit_code = main(
            [
                "--locale",
                "en",
                "resume",
                "job-partial-1",
                "--jobs-dir",
                str(jobs_dir),
                "--no-processes",
                "--json",
            ]
        )
        captured = capsys.readouterr()
        assert exit_code == 0
        resumed = _read_json(captured.out)
        assert resumed["status"] == JobStatus.COMPLETED.value
        assert sentinel_out.read_bytes() == b"already-converted-sentinel"
        assert (out_dir / "pending.png").is_file()

    def test_resume_default_picks_latest_resumable_job(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        jobs_dir = tmp_path / "jobs"
        out_old = tmp_path / "out-old"
        out_new = tmp_path / "out-new"
        old_src = _write_rgb_image(tmp_path / "old.jpg")
        new_done_src = _write_rgb_image(tmp_path / "new_done.jpg")
        new_pending_src = _write_rgb_image(tmp_path / "new_pending.jpg")
        out_new.mkdir(parents=True)
        sentinel = out_new / "new_done.png"
        sentinel.write_bytes(b"keep-me")

        older = datetime.now(UTC) - timedelta(minutes=10)
        newer = datetime.now(UTC)
        journal = JobJournal(jobs_dir)
        journal.save(
            JobRecord(
                job_id="job-older",
                destination_dir=out_old,
                config=ImageConfig(locale="en", workers=1),
                status=JobStatus.INTERRUPTED,
                items=[JobItem(source=old_src)],
                created_at=older,
                updated_at=older,
            )
        )
        journal.save(
            JobRecord(
                job_id="job-newer",
                destination_dir=out_new,
                config=ImageConfig(locale="en", workers=1),
                status=JobStatus.PAUSED,
                items=[
                    JobItem(
                        source=new_done_src,
                        destination=sentinel,
                        completed=True,
                        status=ItemStatus.DONE,
                        updated_at=newer,
                    ),
                    JobItem(source=new_pending_src),
                ],
                created_at=newer,
                updated_at=newer,
            )
        )

        exit_code = main(
            ["--locale", "en", "resume", "--jobs-dir", str(jobs_dir), "--no-processes"]
        )
        captured = capsys.readouterr()
        assert exit_code == 0
        assert "Conversion finished: 2 done, 0 failed, 0 skipped." in captured.out
        assert sentinel.read_bytes() == b"keep-me"
        assert (out_new / "new_pending.png").is_file()
        assert not (out_old / "old.png").exists()

    def test_resume_missing_job_id_returns_1(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        exit_code = main(
            ["resume", "nonexistent-job", "--jobs-dir", str(tmp_path / "jobs"), "--no-processes"]
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "Error:" in captured.err


class TestLocalization:
    @pytest.mark.parametrize(
        ("locale", "expected_snippet"),
        [
            ("pt-BR", "1 foto(s) encontrada(s) em"),
            ("en", "Found 1 photo(s) in"),
            ("es", "Se encontraron 1 foto(s) en"),
        ],
    )
    def test_scan_localized_output_before_and_after_subcommand(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        locale: str,
        expected_snippet: str,
    ) -> None:
        photos = tmp_path / "photos"
        _write_rgb_image(photos / "pic.jpg")

        assert main(["--locale", locale, "scan", str(photos)]) == 0
        assert expected_snippet in capsys.readouterr().out

        assert main(["scan", str(photos), "--locale", locale]) == 0
        assert expected_snippet in capsys.readouterr().out
