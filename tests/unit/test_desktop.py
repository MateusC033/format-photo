"""Unit tests for the Qt-free desktop controller and headless PySide6 widgets."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from PIL import Image

from format_photo.config.models import CollisionPolicy, ColorSpace, MetadataPolicy
from format_photo.config.store import load_config
from format_photo.desktop import DesktopController
from format_photo.queue.contracts import ItemStatus, JobStatus


def _create_sample_image(
    path: Path, color: tuple[int, int, int], size: tuple[int, int] = (24, 16)
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color=color)
    img.save(path, format="JPEG", quality=92)
    return path


def test_controller_config_persistence_and_locale(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    jobs_dir = tmp_path / "jobs"
    cache_dir = tmp_path / "cache"
    dest_dir = tmp_path / "output"

    controller = DesktopController(config_path=cfg_path, jobs_dir=jobs_dir, cache_dir=cache_dir)
    assert controller.config.locale == "pt-BR"
    assert controller.destination_dir is None

    controller.set_destination_dir(dest_dir)
    assert controller.destination_dir == dest_dir
    assert load_config(cfg_path).output_dir == dest_dir

    controller.set_locale("en")
    assert controller.translator.locale == "en"
    assert controller.t("desktop.select_all") == "Select all"
    assert load_config(cfg_path).locale == "en"

    controller.apply_preset("share_safe_no_gps")
    reloaded = load_config(cfg_path)
    assert reloaded.metadata_policy is MetadataPolicy.STRIP_GPS
    assert reloaded.locale == "en"
    assert reloaded.output_dir == dest_dir

    updated = reloaded.model_copy(deep=True)
    updated.compress_level = 9
    updated.color_space = ColorSpace.PRESERVE
    updated.collision_policy = CollisionPolicy.OVERWRITE
    controller.update_config(updated)

    final_cfg = load_config(cfg_path)
    assert final_cfg.compress_level == 9
    assert final_cfg.color_space is ColorSpace.PRESERVE
    assert final_cfg.collision_policy is CollisionPolicy.OVERWRITE


def test_controller_scan_expand_thumbnails_and_jobs(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    jobs_dir = tmp_path / "jobs"
    cache_dir = tmp_path / "cache"
    source_dir = tmp_path / "photos"
    dest_dir = tmp_path / "png_out"

    img1 = _create_sample_image(source_dir / "a.jpg", (200, 30, 30))
    img2 = _create_sample_image(source_dir / "b.jpg", (30, 200, 30))
    ignored = source_dir / "notes.txt"
    ignored.write_text("not an image", encoding="utf-8")

    controller = DesktopController(config_path=cfg_path, jobs_dir=jobs_dir, cache_dir=cache_dir)

    with pytest.raises(ValueError, match="Destination directory"):
        controller.create_conversion_job([img1])

    scanned = controller.scan_and_store(source_dir)
    assert [item.path for item in scanned] == [img1, img2]
    assert [item.path for item in controller.items] == [img1, img2]

    expanded = controller.expand_dropped_paths([source_dir, img1, ignored])
    assert expanded == [img1, img2]

    thumbs = controller.load_thumbnails([img1, img2])
    assert len(thumbs) == 2
    assert all(
        thumb.thumbnail_path is not None and thumb.thumbnail_path.is_file() for thumb in thumbs
    )

    controller.set_destination_dir(dest_dir)
    job = controller.create_conversion_job([img1, img2])
    assert job.status is JobStatus.PENDING
    assert job.total_count == 2

    resumable = controller.resumable_jobs()
    assert [item.job_id for item in resumable] == [job.job_id]


def test_controller_preview_workload_auto_and_manual(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    jobs_dir = tmp_path / "jobs"
    cache_dir = tmp_path / "cache"
    source_dir = tmp_path / "photos"

    img1 = _create_sample_image(source_dir / "w1.jpg", (10, 20, 30))
    img2 = _create_sample_image(source_dir / "w2.jpg", (40, 50, 60))

    controller = DesktopController(config_path=cfg_path, jobs_dir=jobs_dir, cache_dir=cache_dir)
    auto_plan = controller.preview_workload([img1, img2])
    assert auto_plan.total_items == 2
    assert auto_plan.total_bytes == img1.stat().st_size + img2.stat().st_size
    assert auto_plan.task_count == 1
    assert auto_plan.active_workers == 1
    assert auto_plan.auto_workers is True
    assert auto_plan.size_tier == "light"

    manual_cfg = controller.config.model_copy(deep=True)
    manual_cfg.workers = 2
    controller.update_config(manual_cfg)
    manual_plan = controller.preview_workload([img1, img2])
    assert manual_plan.total_items == 2
    assert manual_plan.auto_workers is False
    assert manual_plan.active_workers == 2


def test_qt_main_window_workflows(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")

    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent
    from PySide6.QtWidgets import QApplication

    from format_photo.desktop.main_window import DARK_STYLESHEET, FormatPhotoMainWindow

    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    def _wait_until(predicate: object, timeout_s: float = 10.0) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            app.processEvents()
            if callable(predicate) and predicate():
                return
            time.sleep(0.02)
        raise AssertionError("Timed out waiting for Qt background workflow.")

    cfg_path = tmp_path / "config.json"
    jobs_dir = tmp_path / "jobs"
    cache_dir = tmp_path / "cache"
    source_dir = tmp_path / "photos"
    dest_dir = tmp_path / "out"
    dest_dir.mkdir()

    img1 = _create_sample_image(source_dir / "one.jpg", (255, 0, 0))
    img2 = _create_sample_image(source_dir / "two.jpg", (0, 0, 255))
    orig1_bytes = img1.read_bytes()
    orig2_bytes = img2.read_bytes()

    controller = DesktopController(
        config_path=cfg_path,
        jobs_dir=jobs_dir,
        cache_dir=cache_dir,
        use_processes=False,
    )
    window = FormatPhotoMainWindow(controller=controller)
    try:
        assert window.styleSheet() == DARK_STYLESHEET
        assert window.windowTitle() == "FormatPhoto"
        assert window.open_folder_button.text() == "Abrir pasta"

        # Live retranslation pt-BR -> en -> es
        idx_en = window.toolbar_locale_combo.findData("en")
        window.toolbar_locale_combo.setCurrentIndex(idx_en)
        assert window.open_folder_button.text() == "Open folder"
        assert load_config(cfg_path).locale == "en"

        idx_es = window.toolbar_locale_combo.findData("es")
        window.toolbar_locale_combo.setCurrentIndex(idx_es)
        assert window.open_folder_button.text() == controller.t("desktop.open_folder")
        assert load_config(cfg_path).locale == "es"

        # ConfigPanel edits persist directly to shared config.json
        window.config_panel.compress_slider.setValue(3)
        window.config_panel.optimize_checkbox.setChecked(False)
        persisted = load_config(cfg_path)
        assert persisted.compress_level == 3
        assert persisted.optimize_png is False

        # DestinationDropZone folder drop updates destination
        folder_mime = QMimeData()
        folder_mime.setUrls([QUrl.fromLocalFile(str(dest_dir))])
        folder_drop = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.CopyAction,
            folder_mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        window.destination_zone.dropEvent(folder_drop)
        assert controller.destination_dir == dest_dir
        assert load_config(cfg_path).output_dir == dest_dir

        # DestinationDropZone file URLs drop emits images_dropped
        dropped_payloads: list[list[Path]] = []
        window.destination_zone.images_dropped.connect(dropped_payloads.append)
        file_mime = QMimeData()
        file_mime.setUrls([QUrl.fromLocalFile(str(img1))])
        file_drop = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.CopyAction,
            file_mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        window.destination_zone.dropEvent(file_drop)
        assert dropped_payloads == [[img1]]

        _wait_until(lambda: not window.is_converting and (dest_dir / "one.png").exists())
        assert not (dest_dir / "two.png").exists()

        # Open folder populates grid; selecting 1 of 2 converts ONLY selected photo
        window.open_folder(source_dir)
        _wait_until(lambda: window.thumbnail_grid.count() == 2 and not window.is_scanning)
        window.thumbnail_grid.clear_selection_items()
        window.thumbnail_grid.item(1).setSelected(True)
        selected = window.thumbnail_grid.selected_sources()
        assert selected == [img2]

        fresh_dest = tmp_path / "out_selected"
        fresh_dest.mkdir()
        controller.set_destination_dir(fresh_dest)
        window.destination_zone.set_destination(fresh_dest)

        job = window.convert_paths(selected)
        assert job is not None
        _wait_until(lambda: not window.is_converting and (fresh_dest / "two.png").exists())
        assert not (fresh_dest / "one.png").exists()
        assert img1.read_bytes() == orig1_bytes
        assert img2.read_bytes() == orig2_bytes
    finally:
        window.close()


def test_qt_resumable_banner_resumes_incomplete_job(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")

    from PySide6.QtWidgets import QApplication

    from format_photo.desktop.main_window import FormatPhotoMainWindow

    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    def _wait_until(predicate: object, timeout_s: float = 10.0) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            app.processEvents()
            if callable(predicate) and predicate():
                return
            time.sleep(0.02)
        raise AssertionError("Timed out waiting for resumed job.")

    cfg_path = tmp_path / "config.json"
    jobs_dir = tmp_path / "jobs"
    cache_dir = tmp_path / "cache"
    source_dir = tmp_path / "photos"
    dest_dir = tmp_path / "out"
    dest_dir.mkdir()

    img1 = _create_sample_image(source_dir / "first.jpg", (120, 120, 120))
    img2 = _create_sample_image(source_dir / "second.jpg", (20, 200, 180))

    setup_controller = DesktopController(
        config_path=cfg_path,
        jobs_dir=jobs_dir,
        cache_dir=cache_dir,
        use_processes=False,
    )
    setup_controller.set_destination_dir(dest_dir)
    job = setup_controller.create_conversion_job([img1, img2])
    job.status = JobStatus.PAUSED
    job.items[0].status = ItemStatus.DONE
    job.items[0].completed = True
    job.items[0].destination = dest_dir / "first.png"
    setup_controller.journal.save(job)

    controller = DesktopController(
        config_path=cfg_path,
        jobs_dir=jobs_dir,
        cache_dir=cache_dir,
        use_processes=False,
    )
    window = FormatPhotoMainWindow(controller=controller)
    try:
        window.show()
        app.processEvents()
        assert window.resumable_banner.isVisible()
        assert "1/2" in window.resume_banner_button.text()

        window.resume_banner_button.click()
        _wait_until(lambda: not window.is_converting and (dest_dir / "second.png").exists())
        app.processEvents()
        assert not window.resumable_banner.isVisible()
        finished = controller.queue_manager.get_job(job.job_id)
        assert finished.status is JobStatus.COMPLETED
        assert finished.pending_count == 0
    finally:
        window.close()


def test_qt_additive_drop_and_progressive_thumbnail_event(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")

    from datetime import UTC, datetime

    from PySide6.QtWidgets import QApplication

    from format_photo.desktop.main_window import FormatPhotoMainWindow
    from format_photo.queue.contracts import EventKind, ProgressEvent

    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    def _wait_until(predicate: object, timeout_s: float = 10.0) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            app.processEvents()
            if callable(predicate) and predicate():
                return
            time.sleep(0.02)
        raise AssertionError("Timed out waiting for additive drop.")

    cfg_path = tmp_path / "config.json"
    jobs_dir = tmp_path / "jobs"
    cache_dir = tmp_path / "cache"
    source_dir = tmp_path / "photos"
    img1 = _create_sample_image(source_dir / "alpha.jpg", (200, 40, 40))
    img2 = _create_sample_image(source_dir / "beta.jpg", (40, 200, 40))
    thumb_path = _create_sample_image(tmp_path / "alpha_thumb.jpg", (200, 40, 40))

    controller = DesktopController(
        config_path=cfg_path,
        jobs_dir=jobs_dir,
        cache_dir=cache_dir,
        use_processes=False,
    )
    window = FormatPhotoMainWindow(controller=controller)
    try:
        window.show()
        window._on_grid_files_dropped([img1])
        _wait_until(lambda: window.thumbnail_grid.count() == 1 and not window.is_scanning)

        window._on_grid_files_dropped([img1, img2])
        _wait_until(lambda: window.thumbnail_grid.count() == 2 and not window.is_scanning)
        assert [info.path for info in controller.items] == [img1, img2]

        event = ProgressEvent(
            kind=EventKind.THUMBNAIL_READY,
            timestamp=datetime.now(UTC),
            current=1,
            total=2,
            path=img1,
            detail={"thumbnail_path": str(thumb_path)},
        )
        window._on_progress_event(event)
        assert not window.thumbnail_grid.item(0).icon().isNull()
    finally:
        window.close()
