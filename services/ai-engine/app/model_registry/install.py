"""Install local ASR model packages into the data directory.

Mirrors the app.audio.probe -> Recording pattern: a package is fully validated
before any file is copied or any database row exists, so a bad or tampered
package never leaves a half-installed model behind.

Manifest format (manifest.json at the root of the source directory). Two shapes are
accepted, because the only real producer of these packages (``scripts/fetch-models.mjs``)
does not write the same shape this installer originally required:

    {
      "kind": "asr",
      "name": "whisper-small",
      "version": "1.0.0",
      "licence": "MIT",
      "sha256": "<overall package hash, computed by whoever built the package>",
      "sizeBytes": <overall package size in bytes>,
      "files": [
        {"path": "model.bin", "sha256": "<sha256 of that file's bytes>", "sizeBytes": 123}
      ]
    }

or, the shape ``fetch-models.mjs`` actually writes -- no top-level ``sha256``/``sizeBytes``,
and ``files[].name`` instead of ``files[].path``::

    {
      "kind": "asr", "name": "whisper-small", "version": "536b066274", "licence": "MIT",
      "files": [{"name": "model.bin", "sha256": "...", "sizeBytes": 123}]
    }

When the top-level ``sha256``/``sizeBytes`` are missing, they are derived here: ``sha256``
is the hash of the sorted ``"path:sha256"`` list (the same scheme the installer's own test
fixtures already use for the top-level hash), and ``sizeBytes`` is the sum of every file's
``sizeBytes``. ``files[].name`` is treated exactly like ``files[].path``.

The top-level `sha256`/`sizeBytes` describe the package as a whole and are stored
as-is on the single `model_registry.sha256`/`size_bytes` row columns (one package
can hold several files, but the row only has one hash/size column, matching
catalog.py's one-entry-per-model shape). Each entry under `files` is verified
individually - hashed and size-checked against the bytes on disk - before anything
is copied into the data directory.

`kind`, `name` and `version` are validated against a strict pattern before they are ever
used to build a filesystem path, and only a kind in `_SUPPORTED_KINDS` is accepted -- see
`_SAFE_SEGMENT` and `_SUPPORTED_KINDS`. `.en` (English-only) model names are rejected: only
multilingual Whisper models are supported (Global Constraint). None of the Phase 4 kinds
(`vad`, `denoise`, `diarization`) use `.en`-suffixed names, so this check never fires for
them in practice, but it is cheap to leave unconditional rather than scope it to `kind == "asr"`.
"""

import hashlib
import json
import re
import shutil
import uuid
from pathlib import Path

from sqlalchemy import Engine

from app.audio import storage
from app.audio.storage import sha256_file
from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.repositories.model_registry import ModelRegistryRepo, model_to_dto

_REQUIRED_TOP = ("kind", "name", "version", "licence", "files")
# No '/' (path separator) and no way to spell '..' alone -- checked separately below too, since a
# regex permitting '.' cannot otherwise rule out the two-character string "..".
_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
# The model kinds this phase installs or runs (see app.model_registry.catalog); keep this a
# tuple, not the full `modelKindSchema` set, so a package can never claim a kind the engine does
# not actually support yet.
_SUPPORTED_KINDS = ("asr", "vad", "denoise", "diarization", "llm")


def _invalid(message: str) -> EngineError:
    return EngineError("MODEL_PACKAGE_INVALID", message)


def _check_segment(value: object, field: str) -> str:
    if not isinstance(value, str) or not _SAFE_SEGMENT.match(value) or value in (".", ".."):
        raise _invalid(f"invalid {field}: {value!r}")
    return value


def _normalize_files(files: object) -> list[dict]:
    if not isinstance(files, list) or not files:
        raise _invalid("manifest.json 'files' must be a non-empty list")
    normalized = []
    for f in files:
        if not isinstance(f, dict) or not all(k in f for k in ("sha256", "sizeBytes")):
            raise _invalid("each entry in 'files' needs a path/name, sha256 and sizeBytes")
        rel = f.get("path", f.get("name"))
        if not isinstance(rel, str) or not rel:
            raise _invalid("each entry in 'files' needs a 'path' or 'name'")
        size = f["sizeBytes"]
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise _invalid(f"file '{rel}' has an invalid sizeBytes")
        sha = f["sha256"]
        if not isinstance(sha, str) or not sha:
            raise _invalid(f"file '{rel}' has an invalid sha256")
        normalized.append({"path": rel, "sha256": sha, "sizeBytes": size})
    return normalized


def _load_manifest(src_dir: Path) -> dict:
    manifest_path = src_dir / "manifest.json"
    if not manifest_path.is_file():
        raise _invalid("manifest.json not found in package directory")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise _invalid("manifest.json could not be read as JSON") from e
    if not isinstance(manifest, dict):
        raise _invalid("manifest.json must contain a JSON object")
    for key in _REQUIRED_TOP:
        if key not in manifest:
            raise _invalid(f"manifest.json is missing required field '{key}'")

    files = _normalize_files(manifest["files"])
    manifest["files"] = files

    # fetch-models.mjs does not write a top-level sha256/sizeBytes for the package as a whole --
    # only a per-file hash and size (C2). Derive them the same way the installer's own tests do.
    if "sha256" not in manifest:
        joined = "".join(f"{e['path']}:{e['sha256']}" for e in sorted(files, key=lambda e: e["path"]))
        manifest["sha256"] = hashlib.sha256(joined.encode()).hexdigest()
    if "sizeBytes" not in manifest:
        manifest["sizeBytes"] = sum(e["sizeBytes"] for e in files)

    size = manifest["sizeBytes"]
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise _invalid("manifest.json 'sizeBytes' must be a non-negative integer")
    if not isinstance(manifest["sha256"], str) or not manifest["sha256"]:
        raise _invalid("manifest.json 'sha256' must be a non-empty string")

    kind = manifest["kind"]
    if kind not in _SUPPORTED_KINDS:
        raise _invalid(f"unsupported model kind: {kind!r}")
    name = _check_segment(manifest["name"], "name")
    if name.endswith(".en"):
        raise _invalid("English-only (.en) models are not supported; install a multilingual model")
    _check_segment(manifest["version"], "version")

    return manifest


def _verify_files(src_dir: Path, files: list[dict]) -> None:
    """Hash and size-check every listed file against the manifest before any copy happens."""
    src_root = src_dir.resolve()
    for f in files:
        rel = f["path"]
        path = (src_dir / rel).resolve()
        if not path.is_relative_to(src_root):
            raise _invalid(f"package file escapes package directory: {rel}")
        if not path.is_file():
            raise _invalid(f"package file missing: {rel}")
        if path.stat().st_size != f["sizeBytes"]:
            raise EngineError("MODEL_HASH_MISMATCH", f"size mismatch for {rel}")
        if sha256_file(path) != f["sha256"]:
            raise EngineError("MODEL_HASH_MISMATCH", f"hash mismatch for {rel}")


def install_from_directory(db: Engine, data_dir: Path, src_dir: Path) -> dict:
    """Verify a local model package against its manifest, then install and register it.

    Every file is hashed against manifest.json before any file is copied into
    `data_dir` and before any `model_registry` row is inserted. The copy itself lands in a
    temporary sibling directory first and is only renamed (atomically, on the same filesystem)
    into its final place once every file has copied successfully (I5): an interrupted copy
    never leaves a half-written model directory at the real install path.
    """
    src_dir = Path(src_dir)
    data_dir = Path(data_dir)

    manifest = _load_manifest(src_dir)
    _verify_files(src_dir, manifest["files"])

    kind = str(manifest["kind"])
    name = str(manifest["name"])
    version = str(manifest["version"])
    rel_path = f"models/{kind}/{name}-{version}"
    dest = storage.resolve_inside_models(data_dir, rel_path)
    if dest is None:
        # Unreachable given the `_check_segment` validation above, but kept as a second,
        # independent containment check (the same `resolve_inside*` pattern used for backups
        # and recordings), not just the string validation (C3).
        raise _invalid("model package path escapes the models directory")

    with session_scope(db) as s:
        existing_row = ModelRegistryRepo(s).find_by_path(rel_path)
    if dest.exists() and existing_row is None:
        # A directory at this path with no matching DB row is an orphan from a previous
        # interrupted install (I5) -- not a real reinstall attempt. Replace it instead of
        # refusing forever with MODEL_ALREADY_INSTALLED.
        shutil.rmtree(dest, ignore_errors=True)
    if dest.exists():
        raise EngineError("MODEL_ALREADY_INSTALLED", f"{name}-{version} is already installed")

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.parent / f".{dest.name}.tmp-{uuid.uuid4().hex}"
    tmp_dest.mkdir(parents=True)
    try:
        for f in manifest["files"]:
            dst_path = tmp_dest / f["path"]
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_dir / f["path"], dst_path)
        tmp_dest.rename(dest)
    except OSError:
        shutil.rmtree(tmp_dest, ignore_errors=True)
        shutil.rmtree(dest, ignore_errors=True)
        raise

    with session_scope(db) as s:
        entry = ModelRegistryRepo(s).create(
            kind=kind,
            name=name,
            version=version,
            path=rel_path,
            sha256=str(manifest["sha256"]),
            size_bytes=int(manifest["sizeBytes"]),
            licence=str(manifest["licence"]),
            status="verified",
        )
        return model_to_dto(entry)
