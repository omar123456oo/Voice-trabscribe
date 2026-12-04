import os
import stat


def test_delete_removes_rows_and_files_even_readonly(engine, audio_fixtures, tmp_path):
    pid = engine.call("projects.create", {"name": "to delete"})["result"]["id"]
    other = engine.call("projects.create", {"name": "keep"})["result"]["id"]
    engine.call("audio.import", {"projectId": pid, "paths": [str(audio_fixtures / "tone.wav")]})
    engine.wait_notification(lambda n: n["method"] == "job.updated" and n["params"]["status"] == "completed")
    [rec] = engine.call("recordings.list", {"projectId": pid})["result"]
    project_dir = tmp_path / "data" / "projects" / pid
    original = next((project_dir / "audio" / "original").iterdir())
    assert not os.stat(original).st_mode & stat.S_IWUSR

    assert engine.call("projects.delete", {"id": pid})["result"] == {"ok": True}
    assert not project_dir.exists()
    assert engine.call("projects.get", {"id": pid})["error"]["data"]["code"] == "NOT_FOUND"
    assert engine.call("recordings.path", {"id": rec["id"]})["error"]["data"]["code"] == "NOT_FOUND"
    assert engine.call("jobs.list", {"projectId": pid})["result"] == []
    assert engine.call("projects.get", {"id": other})["result"]["name"] == "keep"


def test_rename_archive_and_search_over_rpc(engine):
    pid = engine.call("projects.create", {"name": "قديم"})["result"]["id"]
    assert engine.call("projects.rename", {"id": pid, "name": "تمرين"})["result"]["name"] == "تمرين"
    assert engine.call("projects.set_archived", {"id": pid, "archived": True})["result"]["status"] == "archived"
    assert engine.call("projects.list", {})["result"] == []
    found = engine.call("projects.list", {"status": "all", "query": "تمر"})["result"]
    assert [p["id"] for p in found] == [pid]
    bad = engine.call("projects.set_archived", {"id": pid, "archived": "yes"})
    assert bad["error"]["code"] == -32602
