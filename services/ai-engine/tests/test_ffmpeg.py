import os
import stat
from pathlib import Path

import pytest

from app.audio import ffmpeg
from app.core.errors import EngineError

REPO = Path(__file__).resolve().parents[3]
VENDOR = REPO / "vendor" / "ffmpeg" / "linux-x64"


def _fake_tools(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    for name in ("ffmpeg", "ffprobe"):
        p = d / (name + (".exe" if os.name == "nt" else ""))
        p.write_text("#!/bin/sh\necho fake\n")
        p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return d


def test_locate_prefers_env_dir(tmp_path, monkeypatch):
    d = _fake_tools(tmp_path / "custom dir")
    monkeypatch.setenv("OVI_FFMPEG_DIR", str(d))
    found = ffmpeg.locate()
    assert found is not None
    assert Path(found.ffprobe).parent == d


def test_locate_returns_none_when_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("OVI_FFMPEG_DIR", str(tmp_path / "nothing"))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(ffmpeg, "_repo_vendor_dir", lambda: tmp_path / "none")
    assert ffmpeg.locate() is None


def test_run_raises_ffmpeg_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(ffmpeg, "locate", lambda: None)
    with pytest.raises(EngineError) as e:
        ffmpeg.run_probe(["-version"], timeout=5)
    assert e.value.code == "FFMPEG_MISSING"


@pytest.mark.skipif(not VENDOR.is_dir(), reason="vendor ffmpeg not fetched")
def test_version_from_vendor_dir(monkeypatch):
    monkeypatch.setenv("OVI_FFMPEG_DIR", str(VENDOR))
    assert ffmpeg.version().startswith("n8.1")


def test_system_info_reports_ffmpeg(engine):
    info = engine.call("system.info")["result"]
    assert set(info["ffmpeg"]) >= {"available"}
