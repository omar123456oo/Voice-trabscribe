"""Pilot/GCI role suggestion and role assignment persistence.

PLACEHOLDER VOCABULARY. No real Pilot/GCI rule set exists yet (roadmap §6 item 1, owner decision
pending). `PILOT_KEYWORDS` and `GCI_KEYWORDS` are a small demo list so the suggest/confirm flow can
be exercised end to end. Every suggestion is stored unconfirmed (`source="ai"`, `is_confirmed=False`)
and the UI marks it as such until the user confirms or overrides it. Replace these lists with the
real rules once they are defined.
"""

import json
import re
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import EngineError
from app.database.models import Speaker, SpeakerRoleAssignment, TranscriptSegment

PILOT_KEYWORDS: frozenset[str] = frozenset({"wilco", "roger", "copy", "mayday", "request", "inbound"})
GCI_KEYWORDS: frozenset[str] = frozenset({"bogey", "vector", "bullseye", "picture", "intercept", "heading"})
ROLES = ("pilot", "gci", "unknown", "other")

_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def assignment_to_dto(a: SpeakerRoleAssignment) -> dict:
    return {
        "id": a.id,
        "speakerId": a.speaker_id,
        "role": a.role,
        "customRole": a.custom_role,
        "source": a.source,
        "confidence": a.confidence,
        "isConfirmed": a.is_confirmed,
        "createdAt": a.created_at,
    }


def _count(text: str, vocabulary: frozenset[str]) -> dict[str, int]:
    hits: dict[str, int] = {}
    for word in _WORD.findall(text.lower()):
        if word in vocabulary:
            hits[word] = hits.get(word, 0) + 1
    return hits


def suggest_roles(
    recording_id: str,
    segments: Iterable[TranscriptSegment],
    existing_assignments: Iterable[SpeakerRoleAssignment],
) -> list[dict]:
    """One suggestion per speaker that has no confirmed assignment yet.

    A side wins only when its keyword count is > 0 and strictly greater than the other side's;
    otherwise the suggestion is "unknown". Confidence is the winning share of all keyword hits.
    """
    confirmed = {a.speaker_id for a in existing_assignments if a.is_confirmed}
    texts: dict[str, list[str]] = {}
    for seg in segments:
        if seg.recording_id != recording_id or seg.speaker_id is None or seg.speaker_id in confirmed:
            continue
        text = seg.edited_text if seg.edited_text is not None else seg.original_text
        texts.setdefault(seg.speaker_id, []).append(text)

    out: list[dict] = []
    for speaker_id, parts in texts.items():
        text = " ".join(parts)
        pilot = _count(text, PILOT_KEYWORDS)
        gci = _count(text, GCI_KEYWORDS)
        p, g = sum(pilot.values()), sum(gci.values())
        if p > g and p > 0:
            role, confidence = "pilot", p / (p + g)
        elif g > p and g > 0:
            role, confidence = "gci", g / (p + g)
        else:
            role, confidence = "unknown", None
        out.append(
            {
                "speakerId": speaker_id,
                "role": role,
                "confidence": confidence,
                "evidenceJson": json.dumps({"pilot": pilot, "gci": gci, "vocabulary": "placeholder"}),
            }
        )
    return out


class RolesRepo:
    def __init__(self, session: Session):
        self.s = session

    def list_for_recording(self, recording_id: str) -> list[SpeakerRoleAssignment]:
        return list(
            self.s.scalars(
                select(SpeakerRoleAssignment)
                .join(Speaker, Speaker.id == SpeakerRoleAssignment.speaker_id)
                .where(Speaker.recording_id == recording_id)
                .order_by(SpeakerRoleAssignment.created_at)
            )
        )

    def suggest(self, recording_id: str) -> list[SpeakerRoleAssignment]:
        """Insert fresh AI suggestions; previous unconfirmed AI rows for those speakers are replaced."""
        existing = self.list_for_recording(recording_id)
        segments = self.s.scalars(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id))
        suggestions = suggest_roles(recording_id, segments, existing)
        suggested_ids = {x["speakerId"] for x in suggestions}
        for a in existing:
            if a.speaker_id in suggested_ids and a.source == "ai" and not a.is_confirmed:
                self.s.delete(a)
        rows = [
            SpeakerRoleAssignment(
                speaker_id=x["speakerId"],
                role=x["role"],
                source="ai",
                confidence=x["confidence"],
                evidence_json=x["evidenceJson"],
                is_confirmed=False,
            )
            for x in suggestions
        ]
        self.s.add_all(rows)
        self.s.flush()
        return rows

    def confirm(self, assignment_id: str) -> SpeakerRoleAssignment:
        a = self.s.get(SpeakerRoleAssignment, assignment_id) if isinstance(assignment_id, str) else None
        if a is None:
            raise EngineError("NOT_FOUND", "Role assignment not found")
        a.is_confirmed = True
        self.s.flush()
        return a

    def set_by_user(self, speaker_id: str, role: str, custom_role: str | None) -> SpeakerRoleAssignment:
        if role not in ROLES:
            raise EngineError("INVALID_PARAMS", "role must be one of pilot, gci, unknown, other")
        if self.s.get(Speaker, speaker_id) is None:
            raise EngineError("NOT_FOUND", "Speaker not found")
        a = SpeakerRoleAssignment(
            speaker_id=speaker_id,
            role=role,
            custom_role=custom_role if role == "other" else None,
            source="user",
            is_confirmed=True,
        )
        self.s.add(a)
        self.s.flush()
        return a
