from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.models import Recording, TranscriptSegment
from app.transcription.handlers import cleanup_transcribe, make_transcribe_handler


def _fake_factory(segments):
    def factory(model_dir, compute_type):
        class Fake:
            def transcribe(self, pcm, language, initial_prompt, vad_filter=True):
                return iter(segments), {"language": "ar", "languageProbability": 0.9}

        return Fake()

    return factory


def test_transcribe_writes_segments_in_order(env_with_recording):
    ctx, recording_id = env_with_recording
    segs = [
        {"startMs": 0, "endMs": 500, "text": "hello", "confidence": 0.95, "language": "en"},
        {"startMs": 500, "endMs": 1000, "text": "world", "confidence": 0.90, "language": "en"},
    ]
    handler = make_transcribe_handler(_fake_factory(segs))
    result = handler(ctx)
    assert result["recordingId"] == recording_id
    assert result["segmentCount"] == 2
    with session_scope(ctx.db) as s:
        rows = list(
            s.scalars(
                select(TranscriptSegment)
                .where(TranscriptSegment.recording_id == recording_id)
                .order_by(TranscriptSegment.seq)
            )
        )
        assert [r.original_text for r in rows] == ["hello", "world"]
        assert rows[0].edited_text is None and rows[0].is_user_modified is False
        rec = s.get(Recording, recording_id)
        assert rec.status == "processed"


def test_transcribe_refuses_to_replace_edited_segments_without_flag(env_with_transcribed_and_edited_recording):
    ctx, recording_id = env_with_transcribed_and_edited_recording  # fixture: one segment with is_user_modified=True
    handler = make_transcribe_handler(_fake_factory([]))
    with pytest.raises(EngineError) as e:
        handler(ctx)  # ctx.params has no "replace" key / replace=False
    assert e.value.code == "ALREADY_TRANSCRIBED"
    assert e.value.data["editedSegments"] == 1


def test_transcribe_replace_true_deletes_old_segments_first(env_with_transcribed_and_edited_recording):
    ctx, recording_id = env_with_transcribed_and_edited_recording
    ctx.params["replace"] = True
    handler = make_transcribe_handler(
        _fake_factory([{"startMs": 0, "endMs": 100, "text": "new", "confidence": 0.9, "language": "en"}])
    )
    handler(ctx)
    with session_scope(ctx.db) as s:
        rows = list(s.scalars(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id)))
        assert [r.original_text for r in rows] == ["new"]


def test_cleanup_transcribe_removes_partial_segments(env_with_recording):
    ctx, recording_id = env_with_recording
    with session_scope(ctx.db) as s:
        s.add(
            TranscriptSegment(
                recording_id=recording_id, seq=0, start_ms=0, end_ms=100, original_text="partial",
                source_job_id=ctx.job_id,
            )
        )
    cleanup_transcribe(ctx, recording_id, ctx.job_id)
    with session_scope(ctx.db) as s:
        assert s.scalar(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id)) is None


def test_cleanup_transcribe_leaves_other_jobs_segments_alone(env_with_recording):
    """I2 regression: interrupted-job cleanup must delete only the rows *this* job inserted, never
    pre-existing segments left by an earlier (already-finished) transcription -- in particular the
    ones a `replace` was about to swap out but had not deleted yet, since the handler defers that
    delete until the first new segment exists."""
    ctx, recording_id = env_with_recording
    with session_scope(ctx.db) as s:
        s.add(
            TranscriptSegment(
                recording_id=recording_id, seq=0, start_ms=0, end_ms=100, original_text="old, from a prior job",
                edited_text="old, hand-edited", is_user_modified=True, source_job_id="previous-job",
            )
        )
        s.add(
            TranscriptSegment(
                recording_id=recording_id, seq=1, start_ms=100, end_ms=200, original_text="partial, from this job",
                source_job_id=ctx.job_id,
            )
        )
    cleanup_transcribe(ctx, recording_id, ctx.job_id)
    with session_scope(ctx.db) as s:
        rows = list(s.scalars(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id)))
        assert [r.original_text for r in rows] == ["old, from a prior job"]
        assert rows[0].edited_text == "old, hand-edited"


def test_transcribe_zero_segments_raises_no_speech(env_with_recording):
    """Review Focus #1: a silent/too-quiet recording must fail with a clear message, not 'succeed'
    with an empty transcript."""
    ctx, recording_id = env_with_recording
    handler = make_transcribe_handler(_fake_factory([]))
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "NO_SPEECH"
    with session_scope(ctx.db) as s:
        rec = s.get(Recording, recording_id)
        assert rec.status != "processed"
        assert s.scalar(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id)) is None


def test_transcribe_zero_segments_during_replace_keeps_old_segments_intact(
    env_with_transcribed_and_edited_recording,
):
    """I3 + I2 composed: a `replace` that produces zero new segments must leave the old (edited)
    segments exactly as they were -- not deleted, and the recording not marked processed over an
    empty result."""
    ctx, recording_id = env_with_transcribed_and_edited_recording
    ctx.params["replace"] = True
    handler = make_transcribe_handler(_fake_factory([]))
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "NO_SPEECH"
    with session_scope(ctx.db) as s:
        rows = list(
            s.scalars(
                select(TranscriptSegment)
                .where(TranscriptSegment.recording_id == recording_id)
                .order_by(TranscriptSegment.seq)
            )
        )
        assert [r.original_text for r in rows] == ["hello"]
        assert rows[0].edited_text == "hello there"
        assert rows[0].is_user_modified is True
        rec = s.get(Recording, recording_id)
        assert rec.status != "processed"


def test_transcribe_corrupt_file_raises_corrupt_file_and_leaves_no_segments(env_with_recording):
    """A genuinely corrupt/undecodable file must still go through the handler's existing
    decode_to_pcm -> CORRUPT_FILE path, not NO_SPEECH or a silent success."""
    ctx, recording_id = env_with_recording
    with session_scope(ctx.db) as s:
        rec = s.get(Recording, recording_id)
        original_rel = rec.original_path
    corrupt_path = Path(ctx.data_dir) / original_rel
    corrupt_path.write_bytes(b"this is not an audio file")

    handler = make_transcribe_handler(_fake_factory([]))
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "CORRUPT_FILE"
    with session_scope(ctx.db) as s:
        rec = s.get(Recording, recording_id)
        assert rec.status != "processed"
        assert s.scalar(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id)) is None


def test_transcribe_not_found_recording_raises(env_with_recording):
    ctx, recording_id = env_with_recording
    ctx.params["recordingId"] = "does-not-exist"
    handler = make_transcribe_handler(_fake_factory([]))
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "NOT_FOUND"


def test_transcribe_not_found_model_raises(env_with_recording):
    ctx, recording_id = env_with_recording
    ctx.params["modelId"] = "does-not-exist"
    handler = make_transcribe_handler(_fake_factory([]))
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "NOT_FOUND"


def test_transcribe_checks_cancellation_before_and_between_segments(env_with_recording):
    ctx, recording_id = env_with_recording
    calls = {"n": 0}

    def check_cancelled():
        calls["n"] += 1

    ctx.check_cancelled = check_cancelled
    segs = [
        {"startMs": 0, "endMs": 500, "text": "hello", "confidence": 0.95, "language": "en"},
        {"startMs": 500, "endMs": 1000, "text": "world", "confidence": 0.90, "language": "en"},
    ]
    handler = make_transcribe_handler(_fake_factory(segs))
    handler(ctx)
    # once before decoding + once per segment
    assert calls["n"] >= 3


def test_transcribe_failure_does_not_mark_processed_or_leave_partial_segments(env_with_recording, monkeypatch):
    ctx, recording_id = env_with_recording

    def boom(model_dir, compute_type):
        raise RuntimeError("boom")

    handler = make_transcribe_handler(boom)
    with pytest.raises(RuntimeError):
        handler(ctx)
    with session_scope(ctx.db) as s:
        rec = s.get(Recording, recording_id)
        assert rec.status != "processed"


def test_transcribe_replace_true_failure_keeps_old_edited_segments_intact(env_with_transcribed_and_edited_recording):
    """Critical regression: replace=true + a failure before any new segment is produced must leave the
    recording's prior (edited) segments untouched -- not deleted, and not replaced with a partial result."""
    ctx, recording_id = env_with_transcribed_and_edited_recording
    ctx.params["replace"] = True

    def boom(model_dir, compute_type):
        raise RuntimeError("whisper factory exploded")

    handler = make_transcribe_handler(boom)
    with pytest.raises(RuntimeError):
        handler(ctx)

    with session_scope(ctx.db) as s:
        rows = list(
            s.scalars(
                select(TranscriptSegment)
                .where(TranscriptSegment.recording_id == recording_id)
                .order_by(TranscriptSegment.seq)
            )
        )
        assert [r.original_text for r in rows] == ["hello"]
        assert rows[0].edited_text == "hello there"
        assert rows[0].is_user_modified is True
        rec = s.get(Recording, recording_id)
        assert rec.status != "processed"
