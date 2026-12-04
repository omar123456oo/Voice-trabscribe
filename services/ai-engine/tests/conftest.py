import json
import subprocess
import sys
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
