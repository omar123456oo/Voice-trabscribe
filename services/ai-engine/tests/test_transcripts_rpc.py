"""RPC tests for transcription.start and transcripts.list/updateSegment/resetSegment.

Seeds a recording + model + transcript segment directly through the repos (same `init_database`
db file the `engine` subprocess fixture opens), matching test_projects_repo.py's / test_audio_import.py's
style, since there is no RPC-visible path to create a transcript segment without a real Whisper model.
"""

import uuid

from app.database.engine import init_database, session_scope
from app.database.models import Recording, TranscriptSegment
from app.database.repositories.model_registry import ModelRegistryRepo
from app.database.repositories.projects import ProjectsRepo


def _seed(tmp_path, with_segment: bool = True):
    eng = init_database(tmp_path / "data")
    with session_scope(eng) as s:
        pid = ProjectsRepo(s).create("p", None).id
        model_id = ModelRegistryRepo(s).create(
            kind="asr",
            name="fake-model",
            version="1.0.0",
            path="models/asr/fake-model-1.0.0",
            sha256="0" * 64,
            size_bytes=1,
            licence="MIT",
            status="installed",
        ).id
        rec = Recording(
            project_id=pid,
            source="import",
            original_path="",
            file_name="a.wav",
            format="wav",
            codec="pcm_s16le",
            duration_ms=1000,
            sample_rate=16000,
            channels=1,
            size_bytes=0,
            status="imported",
        )
        s.add(rec)
        s.flush()
        recording_id = rec.id
        seg_id = None
        if with_segment:
            seg = TranscriptSegment(
                recording_id=recording_id,
                seq=0,
                start_ms=0,
                end_ms=500,
                original_text="hello",
            )
            s.add(seg)
            s.flush()
            seg_id = seg.id
    eng.dispose()
    return model_id, recording_id, seg_id


def test_update_segment_sets_edited_and_preserves_original(engine, tmp_path):
    _model_id, _recording_id, seg_id = _seed(tmp_path)
    updated = engine.call("transcripts.updateSegment", {"id": seg_id, "editedText": "corrected"})["result"]
    assert updated["editedText"] == "corrected"
    assert updated["originalText"] == "hello"
    assert updated["isUserModified"] is True


def test_reset_segment_clears_edit(engine, tmp_path):
    _model_id, _recording_id, seg_id = _seed(tmp_path)
    engine.call("transcripts.updateSegment", {"id": seg_id, "editedText": "x"})
    reset = engine.call("transcripts.resetSegment", {"id": seg_id})["result"]
    assert reset["editedText"] is None
    assert reset["isUserModified"] is False


def test_transcripts_list_returns_segments_for_recording(engine, tmp_path):
    _model_id, recording_id, seg_id = _seed(tmp_path)
    result = engine.call("transcripts.list", {"recordingId": recording_id})["result"]
    assert [s["id"] for s in result] == [seg_id]
    assert result[0]["originalText"] == "hello"


def test_transcription_start_submits_a_job(engine, tmp_path):
    model_id, recording_id, _seg_id = _seed(tmp_path, with_segment=False)
    result = engine.call(
        "transcription.start", {"recordingId": recording_id, "modelId": model_id, "language": "ar"}
    )["result"]
    assert result["jobType"] == "transcribe"
    assert result["status"] == "queued"


def test_transcription_start_rejects_unknown_recording(engine, tmp_path):
    model_id, _recording_id, _seg_id = _seed(tmp_path, with_segment=False)
    bad = str(uuid.uuid4())
    err = engine.call("transcription.start", {"recordingId": bad, "modelId": model_id, "language": "ar"})["error"]
    assert err["data"]["code"] == "NOT_FOUND"


def test_transcription_start_rejects_unknown_model(engine, tmp_path):
    _model_id, recording_id, _seg_id = _seed(tmp_path, with_segment=False)
    bad = str(uuid.uuid4())
    err = engine.call(
        "transcription.start", {"recordingId": recording_id, "modelId": bad, "language": "ar"}
    )["error"]
    assert err["data"]["code"] == "NOT_FOUND"


def test_transcription_start_rejects_already_transcribed_without_replace(engine, tmp_path):
    """C1 regression: transcription.start itself (not just the background job) must refuse to
    re-transcribe a recording that already has segments, unless `replace: true` is sent, and must
    report how many of the existing segments were hand-edited -- the renderer's replace-confirmation
    dialog depends on this exact RPC error, nested as error.data.data.editedSegments on the wire."""
    model_id, recording_id, seg_id = _seed(tmp_path)
    engine.call("transcripts.updateSegment", {"id": seg_id, "editedText": "edited by hand"})

    resp = engine.call("transcription.start", {"recordingId": recording_id, "modelId": model_id, "language": "ar"})
    assert "result" not in resp
    assert resp["error"]["data"]["code"] == "ALREADY_TRANSCRIBED"
    assert resp["error"]["data"]["data"]["editedSegments"] == 1

    # jobs.list must show no queued/running transcribe job: the refusal happened before submit.
    jobs = engine.call("jobs.list", {})["result"]
    assert not any(j["jobType"] == "transcribe" for j in jobs)


def test_transcription_start_accepts_replace_true_over_existing_segments(engine, tmp_path):
    model_id, recording_id, _seg_id = _seed(tmp_path)
    result = engine.call(
        "transcription.start",
        {"recordingId": recording_id, "modelId": model_id, "language": "ar", "replace": True},
    )["result"]
    assert result["jobType"] == "transcribe"
    assert result["status"] == "queued"
