"""Tests for the `enhance` job handler: decode -> enhance_fn -> encode -> enhanced_path."""

import os
from pathlib import Path

import numpy as np
import pytest

from app.audio import storage
from app.core.errors import EngineError
from app.database.engine import init_database, session_scope
from app.database.models import Recording
from app.database.repositories.model_registry import ModelRegistryRepo
from app.database.repositories.projects import ProjectsRepo
from app.database.repositories.recordings import RecordingsRepo, recording_to_dto
from app.enhancement.handlers import cleanup_enhance, make_enhance_handler
from app.model_registry import catalog
from app.processing.context import JobContext
from tests.conftest import RATE, _tone_wav

DENOISE_NAME = catalog.DENOISE_MODELS["deepfilternet3"].name


def _build_env(tmp_path, *, with_denoise_model: bool = True):
    eng = init_database(tmp_path)
    with session_scope(eng) as s:
        pid = ProjectsRepo(s).create("p", None).id
        model_id = None
        if with_denoise_model:
            model = ModelRegistryRepo(s).create(
                kind="denoise",
                name=DENOISE_NAME,
                version="1.0.0",
                path="models/denoise/deepfilternet3-1.0.0",
                sha256="0" * 64,
                size_bytes=1,
                licence="MIT",
                status="installed",
            )
            model_id = model.id
        rec = Recording(
            project_id=pid,
            source="import",
            original_path="",
            file_name="a.wav",
            format="wav",
            codec="pcm_s16le",
            duration_ms=1000,
            sample_rate=RATE,
            channels=1,
            size_bytes=0,
            status="imported",
        )
        s.add(rec)
        s.flush()
        rel = storage.original_rel_path(pid, rec.id, ".wav")
        rec.original_path = rel
        recording_id = rec.id

    _tone_wav(tmp_path / rel)

    ctx = JobContext(
        job_id="job-1",
        project_id=pid,
        params={"recordingId": recording_id, "intensity": "medium"},
        db=eng,
        data_dir=tmp_path,
        progress=lambda fraction, stage=None: None,
        check_cancelled=lambda: None,
    )
    return ctx, recording_id, pid, model_id, eng


@pytest.fixture
def env(tmp_path):
    ctx, recording_id, project_id, model_id, eng = _build_env(tmp_path)
    yield ctx, recording_id, project_id
    eng.dispose()


@pytest.fixture
def env_without_model(tmp_path):
    ctx, recording_id, project_id, model_id, eng = _build_env(tmp_path, with_denoise_model=False)
    yield ctx, recording_id, project_id
    eng.dispose()


def _identity_enhance(pcm, sample_rate, intensity, model_dir):
    return np.asarray(pcm, dtype=np.float32)


def test_enhance_handler_writes_enhanced_path_and_overwrites_on_rerun(env):
    ctx, recording_id, project_id = env
    handler = make_enhance_handler(_identity_enhance)

    result = handler(ctx)
    assert result["recordingId"] == recording_id

    with session_scope(ctx.db) as s:
        rec = s.get(Recording, recording_id)
        assert rec.enhanced_path is not None
        enhanced_abs = storage.resolve_inside(ctx.data_dir, rec.enhanced_path)
        assert enhanced_abs.is_file()
    first_mtime = enhanced_abs.stat().st_mtime_ns
    first_path = rec.enhanced_path

    # bump the mtime resolution guard: force a different write time
    os.utime(enhanced_abs, ns=(first_mtime - 2_000_000_000, first_mtime - 2_000_000_000))

    ctx.params["intensity"] = "high"
    result2 = handler(ctx)
    assert result2["recordingId"] == recording_id

    with session_scope(ctx.db) as s:
        rec2 = s.get(Recording, recording_id)
        assert rec2.enhanced_path == first_path  # same slot, overwritten
        enhanced_abs2 = storage.resolve_inside(ctx.data_dir, rec2.enhanced_path)
    assert enhanced_abs2.stat().st_mtime_ns > first_mtime - 2_000_000_000


def test_enhance_handler_sets_has_enhanced_audio_dto_flag(env):
    ctx, recording_id, project_id = env
    with session_scope(ctx.db) as s:
        rec = RecordingsRepo(s).get(recording_id)
        assert recording_to_dto(rec)["hasEnhancedAudio"] is False
    make_enhance_handler(_identity_enhance)(ctx)
    with session_scope(ctx.db) as s:
        rec = RecordingsRepo(s).get(recording_id)
        assert recording_to_dto(rec)["hasEnhancedAudio"] is True


def test_enhance_handler_fails_clearly_on_corrupt_file(env):
    ctx, recording_id, project_id = env
    with session_scope(ctx.db) as s:
        original_rel = RecordingsRepo(s).get(recording_id).original_path
    corrupt_path = Path(ctx.data_dir) / original_rel
    corrupt_path.write_bytes(b"this is not an audio file")

    handler = make_enhance_handler(_identity_enhance)
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "CORRUPT_FILE"
    with session_scope(ctx.db) as s:
        assert RecordingsRepo(s).get(recording_id).enhanced_path is None


def test_enhance_handler_raises_not_found_for_unknown_recording(env):
    ctx, recording_id, project_id = env
    ctx.params["recordingId"] = "does-not-exist"
    handler = make_enhance_handler(_identity_enhance)
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "NOT_FOUND"


def test_enhance_handler_raises_model_not_installed_when_no_denoise_model(env_without_model):
    ctx, recording_id, project_id = env_without_model
    handler = make_enhance_handler(_identity_enhance)
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "MODEL_NOT_INSTALLED"
    with session_scope(ctx.db) as s:
        assert RecordingsRepo(s).get(recording_id).enhanced_path is None


def test_enhance_handler_maps_denoiser_file_not_found_to_model_package_invalid(env):
    ctx, recording_id, project_id = env

    def boom(pcm, sample_rate, intensity, model_dir):
        raise FileNotFoundError("DeepFilterNet model file missing: enc.onnx")

    handler = make_enhance_handler(boom)
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "MODEL_PACKAGE_INVALID"


def test_enhance_handler_maps_denoiser_value_error_to_model_package_invalid(env):
    ctx, recording_id, project_id = env

    def boom(pcm, sample_rate, intensity, model_dir):
        raise ValueError("DeepFilterNet graph has no output 'coefs'")

    handler = make_enhance_handler(boom)
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "MODEL_PACKAGE_INVALID"


def test_enhance_handler_maps_denoiser_runtime_error_to_model_package_invalid(env):
    ctx, recording_id, project_id = env

    def boom(pcm, sample_rate, intensity, model_dir):
        raise RuntimeError("DeepFilterNet inference failed")

    handler = make_enhance_handler(boom)
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "MODEL_PACKAGE_INVALID"


def test_enhance_handler_leaves_no_partial_file_on_encode_failure(env, monkeypatch):
    ctx, recording_id, project_id = env

    from app.enhancement import handlers as enhancement_handlers

    def boom_encode(pcm, sample_rate, dest_path):
        # Mirror encode_pcm's own contract of creating its parent dir (the handler no longer does
        # this redundantly -- see ffmpeg.py's encode_pcm).
        Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
        Path(dest_path).write_bytes(b"partial")
        raise EngineError("FFMPEG_TIMEOUT", "boom")

    monkeypatch.setattr(enhancement_handlers.ffmpeg, "encode_pcm", boom_encode)
    handler = make_enhance_handler(_identity_enhance)
    with pytest.raises(EngineError) as e:
        handler(ctx)
    assert e.value.code == "FFMPEG_TIMEOUT"

    dest_rel = storage.enhanced_rel_path(project_id, recording_id)
    dest_dir = (Path(ctx.data_dir) / dest_rel).parent
    assert list(dest_dir.glob("*.tmp-*")) == []
    with session_scope(ctx.db) as s:
        assert RecordingsRepo(s).get(recording_id).enhanced_path is None


def test_cleanup_enhance_removes_partial_tmp_file(env):
    ctx, recording_id, project_id = env
    dest_rel = storage.enhanced_rel_path(project_id, recording_id)
    dest_path = Path(ctx.data_dir) / dest_rel
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(f".{dest_path.name}.tmp-deadbeef")
    tmp_path.write_bytes(b"partial")

    cleanup_enhance(ctx, recording_id)

    assert not tmp_path.exists()


def test_cleanup_enhance_is_a_no_op_when_nothing_partial(env):
    ctx, recording_id, project_id = env
    cleanup_enhance(ctx, recording_id)  # must not raise
    cleanup_enhance(ctx, None)  # must not raise


def test_find_by_kind_and_name_returns_none_when_absent(env_without_model):
    ctx, recording_id, project_id = env_without_model
    with session_scope(ctx.db) as s:
        assert ModelRegistryRepo(s).find_by_kind_and_name("denoise", DENOISE_NAME) is None


def test_find_by_kind_and_name_returns_entry(env):
    ctx, recording_id, project_id = env
    with session_scope(ctx.db) as s:
        found = ModelRegistryRepo(s).find_by_kind_and_name("denoise", DENOISE_NAME)
        assert found is not None
        assert found.kind == "denoise"
        assert found.name == DENOISE_NAME
