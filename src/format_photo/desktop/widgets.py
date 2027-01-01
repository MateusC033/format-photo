"""Reusable PySide6 widgets for the FormatPhoto desktop panel."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from PySide6.QtCore import QMimeData, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDrag,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QIcon,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from format_photo.config.models import (
    PRESET_NAMES,
    CollisionPolicy,
    ColorSpace,
    ImageConfig,
    MetadataPolicy,
    ResizeConfig,
)
from format_photo.core.contracts import SourceImageInfo, is_supported_image
from format_photo.i18n.contracts import SUPPORTED_LOCALES
from format_photo.i18n.translator import Translator, normalize_locale
from format_photo.queue.contracts import EventKind, ProgressEvent

_DEFAULT_RESIZE_WIDTH = 3840
_THUMB_ICON_SIZE = 144
_GRID_CELL_WIDTH = 168
_GRID_CELL_HEIGHT = 184


def _path_key(path: Path) -> str:
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        resolved = path
    return os.path.normcase(str(resolved))


def _placeholder_icon(size: int = _THUMB_ICON_SIZE) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor("#1e293b"))
    return QIcon(pixmap)


def _extract_local_paths(mime_data: QMimeData | None) -> list[Path]:
    if mime_data is None or not mime_data.hasUrls():
        return []
    return [Path(url.toLocalFile()) for url in mime_data.urls() if url.isLocalFile()]


def open_folder_in_os(path: Path) -> None:
    """Open ``path`` in the platform file manager."""
    target = str(path.resolve())
    startfile = getattr(os, "startfile", None)
    if sys.platform == "win32" and startfile is not None:
        startfile(target)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


class EmptyStateDropLabel(QLabel):
    """Empty-state placeholder label that accepts dropped image files or folders."""

    files_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if _extract_local_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if _extract_local_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = _extract_local_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        self.files_dropped.emit(paths)
        event.acceptProposedAction()


class ThumbnailGridWidget(QListWidget):
    """Explorer-style thumbnail grid supporting multi-selection and drag & drop."""

    files_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._item_map: dict[str, QListWidgetItem] = {}
        self._placeholder = _placeholder_icon()

        self.setObjectName("thumbnailGrid")
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Static)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setIconSize(QSize(_THUMB_ICON_SIZE, _THUMB_ICON_SIZE))
        self.setGridSize(QSize(_GRID_CELL_WIDTH, _GRID_CELL_HEIGHT))
        self.setSpacing(10)
        self.setWordWrap(True)
        self.setUniformItemSizes(True)
        self.setWrapping(True)

        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)

    def set_images(self, images: Sequence[SourceImageInfo]) -> None:
        """Replace grid contents with ``images``."""
        self.clear()
        self._item_map.clear()
        self.append_images(images)

    def append_images(self, images: Sequence[SourceImageInfo]) -> list[SourceImageInfo]:
        """Append images not already present, preserving existing items and selection."""
        added: list[SourceImageInfo] = []
        for info in images:
            key = _path_key(info.path)
            if key in self._item_map:
                continue
            item = QListWidgetItem(self._placeholder, info.path.name)
            item.setToolTip(str(info.path))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            item.setData(Qt.ItemDataRole.UserRole, str(info.path))
            self.addItem(item)
            self._item_map[key] = item
            added.append(info)
        return added

    def mark_item_error(self, source: Path, message: str) -> None:
        """Append error details to the tooltip of ``source``."""
        item = self._item_map.get(_path_key(source))
        if item is None:
            return
        clean_message = message.strip()
        if clean_message:
            item.setToolTip(f"{source}\n{clean_message}")

    def set_thumbnail(self, source: Path, thumb_path: Path) -> None:
        """Update the displayed icon for ``source`` from ``thumb_path``."""
        item = self._item_map.get(_path_key(source))
        if item is None:
            return
        pixmap = QPixmap(str(thumb_path))
        if not pixmap.isNull():
            item.setIcon(QIcon(pixmap))

    def selected_sources(self) -> list[Path]:
        """Return the ordered list of selected image paths."""
        paths: list[Path] = []
        for item in self.selectedItems():
            raw = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(raw, str) and raw:
                paths.append(Path(raw))
        return paths

    def select_all_items(self) -> None:
        """Select every thumbnail in the grid."""
        self.selectAll()

    def clear_selection_items(self) -> None:
        """Clear the current grid selection."""
        self.clearSelection()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.source() is self:
            event.ignore()
            return
        if _extract_local_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.source() is self:
            event.ignore()
            return
        if _extract_local_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if event.source() is self:
            event.ignore()
            return
        paths = _extract_local_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        self.files_dropped.emit(paths)
        event.acceptProposedAction()

    def startDrag(self, _supported_actions: Qt.DropAction) -> None:
        selected = self.selected_sources()
        if not selected:
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path)) for path in selected])
        drag = QDrag(self)
        drag.setMimeData(mime)
        current_items = self.selectedItems()
        if current_items:
            icon = current_items[0].icon()
            pixmap = icon.pixmap(QSize(72, 72))
            if not pixmap.isNull():
                drag.setPixmap(pixmap)
        drag.exec(Qt.DropAction.CopyAction)


class DestinationDropZone(QFrame):
    """Drop target that accepts either a destination folder or dragged images."""

    destination_changed = Signal(object)
    images_dropped = Signal(list)

    def __init__(self, translator: Translator, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._translator = translator
        self._destination: Path | None = None

        self.setObjectName("destinationDropZone")
        self.setAcceptDrops(True)
        self.setProperty("dragActive", False)

        root = QHBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)

        self.title_label = QLabel(self)
        self.title_label.setObjectName("sectionTitle")
        self.path_label = QLabel(self)
        self.path_label.setObjectName("mutedLabel")
        self.path_label.setWordWrap(True)

        text_col.addWidget(self.title_label)
        text_col.addWidget(self.path_label)
        root.addLayout(text_col, stretch=1)

        self.browse_button = QPushButton(self)
        self.browse_button.clicked.connect(self._on_browse_clicked)
        root.addWidget(self.browse_button)

        self.open_output_button = QPushButton(self)
        self.open_output_button.clicked.connect(self._on_open_output_clicked)
        root.addWidget(self.open_output_button)

        self.retranslate(translator)
        self._update_path_display()

    @property
    def destination(self) -> Path | None:
        """Return the currently assigned destination directory."""
        return self._destination

    def set_destination(self, path: Path | None) -> None:
        """Display ``path`` as the active destination folder."""
        self._destination = path
        self._update_path_display()

    def _update_path_display(self) -> None:
        if self._destination is None:
            self.path_label.setText(self._translator.t("desktop.drag_drop_hint"))
            self.open_output_button.setEnabled(False)
        else:
            self.path_label.setText(str(self._destination))
            self.open_output_button.setEnabled(True)

    def _set_drag_active(self, active: bool) -> None:
        if bool(self.property("dragActive")) == active:
            return
        self.setProperty("dragActive", active)
        style = self.style()
        style.unpolish(self)
        style.polish(self)

    def _on_browse_clicked(self) -> None:
        start_dir = str(self._destination) if self._destination is not None else ""
        chosen = QFileDialog.getExistingDirectory(
            self,
            self._translator.t("desktop.destination_folder"),
            start_dir,
        )
        if not chosen:
            return
        dest = Path(chosen)
        self.set_destination(dest)
        self.destination_changed.emit(dest)

    def _on_open_output_clicked(self) -> None:
        if self._destination is not None and self._destination.is_dir():
            open_folder_in_os(self._destination)

    def retranslate(self, translator: Translator) -> None:
        """Update all localized labels and buttons."""
        self._translator = translator
        self.title_label.setText(translator.t("desktop.destination_folder"))
        self.browse_button.setText(translator.t("desktop.open_folder"))
        self.open_output_button.setText(translator.t("desktop.open_output_folder"))
        self._update_path_display()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if _extract_local_paths(event.mimeData()):
            self._set_drag_active(True)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if _extract_local_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, _event: object) -> None:
        self._set_drag_active(False)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drag_active(False)
        paths = _extract_local_paths(event.mimeData())
        if not paths:
            event.ignore()
            return

        dirs = [path for path in paths if path.is_dir()]
        if dirs:
            dest = dirs[0]
            self.set_destination(dest)
            self.destination_changed.emit(dest)
            event.acceptProposedAction()
            return

        images = [path for path in paths if path.is_file() and is_supported_image(path)]
        if images:
            self.images_dropped.emit(images)
            event.acceptProposedAction()
            return

        event.ignore()


def _detect_matching_preset(config: ImageConfig) -> str | None:
    from format_photo.config.models import PRESETS

    for name in PRESET_NAMES:
        preset = PRESETS[name]
        if (
            config.compress_level == preset.compress_level
            and config.optimize_png == preset.optimize_png
            and config.metadata_policy == preset.metadata_policy
            and config.color_space == preset.color_space
            and config.collision_policy == preset.collision_policy
            and config.resize == preset.resize
        ):
            return name
    return None


class ConfigPanel(QWidget):
    """Side panel mirroring and editing the shared ``ImageConfig``."""

    config_changed = Signal(object)
    preset_requested = Signal(str)

    def __init__(
        self,
        config: ImageConfig,
        translator: Translator,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._translator = translator
        self._base_config = ImageConfig.model_validate(config.model_dump())
        self._syncing = False

        self.setObjectName("configPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        self.preset_combo = QComboBox(self)
        for name in PRESET_NAMES:
            self.preset_combo.addItem("", name)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        layout.addWidget(self.preset_combo)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        compress_row = QHBoxLayout()
        compress_row.setSpacing(8)
        self.compress_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.compress_slider.setRange(0, 9)
        self.compress_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.compress_slider.setTickInterval(1)
        self.compress_value_label = QLabel("6", self)
        self.compress_value_label.setMinimumWidth(18)
        self.compress_value_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.compress_slider.valueChanged.connect(self._on_compress_changed)
        compress_row.addWidget(self.compress_slider, stretch=1)
        compress_row.addWidget(self.compress_value_label)
        self.compress_label = QLabel(self)
        form.addRow(self.compress_label, compress_row)

        self.optimize_checkbox = QCheckBox(self)
        self.optimize_checkbox.toggled.connect(self._emit_config_changed)
        form.addRow("", self.optimize_checkbox)

        self.metadata_combo = QComboBox(self)
        for policy in (
            MetadataPolicy.KEEP,
            MetadataPolicy.STRIP_GPS,
            MetadataPolicy.STRIP_ALL,
        ):
            self.metadata_combo.addItem("", policy.value)
        self.metadata_combo.currentIndexChanged.connect(self._emit_config_changed)
        self.metadata_label = QLabel(self)
        form.addRow(self.metadata_label, self.metadata_combo)

        self.color_space_combo = QComboBox(self)
        for color_space in (ColorSpace.SRGB, ColorSpace.PRESERVE):
            self.color_space_combo.addItem("", color_space.value)
        self.color_space_combo.currentIndexChanged.connect(self._emit_config_changed)
        self.color_space_label = QLabel(self)
        form.addRow(self.color_space_label, self.color_space_combo)

        self.collision_combo = QComboBox(self)
        for collision in (
            CollisionPolicy.RENAME,
            CollisionPolicy.SKIP,
            CollisionPolicy.OVERWRITE,
        ):
            self.collision_combo.addItem("", collision.value)
        self.collision_combo.currentIndexChanged.connect(self._emit_config_changed)
        self.collision_label = QLabel(self)
        form.addRow(self.collision_label, self.collision_combo)

        self.workers_combo = QComboBox(self)
        self._max_worker_choice = min(64, max(8, os.cpu_count() or 4))
        self.workers_combo.addItem("", None)
        for count in range(1, self._max_worker_choice + 1):
            self.workers_combo.addItem(str(count), count)
        self.workers_combo.currentIndexChanged.connect(self._emit_config_changed)
        self.workers_label = QLabel(self)
        form.addRow(self.workers_label, self.workers_combo)

        self.locale_combo = QComboBox(self)
        for loc in SUPPORTED_LOCALES:
            self.locale_combo.addItem(loc, loc)
        self.locale_combo.currentIndexChanged.connect(self._emit_config_changed)
        self.locale_label = QLabel(self)
        form.addRow(self.locale_label, self.locale_combo)

        layout.addLayout(form)

        resize_box = QFrame(self)
        resize_box.setObjectName("subCard")
        resize_layout = QVBoxLayout(resize_box)
        resize_layout.setContentsMargins(10, 10, 10, 10)
        resize_layout.setSpacing(8)

        self.resize_enabled_checkbox = QCheckBox(resize_box)
        self.resize_enabled_checkbox.toggled.connect(self._on_resize_toggled)
        resize_layout.addWidget(self.resize_enabled_checkbox)

        dims_row = QHBoxLayout()
        dims_row.setSpacing(8)
        self.resize_width_spin = QSpinBox(resize_box)
        self.resize_width_spin.setRange(0, 65535)
        self.resize_width_spin.setPrefix("W ")
        self.resize_width_spin.setSuffix(" px")
        self.resize_width_spin.valueChanged.connect(self._emit_config_changed)

        self.resize_height_spin = QSpinBox(resize_box)
        self.resize_height_spin.setRange(0, 65535)
        self.resize_height_spin.setPrefix("H ")
        self.resize_height_spin.setSuffix(" px")
        self.resize_height_spin.valueChanged.connect(self._emit_config_changed)

        dims_row.addWidget(self.resize_width_spin)
        dims_row.addWidget(self.resize_height_spin)
        resize_layout.addLayout(dims_row)

        self.resize_aspect_checkbox = QCheckBox("W:H", resize_box)
        self.resize_aspect_checkbox.setChecked(True)
        self.resize_aspect_checkbox.toggled.connect(self._emit_config_changed)
        resize_layout.addWidget(self.resize_aspect_checkbox)

        layout.addWidget(resize_box)

        self.lossless_note_label = QLabel(self)
        self.lossless_note_label.setObjectName("mutedNote")
        self.lossless_note_label.setWordWrap(True)
        layout.addWidget(self.lossless_note_label)

        layout.addStretch(1)

        self.retranslate(translator)
        self.sync_from_config(config)

    def _set_combo_data(self, combo: QComboBox, value: object) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _ensure_worker_choice(self, workers: int | None) -> None:
        if workers is None:
            return
        if self.workers_combo.findData(workers) < 0:
            self.workers_combo.addItem(str(workers), workers)

    def _update_resize_controls_enabled(self) -> None:
        enabled = self.resize_enabled_checkbox.isChecked()
        self.resize_width_spin.setEnabled(enabled)
        self.resize_height_spin.setEnabled(enabled)
        self.resize_aspect_checkbox.setEnabled(enabled)

    def sync_from_config(self, config: ImageConfig) -> None:
        """Populate every widget from ``config`` without emitting feedback signals."""
        self._syncing = True
        try:
            self._base_config = ImageConfig.model_validate(config.model_dump())
            matching_preset = _detect_matching_preset(config)
            if matching_preset is not None:
                self._set_combo_data(self.preset_combo, matching_preset)
            else:
                self.preset_combo.setCurrentIndex(-1)

            self.compress_slider.setValue(config.compress_level)
            self.compress_value_label.setText(str(config.compress_level))
            self.optimize_checkbox.setChecked(config.optimize_png)
            self._set_combo_data(self.metadata_combo, config.metadata_policy.value)
            self._set_combo_data(self.color_space_combo, config.color_space.value)
            self._set_combo_data(self.collision_combo, config.collision_policy.value)

            self._ensure_worker_choice(config.workers)
            self._set_combo_data(self.workers_combo, config.workers)

            canonical_locale = normalize_locale(config.locale)
            self._set_combo_data(self.locale_combo, canonical_locale)

            self.resize_enabled_checkbox.setChecked(config.resize.enabled)
            self.resize_width_spin.setValue(config.resize.max_width or 0)
            self.resize_height_spin.setValue(config.resize.max_height or 0)
            self.resize_aspect_checkbox.setChecked(config.resize.preserve_aspect_ratio)
            self._update_resize_controls_enabled()
        finally:
            self._syncing = False

    def current_config(self) -> ImageConfig:
        """Construct a validated ``ImageConfig`` from current widget values."""
        updated = self._base_config.model_copy(deep=True)
        updated.compress_level = self.compress_slider.value()
        updated.optimize_png = self.optimize_checkbox.isChecked()
        updated.metadata_policy = MetadataPolicy(str(self.metadata_combo.currentData()))
        updated.color_space = ColorSpace(str(self.color_space_combo.currentData()))
        updated.collision_policy = CollisionPolicy(str(self.collision_combo.currentData()))

        workers_data = self.workers_combo.currentData()
        updated.workers = int(workers_data) if isinstance(workers_data, int) else None

        locale_data = self.locale_combo.currentData()
        if isinstance(locale_data, str) and locale_data:
            updated.locale = locale_data

        resize_enabled = self.resize_enabled_checkbox.isChecked()
        max_w = self.resize_width_spin.value() or None
        max_h = self.resize_height_spin.value() or None
        if resize_enabled and max_w is None and max_h is None:
            resize_enabled = False
        updated.resize = ResizeConfig(
            enabled=resize_enabled,
            max_width=max_w,
            max_height=max_h,
            preserve_aspect_ratio=self.resize_aspect_checkbox.isChecked(),
        )
        return ImageConfig.model_validate(updated.model_dump())

    def retranslate(self, translator: Translator) -> None:
        """Retranslate every control label and dropdown entry in place."""
        self._translator = translator
        self._syncing = True
        try:
            for index in range(self.preset_combo.count()):
                name = str(self.preset_combo.itemData(index))
                self.preset_combo.setItemText(index, translator.t(f"config.preset_{name}"))

            self.compress_label.setText(translator.t("config.compress_level"))
            self.optimize_checkbox.setText(translator.t("config.optimize_png"))
            self.metadata_label.setText(translator.t("config.metadata_policy"))
            self.color_space_label.setText(translator.t("config.color_space"))
            self.collision_label.setText(translator.t("config.collision_policy"))
            self.workers_label.setText(translator.t("config.workers"))
            self.locale_label.setText(translator.t("config.locale"))
            self.resize_enabled_checkbox.setText(translator.t("config.resize"))
            self.lossless_note_label.setText(translator.t("desktop.lossless_size_note"))

            auto_text = translator.t("config.workers_auto")
            self.resize_width_spin.setSpecialValueText(auto_text)
            self.resize_height_spin.setSpecialValueText(auto_text)

            metadata_keys = {
                MetadataPolicy.KEEP.value: "config.metadata_keep",
                MetadataPolicy.STRIP_GPS.value: "config.metadata_strip_gps",
                MetadataPolicy.STRIP_ALL.value: "config.metadata_strip_all",
            }
            for index in range(self.metadata_combo.count()):
                key = metadata_keys.get(str(self.metadata_combo.itemData(index)))
                if key:
                    self.metadata_combo.setItemText(index, translator.t(key))

            color_keys = {
                ColorSpace.SRGB.value: "config.color_srgb",
                ColorSpace.PRESERVE.value: "config.color_preserve",
            }
            for index in range(self.color_space_combo.count()):
                key = color_keys.get(str(self.color_space_combo.itemData(index)))
                if key:
                    self.color_space_combo.setItemText(index, translator.t(key))

            collision_keys = {
                CollisionPolicy.RENAME.value: "config.collision_rename",
                CollisionPolicy.SKIP.value: "config.collision_skip",
                CollisionPolicy.OVERWRITE.value: "config.collision_overwrite",
            }
            for index in range(self.collision_combo.count()):
                key = collision_keys.get(str(self.collision_combo.itemData(index)))
                if key:
                    self.collision_combo.setItemText(index, translator.t(key))

            auto_index = self.workers_combo.findData(None)
            if auto_index >= 0:
                self.workers_combo.setItemText(auto_index, auto_text)
        finally:
            self._syncing = False

    def _on_preset_changed(self, index: int) -> None:
        if self._syncing or index < 0:
            return
        name = self.preset_combo.itemData(index)
        if isinstance(name, str) and name:
            self.preset_requested.emit(name)

    def _on_compress_changed(self, value: int) -> None:
        self.compress_value_label.setText(str(value))
        self._emit_config_changed()

    def _on_resize_toggled(self, checked: bool) -> None:
        if not self._syncing and checked:
            has_dim = self.resize_width_spin.value() > 0 or self.resize_height_spin.value() > 0
            if not has_dim:
                self._syncing = True
                try:
                    self.resize_width_spin.setValue(_DEFAULT_RESIZE_WIDTH)
                finally:
                    self._syncing = False
        self._update_resize_controls_enabled()
        self._emit_config_changed()

    def _emit_config_changed(self, *_args: object) -> None:
        if self._syncing:
            return
        cfg = self.current_config()
        self._base_config = ImageConfig.model_validate(cfg.model_dump())
        matching_preset = _detect_matching_preset(cfg)
        self._syncing = True
        try:
            if matching_preset is not None:
                self._set_combo_data(self.preset_combo, matching_preset)
            else:
                self.preset_combo.setCurrentIndex(-1)
        finally:
            self._syncing = False
        self.config_changed.emit(cfg)


class ActivityProgressBar(QWidget):
    """Bottom activity strip showing progress state and pause/resume/cancel controls."""

    pause_requested = Signal()
    resume_requested = Signal()
    cancel_requested = Signal()

    def __init__(self, translator: Translator, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._translator = translator
        self._status_key = "status.idle"
        self._last_detail_key: str | None = None
        self._last_detail_params: dict[str, object] = {}

        self.setObjectName("activityBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        self.status_label = QLabel(self)
        self.status_label.setObjectName("statusBadge")
        self.detail_label = QLabel(self)
        self.detail_label.setObjectName("mutedLabel")
        text_col.addWidget(self.status_label)
        text_col.addWidget(self.detail_label)
        layout.addLayout(text_col, stretch=2)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setMinimumHeight(18)
        layout.addWidget(self.progress_bar, stretch=3)

        self.pause_button = QPushButton("⏸", self)
        self.pause_button.setFixedWidth(36)
        self.pause_button.setEnabled(False)
        self.pause_button.clicked.connect(self.pause_requested.emit)

        self.resume_button = QPushButton("▶", self)
        self.resume_button.setFixedWidth(36)
        self.resume_button.setEnabled(False)
        self.resume_button.clicked.connect(self.resume_requested.emit)

        self.cancel_button = QPushButton("✕", self)
        self.cancel_button.setFixedWidth(36)
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_requested.emit)

        layout.addWidget(self.pause_button)
        layout.addWidget(self.resume_button)
        layout.addWidget(self.cancel_button)

        self.retranslate(translator)

    def set_controls_state(
        self,
        *,
        converting: bool,
        can_resume: bool,
    ) -> None:
        """Enable or disable pause, resume, and cancel controls for the current state."""
        self.pause_button.setEnabled(converting)
        self.cancel_button.setEnabled(converting)
        self.resume_button.setEnabled(not converting and can_resume)

    def set_status(
        self,
        status_key: str,
        *,
        detail_key: str | None = None,
        detail_params: dict[str, object] | None = None,
    ) -> None:
        """Update the status badge and optional localized detail line."""
        self._status_key = status_key
        self._last_detail_key = detail_key
        self._last_detail_params = {} if detail_params is None else dict(detail_params)
        self._apply_labels()

    def _apply_labels(self) -> None:
        self.status_label.setText(self._translator.t(self._status_key))
        if self._last_detail_key is None:
            self.detail_label.setText("")
        else:
            self.detail_label.setText(
                self._translator.t(self._last_detail_key, **self._last_detail_params)
            )
        self.pause_button.setToolTip(self._translator.t("status.paused"))
        self.resume_button.setToolTip(self._translator.t("status.running"))
        self.cancel_button.setToolTip(self._translator.t("status.cancelled"))

    def update_from_event(self, event: ProgressEvent, translator: Translator) -> None:
        """Reflect a ``ProgressEvent`` on the progress bar and status labels."""
        self._translator = translator
        kind = event.kind
        total = max(0, event.total)
        current = max(0, event.current)

        if kind is EventKind.FOLDER_SCAN_STARTED:
            self.progress_bar.setRange(0, 0)
            self.set_status(
                "status.scanning",
                detail_key="events.scan_progress",
                detail_params={"current": current, "total": total},
            )
        elif kind is EventKind.FOLDER_SCAN_PROGRESS:
            if total > 0:
                self.progress_bar.setRange(0, total)
                self.progress_bar.setValue(min(current, total))
            else:
                self.progress_bar.setRange(0, 0)
            self.set_status(
                "status.scanning",
                detail_key="events.scan_progress",
                detail_params={"current": current, "total": total},
            )
        elif kind is EventKind.FOLDER_SCAN_COMPLETED:
            maximum = max(1, total)
            self.progress_bar.setRange(0, maximum)
            self.progress_bar.setValue(maximum if total > 0 else 0)
            self.set_status("status.idle")
        elif kind is EventKind.THUMBNAIL_BATCH_STARTED:
            self.progress_bar.setRange(0, max(1, total))
            self.progress_bar.setValue(0)
            self.set_status(
                "status.loading_thumbnails",
                detail_key="events.thumb_progress",
                detail_params={"current": 0, "total": total},
            )
        elif kind in (EventKind.THUMBNAIL_READY, EventKind.THUMBNAIL_FAILED):
            maximum = max(1, total)
            self.progress_bar.setRange(0, maximum)
            self.progress_bar.setValue(min(current, maximum))
            self.set_status(
                "status.loading_thumbnails",
                detail_key="events.thumb_progress",
                detail_params={"current": current, "total": total},
            )
        elif kind is EventKind.THUMBNAIL_BATCH_COMPLETED:
            maximum = max(1, total)
            self.progress_bar.setRange(0, maximum)
            self.progress_bar.setValue(maximum if total > 0 else 0)
            self.set_status("status.idle")
        elif kind in (EventKind.JOB_CREATED, EventKind.JOB_STARTED):
            maximum = max(1, total)
            self.progress_bar.setRange(0, maximum)
            self.progress_bar.setValue(min(current, maximum))
            self.set_status("status.converting")
        elif kind is EventKind.JOB_RESUMED:
            maximum = max(1, total)
            pending = max(0, total - current)
            self.progress_bar.setRange(0, maximum)
            self.progress_bar.setValue(min(current, maximum))
            self.set_status(
                "status.converting",
                detail_key="events.job_resumed",
                detail_params={"pending": pending, "total": total},
            )
        elif kind in (EventKind.ITEM_STARTED, EventKind.ITEM_COMPLETED, EventKind.ITEM_FAILED):
            maximum = max(1, total)
            self.progress_bar.setRange(0, maximum)
            self.progress_bar.setValue(min(current, maximum))
            filename = event.path.name if event.path is not None else ""
            self.set_status(
                "status.converting",
                detail_key="events.job_progress",
                detail_params={"current": current, "total": total, "filename": filename},
            )
        elif kind is EventKind.JOB_PAUSED:
            maximum = max(1, total)
            self.progress_bar.setRange(0, maximum)
            self.progress_bar.setValue(min(current, maximum))
            self.set_status("status.paused")
        elif kind is EventKind.JOB_COMPLETED:
            maximum = max(1, total)
            self.progress_bar.setRange(0, maximum)
            self.progress_bar.setValue(maximum)
            self.set_status("status.completed")

    def retranslate(self, translator: Translator) -> None:
        """Retranslate status and detail text without resetting progress."""
        self._translator = translator
        self._apply_labels()


def widget_data_as_path(value: object) -> Path | None:
    """Safely convert a Qt signal payload to a ``Path``."""
    if isinstance(value, Path):
        return value
    return None


def widget_data_as_paths(value: object) -> list[Path]:
    """Safely convert a Qt signal payload to a list of ``Path`` objects."""
    if isinstance(value, list):
        return [item for item in cast(list[object], value) if isinstance(item, Path)]
    return []
