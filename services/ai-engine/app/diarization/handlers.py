"""The `diarize` job handler: run speaker diarization, persist Speaker rows, align segments to them.

Process isolation
-----------------
sherpa-onnx's native library calls `exit()` directly (no Python exception, uncatchable by
`try`/`except` or a worker thread, no `finally`/`atexit`) when a model file parses as valid ONNX
but is the wrong kind of model for its config. Job handlers run inside the engine process, so an
unguarded call would take down every in-flight job and the RPC server with it. The diarizer is
therefore only ever constructed and run inside a child process this module spawns
(`_run_diarizer_isolated`); the parent treats a non-zero exit, a signal, a missing result, or a
timeout as `DIARIZATION_FAILED`.

The `spawn` start method is used (never `fork`): forking a process that already has native
libraries and threads loaded is unsafe on some platforms, and `spawn` is also what Windows and
macOS use by default, so the behaviour is the same everywhere. `spawn` re-imports this module in
the child and unpickles the factory there, so `diarizer_factory` must be picklable by reference
(a module-level function or class, such as `make_diarizer`) -- never a closure or lambda.

Replace semantics
-----------------
Speaker rows carry user work: renames, merges, splits, manual segment reassignments, and (via
the `ondelete="CASCADE"` FK) every `SpeakerRoleAssignment`, confirmed ones included. Replacing
them discards all of it, so -- mirroring transcription's `ALREADY_TRANSCRIBED` -- a recording
that already has speakers is only re-diarized when the job was started with `replace: true`;
otherwise it fails with `ALREADY_DIARIZED` and counts of what would be lost. The handler checks
this twice: at the start (like `transcribe`), and again inside the save transaction after the
child returns, as a race guard. With `replace: true` the save also refuses if the user's work
changed while the child was running (the user confirmed replacing what they saw, not edits
made since).

The delete, the inserts and the segment updates happen in ONE `session_scope` transaction,
after the diarizer has already succeeded: a crash or error anywhere leaves the previous
diarization exactly as it was, never a recording with zero speakers or a half-applied assignment.
"""

import logging
import multiprocessing
import os
import time
from collections.abc import Callable, Mapping
from multiprocessing.connection import Connection, wait
from pathlib import Path

import numpy as np
from sqlalchemy import delete, select

from app.audio import storage
from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.models import Speaker, TranscriptSegment
from app.database.repositories.model_registry import ModelRegistryRepo
from app.database.repositories.recordings import RecordingsRepo
from app.database.repositories.speakers import SpeakersRepo
from app.diarization.diarizer import DiarizerFactory, SpeakerTurn, make_diarizer
from app.model_registry import catalog
from app.processing.context import JobContext
from app.transcription.whisper_engine import decode_to_pcm

log = logging.getLogger(__name__)

Handler = Callable[[JobContext], dict]

SAMPLE_RATE = 16000

# A segment is an overlap when at least two distinct speakers each cover >= this fraction of it.
OVERLAP_MIN_FRACTION = 0.2

# (kind, catalog name) of the three models the pipeline needs, in the order the factory takes them.
# The catalog name is the same string `find_by_kind_and_name` looks up once installed.
_REQUIRED_MODELS: tuple[tuple[str, str], ...] = (
    ("vad", catalog.VAD_MODELS["silero"].name),
    ("diarization", catalog.DIARIZATION_MODELS["pyannote-segmentation"].name),
    ("diarization", catalog.DIARIZATION_MODELS["3dspeaker-embedding"].name),
)

# Child-process timeout: liberal but finite, so a wedged native call cannot hang the job queue
# forever. Scales with audio length (offline diarization on the 4-core floor runs well under
# real time) with a generous floor for short clips plus model load time.
_MIN_TIMEOUT_S = 300.0
_TIMEOUT_S_PER_AUDIO_S = 2.0
# How often the parent wakes up to honour cancellation while the child works.
_POLL_INTERVAL_S = 0.5

_CRASH_MESSAGE = "The diarization model crashed; it may be corrupted or incompatible"


def already_diarized(summary: dict) -> EngineError:
    """The `ALREADY_DIARIZED` refusal; `summary` is `SpeakersRepo.user_work_summary`'s result."""
    return EngineError("ALREADY_DIARIZED", "This recording already has speakers", data=summary)


# ---- segment alignment ----


def assign_segments(
    turns: list[SpeakerTurn],
    segments: list[TranscriptSegment],
    speaker_ids: Mapping[str, str],
) -> None:
    """Set each segment's `speaker_id`, `speaker_confidence` and `is_overlap` in place.

    Overlap is measured per speaker (the sum of that speaker's turns' overlap with the segment,
    in ms), so one speaker whose talk is split into two turns by a short pause counts once. The
    segment goes to the speaker with the largest overlap (ties: the speaker who appears first in
    `turns`), `speaker_confidence` = that overlap / segment duration, and `is_overlap` is true iff
    at least two distinct speakers each cover >= 20% of the segment. A segment no turn overlaps
    (or with no duration) gets no speaker. `speaker_ids` maps a turn's `speaker_label` to the
    persisted Speaker id.
    """
    for seg in segments:
        duration = seg.end_ms - seg.start_ms
        covered: dict[str, int] = {}
        if duration > 0:
            for t in turns:
                ov = min(seg.end_ms, t.end_ms) - max(seg.start_ms, t.start_ms)
                if ov > 0:
                    covered[t.speaker_label] = covered.get(t.speaker_label, 0) + ov
        if not covered:
            seg.speaker_id = None
            seg.speaker_confidence = None
            seg.is_overlap = False
            continue
        best_label = max(covered, key=lambda label: covered[label])  # first max wins on ties
        seg.speaker_id = speaker_ids[best_label]
        seg.speaker_confidence = min(1.0, covered[best_label] / duration)
        seg.is_overlap = sum(1 for ms in covered.values() if ms / duration >= OVERLAP_MIN_FRACTION) >= 2


# ---- process isolation ----


def _diarize_child(
    diarizer_factory: DiarizerFactory,
    vad_path: Path,
    seg_path: Path,
    emb_path: Path,
    pcm: np.ndarray,
    conn: Connection,
) -> None:
    """Child-process entry point (module-level so `spawn` can import it). Sends one result message."""
    try:
        # Keep anything native code prints off the parent's inherited stdout (POSIX); the engine's
        # own stdout is the JSON-RPC channel, which the parent has already moved off fd 1.
        os.dup2(2, 1)
    except OSError:
        pass
    try:
        turns = list(diarizer_factory(vad_path, seg_path, emb_path).process(pcm))
        message: tuple = ("ok", turns)
    except BaseException as e:  # noqa: BLE001 -- everything goes back to the parent as data
        message = ("error", repr(e))
    try:
        conn.send(message)
    finally:
        conn.close()


def _kill(proc: multiprocessing.process.BaseProcess) -> None:
    if proc.is_alive():
        proc.kill()
    proc.join(timeout=10)


def _run_diarizer_isolated(
    diarizer_factory: DiarizerFactory,
    vad_path: Path,
    seg_path: Path,
    emb_path: Path,
    pcm: np.ndarray,
    *,
    timeout_s: float,
    check_cancelled: Callable[[], None] = lambda: None,
) -> list[SpeakerTurn]:
    """Run `diarizer_factory(vad, seg, emb).process(pcm)` in a spawned child process.

    Raises `EngineError("DIARIZATION_FAILED", ...)` if the child exits non-zero, dies from a
    signal, exits without sending a result, raises, or does not answer within `timeout_s`.
    Exceptions from `check_cancelled` (polled while waiting) propagate after the child is killed.
    """
    mp = multiprocessing.get_context("spawn")
    parent_conn, child_conn = mp.Pipe(duplex=False)
    proc = mp.Process(
        target=_diarize_child,
        args=(diarizer_factory, vad_path, seg_path, emb_path, pcm, child_conn),
        name="diarizer",
        daemon=True,  # never outlive a normally-exiting engine
    )
    try:
        proc.start()
        # Drop the parent's copy of the child's end, so the pipe reports EOF once the child is gone.
        child_conn.close()
        deadline = time.monotonic() + timeout_s
        message = None
        while True:
            check_cancelled()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                log.error("diarizer child did not finish within %.0f s; killing it", timeout_s)
                raise EngineError("DIARIZATION_FAILED", _CRASH_MESSAGE)
            ready = wait([parent_conn, proc.sentinel], timeout=min(_POLL_INTERVAL_S, remaining))
            if parent_conn in ready:
                try:
                    message = parent_conn.recv()
                except (EOFError, OSError):
                    message = None  # child closed the pipe without sending: it died
                break
            if proc.sentinel in ready:
                # The child exited; a result it sent just before exiting may still be in the pipe.
                if parent_conn.poll(0):
                    try:
                        message = parent_conn.recv()
                    except (EOFError, OSError):
                        message = None
                break
        proc.join(timeout=10)
    finally:
        _kill(proc)
        parent_conn.close()

    if message is None:
        log.error("diarizer child exited without a result (exit code %s)", proc.exitcode)
        raise EngineError("DIARIZATION_FAILED", _CRASH_MESSAGE)
    status, payload = message
    if status != "ok":
        # The repr can hold internal paths and exception types: log it, never show it to the user.
        log.error("diarizer child raised: %s", payload)
        raise EngineError("DIARIZATION_FAILED", _CRASH_MESSAGE)
    return payload


# ---- handler ----


def _model_file(data_dir: Path, rel: str, name: str) -> Path:
    """The single `.onnx` file inside an installed model package directory."""
    model_dir = storage.resolve_inside_models(data_dir, rel)
    if model_dir is None:
        raise EngineError("MODEL_PACKAGE_INVALID", f"The {name} model path is invalid: {rel!r}")
    files = sorted(model_dir.glob("*.onnx")) if model_dir.is_dir() else []
    if len(files) != 1:
        raise EngineError("MODEL_PACKAGE_INVALID", f"The {name} model package must contain exactly one .onnx file")
    return files[0]


def make_diarize_handler(diarizer_factory: DiarizerFactory = make_diarizer) -> Handler:
    """Build a `diarize` job handler bound to `diarizer_factory` (defaults to Task 4's `make_diarizer`).

    `diarizer_factory` runs only in a spawned child process, so it must be picklable by reference.
    """

    def handler(ctx: JobContext) -> dict:
        recording_id = ctx.params["recordingId"]
        replace = bool(ctx.params.get("replace"))

        with session_scope(ctx.db) as s:
            rec = RecordingsRepo(s).get(recording_id)  # raises NOT_FOUND
            work_at_start = SpeakersRepo(s).user_work_summary(recording_id)
            if work_at_start is not None and not replace:
                raise already_diarized(work_at_start)
            original_rel = rec.original_path
            enhanced_rel = rec.enhanced_path
            registry = ModelRegistryRepo(s)
            model_rels: list[tuple[str, str]] = []
            for kind, name in _REQUIRED_MODELS:
                entry = registry.find_by_kind_and_name(kind, name)
                if entry is None:
                    raise EngineError("MODEL_NOT_INSTALLED", f"The {name} model is not installed")
                model_rels.append((entry.path, name))

        ctx.check_cancelled()

        # Diarize the cleanest audio available: the enhanced file if one exists on disk.
        audio_path = None
        if enhanced_rel:
            enhanced = storage.resolve_inside(ctx.data_dir, enhanced_rel)
            if enhanced is not None and enhanced.is_file():
                audio_path = enhanced
        if audio_path is None:
            audio_path = storage.resolve_inside(ctx.data_dir, original_rel)
        if audio_path is None:
            raise EngineError("NOT_FOUND", "Recording audio file not found")

        vad_path, seg_path, emb_path = (_model_file(ctx.data_dir, rel, name) for rel, name in model_rels)

        ctx.progress(0.0, "decoding")
        pcm = decode_to_pcm(audio_path, SAMPLE_RATE)
        ctx.check_cancelled()

        ctx.progress(0.1, "diarizing")
        timeout_s = max(_MIN_TIMEOUT_S, _TIMEOUT_S_PER_AUDIO_S * pcm.size / SAMPLE_RATE)
        turns = _run_diarizer_isolated(
            diarizer_factory,
            vad_path,
            seg_path,
            emb_path,
            pcm,
            timeout_s=timeout_s,
            check_cancelled=ctx.check_cancelled,
        )
        del pcm
        if not turns:
            # Silent/too-quiet audio must fail clearly, not "succeed" by wiping the speakers.
            raise EngineError("NO_SPEECH", "No speech was detected in this recording")

        ctx.check_cancelled()
        ctx.progress(0.9, "saving")

        # One transaction: old speakers out, new speakers in, every segment re-aligned.
        with session_scope(ctx.db) as s:
            # Race guard: the child can run for minutes, and speakers may have been created or
            # edited (rename/merge/split/reassign) meanwhile. Never wipe work nobody agreed to lose.
            work_now = SpeakersRepo(s).user_work_summary(recording_id)
            if work_now is not None and (not replace or work_now != work_at_start):
                raise already_diarized(work_now)
            s.execute(delete(Speaker).where(Speaker.recording_id == recording_id))
            speakers = SpeakersRepo(s).create_from_turns(recording_id, {t.speaker_label for t in turns})
            segments = list(s.scalars(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id)))
            assign_segments(turns, segments, {label: sp.id for label, sp in speakers.items()})
            speaker_count = len(speakers)

        return {"recordingId": recording_id, "speakerCount": speaker_count}

    return handler


def cleanup_diarize(ctx: JobContext, recording_id: str | None) -> None:
    """Nothing to undo after an interrupted `diarize` job.

    The handler writes no files, and all of its database writes (delete old speakers, insert new
    ones, re-align segments) commit in a single transaction, so an interruption at any point
    leaves either the previous diarization or the complete new one -- never a partial state. An
    orphaned diarizer child of a hard-killed engine only ever writes to its own pipe, never the DB.
    """
    return None
