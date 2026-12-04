import json
import os
import shutil
import stat
import uuid
from pathlib import Path

import pytest

from app.audio import peaks, storage
from app.audio.probe import probe
from app.core.errors import EngineError
from app.database.engine import init_database, session_scope
from app.database.models import Recording
from app.database.repositories.projects import ProjectsRepo
from app.database.repositories.recordings import RecordingsRepo
from app.processing.context import JobCancelled, JobContext
from app.processing.handlers import import_audio


@pytest.fixture
def env(tmp_path):
    data = tmp_path / "data dir"
    eng = init_database(data)
    with session_scope(eng) as s:
        pid = ProjectsRepo(s).create("p", None).id
    yield eng, data, pid
    eng.dispose()


def make_ctx(eng, data, pid, params, *, cancel_at=None, free=None):
    seen = []

    def progress(f, stage=None):
        seen.append((round(f, 3), stage))

    def check():
        if cancel_at is not None and seen and seen[-1][0] >= cancel_at:
            raise JobCancelled()

    ctx = JobContext(
        job_id=str(uuid.uuid4()),
        project_id=pid,
        params=params,
        db=eng,
        data_dir=data,
        progress=progress,
        check_cancelled=check,
    )
    if free is not None:
        ctx.free_space = free
    return ctx, seen


@pytest.mark.parametrize(
    "name,fmt,codec",
    [
        ("tone.wav", "wav", "pcm_s16le"),
        ("tone.mp3", "mp3", "mp3"),
        ("tone.m4a", "m4a", "aac"),
        ("tone.flac", "flac", "flac"),
    ],
)
def test_probe_each_supported_format(audio_fixtures, name, fmt, codec):
    info = probe(audio_fixtures / name)
    assert info.format == fmt
    assert info.codec == codec
    assert abs(info.duration_ms - 2000) <= 100
    assert info.sample_rate == 16000
    assert info.channels == 1
    assert info.size_bytes == (audio_fixtures / name).stat().st_size


def test_probe_stereo_44k(audio_fixtures):
    info = probe(audio_fixtures / "stereo_44k.wav")
    assert (info.sample_rate, info.channels) == (44100, 2)


@pytest.mark.parametrize(
    "name,code",
    [
        ("fake.mp3", "CORRUPT_FILE"),
        ("empty.wav", "EMPTY_FILE"),
        ("truncated.mp3", "CORRUPT_FILE"),
        ("silence_video.mp4", "NOT_AUDIO"),
        ("missing.wav", "FILE_NOT_FOUND"),
    ],
)
def test_probe_rejects_fake_empty_truncated_and_videoonly(audio_fixtures, name, code):
    with pytest.raises(EngineError) as e:
        probe(audio_fixtures / name)
    assert e.value.code == code


def test_copy_original_is_readonly_and_hash_matches(tmp_path, audio_fixtures):
    import hashlib

    src = audio_fixtures / "tone.wav"
    dst = tmp_path / "out" / "x.wav"
    digest = storage.copy_original(src, dst, lambda done, total: None, lambda: None)
    assert digest == hashlib.sha256(src.read_bytes()).hexdigest()
    assert dst.read_bytes() == src.read_bytes()
    assert not os.access(dst, os.W_OK)
    assert not dst.with_name(dst.name + ".part").exists()


def test_copy_cancel_leaves_no_files(tmp_path, audio_fixtures):
    dst = tmp_path / "out" / "x.wav"

    def cancel():
        raise JobCancelled()

    with pytest.raises(JobCancelled):
        storage.copy_original(audio_fixtures / "tone.wav", dst, lambda d, t: None, cancel)
    assert list((tmp_path / "out").iterdir()) == []


def test_storage_rejects_non_uuid_ids(tmp_path):
    with pytest.raises(ValueError):
        storage.project_dir(tmp_path, "../../etc")


def test_import_job_creates_recording_and_peaks(env, audio_fixtures):
    eng, data, pid = env
    ctx, seen = make_ctx(eng, data, pid, {"sourcePath": str(audio_fixtures / "tone.mp3")})
    result = import_audio(ctx)
    with session_scope(eng) as s:
        rec = s.get(Recording, result["recordingId"])
        assert rec.status == "imported"
        assert rec.file_name == "tone.mp3"
        assert rec.format == "mp3"
        assert abs(rec.duration_ms - 2000) <= 100
        original = data / rec.original_path
    assert original.read_bytes() == (audio_fixtures / "tone.mp3").read_bytes()
    assert not os.access(original, os.W_OK)
    pk = json.loads(storage.peaks_path(data, pid, result["recordingId"]).read_text())
    assert pk["samplesPerSecond"] == peaks.SAMPLES_PER_SECOND
    assert 90 <= len(pk["peaks"]) <= 110
    assert 0.11 < max(pk["peaks"]) < 0.14  # lavfi sine amplitude is 1/8
    assert seen[-1][0] == 1.0
    stages = list(dict.fromkeys(st for _, st in seen if st))
    assert stages == ["validating", "copying", "analysing", "done"]


def test_import_insufficient_disk(env, audio_fixtures):
    eng, data, pid = env
    ctx, _ = make_ctx(eng, data, pid, {"sourcePath": str(audio_fixtures / "tone.wav")}, free=lambda p: 1024)
    with pytest.raises(EngineError) as e:
        import_audio(ctx)
    assert e.value.code == "INSUFFICIENT_DISK"
    with session_scope(eng) as s:
        assert s.query(Recording).count() == 0


def test_import_cancel_removes_row_and_files(env, audio_fixtures):
    eng, data, pid = env
    ctx, _ = make_ctx(eng, data, pid, {"sourcePath": str(audio_fixtures / "tone.wav")}, cancel_at=0.0)
    with pytest.raises(JobCancelled):
        import_audio(ctx)
    with session_scope(eng) as s:
        assert s.query(Recording).count() == 0
    audio_dir = storage.project_dir(data, pid) / "audio"
    assert not audio_dir.exists() or not any(p.is_file() for p in audio_dir.rglob("*"))


def test_import_source_path_with_space_and_arabic(env, audio_fixtures, tmp_path):
    eng, data, pid = env
    src_dir = tmp_path / "مجلد صوت"
    src_dir.mkdir()
    src = src_dir / "تسجيل 1.flac"
    shutil.copy(audio_fixtures / "tone.flac", src)
    ctx, _ = make_ctx(eng, data, pid, {"sourcePath": str(src)})
    result = import_audio(ctx)
    with session_scope(eng) as s:
        assert s.get(Recording, result["recordingId"]).file_name == "تسجيل 1.flac"


def test_recordings_path_never_returns_outside_data_dir(env, audio_fixtures):
    eng, data, pid = env
    ctx, _ = make_ctx(eng, data, pid, {"sourcePath": str(audio_fixtures / "tone.wav")})
    rid = import_audio(ctx)["recordingId"]
    with session_scope(eng) as s:
        repo = RecordingsRepo(s)
        p = repo.file_path(data, rid, "original")
        assert Path(p).resolve().is_relative_to((data / "projects").resolve())
        s.get(Recording, rid).original_path = "../../../etc/passwd"
        s.flush()
        with pytest.raises(EngineError) as e:
            repo.file_path(data, rid, "original")
        assert e.value.code == "NOT_FOUND"


def test_rpc_audio_probe_and_recordings_list(engine, audio_fixtures):
    ok = engine.call("audio.probe", {"path": str(audio_fixtures / "tone.wav")})["result"]
    assert ok["ok"] is True and ok["info"]["sampleRate"] == 16000 and ok["fileName"] == "tone.wav"
    bad = engine.call("audio.probe", {"path": str(audio_fixtures / "fake.mp3")})["result"]
    assert bad["ok"] is False and bad["error"]["code"] == "CORRUPT_FILE"
    pid = engine.call("projects.create", {"name": "x"})["result"]["id"]
    assert engine.call("recordings.list", {"projectId": pid})["result"] == []
    assert stat.S_ISDIR(os.stat(audio_fixtures).st_mode)
