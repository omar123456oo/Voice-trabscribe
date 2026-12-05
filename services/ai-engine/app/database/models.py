"""SQLAlchemy models for all persisted entities. See DATABASE_DESIGN.md."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_id() -> str:
    return str(uuid.uuid4())


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


class Base(DeclarativeBase):
    pass


def _pk() -> Mapped[str]:
    return mapped_column(String(36), primary_key=True, default=new_id)


def _ts() -> Mapped[str]:
    return mapped_column(String(32), nullable=False, default=utc_now)


def _fk(target: str, *, nullable: bool = False, ondelete: str = "CASCADE") -> Mapped:
    return mapped_column(String(36), ForeignKey(target, ondelete=ondelete), nullable=nullable, index=True)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = _pk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[str] = _ts()
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default=utc_now, index=True)


class Recording(Base):
    __tablename__ = "recordings"
    id: Mapped[str] = _pk()
    project_id: Mapped[str] = _fk("projects.id")
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # import | live
    original_path: Mapped[str] = mapped_column(Text, nullable=False)  # relative to data dir
    enhanced_path: Mapped[str | None] = mapped_column(Text)
    file_name: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[str | None] = mapped_column(String(32))
    codec: Mapped[str | None] = mapped_column(String(32))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    sample_rate: Mapped[int | None] = mapped_column(Integer)
    channels: Mapped[int | None] = mapped_column(Integer)
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = _ts()


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    id: Mapped[str] = _pk()
    project_id: Mapped[str | None] = _fk("projects.id", nullable=True)
    recording_id: Mapped[str | None] = _fk("recordings.id", nullable=True)
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    stage: Mapped[str | None] = mapped_column(String(64))
    checkpoint_json: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    params_json: Mapped[str | None] = mapped_column(Text)
    result_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = _ts()
    started_at: Mapped[str | None] = mapped_column(String(32))
    finished_at: Mapped[str | None] = mapped_column(String(32))


class Speaker(Base):
    __tablename__ = "speakers"
    id: Mapped[str] = _pk()
    recording_id: Mapped[str] = _fk("recordings.id")
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(200))
    color: Mapped[str | None] = mapped_column(String(16))
    is_merged_into: Mapped[str | None] = _fk("speakers.id", nullable=True, ondelete="SET NULL")


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"
    __table_args__ = (Index("ix_transcript_segments_recording_start", "recording_id", "start_ms"),)
    id: Mapped[str] = _pk()
    recording_id: Mapped[str] = _fk("recordings.id")
    speaker_id: Mapped[str | None] = _fk("speakers.id", nullable=True, ondelete="SET NULL")
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    edited_text: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(8))
    confidence: Mapped[float | None] = mapped_column(Float)
    is_overlap: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    speaker_confidence: Mapped[float | None] = mapped_column(Float)
    is_user_modified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[str] = _ts()
    # The `transcribe` job id that inserted this row, so interrupted-job cleanup (recover_interrupted)
    # can delete only the segments *that job* wrote, never an earlier transcription's segments a
    # `replace` had not gotten around to deleting yet (I2). Null for rows inserted before this column
    # existed, or inserted outside a job (test fixtures/seeds).
    source_job_id: Mapped[str | None] = mapped_column(String(36))


class SpeakerRoleAssignment(Base):
    __tablename__ = "speaker_role_assignments"
    id: Mapped[str] = _pk()
    speaker_id: Mapped[str] = _fk("speakers.id")
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # pilot | gci | unknown | other
    custom_role: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # ai | user | mapping
    confidence: Mapped[float | None] = mapped_column(Float)
    evidence_json: Mapped[str | None] = mapped_column(Text)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[str] = _ts()


class Topic(Base):
    __tablename__ = "topics"
    id: Mapped[str] = _pk()
    recording_id: Mapped[str] = _fk("recordings.id")
    title_original: Mapped[str] = mapped_column(Text, nullable=False)
    title_edited: Mapped[str | None] = mapped_column(Text)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)


class TopicSegment(Base):
    __tablename__ = "topic_segments"
    topic_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    segment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("transcript_segments.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class TopicSummary(Base):
    __tablename__ = "topic_summaries"
    id: Mapped[str] = _pk()
    topic_id: Mapped[str] = _fk("topics.id")
    language: Mapped[str] = mapped_column(String(8), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    content_json: Mapped[str] = mapped_column(Text, nullable=False)
    is_ai_generated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    model_id: Mapped[str | None] = _fk("model_registry.id", nullable=True, ondelete="SET NULL")
    created_at: Mapped[str] = _ts()


class GeneratedReport(Base):
    __tablename__ = "generated_reports"
    id: Mapped[str] = _pk()
    project_id: Mapped[str] = _fk("projects.id")
    report_type: Mapped[str] = mapped_column(String(1), nullable=False)  # A | B | C
    template: Mapped[str | None] = mapped_column(String(64))
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = _ts()


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = _ts()


class ModelRegistryEntry(Base):
    __tablename__ = "model_registry"
    id: Mapped[str] = _pk()
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    licence: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # installed | verified | invalid
    installed_at: Mapped[str] = _ts()


class ProcessingLog(Base):
    __tablename__ = "processing_logs"
    id: Mapped[str] = _pk()
    job_id: Mapped[str | None] = _fk("processing_jobs.id", nullable=True, ondelete="SET NULL")
    project_id: Mapped[str | None] = _fk("projects.id", nullable=True)
    level: Mapped[str] = mapped_column(String(8), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    context_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = _ts()
