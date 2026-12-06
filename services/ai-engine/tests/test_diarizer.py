"""Tests for the diarization module.

The real `make_diarizer` needs the multi-hundred-MB sherpa-onnx model files, so it is never run
here (Task 10's non-gating DER script does that). Two layers are tested instead:

* `FakeDiarizer` -- a test-only `DiarizerLike` with canned turns per fixture, the same stand-in
  shape Task 5's handler tests inject through `DiarizerFactory`.
* `SherpaDiarizer` -- the real VAD-trim + diarize + offset-correction wiring, driven by fake
  objects shaped like `sherpa_onnx.VoiceActivityDetector` / `OfflineSpeakerDiarization`.
"""

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pytest

from app.diarization import DiarizerFactory, DiarizerLike, SpeakerTurn
from app.diarization.diarizer import SherpaDiarizer, make_diarizer

SR = 16000

# Canned (start_ms, end_ms, label) turns per synthetic fixture.
_FIXTURE_TURNS: dict[str, list[tuple[int, int, str]]] = {
    "single-speaker": [(500, 2500, "0"), (3000, 5500, "0")],
    "two-speaker": [(500, 2500, "0"), (2600, 4200, "1"), (4300, 5800, "0")],
}


def load_fixture_pcm(name: str) -> np.ndarray:
    """6 s of mono float32 16 kHz audio; tone bursts where the fixture's turns are."""
    pcm = np.zeros(6 * SR, dtype=np.float32)
    t = np.arange(pcm.size) / SR
    for i, (start_ms, end_ms, label) in enumerate(_FIXTURE_TURNS[name]):
        a, b = start_ms * SR // 1000, end_ms * SR // 1000
        freq = 220.0 if label == "0" else 330.0
        pcm[a:b] = 0.3 * np.sin(2 * np.pi * freq * t[a:b] + i)
    return pcm


class FakeDiarizer:
    def __init__(self, fixture: str):
        self.fixture = fixture
        self.calls: list[np.ndarray] = []

    def process(self, pcm: np.ndarray) -> list[SpeakerTurn]:
        self.calls.append(pcm)
        return [SpeakerTurn(s, e, label) for s, e, label in _FIXTURE_TURNS[self.fixture]]


def test_diarize_single_speaker_fixture_returns_one_label():
    turns = FakeDiarizer(fixture="single-speaker").process(load_fixture_pcm("single-speaker"))
    assert len({t.speaker_label for t in turns}) == 1


def test_diarize_two_speaker_fixture_returns_two_labels_no_gaps_exceed_fixture():
    pcm = load_fixture_pcm("two-speaker")
    turns = FakeDiarizer(fixture="two-speaker").process(pcm)
    assert len({t.speaker_label for t in turns}) == 2
    assert all(t.end_ms > t.start_ms for t in turns)
    assert all(0 <= t.start_ms and t.end_ms <= pcm.size * 1000 // SR for t in turns)


def test_fake_satisfies_protocol_and_factory_shape():
    factory: DiarizerFactory = lambda vad, seg, emb: FakeDiarizer("single-speaker")  # noqa: E731
    d: DiarizerLike = factory(Path("v"), Path("s"), Path("e"))
    assert d.process(np.zeros(SR, dtype=np.float32))


def test_speaker_turn_is_frozen():
    t = SpeakerTurn(0, 10, "0")
    with pytest.raises(AttributeError):
        t.start_ms = 5  # type: ignore[misc]


# ---- SherpaDiarizer wiring, against fakes shaped like the sherpa-onnx objects ----


@dataclass
class _SpeechSegment:  # shape of sherpa_onnx.SpeechSegment: start is a sample index
    start: int
    samples: list[float]


@dataclass
class _FakeVad:
    """Reports speech wherever |sample| > 0, like a perfect Silero, in sherpa's queue API."""

    window_size: int = 512
    fed: list[np.ndarray] = field(default_factory=list)
    resets: int = 0
    _queue: list[_SpeechSegment] = field(default_factory=list)

    def reset(self) -> None:
        self.resets += 1
        self.fed.clear()
        self._queue.clear()

    def accept_waveform(self, samples) -> None:
        assert len(samples) <= self.window_size
        self.fed.append(np.asarray(samples))

    def flush(self) -> None:
        pcm = np.concatenate(self.fed) if self.fed else np.zeros(0, dtype=np.float32)
        voiced = np.flatnonzero(np.abs(pcm) > 0)
        if voiced.size:
            a, b = int(voiced[0]), int(voiced[-1]) + 1
            self._queue.append(_SpeechSegment(a, pcm[a:b].tolist()))

    def empty(self) -> bool:
        return not self._queue

    @property
    def front(self) -> _SpeechSegment:
        return self._queue[0]

    def pop(self) -> None:
        self._queue.pop(0)


@dataclass
class _DiarSeg:  # shape of sherpa_onnx.OfflineSpeakerDiarizationSegment: seconds + int speaker
    start: float
    end: float
    speaker: int


class _FakeResult:
    def __init__(self, segs):
        self._segs = segs

    def sort_by_start_time(self):
        return sorted(self._segs, key=lambda s: s.start)


class _FakeSd:
    sample_rate = SR

    def __init__(self, segs):
        self.segs = segs
        self.received: list[np.ndarray] = []

    def process(self, samples):
        self.received.append(np.asarray(samples))
        return _FakeResult(self.segs)


def test_sherpa_diarizer_trims_edges_and_offsets_turns_back():
    pcm = np.zeros(10 * SR, dtype=np.float32)
    pcm[3 * SR : 7 * SR] = 0.5  # speech 3.0 s .. 7.0 s
    vad = _FakeVad()
    sd = _FakeSd([_DiarSeg(1.5, 2.0, 1), _DiarSeg(0.0, 1.5, 0)])  # relative to trimmed audio
    turns = SherpaDiarizer(vad, sd, SR, pad_seconds=0.5).process(pcm)

    # Trimmed to [2.5 s, 7.5 s) with 0.5 s padding.
    assert sd.received[0].size == 5 * SR
    assert sd.received[0].dtype == np.float32
    assert turns == [SpeakerTurn(2500, 4000, "0"), SpeakerTurn(4000, 4500, "1")]
    assert vad.resets == 1


def test_sherpa_diarizer_padding_clamped_to_recording_bounds():
    pcm = np.full(2 * SR, 0.5, dtype=np.float32)  # speech end to end
    sd = _FakeSd([_DiarSeg(0.25, 1.75, 0)])
    turns = SherpaDiarizer(_FakeVad(), sd, SR, pad_seconds=0.5).process(pcm)
    assert sd.received[0].size == 2 * SR
    assert turns == [SpeakerTurn(250, 1750, "0")]


def test_sherpa_diarizer_no_speech_returns_empty_without_diarizing():
    sd = _FakeSd([_DiarSeg(0.0, 1.0, 0)])
    assert SherpaDiarizer(_FakeVad(), sd, SR).process(np.zeros(3 * SR, dtype=np.float32)) == []
    assert sd.received == []


def test_sherpa_diarizer_drops_zero_length_turns():
    pcm = np.full(SR, 0.5, dtype=np.float32)
    sd = _FakeSd([_DiarSeg(0.1, 0.1, 0), _DiarSeg(0.2, 0.9, 1)])
    turns = SherpaDiarizer(_FakeVad(), sd, SR, pad_seconds=0.0).process(pcm)
    assert turns == [SpeakerTurn(200, 900, "1")]


def test_sherpa_diarizer_rejects_sample_rate_mismatch():
    with pytest.raises(ValueError, match="sample rate"):
        SherpaDiarizer(_FakeVad(), _FakeSd([]), 8000)


def test_sherpa_diarizer_rejects_non_mono():
    with pytest.raises(ValueError, match="mono"):
        SherpaDiarizer(_FakeVad(), _FakeSd([]), SR).process(np.zeros((2, SR), dtype=np.float32))


def test_make_diarizer_missing_model_raises_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        make_diarizer(tmp_path / "vad.onnx", tmp_path / "seg.onnx", tmp_path / "emb.onnx")
