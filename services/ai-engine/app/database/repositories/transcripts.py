"""Transcript segment persistence: TranscriptSegment rows produced by the `transcribe` job.

Mirrors app.database.repositories.model_registry's shape (a plain repo class over a session),
plus a module-level `segment_to_dto`.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import EngineError
from app.database.models import TranscriptSegment, utc_now


def segment_to_dto(seg: TranscriptSegment) -> dict:
    return {
        "id": seg.id,
        "recordingId": seg.recording_id,
        "speakerId": seg.speaker_id,
        "seq": seg.seq,
        "startMs": seg.start_ms,
        "endMs": seg.end_ms,
        "originalText": seg.original_text,
        "editedText": seg.edited_text,
        "language": seg.language,
        "confidence": seg.confidence,
        "isOverlap": seg.is_overlap,
        "speakerConfidence": seg.speaker_confidence,
        "isUserModified": seg.is_user_modified,
        "updatedAt": seg.updated_at,
    }


class TranscriptsRepo:
    def __init__(self, session: Session):
        self.s = session

    def list(self, recording_id: str) -> list[TranscriptSegment]:
        q = (
            select(TranscriptSegment)
            .where(TranscriptSegment.recording_id == recording_id)
            .order_by(TranscriptSegment.seq)
        )
        return list(self.s.scalars(q))

    def _get(self, segment_id: str) -> TranscriptSegment:
        seg = self.s.get(TranscriptSegment, segment_id) if isinstance(segment_id, str) else None
        if seg is None:
            raise EngineError("NOT_FOUND", "Transcript segment not found")
        return seg

    def update_text(self, segment_id: str, edited_text: str) -> TranscriptSegment:
        """Set the user's edit. `original_text` is never touched here -- only ever read."""
        seg = self._get(segment_id)
        seg.edited_text = edited_text
        seg.is_user_modified = True
        seg.updated_at = utc_now()
        self.s.flush()
        return seg

    def reset(self, segment_id: str) -> TranscriptSegment:
        """Discard the user's edit, restoring the segment to its original (AI) transcription."""
        seg = self._get(segment_id)
        seg.edited_text = None
        seg.is_user_modified = False
        seg.updated_at = utc_now()
        self.s.flush()
        return seg
