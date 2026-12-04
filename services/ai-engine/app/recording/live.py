"""Live recordings: chunks from the microphone are appended to a WAV file in the project folder.

The file is written in place while the recording row has status 'recording'. Finishing makes the
file read-only and computes peaks. After a crash, `recover_live_recordings` repairs the file at the
next start and marks it 'recovered'.
"""

import errno
import logging
import shutil
import threading
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine, select

from app.audio import peaks, storage
from app.audio.probe import probe
from app.audio.wav import WavAppender, repair_header
from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.models import Recording
from app.database.repositories.projects import ProjectsRepo
from app.database.repositories.recordings import RecordingsRepo, recording_to_dto

log = logging.getLogger(__name__)

RECOVERED_NOTE = "Recovered after the application closed unexpectedly"
START_MARGIN_BYTES = 200 * 1024 * 1024
STOP_MARGIN_BYTES = 50 * 1024 * 1024


def _free(path: Path) -> int:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def _finalise(db: Engine, data_dir: Path, recording_id: str, duration_ms: int, status: str, note: str | None) -> None:
    """Make the file read-only, store its hash and size, check it decodes, compute peaks, set the final status.

    The same validation used for imports (`probe`) is run here so a recording is never silently marked
    usable when the written file is actually damaged; a failed check overrides `status`/`note` with 'failed'
    and the reason, regardless of what the caller asked for.
    """
    with session_scope(db) as s:
        rec = RecordingsRepo(s).get(recording_id)
        path = Path(data_dir) / rec.original_path
        project_id = rec.project_id
    digest = storage.sha256_file(path)
    storage.make_read_only(path)
    try:
        probe(path)
    except EngineError as e:
        status, note = "failed", e.message
    else:
        try:
            pk = peaks.compute(path, duration_ms)
            peaks.write(storage.peaks_path(data_dir, project_id, recording_id), recording_id, pk)
        except EngineError as e:
            log.warning("peaks for recording %s failed: %s", recording_id, e.message)
    with session_scope(db) as s:
        rec = s.get(Recording, recording_id)
        rec.sha256 = digest
        rec.size_bytes = path.stat().st_size
        rec.duration_ms = duration_ms
        rec.status = status
        rec.note = note


def _delete(db: Engine, data_dir: Path, recording_id: str) -> None:
    with session_scope(db) as s:
        rec = s.get(Recording, recording_id)
        if rec is None:
            return
        path = storage.resolve_inside(data_dir, rec.original_path)
        project_id = rec.project_id
        s.delete(rec)
    if path is not None:
        storage.remove_file(path)
    storage.remove_file(storage.peaks_path(data_dir, project_id, recording_id))


class LiveRecordings:
    def __init__(self, db: Engine, data_dir: Path, free_space=_free):
        self.db = db
        self.data_dir = Path(data_dir)
        self.free_space = free_space
        self._open: dict[str, WavAppender] = {}
        self._lock = threading.Lock()

    def start(self, project_id: str, sample_rate: int, channels: int) -> dict:
        if channels != 1 or not 8000 <= sample_rate <= 192000:
            raise EngineError("INVALID_INPUT", "Unsupported recording format")
        if self.free_space(self.data_dir) < START_MARGIN_BYTES:
            raise EngineError("INSUFFICIENT_DISK", "There is not enough free disk space to start recording")
        with session_scope(self.db) as s:
            ProjectsRepo(s).get(project_id)
            rec = Recording(
                project_id=project_id,
                source="live",
                original_path="",
                file_name=f"Recording {datetime.now().strftime('%Y-%m-%d %H-%M-%S')}.wav",
                format="wav",
                codec="pcm_s16le",
                duration_ms=0,
                sample_rate=sample_rate,
                channels=channels,
                size_bytes=0,
                status="recording",
            )
            s.add(rec)
            s.flush()
            rec.original_path = storage.original_rel_path(project_id, rec.id, ".wav")
            rid, rel = rec.id, rec.original_path
        try:
            writer = WavAppender(self.data_dir / rel, sample_rate, channels)
        except OSError:
            _delete(self.db, self.data_dir, rid)
            raise
        with self._lock:
            self._open[rid] = writer
        with session_scope(self.db) as s:
            return recording_to_dto(s.get(Recording, rid))

    def _writer(self, recording_id: str) -> WavAppender:
        w = self._open.get(recording_id)
        if w is None:
            raise EngineError("NOT_RECORDING", "This recording is not in progress")
        return w

    def append(self, recording_id: str, seq: int, pcm: bytes) -> int:
        with self._lock:
            w = self._writer(recording_id)
            if self.free_space(self.data_dir) < STOP_MARGIN_BYTES:
                raise EngineError("DISK_FULL", "The disk is almost full. Stop the recording to keep what was recorded.")
            try:
                return w.append(pcm, seq)
            except OSError as e:
                if e.errno == errno.ENOSPC:
                    raise EngineError(
                        "DISK_FULL", "The disk is full. Stop the recording to keep what was recorded."
                    ) from None
                raise

    def finish(self, recording_id: str) -> dict:
        with self._lock:
            w = self._writer(recording_id)
            del self._open[recording_id]
        w.close()
        if w.data_bytes == 0:
            _delete(self.db, self.data_dir, recording_id)
            raise EngineError("EMPTY_RECORDING", "Nothing was recorded")
        _finalise(self.db, self.data_dir, recording_id, w.duration_ms, "imported", None)
        with session_scope(self.db) as s:
            return recording_to_dto(s.get(Recording, recording_id))

    def discard(self, recording_id: str) -> None:
        with self._lock:
            w = self._writer(recording_id)
            del self._open[recording_id]
        w.close()
        _delete(self.db, self.data_dir, recording_id)

    def discard_project(self, project_id: str) -> None:
        """Stop and delete any recording in progress for a project (used before deleting the project)."""
        with session_scope(self.db) as s:
            ids = set(s.scalars(select(Recording.id).where(Recording.project_id == project_id)))
        for rid in [r for r in list(self._open) if r in ids]:
            try:
                self.discard(rid)
            except EngineError:
                pass

    def close_all(self) -> None:
        """Engine shutdown: patch headers but leave status 'recording' so the next start recovers them."""
        with self._lock:
            writers, self._open = list(self._open.values()), {}
        for w in writers:
            try:
                w.close()
            except OSError:
                log.exception("closing live recording %s failed", w.path)


def recover_live_recordings(db: Engine, data_dir: Path) -> int:
    """Repair recordings left in status 'recording' by a previous session. Returns how many were kept."""
    with session_scope(db) as s:
        stale = [(r.id, r.original_path) for r in s.scalars(select(Recording).where(Recording.status == "recording"))]
    kept = 0
    for rid, rel in stale:
        path = storage.resolve_inside(data_dir, rel) if rel else None
        try:
            duration = repair_header(path) if path is not None and path.is_file() else 0
        except (EngineError, OSError):
            log.exception("could not repair live recording %s", rid)
            duration = 0
        if duration == 0:
            _delete(db, data_dir, rid)
            continue
        _finalise(db, data_dir, rid, duration, "recovered", RECOVERED_NOTE)
        kept += 1
    return kept
