"""Install local ASR model packages into the data directory.

Mirrors the app.audio.probe -> Recording pattern: a package is fully validated
before any file is copied or any database row exists, so a bad or tampered
package never leaves a half-installed model behind.

Manifest format (manifest.json at the root of the source directory)::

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

The top-level `sha256`/`sizeBytes` describe the package as a whole and are stored
as-is on the single `model_registry.sha256`/`size_bytes` row columns (one package
can hold several files, but the row only has one hash/size column, matching
catalog.py's one-entry-per-model shape). Each entry under `files` is verified
individually - hashed and size-checked against the bytes on disk - before anything
is copied into the data directory.
"""

import json
import shutil
from pathlib import Path

from sqlalchemy import Engine

from app.audio.storage import sha256_file
from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.repositories.model_registry import ModelRegistryRepo, model_to_dto

_REQUIRED_TOP = ("kind", "name", "version", "licence", "sha256", "sizeBytes", "files")


def _invalid(message: str) -> EngineError:
    return EngineError("MODEL_PACKAGE_INVALID", message)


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
    files = manifest["files"]
    if not isinstance(files, list) or not files:
        raise _invalid("manifest.json 'files' must be a non-empty list")
    for f in files:
        if not isinstance(f, dict) or not all(k in f for k in ("path", "sha256", "sizeBytes")):
            raise _invalid("each entry in 'files' needs path, sha256 and sizeBytes")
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
    `data_dir` and before any `model_registry` row is inserted.
    """
    src_dir = Path(src_dir)
    data_dir = Path(data_dir)

    manifest = _load_manifest(src_dir)
    _verify_files(src_dir, manifest["files"])

    kind = str(manifest["kind"])
    name = str(manifest["name"])
    version = str(manifest["version"])
    rel_path = f"models/{kind}/{name}-{version}"
    dest = data_dir / rel_path
    if dest.exists():
        raise EngineError("MODEL_ALREADY_INSTALLED", f"{name}-{version} is already installed")

    dest.mkdir(parents=True)
    try:
        for f in manifest["files"]:
            dst_path = dest / f["path"]
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_dir / f["path"], dst_path)
    except OSError:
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
