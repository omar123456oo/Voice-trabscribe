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
            if reply.get("id") == self._next_id:
                return reply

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
