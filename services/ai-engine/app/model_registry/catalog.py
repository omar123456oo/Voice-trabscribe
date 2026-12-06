"""Catalog of supported models across all four Phase 1-4 kinds, and a hardware-based
ASR recommendation.

Only multilingual Whisper models are listed under ASR_MODELS; English-only (".en")
variants are never added. Each ASR entry corresponds to a public, ungated CTranslate2
conversion of a Whisper checkpoint from a verified MIT-licensed Hugging Face source;
the concrete repo for each key lives in scripts/fetch-models.mjs's REPOS map.

VAD_MODELS, DENOISE_MODELS and DIARIZATION_MODELS (Phase 4) are public, ungated GitHub
release/repo assets fetched the same way -- see scripts/fetch-models.mjs's SOURCES map
for the concrete URL for each key, and that script's ledger comment for the one
candidate substitution this phase needed (DeepFilterNet3's ONNX export is a file
checked into the repo, not a release asset).

Every `ModelSpec.name` below is the same string later passed as the `name` argument to
`ModelRegistryRepo.find_by_kind_and_name(kind, name)` once a package is installed --
i.e. it doubles as the stable catalog key for lookups, not just a display label.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelSpec:
    name: str
    version: str
    licence: str
    min_ram_gb: int
    kind: str


ASR_MODELS: dict[str, ModelSpec] = {
    "small": ModelSpec(name="whisper-small", version="1.0.0", licence="MIT", min_ram_gb=2, kind="asr"),
    "medium": ModelSpec(name="whisper-medium", version="1.0.0", licence="MIT", min_ram_gb=5, kind="asr"),
    "large-v3-turbo": ModelSpec(
        name="whisper-large-v3-turbo", version="1.0.0", licence="MIT", min_ram_gb=6, kind="asr"
    ),
    "large-v3": ModelSpec(name="whisper-large-v3", version="1.0.0", licence="MIT", min_ram_gb=10, kind="asr"),
}

# Silero VAD (MIT), fetched from k2-fsa/sherpa-onnx's public release assets.
VAD_MODELS: dict[str, ModelSpec] = {
    "silero": ModelSpec(name="silero", version="1.0.0", licence="MIT", min_ram_gb=1, kind="vad"),
}

# DeepFilterNet3 ONNX export (dual MIT/Apache-2.0 upstream; recorded here as MIT).
DENOISE_MODELS: dict[str, ModelSpec] = {
    "deepfilternet3": ModelSpec(name="deepfilternet3", version="1.0.0", licence="MIT", min_ram_gb=1, kind="denoise"),
}

# Two separate installable packages, since model_registry rows are one-model-per-row:
# pyannote segmentation-3.0 (sherpa-onnx's own ungated MIT ONNX conversion) and the
# 3D-Speaker ERes2Net speaker-embedding model (Apache-2.0).
DIARIZATION_MODELS: dict[str, ModelSpec] = {
    "pyannote-segmentation": ModelSpec(
        name="pyannote-segmentation", version="1.0.0", licence="MIT", min_ram_gb=1, kind="diarization"
    ),
    "3dspeaker-embedding": ModelSpec(
        name="3dspeaker-embedding", version="1.0.0", licence="Apache-2.0", min_ram_gb=1, kind="diarization"
    ),
}


# Qwen3 instruct GGUF (Apache-2.0) for topic titles and summaries, run through llama.cpp.
LLM_MODELS: dict[str, ModelSpec] = {
    "qwen3-1.7b": ModelSpec(name="qwen3-1.7b", version="1.0.0", licence="Apache-2.0", min_ram_gb=3, kind="llm"),
}


def recommend(cpu_threads: int, ram_total_bytes: int) -> str:
    """Pick a sane default catalog key for the given hardware.

    Not meant to be perfectly tuned - only to land on something reasonable at both
    ends of the hardware spectrum. Callers needing precise sizing should consult
    ASR_MODELS[key].min_ram_gb directly.
    """
    ram_gb = ram_total_bytes / 1024**3
    if cpu_threads <= 4 or ram_gb <= 8:
        return "small"
    if cpu_threads <= 8 or ram_gb <= 16:
        return "medium"
    return "large-v3-turbo"
