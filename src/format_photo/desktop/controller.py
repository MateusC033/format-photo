"""Qt-free controller coordinating FormatPhoto desktop workflows."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from format_photo.config.models import ImageConfig, get_preset
from format_photo.config.store import load_config, save_config
from format_photo.core.contracts import SourceImageInfo, is_supported_image
from format_photo.core.scanner import scan_folder
from format_photo.i18n.translator import Translator, get_translator
from format_photo.queue.contracts import JobRecord, ProgressEventBus
from format_photo.queue.journal import JobJournal
from format_photo.queue.manager import ConversionQueueManager
from format_photo.queue.workers import WorkloadPlan, measure_source_bytes, plan_workload
from format_photo.thumbnails.contracts import ThumbnailResult
from format_photo.thumbnails.service import ThumbnailService


def _path_key(path: Path) -> str:
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        resolved = path
    return os.path.normcase(str(resolved))


class DesktopController:
    """Pure-Python controller bridging desktop UI actions with core services."""

    def __init__(
        self,
        *,
        config_path: Path | None = None,
        jobs_dir: Path | None = None,
        cache_dir: Path | None = None,
        use_processes: bool = True,
    ) -> None:
        self._config_path = config_path
        self.use_processes = use_processes
        self.event_bus = ProgressEventBus()
        self.journal = JobJournal(jobs_dir)
        self.thumbnail_service = ThumbnailService(cache_dir)
        self.queue_manager = ConversionQueueManager(
            journal=self.journal,
            thumbnail_service=self.thumbnail_service,
            event_bus=self.event_bus,
        )
        self.config: ImageConfig = load_config(config_path)
        self.translator: Translator = get_translator(self.config.locale)
        self.items: list[SourceImageInfo] = []
        self.destination_dir: Path | None = self.config.output_dir
        self.current_folder: Path | None = None

    @property
    def config_path(self) -> Path | None:
        """Return the configured override path for config.json, if any."""
        return self._config_path

    def update_config(self, config: ImageConfig) -> ImageConfig:
        """Validate and atomically persist ``config``, syncing translator and destination."""
        validated = ImageConfig.model_validate(config.model_dump())
        prev_locale = self.config.locale
        prev_output_dir = self.config.output_dir

        save_config(validated, self._config_path)
        self.config = validated
        if validated.locale != prev_locale:
            self.translator = get_translator(validated.locale)
        if validated.output_dir != prev_output_dir:
            self.destination_dir = validated.output_dir
        return validated

    def set_locale(self, locale: str) -> ImageConfig:
        """Update the UI/config locale and persist the updated configuration."""
        updated = self.config.model_copy(deep=True)
        updated.locale = locale
        return self.update_config(updated)

    def apply_preset(self, preset_name: str) -> ImageConfig:
        """Apply a named preset while preserving the active locale and output directory."""
        preset_config = get_preset(preset_name)
        preset_config.locale = self.config.locale
        preset_config.output_dir = self.config.output_dir
        return self.update_config(preset_config)

    def set_destination_dir(self, path: Path) -> ImageConfig:
        """Set the destination directory and persist it as ``output_dir``."""
        updated = self.config.model_copy(deep=True)
        updated.output_dir = path
        saved = self.update_config(updated)
        self.destination_dir = saved.output_dir
        return saved

    def scan_and_store(self, folder: Path, *, recursive: bool = False) -> list[SourceImageInfo]:
        """Scan ``folder`` for supported images and store the discovered items."""
        self.current_folder = folder
        discovered = scan_folder(folder, recursive=recursive, event_bus=self.event_bus)
        self.items = list(discovered)
        return list(self.items)

    def expand_dropped_paths(
        self,
        paths: Sequence[Path],
        *,
        recursive: bool = False,
    ) -> list[Path]:
        """Expand dropped files and directories into deduplicated supported image paths."""
        seen: set[str] = set()
        expanded: list[Path] = []

        def _append_unique(candidate: Path) -> None:
            key = _path_key(candidate)
            if key in seen:
                return
            seen.add(key)
            expanded.append(candidate)

        for entry in paths:
            try:
                if entry.is_dir():
                    for info in scan_folder(entry, recursive=recursive):
                        _append_unique(info.path)
                elif entry.is_file() and is_supported_image(entry):
                    _append_unique(entry)
            except OSError:
                continue

        return expanded

    def load_thumbnails(self, sources: Sequence[Path]) -> list[ThumbnailResult]:
        """Load or generate thumbnails on the dedicated thumbnail lane."""
        return self.queue_manager.request_thumbnails(
            sources,
            size=self.config.thumbnail_size,
            fmt=self.config.thumbnail_format,
        )

    def preview_workload(self, sources: Sequence[Path]) -> WorkloadPlan:
        """Preview the logical task-marker and active-worker plan for ``sources``."""
        sizes = [measure_source_bytes(path) for path in sources]
        return plan_workload(sizes, requested_workers=self.config.workers)

    def create_conversion_job(
        self,
        sources: Sequence[Path],
        destination_dir: Path | None = None,
    ) -> JobRecord:
        """Create and persist a conversion job targeting ``destination_dir``."""
        resolved_dest = self.destination_dir if destination_dir is None else destination_dir
        if resolved_dest is None:
            raise ValueError("Destination directory must be set before creating a conversion job.")
        return self.queue_manager.create_job(sources, resolved_dest, self.config)

    def resumable_jobs(self) -> list[JobRecord]:
        """Return persisted non-cancelled jobs that still have pending items."""
        return self.queue_manager.list_resumable_jobs()

    def t(self, key: str, **params: object) -> str:
        """Translate ``key`` using the controller's active translator."""
        return self.translator.t(key, **params)
