"""Job types known to the engine."""

from pathlib import Path

from sqlalchemy import Engine

from app.processing import handlers
from app.processing.jobs import JobManager, Notify


def build_job_manager(db: Engine, data_dir: Path, notify: Notify) -> JobManager:
    return JobManager(
        db,
        data_dir,
        notify,
        handlers={"import_audio": handlers.import_audio},
        cleanups={"import_audio": lambda ctx, job: handlers.cleanup_import(ctx, job.recording_id)},
    )
