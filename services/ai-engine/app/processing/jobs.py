"""Background job manager: one worker thread, jobs persisted in processing_jobs.

The database is the queue: the worker always takes the oldest queued job. Progress and state
changes are reported with the `job.updated` notification (progress throttled, state changes always).
"""

import errno
import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import Engine, literal_column, select

from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.models import ProcessingJob, utc_now
from app.processing.context import JobCancelled, JobContext

log = logging.getLogger(__name__)

INTERRUPTED_MESSAGE = "Interrupted: the application closed while this job was running"
UNEXPECTED_MESSAGE = "Unexpected error while processing"
DISK_FULL_MESSAGE = "The disk is full. Free some space and try again."
FINAL_STATES = ("completed", "failed", "cancelled")

Handler = Callable[[JobContext], dict | None]
Cleanup = Callable[[JobContext, ProcessingJob], None]
Notify = Callable[[str, dict], None]


def _label(j: ProcessingJob) -> str | None:
    try:
        params = json.loads(j.params_json or "{}")
    except ValueError:
        return None
    for key in ("sourcePath", "archivePath", "destPath"):
        if isinstance(params.get(key), str):
            return Path(params[key]).name
    return None


def job_to_dto(j: ProcessingJob) -> dict:
    return {
        "id": j.id,
        "projectId": j.project_id,
        "recordingId": j.recording_id,
        "jobType": j.job_type,
        "label": _label(j),
        "status": j.status,
        "progress": round(min(1.0, max(0.0, j.progress or 0.0)), 4),
        "stage": j.stage,
        "errorMessage": j.error_message,
        "createdAt": j.created_at,
        "startedAt": j.started_at,
        "finishedAt": j.finished_at,
    }


class _Interrupted(Exception):
    """Raised in a handler when the engine is shutting down."""


class JobManager:
    def __init__(
        self,
        db: Engine,
        data_dir: Path,
        notify: Notify,
        handlers: dict[str, Handler],
        cleanups: dict[str, Cleanup] | None = None,
        throttle_s: float = 0.25,
    ):
        self.db = db
        self.data_dir = Path(data_dir)
        self.notify = notify
        self.handlers = handlers
        self.cleanups = cleanups or {}
        self.throttle_s = throttle_s
        self._cond = threading.Condition()
        self._thread: threading.Thread | None = None
        self._stopping = False
        self._running_id: str | None = None
        self._cancel: set[str] = set()

    # ---- public API ----

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="job-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10) -> None:
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
        if self._thread:
            self._thread.join(timeout)

    def submit(self, job_type: str, project_id: str | None, params: dict, recording_id: str | None = None) -> dict:
        if job_type not in self.handlers:
            raise EngineError("NOT_SUPPORTED", f"Unknown job type {job_type}")
        with session_scope(self.db) as s:
            j = ProcessingJob(
                project_id=project_id,
                recording_id=recording_id,
                job_type=job_type,
                status="queued",
                progress=0.0,
                params_json=json.dumps(params, ensure_ascii=False),
            )
            s.add(j)
            s.flush()
            dto = job_to_dto(j)
        self.notify("job.updated", dto)
        with self._cond:
            self._cond.notify_all()
        return dto

    def cancel(self, job_id: str) -> dict:
        with self._cond:
            with session_scope(self.db) as s:
                j = s.get(ProcessingJob, job_id)
                if j is None:
                    raise EngineError("NOT_FOUND", "Job not found")
                if j.status == "queued":
                    j.status = "cancelled"
                    j.finished_at = utc_now()
                    dto = job_to_dto(j)
                    changed = True
                else:
                    if j.status == "running":
                        self._cancel.add(job_id)
                    dto = job_to_dto(j)
                    changed = False
        if changed:
            self.notify("job.updated", dto)
        return dto

    def cancel_project(self, project_id: str, timeout: float = 30) -> bool:
        """Cancel every queued or running job of a project; wait until none is running. True on success."""
        with session_scope(self.db) as s:
            ids = list(
                s.scalars(
                    select(ProcessingJob.id).where(
                        ProcessingJob.project_id == project_id, ProcessingJob.status.in_(("queued", "running"))
                    )
                )
            )
        for jid in ids:
            self.cancel(jid)
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._running_id in ids:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(remaining)
        return True

    def list(self, project_id: str | None = None, status: str | None = None, limit: int = 100) -> list[dict]:
        with session_scope(self.db) as s:
            q = select(ProcessingJob)
            if project_id:
                q = q.where(ProcessingJob.project_id == project_id)
            if status:
                q = q.where(ProcessingJob.status == status)
            q = q.order_by(ProcessingJob.created_at.desc(), literal_column("processing_jobs.rowid").desc()).limit(limit)
            return [job_to_dto(j) for j in s.scalars(q)]

    def recover_interrupted(self) -> None:
        """Mark jobs left 'running' by a previous session as failed and undo their partial work."""
        with session_scope(self.db) as s:
            stale = list(s.scalars(select(ProcessingJob).where(ProcessingJob.status == "running")))
            for j in stale:
                j.status = "failed"
                j.error_message = INTERRUPTED_MESSAGE
                j.finished_at = utc_now()
            s.flush()
            s.expunge_all()
        for j in stale:
            cleanup = self.cleanups.get(j.job_type)
            if cleanup is None:
                continue
            try:
                cleanup(self._context(j, lambda f, st=None: None, lambda: None), j)
            except Exception:
                log.exception("cleanup of interrupted job %s failed", j.id)

    def wait_idle(self, timeout: float) -> bool:
        """Test helper: wait until no job is queued or running."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with session_scope(self.db) as s:
                busy = s.scalar(
                    select(ProcessingJob.id).where(ProcessingJob.status.in_(("queued", "running"))).limit(1)
                )
            if busy is None and self._running_id is None:
                return True
            time.sleep(0.02)
        return False

    # ---- worker ----

    def _next_job(self) -> ProcessingJob | None:
        with session_scope(self.db) as s:
            j = s.scalar(
                select(ProcessingJob)
                .where(ProcessingJob.status == "queued")
                .order_by(ProcessingJob.created_at, literal_column("processing_jobs.rowid"))
                .limit(1)
            )
            if j is None:
                return None
            j.status = "running"
            j.started_at = utc_now()
            j.stage = None
            s.flush()
            s.expunge(j)
            return j

    def _loop(self) -> None:
        while True:
            with self._cond:
                if self._stopping:
                    return
                job = self._next_job()
                if job is None:
                    self._cond.wait(0.5)
                    continue
                self._running_id = job.id
            try:
                self._run(job)
            finally:
                with self._cond:
                    self._running_id = None
                    self._cancel.discard(job.id)
                    self._cond.notify_all()

    def _context(self, job: ProcessingJob, progress, check) -> JobContext:
        def on_recording(rid: str) -> None:
            with session_scope(self.db) as s:
                s.get(ProcessingJob, job.id).recording_id = rid
            job.recording_id = rid

        return JobContext(
            job_id=job.id,
            project_id=job.project_id,
            params=json.loads(job.params_json or "{}"),
            db=self.db,
            data_dir=self.data_dir,
            progress=progress,
            check_cancelled=check,
            on_recording=on_recording,
        )

    def _run(self, job: ProcessingJob) -> None:
        last_sent = [0.0]

        def save(**fields) -> dict:
            with session_scope(self.db) as s:
                row = s.get(ProcessingJob, job.id)
                for k, v in fields.items():
                    setattr(row, k, v)
                return job_to_dto(row)

        def progress(fraction: float, stage: str | None = None) -> None:
            now = time.monotonic()
            if now - last_sent[0] < self.throttle_s:
                return
            last_sent[0] = now
            fields = {"progress": min(1.0, max(0.0, fraction))}
            if stage is not None:
                fields["stage"] = stage
            self.notify("job.updated", save(**fields))

        def check() -> None:
            if self._stopping:
                raise _Interrupted()
            if job.id in self._cancel:
                raise JobCancelled()

        self.notify("job.updated", save())
        handler = self.handlers[job.job_type]
        try:
            result = handler(self._context(job, progress, check)) or {}
            dto = save(
                status="completed",
                progress=1.0,
                result_json=json.dumps(result, ensure_ascii=False),
                finished_at=utc_now(),
                recording_id=result.get("recordingId", job.recording_id),
                project_id=job.project_id or result.get("projectId"),
            )
        except JobCancelled:
            dto = save(status="cancelled", finished_at=utc_now())
        except _Interrupted:
            dto = save(status="failed", error_message=INTERRUPTED_MESSAGE, finished_at=utc_now())
        except EngineError as e:
            dto = save(status="failed", error_message=e.message, finished_at=utc_now())
        except OSError as e:
            disk_full = e.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1))
            if not disk_full:
                log.exception("job %s (%s) failed", job.id, job.job_type)
            message = DISK_FULL_MESSAGE if disk_full else UNEXPECTED_MESSAGE
            dto = save(status="failed", error_message=message, finished_at=utc_now())
        except Exception:
            log.exception("job %s (%s) failed", job.id, job.job_type)
            dto = save(status="failed", error_message=UNEXPECTED_MESSAGE, finished_at=utc_now())
        self.notify("job.updated", dto)
