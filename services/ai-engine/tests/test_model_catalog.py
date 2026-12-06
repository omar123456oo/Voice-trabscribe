def test_recommend_picks_small_for_low_end_hardware():
    from app.model_registry.catalog import recommend

    assert recommend(cpu_threads=4, ram_total_bytes=8 * 1024**3) == "small"


def test_recommend_picks_larger_model_for_strong_hardware():
    from app.model_registry.catalog import recommend

    assert recommend(cpu_threads=16, ram_total_bytes=32 * 1024**3) in ("medium", "large-v3-turbo", "large-v3")


def test_catalog_has_expected_keys():
    from app.model_registry.catalog import ASR_MODELS

    assert set(ASR_MODELS) == {"small", "medium", "large-v3-turbo", "large-v3"}


def test_catalog_entries_are_multilingual_and_mit():
    from app.model_registry.catalog import ASR_MODELS

    for key, spec in ASR_MODELS.items():
        assert not spec.name.endswith(".en"), f"{key} must not be an English-only model"
        assert spec.licence == "MIT"
        assert spec.min_ram_gb > 0


def test_catalog_has_four_kinds():
    from app.model_registry.catalog import ASR_MODELS, DENOISE_MODELS, DIARIZATION_MODELS, VAD_MODELS

    assert ASR_MODELS["small"].kind == "asr"
    assert VAD_MODELS["silero"].kind == "vad"
    assert DENOISE_MODELS["deepfilternet3"].kind == "denoise"
    assert DIARIZATION_MODELS["pyannote-segmentation"].kind == "diarization"
    assert DIARIZATION_MODELS["3dspeaker-embedding"].kind == "diarization"


def test_install_accepts_new_kinds():
    from app.model_registry.install import _SUPPORTED_KINDS

    assert set(_SUPPORTED_KINDS) == {"asr", "vad", "denoise", "diarization"}
