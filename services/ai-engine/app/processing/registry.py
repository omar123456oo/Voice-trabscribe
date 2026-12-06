"""Job types known to the engine."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from app.diarization import handlers as diarization_handlers
from app.diarization.diarizer import DiarizerFactory, make_diarizer
from app.enhancement import denoiser
from app.enhancement import handlers as enhancement_handlers
from app.processing import handlers
from app.processing.jobs import JobManager, Notify
from app.projects import archive
from app.topics import handlers as topic_handlers
from app.topics.llm import LlmFactory, make_llm
from app.transcription import handlers as transcription_handlers
from app.transcription.whisper_engine import WhisperEngine


def build_job_manager(
    db: Engine,
    data_dir: Path,
    notify: Notify,
    whisper_factory: Callable[[Path, str], Any] = lambda model_dir, compute_type: WhisperEngine(
        model_dir, compute_type
    ),
    enhance_fn: enhancement_handlers.EnhanceFn = denoiser.enhance,
    diarizer_factory: DiarizerFactory = make_diarizer,
    llm_factory: LlmFactory = make_llm,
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
            "enhance": enhancement_handlers.make_enhance_handler(enhance_fn),
            "diarize": diarization_handlers.make_diarize_handler(diarizer_factory),
            "analyze_topics": topic_handlers.make_analyze_topics_handler(llm_factory),
            "summarize_topic": topic_handlers.make_summarize_topic_handler(llm_factory),
        },
        cleanups={
            "import_audio": lambda ctx, job: handlers.cleanup_import(ctx, job.recording_id),
            "export_project": archive.cleanup_export,
            "restore_project": archive.cleanup_restore,
            "transcribe": lambda ctx, job: transcription_handlers.cleanup_transcribe(ctx, job.recording_id, job.id),
            "enhance": lambda ctx, job: enhancement_handlers.cleanup_enhance(ctx, job.recording_id),
            "diarize": lambda ctx, job: diarization_handlers.cleanup_diarize(ctx, job.recording_id),
        },
    )
