"""Project backup (.oviproj) export and restore.

An .oviproj file is a zip archive:
  manifest.json   format version, schema revision, project summary
  data.json       database rows of the project (project, recordings, finished jobs)
  files/...       the project folder: original audio and derived files

Restore never trusts the archive: every entry name is checked (no absolute paths, no '..', no
drive letters, no backslashes, no symlinks), declared sizes are checked against free disk space,
audio hashes are verified, and all IDs are replaced by new ones. Files are unpacked into a staging
folder and moved into place only when everything is valid.
"""

import json
import os
import re
import stat
import uuid
import zipfile
from pathlib import Path

from sqlalchemy import inspect, select

from app.audio import storage
from app.core.errors import EngineError, InvalidParams
from app.database.engine import schema_revision, session_scope
from app.database.models import ProcessingJob, Project, Recording, utc_now
from app.processing.context import JobContext

FORMAT = 1
EXTENSION = ".oviproj"
CHUNK = 1024 * 1024
DISK_MARGIN_BYTES = 100 * 1024 * 1024
FINAL_JOB_STATES = ("completed", "failed", "cancelled")
EXPORTABLE_RECORDINGS = ("imported", "recovered", "processed")
_DRIVE = re.compile(r"^[A-Za-z]:")
_ORIGINAL = re.compile(r"^audio/original/([0-9a-f-]{36})(\.[A-Za-z0-9]{1,8})?$")


def _row(obj) -> dict:
    return {a.key: getattr(obj, a.key) for a in inspect(obj).mapper.column_attrs}


def _columns(model) -> set[str]:
    return {a.key for a in inspect(model).column_attrs}


def staging_dir(data_dir: Path, job_id: str) -> Path:
    return storage.projects_root(data_dir) / f".restore-{job_id}"


def part_path(dest: Path) -> Path:
    return dest.with_name(dest.name + ".part")


def validate_dest(dest_path: object) -> Path:
    if not isinstance(dest_path, str) or not dest_path.lower().endswith(EXTENSION):
        raise InvalidParams(f"destPath must be a file name ending in {EXTENSION}")
    dest = Path(dest_path)
    if not dest.is_absolute() or not dest.parent.is_dir():
        raise InvalidParams("destPath must be in an existing folder")
    return dest


# ---------------------------------------------------------------- export


def export_project(ctx: JobContext) -> dict:
    dest = validate_dest(ctx.params.get("destPath"))
    ctx.progress(0.0, "packing")
    with session_scope(ctx.db) as s:
        project = s.get(Project, ctx.project_id)
        if project is None:
            raise EngineError("NOT_FOUND", "Project not found")
        recs = list(
            s.scalars(
                select(Recording).where(Recording.project_id == project.id, Recording.status.in_(EXPORTABLE_RECORDINGS))
            )
        )
        jobs = list(
            s.scalars(
                select(ProcessingJob).where(
                    ProcessingJob.project_id == project.id, ProcessingJob.status.in_(FINAL_JOB_STATES)
                )
            )
        )
        data = {"project": _row(project), "recordings": [_row(r) for r in recs], "jobs": [_row(j) for j in jobs]}
        manifest = {
            "format": FORMAT,
            "app": "offline-voice-intelligence",
            "schemaRevision": schema_revision(ctx.db),
            "exportedAt": utc_now(),
            "project": {"name": project.name, "recordings": len(recs)},
        }

    root = storage.project_dir(ctx.data_dir, ctx.project_id)
    files: list[tuple[Path, str]] = []
    for r in recs:
        original = storage.resolve_inside(ctx.data_dir, r.original_path)
        if original is None or not original.is_file():
            raise EngineError("FILE_NOT_FOUND", f"The audio file of “{r.file_name}” is missing")
        files.append((original, original.relative_to(root).as_posix()))
        peaks = storage.peaks_path(ctx.data_dir, ctx.project_id, r.id)
        if peaks.is_file():
            files.append((peaks, peaks.relative_to(root).as_posix()))

    total = sum(p.stat().st_size for p, _ in files) or 1
    if ctx.free_space(dest.parent) < total + DISK_MARGIN_BYTES:
        raise EngineError("INSUFFICIENT_DISK", "There is not enough free disk space for the backup")

    part = part_path(dest)
    done = 0
    try:
        with zipfile.ZipFile(part, "w", allowZip64=True) as z:
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2), zipfile.ZIP_DEFLATED)
            z.writestr("data.json", json.dumps(data, ensure_ascii=False), zipfile.ZIP_DEFLATED)
            for path, rel in files:
                info = zipfile.ZipInfo.from_file(path, f"files/{rel}")
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                info.compress_type = zipfile.ZIP_STORED
                with open(path, "rb") as fin, z.open(info, "w", force_zip64=True) as fout:
                    for buf in iter(lambda: fin.read(CHUNK), b""):
                        ctx.check_cancelled()
                        fout.write(buf)
                        done += len(buf)
                        ctx.progress(0.98 * done / total, "packing")
        with open(part, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(part, dest)
    except BaseException:
        storage.remove_file(part)
        raise
    ctx.progress(1.0, "done")
    return {"path": str(dest), "sizeBytes": dest.stat().st_size}


def cleanup_export(ctx: JobContext, job: ProcessingJob) -> None:
    dest = json.loads(job.params_json or "{}").get("destPath")
    if isinstance(dest, str):
        storage.remove_file(part_path(Path(dest)))


# ---------------------------------------------------------------- restore


def _check_entry(info: zipfile.ZipInfo) -> None:
    name = info.filename
    mode = info.external_attr >> 16
    parts = name.rstrip("/").split("/")
    unsafe = (
        not name
        or "\\" in name
        or "\0" in name
        or name.startswith("/")
        or _DRIVE.match(name)
        or any(p in ("", ".", "..") for p in parts)
        or stat.S_ISLNK(mode)
        or not (name in ("manifest.json", "data.json") or (parts[0] == "files" and len(parts) > 1))
    )
    if unsafe:
        raise EngineError("ARCHIVE_UNSAFE", "The backup file contains unsafe entries and was not restored")


def _revision_number(value: object) -> int:
    if isinstance(value, str) and value.isdigit():
        return int(value)
    raise EngineError("ARCHIVE_INVALID", "The backup file is not a valid project backup")


def _read_json(z: zipfile.ZipFile, name: str) -> dict:
    try:
        value = json.loads(z.read(name))
    except (KeyError, ValueError, zipfile.BadZipFile):
        raise EngineError("ARCHIVE_INVALID", "The backup file is not a valid project backup") from None
    if not isinstance(value, dict):
        raise EngineError("ARCHIVE_INVALID", "The backup file is not a valid project backup")
    return value


def _check_manifest(manifest: dict, current_revision: str | None) -> None:
    fmt = manifest.get("format")
    if not isinstance(fmt, int) or isinstance(fmt, bool):
        raise EngineError("ARCHIVE_INVALID", "The backup file is not a valid project backup")
    if fmt > FORMAT:
        raise EngineError("ARCHIVE_NEWER", "This backup was made by a newer version of the application")
    if fmt != FORMAT:
        raise EngineError("ARCHIVE_INVALID", "The backup file is not a valid project backup")
    if _revision_number(manifest.get("schemaRevision")) > _revision_number(current_revision or "0"):
        raise EngineError("ARCHIVE_NEWER", "This backup was made by a newer version of the application")


def _extract(z: zipfile.ZipFile, name: str, dst: Path, ctx: JobContext, on_bytes) -> str:
    """Stream one entry to dst; return its SHA-256."""
    import hashlib

    h = hashlib.sha256()
    dst.parent.mkdir(parents=True, exist_ok=True)
    with z.open(name) as fin, open(dst, "xb") as fout:
        for buf in iter(lambda: fin.read(CHUNK), b""):
            ctx.check_cancelled()
            fout.write(buf)
            h.update(buf)
            on_bytes(len(buf))
        fout.flush()
        os.fsync(fout.fileno())
    return h.hexdigest()


def restore_project(ctx: JobContext) -> dict:
    src = Path(str(ctx.params.get("archivePath", "")))
    ctx.progress(0.0, "verifying")
    if not src.is_file():
        raise EngineError("FILE_NOT_FOUND", "The backup file was not found")
    if not zipfile.is_zipfile(src):
        raise EngineError("ARCHIVE_INVALID", "The backup file is not a valid project backup")

    staging = staging_dir(ctx.data_dir, ctx.job_id)
    final: Path | None = None
    try:
        with zipfile.ZipFile(src) as z:
            infos = z.infolist()
            for info in infos:
                _check_entry(info)
            names = {i.filename for i in infos}
            total = sum(i.file_size for i in infos) or 1
            if ctx.free_space(ctx.data_dir) < total + DISK_MARGIN_BYTES:
                raise EngineError("INSUFFICIENT_DISK", "There is not enough free disk space to restore this backup")
            _check_manifest(_read_json(z, "manifest.json"), schema_revision(ctx.db))
            data = _read_json(z, "data.json")
            project = data.get("project")
            recs = data.get("recordings", [])
            jobs = data.get("jobs", [])
            if not isinstance(project, dict) or not isinstance(recs, list) or not isinstance(jobs, list):
                raise EngineError("ARCHIVE_INVALID", "The backup file is not a valid project backup")
            old_pid = project.get("id")

            new_pid = str(uuid.uuid4())
            id_map: dict[str, str] = {}
            storage.remove_tree(staging)
            staging.mkdir(parents=True)
            done = [0]

            def advance(n: int) -> None:
                done[0] += n
                ctx.progress(0.95 * done[0] / total, "unpacking")

            new_recs = []
            for r in recs:
                if not isinstance(r, dict) or not isinstance(r.get("original_path"), str):
                    raise EngineError("ARCHIVE_INVALID", "The backup file is not a valid project backup")
                rel = r["original_path"].removeprefix(f"projects/{old_pid}/")
                m = _ORIGINAL.match(rel)
                if not m or m.group(1) != r.get("id") or f"files/{rel}" not in names:
                    raise EngineError("ARCHIVE_INVALID", "The backup file is not a valid project backup")
                new_rid = str(uuid.uuid4())
                id_map[r["id"]] = new_rid
                ext = m.group(2) or ""
                dst = staging / "audio" / "original" / f"{new_rid}{ext}"
                digest = _extract(z, f"files/{rel}", dst, ctx, advance)
                if r.get("sha256") and digest != r["sha256"]:
                    raise EngineError("ARCHIVE_CORRUPT", "An audio file in the backup is damaged")
                storage.make_read_only(dst)
                peaks_name = f"files/audio/derived/{r['id']}.peaks.json"
                if peaks_name in names:
                    try:
                        peaks = json.loads(z.read(peaks_name))
                        peaks["recordingId"] = new_rid
                        out = staging / "audio" / "derived" / f"{new_rid}.peaks.json"
                        out.parent.mkdir(parents=True, exist_ok=True)
                        out.write_text(json.dumps(peaks), encoding="utf-8")
                    except (ValueError, TypeError):
                        pass  # peaks are derived data; they are rebuilt when missing
                new_recs.append({**r, "id": new_rid, "original_path": storage.original_rel_path(new_pid, new_rid, ext)})

        ctx.check_cancelled()
        final = storage.project_dir(ctx.data_dir, new_pid)
        os.replace(staging, final)
        _insert_rows(ctx, new_pid, project, new_recs, jobs, id_map)
    except BaseException:
        storage.remove_tree(staging)
        if final is not None:
            storage.remove_tree(final)
        raise
    ctx.progress(1.0, "done")
    return {"projectId": new_pid}


def _insert_rows(ctx: JobContext, new_pid: str, project: dict, recs: list[dict], jobs: list, id_map: dict) -> None:
    rec_cols, job_cols = _columns(Recording), _columns(ProcessingJob)
    with session_scope(ctx.db) as s:
        name = str(project.get("name") or "Restored project")[:180]
        if s.scalar(select(Project.id).where(Project.name == name).limit(1)):
            name = f"{name} (restored)"
        now = utc_now()
        s.add(
            Project(
                id=new_pid,
                name=name,
                description=project.get("description") if isinstance(project.get("description"), str) else None,
                status="active",
                created_at=project.get("created_at") if isinstance(project.get("created_at"), str) else now,
                updated_at=now,
            )
        )
        for r in recs:
            s.add(Recording(**{k: v for k, v in r.items() if k in rec_cols and k != "project_id"}, project_id=new_pid))
        s.flush()
        for j in jobs:
            if not isinstance(j, dict) or j.get("status") not in FINAL_JOB_STATES:
                continue
            fields = {k: v for k, v in j.items() if k in job_cols and k not in ("id", "project_id", "recording_id")}
            s.add(ProcessingJob(**fields, project_id=new_pid, recording_id=id_map.get(j.get("recording_id"))))


def cleanup_restore(ctx: JobContext, job: ProcessingJob) -> None:
    storage.remove_tree(staging_dir(ctx.data_dir, job.id))
