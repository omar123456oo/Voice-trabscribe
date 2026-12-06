"""Topic and topic-summary persistence plus the user's corrections (rename, merge, split, reorder, edit).

Summaries are versioned: regeneration and user edits each add a new `TopicSummary` row; older versions
stay for comparison. The newest version is the current one.
"""

import json
from collections.abc import Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.errors import EngineError
from app.database.models import Topic, TopicSegment, TopicSummary, TranscriptSegment


def summary_to_dto(s: TopicSummary) -> dict:
    content = json.loads(s.content_json)
    return {
        "id": s.id,
        "topicId": s.topic_id,
        "language": s.language,
        "version": s.version,
        "statements": content.get("statements", []),
        "isAiGenerated": s.is_ai_generated,
        "modelId": s.model_id,
        "createdAt": s.created_at,
    }


def _invalid(msg: str) -> EngineError:
    return EngineError("INVALID_PARAMS", msg)


class TopicsRepo:
    def __init__(self, session: Session):
        self.s = session

    def get(self, topic_id: str) -> Topic:
        t = self.s.get(Topic, topic_id) if isinstance(topic_id, str) else None
        if t is None:
            raise EngineError("NOT_FOUND", "Topic not found")
        return t

    def for_recording(self, recording_id: str) -> list[Topic]:
        return list(
            self.s.scalars(select(Topic).where(Topic.recording_id == recording_id).order_by(Topic.display_order))
        )

    def segment_ids(self, topic_id: str) -> list[str]:
        rows = self.s.execute(
            select(TopicSegment.segment_id)
            .join(TranscriptSegment, TranscriptSegment.id == TopicSegment.segment_id)
            .where(TopicSegment.topic_id == topic_id)
            .order_by(TranscriptSegment.seq)
        )
        return [r[0] for r in rows]

    def summaries(self, topic_id: str) -> list[TopicSummary]:
        return list(
            self.s.scalars(select(TopicSummary).where(TopicSummary.topic_id == topic_id).order_by(TopicSummary.version))
        )

    def to_dto(self, t: Topic) -> dict:
        versions = self.summaries(t.id)
        return {
            "id": t.id,
            "recordingId": t.recording_id,
            "title": t.title_edited if t.title_edited is not None else t.title_original,
            "titleOriginal": t.title_original,
            "titleEdited": t.title_edited,
            "displayOrder": t.display_order,
            "startMs": t.start_ms,
            "endMs": t.end_ms,
            "segmentIds": self.segment_ids(t.id),
            "summary": summary_to_dto(versions[-1]) if versions else None,
            "summaryVersions": len(versions),
        }

    def user_work(self, recording_id: str) -> dict | None:
        topics = self.for_recording(recording_id)
        if not topics:
            return None
        ids = [t.id for t in topics]
        edited_summaries = self.s.scalar(
            select(func.count())
            .select_from(TopicSummary)
            .where(TopicSummary.topic_id.in_(ids), TopicSummary.is_ai_generated.is_(False))
        )
        return {
            "topics": len(topics),
            "renamedTopics": sum(1 for t in topics if t.title_edited is not None),
            "editedSummaries": int(edited_summaries or 0),
        }

    def replace_all(self, recording_id: str) -> None:
        self.s.execute(delete(Topic).where(Topic.recording_id == recording_id))

    def add_topic(self, recording_id: str, order: int, title: str, segments: Sequence[TranscriptSegment]) -> Topic:
        t = Topic(
            recording_id=recording_id,
            title_original=title,
            display_order=order,
            start_ms=min(s.start_ms for s in segments),
            end_ms=max(s.end_ms for s in segments),
        )
        self.s.add(t)
        self.s.flush()
        self.s.add_all(TopicSegment(topic_id=t.id, segment_id=s.id) for s in segments)
        return t

    def add_summary(
        self, topic_id: str, language: str, statements: list[dict], ai: bool, model_id: str | None
    ) -> TopicSummary:
        allowed = set(self.segment_ids(topic_id))
        for st in statements:
            if not st.get("segmentIds") or not set(st["segmentIds"]) <= allowed:
                raise _invalid("every statement must cite segments of this topic")
        latest = self.s.scalar(select(func.max(TopicSummary.version)).where(TopicSummary.topic_id == topic_id)) or 0
        row = TopicSummary(
            topic_id=topic_id,
            language=language,
            version=latest + 1,
            content_json=json.dumps({"statements": statements}, ensure_ascii=False),
            is_ai_generated=ai,
            model_id=model_id,
        )
        self.s.add(row)
        self.s.flush()
        return row

    def rename(self, topic_id: str, title: str | None) -> Topic:
        t = self.get(topic_id)
        t.title_edited = title.strip()[:200] if title and title.strip() else None
        self.s.flush()
        return t

    def _bounds(self, t: Topic) -> None:
        segs = list(
            self.s.scalars(
                select(TranscriptSegment)
                .join(TopicSegment, TopicSegment.segment_id == TranscriptSegment.id)
                .where(TopicSegment.topic_id == t.id)
            )
        )
        if segs:
            t.start_ms = min(s.start_ms for s in segs)
            t.end_ms = max(s.end_ms for s in segs)

    def merge(self, target_id: str, source_id: str) -> Topic:
        """Move `source`'s segments into `target`; `source` (and its summaries) is deleted."""
        if target_id == source_id:
            raise _invalid("cannot merge a topic into itself")
        target, source = self.get(target_id), self.get(source_id)
        if target.recording_id != source.recording_id:
            raise _invalid("topics belong to different recordings")
        moved = self.segment_ids(source.id)
        self.s.execute(delete(TopicSegment).where(TopicSegment.topic_id == source.id))
        self.s.add_all(TopicSegment(topic_id=target.id, segment_id=sid) for sid in moved)
        self.s.delete(source)
        self.s.flush()
        self._bounds(target)
        self._renumber(target.recording_id)
        return target

    def split(self, topic_id: str, at_segment_id: str, title: str) -> Topic:
        """Segments from `at_segment_id` onward move to a new topic placed right after this one."""
        t = self.get(topic_id)
        ids = self.segment_ids(t.id)
        if at_segment_id not in ids or ids.index(at_segment_id) == 0:
            raise _invalid("split point must be a segment of this topic other than its first")
        moving = ids[ids.index(at_segment_id) :]
        segs = list(self.s.scalars(select(TranscriptSegment).where(TranscriptSegment.id.in_(moving))))
        self.s.execute(delete(TopicSegment).where(TopicSegment.topic_id == t.id, TopicSegment.segment_id.in_(moving)))
        for other in self.for_recording(t.recording_id):
            if other.display_order > t.display_order:
                other.display_order += 1
        new = self.add_topic(t.recording_id, t.display_order + 1, title, segs)
        self.s.flush()
        self._bounds(t)
        return new

    def reorder(self, recording_id: str, ordered_ids: Sequence[str]) -> None:
        topics = {t.id: t for t in self.for_recording(recording_id)}
        if set(ordered_ids) != set(topics) or len(ordered_ids) != len(topics):
            raise _invalid("order must list every topic of the recording exactly once")
        for i, tid in enumerate(ordered_ids):
            topics[tid].display_order = i
        self.s.flush()

    def _renumber(self, recording_id: str) -> None:
        for i, t in enumerate(self.for_recording(recording_id)):
            t.display_order = i
        self.s.flush()
