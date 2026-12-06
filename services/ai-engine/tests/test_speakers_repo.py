"""Tests for SpeakersRepo: create_from_turns, list, rename, merge, reassign_segment, split."""

import pytest
from sqlalchemy import select

from app.core.errors import EngineError
from app.database.engine import init_database, session_scope
from app.database.models import Recording, SpeakerRoleAssignment, TranscriptSegment
from app.database.repositories.projects import ProjectsRepo
from app.database.repositories.speakers import SpeakersRepo, speaker_to_dto


def _add_recording(s, pid: str) -> str:
    rec = Recording(
        project_id=pid,
        source="import",
        original_path="projects/x/a.wav",
        file_name="a.wav",
        duration_ms=10000,
        status="imported",
    )
    s.add(rec)
    s.flush()
    return rec.id


def _add_segment(s, recording_id: str, seq: int, speaker_id: str | None) -> str:
    seg = TranscriptSegment(
        recording_id=recording_id,
        speaker_id=speaker_id,
        seq=seq,
        start_ms=seq * 1000,
        end_ms=seq * 1000 + 900,
        original_text=f"seg {seq}",
        speaker_confidence=0.9 if speaker_id else None,
    )
    s.add(seg)
    s.flush()
    return seg.id


@pytest.fixture
def db(tmp_path):
    eng = init_database(tmp_path)
    with session_scope(eng) as s:
        pid = ProjectsRepo(s).create("p", None).id
        rid = _add_recording(s, pid)
        other_rid = _add_recording(s, pid)
    yield eng, rid, other_rid
    eng.dispose()


def _segments_for(eng, speaker_id: str) -> list[str]:
    with session_scope(eng) as s:
        q = (
            select(TranscriptSegment.id)
            .where(TranscriptSegment.speaker_id == speaker_id)
            .order_by(TranscriptSegment.seq)
        )
        return list(s.scalars(q))


def test_create_from_turns_creates_one_speaker_per_label_and_list_orders_numerically(db):
    eng, rid, _ = db
    with session_scope(eng) as s:
        by_label = SpeakersRepo(s).create_from_turns(rid, {"10", "2", "0"})
        assert set(by_label) == {"0", "2", "10"}
        assert all(sp.recording_id == rid for sp in by_label.values())
    with session_scope(eng) as s:
        assert [sp.label for sp in SpeakersRepo(s).list(rid)] == ["0", "2", "10"]


def test_speaker_to_dto_shape(db):
    eng, rid, _ = db
    with session_scope(eng) as s:
        sp = SpeakersRepo(s).create_from_turns(rid, {"0"})["0"]
        assert speaker_to_dto(sp) == {
            "id": sp.id,
            "recordingId": rid,
            "label": "0",
            "displayName": None,
            "color": None,
            "isMergedInto": None,
        }


def test_rename_sets_and_clears_display_name(db):
    eng, rid, _ = db
    with session_scope(eng) as s:
        sid = SpeakersRepo(s).create_from_turns(rid, {"0"})["0"].id
    with session_scope(eng) as s:
        assert SpeakersRepo(s).rename(sid, "  Tower  ").display_name == "Tower"
    with session_scope(eng) as s:
        assert SpeakersRepo(s).rename(sid, None).display_name is None
    with session_scope(eng) as s:
        assert SpeakersRepo(s).rename(sid, "   ").display_name is None


def test_rename_unknown_speaker_is_not_found(db):
    eng, _, _ = db
    with session_scope(eng) as s, pytest.raises(EngineError) as e:
        SpeakersRepo(s).rename("nope", "x")
    assert e.value.code == "NOT_FOUND"


def test_merge_reassigns_segments_and_marks_merged(db):
    eng, rid, _ = db
    with session_scope(eng) as s:
        sp = SpeakersRepo(s).create_from_turns(rid, {"0", "1"})
        source_id, target_id = sp["1"].id, sp["0"].id
        src_segs = [_add_segment(s, rid, i, source_id) for i in range(3)]
        tgt_segs = [_add_segment(s, rid, i + 3, target_id) for i in range(2)]

    with session_scope(eng) as s:
        SpeakersRepo(s).merge(source_id, target_id)

    assert sorted(_segments_for(eng, target_id)) == sorted(src_segs + tgt_segs)
    assert _segments_for(eng, source_id) == []
    with session_scope(eng) as s:
        speakers = {sp.id: sp for sp in SpeakersRepo(s).list(rid)}
        assert speakers[source_id].is_merged_into == target_id  # source row kept, never deleted
        assert speakers[target_id].is_merged_into is None


def test_merge_leaves_both_speakers_role_assignments_untouched(db):
    """Global Constraints ruling 3 / Review Focus 3: target keeps its role; source's is orphaned, not moved."""
    eng, rid, _ = db
    with session_scope(eng) as s:
        sp = SpeakersRepo(s).create_from_turns(rid, {"0", "1"})
        source_id, target_id = sp["1"].id, sp["0"].id
        s.add(SpeakerRoleAssignment(speaker_id=target_id, role="pilot", source="user", is_confirmed=True))
        s.add(SpeakerRoleAssignment(speaker_id=source_id, role="gci", source="user", is_confirmed=True))

    with session_scope(eng) as s:
        SpeakersRepo(s).merge(source_id, target_id)

    with session_scope(eng) as s:
        roles = {(r.speaker_id, r.role, r.is_confirmed) for r in s.scalars(select(SpeakerRoleAssignment))}
    assert roles == {(target_id, "pilot", True), (source_id, "gci", True)}


@pytest.mark.parametrize("case", ["same", "other_recording", "target_merged", "source_merged"])
def test_merge_rejects_invalid_pairs(db, case):
    eng, rid, other_rid = db
    with session_scope(eng) as s:
        repo = SpeakersRepo(s)
        sp = repo.create_from_turns(rid, {"0", "1", "2"})
        other = repo.create_from_turns(other_rid, {"0"})["0"]
        a, b, c = sp["0"].id, sp["1"].id, sp["2"].id
    with session_scope(eng) as s:
        if case in ("target_merged", "source_merged"):
            SpeakersRepo(s).merge(c, a)
    pairs = {
        "same": (a, a),
        "other_recording": (a, other.id),
        "target_merged": (b, c),
        "source_merged": (c, b),
    }
    with session_scope(eng) as s, pytest.raises(EngineError) as e:
        SpeakersRepo(s).merge(*pairs[case])
    assert e.value.code == "INVALID_PARAMS"


def test_reassign_segment_sets_speaker_and_clears_ai_confidence(db):
    eng, rid, _ = db
    with session_scope(eng) as s:
        sp = SpeakersRepo(s).create_from_turns(rid, {"0", "1"})
        seg_id = _add_segment(s, rid, 0, sp["0"].id)
        new_sid = sp["1"].id
    with session_scope(eng) as s:
        SpeakersRepo(s).reassign_segment(seg_id, new_sid)
    with session_scope(eng) as s:
        seg = s.get(TranscriptSegment, seg_id)
        assert seg.speaker_id == new_sid
        assert seg.speaker_confidence is None


def test_reassign_segment_rejects_speaker_from_another_recording(db):
    eng, rid, other_rid = db
    with session_scope(eng) as s:
        seg_id = _add_segment(s, rid, 0, None)
        other = SpeakersRepo(s).create_from_turns(other_rid, {"0"})["0"].id
    with session_scope(eng) as s, pytest.raises(EngineError) as e:
        SpeakersRepo(s).reassign_segment(seg_id, other)
    assert e.value.code == "INVALID_PARAMS"


def test_reassign_segment_unknown_ids_are_not_found(db):
    eng, rid, _ = db
    with session_scope(eng) as s:
        sid = SpeakersRepo(s).create_from_turns(rid, {"0"})["0"].id
        seg_id = _add_segment(s, rid, 0, None)
    with session_scope(eng) as s, pytest.raises(EngineError) as e:
        SpeakersRepo(s).reassign_segment("nope", sid)
    assert e.value.code == "NOT_FOUND"
    with session_scope(eng) as s, pytest.raises(EngineError) as e:
        SpeakersRepo(s).reassign_segment(seg_id, "nope")
    assert e.value.code == "NOT_FOUND"


def test_split_moves_only_the_given_segments_to_a_new_speaker(db):
    eng, rid, _ = db
    with session_scope(eng) as s:
        sp = SpeakersRepo(s).create_from_turns(rid, {"0", "1"})
        speaker_id = sp["0"].id
        original = [_add_segment(s, rid, i, speaker_id) for i in range(4)]

    with session_scope(eng) as s:
        new_speaker = SpeakersRepo(s).split(speaker_id, segment_ids=[original[0], original[1]])
        new_id, new_label, new_rid = new_speaker.id, new_speaker.label, new_speaker.recording_id

    assert new_id != speaker_id
    assert new_rid == rid
    assert new_label == "2"  # next unused integer label after "0" and "1"
    assert _segments_for(eng, speaker_id) == original[2:]
    assert _segments_for(eng, new_id) == original[:2]
    with session_scope(eng) as s:
        assert list(s.scalars(select(SpeakerRoleAssignment))) == []  # no role assignment created


def test_split_rejects_segments_not_owned_by_the_speaker(db):
    eng, rid, _ = db
    with session_scope(eng) as s:
        sp = SpeakersRepo(s).create_from_turns(rid, {"0", "1"})
        mine = _add_segment(s, rid, 0, sp["0"].id)
        theirs = _add_segment(s, rid, 1, sp["1"].id)
        speaker_id = sp["0"].id
    with session_scope(eng) as s, pytest.raises(EngineError) as e:
        SpeakersRepo(s).split(speaker_id, [mine, theirs])
    assert e.value.code == "INVALID_PARAMS"
    # nothing changed, no new speaker
    assert _segments_for(eng, speaker_id) == [mine]
    with session_scope(eng) as s:
        assert len(SpeakersRepo(s).list(rid)) == 2


def test_split_rejects_empty_and_unknown_segment_ids(db):
    eng, rid, _ = db
    with session_scope(eng) as s:
        speaker_id = SpeakersRepo(s).create_from_turns(rid, {"0"})["0"].id
    for ids in ([], ["does-not-exist"]):
        with session_scope(eng) as s, pytest.raises(EngineError) as e:
            SpeakersRepo(s).split(speaker_id, ids)
        assert e.value.code == "INVALID_PARAMS"


# ---- RPC (real engine subprocess over the same database file) ----


def _seed_rpc(tmp_path):
    eng = init_database(tmp_path / "data")
    with session_scope(eng) as s:
        pid = ProjectsRepo(s).create("p", None).id
        rid = _add_recording(s, pid)
        sp = SpeakersRepo(s).create_from_turns(rid, {"0", "1"})
        a, b = sp["0"].id, sp["1"].id
        segs = [_add_segment(s, rid, i, a) for i in range(3)]
    eng.dispose()
    return rid, a, b, segs


def test_speakers_rpc_round_trip(engine, tmp_path):
    rid, a, b, segs = _seed_rpc(tmp_path)

    listed = engine.call("speakers.list", {"recordingId": rid})["result"]
    assert [x["id"] for x in listed] == [a, b]

    renamed = engine.call("speakers.rename", {"id": a, "displayName": "Tower"})["result"]
    assert renamed["displayName"] == "Tower"

    assert engine.call("speakers.reassignSegment", {"segmentId": segs[0], "speakerId": b})["result"] == {"ok": True}
    seg_dto = engine.call("transcripts.list", {"recordingId": rid})["result"][0]
    assert seg_dto["speakerId"] == b
    assert seg_dto["speakerConfidence"] is None

    split = engine.call("speakers.split", {"speakerId": a, "segmentIds": [segs[1]]})["result"]
    assert split["recordingId"] == rid
    assert split["label"] == "2"

    assert engine.call("speakers.merge", {"sourceId": b, "targetId": a})["result"] == {"ok": True}
    after = {x["id"]: x for x in engine.call("speakers.list", {"recordingId": rid})["result"]}
    assert after[b]["isMergedInto"] == a


def test_speakers_rpc_errors(engine, tmp_path):
    rid, a, b, segs = _seed_rpc(tmp_path)
    err = engine.call("speakers.merge", {"sourceId": a, "targetId": a})["error"]
    assert err["data"]["code"] == "INVALID_PARAMS"
    err = engine.call("speakers.split", {"speakerId": b, "segmentIds": [segs[0]]})["error"]
    assert err["data"]["code"] == "INVALID_PARAMS"
    assert engine.call("speakers.split", {"speakerId": a, "segmentIds": []})["error"]["code"] == -32602
    assert engine.call("speakers.rename", {"id": a, "displayName": 5})["error"]["code"] == -32602
    err = engine.call("speakers.rename", {"id": "nope", "displayName": "x"})["error"]
    assert err["data"]["code"] == "NOT_FOUND"


def test_diarization_start_submits_a_diarize_job(engine, tmp_path):
    eng = init_database(tmp_path / "data")
    with session_scope(eng) as s:
        rid = _add_recording(s, ProjectsRepo(s).create("p", None).id)
    eng.dispose()
    job = engine.call("diarization.start", {"recordingId": rid})["result"]
    assert job["jobType"] == "diarize"
    assert job["recordingId"] == rid
    err = engine.call("diarization.start", {"recordingId": "nope"})["error"]
    assert err["data"]["code"] == "NOT_FOUND"


def _seed_user_work(tmp_path):
    """A diarized recording carrying every kind of user work a re-run would destroy."""
    rid, a, b, segs = _seed_rpc(tmp_path)
    eng = init_database(tmp_path / "data")
    with session_scope(eng) as s:
        repo = SpeakersRepo(s)
        c = repo.create_from_turns(rid, {"2"})["2"].id
        repo.rename(a, "Tower")
        repo.reassign_segment(segs[0], b)
        repo.merge(c, a)
        s.add(SpeakerRoleAssignment(speaker_id=a, role="pilot", source="user", is_confirmed=True))
        s.add(SpeakerRoleAssignment(speaker_id=b, role="gci", source="ai", is_confirmed=False))
    eng.dispose()
    return rid


def test_diarization_start_refuses_already_diarized_without_replace(engine, tmp_path):
    """Re-diarizing replaces every Speaker row (and cascades their role assignments away), so
    diarization.start itself must refuse with counts of the user work at stake unless `replace: true`."""
    rid = _seed_user_work(tmp_path)

    resp = engine.call("diarization.start", {"recordingId": rid})
    assert "result" not in resp
    assert resp["error"]["data"]["code"] == "ALREADY_DIARIZED"
    assert resp["error"]["data"]["data"] == {
        "speakerCount": 3,
        "confirmedRoles": 1,
        "renamedSpeakers": 1,
        "mergedSpeakers": 1,
        "reassignedSegments": 1,
    }
    assert engine.call("diarization.start", {"recordingId": rid, "replace": False})["error"]["data"]["code"] == (
        "ALREADY_DIARIZED"
    )
    # refused before submit: no diarize job was queued
    assert not any(j["jobType"] == "diarize" for j in engine.call("jobs.list", {})["result"])


def test_diarization_start_with_replace_submits_the_job(engine, tmp_path):
    rid = _seed_user_work(tmp_path)
    job = engine.call("diarization.start", {"recordingId": rid, "replace": True})["result"]
    assert job["jobType"] == "diarize"
    assert job["recordingId"] == rid
    assert engine.call("diarization.start", {"recordingId": rid, "replace": "yes"})["error"]["code"] == -32602


def test_user_work_summary_is_none_without_speakers_and_counts_only_this_recording(db):
    eng, rid, other_rid = db
    with session_scope(eng) as s:
        assert SpeakersRepo(s).user_work_summary(rid) is None
        sp = SpeakersRepo(s).create_from_turns(rid, {"0"})["0"]
        other = SpeakersRepo(s).create_from_turns(other_rid, {"0"})["0"]
        _add_segment(s, rid, 0, sp.id)  # AI-aligned: has a confidence, so not a manual reassignment
        s.add(SpeakerRoleAssignment(speaker_id=other.id, role="pilot", source="user", is_confirmed=True))
        SpeakersRepo(s).rename(other.id, "Elsewhere")
    with session_scope(eng) as s:
        assert SpeakersRepo(s).user_work_summary(rid) == {
            "speakerCount": 1,
            "confirmedRoles": 0,
            "renamedSpeakers": 0,
            "mergedSpeakers": 0,
            "reassignedSegments": 0,
        }
