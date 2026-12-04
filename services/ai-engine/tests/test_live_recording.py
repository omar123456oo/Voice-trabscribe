import base64
import math
import os
import stat
import struct
import wave

import pytest

from app.audio.probe import probe
from app.audio.wav import WavAppender, repair_header
from app.core.errors import EngineError, InvalidParams
from app.database.engine import init_database, session_scope
from app.database.models import Recording
from app.database.repositories.projects import ProjectsRepo
from app.recording.live import RECOVERED_NOTE, LiveRecordings, recover_live_recordings

RATE = 16000


def tone(ms: int, freq: float = 440.0, amp: float = 0.25) -> bytes:
    n = RATE * ms // 1000
    return b"".join(struct.pack("<h", int(amp * 32767 * math.sin(2 * math.pi * freq * i / RATE))) for i in range(n))


def test_wav_appender_writes_valid_header(tmp_path):
    p = tmp_path / "a.wav"
    w = WavAppender(p, RATE, 1)
    assert w.append(tone(500), 0) == RATE  # 0.5 s * 16000 * 2 bytes
    w.append(tone(500), 1)
    w.close()
    with wave.open(str(p)) as f:
        assert f.getframerate() == RATE
        assert f.getnchannels() == 1
        assert f.getsampwidth() == 2
        assert f.getnframes() == RATE
    assert probe(p).duration_ms == 1000


def test_append_out_of_order_rejected(tmp_path):
    w = WavAppender(tmp_path / "a.wav", RATE, 1)
    w.append(tone(100), 0)
    with pytest.raises(EngineError) as e:
        w.append(tone(100), 2)
    assert e.value.code == "CHUNK_OUT_OF_ORDER"
    with pytest.raises(InvalidParams):
        w.append(b"\x00", 1)  # odd byte count is not 16-bit PCM
    w.close()


def test_failed_write_rolls_back_partial_chunk(tmp_path, monkeypatch):
    p = tmp_path / "a.wav"
    w = WavAppender(p, RATE, 1)
    w.append(tone(100), 0)
    real_sync = w._sync

    def boom():
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(w, "_sync", boom)
    with pytest.raises(OSError):
        w.append(tone(100), 1)
    monkeypatch.setattr(w, "_sync", real_sync)
    w.append(tone(100), 1)
    w.close()
    assert os.path.getsize(p) == 44 + 2 * RATE * 2 // 10


def test_repair_header_after_crash(tmp_path):
    p = tmp_path / "a.wav"
    w = WavAppender(p, RATE, 1)
    w.append(tone(700), 0)
    w.append(tone(300), 1)
    w._f.close()  # simulate a crash: header still holds placeholder sizes
    with open(p, "ab") as f:
        f.write(b"\x01")  # half a sample written when the process died
    assert repair_header(p) == 1000
    assert os.path.getsize(p) == 44 + RATE * 2
    assert probe(p).duration_ms == 1000


@pytest.fixture
def env(tmp_path):
    eng = init_database(tmp_path)
    with session_scope(eng) as s:
        pid = ProjectsRepo(s).create("p", None).id
    yield eng, tmp_path, pid
    eng.dispose()


def test_finish_live_marks_readonly_and_imported(env):
    eng, data, pid = env
    live = LiveRecordings(eng, data)
    rec = live.start(pid, RATE, 1)
    assert rec["status"] == "recording" and rec["source"] == "live"
    live.append(rec["id"], 0, tone(600))
    live.append(rec["id"], 1, tone(600))
    done = live.finish(rec["id"])
    assert done["status"] == "imported"
    assert done["durationMs"] == 1200
    assert done["format"] == "wav"
    with session_scope(eng) as s:
        r = s.get(Recording, rec["id"])
        path = data / r.original_path
        assert r.sha256 and len(r.sha256) == 64
    assert not os.stat(path).st_mode & stat.S_IWUSR
    assert (data / "projects" / pid / "audio" / "derived" / f"{rec['id']}.peaks.json").is_file()
    with pytest.raises(EngineError) as e:
        live.append(rec["id"], 2, tone(10))
    assert e.value.code == "NOT_RECORDING"


def test_finish_live_fails_check_when_recording_is_corrupt(env, monkeypatch):
    """A recording that does not decode is marked 'failed', not silently 'imported'; the audio is kept."""
    eng, data, pid = env
    import app.recording.live as live_mod

    live = LiveRecordings(eng, data)
    rec = live.start(pid, RATE, 1)
    live.append(rec["id"], 0, tone(300))
    monkeypatch.setattr(live_mod, "probe", lambda path: (_ for _ in ()).throw(EngineError("CORRUPT_FILE", "boom")))
    done = live.finish(rec["id"])
    assert done["status"] == "failed"
    assert done["note"] == "boom"
    with session_scope(eng) as s:
        r = s.get(Recording, rec["id"])
        path = data / r.original_path
    assert path.is_file()  # original audio is never removed, even when the check fails


def test_startup_recovers_live_recording_fails_check_when_corrupt(env, monkeypatch):
    eng, data, pid = env
    import app.recording.live as live_mod

    live = LiveRecordings(eng, data)
    rec = live.start(pid, RATE, 1)
    live.append(rec["id"], 0, tone(800))
    for w in live._open.values():  # crash before closing
        w._f.close()
    monkeypatch.setattr(live_mod, "probe", lambda path: (_ for _ in ()).throw(EngineError("CORRUPT_FILE", "boom")))
    recover_live_recordings(eng, data)
    with session_scope(eng) as s:
        r = s.get(Recording, rec["id"])
        assert r.status == "failed"
        assert r.note == "boom"


def test_discard_live_removes_file_and_row(env):
    eng, data, pid = env
    live = LiveRecordings(eng, data)
    rec = live.start(pid, RATE, 1)
    live.append(rec["id"], 0, tone(100))
    live.discard(rec["id"])
    with session_scope(eng) as s:
        assert s.get(Recording, rec["id"]) is None
    assert not list((data / "projects" / pid / "audio" / "original").iterdir())


def test_finish_empty_recording_is_removed(env):
    eng, data, pid = env
    live = LiveRecordings(eng, data)
    rec = live.start(pid, RATE, 1)
    with pytest.raises(EngineError) as e:
        live.finish(rec["id"])
    assert e.value.code == "EMPTY_RECORDING"
    with session_scope(eng) as s:
        assert s.get(Recording, rec["id"]) is None


def test_start_live_unknown_project(env):
    eng, data, _ = env
    with pytest.raises(EngineError) as e:
        LiveRecordings(eng, data).start("3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11", RATE, 1)
    assert e.value.code == "NOT_FOUND"


def test_startup_recovers_live_recording(env):
    eng, data, pid = env
    live = LiveRecordings(eng, data)
    kept = live.start(pid, RATE, 1)
    live.append(kept["id"], 0, tone(800))
    empty = live.start(pid, RATE, 1)
    for w in live._open.values():  # crash: nothing closed, headers never patched
        w._f.close()
    recover_live_recordings(eng, data)
    with session_scope(eng) as s:
        r = s.get(Recording, kept["id"])
        assert r.status == "recovered"
        assert r.note == RECOVERED_NOTE
        assert r.duration_ms == 800
        assert s.get(Recording, empty["id"]) is None
        path = data / r.original_path
    assert probe(path).duration_ms == 800


def test_rpc_live_recording_roundtrip(engine):
    pid = engine.call("projects.create", {"name": "live"})["result"]["id"]
    rec = engine.call("recordings.start_live", {"projectId": pid, "sampleRate": RATE, "channels": 1})["result"]
    b64 = base64.b64encode(tone(300)).decode()
    r = engine.call("recordings.append", {"recordingId": rec["id"], "seq": 0, "pcm": b64})
    assert r["result"] == {"bytes": RATE * 2 * 300 // 1000}
    bad = engine.call("recordings.append", {"recordingId": rec["id"], "seq": 5, "pcm": b64})
    assert bad["error"]["data"]["code"] == "CHUNK_OUT_OF_ORDER"
    done = engine.call("recordings.finish_live", {"recordingId": rec["id"]})["result"]
    assert done["status"] == "imported" and done["durationMs"] == 300
