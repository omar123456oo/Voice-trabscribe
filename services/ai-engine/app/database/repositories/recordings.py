"""Recording persistence."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audio import storage
from app.core.errors import EngineError
from app.database.models import Recording


def recording_to_dto(r: Recording) -> dict:
    return {
        "id": r.id,
        "projectId": r.project_id,
        "source": r.source,
        "fileName": r.file_name,
        "format": r.format,
        "codec": r.codec,
        "durationMs": r.duration_ms,
        "sampleRate": r.sample_rate,
        "channels": r.channels,
        "sizeBytes": r.size_bytes,
        "status": r.status,
        "note": r.note,
        "createdAt": r.created_at,
        "hasEnhancedAudio": r.enhanced_path is not None,
    }


class RecordingsRepo:
    def __init__(self, session: Session):
        self.s = session

    def get(self, recording_id: str) -> Recording:
        r = self.s.get(Recording, recording_id) if isinstance(recording_id, str) else None
        if r is None:
            raise EngineError("NOT_FOUND", "Recording not found")
        return r

    def list(self, project_id: str) -> list[Recording]:
        q = select(Recording).where(Recording.project_id == project_id).order_by(Recording.created_at.desc())
        return list(self.s.scalars(q))

    def file_path(self, data_dir: Path, recording_id: str, variant: str) -> str:
        r = self.get(recording_id)
        if variant == "original":
            p = storage.resolve_inside(data_dir, r.original_path)
        elif variant == "enhanced":
            p = storage.resolve_inside(data_dir, r.enhanced_path) if r.enhanced_path else None
        elif variant == "peaks":
            p = storage.peaks_path(data_dir, r.project_id, r.id)
            p = p if p.resolve().is_relative_to(storage.projects_root(data_dir).resolve()) else None
        else:
            raise EngineError("NOT_FOUND", "Unknown file variant")
        if p is None or not p.is_file():
            raise EngineError("NOT_FOUND", "Recording file not found")
        return str(p)

    def set_enhanced_path(self, recording_id: str, rel_path: str) -> None:
        self.get(recording_id).enhanced_path = rel_path
