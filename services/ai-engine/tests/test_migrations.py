import sqlite3

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.database.engine import db_path, init_database, schema_revision, session_scope
from app.database.models import Base, Project, Recording

EXPECTED_TABLES = {
    "projects",
    "recordings",
    "processing_jobs",
    "transcript_segments",
    "speakers",
    "speaker_role_assignments",
    "topics",
    "topic_segments",
    "topic_summaries",
    "generated_reports",
    "app_settings",
    "model_registry",
    "processing_logs",
}


def tables(path) -> set[str]:
    con = sqlite3.connect(path)
    try:
        rows = con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    finally:
        con.close()
    return {r[0] for r in rows} - {"alembic_version"}


def test_upgrade_creates_all_13_tables(tmp_path):
    init_database(tmp_path).dispose()
    assert tables(db_path(tmp_path)) == EXPECTED_TABLES


def test_upgrade_twice_is_idempotent_and_keeps_rows(tmp_path):
    eng = init_database(tmp_path)
    with session_scope(eng) as s:
        s.add(Project(name="keep me"))
    eng.dispose()
    eng = init_database(tmp_path)
    with session_scope(eng) as s:
        assert [p.name for p in s.query(Project).all()] == ["keep me"]
    assert schema_revision(eng) == "0002"
    eng.dispose()


def test_models_match_migration(tmp_path):
    eng = init_database(tmp_path)
    with eng.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    eng.dispose()
    assert diff == []


def test_foreign_keys_enforced(tmp_path):
    eng = init_database(tmp_path)
    with pytest.raises(IntegrityError):
        with session_scope(eng) as s:
            s.add(
                Recording(
                    project_id="00000000-0000-4000-8000-000000000000",
                    source="import",
                    original_path="x.wav",
                    file_name="x.wav",
                    status="imported",
                )
            )
    eng.dispose()


def test_pragmas_applied(tmp_path):
    eng = init_database(tmp_path)
    with eng.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert conn.execute(text("PRAGMA busy_timeout")).scalar() == 5000
    eng.dispose()


def test_cascade_delete_project_removes_recordings(tmp_path):
    eng = init_database(tmp_path)
    with session_scope(eng) as s:
        p = Project(name="p")
        s.add(p)
        s.flush()
        s.add(Recording(project_id=p.id, source="import", original_path="a.wav", file_name="a.wav", status="imported"))
    with session_scope(eng) as s:
        s.delete(s.query(Project).one())
    with session_scope(eng) as s:
        assert s.query(Recording).count() == 0
    eng.dispose()


def test_data_dir_with_space_and_arabic(tmp_path):
    d = tmp_path / "dir with space" / "بيانات"
    init_database(d).dispose()
    assert db_path(d).is_file()
    assert tables(db_path(d)) == EXPECTED_TABLES


def test_session_scope_rolls_back_on_error(tmp_path):
    eng = init_database(tmp_path)
    with pytest.raises(RuntimeError):
        with session_scope(eng) as s:
            s.add(Project(name="should vanish"))
            s.flush()
            raise RuntimeError("boom")
    with session_scope(eng) as s:
        assert s.query(Project).count() == 0
    eng.dispose()
