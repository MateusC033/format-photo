"""Main window and dark stylesheet for the FormatPhoto PySide6 desktop app."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from format_photo.config.models import ImageConfig
from format_photo.core.contracts import SourceImageInfo, classify_extension
from format_photo.core.scanner import scan_folder
from format_photo.desktop.controller import DesktopController
from format_photo.desktop.widgets import (
    ActivityProgressBar,
    ConfigPanel,
    DestinationDropZone,
    EmptyStateDropLabel,
    ThumbnailGridWidget,
)
from format_photo.i18n.contracts import SUPPORTED_LOCALES
from format_photo.i18n.translator import normalize_locale
from format_photo.queue.contracts import (
    EventKind,
    ItemStatus,
    JobRecord,
    JobStatus,
    ProgressEvent,
)
from format_photo.thumbnails.contracts import ThumbnailResult

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0f172a;
    color: #f1f5f9;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}

QFrame#toolbarFrame, QWidget#activityBar, QWidget#configPanel {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 10px;
}

QFrame#subCard {
    background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 8px;
}

QFrame#resumableBanner {
    background-color: #292012;
    border: 1px solid #f59e0b;
    border-radius: 8px;
}

QFrame#destinationDropZone {
    background-color: #1e293b;
    border: 2px dashed #475569;
    border-radius: 10px;
}

QFrame#destinationDropZone[dragActive="true"] {
    background-color: #172554;
    border: 2px dashed #3b82f6;
}

QListWidget#thumbnailGrid {
    background-color: #111827;
    border: 1px solid #334155;
    border-radius: 10px;
    padding: 8px;
}

QListWidget#thumbnailGrid::item {
    background-color: #1e293b;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 6px;
    color: #e2e8f0;
}

QListWidget#thumbnailGrid::item:hover {
    border: 1px solid #475569;
    background-color: #243247;
}

QListWidget#thumbnailGrid::item:selected {
    border: 2px solid #3b82f6;
    background-color: #1d4ed8;
    color: #ffffff;
}

QPushButton {
    background-color: #334155;
    color: #f8fafc;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: 500;
}

QPushButton:hover:enabled {
    background-color: #475569;
}

QPushButton:disabled {
    background-color: #1e293b;
    color: #64748b;
    border-color: #334155;
}

QPushButton#primaryButton {
    background-color: #3b82f6;
    border-color: #2563eb;
    color: #ffffff;
    font-weight: 600;
}

QPushButton#primaryButton:hover:enabled {
    background-color: #2563eb;
}

QPushButton#primaryButton:disabled {
    background-color: #1e3a5f;
    border-color: #1e3a5f;
    color: #64748b;
}

QPushButton#resumeButton {
    background-color: #f59e0b;
    border-color: #d97706;
    color: #0f172a;
    font-weight: 600;
}

QPushButton#resumeButton:hover:enabled {
    background-color: #d97706;
}

QComboBox, QSpinBox {
    background-color: #0f172a;
    color: #f1f5f9;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 5px 8px;
}

QComboBox::drop-down {
    border: none;
    width: 20px;
}

QProgressBar {
    background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 6px;
    text-align: center;
    color: #f8fafc;
    font-size: 11px;
}

QProgressBar::chunk {
    background-color: #3b82f6;
    border-radius: 5px;
}

QLabel#sectionTitle {
    font-weight: 600;
    color: #f8fafc;
}

QLabel#statusBadge {
    font-weight: 600;
    color: #38bdf8;
}

QLabel#mutedLabel, QLabel#mutedNote {
    color: #94a3b8;
    font-size: 12px;
}

QLabel#emptyStateLabel {
    color: #94a3b8;
    font-size: 14px;
    background-color: #111827;
    border: 1px dashed #334155;
    border-radius: 10px;
    padding: 24px;
}

QScrollArea {
    border: none;
    background-color: transparent;
}
"""


class _EventBridge(QObject):
    """Thread-safe signal bridge from worker threads onto the Qt main thread."""

    event_received = Signal(object)
    scan_finished = Signal(int, list, bool)
    thumbnails_finished = Signal(int, list)
    job_finished = Signal(object)
    error_occurred = Signal(str)


class FormatPhotoMainWindow(QMainWindow):
    """Primary desktop window for FormatPhoto."""

    def __init__(
        self,
        controller: DesktopController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = DesktopController() if controller is None else controller
        self._bridge = _EventBridge(self)
        self._closing = False

        self._pause_event = threading.Event()
        self._cancel_event = threading.Event()
        self._active_scan_thread: threading.Thread | None = None
        self._active_job_thread: threading.Thread | None = None
        self._scan_generation = 0
        self._syncing_toolbar_locale = False

        self.setMinimumSize(1024, 680)
        self.resize(1240, 780)
        self.setStyleSheet(DARK_STYLESHEET)

        central = QWidget(self)
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(14, 14, 14, 14)
        main_layout.setSpacing(10)

        # Top toolbar
        toolbar = QFrame(central)
        toolbar.setObjectName("toolbarFrame")
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(12, 10, 12, 10)
        toolbar_layout.setSpacing(8)

        self.open_folder_button = QPushButton(toolbar)
        self.open_folder_button.clicked.connect(self._on_open_folder_clicked)
        toolbar_layout.addWidget(self.open_folder_button)

        self.select_all_button = QPushButton(toolbar)
        self.select_all_button.clicked.connect(self._on_select_all_clicked)
        toolbar_layout.addWidget(self.select_all_button)

        self.clear_selection_button = QPushButton(toolbar)
        self.clear_selection_button.clicked.connect(self._on_clear_selection_clicked)
        toolbar_layout.addWidget(self.clear_selection_button)

        toolbar_layout.addStretch(1)

        self.local_notice_label = QLabel(toolbar)
        self.local_notice_label.setObjectName("mutedLabel")
        toolbar_layout.addWidget(self.local_notice_label)

        toolbar_layout.addStretch(1)

        self.toolbar_locale_combo = QComboBox(toolbar)
        for loc in SUPPORTED_LOCALES:
            self.toolbar_locale_combo.addItem(loc, loc)
        self.toolbar_locale_combo.currentIndexChanged.connect(self._on_toolbar_locale_changed)
        toolbar_layout.addWidget(self.toolbar_locale_combo)

        self.convert_button = QPushButton(toolbar)
        self.convert_button.setObjectName("primaryButton")
        self.convert_button.clicked.connect(self._on_convert_selected_clicked)
        toolbar_layout.addWidget(self.convert_button)

        main_layout.addWidget(toolbar)

        # Resumable job banner
        self.resumable_banner = QFrame(central)
        self.resumable_banner.setObjectName("resumableBanner")
        banner_layout = QHBoxLayout(self.resumable_banner)
        banner_layout.setContentsMargins(14, 8, 14, 8)
        banner_layout.setSpacing(12)

        self.resumable_label = QLabel(self.resumable_banner)
        banner_layout.addWidget(self.resumable_label, stretch=1)

        self.resume_banner_button = QPushButton(self.resumable_banner)
        self.resume_banner_button.setObjectName("resumeButton")
        self.resume_banner_button.clicked.connect(self.resume_latest_job)
        banner_layout.addWidget(self.resume_banner_button)

        self.resumable_banner.setVisible(False)
        main_layout.addWidget(self.resumable_banner)

        # Main horizontal splitter
        splitter = QSplitter(Qt.Orientation.Horizontal, central)
        splitter.setChildrenCollapsible(False)

        left_pane = QWidget(splitter)
        left_layout = QVBoxLayout(left_pane)
        left_layout.setContentsMargins(0, 0, 8, 0)
        left_layout.setSpacing(10)

        self.grid_stack = QStackedWidget(left_pane)
        self.thumbnail_grid = ThumbnailGridWidget(self.grid_stack)
        self.thumbnail_grid.itemSelectionChanged.connect(self._update_convert_button_state)
        self.thumbnail_grid.files_dropped.connect(self._on_grid_files_dropped)

        self.empty_folder_label = EmptyStateDropLabel(self.grid_stack)
        self.empty_folder_label.setObjectName("emptyStateLabel")
        self.empty_folder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_folder_label.setWordWrap(True)
        self.empty_folder_label.files_dropped.connect(self._on_grid_files_dropped)

        self.grid_stack.addWidget(self.empty_folder_label)
        self.grid_stack.addWidget(self.thumbnail_grid)
        self.grid_stack.setCurrentWidget(self.empty_folder_label)
        left_layout.addWidget(self.grid_stack, stretch=1)

        self.destination_zone = DestinationDropZone(self._controller.translator, left_pane)
        self.destination_zone.set_destination(self._controller.destination_dir)
        self.destination_zone.destination_changed.connect(self._on_destination_changed)
        self.destination_zone.images_dropped.connect(self._on_destination_images_dropped)
        left_layout.addWidget(self.destination_zone)

        scroll_area = QScrollArea(splitter)
        scroll_area.setWidgetResizable(True)
        scroll_area.setMinimumWidth(310)
        scroll_area.setMaximumWidth(400)

        self.config_panel = ConfigPanel(
            self._controller.config,
            self._controller.translator,
            scroll_area,
        )
        self.config_panel.config_changed.connect(self._on_config_changed)
        self.config_panel.preset_requested.connect(self._on_preset_requested)
        scroll_area.setWidget(self.config_panel)

        splitter.addWidget(left_pane)
        splitter.addWidget(scroll_area)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        main_layout.addWidget(splitter, stretch=1)

        # Bottom activity bar
        self.activity_bar = ActivityProgressBar(self._controller.translator, central)
        self.activity_bar.pause_requested.connect(self._on_pause_requested)
        self.activity_bar.resume_requested.connect(self.resume_latest_job)
        self.activity_bar.cancel_requested.connect(self._on_cancel_requested)
        main_layout.addWidget(self.activity_bar)

        # Keyboard shortcut: Ctrl+A scoped to the thumbnail grid
        self._select_all_shortcut = QShortcut(
            QKeySequence.StandardKey.SelectAll,
            self.thumbnail_grid,
        )
        self._select_all_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._select_all_shortcut.activated.connect(self._on_select_all_clicked)

        # Connect worker bridge signals
        self._bridge.event_received.connect(self._on_progress_event)
        self._bridge.scan_finished.connect(self._on_scan_finished)
        self._bridge.thumbnails_finished.connect(self._on_thumbnails_finished)
        self._bridge.job_finished.connect(self._on_job_finished)
        self._bridge.error_occurred.connect(self._on_error_occurred)

        self._controller.event_bus.subscribe(self._forward_event)

        self.retranslate_ui()
        self.refresh_resumable_banner()

    @property
    def controller(self) -> DesktopController:
        """Return the underlying Qt-free desktop controller."""
        return self._controller

    @property
    def is_converting(self) -> bool:
        """Return True while a background conversion job thread is running."""
        return self._active_job_thread is not None and self._active_job_thread.is_alive()

    @property
    def is_scanning(self) -> bool:
        """Return True while a background folder scan/thumbnail thread is running."""
        return self._active_scan_thread is not None and self._active_scan_thread.is_alive()

    def _forward_event(self, event: ProgressEvent) -> None:
        if self._closing:
            return
        with contextlib.suppress(RuntimeError):
            self._bridge.event_received.emit(event)

    def _update_convert_button_state(self) -> None:
        count = len(self.thumbnail_grid.selected_sources())
        self.convert_button.setText(self._controller.t("desktop.convert_selected", count=count))
        self.convert_button.setEnabled(count > 0 and not self.is_converting)

    def retranslate_ui(self) -> None:
        """Retranslate every visible string across the window."""
        tr = self._controller.translator
        self.setWindowTitle(tr.t("app.name"))
        self.open_folder_button.setText(tr.t("desktop.open_folder"))
        self.select_all_button.setText(tr.t("desktop.select_all"))
        self.clear_selection_button.setText(tr.t("desktop.clear_selection"))
        self.local_notice_label.setText(tr.t("app.local_only_notice"))
        self.empty_folder_label.setText(tr.t("desktop.empty_folder"))

        self._syncing_toolbar_locale = True
        try:
            canonical = normalize_locale(self._controller.config.locale)
            idx = self.toolbar_locale_combo.findData(canonical)
            if idx >= 0:
                self.toolbar_locale_combo.setCurrentIndex(idx)
            self.toolbar_locale_combo.setToolTip(tr.t("config.locale"))
        finally:
            self._syncing_toolbar_locale = False

        self.destination_zone.retranslate(tr)
        self.config_panel.retranslate(tr)
        self.activity_bar.retranslate(tr)
        self._update_convert_button_state()
        self.refresh_resumable_banner()

    def refresh_resumable_banner(self) -> None:
        """Show or hide the resumable-job banner based on persisted journal state."""
        resumable = self._controller.resumable_jobs()
        converting = self.is_converting
        self.activity_bar.set_controls_state(converting=converting, can_resume=bool(resumable))

        if not resumable:
            self.resumable_banner.setVisible(False)
            return

        job = resumable[0]
        status_key = f"status.{job.status.value}"
        self.resumable_label.setText(self._controller.t(status_key))
        self.resume_banner_button.setText(
            self._controller.t(
                "desktop.resume_job",
                pending=job.pending_count,
                total=job.total_count,
            )
        )
        self.resume_banner_button.setEnabled(not converting)
        self.resumable_banner.setVisible(True)

    def open_folder(self, folder: Path) -> None:
        """Scan ``folder`` in the background and load thumbnails into the grid."""
        if not folder.is_dir():
            return
        self._controller.current_folder = folder
        self._scan_generation += 1
        generation = self._scan_generation

        def _worker() -> None:
            try:
                items = scan_folder(
                    folder,
                    recursive=False,
                    event_bus=self._controller.event_bus,
                )
                if not self._closing and generation == self._scan_generation:
                    self._bridge.scan_finished.emit(generation, items, False)
                if items and not self._closing and generation == self._scan_generation:
                    thumbs = self._controller.load_thumbnails([info.path for info in items])
                    if not self._closing and generation == self._scan_generation:
                        self._bridge.thumbnails_finished.emit(generation, thumbs)
            except Exception as exc:
                if not self._closing:
                    self._bridge.error_occurred.emit(
                        str(exc) or self._controller.t("error.io_error")
                    )

        thread = threading.Thread(target=_worker, name="format-photo-scan", daemon=True)
        self._active_scan_thread = thread
        thread.start()

    def _start_job_thread(self, job: JobRecord, *, resume: bool) -> None:
        self._pause_event.clear()
        self._cancel_event.clear()
        self.activity_bar.set_controls_state(converting=True, can_resume=False)
        self.convert_button.setEnabled(False)
        self.resume_banner_button.setEnabled(False)

        def _worker() -> None:
            try:
                if resume:
                    result = self._controller.queue_manager.resume_job(
                        job.job_id,
                        use_processes=self._controller.use_processes,
                        pause_event=self._pause_event,
                        cancel_event=self._cancel_event,
                    )
                else:
                    result = self._controller.queue_manager.run_job(
                        job.job_id,
                        use_processes=self._controller.use_processes,
                        pause_event=self._pause_event,
                        cancel_event=self._cancel_event,
                    )
                if not self._closing:
                    self._bridge.job_finished.emit(result)
            except Exception as exc:
                if not self._closing:
                    self._bridge.error_occurred.emit(
                        str(exc) or self._controller.t("error.unknown_error")
                    )

        thread = threading.Thread(target=_worker, name="format-photo-job", daemon=True)
        self._active_job_thread = thread
        thread.start()

    def convert_paths(self, paths: Sequence[Path]) -> JobRecord | None:
        """Create and start a PNG conversion job for ``paths``."""
        if self.is_converting:
            return None
        expanded = self._controller.expand_dropped_paths(paths)
        if not expanded:
            return None

        if self._controller.destination_dir is None:
            chosen = QFileDialog.getExistingDirectory(
                self,
                self._controller.t("desktop.destination_folder"),
            )
            if not chosen:
                return None
            dest = Path(chosen)
            self._controller.set_destination_dir(dest)
            self.destination_zone.set_destination(dest)

        job = self._controller.create_conversion_job(expanded)
        self._start_job_thread(job, resume=False)
        return job

    def resume_latest_job(self) -> JobRecord | None:
        """Resume the newest resumable conversion job from the journal."""
        if self.is_converting:
            return None
        resumable = self._controller.resumable_jobs()
        if not resumable:
            self.refresh_resumable_banner()
            return None
        job = resumable[0]
        self._start_job_thread(job, resume=True)
        return job

    def _on_open_folder_clicked(self) -> None:
        start_dir = (
            str(self._controller.current_folder)
            if self._controller.current_folder is not None
            else ""
        )
        chosen = QFileDialog.getExistingDirectory(
            self,
            self._controller.t("desktop.open_folder"),
            start_dir,
        )
        if chosen:
            self.open_folder(Path(chosen))

    def _on_select_all_clicked(self) -> None:
        self.thumbnail_grid.select_all_items()

    def _on_clear_selection_clicked(self) -> None:
        self.thumbnail_grid.clear_selection_items()

    def _on_convert_selected_clicked(self) -> None:
        selected = self.thumbnail_grid.selected_sources()
        if selected:
            self.convert_paths(selected)

    def _on_grid_files_dropped(self, raw_paths: list[object]) -> None:
        paths = [p for p in raw_paths if isinstance(p, Path)]
        if not paths:
            return
        if len(paths) == 1 and paths[0].is_dir() and not self._controller.items:
            self.open_folder(paths[0])
            return
        self._scan_generation += 1
        generation = self._scan_generation
        existing_keys = {
            str(existing.path.resolve()).lower() for existing in self._controller.items
        }

        def _worker() -> None:
            try:
                expanded = self._controller.expand_dropped_paths(paths)
                items: list[SourceImageInfo] = []
                for path in expanded:
                    try:
                        stat = path.stat()
                    except OSError:
                        continue
                    items.append(
                        SourceImageInfo(
                            path=path,
                            size_bytes=stat.st_size,
                            mtime_ns=stat.st_mtime_ns,
                            extension=path.suffix,
                            category=classify_extension(path),
                        )
                    )
                if not self._closing and generation == self._scan_generation:
                    self._bridge.scan_finished.emit(generation, items, True)
                if items and not self._closing and generation == self._scan_generation:
                    new_paths = [
                        info.path
                        for info in items
                        if str(info.path.resolve()).lower() not in existing_keys
                    ]
                    if new_paths:
                        thumbs = self._controller.load_thumbnails(new_paths)
                        if not self._closing and generation == self._scan_generation:
                            self._bridge.thumbnails_finished.emit(generation, thumbs)
            except Exception as exc:
                if not self._closing:
                    self._bridge.error_occurred.emit(
                        str(exc) or self._controller.t("error.io_error")
                    )

        thread = threading.Thread(target=_worker, name="format-photo-drop-scan", daemon=True)
        self._active_scan_thread = thread
        thread.start()

    def _on_destination_changed(self, value: object) -> None:
        if isinstance(value, Path):
            self._controller.set_destination_dir(value)

    def _on_destination_images_dropped(self, raw_paths: list[object]) -> None:
        paths = [p for p in raw_paths if isinstance(p, Path)]
        if paths:
            self.convert_paths(paths)

    def _on_config_changed(self, value: object) -> None:
        if not isinstance(value, ImageConfig):
            return
        prev_locale = self._controller.config.locale
        saved = self._controller.update_config(value)
        self.destination_zone.set_destination(self._controller.destination_dir)
        if saved.locale != prev_locale:
            self.retranslate_ui()

    def _on_preset_requested(self, preset_name: str) -> None:
        saved = self._controller.apply_preset(preset_name)
        self.config_panel.sync_from_config(saved)
        self.destination_zone.set_destination(self._controller.destination_dir)

    def _on_toolbar_locale_changed(self, index: int) -> None:
        if self._syncing_toolbar_locale or index < 0:
            return
        locale = self.toolbar_locale_combo.itemData(index)
        if not isinstance(locale, str) or not locale:
            return
        saved = self._controller.set_locale(locale)
        self.config_panel.sync_from_config(saved)
        self.retranslate_ui()

    def _on_pause_requested(self) -> None:
        self._pause_event.set()

    def _on_cancel_requested(self) -> None:
        self._cancel_event.set()

    def _on_progress_event(self, payload: object) -> None:
        if not isinstance(payload, ProgressEvent):
            return
        if payload.kind is EventKind.THUMBNAIL_READY and payload.path is not None:
            raw_thumb = payload.detail.get("thumbnail_path")
            if isinstance(raw_thumb, str) and raw_thumb:
                self.thumbnail_grid.set_thumbnail(payload.path, Path(raw_thumb))
        self.activity_bar.update_from_event(payload, self._controller.translator)
        if payload.kind is EventKind.JOB_PAUSED:
            self.refresh_resumable_banner()

    def _on_scan_finished(self, generation: int, raw_items: list[object], append: bool) -> None:
        if generation != self._scan_generation:
            return
        items = [item for item in raw_items if isinstance(item, SourceImageInfo)]
        if append:
            existing_keys = {
                str(existing.path.resolve()).lower() for existing in self._controller.items
            }
            new_items = [
                info for info in items if str(info.path.resolve()).lower() not in existing_keys
            ]
            if new_items:
                self._controller.items.extend(new_items)
                self.thumbnail_grid.append_images(new_items)
        else:
            self._controller.items = list(items)
            self.thumbnail_grid.set_images(items)
        if self._controller.items:
            self.grid_stack.setCurrentWidget(self.thumbnail_grid)
        else:
            self.grid_stack.setCurrentWidget(self.empty_folder_label)
        self._update_convert_button_state()

    def _on_thumbnails_finished(self, generation: int, raw_results: list[object]) -> None:
        if generation != self._scan_generation:
            return
        for obj in raw_results:
            if isinstance(obj, ThumbnailResult) and obj.thumbnail_path is not None:
                self.thumbnail_grid.set_thumbnail(obj.source, obj.thumbnail_path)

    def _on_job_finished(self, payload: object) -> None:
        if isinstance(payload, JobRecord):
            status_key = f"status.{payload.status.value}"
            self.activity_bar.set_status(status_key)
            if payload.status is JobStatus.COMPLETED:
                maximum = max(1, payload.total_count)
                self.activity_bar.progress_bar.setRange(0, maximum)
                self.activity_bar.progress_bar.setValue(maximum)
            elif payload.status is JobStatus.COMPLETED_WITH_ERRORS:
                failed_items = [item for item in payload.items if item.status is ItemStatus.FAILED]
                for item in failed_items:
                    reason = item.error_message or item.error_code or ""
                    self.thumbnail_grid.mark_item_error(item.source, reason)
                done_count = sum(1 for item in payload.items if item.status is ItemStatus.DONE)
                skipped_count = sum(
                    1 for item in payload.items if item.status is ItemStatus.SKIPPED
                )
                summary = self._controller.t(
                    "cli.convert_summary",
                    done=done_count,
                    failed=len(failed_items),
                    skipped=skipped_count,
                )
                if failed_items:
                    first = failed_items[0]
                    reason = first.error_message or first.error_code or ""
                    summary = f"{summary} — {first.source.name}: {reason}"
                self.activity_bar.detail_label.setText(summary)
        self._active_job_thread = None
        self._update_convert_button_state()
        self.refresh_resumable_banner()

    def _on_error_occurred(self, message: str) -> None:
        self.activity_bar.set_status("status.failed")
        self.activity_bar.detail_label.setText(message)
        self._active_job_thread = None
        self._update_convert_button_state()
        self.refresh_resumable_banner()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._closing = True
        self._controller.event_bus.unsubscribe(self._forward_event)
        job_thread = self._active_job_thread
        if job_thread is not None and job_thread.is_alive():
            self._pause_event.set()
            job_thread.join(timeout=5.0)
        super().closeEvent(event)
