"""Tests for the `diarize` job handler, segment-speaker alignment and process isolation.

The fake diarizer factories below are module-level classes on purpose: the handler runs the
diarizer in a `spawn`ed child process, which re-imports this module and needs to unpickle them
by reference (closures/lambdas would not pickle).
"""

import os
import time
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import select

from app.audio import storage
from app.core.errors import EngineError
from app.database.engine import init_database, session_scope
from app.database.models import Recording, Speaker, SpeakerRoleAssignment, TranscriptSegment
from app.database.repositories.model_registry import ModelRegistryRepo
from app.database.repositories.projects import ProjectsRepo
from app.database.repositories.speakers import SpeakersRepo
from app.diarization import handlers as diarization_handlers
from app.diarization.diarizer import SpeakerTurn
from app.diarization.handlers import (
    _run_diarizer_isolated,
    assign_segments,
    cleanup_diarize,
    make_diarize_handler,
)
from app.model_registry import catalog
from app.processing.context import JobContext
from tests.conftest import RATE, _tone_wav

# ---- fake diarizers (module-level so the spawned child can unpickle them) ----


class OneSpeakerDiarizer:
    def __init__(self, vad, seg, emb):
        for p in (vad, seg, emb):
            assert Path(p).is_file(), p

    def process(self, pcm):
        return [SpeakerTurn(0, 10000, "0")]


class TwoSpeakerDiarizer:
    def __init__(self, vad, seg, emb):
        pass

    def process(self, pcm):
        return [SpeakerTurn(0, 2000, "0"), SpeakerTurn(2000, 4000, "1")]


class SilentDiarizer:
    def __init__(self, vad, seg, emb):
        pass

    def process(self, pcm):
        return []


class HardExitDiarizer:
    """Simulates sherpa-onnx's native exit(255): no exception, no cleanup, the process is just gone."""

    def __init__(self, vad, seg, emb):
        pass

    def process(self, pcm):
        os._exit(255)


class RaisingDiarizer:
    def __init__(self, vad, seg, emb):
        raise ValueError("invalid speaker diarization config")

    def process(self, pcm):  # pragma: no cover
        return []


class HangingDiarizer:
    def __init__(self, vad, seg, emb):
        pass

    def process(self, pcm):
        time.sleep(120)
        return []


class EchoLengthDiarizer:
    """Returns a turn whose end encodes the PCM length, proving the audio reached the child intact."""

    def __init__(self, vad, seg, emb):
        pass

    def process(self, pcm):
        return [SpeakerTurn(0, int(pcm.size), str(pcm.dtype))]


# ---- environment ----

_MODEL_ROWS = [
    ("vad", catalog.VAD_MODELS["silero"].name, "models/vad/silero-1.0.0", "silero_vad.onnx"),
    (
        "diarization",
        catalog.DIARIZATION_MODELS["pyannote-segmentation"].name,
        "models/diarization/pyannote-segmentation-1.0.0",
        "model.onnx",
    ),
    (
        "diarization",
        catalog.DIARIZATION_MODELS["3dspeaker-embedding"].name,
        "models/diarization/3dspeaker-embedding-1.0.0",
        "3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx",
    ),
]


def _build_env(tmp_path, *, skip_model: str | None = None, segments=((0, 1000), (2500, 3500))):
    eng = init_database(tmp_path)
    with session_scope(eng) as s:
        pid = ProjectsRepo(s).create("p", None).id
        for kind, name, rel, file_name in _MODEL_ROWS:
            if name == skip_model:
                continue
            ModelRegistryRepo(s).create(
                kind=kind,
                name=name,
                version="1.0.0",
                path=rel,
                sha256="0" * 64,
                size_bytes=1,
                licence="MIT",
                status="installed",
            )
            (tmp_path / rel).mkdir(parents=True, exist_ok=True)
            (tmp_path / rel / file_name).write_bytes(b"fake onnx")
            (tmp_path / rel / "manifest.json").write_text("{}", encoding="utf-8")
        rec = Recording(
            project_id=pid,
            source="import",
            original_path="",
            file_name="a.wav",
            format="wav",
            codec="pcm_s16le",
            duration_ms=4000,
            sample_rate=RATE,
            channels=1,
            size_bytes=0,
            status="processed",
        )
        s.add(rec)
        s.flush()
        rel = storage.original_rel_path(pid, rec.id, ".wav")
        rec.original_path = rel
        recording_id = rec.id
        for i, (a, b) in enumerate(segments):
            s.add(TranscriptSegment(recording_id=recording_id, seq=i, start_ms=a, end_ms=b, original_text=f"s{i}"))

    _tone_wav(tmp_path / rel, ms=4000)

    ctx = JobContext(
        job_id="job-1",
        project_id=pid,
        params={"recordingId": recording_id},
        db=eng,
        data_dir=tmp_path,
        progress=lambda fraction, stage=None: None,
        check_cancelled=lambda: None,
    )
    return ctx, recording_id, eng


@pytest.fixture
def env(tmp_path):
    ctx, recording_id, eng = _build_env(tmp_path)
    yield ctx, recording_id
    eng.dispose()


def _speakers(ctx, recording_id):
    with session_scope(ctx.db) as s:
        return SpeakersRepo(s).list(recording_id)


def _segments(ctx, recording_id):
    with session_scope(ctx.db) as s:
        q = select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id)
        return list(s.scalars(q.order_by(TranscriptSegment.seq)))


# ---- assign_segments ----


def _seg(start_ms, end_ms):
    return TranscriptSegment(
        recording_id="r", seq=0, start_ms=start_ms, end_ms=end_ms, original_text="x", is_overlap=False
    )


def test_assign_segments_single_speaker_no_overlap_flags():
    turns = [SpeakerTurn(0, 10000, "0")]
    speaker_for_label = {"0": "spk-0"}
    segs = [_seg(1000, 3000), _seg(5000, 8000)]
    assign_segments(turns, segs, speaker_for_label)
    assert all(s.speaker_id == speaker_for_label["0"] for s in segs)
    assert all(not s.is_overlap for s in segs)
    assert all(s.speaker_confidence == pytest.approx(1.0) for s in segs)


def test_assign_segments_flags_overlap_when_two_turns_each_cover_20pct():
    turns = [SpeakerTurn(0, 2500, "0"), SpeakerTurn(1500, 4000, "1")]  # overlap 1500-2500
    seg = _seg(0, 4000)  # turn0 covers 2500 (62%), turn1 covers 2500 (62%)
    assign_segments(turns, [seg], {"0": "a", "1": "b"})
    assert seg.is_overlap is True
    assert seg.speaker_id == "a"  # tie -> first speaker in turn order
    assert seg.speaker_confidence == pytest.approx(0.625)


def test_assign_segments_no_overlap_flag_when_second_turn_covers_under_20pct():
    turns = [SpeakerTurn(0, 3300, "0"), SpeakerTurn(3300, 5000, "1")]
    seg = _seg(0, 4000)  # turn1 covers 700ms = 17.5%
    assign_segments(turns, [seg], {"0": "a", "1": "b"})
    assert seg.is_overlap is False
    assert seg.speaker_id == "a"
    assert seg.speaker_confidence == pytest.approx(3300 / 4000)


def test_assign_segments_overlap_threshold_is_inclusive_at_exactly_20pct():
    turns = [SpeakerTurn(0, 800, "0"), SpeakerTurn(800, 4000, "1")]
    seg = _seg(0, 4000)  # turn0 covers exactly 20%
    assign_segments(turns, [seg], {"0": "a", "1": "b"})
    assert seg.is_overlap is True
    assert seg.speaker_id == "b"


def test_assign_segments_picks_largest_overlap():
    turns = [SpeakerTurn(0, 1000, "0"), SpeakerTurn(1000, 5000, "1")]
    seg = _seg(500, 4500)
    assign_segments(turns, [seg], {"0": "a", "1": "b"})
    assert seg.speaker_id == "b"
    assert seg.speaker_confidence == pytest.approx(3500 / 4000)


def test_assign_segments_same_speaker_split_turns_are_not_an_overlap():
    # One speaker pausing mid-segment yields two turns with the same label: not two speakers.
    turns = [SpeakerTurn(0, 1800, "0"), SpeakerTurn(2200, 4000, "0")]
    seg = _seg(0, 4000)
    assign_segments(turns, [seg], {"0": "a"})
    assert seg.is_overlap is False
    assert seg.speaker_id == "a"
    assert seg.speaker_confidence == pytest.approx(3600 / 4000)


def test_assign_segments_uncovered_segment_keeps_no_speaker():
    seg = _seg(5000, 6000)
    seg.speaker_id = "stale"
    seg.speaker_confidence = 0.5
    seg.is_overlap = True
    assign_segments([SpeakerTurn(0, 4000, "0")], [seg], {"0": "a"})
    assert seg.speaker_id is None
    assert seg.speaker_confidence is None
    assert seg.is_overlap is False


def test_assign_segments_zero_length_segment_gets_no_speaker():
    seg = _seg(1000, 1000)
    assign_segments([SpeakerTurn(0, 4000, "0")], [seg], {"0": "a"})
    assert seg.speaker_id is None


# ---- handler ----


def test_diarize_handler_single_speaker_assigns_every_segment(env):
    ctx, recording_id = env
    result = make_diarize_handler(OneSpeakerDiarizer)(ctx)
    assert result == {"recordingId": recording_id, "speakerCount": 1}

    speakers = _speakers(ctx, recording_id)
    assert len(speakers) == 1
    segs = _segments(ctx, recording_id)
    assert all(s.speaker_id == speakers[0].id for s in segs)
    assert all(not s.is_overlap for s in segs)


def test_diarize_handler_two_speakers(env):
    ctx, recording_id = env
    make_diarize_handler(TwoSpeakerDiarizer)(ctx)
    by_label = {sp.label: sp.id for sp in _speakers(ctx, recording_id)}
    assert set(by_label) == {"0", "1"}
    segs = _segments(ctx, recording_id)
    assert [s.speaker_id for s in segs] == [by_label["0"], by_label["1"]]


def test_diarize_handler_rerun_does_not_duplicate_speakers(env):
    ctx, recording_id = env
    handler = make_diarize_handler(TwoSpeakerDiarizer)
    handler(ctx)
    first = _speakers(ctx, recording_id)
    ctx.params["replace"] = True
    handler(ctx)
    second = _speakers(ctx, recording_id)
    assert len(second) == len(first) == 2
    # the old rows were replaced, and every segment points at a current speaker
    assert {sp.id for sp in second}.isdisjoint({sp.id for sp in first})
    current = {sp.id for sp in second}
    assert all(s.speaker_id in current for s in _segments(ctx, recording_id))


def test_diarize_handler_rerun_with_fewer_speakers_leaves_no_stale_rows(env):
    ctx, recording_id = env
    make_diarize_handler(TwoSpeakerDiarizer)(ctx)
    ctx.params["replace"] = True
    make_diarize_handler(OneSpeakerDiarizer)(ctx)
    speakers = _speakers(ctx, recording_id)
    assert len(speakers) == 1
    assert all(s.speaker_id == speakers[0].id for s in _segments(ctx, recording_id))


def test_diarize_handler_maps_child_process_crash_to_diarization_failed(env):
    ctx, recording_id = env
    make_diarize_handler(OneSpeakerDiarizer)(ctx)
    before = [sp.id for sp in _speakers(ctx, recording_id)]

    ctx.params["replace"] = True
    with pytest.raises(EngineError) as e:
        make_diarize_handler(HardExitDiarizer)(ctx)
    assert e.value.code == "DIARIZATION_FAILED"
    assert e.value.message == "The diarization model crashed; it may be corrupted or incompatible"
    # this (test) process survived, and the previous diarization is intact
    assert [sp.id for sp in _speakers(ctx, recording_id)] == before


def test_diarize_handler_maps_child_exception_to_diarization_failed(env, caplog):
    """The child's exception repr (paths, exception types) is logged, never put in the user-facing message."""
    ctx, recording_id = env
    with caplog.at_level("ERROR", logger="app.diarization.handlers"), pytest.raises(EngineError) as e:
        make_diarize_handler(RaisingDiarizer)(ctx)
    assert e.value.code == "DIARIZATION_FAILED"
    assert e.value.message == "The diarization model crashed; it may be corrupted or incompatible"
    assert "invalid speaker diarization config" not in e.value.message
    assert "invalid speaker diarization config" in caplog.text
    assert _speakers(ctx, recording_id) == []


def test_diarize_handler_silent_audio_fails_with_no_speech_and_keeps_old_speakers(env):
    ctx, recording_id = env
    make_diarize_handler(TwoSpeakerDiarizer)(ctx)
    before = [sp.id for sp in _speakers(ctx, recording_id)]
    ctx.params["replace"] = True
    with pytest.raises(EngineError) as e:
        make_diarize_handler(SilentDiarizer)(ctx)
    assert e.value.code == "NO_SPEECH"
    assert [sp.id for sp in _speakers(ctx, recording_id)] == before


@pytest.mark.parametrize(
    "missing",
    [
        catalog.VAD_MODELS["silero"].name,
        catalog.DIARIZATION_MODELS["pyannote-segmentation"].name,
        catalog.DIARIZATION_MODELS["3dspeaker-embedding"].name,
    ],
)
def test_diarize_handler_raises_model_not_installed_naming_the_missing_model(tmp_path, missing):
    ctx, recording_id, eng = _build_env(tmp_path, skip_model=missing)
    try:
        with pytest.raises(EngineError) as e:
            make_diarize_handler(OneSpeakerDiarizer)(ctx)
        assert e.value.code == "MODEL_NOT_INSTALLED"
        assert missing in e.value.message
    finally:
        eng.dispose()


def test_diarize_handler_rejects_model_path_outside_models_dir(env):
    ctx, recording_id = env
    with session_scope(ctx.db) as s:
        m = ModelRegistryRepo(s).find_by_kind_and_name("vad", catalog.VAD_MODELS["silero"].name)
        m.path = "../outside"
    with pytest.raises(EngineError) as e:
        make_diarize_handler(OneSpeakerDiarizer)(ctx)
    assert e.value.code == "MODEL_PACKAGE_INVALID"


def test_diarize_handler_rejects_model_dir_without_a_single_onnx_file(env):
    ctx, recording_id = env
    rel = "models/diarization/pyannote-segmentation-1.0.0"
    (Path(ctx.data_dir) / rel / "model.onnx").unlink()
    with pytest.raises(EngineError) as e:
        make_diarize_handler(OneSpeakerDiarizer)(ctx)
    assert e.value.code == "MODEL_PACKAGE_INVALID"


def test_diarize_handler_fails_clearly_on_corrupt_audio(env):
    ctx, recording_id = env
    with session_scope(ctx.db) as s:
        rel = s.get(Recording, recording_id).original_path
    (Path(ctx.data_dir) / rel).write_bytes(b"this is not audio")
    with pytest.raises(EngineError) as e:
        make_diarize_handler(OneSpeakerDiarizer)(ctx)
    assert e.value.code == "CORRUPT_FILE"


def test_diarize_handler_prefers_enhanced_audio_when_present(env, monkeypatch):
    ctx, recording_id = env
    with session_scope(ctx.db) as s:
        rec = s.get(Recording, recording_id)
        enhanced_rel = storage.enhanced_rel_path(rec.project_id, recording_id)
        rec.enhanced_path = enhanced_rel
    _tone_wav(Path(ctx.data_dir) / enhanced_rel, ms=1000)

    decoded: list[Path] = []
    real_decode = diarization_handlers.decode_to_pcm

    def spy(path, sample_rate=16000):
        decoded.append(Path(path))
        return real_decode(path, sample_rate)

    monkeypatch.setattr(diarization_handlers, "decode_to_pcm", spy)
    make_diarize_handler(OneSpeakerDiarizer)(ctx)
    assert decoded == [storage.resolve_inside(ctx.data_dir, enhanced_rel)]


def test_diarize_handler_unknown_recording_is_not_found(env):
    ctx, recording_id = env
    ctx.params["recordingId"] = "does-not-exist"
    with pytest.raises(EngineError) as e:
        make_diarize_handler(OneSpeakerDiarizer)(ctx)
    assert e.value.code == "NOT_FOUND"


def _add_user_work(ctx, recording_id):
    """Rename speaker "0", confirm a role on it, and hand-reassign segment 1 to it."""
    with session_scope(ctx.db) as s:
        repo = SpeakersRepo(s)
        sp0 = next(sp for sp in repo.list(recording_id) if sp.label == "0")
        repo.rename(sp0.id, "Tower")
        s.add(SpeakerRoleAssignment(speaker_id=sp0.id, role="pilot", source="user", is_confirmed=True))
        q = select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id, TranscriptSegment.seq == 1)
        repo.reassign_segment(s.scalars(q).one().id, sp0.id)
        return sp0.id


def _role_rows(ctx):
    with session_scope(ctx.db) as s:
        return [(r.speaker_id, r.role, r.is_confirmed) for r in s.scalars(select(SpeakerRoleAssignment))]


def test_diarize_handler_refuses_already_diarized_without_replace_and_keeps_user_work(env):
    ctx, recording_id = env
    make_diarize_handler(TwoSpeakerDiarizer)(ctx)
    sp0 = _add_user_work(ctx, recording_id)
    before = sorted(sp.id for sp in _speakers(ctx, recording_id))

    with pytest.raises(EngineError) as e:
        make_diarize_handler(OneSpeakerDiarizer)(ctx)
    assert e.value.code == "ALREADY_DIARIZED"
    assert e.value.data == {
        "speakerCount": 2,
        "confirmedRoles": 1,
        "renamedSpeakers": 1,
        "mergedSpeakers": 0,
        "reassignedSegments": 1,
    }
    assert sorted(sp.id for sp in _speakers(ctx, recording_id)) == before
    assert _role_rows(ctx) == [(sp0, "pilot", True)]


def test_diarize_handler_with_replace_discards_user_work(env):
    ctx, recording_id = env
    make_diarize_handler(TwoSpeakerDiarizer)(ctx)
    _add_user_work(ctx, recording_id)
    ctx.params["replace"] = True
    assert make_diarize_handler(OneSpeakerDiarizer)(ctx)["speakerCount"] == 1
    speakers = _speakers(ctx, recording_id)
    assert [sp.display_name for sp in speakers] == [None]
    assert _role_rows(ctx) == []
    assert all(s.speaker_confidence is not None for s in _segments(ctx, recording_id))


def test_diarize_handler_race_guard_refuses_speakers_created_while_child_ran(env, monkeypatch):
    """No speakers when the job starts, but some appear while the child runs: never delete them."""
    ctx, recording_id = env
    real = diarization_handlers._run_diarizer_isolated

    def run_then_concurrent_diarize(*a, **k):
        turns = real(*a, **k)
        with session_scope(ctx.db) as s:
            SpeakersRepo(s).create_from_turns(recording_id, {"7"})
        return turns

    monkeypatch.setattr(diarization_handlers, "_run_diarizer_isolated", run_then_concurrent_diarize)
    with pytest.raises(EngineError) as e:
        make_diarize_handler(TwoSpeakerDiarizer)(ctx)
    assert e.value.code == "ALREADY_DIARIZED"
    assert [sp.label for sp in _speakers(ctx, recording_id)] == ["7"]


def test_diarize_handler_race_guard_refuses_edits_made_while_child_ran_even_with_replace(env, monkeypatch):
    """`replace: true` confirms discarding the work the user saw, not a rename made mid-run."""
    ctx, recording_id = env
    make_diarize_handler(TwoSpeakerDiarizer)(ctx)
    before = sorted(sp.id for sp in _speakers(ctx, recording_id))
    real = diarization_handlers._run_diarizer_isolated

    def run_then_user_renames(*a, **k):
        turns = real(*a, **k)
        with session_scope(ctx.db) as s:
            SpeakersRepo(s).rename(before[0], "Renamed mid-run")
        return turns

    monkeypatch.setattr(diarization_handlers, "_run_diarizer_isolated", run_then_user_renames)
    ctx.params["replace"] = True
    with pytest.raises(EngineError) as e:
        make_diarize_handler(OneSpeakerDiarizer)(ctx)
    assert e.value.code == "ALREADY_DIARIZED"
    assert e.value.data["renamedSpeakers"] == 1
    assert sorted(sp.id for sp in _speakers(ctx, recording_id)) == before


def test_cleanup_diarize_is_a_no_op(env):
    ctx, recording_id = env
    make_diarize_handler(OneSpeakerDiarizer)(ctx)
    cleanup_diarize(ctx, recording_id)
    cleanup_diarize(ctx, None)
    assert len(_speakers(ctx, recording_id)) == 1


# ---- _run_diarizer_isolated directly ----


def _paths(tmp_path):
    return tmp_path / "v.onnx", tmp_path / "s.onnx", tmp_path / "e.onnx"


def test_isolated_run_returns_turns_and_passes_pcm_intact(tmp_path):
    pcm = np.zeros(12345, dtype=np.float32)
    turns = _run_diarizer_isolated(EchoLengthDiarizer, *_paths(tmp_path), pcm, timeout_s=60)
    assert turns == [SpeakerTurn(0, 12345, "float32")]


def test_isolated_run_times_out_and_kills_a_hung_child(tmp_path):
    started = time.monotonic()
    with pytest.raises(EngineError) as e:
        _run_diarizer_isolated(HangingDiarizer, *_paths(tmp_path), np.zeros(10, np.float32), timeout_s=3)
    assert e.value.code == "DIARIZATION_FAILED"
    assert time.monotonic() - started < 30


class _Cancelled(Exception):
    pass


def test_isolated_run_honours_cancellation_and_kills_the_child(tmp_path):
    calls = {"n": 0}

    def check():
        calls["n"] += 1
        if calls["n"] >= 2:
            raise _Cancelled()

    started = time.monotonic()
    with pytest.raises(_Cancelled):
        _run_diarizer_isolated(
            HangingDiarizer, *_paths(tmp_path), np.zeros(10, np.float32), timeout_s=60, check_cancelled=check
        )
    assert time.monotonic() - started < 30


def test_speaker_rows_survive_only_in_one_transaction(env, monkeypatch):
    """A failure while writing the new speakers must roll back the delete of the old ones."""
    ctx, recording_id = env
    make_diarize_handler(TwoSpeakerDiarizer)(ctx)
    before = sorted(sp.id for sp in _speakers(ctx, recording_id))

    def boom(*a, **k):
        raise RuntimeError("simulated failure mid-write")

    monkeypatch.setattr(diarization_handlers, "assign_segments", boom)
    ctx.params["replace"] = True
    with pytest.raises(RuntimeError):
        make_diarize_handler(OneSpeakerDiarizer)(ctx)
    assert sorted(sp.id for sp in _speakers(ctx, recording_id)) == before
    with session_scope(ctx.db) as s:
        assert len(list(s.scalars(select(Speaker).where(Speaker.recording_id == recording_id)))) == 2


def test_isolated_run_contains_real_sherpa_onnx_native_exit(tmp_path):
    """The real failure mode, not a fake: a valid-but-wrong-kind ONNX graph makes sherpa-onnx's
    native code call exit(255) in SileroVadModelConfig loading. The parent must survive it."""
    onnx = pytest.importorskip("onnx")
    pytest.importorskip("sherpa_onnx")
    from onnx import TensorProto, helper

    from app.diarization.diarizer import make_diarizer

    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])
    graph = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "g", [x], [y])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8  # loadable by the bundled onnxruntime, so the native code gets far enough to exit()
    wrong = tmp_path / "wrong.onnx"
    onnx.save(model, wrong)

    with pytest.raises(EngineError) as e:
        _run_diarizer_isolated(make_diarizer, wrong, wrong, wrong, np.zeros(RATE, np.float32), timeout_s=120)
    assert e.value.code == "DIARIZATION_FAILED"
    assert e.value.message == "The diarization model crashed; it may be corrupted or incompatible"


# ---- through the real JobManager wiring ----


def test_diarize_job_via_registry_survives_a_crash_then_succeeds(env):
    """`diarize` is wired in build_job_manager; a hard-exiting diarizer fails only its own job and the
    worker keeps going (the next job runs and completes)."""
    from app.processing.registry import build_job_manager

    ctx, recording_id = env
    events: list[dict] = []
    crashing = build_job_manager(ctx.db, ctx.data_dir, lambda m, p: events.append(p), diarizer_factory=HardExitDiarizer)
    crashing.start()
    try:
        job = crashing.submit("diarize", ctx.project_id, {"recordingId": recording_id}, recording_id=recording_id)
        assert crashing.wait_idle(60)
    finally:
        crashing.stop()
    failed = [j for j in crashing.list() if j["id"] == job["id"]][0]
    assert failed["status"] == "failed"
    assert failed["errorMessage"] == "The diarization model crashed; it may be corrupted or incompatible"

    working = build_job_manager(ctx.db, ctx.data_dir, lambda m, p: None, diarizer_factory=TwoSpeakerDiarizer)
    working.start()
    try:
        job2 = working.submit("diarize", ctx.project_id, {"recordingId": recording_id}, recording_id=recording_id)
        assert working.wait_idle(60)
    finally:
        working.stop()
    done = [j for j in working.list() if j["id"] == job2["id"]][0]
    assert done["status"] == "completed"
    assert len(_speakers(ctx, recording_id)) == 2
