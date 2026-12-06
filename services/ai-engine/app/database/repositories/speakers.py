"""Speaker persistence: Speaker rows produced by the `diarize` job, and the user's corrections.

Mirrors app.database.repositories.transcripts's shape (a plain repo class over a session, plus a
module-level `speaker_to_dto`). None of these methods ever touch `SpeakerRoleAssignment` rows:
per the Phase 4 Global Constraints, merging leaves both speakers' role assignments exactly as
they were (the merged-away speaker's becomes orphaned, which the UI surfaces), and a split-off
speaker starts with no role assignment at all.
"""

from collections.abc import Iterable, Sequence

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.errors import EngineError
from app.database.models import Speaker, SpeakerRoleAssignment, TranscriptSegment, utc_now


def speaker_to_dto(sp: Speaker) -> dict:
    return {
        "id": sp.id,
        "recordingId": sp.recording_id,
        "label": sp.label,
        "displayName": sp.display_name,
        "color": sp.color,
        "isMergedInto": sp.is_merged_into,
    }


def _label_order(label: str) -> tuple[int, int, str]:
    """Numeric labels ("0", "2", "10") in numeric order, then any non-numeric label alphabetically."""
    return (0, int(label), "") if label.isdigit() else (1, 0, label)


def _invalid(message: str) -> EngineError:
    return EngineError("INVALID_PARAMS", message)


class SpeakersRepo:
    def __init__(self, session: Session):
        self.s = session

    def get(self, speaker_id: str) -> Speaker:
        sp = self.s.get(Speaker, speaker_id) if isinstance(speaker_id, str) else None
        if sp is None:
            raise EngineError("NOT_FOUND", "Speaker not found")
        return sp

    def _segment(self, segment_id: str) -> TranscriptSegment:
        seg = self.s.get(TranscriptSegment, segment_id) if isinstance(segment_id, str) else None
        if seg is None:
            raise EngineError("NOT_FOUND", "Transcript segment not found")
        return seg

    def list(self, recording_id: str) -> list[Speaker]:
        rows = self.s.scalars(select(Speaker).where(Speaker.recording_id == recording_id))
        return sorted(rows, key=lambda sp: _label_order(sp.label))

    def user_work_summary(self, recording_id: str) -> dict | None:
        """What a re-diarization of `recording_id` would destroy, or None if it has no speakers yet.

        Counts confirmed role assignments, renamed speakers (non-null `display_name`), merged
        speakers (non-null `is_merged_into`) and manually reassigned segments (a `speaker_id` with no
        `speaker_confidence`: `assign_segments` always sets a confidence alongside a speaker, while
        `reassign_segment` and `split` clear it). Used as the `data` of `ALREADY_DIARIZED`.
        """
        speakers = list(self.s.scalars(select(Speaker).where(Speaker.recording_id == recording_id)))
        if not speakers:
            return None
        confirmed = self.s.scalar(
            select(func.count())
            .select_from(SpeakerRoleAssignment)
            .join(Speaker, SpeakerRoleAssignment.speaker_id == Speaker.id)
            .where(Speaker.recording_id == recording_id, SpeakerRoleAssignment.is_confirmed.is_(True))
        )
        reassigned = self.s.scalar(
            select(func.count())
            .select_from(TranscriptSegment)
            .where(
                TranscriptSegment.recording_id == recording_id,
                TranscriptSegment.speaker_id.is_not(None),
                TranscriptSegment.speaker_confidence.is_(None),
            )
        )
        return {
            "speakerCount": len(speakers),
            "confirmedRoles": int(confirmed or 0),
            "renamedSpeakers": sum(1 for sp in speakers if sp.display_name is not None),
            "mergedSpeakers": sum(1 for sp in speakers if sp.is_merged_into is not None),
            "reassignedSegments": int(reassigned or 0),
        }

    def create_from_turns(self, recording_id: str, labels: Iterable[str]) -> dict[str, Speaker]:
        """Insert one Speaker per distinct diarization cluster label; returns them keyed by label."""
        created: dict[str, Speaker] = {}
        for label in sorted(set(labels), key=_label_order):
            sp = Speaker(recording_id=recording_id, label=label)
            self.s.add(sp)
            created[label] = sp
        self.s.flush()
        return created

    def rename(self, speaker_id: str, display_name: str | None) -> Speaker:
        """Set the user-facing name; None or a blank string clears it (the UI falls back to `label`)."""
        sp = self.get(speaker_id)
        name = display_name.strip() if isinstance(display_name, str) else None
        sp.display_name = name or None
        self.s.flush()
        return sp

    def merge(self, source_id: str, target_id: str) -> None:
        """Move every segment of `source` to `target` and mark `source` as merged into it.

        The source row is never deleted (so a merge stays inspectable and reversible), and neither
        speaker's role assignments are touched.
        """
        source = self.get(source_id)
        target = self.get(target_id)
        if source.id == target.id:
            raise _invalid("A speaker cannot be merged into itself")
        if source.recording_id != target.recording_id:
            raise _invalid("Speakers from different recordings cannot be merged")
        if source.is_merged_into is not None:
            raise _invalid("This speaker has already been merged into another speaker")
        if target.is_merged_into is not None:
            raise _invalid("Cannot merge into a speaker that has itself been merged away")
        self.s.execute(
            update(TranscriptSegment)
            .where(TranscriptSegment.speaker_id == source.id)
            .values(speaker_id=target.id, updated_at=utc_now())
            .execution_options(synchronize_session="fetch")
        )
        source.is_merged_into = target.id
        self.s.flush()

    def _assignable(self, speaker_id: str, recording_id: str) -> Speaker:
        sp = self.get(speaker_id)
        if sp.recording_id != recording_id:
            raise _invalid("The speaker belongs to a different recording")
        if sp.is_merged_into is not None:
            raise _invalid("Cannot assign segments to a speaker that has been merged away")
        return sp

    def reassign_segment(self, segment_id: str, speaker_id: str) -> None:
        """Assign one segment to a speaker by hand.

        `speaker_confidence` is the diarizer's overlap fraction, which no longer describes a manual
        assignment, so it is cleared; `is_overlap` is left alone (it describes the audio, not the
        assignment).
        """
        seg = self._segment(segment_id)
        sp = self._assignable(speaker_id, seg.recording_id)
        seg.speaker_id = sp.id
        seg.speaker_confidence = None
        seg.updated_at = utc_now()
        self.s.flush()

    def split(self, speaker_id: str, segment_ids: Sequence[str]) -> Speaker:
        """Move exactly `segment_ids` (all currently `speaker_id`'s) to a new speaker on the same recording."""
        sp = self.get(speaker_id)
        if sp.is_merged_into is not None:
            raise _invalid("Cannot split a speaker that has been merged away")
        ids = list(dict.fromkeys(segment_ids))
        if not ids:
            raise _invalid("segmentIds must not be empty")
        segs = list(self.s.scalars(select(TranscriptSegment).where(TranscriptSegment.id.in_(ids))))
        if len(segs) != len(ids) or any(seg.speaker_id != sp.id for seg in segs):
            raise _invalid("Every segment to split off must currently belong to this speaker")

        used = [int(x.label) for x in self.list(sp.recording_id) if x.label.isdigit()]
        new = Speaker(recording_id=sp.recording_id, label=str(max(used, default=-1) + 1))
        self.s.add(new)
        self.s.flush()
        now = utc_now()
        for seg in segs:
            seg.speaker_id = new.id
            seg.speaker_confidence = None
            seg.updated_at = now
        self.s.flush()
        return new
