"""Job types known to the engine."""

from pathlib import Path

from sqlalchemy import Engine

from app.processing import handlers
from app.processing.jobs import JobManager, Notify
from app.projects import archive


def build_job_manager(db: Engine, data_dir: Path, notify: Notify) -> JobManager:
    return JobManager(
        db,
        data_dir,
        notify,
        handlers={
            "import_audio": handlers.import_audio,
            "export_project": archive.export_project,
            "restore_project": archive.restore_project,
        },
        cleanups={
            "import_audio": lambda ctx, job: handlers.cleanup_import(ctx, job.recording_id),
            "export_project": archive.cleanup_export,
            "restore_project": archive.cleanup_restore,
        },
    )
