"""Unit tests for model package install/verify and the model_registry repo.

Uses tiny fake packages (a manifest.json plus a couple of small files), not real
model weights - this layer only cares about hashing and file/DB bookkeeping.
"""

import hashlib
import json
from pathlib import Path

import pytest

from app.core.errors import EngineError
from app.database.engine import init_database, session_scope
from app.database.repositories.model_registry import ModelRegistryRepo
from app.model_registry.install import install_from_directory


def _make_fake_package(
    src: Path, files: dict[str, bytes], *, kind: str = "asr", name: str = "fake-model", version: str = "1.0.0"
) -> Path:
    src.mkdir(parents=True)
    entries = []
    for rel, data in files.items():
        (src / rel).write_bytes(data)
        entries.append({"path": rel, "sha256": hashlib.sha256(data).hexdigest(), "sizeBytes": len(data)})
    joined = "".join(f"{e['path']}:{e['sha256']}" for e in sorted(entries, key=lambda e: e["path"]))
    overall = hashlib.sha256(joined.encode())
    manifest = {
        "kind": kind,
        "name": name,
        "version": version,
        "licence": "MIT",
        "sha256": overall.hexdigest(),
        "sizeBytes": sum(len(d) for d in files.values()),
        "files": entries,
    }
    (src / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return src


@pytest.fixture
def db(tmp_path):
    eng = init_database(tmp_path / "registry_db")
    yield eng
    eng.dispose()


def test_install_verifies_and_registers(db, tmp_path):
    src = _make_fake_package(tmp_path / "pkg", files={"a.bin": b"hello", "b.json": b"{}"})
    entry = install_from_directory(db, tmp_path / "data", src)
    assert entry["status"] == "verified"
    assert entry["kind"] == "asr"
    assert entry["name"] == "fake-model"
    assert entry["version"] == "1.0.0"
    assert entry["licence"] == "MIT"
    assert entry["sizeBytes"] == len(b"hello") + len(b"{}")
    installed_dir = tmp_path / "data" / "models" / "asr" / f"{entry['name']}-{entry['version']}"
    assert (installed_dir / "a.bin").read_bytes() == b"hello"
    assert (installed_dir / "b.json").read_bytes() == b"{}"
    with session_scope(db) as s:
        [row] = ModelRegistryRepo(s).list()
        assert row.id == entry["id"]
        assert row.path == f"models/asr/{entry['name']}-{entry['version']}"
        assert not Path(row.path).is_absolute()


def test_install_rejects_tampered_file_before_copying(db, tmp_path):
    src = _make_fake_package(tmp_path / "pkg", files={"a.bin": b"hello"})
    (src / "a.bin").write_bytes(b"tampered")
    with pytest.raises(EngineError) as e:
        install_from_directory(db, tmp_path / "data", src)
    assert e.value.code == "MODEL_HASH_MISMATCH"
    assert not (tmp_path / "data" / "models").exists()
    with session_scope(db) as s:
        assert ModelRegistryRepo(s).list() == []


def test_install_rejects_missing_manifest(db, tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(EngineError) as e:
        install_from_directory(db, tmp_path / "data", tmp_path / "empty")
    assert e.value.code == "MODEL_PACKAGE_INVALID"
    assert not (tmp_path / "data" / "models").exists()


def test_install_rejects_malformed_manifest(db, tmp_path):
    src = tmp_path / "pkg_bad"
    src.mkdir()
    (src / "manifest.json").write_text("not json", encoding="utf-8")
    with pytest.raises(EngineError) as e:
        install_from_directory(db, tmp_path / "data", src)
    assert e.value.code == "MODEL_PACKAGE_INVALID"


def test_install_rejects_missing_listed_file(db, tmp_path):
    src = _make_fake_package(tmp_path / "pkg_missing", files={"a.bin": b"hello"})
    (src / "a.bin").unlink()
    with pytest.raises(EngineError) as e:
        install_from_directory(db, tmp_path / "data", src)
    assert e.value.code == "MODEL_PACKAGE_INVALID"
    assert not (tmp_path / "data" / "models").exists()


def test_remove_deletes_row_and_files(db, tmp_path):
    entry = install_from_directory(
        db, tmp_path / "data", _make_fake_package(tmp_path / "pkg2", files={"a.bin": b"x"})
    )
    with session_scope(db) as s:
        ModelRegistryRepo(s).delete(entry["id"], tmp_path / "data")
    assert not (tmp_path / "data" / "models" / "asr").exists()
    with session_scope(db) as s:
        assert ModelRegistryRepo(s).list() == []


def test_install_rejects_reinstall_of_same_name_version(db, tmp_path):
    src = _make_fake_package(tmp_path / "pkg3", files={"a.bin": b"x"})
    install_from_directory(db, tmp_path / "data", src)
    src2 = _make_fake_package(tmp_path / "pkg3b", files={"a.bin": b"x"})
    with pytest.raises(EngineError) as e:
        install_from_directory(db, tmp_path / "data", src2)
    assert e.value.code == "MODEL_ALREADY_INSTALLED"
    with session_scope(db) as s:
        assert len(ModelRegistryRepo(s).list()) == 1


def test_get_raises_not_found(db):
    with session_scope(db) as s:
        with pytest.raises(EngineError) as e:
            ModelRegistryRepo(s).get("does-not-exist")
        assert e.value.code == "NOT_FOUND"
