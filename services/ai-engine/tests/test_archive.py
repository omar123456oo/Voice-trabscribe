import json
import os
import stat
import zipfile

import pytest

from app.audio import storage
from app.core.errors import EngineError
from app.database.engine import init_database, session_scope
from app.database.models import ProcessingJob, Project, Recording
from app.database.repositories.projects import ProjectsRepo
from app.processing import handlers
from app.processing.context import JobCancelled, JobContext
from app.projects import archive


@pytest.fixture
def env(tmp_path):
    eng = init_database(tmp_path / "data")
    yield eng, tmp_path / "data", tmp_path
    eng.dispose()


def ctx(eng, data, project_id, params, job_id="00000000-0000-4000-8000-000000000000", cancel=lambda: None, stages=None):
    def progress(f, stage=None):
        if stages is not None and stage and (not stages or stages[-1] != stage):
            stages.append(stage)

    return JobContext(job_id, project_id, params, eng, data, progress, cancel)


def make_project(eng, data, audio_fixtures, name="تمرين الشمال"):
    with session_scope(eng) as s:
        pid = ProjectsRepo(s).create(name, "وصف").id
    for f in ("tone.wav", "tone.mp3"):
        handlers.import_audio(ctx(eng, data, pid, {"sourcePath": str(audio_fixtures / f)}))
    with session_scope(eng) as s:
        s.add(
            ProcessingJob(
                project_id=pid,
                job_type="import_audio",
                status="completed",
                progress=1.0,
                params_json=json.dumps({"sourcePath": "/x/tone.wav"}),
            )
        )
        s.add(ProcessingJob(project_id=pid, job_type="import_audio", status="running", progress=0.5))
    return pid


def recordings(eng, pid):
    with session_scope(eng) as s:
        return sorted(
            [
                (r.file_name, r.sha256, r.duration_ms, r.status, r.id, r.original_path)
                for r in s.query(Recording).filter_by(project_id=pid)
            ]
        )


def test_export_includes_recordings_and_jobs_history(env, audio_fixtures):
    eng, data, tmp = env
    pid = make_project(eng, data, audio_fixtures)
    dest = tmp / "out dir" / "backup.oviproj"
    dest.parent.mkdir()
    stages = []
    archive.export_project(ctx(eng, data, pid, {"destPath": str(dest)}, stages=stages))
    assert stages[0] == "packing"
    assert not dest.with_name(dest.name + ".part").exists()
    with zipfile.ZipFile(dest) as z:
        names = set(z.namelist())
        manifest = json.loads(z.read("manifest.json"))
        content = json.loads(z.read("data.json"))
    assert manifest["format"] == 1 and manifest["schemaRevision"] == "0002"
    assert manifest["project"]["name"] == "تمرين الشمال"
    assert len(content["recordings"]) == 2
    assert [j["status"] for j in content["jobs"]] == ["completed"]  # running jobs are not history yet
    for r in content["recordings"]:
        assert "files/" + r["original_path"].split(f"projects/{pid}/", 1)[1] in names
        assert f"files/audio/derived/{r['id']}.peaks.json" in names


def test_export_restore_roundtrip_new_ids_same_content(env, audio_fixtures):
    eng, data, tmp = env
    pid = make_project(eng, data, audio_fixtures)
    dest = tmp / "b.oviproj"
    archive.export_project(ctx(eng, data, pid, {"destPath": str(dest)}))
    result = archive.restore_project(ctx(eng, data, None, {"archivePath": str(dest)}))
    new_pid = result["projectId"]
    assert new_pid != pid
    with session_scope(eng) as s:
        p = s.get(Project, new_pid)
        assert p.name == "تمرين الشمال (restored)"  # a project with that name already exists
        assert p.description == "وصف"
        jobs = s.query(ProcessingJob).filter_by(project_id=new_pid).all()
        assert [j.status for j in jobs] == ["completed"]
    old, new = recordings(eng, pid), recordings(eng, new_pid)
    assert [(n, h, d, st) for n, h, d, st, *_ in old] == [(n, h, d, st) for n, h, d, st, *_ in new]
    assert not {r[4] for r in old} & {r[4] for r in new}
    for *_, rid, rel in new:
        f = data / rel
        assert rel.startswith(f"projects/{new_pid}/") and rid in rel
        assert storage.sha256_file(f) == next(h for n, h, d, st, i, r in new if i == rid)
        assert not os.stat(f).st_mode & stat.S_IWUSR
        peaks = json.loads(storage.peaks_path(data, new_pid, rid).read_text())
        assert peaks["recordingId"] == rid
    # restoring into a fresh installation keeps the plain name
    eng2 = init_database(tmp / "other")
    try:
        r2 = archive.restore_project(ctx(eng2, tmp / "other", None, {"archivePath": str(dest)}))
        with session_scope(eng2) as s:
            assert s.get(Project, r2["projectId"]).name == "تمرين الشمال"
    finally:
        eng2.dispose()


def _tamper(src, dst, extra=None, manifest_update=None):
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename == "manifest.json" and manifest_update:
                m = json.loads(raw)
                m.update(manifest_update)
                raw = json.dumps(m).encode()
            zout.writestr(item, raw)
        for info, raw in extra or []:
            zout.writestr(info, raw)


def _projects(eng):
    with session_scope(eng) as s:
        return s.query(Project).count()


@pytest.mark.parametrize(
    "entry",
    [
        "../evil.txt",
        "files/../../evil.txt",
        "/abs/evil.txt",
        "C:/evil.txt",
        "files\\..\\..\\evil.txt",
        "files/a/../../../x",
    ],
)
def test_restore_rejects_traversal_entry(env, audio_fixtures, entry):
    eng, data, tmp = env
    pid = make_project(eng, data, audio_fixtures)
    good = tmp / "g.oviproj"
    archive.export_project(ctx(eng, data, pid, {"destPath": str(good)}))
    bad = tmp / "bad.oviproj"
    _tamper(good, bad, extra=[(zipfile.ZipInfo(entry), b"x")])
    before = _projects(eng)
    with pytest.raises(EngineError) as e:
        archive.restore_project(ctx(eng, data, None, {"archivePath": str(bad)}))
    assert e.value.code == "ARCHIVE_UNSAFE"
    assert _projects(eng) == before
    assert not (tmp / "evil.txt").exists()


def test_restore_rejects_symlink_entry(env, audio_fixtures):
    eng, data, tmp = env
    pid = make_project(eng, data, audio_fixtures)
    good = tmp / "g.oviproj"
    archive.export_project(ctx(eng, data, pid, {"destPath": str(good)}))
    link = zipfile.ZipInfo("files/audio/link")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    bad = tmp / "bad.oviproj"
    _tamper(good, bad, extra=[(link, b"/etc/passwd")])
    with pytest.raises(EngineError) as e:
        archive.restore_project(ctx(eng, data, None, {"archivePath": str(bad)}))
    assert e.value.code == "ARCHIVE_UNSAFE"


def test_restore_rejects_newer_schema(env, audio_fixtures):
    eng, data, tmp = env
    pid = make_project(eng, data, audio_fixtures)
    good = tmp / "g.oviproj"
    archive.export_project(ctx(eng, data, pid, {"destPath": str(good)}))
    for update, code in (
        ({"schemaRevision": "9999"}, "ARCHIVE_NEWER"),
        ({"format": 2}, "ARCHIVE_NEWER"),
        ({"format": "x"}, "ARCHIVE_INVALID"),
    ):
        bad = tmp / "bad.oviproj"
        _tamper(good, bad, manifest_update=update)
        with pytest.raises(EngineError) as e:
            archive.restore_project(ctx(eng, data, None, {"archivePath": str(bad)}))
        assert e.value.code == code


def test_restore_rejects_tampered_audio(env, audio_fixtures):
    eng, data, tmp = env
    pid = make_project(eng, data, audio_fixtures)
    good = tmp / "g.oviproj"
    archive.export_project(ctx(eng, data, pid, {"destPath": str(good)}))
    bad = tmp / "bad.oviproj"
    with zipfile.ZipFile(good) as zin, zipfile.ZipFile(bad, "w") as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if "/original/" in item.filename and item.filename.endswith(".wav"):
                raw = raw[:-10] + b"\x00" * 10
            zout.writestr(item, raw)
    with pytest.raises(EngineError) as e:
        archive.restore_project(ctx(eng, data, None, {"archivePath": str(bad)}))
    assert e.value.code == "ARCHIVE_CORRUPT"
    assert not any(p.name.startswith(".restore-") for p in (data / "projects").iterdir())


def test_restore_rejects_non_archive(env, tmp_path):
    eng, data, tmp = env
    junk = tmp / "junk.oviproj"
    junk.write_text("not a zip")
    with pytest.raises(EngineError) as e:
        archive.restore_project(ctx(eng, data, None, {"archivePath": str(junk)}))
    assert e.value.code == "ARCHIVE_INVALID"


def test_restore_cancel_leaves_nothing(env, audio_fixtures):
    eng, data, tmp = env
    pid = make_project(eng, data, audio_fixtures)
    good = tmp / "g.oviproj"
    archive.export_project(ctx(eng, data, pid, {"destPath": str(good)}))
    before = _projects(eng)
    dirs_before = set((data / "projects").iterdir())
    calls = [0]

    def cancel_later():
        calls[0] += 1
        if calls[0] > 1:  # after the first audio file is unpacked
            raise JobCancelled()

    with pytest.raises(JobCancelled):
        archive.restore_project(ctx(eng, data, None, {"archivePath": str(good)}, cancel=cancel_later))
    assert _projects(eng) == before
    assert set((data / "projects").iterdir()) == dirs_before


def test_export_cancel_leaves_no_file(env, audio_fixtures):
    eng, data, tmp = env
    pid = make_project(eng, data, audio_fixtures)
    dest = tmp / "c.oviproj"

    def cancel():
        raise JobCancelled()

    with pytest.raises(JobCancelled):
        archive.export_project(ctx(eng, data, pid, {"destPath": str(dest)}, cancel=cancel))
    assert not dest.exists() and not dest.with_name(dest.name + ".part").exists()


def test_rpc_export_and_restore_jobs(engine, audio_fixtures, tmp_path):
    pid = engine.call("projects.create", {"name": "rpc"})["result"]["id"]
    engine.call("audio.import", {"projectId": pid, "paths": [str(audio_fixtures / "tone.wav")]})
    engine.wait_notification(lambda n: n["method"] == "job.updated" and n["params"]["status"] == "completed")
    dest = tmp_path / "rpc.oviproj"
    job = engine.call("projects.export", {"projectId": pid, "destPath": str(dest)})["result"]
    assert job["jobType"] == "export_project" and job["label"] == "rpc.oviproj"
    engine.wait_notification(lambda n: n["params"].get("id") == job["id"] and n["params"]["status"] == "completed")
    r = engine.call("projects.restore", {"archivePath": str(dest)})["result"]
    assert r["projectId"] is None
    done = engine.wait_notification(
        lambda n: n["params"].get("id") == r["id"] and n["params"]["status"] in ("completed", "failed")
    )
    assert done["params"]["status"] == "completed", done
    assert done["params"]["projectId"] not in (None, pid)
    bad = engine.call("projects.export", {"projectId": pid, "destPath": str(tmp_path / "x.zip")})
    assert bad["error"]["code"] == -32602


def test_crash_cleanup_removes_export_part_and_restore_staging(env):
    from app.processing.registry import build_job_manager

    eng, data, tmp = env
    with session_scope(eng) as s:
        pid = ProjectsRepo(s).create("p", None).id
        exp = ProcessingJob(
            project_id=pid,
            job_type="export_project",
            status="running",
            params_json=json.dumps({"destPath": str(tmp / "x.oviproj")}),
        )
        res = ProcessingJob(
            project_id=None,
            job_type="restore_project",
            status="running",
            params_json=json.dumps({"archivePath": str(tmp / "x.oviproj")}),
        )
        s.add_all([exp, res])
        s.flush()
        exp_id, res_id = exp.id, res.id
    part = tmp / "x.oviproj.part"
    part.write_bytes(b"partial")
    staging = archive.staging_dir(data, res_id)
    (staging / "audio" / "original").mkdir(parents=True)
    (staging / "audio" / "original" / "a.wav").write_bytes(b"x")
    storage.make_read_only(staging / "audio" / "original" / "a.wav")

    build_job_manager(eng, data, lambda m, p: None).recover_interrupted()

    assert not part.exists()
    assert not staging.exists()
    with session_scope(eng) as s:
        assert s.get(ProcessingJob, exp_id).status == "failed"
        assert s.get(ProcessingJob, res_id).status == "failed"
