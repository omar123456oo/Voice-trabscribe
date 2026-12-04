import pytest

from app.database.engine import init_database, session_scope
from app.database.models import ModelRegistryEntry, ProcessingJob, Project, Recording
from app.database.repositories.dashboard import dashboard_stats


@pytest.fixture
def eng(tmp_path):
    e = init_database(tmp_path)
    yield e
    e.dispose()


def test_dashboard_stats_empty_db_all_zero(eng, tmp_path):
    with session_scope(eng) as s:
        st = dashboard_stats(s, tmp_path)
    assert st["totalProjects"] == 0
    assert st["totalRecordings"] == 0
    assert st["processedRecordings"] == 0
    assert st["jobs"] == {"queued": 0, "running": 0, "failed": 0, "completed": 0}
    assert st["models"] == {"installed": 0, "verified": 0}
    assert st["recentProjects"] == []
    assert st["storage"]["dataDirBytes"] > 0  # the database file itself
    assert st["storage"]["diskTotalBytes"] >= st["storage"]["diskFreeBytes"] > 0


def test_dashboard_stats_counts_jobs_by_status(eng, tmp_path):
    with session_scope(eng) as s:
        p = Project(name="p")
        s.add(p)
        s.flush()
        for status in ["queued", "queued", "running", "failed", "completed", "completed", "completed", "cancelled"]:
            s.add(ProcessingJob(project_id=p.id, job_type="transcription", status=status))
        s.add(Recording(project_id=p.id, source="import", original_path="a", file_name="a", status="processed"))
        s.add(Recording(project_id=p.id, source="import", original_path="b", file_name="b", status="imported"))
        s.add(
            ModelRegistryEntry(
                kind="asr",
                name="whisper-small",
                version="1",
                path="m",
                sha256="0" * 64,
                size_bytes=1,
                licence="MIT",
                status="verified",
            )
        )
        s.add(
            ModelRegistryEntry(
                kind="vad",
                name="silero",
                version="5",
                path="v",
                sha256="1" * 64,
                size_bytes=1,
                licence="MIT",
                status="installed",
            )
        )
        s.add(
            ModelRegistryEntry(
                kind="llm",
                name="bad",
                version="1",
                path="x",
                sha256="2" * 64,
                size_bytes=1,
                licence="Apache-2.0",
                status="invalid",
            )
        )
    with session_scope(eng) as s:
        st = dashboard_stats(s, tmp_path)
    assert st["jobs"] == {"queued": 2, "running": 1, "failed": 1, "completed": 3}
    assert st["totalProjects"] == 1
    assert st["totalRecordings"] == 2
    assert st["processedRecordings"] == 1
    assert st["models"] == {"installed": 2, "verified": 1}
    assert [p["name"] for p in st["recentProjects"]] == ["p"]


def test_recent_projects_limited_to_5(eng, tmp_path):
    with session_scope(eng) as s:
        for i in range(7):
            s.add(Project(name=f"p{i}"))
    with session_scope(eng) as s:
        st = dashboard_stats(s, tmp_path)
    assert len(st["recentProjects"]) == 5
    assert st["totalProjects"] == 7


def test_rpc_dashboard_stats(engine):
    engine.call("projects.create", {"name": "x"})
    st = engine.call("dashboard.stats", {})["result"]
    assert st["totalProjects"] == 1
