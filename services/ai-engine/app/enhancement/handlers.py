"""The `enhance` job handler: denoise a recording with DeepFilterNet3, write `enhanced_path`.

The denoiser module itself (`app.enhancement.denoiser`) has no engine-error machinery -- it
raises bare `FileNotFoundError` (model file missing) or `ValueError` (bad intensity, non-mono
input, or an internal inference problem such as a missing ONNX graph output). This handler is
what maps those to `EngineError` codes: a missing/corrupt installed model package (file missing,
or the model failing to run) becomes `MODEL_PACKAGE_INVALID`, the same code
`app.model_registry.install` already uses for a bad package. Note "non-mono input"/"bad
intensity" should never actually fire here -- `decode_to_pcm` always returns mono, and the RPC
layer validates intensity before submitting the job -- so in practice this only ever fires for a
genuinely broken installed model.
"""

import logging
import uuid
from collections.abc import Callable
from pathlib import Path

import numpy as np

from app.audio import ffmpeg, storage
from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.models import Recording
from app.database.repositories.model_registry import ModelRegistryRepo
from app.database.repositories.recordings import RecordingsRepo
from app.enhancement import denoiser
from app.model_registry import catalog
from app.processing.context import JobContext
from app.transcription.whisper_engine import decode_to_pcm

log = logging.getLogger(__name__)

EnhanceFn = Callable[[np.ndarray, int, str, Path], np.ndarray]
Handler = Callable[[JobContext], dict]

SAMPLE_RATE = 16000

# The catalog key is the same string later passed to `find_by_kind_and_name` once installed.
_DENOISE_MODEL_NAME = catalog.DENOISE_MODELS["deepfilternet3"].name


def make_enhance_handler(enhance_fn: EnhanceFn = denoiser.enhance) -> Handler:
    """Build an `enhance` job handler bound to `enhance_fn` (defaults to Task 2's real `denoiser.enhance`).

    Unlike Whisper's or the diarizer's heavy multi-call engine objects, `enhance_fn` is a single pure
    call per job, so no class/factory layer is needed -- tests inject a fake callable directly.
    """

    def handler(ctx: JobContext) -> dict:
        recording_id = ctx.params["recordingId"]
        intensity = ctx.params["intensity"]

        with session_scope(ctx.db) as s:
            rec = RecordingsRepo(s).get(recording_id)  # raises NOT_FOUND
            original_rel = rec.original_path
            project_id = rec.project_id
            model = ModelRegistryRepo(s).find_by_kind_and_name("denoise", _DENOISE_MODEL_NAME)
            if model is None:
                raise EngineError("MODEL_NOT_INSTALLED", "The noise suppression model is not installed")
            model_path = model.path

        ctx.check_cancelled()

        original_path = storage.resolve_inside(ctx.data_dir, original_rel)
        if original_path is None:
            raise EngineError("NOT_FOUND", "Recording audio file not found")
        pcm = decode_to_pcm(original_path, SAMPLE_RATE)

        ctx.check_cancelled()

        model_dir = storage.resolve_inside_models(ctx.data_dir, model_path)
        if model_dir is None:
            raise EngineError(
                "MODEL_PACKAGE_INVALID", f"The noise suppression model path is invalid: {model_path!r}"
            )
        try:
            enhanced = enhance_fn(pcm, SAMPLE_RATE, intensity, model_dir)
        except (FileNotFoundError, ValueError, RuntimeError) as e:
            raise EngineError(
                "MODEL_PACKAGE_INVALID", f"The noise suppression model could not be used: {e}"
            ) from e

        ctx.check_cancelled()

        dest_rel = storage.enhanced_rel_path(project_id, recording_id)
        dest_path = Path(ctx.data_dir) / dest_rel
        tmp_path = dest_path.with_name(f".{dest_path.name}.tmp-{uuid.uuid4().hex}")
        try:
            ffmpeg.encode_pcm(enhanced, SAMPLE_RATE, tmp_path)
            tmp_path.replace(dest_path)
        except BaseException:
            storage.remove_file(tmp_path)
            raise

        with session_scope(ctx.db) as s:
            RecordingsRepo(s).set_enhanced_path(recording_id, dest_rel)

        return {"recordingId": recording_id, "enhancedPath": dest_rel}

    return handler


def cleanup_enhance(ctx: JobContext, recording_id: str | None) -> None:
    """Remove any partial `.tmp-*` enhanced file left by an interrupted `enhance` job.

    The handler writes to a temp path and only renames it to the real `enhanced_path` slot on
    success (mirroring `install_from_directory`'s atomic-rename pattern), so a crash mid-job
    leaves only the temp file behind -- never a half-written file at the real path, and never a
    half-updated `recordings.enhanced_path` (that column is only set after the rename succeeds).
    """
    if not recording_id:
        return
    with session_scope(ctx.db) as s:
        rec = s.get(Recording, recording_id)
        if rec is None:
            return
        project_id = rec.project_id
    derived_dir = storage.project_dir(ctx.data_dir, project_id) / "audio" / "derived"
    if not derived_dir.is_dir():
        return
    for tmp in derived_dir.glob(f".{recording_id}.enhanced.wav.tmp-*"):
        storage.remove_file(tmp)
