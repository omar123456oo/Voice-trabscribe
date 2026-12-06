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

import numpy as np

from app.core.errors import EngineError

ENCODE_TIMEOUT = 600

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


def popen_ffmpeg(args: list[str], *, input_pipe: bool = False) -> subprocess.Popen:
    """Start ffmpeg for streaming output (stdout=PIPE). With `input_pipe=True`, stdin is piped too."""
    return subprocess.Popen(
        [require().ffmpeg, "-hide_banner", "-loglevel", "error", *args],
        stdin=subprocess.PIPE if input_pipe else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def encode_pcm(pcm: np.ndarray, sample_rate: int, dest_path: Path) -> None:
    """Pipe mono f32le PCM into FFmpeg via stdin, writing a 16-bit PCM WAV at `dest_path`.

    Raises EngineError("CORRUPT_FILE", ...) if FFmpeg exits non-zero.
    Raises EngineError("FFMPEG_MISSING", ...) (from `popen_ffmpeg`) if FFmpeg itself is unavailable.
    Raises EngineError("FFMPEG_TIMEOUT", ...) if FFmpeg does not finish within ENCODE_TIMEOUT seconds.
    """
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    pcm_bytes = np.ascontiguousarray(pcm, dtype=np.float32).tobytes()
    proc = popen_ffmpeg(
        [
            "-f",
            "f32le",
            "-ar",
            str(sample_rate),
            "-ac",
            "1",
            "-i",
            "-",
            "-c:a",
            "pcm_s16le",
            "-f",
            "wav",
            "-y",
            str(dest_path),
        ],
        input_pipe=True,
    )
    try:
        _, stderr = proc.communicate(input=pcm_bytes, timeout=ENCODE_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        proc.kill()
        proc.wait()
        raise EngineError("FFMPEG_TIMEOUT", f"FFmpeg did not finish within {ENCODE_TIMEOUT:.0f} s") from e
    except Exception:
        proc.kill()
        proc.wait()
        raise
    if proc.returncode != 0:
        detail = stderr.decode("utf-8", "replace").strip().splitlines()[-1] if stderr else "no output"
        raise EngineError("CORRUPT_FILE", f"The enhanced audio could not be encoded: {detail}")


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
