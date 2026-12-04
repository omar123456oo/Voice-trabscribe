"""Locate and run FFmpeg / ffprobe.

Search order: OVI_FFMPEG_DIR, the repository's vendor/ffmpeg/<platform>-x64 (development),
then PATH. Packaged builds pass OVI_FFMPEG_DIR from Electron main.
"""

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import EngineError

EXE = ".exe" if sys.platform == "win32" else ""


@dataclass(frozen=True)
class FfmpegPaths:
    ffmpeg: str
    ffprobe: str


def _repo_vendor_dir() -> Path:
    platform = "win32" if sys.platform == "win32" else "linux"
    return Path(__file__).resolve().parents[4] / "vendor" / "ffmpeg" / f"{platform}-x64"


def _in_dir(d: Path) -> FfmpegPaths | None:
    ff, fp = d / f"ffmpeg{EXE}", d / f"ffprobe{EXE}"
    if ff.is_file() and fp.is_file():
        return FfmpegPaths(str(ff), str(fp))
    return None


def locate() -> FfmpegPaths | None:
    env_dir = os.environ.get("OVI_FFMPEG_DIR")
    if env_dir:
        found = _in_dir(Path(env_dir))
        if found:
            return found
    found = _in_dir(_repo_vendor_dir())
    if found:
        return found
    ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ff and fp:
        return FfmpegPaths(ff, fp)
    return None


def require() -> FfmpegPaths:
    found = locate()
    if found is None:
        raise EngineError("FFMPEG_MISSING", "FFmpeg is not installed, so audio files cannot be read")
    return found


def _run(exe: str, args: list[str], timeout: float) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [exe, "-hide_banner", *args],
            capture_output=True,
            timeout=timeout,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as e:
        raise EngineError("FFMPEG_TIMEOUT", f"FFmpeg did not finish within {timeout:.0f} s") from e


def run_probe(args: list[str], timeout: float = 60) -> subprocess.CompletedProcess:
    return _run(require().ffprobe, args, timeout)


def run_ffmpeg(args: list[str], timeout: float = 600) -> subprocess.CompletedProcess:
    return _run(require().ffmpeg, args, timeout)


def popen_ffmpeg(args: list[str]) -> subprocess.Popen:
    """Start ffmpeg for streaming output (stdout=PIPE)."""
    return subprocess.Popen(
        [require().ffmpeg, "-hide_banner", "-loglevel", "error", *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def version() -> str:
    r = run_probe(["-version"], timeout=15)
    first = r.stdout.decode("utf-8", "replace").splitlines()[0] if r.stdout else ""
    parts = first.split()
    return parts[2] if len(parts) > 2 else first


def status() -> dict:
    if locate() is None:
        return {"available": False}
    try:
        return {"available": True, "version": version()}
    except EngineError:
        return {"available": False}
