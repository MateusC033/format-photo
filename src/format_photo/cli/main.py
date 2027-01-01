"""Command-line interface for FormatPhoto."""

from __future__ import annotations

import argparse
import json
import sys
import threading
from collections.abc import Sequence
from pathlib import Path

from format_photo.config.models import (
    PRESET_NAMES,
    CollisionPolicy,
    ColorSpace,
    ImageConfig,
    MetadataPolicy,
    get_preset,
)
from format_photo.config.store import export_json_schema, load_config, save_config
from format_photo.core.scanner import scan_folder
from format_photo.i18n.translator import Translator, get_translator
from format_photo.queue.contracts import (
    EventKind,
    ItemStatus,
    JobRecord,
    JobStatus,
    ProgressEvent,
    ProgressEventBus,
)
from format_photo.queue.journal import JobJournal
from format_photo.queue.manager import ConversionQueueManager


def _get_optional_str(args: argparse.Namespace, name: str) -> str | None:
    value: object = getattr(args, name, None)
    return value if isinstance(value, str) else None


def _get_optional_path(args: argparse.Namespace, name: str) -> Path | None:
    value: object = getattr(args, name, None)
    return value if isinstance(value, Path) else None


def _get_optional_int(args: argparse.Namespace, name: str) -> int | None:
    value: object = getattr(args, name, None)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _get_optional_bool(args: argparse.Namespace, name: str) -> bool | None:
    value: object = getattr(args, name, None)
    return value if isinstance(value, bool) else None


def _resolve_translator(
    explicit_locale: str | None,
    config_path: Path | None,
    loaded_config: ImageConfig | None = None,
) -> Translator:
    if explicit_locale is not None:
        return get_translator(explicit_locale)
    if loaded_config is not None:
        return get_translator(loaded_config.locale)
    return get_translator(load_config(config_path).locale)


def _add_config_override_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--preset",
        choices=PRESET_NAMES,
        default=None,
        metavar="NAME",
        help="Start from a named preset before applying overrides.",
    )
    parser.add_argument(
        "--compress-level",
        type=int,
        default=None,
        metavar="N",
        help="PNG compression level (0-9).",
    )
    parser.add_argument(
        "--optimize-png",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable or disable PNG size optimization.",
    )
    parser.add_argument(
        "--metadata",
        choices=[policy.value for policy in MetadataPolicy],
        default=None,
        help="Metadata handling policy.",
    )
    parser.add_argument(
        "--color-space",
        choices=[space.value for space in ColorSpace],
        default=None,
        help="Output color space policy.",
    )
    parser.add_argument(
        "--collision",
        choices=[policy.value for policy in CollisionPolicy],
        default=None,
        help="Policy for existing destination files.",
    )
    workers_group = parser.add_mutually_exclusive_group()
    workers_group.add_argument(
        "--workers",
        type=int,
        default=None,
        metavar="N",
        help="Number of parallel workers (1-64).",
    )
    workers_group.add_argument(
        "--workers-auto",
        action="store_true",
        default=False,
        help="Automatically choose the number of parallel workers.",
    )


def _apply_config_overrides(
    config: ImageConfig,
    args: argparse.Namespace,
    *,
    include_config_only: bool = False,
) -> ImageConfig:
    compress_level = _get_optional_int(args, "compress_level")
    if compress_level is not None:
        config.compress_level = compress_level

    optimize_png = _get_optional_bool(args, "optimize_png")
    if optimize_png is not None:
        config.optimize_png = optimize_png

    metadata = _get_optional_str(args, "metadata")
    if metadata is not None:
        config.metadata_policy = MetadataPolicy(metadata)

    color_space = _get_optional_str(args, "color_space")
    if color_space is not None:
        config.color_space = ColorSpace(color_space)

    collision = _get_optional_str(args, "collision")
    if collision is not None:
        config.collision_policy = CollisionPolicy(collision)

    if bool(getattr(args, "workers_auto", False)):
        config.workers = None
    else:
        workers = _get_optional_int(args, "workers")
        if workers is not None:
            config.workers = workers

    if include_config_only:
        output_dir = _get_optional_path(args, "output_dir")
        if output_dir is not None:
            config.output_dir = output_dir
        config_locale = _get_optional_str(args, "config_locale")
        if config_locale is not None:
            config.locale = config_locale

    return config


def _build_base_config(args: argparse.Namespace, config_path: Path | None) -> ImageConfig:
    preset = _get_optional_str(args, "preset")
    if preset is not None:
        return get_preset(preset)
    return load_config(config_path)


def _expand_inputs(inputs: Sequence[Path], *, recursive: bool) -> list[Path]:
    sources: list[Path] = []
    for entry in inputs:
        if not entry.exists():
            raise FileNotFoundError(f"Input path not found: {entry}")
        if entry.is_dir():
            sources.extend(info.path for info in scan_folder(entry, recursive=recursive))
        else:
            sources.append(entry)
    return sources


def _make_progress_listener(translator: Translator) -> ProgressEventBus:
    bus = ProgressEventBus()
    lock = threading.Lock()

    def _on_event(event: ProgressEvent) -> None:
        with lock:
            if event.kind == EventKind.ITEM_STARTED:
                filename = event.path.name if event.path is not None else ""
                display_current = (
                    min(event.current + 1, event.total) if event.total > 0 else event.current
                )
                print(
                    translator.t(
                        "events.job_progress",
                        current=display_current,
                        total=event.total,
                        filename=filename,
                    ),
                    flush=True,
                )
            elif event.kind == EventKind.JOB_RESUMED:
                raw_pending = event.detail.get("pending")
                pending = (
                    raw_pending
                    if isinstance(raw_pending, int)
                    else max(event.total - event.current, 0)
                )
                print(
                    translator.t("events.job_resumed", pending=pending, total=event.total),
                    flush=True,
                )

    bus.subscribe(_on_event)
    return bus


def _format_convert_summary(translator: Translator, record: JobRecord) -> str:
    done = sum(1 for item in record.items if item.status == ItemStatus.DONE)
    failed = sum(1 for item in record.items if item.status == ItemStatus.FAILED)
    skipped = sum(1 for item in record.items if item.status == ItemStatus.SKIPPED)
    return translator.t("cli.convert_summary", done=done, failed=failed, skipped=skipped)


def _job_exit_code(status: JobStatus) -> int:
    if status == JobStatus.COMPLETED:
        return 0
    if status == JobStatus.COMPLETED_WITH_ERRORS:
        return 2
    return 1


def _cmd_scan(args: argparse.Namespace) -> int:
    explicit_locale = _get_optional_str(args, "locale")
    config_path = _get_optional_path(args, "config")
    folder: Path = args.folder
    recursive = bool(args.recursive)
    as_json = bool(args.json)

    items = scan_folder(folder, recursive=recursive)
    if as_json:
        print(json.dumps([item.model_dump(mode="json") for item in items], indent=2))
        return 0

    translator = _resolve_translator(explicit_locale, config_path)
    print(translator.t("cli.scan_summary", count=len(items), folder=str(folder)))
    for item in items:
        print(str(item.path))
    return 0


def _cmd_config_show(args: argparse.Namespace) -> int:
    explicit_locale = _get_optional_str(args, "locale")
    config_path = _get_optional_path(args, "config")
    as_json = bool(args.json)

    cfg = load_config(config_path)
    if as_json:
        print(cfg.model_dump_json(indent=2))
        return 0

    translator = _resolve_translator(explicit_locale, config_path, cfg)
    workers_text = translator.t("config.workers_auto") if cfg.workers is None else str(cfg.workers)
    output_dir_text = "-" if cfg.output_dir is None else str(cfg.output_dir)
    metadata_label = translator.t(f"config.metadata_{cfg.metadata_policy.value}")
    color_label = translator.t(f"config.color_{cfg.color_space.value}")
    collision_label = translator.t(f"config.collision_{cfg.collision_policy.value}")

    lines = [
        f"{translator.t('config.compress_level')}: {cfg.compress_level}",
        f"{translator.t('config.optimize_png')}: {str(cfg.optimize_png).lower()}",
        f"{translator.t('config.metadata_policy')}: {metadata_label}",
        f"{translator.t('config.color_space')}: {color_label}",
        f"{translator.t('config.collision_policy')}: {collision_label}",
        f"{translator.t('config.workers')}: {workers_text}",
        f"{translator.t('config.output_dir')}: {output_dir_text}",
        f"{translator.t('config.locale')}: {cfg.locale}",
    ]
    print("\n".join(lines))
    return 0


def _cmd_config_set(args: argparse.Namespace) -> int:
    explicit_locale = _get_optional_str(args, "locale")
    config_path = _get_optional_path(args, "config")
    as_json = bool(args.json)

    cfg = _build_base_config(args, config_path)
    _apply_config_overrides(cfg, args, include_config_only=True)
    saved_path = save_config(cfg, config_path)

    if as_json:
        print(cfg.model_dump_json(indent=2))
        return 0

    translator = _resolve_translator(explicit_locale, config_path, cfg)
    print(translator.t("cli.config_saved", path=str(saved_path)))
    return 0


def _cmd_config_schema(_args: argparse.Namespace) -> int:
    print(json.dumps(export_json_schema(), indent=2))
    return 0


def _cmd_convert(args: argparse.Namespace) -> int:
    explicit_locale = _get_optional_str(args, "locale")
    config_path = _get_optional_path(args, "config")
    as_json = bool(args.json)

    cfg = _build_base_config(args, config_path)
    _apply_config_overrides(cfg, args, include_config_only=False)
    translator = _resolve_translator(
        explicit_locale,
        config_path,
        None if _get_optional_str(args, "preset") is not None else cfg,
    )

    sources = _expand_inputs(args.inputs, recursive=bool(args.recursive))
    journal = JobJournal(_get_optional_path(args, "jobs_dir"))
    bus = None if as_json else _make_progress_listener(translator)
    manager = ConversionQueueManager(journal=journal, event_bus=bus)

    job = manager.create_job(sources, args.out, cfg)
    record = manager.run_job(job.job_id, use_processes=not bool(args.no_processes))

    if as_json:
        print(json.dumps(record.model_dump(mode="json"), indent=2))
    else:
        print(_format_convert_summary(translator, record))
    return _job_exit_code(record.status)


def _cmd_resume(args: argparse.Namespace) -> int:
    explicit_locale = _get_optional_str(args, "locale")
    config_path = _get_optional_path(args, "config")
    as_json = bool(args.json)
    translator = _resolve_translator(explicit_locale, config_path)

    journal = JobJournal(_get_optional_path(args, "jobs_dir"))
    bus = None if as_json else _make_progress_listener(translator)
    manager = ConversionQueueManager(journal=journal, event_bus=bus)

    if bool(args.list):
        resumable = manager.list_resumable_jobs()
        if as_json:
            print(
                json.dumps(
                    {"resumable": [job.model_dump(mode="json") for job in resumable]},
                    indent=2,
                )
            )
            return 0
        if not resumable:
            print(translator.t("cli.no_incomplete_jobs"))
            return 0
        for job in resumable:
            print(
                f"{job.job_id} ({job.status.value}: {job.pending_count}/{job.total_count} pending)"
                f" -> {job.destination_dir}"
            )
        return 0

    job_id = _get_optional_str(args, "job_id")
    if job_id is None:
        resumable = manager.list_resumable_jobs()
        if not resumable:
            if as_json:
                print(json.dumps({"resumable": []}, indent=2))
            else:
                print(translator.t("cli.no_incomplete_jobs"))
            return 0
        target_id = resumable[0].job_id
    else:
        target_id = job_id

    record = manager.resume_job(target_id, use_processes=not bool(args.no_processes))
    if as_json:
        print(json.dumps(record.model_dump(mode="json"), indent=2))
    else:
        print(_format_convert_summary(translator, record))
    return _job_exit_code(record.status)


def build_parser() -> argparse.ArgumentParser:
    """Build and return the root ArgumentParser for FormatPhoto CLI."""
    config_flag_parser = argparse.ArgumentParser(add_help=False)
    config_flag_parser.add_argument(
        "--config",
        dest="config",
        type=Path,
        default=argparse.SUPPRESS,
        metavar="PATH",
        help="Path to config.json.",
    )

    common_parser = argparse.ArgumentParser(add_help=False, parents=[config_flag_parser])
    common_parser.add_argument(
        "--locale",
        dest="locale",
        default=argparse.SUPPRESS,
        metavar="TAG",
        help="CLI display language tag (e.g. en, pt-BR, es).",
    )

    config_override_parser = argparse.ArgumentParser(add_help=False)
    _add_config_override_arguments(config_override_parser)

    parser = argparse.ArgumentParser(
        prog="format-photo",
        description="Local camera photo converter to lossless PNG.",
        parents=[common_parser],
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser(
        "scan",
        help="Scan a folder for supported source images.",
        parents=[common_parser],
    )
    scan_parser.add_argument("folder", type=Path, help="Folder to scan.")
    scan_parser.add_argument(
        "--recursive",
        action="store_true",
        help="Scan subdirectories recursively.",
    )
    scan_parser.add_argument("--json", action="store_true", help="Output JSON.")
    scan_parser.set_defaults(handler=_cmd_scan)

    config_parser = subparsers.add_parser(
        "config",
        help="Inspect or update persistent configuration.",
        parents=[common_parser],
    )
    config_subparsers = config_parser.add_subparsers(dest="config_command", required=True)

    config_show_parser = config_subparsers.add_parser(
        "show",
        help="Show current configuration.",
        parents=[common_parser],
    )
    config_show_parser.add_argument("--json", action="store_true", help="Output JSON.")
    config_show_parser.set_defaults(handler=_cmd_config_show)

    config_set_parser = config_subparsers.add_parser(
        "set",
        help="Update and persist configuration.",
        parents=[config_flag_parser, config_override_parser],
    )
    config_set_parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="Default output directory.",
    )
    config_set_parser.add_argument(
        "--locale",
        dest="config_locale",
        default=None,
        metavar="TAG",
        help="Default locale tag to persist in config.json.",
    )
    config_set_parser.add_argument("--json", action="store_true", help="Output JSON.")
    config_set_parser.set_defaults(handler=_cmd_config_set)

    config_schema_parser = config_subparsers.add_parser(
        "schema",
        help="Print JSON Schema for ImageConfig.",
        parents=[common_parser],
    )
    config_schema_parser.add_argument("--json", action="store_true", help="Output JSON.")
    config_schema_parser.set_defaults(handler=_cmd_config_schema)

    convert_parser = subparsers.add_parser(
        "convert",
        help="Convert photos or folders to lossless PNG.",
        parents=[common_parser, config_override_parser],
    )
    convert_parser.add_argument(
        "inputs",
        nargs="+",
        type=Path,
        help="Input image files or directories.",
    )
    convert_parser.add_argument(
        "--out",
        type=Path,
        required=True,
        metavar="DIR",
        help="Destination directory for converted PNG files.",
    )
    convert_parser.add_argument(
        "--recursive",
        action="store_true",
        help="Scan input directories recursively.",
    )
    convert_parser.add_argument(
        "--jobs-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="Directory used to store job checkpoints.",
    )
    convert_parser.add_argument(
        "--no-processes",
        action="store_true",
        help="Run conversion without worker subprocesses.",
    )
    convert_parser.add_argument("--json", action="store_true", help="Output JSON.")
    convert_parser.set_defaults(handler=_cmd_convert)

    resume_parser = subparsers.add_parser(
        "resume",
        help="List or resume incomplete conversion jobs.",
        parents=[common_parser],
    )
    resume_parser.add_argument(
        "job_id",
        nargs="?",
        default=None,
        help="Optional job ID to resume (defaults to most recent resumable job).",
    )
    resume_parser.add_argument(
        "--list",
        action="store_true",
        help="List resumable jobs without running them.",
    )
    resume_parser.add_argument(
        "--jobs-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="Directory used to store job checkpoints.",
    )
    resume_parser.add_argument(
        "--no-processes",
        action="store_true",
        help="Run resumed conversion without worker subprocesses.",
    )
    resume_parser.add_argument("--json", action="store_true", help="Output JSON.")
    resume_parser.set_defaults(handler=_cmd_resume)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments, execute the requested command, and return an exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = args.handler
    try:
        result: int = handler(args)
        return result
    except (FileNotFoundError, NotADirectoryError, KeyError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
