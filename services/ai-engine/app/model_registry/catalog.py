"""Catalog of supported faster-whisper ASR models and a hardware-based recommendation.

Only multilingual Whisper models are listed here; English-only (".en") variants are
never added. Each entry corresponds to a public, ungated CTranslate2 conversion of a
Whisper checkpoint from a verified MIT-licensed Hugging Face source; the concrete
repo for each key lives in scripts/fetch-models.mjs's REPOS map.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelSpec:
    name: str
    version: str
    licence: str
    min_ram_gb: int


ASR_MODELS: dict[str, ModelSpec] = {
    "small": ModelSpec(name="whisper-small", version="1.0.0", licence="MIT", min_ram_gb=2),
    "medium": ModelSpec(name="whisper-medium", version="1.0.0", licence="MIT", min_ram_gb=5),
    "large-v3-turbo": ModelSpec(name="whisper-large-v3-turbo", version="1.0.0", licence="MIT", min_ram_gb=6),
    "large-v3": ModelSpec(name="whisper-large-v3", version="1.0.0", licence="MIT", min_ram_gb=10),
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
