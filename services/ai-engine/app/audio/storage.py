"""Project file layout and safe file operations.

Layout under the data directory:
  projects/<projectId>/audio/original/<recordingId><ext>   never modified after creation (read-only)
  projects/<projectId>/audio/derived/<recordingId>.peaks.json
"""

import hashlib
import os
import shutil
import stat
import uuid
from collections.abc import Callable
from pathlib import Path

CHUNK = 1024 * 1024
READ_ONLY = stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH


def _check_id(value: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError as e:
        raise ValueError(f"invalid id: {value!r}") from e


def projects_root(data_dir: Path) -> Path:
    return Path(data_dir) / "projects"


def project_dir(data_dir: Path, project_id: str) -> Path:
    return projects_root(data_dir) / _check_id(project_id)


def original_rel_path(project_id: str, recording_id: str, ext: str) -> str:
    ext = ext.lower() if ext.startswith(".") and len(ext) <= 10 and ext[1:].isalnum() else ""
    return f"projects/{_check_id(project_id)}/audio/original/{_check_id(recording_id)}{ext}"


def peaks_path(data_dir: Path, project_id: str, recording_id: str) -> Path:
    return project_dir(data_dir, project_id) / "audio" / "derived" / f"{_check_id(recording_id)}.peaks.json"


def enhanced_rel_path(project_id: str, recording_id: str) -> str:
    return f"projects/{_check_id(project_id)}/audio/derived/{_check_id(recording_id)}.enhanced.wav"


def resolve_inside(data_dir: Path, rel: str) -> Path | None:
    """Resolve a stored relative path; None if it would leave <data_dir>/projects."""
    root = projects_root(data_dir).resolve()
    p = (Path(data_dir) / rel).resolve()
    return p if p.is_relative_to(root) else None


def models_root(data_dir: Path) -> Path:
    return Path(data_dir) / "models"


def resolve_inside_models(data_dir: Path, rel: str) -> Path | None:
    """Resolve a stored relative path; None if it would leave <data_dir>/models.

    Same containment check as `resolve_inside`, but rooted at the model registry's own
    subtree rather than `projects/` (used by `app.model_registry.install` and `delete()`).
    """
    root = models_root(data_dir).resolve()
    p = (Path(data_dir) / rel).resolve()
    return p if p.is_relative_to(root) else None


def make_read_only(path: Path) -> None:
    os.chmod(path, READ_ONLY)


def remove_file(path: Path) -> None:
    """Delete a file even if it is read-only (Windows refuses otherwise)."""
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except FileNotFoundError:
        return
    path.unlink(missing_ok=True)


def remove_tree(path: Path) -> None:
    def onexc(func, p, _exc):
        os.chmod(p, stat.S_IRWXU)
        func(p)

    if path.exists():
        shutil.rmtree(path, onexc=onexc)


def copy_original(
    src: Path,
    dst: Path,
    on_progress: Callable[[int, int], None],
    should_cancel: Callable[[], None],
) -> str:
    """Copy src to dst via dst.part (fsync + atomic rename), make it read-only, return SHA-256.

    should_cancel() raises to abort; the partial file is removed on any failure.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    total = src.stat().st_size
    digest = hashlib.sha256()
    done = 0
    try:
        with open(src, "rb") as fin, open(part, "wb") as fout:
            while True:
                should_cancel()
                buf = fin.read(CHUNK)
                if not buf:
                    break
                fout.write(buf)
                digest.update(buf)
                done += len(buf)
                on_progress(done, total)
            fout.flush()
            os.fsync(fout.fileno())
        os.replace(part, dst)
        make_read_only(dst)
    except BaseException:
        remove_file(part)
        raise
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for buf in iter(lambda: f.read(CHUNK), b""):
            h.update(buf)
    return h.hexdigest()
