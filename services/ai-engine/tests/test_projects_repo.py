import uuid

import pytest

from app.core.errors import EngineError, InvalidParams
from app.database.engine import init_database, session_scope
from app.database.repositories.projects import ProjectsRepo, project_to_dto

ARABIC = "مشروع تجريبي – Test 1"


@pytest.fixture
def eng(tmp_path):
    e = init_database(tmp_path)
    yield e
    e.dispose()


def test_create_and_list_arabic_name_roundtrip(eng):
    with session_scope(eng) as s:
        created = project_to_dto(ProjectsRepo(s).create(ARABIC, None))
    with session_scope(eng) as s:
        [p] = [project_to_dto(x) for x in ProjectsRepo(s).list()]
    assert p["name"] == ARABIC
    assert p == created
    assert uuid.UUID(p["id"]).version == 4
    assert p["status"] == "active"
    assert p["description"] is None


def test_create_trims_and_validates_name(eng):
    with session_scope(eng) as s:
        repo = ProjectsRepo(s)
        assert repo.create("  padded  ", "  desc ").name == "padded"
        with pytest.raises(InvalidParams):
            repo.create("   ", None)
        with pytest.raises(InvalidParams):
            repo.create("x" * 201, None)
        with pytest.raises(InvalidParams):
            repo.create("ok", "d" * 2001)


def test_list_orders_by_updated_desc_and_limits(eng):
    with session_scope(eng) as s:
        repo = ProjectsRepo(s)
        for i in range(3):
            repo.create(f"p{i}", None)
    with session_scope(eng) as s:
        names = [p.name for p in ProjectsRepo(s).list(limit=2)]
    assert names == ["p2", "p1"]


def test_list_excludes_archived_by_default(eng):
    with session_scope(eng) as s:
        repo = ProjectsRepo(s)
        repo.create("live", None)
        repo.create("old", None).status = "archived"
    with session_scope(eng) as s:
        assert [p.name for p in ProjectsRepo(s).list()] == ["live"]
        assert {p.name for p in ProjectsRepo(s).list(include_archived=True)} == {"live", "old"}


def test_rpc_projects_create_arabic_roundtrip(engine):
    r = engine.call("projects.create", {"name": ARABIC, "description": "وصف"})
    assert r["result"]["name"] == ARABIC
    listed = engine.call("projects.list", {})["result"]
    assert [p["name"] for p in listed] == [ARABIC]
    assert listed[0]["description"] == "وصف"


def test_rpc_projects_create_rejects_blank(engine):
    r = engine.call("projects.create", {"name": " "})
    assert r["error"]["code"] == -32602


def test_rpc_projects_list_rejects_bad_limit(engine):
    assert engine.call("projects.list", {"limit": 0})["error"]["code"] == -32602
    assert engine.call("projects.list", {"limit": "5"})["error"]["code"] == -32602


def test_rpc_settings_set_and_get(engine):
    assert engine.call("settings.get", {})["result"] == {}
    r = engine.call("settings.set", {"key": "ui.language", "value": "ar"})
    assert r["result"] == {"ui.language": "ar"}
    assert engine.call("settings.get", {})["result"] == {"ui.language": "ar"}


def test_rpc_settings_set_rejects_unknown_key_and_value(engine):
    assert engine.call("settings.set", {"key": "evil", "value": "x"})["error"]["code"] == -32602
    assert engine.call("settings.set", {"key": "ui.language", "value": "fr"})["error"]["code"] == -32602


def test_ready_reports_schema_revision(tmp_path):
    from tests.conftest import EngineProc

    e = EngineProc(tmp_path / "d")
    try:
        ready = e.read_message()
        assert ready["params"]["schemaRevision"] == "0002"
    finally:
        e.close()


def _mk(eng, *names):
    with session_scope(eng) as s:
        return [ProjectsRepo(s).create(n, None).id for n in names]


def test_list_query_matches_arabic_substring(eng):
    _mk(eng, "تمرين الشمال", "Exercise South", "مراقبة جوية")
    with session_scope(eng) as s:
        r = ProjectsRepo(s)
        assert [p.name for p in r.list(query="الشمال")] == ["تمرين الشمال"]
        assert [p.name for p in r.list(query="exercise")] == ["Exercise South"]
        assert [p.name for p in r.list(query="100%_")] == []
        assert len(r.list(query="")) == 3


def test_rename_validates(eng):
    [pid] = _mk(eng, "old")
    with session_scope(eng) as s:
        r = ProjectsRepo(s)
        with pytest.raises(InvalidParams):
            r.rename(pid, "   ")
        with pytest.raises(InvalidParams):
            r.rename(pid, "x" * 201)
        p = r.rename(pid, "  جديد ")
        assert p.name == "جديد"


def test_archive_hides_from_default_list(eng):
    a, b = _mk(eng, "a", "b")
    with session_scope(eng) as s:
        r = ProjectsRepo(s)
        assert r.set_archived(a, True).status == "archived"
        assert [p.id for p in r.list()] == [b]
        assert [p.id for p in r.list(status="archived")] == [a]
        assert {p.id for p in r.list(status="all")} == {a, b}
        assert {p.id for p in r.list(include_archived=True)} == {a, b}
        assert r.set_archived(a, False).status == "active"


def test_get_unknown_returns_not_found(eng):
    with session_scope(eng) as s:
        with pytest.raises(EngineError) as e:
            ProjectsRepo(s).get(str(uuid.uuid4()))
        assert e.value.code == "NOT_FOUND"
