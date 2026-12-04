"""Job handlers. Each handler takes a JobContext and returns a result dict (stored on the job)."""

import logging
from pathlib import Path

from app.audio import peaks, storage
from app.audio.probe import probe
from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.models import Recording
from app.processing.context import JobContext

log = logging.getLogger(__name__)

DISK_MARGIN_BYTES = 200 * 1024 * 1024


def _remove_recording(ctx: JobContext, recording_id: str) -> None:
    with session_scope(ctx.db) as s:
        rec = s.get(Recording, recording_id)
        if rec is None:
            return
        original = storage.resolve_inside(ctx.data_dir, rec.original_path)
        project_id = rec.project_id
        s.delete(rec)
    if original is not None:
        storage.remove_file(original)
        storage.remove_file(original.with_name(original.name + ".part"))
    storage.remove_file(storage.peaks_path(ctx.data_dir, project_id, recording_id))


def import_audio(ctx: JobContext) -> dict:
    """Copy an audio file into the project (original preserved read-only) and compute waveform peaks."""
    src = Path(ctx.params["sourcePath"])
    ctx.progress(0.0, "validating")
    info = probe(src)
    needed = info.size_bytes + DISK_MARGIN_BYTES
    if ctx.free_space(ctx.data_dir) < needed:
        raise EngineError("INSUFFICIENT_DISK", "There is not enough free disk space to import this file")

    with session_scope(ctx.db) as s:
        rec = Recording(
            project_id=ctx.project_id,
            source="import",
            original_path="",
            file_name=src.name,
            format=info.format,
            codec=info.codec,
            duration_ms=info.duration_ms,
            sample_rate=info.sample_rate,
            channels=info.channels,
            size_bytes=info.size_bytes,
            status="processing",
        )
        s.add(rec)
        s.flush()
        rec.original_path = storage.original_rel_path(ctx.project_id, rec.id, src.suffix)
        recording_id = rec.id
        rel = rec.original_path
    ctx.on_recording(recording_id)

    try:
        dst = Path(ctx.data_dir) / rel
        ctx.progress(0.0, "copying")
        digest = storage.copy_original(
            src, dst, lambda done, total: ctx.progress(0.8 * done / max(total, 1), "copying"), ctx.check_cancelled
        )
        ctx.progress(0.8, "analysing")
        pk = peaks.compute(
            dst, info.duration_ms, lambda f: ctx.progress(0.8 + 0.2 * f, "analysing"), ctx.check_cancelled
        )
        peaks.write(storage.peaks_path(ctx.data_dir, ctx.project_id, recording_id), recording_id, pk)
        with session_scope(ctx.db) as s:
            rec = s.get(Recording, recording_id)
            rec.sha256 = digest
            rec.status = "imported"
        ctx.progress(1.0, "done")
        return {"recordingId": recording_id}
    except BaseException:
        _remove_recording(ctx, recording_id)
        raise


def cleanup_import(ctx: JobContext, recording_id: str | None) -> None:
    """Undo a half-finished import (used after an interruption)."""
    if recording_id:
        _remove_recording(ctx, recording_id)
