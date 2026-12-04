"""Audio validation with ffprobe / ffmpeg."""

import json
from dataclasses import dataclass
from pathlib import Path

from app.audio import ffmpeg
from app.core.errors import EngineError

MIN_DURATION_MS = 100
DECODE_CHECK_SECONDS = 30


@dataclass(frozen=True)
class AudioInfo:
    format: str
    codec: str
    duration_ms: int
    sample_rate: int
    channels: int
    size_bytes: int

    def to_dto(self) -> dict:
        return {
            "format": self.format,
            "codec": self.codec,
            "durationMs": self.duration_ms,
            "sampleRate": self.sample_rate,
            "channels": self.channels,
        }


def _corrupt() -> EngineError:
    return EngineError("CORRUPT_FILE", "The file is damaged or is not an audio file")


def _to_float(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def probe(path: Path) -> AudioInfo:
    """Validate an audio file and return its properties. Raises EngineError with a stable code."""
    path = Path(path)
    if not path.is_file():
        raise EngineError("FILE_NOT_FOUND", "The file does not exist or cannot be opened")
    size = path.stat().st_size
    if size == 0:
        raise EngineError("EMPTY_FILE", "The file is empty")

    r = ffmpeg.run_probe(
        ["-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)], timeout=60
    )
    if r.returncode != 0:
        raise _corrupt()
    try:
        data = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
    except json.JSONDecodeError as e:
        raise _corrupt() from e

    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if audio is None:
        raise EngineError("NOT_AUDIO", "The file contains no audio")

    fmt = data.get("format", {})
    duration = _to_float(audio.get("duration")) or _to_float(fmt.get("duration")) or 0.0
    duration_ms = int(round(duration * 1000))
    if duration_ms < MIN_DURATION_MS:
        raise _corrupt()

    decode = ffmpeg.run_ffmpeg(
        [
            "-v",
            "error",
            "-xerror",
            "-t",
            str(DECODE_CHECK_SECONDS),
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        timeout=120,
    )
    if decode.returncode != 0:
        raise _corrupt()

    names = [n for n in str(fmt.get("format_name", "")).split(",") if n]
    ext = path.suffix.lower().lstrip(".")
    friendly = ext if ext in names else (names[0] if names else ext or "unknown")
    sample_rate = int(_to_float(audio.get("sample_rate")) or 0)
    channels = int(audio.get("channels") or 0)
    if sample_rate <= 0 or channels <= 0:
        raise _corrupt()
    return AudioInfo(
        format=friendly,
        codec=str(audio.get("codec_name") or "unknown"),
        duration_ms=duration_ms,
        sample_rate=sample_rate,
        channels=channels,
        size_bytes=size,
    )
