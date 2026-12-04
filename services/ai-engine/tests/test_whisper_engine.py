import math
import struct
import subprocess
import wave

import numpy as np
import pytest

from app.transcription import whisper_engine
from app.transcription.whisper_engine import decode_to_pcm

RATE = 16000


def tone(ms: int, freq: float = 440.0, amp: float = 0.25) -> bytes:
    n = RATE * ms // 1000
    return b"".join(struct.pack("<h", int(amp * 32767 * math.sin(2 * math.pi * freq * i / RATE))) for i in range(n))


def _write_wav(path, pcm: bytes, rate: int = RATE, channels: int = 1) -> None:
    with wave.open(str(path), "wb") as f:
        f.setnchannels(channels)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm)


def test_decode_to_pcm_matches_known_tone(tmp_path):
    path = tmp_path / "a.wav"
    _write_wav(path, tone(1000, freq=440.0))  # 1 s @ 16 kHz mono, written directly, no ffmpeg needed for the fixture
    pcm = decode_to_pcm(path, sample_rate=16000)
    assert pcm.dtype == np.float32
    assert 15800 <= len(pcm) <= 16200  # ~1 s of samples, allowing for ffmpeg's own resampler edge behaviour


def test_decode_to_pcm_missing_file_raises_engine_error(tmp_path):
    from app.core.errors import EngineError

    with pytest.raises(EngineError) as e:
        decode_to_pcm(tmp_path / "does-not-exist.wav")
    assert e.value.code == "CORRUPT_FILE"


def test_decode_to_pcm_timeout_raises_engine_error(tmp_path, monkeypatch):
    from app.core.errors import EngineError

    path = tmp_path / "a.wav"
    _write_wav(path, tone(10))

    class FakeProc:
        def communicate(self, timeout=None):
            raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=timeout)

        def kill(self):
            pass

        def wait(self, timeout=None):
            pass

    monkeypatch.setattr(whisper_engine.ffmpeg, "popen_ffmpeg", lambda args: FakeProc())
    with pytest.raises(EngineError) as e:
        decode_to_pcm(path)
    assert e.value.code == "FFMPEG_TIMEOUT"


def test_segment_confidence_from_avg_logprob():
    assert whisper_engine._confidence(avg_logprob=0.0) == pytest.approx(1.0)
    assert 0.0 <= whisper_engine._confidence(avg_logprob=-5.0) <= 0.1
