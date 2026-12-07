"""`reports.export`: render a recording's transcript to a PDF at a caller-chosen path.

Read-only with respect to every table. Synchronous (no job): it only lays out text that
already exists, so it finishes in well under a second even for long recordings.
"""

import json
import os
import uuid
from pathlib import Path

from sqlalchemy import Engine, select

from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.models import GeneratedReport, Speaker, SpeakerRoleAssignment, TranscriptSegment
from app.database.repositories.projects import ProjectsRepo
from app.database.repositories.recordings import RecordingsRepo
from app.diarization.roles import RolesRepo
from app.reports.document import REPORT_TYPES, TEMPLATES, ReportSpeaker, ReportStatement, ReportTopic, build_report
from app.reports.pdf import ReportMeta, ReportSegment
from app.topics.repo import TopicsRepo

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


_ROLE_NAMES = {"pilot": "Pilot", "gci": "GCI", "unknown": "Unknown"}


def _current_roles(assignments: list[SpeakerRoleAssignment]) -> dict[str, SpeakerRoleAssignment]:
    latest: dict[str, SpeakerRoleAssignment] = {}
    for a in sorted(assignments, key=lambda a: a.created_at):
        latest[a.speaker_id] = a
    return latest


def export_report(
    db: Engine,
    recording_id: str,
    dest_path: str,
    report_type: str = "A",
    template: str = "standard",
    language: str = "en",
    user_logo: Path | None = None,
) -> dict:
    if report_type not in REPORT_TYPES:
        raise EngineError("INVALID_PARAMS", "reportType must be A, B or C")
    if template not in TEMPLATES:
        raise EngineError("INVALID_PARAMS", f"template must be one of {', '.join(TEMPLATES)}")
    if language not in ("en", "ar"):
        raise EngineError("INVALID_PARAMS", "language must be en or ar")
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
        project_id = recording.project_id

        by_id = {seg.id: seg for seg in segments}
        topics_repo = TopicsRepo(s)
        report_topics = []
        for t in topics_repo.for_recording(recording_id):
            versions = topics_repo.summaries(t.id)
            statements = []
            if versions:
                for st in json.loads(versions[-1].content_json).get("statements", []):
                    cites = sorted(by_id[i].start_ms for i in st.get("segmentIds", []) if i in by_id)
                    statements.append(ReportStatement(st.get("text", ""), cites))
            report_topics.append(
                ReportTopic(
                    title=t.title_edited if t.title_edited is not None else t.title_original,
                    start_ms=t.start_ms,
                    end_ms=t.end_ms,
                    statements=statements,
                    ai_generated=bool(versions and versions[-1].is_ai_generated),
                )
            )

        roles = _current_roles(RolesRepo(s).list_for_recording(recording_id))
        report_speakers = []
        for sid, label in labels.items():
            own = [seg for seg in segments if seg.speaker_id == sid]
            role = roles.get(sid)
            role_name = None
            if role is not None:
                role_name = (
                    role.custom_role
                    if role.role == "other" and role.custom_role
                    else _ROLE_NAMES.get(role.role, role.role)
                )
            report_speakers.append(
                ReportSpeaker(
                    name=label,
                    role=role_name,
                    role_confirmed=bool(role and role.is_confirmed),
                    segment_count=len(own),
                    speaking_ms=sum(max(0, seg.end_ms - seg.start_ms) for seg in own),
                )
            )

    data = build_report(
        meta,
        report_type,
        report_segments,
        report_topics,
        report_speakers,
        template=template,
        language=language,
        user_logo=user_logo,
    )
    tmp = dest.with_name(f".{dest.name}.tmp-{uuid.uuid4().hex}")
    try:
        tmp.write_bytes(data)
        tmp.replace(dest)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise EngineError("WRITE_FAILED", "Could not write the PDF file") from e
    with session_scope(db) as s:
        s.add(GeneratedReport(project_id=project_id, report_type=report_type, template=template, file_path=str(dest)))
    return {"sizeBytes": len(data)}
