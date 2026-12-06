"""`reports.export`: render a recording's transcript to a PDF at a caller-chosen path.

Read-only with respect to every table. Synchronous (no job): it only lays out text that
already exists, so it finishes in well under a second even for long recordings.
"""

import os
import uuid
from pathlib import Path

from sqlalchemy import Engine, select

from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.models import Speaker, TranscriptSegment
from app.database.repositories.projects import ProjectsRepo
from app.database.repositories.recordings import RecordingsRepo
from app.reports.pdf import ReportMeta, ReportSegment, build_pdf

UNKNOWN_SPEAKER = "Unknown"


def _check_destination(dest_path: str) -> Path:
    if not isinstance(dest_path, str) or not dest_path:
        raise EngineError("INVALID_PARAMS", "destPath is required")
    dest = Path(dest_path)
    if not dest.is_absolute() or dest.suffix.lower() != ".pdf":
        raise EngineError("INVALID_PARAMS", "destPath must be an absolute path ending in .pdf")
    if not dest.parent.is_dir() or not os.access(dest.parent, os.W_OK):
        raise EngineError("INVALID_PARAMS", "The destination folder does not exist or is not writable")
    if dest.exists() and not dest.is_file():
        raise EngineError("INVALID_PARAMS", "destPath points at something that is not a file")
    return dest


def _speaker_labels(segments: list[TranscriptSegment], speakers: dict[str, Speaker]) -> dict[str, str]:
    """`Speaker N` by order of first appearance; a speaker's display name wins when set."""
    labels: dict[str, str] = {}
    for seg in segments:
        sid = seg.speaker_id
        if sid is None or sid in labels:
            continue
        name = speakers[sid].display_name if sid in speakers else None
        labels[sid] = name.strip() if name and name.strip() else f"Speaker {len(labels) + 1}"
    return labels


def export_report(db: Engine, recording_id: str, dest_path: str) -> dict:
    dest = _check_destination(dest_path)
    with session_scope(db) as s:
        recording = RecordingsRepo(s).get(recording_id)
        project = ProjectsRepo(s).get(recording.project_id)
        segments = list(
            s.scalars(
                select(TranscriptSegment)
                .where(TranscriptSegment.recording_id == recording_id)
                .order_by(TranscriptSegment.seq)
            )
        )
        speakers = {sp.id: sp for sp in s.scalars(select(Speaker).where(Speaker.recording_id == recording_id))}
        labels = _speaker_labels(segments, speakers)
        meta = ReportMeta(
            project_name=project.name,
            recording_file_name=recording.file_name,
            created_at=recording.created_at,
            duration_ms=recording.duration_ms,
        )
        report_segments = [
            ReportSegment(
                start_ms=seg.start_ms,
                text=seg.edited_text if seg.edited_text is not None else seg.original_text,
                speaker_label=labels.get(seg.speaker_id, UNKNOWN_SPEAKER) if seg.speaker_id else UNKNOWN_SPEAKER,
            )
            for seg in segments
        ]

    data = build_pdf(meta, report_segments)
    tmp = dest.with_name(f".{dest.name}.tmp-{uuid.uuid4().hex}")
    try:
        tmp.write_bytes(data)
        tmp.replace(dest)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise EngineError("WRITE_FAILED", "Could not write the PDF file") from e
    return {"sizeBytes": len(data)}
