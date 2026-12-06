"""Thin wrapper around faster-whisper.

faster-whisper must never decode audio itself: this module's `decode_to_pcm` is the only path from an
audio file to the raw PCM array `WhisperEngine.transcribe` consumes. Decoding goes through
`app.audio.ffmpeg.popen_ffmpeg` — the codebase's single FFmpeg authority (see `app/audio/peaks.py`,
`app/audio/probe.py`, `app/audio/storage.py`) — never through PyAV or faster-whisper's internal decoder.
"""

import math
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np

from app.audio import ffmpeg
from app.core.errors import EngineError

DECODE_TIMEOUT = 600


def decode_to_pcm(path: Path, sample_rate: int = 16000) -> np.ndarray:
    """Decode an arbitrary audio file to mono f32 PCM at `sample_rate` Hz, via FFmpeg.

    Raises EngineError("CORRUPT_FILE", ...) if FFmpeg exits non-zero or produces no output.
    Raises EngineError("FFMPEG_MISSING", ...) (from `popen_ffmpeg`) if FFmpeg itself is unavailable.
    Raises EngineError("FFMPEG_TIMEOUT", ...) if FFmpeg does not finish within DECODE_TIMEOUT seconds.
    """
    proc = ffmpeg.popen_ffmpeg(["-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(sample_rate), "-"])
    try:
        stdout, stderr = proc.communicate(timeout=DECODE_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        proc.kill()
        proc.wait()
        raise EngineError("FFMPEG_TIMEOUT", f"FFmpeg did not finish within {DECODE_TIMEOUT:.0f} s") from e
    except Exception:
        proc.kill()
        proc.wait()
        raise
    if proc.returncode != 0 or not stdout:
        detail = stderr.decode("utf-8", "replace").strip().splitlines()[-1] if stderr else "no output"
        raise EngineError("CORRUPT_FILE", f"The audio could not be decoded: {detail}")
    return np.frombuffer(stdout, dtype="<f4").astype(np.float32)


def _confidence(avg_logprob: float) -> float:
    """Convert faster-whisper's avg_logprob (a log-probability, <= 0) to a 0..1 confidence score."""
    return min(1.0, max(0.0, math.exp(avg_logprob)))


class WhisperEngine:
    """Wraps a faster-whisper WhisperModel loaded from a local model directory.

    Only multilingual models are ever installed in the model registry (never `.en`-suffixed) — enforced
    by the model catalog, not here — so `language=None`/`"auto"` is supported for Arabic/English
    auto-detection on mixed speech.
    """

    def __init__(self, model_dir: str | Path, compute_type: str = "int8", cpu_threads: int = 4):
        self.model_dir = str(model_dir)
        self.compute_type = compute_type
        self.cpu_threads = cpu_threads
        self._model: Any = None

    @property
    def model(self) -> Any:
        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self.model_dir,
                device="cpu",
                compute_type=self.compute_type,
                cpu_threads=self.cpu_threads,
            )
        return self._model

    def transcribe(
        self,
        pcm_f32: np.ndarray,
        language: str | None,
        initial_prompt: str | None,
        vad_filter: bool = True,
    ) -> tuple[Iterator[dict], dict]:
        """Transcribe PCM audio. Returns (lazy segment iterator, whole-file language info).

        `language=None` or `"auto"` lets faster-whisper auto-detect the spoken language per segment,
        needed for mixed Arabic/English speech. The segment iterator is a generator, not a list, so a
        caller can check cancellation between segments without waiting for the whole file to decode.
        """
        detect_language = None if language in (None, "auto") else language
        segments, info = self.model.transcribe(
            pcm_f32,
            language=detect_language,
            initial_prompt=initial_prompt,
            vad_filter=vad_filter,
        )

        def _segments() -> Iterator[dict]:
            for segment in segments:
                yield {
                    "startMs": round(segment.start * 1000),
                    "endMs": round(segment.end * 1000),
                    "text": segment.text,
                    "confidence": _confidence(segment.avg_logprob),
                    "language": info.language,
                }

        return _segments(), {"language": info.language, "languageProbability": info.language_probability}
