"""Job types known to the engine."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from app.processing import handlers
from app.processing.jobs import JobManager, Notify
from app.projects import archive
from app.transcription import handlers as transcription_handlers
from app.transcription.whisper_engine import WhisperEngine


def build_job_manager(
    db: Engine,
    data_dir: Path,
    notify: Notify,
    whisper_factory: Callable[[Path, str], Any] = lambda model_dir, compute_type: WhisperEngine(
        model_dir, compute_type
    ),
) -> JobManager:
    return JobManager(
        db,
        data_dir,
        notify,
        handlers={
            "import_audio": handlers.import_audio,
            "export_project": archive.export_project,
            "restore_project": archive.restore_project,
            "transcribe": transcription_handlers.make_transcribe_handler(whisper_factory),
        },
        cleanups={
            "import_audio": lambda ctx, job: handlers.cleanup_import(ctx, job.recording_id),
            "export_project": archive.cleanup_export,
            "restore_project": archive.cleanup_restore,
            "transcribe": lambda ctx, job: transcription_handlers.cleanup_transcribe(ctx, job.recording_id, job.id),
        },
    )
