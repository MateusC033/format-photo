"""Smoke tests confirming package version and subpackage imports."""

import importlib

import format_photo

SUBPACKAGES = (
    "format_photo.config",
    "format_photo.core",
    "format_photo.thumbnails",
    "format_photo.queue",
    "format_photo.i18n",
    "format_photo.cli",
    "format_photo.desktop",
    "format_photo.claude_plugin",
)


def test_version() -> None:
    assert format_photo.__version__ == "0.1.0"


def test_subpackages_importable() -> None:
    for module_name in SUBPACKAGES:
        module = importlib.import_module(module_name)
        assert module is not None
