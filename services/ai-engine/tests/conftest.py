import json
import math
import struct
import subprocess
import sys
import wave
from pathlib import Path

import pytest

ENGINE_DIR = Path(__file__).resolve().parents[1]


class EngineProc:
    """Real engine subprocess speaking JSON-RPC over stdio."""

    def __init__(self, data_dir: Path):
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "app.main", "--data-dir", str(data_dir)],
            cwd=ENGINE_DIR,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )
        self._next_id = 0
        self.notifications: list[dict] = []

    def read_message(self) -> dict:
        line = self.proc.stdout.readline()
        assert line, f"engine closed stdout; stderr={self.proc.stderr.read()}"
        return json.loads(line)

    def send_raw(self, line: str) -> None:
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def call(self, method: str, params: dict | None = None) -> dict:
        self._next_id += 1
        msg = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
        if params is not None:
            msg["params"] = params
        self.send_raw(json.dumps(msg, ensure_ascii=False))
        while True:
            reply = self.read_message()
            if "id" not in reply:
                self.notifications.append(reply)
                continue
            if reply.get("id") == self._next_id:
                return reply

    def wait_notification(self, pred, limit: int = 500) -> dict:
        for n in self.notifications:
            if pred(n):
                return n
        for _ in range(limit):
            msg = self.read_message()
            if "id" not in msg:
                self.notifications.append(msg)
                if pred(msg):
                    return msg
        raise AssertionError("notification not received")

    def close(self) -> int:
        if self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc.stdout.close()
        self.proc.stderr.close()
        return self.proc.returncode


@pytest.fixture
def engine(tmp_path):
    e = EngineProc(tmp_path / "data")
    ready = e.read_message()
    assert ready["method"] == "engine.ready", ready
    yield e
    e.close()


# ---- audio fixtures (generated with the project's FFmpeg) ----
from app.audio import ffmpeg as _ff  # noqa: E402


def _gen(args: list[str]) -> None:
    r = _ff.run_ffmpeg(["-v", "error", "-y", *args], timeout=60)
    assert r.returncode == 0, r.stderr


@pytest.fixture(scope="session")
def audio_fixtures(tmp_path_factory):
    if _ff.locate() is None:
        pytest.skip("FFmpeg not available (run node scripts/fetch-ffmpeg.mjs)")
    d = tmp_path_factory.mktemp("audio fixtures")
    _gen(["-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-ar", "16000", str(d / "tone.wav")])
    _gen(["-i", str(d / "tone.wav"), str(d / "tone.mp3")])
    _gen(["-i", str(d / "tone.wav"), "-c:a", "aac", str(d / "tone.m4a")])
    _gen(["-i", str(d / "tone.wav"), str(d / "tone.flac")])
    _gen(["-f", "lavfi", "-i", "sine=frequency=300:duration=2", "-ar", "44100", "-ac", "2", str(d / "stereo_44k.wav")])
    _gen(["-f", "lavfi", "-i", "testsrc=duration=1:size=64x64", "-c:v", "mpeg4", str(d / "silence_video.mp4")])
    (d / "fake.mp3").write_text("this is not audio", encoding="utf-8")
    (d / "empty.wav").write_bytes(b"")
    (d / "truncated.mp3").write_bytes((d / "tone.mp3").read_bytes()[:300])
    return d


# ---- transcription job fixtures ----

RATE = 16000


def _tone_wav(path: Path, ms: int = 1000, freq: float = 440.0, amp: float = 0.25) -> None:
    n = RATE * ms // 1000
    pcm = b"".join(struct.pack("<h", int(amp * 32767 * math.sin(2 * math.pi * freq * i / RATE))) for i in range(n))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(pcm)


def _build_env_with_recording(tmp_path):
    from app.audio import storage
    from app.database.engine import init_database, session_scope
    from app.database.models import Recording
    from app.database.repositories.model_registry import ModelRegistryRepo
    from app.database.repositories.projects import ProjectsRepo
    from app.processing.context import JobContext

    eng = init_database(tmp_path)
    with session_scope(eng) as s:
        pid = ProjectsRepo(s).create("p", None).id
        model = ModelRegistryRepo(s).create(
            kind="asr",
            name="fake-model",
            version="1.0.0",
            path="models/asr/fake-model-1.0.0",
            sha256="0" * 64,
            size_bytes=1,
            licence="MIT",
            status="installed",
        )
        model_id = model.id
        rec = Recording(
            project_id=pid,
            source="import",
            original_path="",
            file_name="a.wav",
            format="wav",
            codec="pcm_s16le",
            duration_ms=1000,
            sample_rate=RATE,
            channels=1,
            size_bytes=0,
            status="imported",
        )
        s.add(rec)
        s.flush()
        rel = storage.original_rel_path(pid, rec.id, ".wav")
        rec.original_path = rel
        recording_id = rec.id

    _tone_wav(tmp_path / rel)

    ctx = JobContext(
        job_id="job-1",
        project_id=pid,
        params={
            "recordingId": recording_id,
            "modelId": model_id,
            "language": "auto",
            "vocabularyPrompt": None,
            "replace": False,
        },
        db=eng,
        data_dir=tmp_path,
        progress=lambda fraction, stage=None: None,
        check_cancelled=lambda: None,
    )
    return ctx, recording_id, eng


@pytest.fixture
def env_with_recording(tmp_path):
    ctx, recording_id, eng = _build_env_with_recording(tmp_path)
    yield ctx, recording_id
    eng.dispose()


@pytest.fixture
def env_with_transcribed_and_edited_recording(tmp_path):
    from app.database.engine import session_scope
    from app.database.models import TranscriptSegment

    ctx, recording_id, eng = _build_env_with_recording(tmp_path)
    with session_scope(eng) as s:
        s.add(
            TranscriptSegment(
                recording_id=recording_id,
                seq=0,
                start_ms=0,
                end_ms=500,
                original_text="hello",
                edited_text="hello there",
                is_user_modified=True,
            )
        )
    yield ctx, recording_id
    eng.dispose()
