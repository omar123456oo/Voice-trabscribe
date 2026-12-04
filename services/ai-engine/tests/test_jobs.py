import threading
import time

import pytest

from app.core.errors import EngineError
from app.database.engine import init_database, session_scope
from app.database.models import ProcessingJob
from app.database.repositories.projects import ProjectsRepo
from app.processing.context import JobContext
from app.processing.jobs import DISK_FULL_MESSAGE, INTERRUPTED_MESSAGE, JobManager


class Recorder:
    def __init__(self):
        self.events: list[dict] = []
        self.lock = threading.Lock()

    def __call__(self, method, params):
        assert method == "job.updated"
        with self.lock:
            self.events.append(params)


@pytest.fixture
def env(tmp_path):
    eng = init_database(tmp_path)
    with session_scope(eng) as s:
        pid = ProjectsRepo(s).create("p", None).id
    yield eng, tmp_path, pid
    eng.dispose()


def make(env, handlers, cleanups=None, throttle=0.25):
    eng, data, _ = env
    rec = Recorder()
    m = JobManager(eng, data, rec, handlers=handlers, cleanups=cleanups or {}, throttle_s=throttle)
    return m, rec


def status(eng, job_id):
    with session_scope(eng) as s:
        return s.get(ProcessingJob, job_id).status


def test_jobs_run_one_at_a_time_in_order(env):
    order, active, peak = [], [0], [0]
    lock = threading.Lock()

    def h(ctx: JobContext):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        order.append(ctx.params["n"])
        with lock:
            active[0] -= 1
        return {"n": ctx.params["n"]}

    m, _ = make(env, {"import_audio": h})
    ids = [m.submit("import_audio", env[2], {"n": i})["id"] for i in range(4)]
    m.start()
    assert m.wait_idle(10)
    m.stop()
    assert order == [0, 1, 2, 3]
    assert peak[0] == 1
    assert all(status(env[0], i) == "completed" for i in ids)


def test_cancel_queued_job(env):
    gate = threading.Event()

    def h(ctx):
        gate.wait(5)

    m, rec = make(env, {"import_audio": h})
    m.start()
    first = m.submit("import_audio", env[2], {})
    second = m.submit("import_audio", env[2], {})
    dto = m.cancel(second["id"])
    assert dto["status"] == "cancelled"
    gate.set()
    assert m.wait_idle(5)
    m.stop()
    assert status(env[0], first["id"]) == "completed"
    assert status(env[0], second["id"]) == "cancelled"


def test_cancel_running_job_cleans_up(env):
    started, cleaned = threading.Event(), []

    def h(ctx):
        started.set()
        while True:
            ctx.check_cancelled()
            time.sleep(0.01)

    m, rec = make(env, {"import_audio": h})
    m.start()
    job = m.submit("import_audio", env[2], {})
    assert started.wait(5)
    m.cancel(job["id"])
    assert m.wait_idle(5)
    m.stop()
    assert status(env[0], job["id"]) == "cancelled"
    assert rec.events[-1]["status"] == "cancelled"
    assert cleaned == []


def test_failed_handler_records_message(env):
    def bad(ctx):
        raise EngineError("CORRUPT_FILE", "The file is damaged or is not an audio file")

    def boom(ctx):
        raise RuntimeError("secret")

    m, _ = make(env, {"import_audio": bad, "export_project": boom})
    a = m.submit("import_audio", env[2], {})
    b = m.submit("export_project", env[2], {})
    m.start()
    assert m.wait_idle(5)
    m.stop()
    jobs = {j["id"]: j for j in m.list()}
    assert jobs[a["id"]]["status"] == "failed"
    assert jobs[a["id"]]["errorMessage"] == "The file is damaged or is not an audio file"
    assert jobs[b["id"]]["errorMessage"] == "Unexpected error while processing"


def test_disk_full_during_job_gets_clear_message(env):
    def full(ctx):
        raise OSError(28, "No space left on device")

    m, _ = make(env, {"import_audio": full})
    a = m.submit("import_audio", env[2], {})
    m.start()
    assert m.wait_idle(5)
    m.stop()
    [job] = [j for j in m.list() if j["id"] == a["id"]]
    assert job["status"] == "failed"
    assert job["errorMessage"] == DISK_FULL_MESSAGE


def test_recover_interrupted_marks_failed(env):
    eng, _, pid = env
    cleaned = []
    with session_scope(eng) as s:
        j = ProcessingJob(project_id=pid, job_type="import_audio", status="running", recording_id=None)
        q = ProcessingJob(project_id=pid, job_type="import_audio", status="queued")
        s.add_all([j, q])
        s.flush()
        jid, qid = j.id, q.id
    cleanups = {"import_audio": lambda ctx, job: cleaned.append(job.id)}
    m, _ = make(env, {"import_audio": lambda ctx: None}, cleanups=cleanups)
    m.recover_interrupted()
    assert status(eng, jid) == "failed"
    assert status(eng, qid) == "queued"
    assert cleaned == [jid]
    with session_scope(eng) as s:
        assert s.get(ProcessingJob, jid).error_message == INTERRUPTED_MESSAGE


def test_progress_notifications_throttled(env):
    def h(ctx):
        for i in range(200):
            ctx.progress(i / 200, "copying")
            time.sleep(0.001)

    m, rec = make(env, {"import_audio": h}, throttle=0.1)
    m.start()
    m.submit("import_audio", env[2], {})
    assert m.wait_idle(5)
    m.stop()
    running = [e for e in rec.events if e["status"] == "running"]
    assert 1 <= len(running) <= 8  # ~0.2 s of work at 0.1 s throttle, plus the start event
    assert rec.events[-1]["status"] == "completed"
    assert rec.events[-1]["progress"] == 1.0


def test_delete_project_cancels_its_jobs(env):
    started = threading.Event()

    def h(ctx):
        started.set()
        while True:
            ctx.check_cancelled()
            time.sleep(0.01)

    m, _ = make(env, {"import_audio": h})
    m.start()
    a = m.submit("import_audio", env[2], {})
    b = m.submit("import_audio", env[2], {})
    assert started.wait(5)
    assert m.cancel_project(env[2], timeout=5) is True
    m.stop()
    assert status(env[0], a["id"]) == "cancelled"
    assert status(env[0], b["id"]) == "cancelled"


def test_stop_interrupts_running_job(env):
    started = threading.Event()

    def h(ctx):
        started.set()
        while True:
            ctx.check_cancelled()
            time.sleep(0.01)

    m, _ = make(env, {"import_audio": h})
    m.start()
    j = m.submit("import_audio", env[2], {})
    assert started.wait(5)
    m.stop(timeout=5)
    with session_scope(env[0]) as s:
        row = s.get(ProcessingJob, j["id"])
        assert row.status == "failed"
        assert row.error_message == INTERRUPTED_MESSAGE


def test_rpc_audio_import_runs_job(engine, audio_fixtures):
    pid = engine.call("projects.create", {"name": "imp"})["result"]["id"]
    jobs = engine.call("audio.import", {"projectId": pid, "paths": [str(audio_fixtures / "tone.wav")]})["result"]
    assert jobs[0]["jobType"] == "import_audio" and jobs[0]["status"] in ("queued", "running")
    done = engine.wait_notification(
        lambda n: n["method"] == "job.updated" and n["params"]["status"] in ("completed", "failed")
    )["params"]
    assert done["status"] == "completed" and done["recordingId"]
    recs = engine.call("recordings.list", {"projectId": pid})["result"]
    assert [r["status"] for r in recs] == ["imported"]
    listed = engine.call("jobs.list", {"projectId": pid})["result"]
    assert listed[0]["status"] == "completed"


def test_rpc_audio_import_unknown_project(engine):
    r = engine.call("audio.import", {"projectId": "3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11", "paths": ["/x.wav"]})
    assert r["error"]["data"]["code"] == "NOT_FOUND"
