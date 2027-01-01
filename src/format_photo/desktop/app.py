"""Entry point for launching the FormatPhoto PySide6 desktop application."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from format_photo.desktop.controller import DesktopController
from format_photo.desktop.main_window import FormatPhotoMainWindow


def launch_desktop(
    *,
    config_path: Path | None = None,
    jobs_dir: Path | None = None,
    cache_dir: Path | None = None,
) -> int:
    """Create and run the PySide6 FormatPhoto desktop application."""
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication(sys.argv)

    controller = DesktopController(
        config_path=config_path,
        jobs_dir=jobs_dir,
        cache_dir=cache_dir,
    )
    app.setApplicationName(controller.t("app.name"))

    window = FormatPhotoMainWindow(controller=controller)
    window.show()
    return int(app.exec())


def main() -> int:
    """CLI entry point for launching the desktop window."""
    return launch_desktop()


if __name__ == "__main__":
    raise SystemExit(main())
