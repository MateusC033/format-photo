"""Unit tests for shared ImageConfig models, presets, and JSON store."""

from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import pytest
from pydantic import ValidationError

from format_photo.config import (
    CONFIG_ENV_VAR,
    PRESET_NAMES,
    PRESETS,
    CollisionPolicy,
    ColorSpace,
    ImageConfig,
    MetadataPolicy,
    ResizeConfig,
    default_config_path,
    export_json_schema,
    get_preset,
    load_config,
    save_config,
)
from format_photo.config import store as config_store


def test_image_config_defaults() -> None:
    cfg = ImageConfig()
    assert cfg.schema_version == 1
    assert cfg.output_format == "png"
    assert cfg.compress_level == 6
    assert cfg.optimize_png is True
    assert cfg.metadata_policy == MetadataPolicy.KEEP
    assert cfg.color_space == ColorSpace.SRGB
    assert cfg.auto_orient_exif is True
    assert cfg.resize == ResizeConfig()
    assert cfg.resize.enabled is False
    assert cfg.resize.max_width is None
    assert cfg.resize.max_height is None
    assert cfg.resize.preserve_aspect_ratio is True
    assert cfg.collision_policy == CollisionPolicy.RENAME
    assert cfg.workers is None
    assert cfg.thumbnail_size == 256
    assert cfg.thumbnail_format == "webp"
    assert cfg.output_dir is None
    assert cfg.locale == "pt-BR"


@pytest.mark.parametrize("level", [-1, 10, 99])
def test_compress_level_bounds_validation(level: int) -> None:
    with pytest.raises(ValidationError):
        ImageConfig(compress_level=level)


@pytest.mark.parametrize("level", [0, 6, 9])
def test_compress_level_valid_bounds(level: int) -> None:
    assert ImageConfig(compress_level=level).compress_level == level


def test_image_config_extra_forbid_and_validate_assignment() -> None:
    with pytest.raises(ValidationError):
        ImageConfig.model_validate({"unknown_option": True})

    cfg = ImageConfig()
    with pytest.raises(ValidationError):
        cfg.compress_level = 12

    with pytest.raises(ValidationError):
        cfg.thumbnail_size = 32

    with pytest.raises(ValidationError):
        cfg.workers = 0


def test_resize_config_validation_and_immutability() -> None:
    with pytest.raises(ValidationError, match="max_width"):
        ResizeConfig(enabled=True)

    with pytest.raises(ValidationError):
        ResizeConfig.model_validate({"extra_field": 123})

    valid_w = ResizeConfig(enabled=True, max_width=1920)
    assert valid_w.max_width == 1920
    assert valid_w.max_height is None

    valid_h = ResizeConfig(enabled=True, max_height=1080)
    assert valid_h.max_height == 1080

    with pytest.raises(ValidationError):
        valid_w.max_width = 800  # type: ignore[misc]


@pytest.mark.parametrize("dimension", [0, -1, 65536])
def test_resize_config_invalid_dimension_bounds(dimension: int) -> None:
    with pytest.raises(ValidationError):
        ResizeConfig(enabled=True, max_width=dimension)
    with pytest.raises(ValidationError):
        ResizeConfig(enabled=True, max_height=dimension)


@pytest.mark.parametrize("locale", ["pt-BR", "en", "es", "zh-Hant", "pt-BR-valencia"])
def test_image_config_valid_locale_patterns(locale: str) -> None:
    assert ImageConfig(locale=locale).locale == locale


@pytest.mark.parametrize("locale", ["en_US", "../en", "1234", "a", "pt--BR", "en-"])
def test_image_config_invalid_locale_patterns(locale: str) -> None:
    with pytest.raises(ValidationError):
        ImageConfig(locale=locale)


def test_presets_immutability_and_mutable_get_preset_copies() -> None:
    expected = (
        "lossless_default",
        "fast_lossless",
        "share_safe_no_gps",
        "clean_no_metadata",
    )
    assert expected == PRESET_NAMES
    assert set(PRESETS) == set(expected)

    with pytest.raises(TypeError):
        PRESETS["custom"] = ImageConfig()  # type: ignore[index]

    with pytest.raises(ValidationError):
        PRESETS["lossless_default"].compress_level = 0

    assert PRESETS["lossless_default"].model_dump() == ImageConfig().model_dump()
    assert get_preset("fast_lossless").compress_level == 1
    assert get_preset("fast_lossless").optimize_png is False
    assert get_preset("share_safe_no_gps").metadata_policy == MetadataPolicy.STRIP_GPS
    assert get_preset("clean_no_metadata").metadata_policy == MetadataPolicy.STRIP_ALL

    first = get_preset("lossless_default")
    first.compress_level = 0
    first.locale = "en"
    second = get_preset("lossless_default")
    assert second.compress_level == 6
    assert second.locale == "pt-BR"
    assert PRESETS["lossless_default"].compress_level == 6


def test_get_preset_unknown_raises_clear_key_error() -> None:
    with pytest.raises(KeyError, match="Unknown preset 'nonexistent'"):
        get_preset("nonexistent")


def test_load_and_save_config_round_trip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "nested" / "config.json"
    assert load_config(cfg_path) == ImageConfig()

    original = ImageConfig(
        compress_level=2,
        optimize_png=False,
        metadata_policy=MetadataPolicy.STRIP_GPS,
        color_space=ColorSpace.PRESERVE,
        resize=ResizeConfig(enabled=True, max_width=2048, preserve_aspect_ratio=True),
        collision_policy=CollisionPolicy.SKIP,
        workers=4,
        thumbnail_size=512,
        thumbnail_format="jpeg",
        output_dir=tmp_path / "out",
        locale="es",
    )
    saved_to = save_config(original, cfg_path)
    assert saved_to == cfg_path
    assert cfg_path.exists()
    assert load_config(cfg_path) == original
    leftover_tmp = list(cfg_path.parent.glob("*.tmp"))
    assert leftover_tmp == []


def test_default_config_path_env_override_and_platform_defaults(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    override_path = tmp_path / "override.json"
    monkeypatch.setenv(CONFIG_ENV_VAR, str(override_path))
    assert default_config_path() == override_path

    save_config(ImageConfig(compress_level=9))
    assert override_path.exists()
    assert load_config().compress_level == 9

    monkeypatch.delenv(CONFIG_ENV_VAR, raising=False)
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(config_store, "Path", PurePosixPath)
    monkeypatch.setenv("XDG_CONFIG_HOME", "/tmp/xdg")
    assert default_config_path() == PurePosixPath("/tmp/xdg/format-photo/config.json")

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(config_store, "Path", PureWindowsPath)
    monkeypatch.setenv("APPDATA", r"C:\Users\demo\AppData\Roaming")
    assert default_config_path() == PureWindowsPath(
        r"C:\Users\demo\AppData\Roaming\FormatPhoto\config.json"
    )


def test_load_config_bom_and_invalid_json(tmp_path: Path) -> None:
    bom_path = tmp_path / "bom.json"
    expected = ImageConfig(compress_level=3, locale="en")
    bom_path.write_text(expected.model_dump_json(indent=2), encoding="utf-8-sig")
    assert load_config(bom_path) == expected

    corrupt_path = tmp_path / "corrupt.json"
    corrupt_path.write_text("{not-json", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(corrupt_path)

    unknown_path = tmp_path / "unknown.json"
    unknown_path.write_text('{"unknown_key": 1}', encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(unknown_path)


def test_save_config_atomic_replace_leaves_no_tmp_and_cleans_up_on_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.json"
    initial = ImageConfig(compress_level=3)
    save_config(initial, cfg_path)

    def failing_replace(_src: Any, _dst: Any) -> None:
        raise OSError("Simulated replace failure")

    monkeypatch.setattr(os, "replace", failing_replace)
    with pytest.raises(OSError, match="Simulated replace failure"):
        save_config(ImageConfig(compress_level=8), cfg_path)

    assert load_config(cfg_path) == initial
    assert list(tmp_path.glob("*.tmp")) == []


def test_save_config_cleans_up_tmp_on_fsync_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_path = tmp_path / "config.json"

    def failing_fsync(_fd: int) -> None:
        raise OSError("Simulated fsync failure")

    monkeypatch.setattr(os, "fsync", failing_fsync)
    with pytest.raises(OSError, match="Simulated fsync failure"):
        save_config(ImageConfig(compress_level=5), cfg_path)

    assert not cfg_path.exists()
    assert list(tmp_path.glob("*.tmp")) == []


def test_export_json_schema() -> None:
    schema = export_json_schema()
    encoded = json.dumps(schema)
    assert isinstance(encoded, str)
    assert schema["type"] == "object"
    assert schema["title"] == "ImageConfig"
    assert schema["additionalProperties"] is False
    properties = schema["properties"]
    for expected in (
        "schema_version",
        "output_format",
        "compress_level",
        "optimize_png",
        "metadata_policy",
        "color_space",
        "auto_orient_exif",
        "resize",
        "collision_policy",
        "workers",
        "thumbnail_size",
        "thumbnail_format",
        "output_dir",
        "locale",
    ):
        assert expected in properties
