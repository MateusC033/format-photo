"""Atomic filesystem journal for resumable conversion jobs."""

from __future__ import annotations

import contextlib
import logging
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from format_photo.queue.contracts import JobRecord, JobStatus

JOBS_DIR_ENV_VAR = "FORMAT_PHOTO_JOBS_DIR"
_JOB_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

_logger = logging.getLogger(__name__)


def default_jobs_dir() -> Path:
    """Return the platform-appropriate default directory for persisted job records."""
    override = os.environ.get(JOBS_DIR_ENV_VAR, "").strip()
    if override:
        return Path(override)

    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        return base / "FormatPhoto" / "jobs"

    xdg_state_home = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg_state_home) if xdg_state_home else Path.home() / ".local" / "state"
    return base / "format-photo" / "jobs"


def _validate_job_id(job_id: str) -> str:
    """Validate that ``job_id`` is safe to use as a filename stem across platforms."""
    if _JOB_ID_RE.fullmatch(job_id) is None or ".." in job_id:
        raise ValueError(f"Invalid job_id: {job_id!r}.")
    stem = job_id.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        raise ValueError(f"job_id must not use a Windows reserved device name: {job_id!r}.")
    return job_id


def _utc_sort_key(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class JobJournal:
    """Atomic JSON checkpoint store for resumable conversion jobs."""

    def __init__(self, jobs_dir: Path | None = None) -> None:
        self._jobs_dir = jobs_dir if jobs_dir is not None else default_jobs_dir()

    @property
    def jobs_dir(self) -> Path:
        """Return the directory where job checkpoint files are stored."""
        return self._jobs_dir

    def _path_for(self, job_id: str) -> Path:
        validated = _validate_job_id(job_id)
        root = self._jobs_dir.resolve()
        candidate = self._jobs_dir / f"{validated}.json"
        resolved = candidate.resolve()
        if not resolved.is_relative_to(root) or resolved.parent != root:
            raise ValueError(f"Resolved job path escapes jobs directory for job_id {job_id!r}.")
        return candidate

    def save(self, record: JobRecord) -> Path:
        """Persist ``record`` atomically to ``<jobs_dir>/<job_id>.json``."""
        target = self._path_for(record.job_id)
        self._jobs_dir.mkdir(parents=True, exist_ok=True)
        payload = (record.model_dump_json(indent=2) + "\n").encode("utf-8")

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=self._jobs_dir,
                prefix=".fp-job-",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_path, target)
            tmp_path = None
        except BaseException:
            if tmp_path is not None:
                with contextlib.suppress(OSError):
                    tmp_path.unlink(missing_ok=True)
            raise
        return target

    def load(self, job_id: str) -> JobRecord:
        """Load and validate a persisted job checkpoint by ``job_id``."""
        target = self._path_for(job_id)
        if target.is_symlink():
            raise ValueError(f"Refusing to load symlinked job record: {job_id!r}")
        raw = target.read_text(encoding="utf-8-sig")
        return JobRecord.model_validate_json(raw)

    def list_jobs(self) -> list[JobRecord]:
        """Return all valid persisted jobs ordered newest-first by ``updated_at``."""
        if not self._jobs_dir.is_dir():
            return []

        root = self._jobs_dir.resolve()
        records: list[JobRecord] = []
        for candidate in self._jobs_dir.glob("*.json"):
            try:
                if candidate.is_symlink():
                    _logger.warning("Skipping symlinked job file %s", candidate)
                    continue
                resolved = candidate.resolve()
                if not resolved.is_relative_to(root) or resolved.parent != root:
                    _logger.warning("Skipping out-of-directory job file %s", candidate)
                    continue
                if not candidate.is_file():
                    continue
                raw = candidate.read_text(encoding="utf-8-sig")
                record = JobRecord.model_validate_json(raw)
                records.append(record)
            except (OSError, UnicodeDecodeError, ValidationError, ValueError) as exc:
                _logger.warning("Skipping corrupt or unreadable job file %s: %s", candidate, exc)

        records.sort(key=lambda item: _utc_sort_key(item.updated_at), reverse=True)
        return records

    def list_resumable(self) -> list[JobRecord]:
        """Return non-cancelled jobs that still have pending items."""
        return [
            job
            for job in self.list_jobs()
            if job.status is not JobStatus.CANCELLED and job.pending_count > 0
        ]

    def delete(self, job_id: str) -> bool:
        """Delete a persisted job file by ``job_id``, returning True if removed."""
        target = self._path_for(job_id)
        try:
            target.unlink()
        except FileNotFoundError:
            return False
        return True
