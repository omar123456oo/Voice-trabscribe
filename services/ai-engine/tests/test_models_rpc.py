"""RPC roundtrip tests for models.list / models.install / models.remove / models.recommended."""

import hashlib
import json
from pathlib import Path


def _make_fake_package(src: Path, files: dict[str, bytes]) -> Path:
    src.mkdir(parents=True)
    entries = []
    for rel, data in files.items():
        (src / rel).write_bytes(data)
        entries.append({"path": rel, "sha256": hashlib.sha256(data).hexdigest(), "sizeBytes": len(data)})
    overall = hashlib.sha256(
        "".join(f"{e['path']}:{e['sha256']}" for e in sorted(entries, key=lambda e: e["path"])).encode()
    )
    manifest = {
        "kind": "asr",
        "name": "fake-model",
        "version": "1.0.0",
        "licence": "MIT",
        "sha256": overall.hexdigest(),
        "sizeBytes": sum(len(d) for d in files.values()),
        "files": entries,
    }
    (src / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return src


def test_models_list_empty_then_install_then_list(engine, tmp_path):
    assert engine.call("models.list", {})["result"] == []

    pkg = _make_fake_package(tmp_path / "pkg", files={"a.bin": b"hello"})
    installed = engine.call("models.install", {"path": str(pkg)})["result"]
    assert installed["status"] == "verified"
    assert installed["name"] == "fake-model"

    listed = engine.call("models.list", {})["result"]
    assert [m["id"] for m in listed] == [installed["id"]]


def test_models_install_rejects_bad_package(engine, tmp_path):
    (tmp_path / "empty_pkg").mkdir()
    resp = engine.call("models.install", {"path": str(tmp_path / "empty_pkg")})
    assert resp["error"]["data"]["code"] == "MODEL_PACKAGE_INVALID"


def test_models_remove_deletes_entry(engine, tmp_path):
    pkg = _make_fake_package(tmp_path / "pkg2", files={"a.bin": b"x"})
    installed = engine.call("models.install", {"path": str(pkg)})["result"]
    assert engine.call("models.remove", {"id": installed["id"]})["result"] == {"ok": True}
    assert engine.call("models.list", {})["result"] == []


def test_models_recommended_returns_catalog_key(engine):
    result = engine.call("models.recommended", {})["result"]
    assert result["modelKey"] in ("small", "medium", "large-v3-turbo", "large-v3")
    assert isinstance(result["reason"], str) and result["reason"]
