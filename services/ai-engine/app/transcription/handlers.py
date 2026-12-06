"""The `transcribe` job handler: decode audio, run Whisper, persist TranscriptSegment rows."""

import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import delete, select

from app.audio import storage
from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.models import Recording, TranscriptSegment
from app.database.repositories.model_registry import ModelRegistryRepo
from app.processing.context import JobContext
from app.transcription.whisper_engine import decode_to_pcm

log = logging.getLogger(__name__)


class WhisperEngineLike(Protocol):
    def transcribe(
        self, pcm: Any, language: str | None, initial_prompt: str | None, vad_filter: bool = True
    ) -> tuple[Iterator[dict], dict]: ...


WhisperFactory = Callable[[Path, str], WhisperEngineLike]
Handler = Callable[[JobContext], dict]


def _delete_segments(ctx: JobContext, recording_id: str, job_id: str | None = None) -> None:
    """Delete a recording's segments; with `job_id`, only the ones that job itself inserted."""
    with session_scope(ctx.db) as s:
        q = delete(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id)
        if job_id is not None:
            q = q.where(TranscriptSegment.source_job_id == job_id)
        s.execute(q)


def make_transcribe_handler(whisper_factory: WhisperFactory) -> Handler:
    """Build a `transcribe` job handler bound to `whisper_factory`.

    `whisper_factory` is never cached across jobs: each call to the returned handler builds (and, once
    it goes out of scope at the end of the handler, releases) its own engine, so only one model is ever
    loaded at a time.
    """

    def handler(ctx: JobContext) -> dict:
        recording_id = ctx.params["recordingId"]
        model_id = ctx.params["modelId"]
        language = ctx.params.get("language") or "auto"
        initial_prompt = ctx.params.get("vocabularyPrompt")
        replace = bool(ctx.params.get("replace"))

        with session_scope(ctx.db) as s:
            rec = s.get(Recording, recording_id)
            if rec is None:
                raise EngineError("NOT_FOUND", "Recording not found")
            model = ModelRegistryRepo(s).get(model_id)  # raises NOT_FOUND
            if model.kind != "asr":
                raise EngineError(
                    "INVALID_PARAMS", "Choose a transcription (Whisper) model, not a " + model.kind + " model"
                )
            original_rel = rec.original_path
            duration_ms = rec.duration_ms or 0
            model_path = model.path

            existing = list(s.scalars(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id)))

        if existing and not replace:
            edited = sum(1 for seg in existing if seg.is_user_modified)
            raise EngineError(
                "ALREADY_TRANSCRIBED",
                "This recording already has transcript segments",
                data={"editedSegments": edited},
            )

        # `existing` is non-empty here only when `replace` is true (the refusal above already covers the
        # other case). Do NOT delete those old rows yet: decode_to_pcm and the whisper factory call below
        # can still fail, and the old (possibly user-edited) segments must survive that failure intact.
        # The actual deletion happens later, right before the first new segment is inserted -- i.e. only
        # once the replacement is guaranteed to produce something.
        old_segments_pending_replace = bool(existing)

        ctx.check_cancelled()

        original_path = storage.resolve_inside(ctx.data_dir, original_rel)
        if original_path is None:
            raise EngineError("NOT_FOUND", "Recording audio file not found")
        pcm = decode_to_pcm(original_path)

        try:
            model_dir = Path(ctx.data_dir) / model_path
            engine = whisper_factory(model_dir, "int8")
            segments, _info = engine.transcribe(pcm, language, initial_prompt, vad_filter=True)

            seq = 0
            for seg in segments:
                ctx.check_cancelled()
                if old_segments_pending_replace:
                    _delete_segments(ctx, recording_id)
                    old_segments_pending_replace = False
                with session_scope(ctx.db) as s:
                    s.add(
                        TranscriptSegment(
                            recording_id=recording_id,
                            seq=seq,
                            start_ms=seg["startMs"],
                            end_ms=seg["endMs"],
                            original_text=seg["text"],
                            language=seg.get("language"),
                            confidence=seg.get("confidence"),
                            source_job_id=ctx.job_id,
                        )
                    )
                seq += 1
                if duration_ms:
                    ctx.progress(min(1.0, seg["endMs"] / duration_ms), "transcribing")

            if seq == 0:
                # Review Focus #1: a silent/too-quiet recording must fail with a clear message, not
                # "succeed" with an empty transcript. Raising here (rather than returning) falls
                # through to the `except BaseException` below, which -- because no segment was ever
                # written -- leaves `old_segments_pending_replace` exactly as it started: still True
                # for a `replace` that produced nothing (so the old segments are correctly left
                # alone, composing with I2), and a no-op delete for a from-scratch transcription that
                # had nothing to begin with.
                raise EngineError("NO_SPEECH", "No speech was detected in this recording")

            with session_scope(ctx.db) as s:
                s.get(Recording, recording_id).status = "processed"
        except BaseException:
            # Only clean up if we actually started overwriting (old rows gone, new ones partially
            # written) or this was a from-scratch transcription (nothing old to protect). If
            # `old_segments_pending_replace` is still true, the old edited segments were never touched
            # and must be left alone.
            if not old_segments_pending_replace:
                _delete_segments(ctx, recording_id)
            raise

        return {"recordingId": recording_id, "segmentCount": seq}

    return handler


def cleanup_transcribe(ctx: JobContext, recording_id: str | None, job_id: str | None) -> None:
    """Undo a half-finished transcription after the engine restarts and finds it left 'running'.

    Deletes only the segments *this* job inserted (tagged with `source_job_id` at insert time,
    above) -- never pre-existing segments from an earlier transcription, including ones a
    `replace` was about to swap out but had not deleted yet. The Task 4 ruling is that consent to
    `replace` is consent to replace, not consent to lose data on a failed/interrupted attempt (I2).
    """
    if recording_id:
        _delete_segments(ctx, recording_id, job_id)
