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


def test_install_accepts_fetch_models_script_shaped_manifest(db, tmp_path):
    """C2 regression: scripts/fetch-models.mjs writes files[].name (not .path) and no top-level
    sha256/sizeBytes at all. This is the exact shape it writes (field values trimmed down to tiny
    fake content -- same keys/shape as a real `node scripts/fetch-models.mjs --model small` run,
    confirmed against vendor/models/asr/whisper-small/manifest.json on this machine)."""
    src = tmp_path / "fetched-pkg"
    src.mkdir()
    file_bytes = {
        "config.json": b'{"fake": "config"}',
        "model.bin": b"\x00\x01fake-model-bytes\x02\x03",
        "tokenizer.json": b'{"fake": "tokenizer"}',
        "vocabulary.txt": b"fake\nvocab\n",
    }
    manifest_files = []
    for name, data in file_bytes.items():
        (src / name).write_bytes(data)
        manifest_files.append({"name": name, "sha256": hashlib.sha256(data).hexdigest(), "sizeBytes": len(data)})
    manifest = {
        "id": "asr-small",
        "kind": "asr",
        "name": "whisper-small",
        "version": "536b066274",
        "licence": "MIT",
        "files": manifest_files,
        # deliberately no top-level "sha256"/"sizeBytes" -- fetch-models.mjs never writes them
    }
    (src / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    entry = install_from_directory(db, tmp_path / "data", src)

    assert entry["status"] == "verified"
    assert entry["name"] == "whisper-small"
    assert entry["version"] == "536b066274"
    assert entry["sizeBytes"] == sum(len(d) for d in file_bytes.values())
    installed_dir = tmp_path / "data" / "models" / "asr" / "whisper-small-536b066274"
    for name, data in file_bytes.items():
        assert (installed_dir / name).read_bytes() == data
    with session_scope(db) as s:
        [row] = ModelRegistryRepo(s).list()
        assert row.id == entry["id"]
        assert len(row.sha256) == 64  # derived from the sorted name:sha256 list, not provided


@pytest.mark.parametrize("field", ["kind", "name", "version"])
def test_install_rejects_path_traversal_in_manifest_fields(db, tmp_path, field):
    """C3 regression: a manifest field used to build the install path must never let a package
    write (and, on remove, rmtree) outside <data_dir>/models."""
    src = _make_fake_package(tmp_path / "pkg_traversal", files={"a.bin": b"x"})
    manifest = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    manifest[field] = "1/../../../../escaped" if field != "kind" else "../escaped"
    (src / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(EngineError) as e:
        install_from_directory(db, tmp_path / "data", src)
    assert e.value.code == "MODEL_PACKAGE_INVALID"
    assert not (tmp_path.parent / "escaped").exists()
    assert not (tmp_path / "escaped").exists()


def test_install_rejects_unsupported_kind(db, tmp_path):
    # "vad" became a supported kind in Phase 4 Task 1 -- use a kind that is still
    # outside `_SUPPORTED_KINDS` to keep this test meaningful.
    src = _make_fake_package(tmp_path / "pkg_kind", files={"a.bin": b"x"}, kind="translation")
    with pytest.raises(EngineError) as e:
        install_from_directory(db, tmp_path / "data", src)
    assert e.value.code == "MODEL_PACKAGE_INVALID"


def test_install_rejects_english_only_model_name(db, tmp_path):
    src = _make_fake_package(tmp_path / "pkg_en", files={"a.bin": b"x"}, name="whisper-small.en")
    with pytest.raises(EngineError) as e:
        install_from_directory(db, tmp_path / "data", src)
    assert e.value.code == "MODEL_PACKAGE_INVALID"


def test_install_rejects_negative_file_size(db, tmp_path):
    src = _make_fake_package(tmp_path / "pkg_negsize", files={"a.bin": b"x"})
    manifest = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"][0]["sizeBytes"] = -1
    (src / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(EngineError) as e:
        install_from_directory(db, tmp_path / "data", src)
    assert e.value.code == "MODEL_PACKAGE_INVALID"


def test_install_replaces_orphan_directory_with_no_db_row(db, tmp_path):
    """I5: a leftover directory with no matching DB row (from a previous interrupted install) must
    not permanently block reinstall with MODEL_ALREADY_INSTALLED."""
    data_dir = tmp_path / "data"
    orphan = data_dir / "models" / "asr" / "fake-model-1.0.0"
    orphan.mkdir(parents=True)
    (orphan / "leftover.bin").write_bytes(b"stale partial copy")

    src = _make_fake_package(tmp_path / "pkg_orphan", files={"a.bin": b"hello"})
    entry = install_from_directory(db, data_dir, src)
    assert entry["status"] == "verified"
    assert not (orphan / "leftover.bin").exists()
    assert (orphan / "a.bin").read_bytes() == b"hello"


def test_install_copy_is_atomic_no_temp_dir_left_on_success(db, tmp_path):
    src = _make_fake_package(tmp_path / "pkg_atomic", files={"a.bin": b"hello"})
    install_from_directory(db, tmp_path / "data", src)
    kind_dir = tmp_path / "data" / "models" / "asr"
    assert [p.name for p in kind_dir.iterdir()] == ["fake-model-1.0.0"]


def test_get_raises_not_found(db):
    with session_scope(db) as s:
        with pytest.raises(EngineError) as e:
            ModelRegistryRepo(s).get("does-not-exist")
        assert e.value.code == "NOT_FOUND"
