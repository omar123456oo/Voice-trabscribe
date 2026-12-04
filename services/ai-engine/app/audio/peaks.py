"""Waveform peaks: decode to mono 8 kHz 16-bit with FFmpeg and keep the max level per window."""

import json
import os
from array import array
from collections.abc import Callable
from pathlib import Path

from app.audio import ffmpeg
from app.core.errors import EngineError

DECODE_RATE = 8000
SAMPLES_PER_SECOND = 50
WINDOW = DECODE_RATE // SAMPLES_PER_SECOND


def compute(
    path: Path,
    duration_ms: int,
    on_progress: Callable[[float], None] = lambda f: None,
    should_cancel: Callable[[], None] = lambda: None,
) -> list[float]:
    proc = ffmpeg.popen_ffmpeg(
        ["-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(DECODE_RATE), "-f", "s16le", "-"]
    )
    out: list[float] = []
    expected = max(1, duration_ms * DECODE_RATE // 1000)
    read_samples = 0
    pending = b""
    try:
        assert proc.stdout is not None
        while True:
            should_cancel()
            chunk = proc.stdout.read(WINDOW * 2 * 200)
            if not chunk:
                break
            pending += chunk
            usable = len(pending) - (len(pending) % (WINDOW * 2))
            samples = array("h")
            samples.frombytes(pending[:usable])
            pending = pending[usable:]
            for i in range(0, len(samples), WINDOW):
                w = samples[i : i + WINDOW]
                out.append(min(1.0, max(max(w), -min(w)) / 32768))
            read_samples += len(samples)
            on_progress(min(1.0, read_samples / expected))
        if len(pending) >= 2:
            samples = array("h")
            samples.frombytes(pending[: len(pending) - len(pending) % 2])
            out.append(min(1.0, max(max(samples), -min(samples)) / 32768))
        if proc.wait(timeout=60) != 0:
            raise EngineError("CORRUPT_FILE", "The audio could not be decoded")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()
    return [round(x, 4) for x in out]


def write(path: Path, recording_id: str, peaks: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(
        json.dumps({"recordingId": recording_id, "samplesPerSecond": SAMPLES_PER_SECOND, "peaks": peaks}),
        encoding="utf-8",
    )
    os.replace(tmp, path)
