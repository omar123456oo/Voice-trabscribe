"""Speaker diarization over 16 kHz mono float32 PCM, via sherpa-onnx.

Pipeline (`make_diarizer`):

1. Silero VAD (`sherpa_onnx.VoiceActivityDetector`) finds the first and last speech samples.
   It is used only to trim leading/trailing silence, which improves embedding quality on
   recordings with long silent edges. It is not a segmentation source: interior silence is kept.
2. `sherpa_onnx.OfflineSpeakerDiarization` (pyannote segmentation-3.0 + speaker embedding +
   fast clustering) diarizes the trimmed audio and does its own internal segmentation.
3. Its turns (seconds, relative to the trimmed audio) are shifted back into the original
   timeline and converted to integer-millisecond `SpeakerTurn`s.

The API shape used here was checked against the installed sherpa-onnx 2.0.3 bindings
(`help(sherpa_onnx.X)`) and the upstream `python-api-examples/offline-speaker-diarization.py`
and `vad-remove-non-speech-segments-from-file.py` examples.

Like `app.enhancement.denoiser`, this module raises bare `FileNotFoundError`/`ValueError`;
mapping to `EngineError` codes is the job handler's concern (Task 5).
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

DEFAULT_SAMPLE_RATE = 16000

# Silero VAD frame size in samples at 16 kHz (sherpa-onnx's SileroVadModelConfig default).
_VAD_WINDOW_SIZE = 512
# Speech kept on each side of the VAD's first/last speech sample, so onsets/offsets the VAD
# clips slightly are not lost to the embedding model.
_DEFAULT_PAD_SECONDS = 0.25


@dataclass(frozen=True)
class SpeakerTurn:
    """One diarized turn in the original recording's timeline.

    `speaker_label` is an opaque cluster id ("0", "1", ...), never a display name.
    """

    start_ms: int
    end_ms: int
    speaker_label: str


class DiarizerLike(Protocol):
    def process(self, pcm: np.ndarray) -> list[SpeakerTurn]: ...


# (vad_model_path, segmentation_model_path, embedding_model_path) -> diarizer
DiarizerFactory = Callable[[Path, Path, Path], DiarizerLike]


class SherpaDiarizer:
    """VAD edge-trim + diarize + offset correction over already-loaded sherpa-onnx objects.

    `vad` must behave like `sherpa_onnx.VoiceActivityDetector` (`reset`, `accept_waveform`,
    `flush`, `empty`, `front` -> segment with sample-index `start` and `samples`, `pop`).
    `sd` must behave like `sherpa_onnx.OfflineSpeakerDiarization` (`sample_rate`, and `process`
    returning a result whose `sort_by_start_time()` yields segments with `start`/`end` in seconds
    and an int `speaker`). Kept separate from `make_diarizer` so this logic is unit-testable
    without the real model files.
    """

    def __init__(
        self,
        vad: Any,
        sd: Any,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        *,
        window_size: int = _VAD_WINDOW_SIZE,
        pad_seconds: float = _DEFAULT_PAD_SECONDS,
    ):
        if sd.sample_rate != sample_rate:
            raise ValueError(f"diarization model expects sample rate {sd.sample_rate}, got {sample_rate}")
        self._vad = vad
        self._sd = sd
        self._sample_rate = sample_rate
        self._window_size = window_size
        self._pad = int(round(pad_seconds * sample_rate))

    def _speech_bounds(self, pcm: np.ndarray) -> tuple[int, int] | None:
        """[first, last) speech sample indices in `pcm`, or None if the VAD hears no speech."""
        vad = self._vad
        vad.reset()
        first: int | None = None
        last = 0

        def drain() -> None:
            nonlocal first, last
            while not vad.empty():
                seg = vad.front
                if first is None:
                    first = int(seg.start)
                last = max(last, int(seg.start) + len(seg.samples))
                vad.pop()

        for i in range(0, pcm.size, self._window_size):
            vad.accept_waveform(pcm[i : i + self._window_size])
            drain()
        vad.flush()
        drain()
        if first is None or last <= first:
            return None
        return first, last

    def process(self, pcm: np.ndarray) -> list[SpeakerTurn]:
        pcm = np.asarray(pcm, dtype=np.float32)
        if pcm.ndim != 1:
            raise ValueError(f"diarization expects mono 1-D PCM, got shape {pcm.shape}")

        bounds = self._speech_bounds(pcm)
        if bounds is None:
            return []
        start = max(0, bounds[0] - self._pad)
        end = min(pcm.size, bounds[1] + self._pad)
        trimmed = np.ascontiguousarray(pcm[start:end])
        offset_ms = start * 1000 / self._sample_rate

        turns: list[SpeakerTurn] = []
        for seg in self._sd.process(trimmed).sort_by_start_time():
            start_ms = int(round(offset_ms + seg.start * 1000))
            end_ms = int(round(offset_ms + seg.end * 1000))
            if end_ms > start_ms:
                turns.append(SpeakerTurn(start_ms, end_ms, str(seg.speaker)))
        return turns


def make_diarizer(
    vad_model_path: Path,
    segmentation_model_path: Path,
    embedding_model_path: Path,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
) -> DiarizerLike:
    """Load Silero VAD + pyannote segmentation + speaker embedding models into a diarizer.

    The number of speakers is not known up front, so clustering uses sherpa-onnx's
    threshold mode (`num_clusters=-1`) with the upstream example's defaults.
    """
    for p in (vad_model_path, segmentation_model_path, embedding_model_path):
        if not Path(p).is_file():
            raise FileNotFoundError(f"diarization model file not found: {p}")

    import sherpa_onnx  # imported lazily: heavy native module, not needed by the fakes in tests

    vad_config = sherpa_onnx.VadModelConfig(
        silero_vad=sherpa_onnx.SileroVadModelConfig(model=str(vad_model_path), window_size=_VAD_WINDOW_SIZE),
        sample_rate=sample_rate,
    )
    if not vad_config.validate():
        raise ValueError("invalid Silero VAD config")
    vad = sherpa_onnx.VoiceActivityDetector(vad_config, buffer_size_in_seconds=60)

    sd_config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(segmentation_model_path)),
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(embedding_model_path)),
        clustering=sherpa_onnx.FastClusteringConfig(num_clusters=-1, threshold=0.5),
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not sd_config.validate():
        raise ValueError("invalid speaker diarization config")
    sd = sherpa_onnx.OfflineSpeakerDiarization(sd_config)

    return SherpaDiarizer(vad, sd, sample_rate)
