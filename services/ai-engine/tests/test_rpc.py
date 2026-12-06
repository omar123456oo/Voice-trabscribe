import io
import json

import pytest

from app.api.rpc import RpcServer
from app.core.errors import EngineError, InvalidParams

ARABIC = "مشروع تجريبي – Test 1"


def run_server(server: RpcServer, *lines: str) -> list[dict]:
    out = io.StringIO()
    server.serve(io.StringIO("".join(line + "\n" for line in lines)), out)
    return [json.loads(x) for x in out.getvalue().splitlines()]


def req(id_, method, params=None) -> str:
    m = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params is not None:
        m["params"] = params
    return json.dumps(m, ensure_ascii=False)


@pytest.fixture
def server():
    s = RpcServer()
    s.register("echo", lambda p: p)

    def bad(p):
        raise InvalidParams("name is required")

    def app_err(p):
        raise EngineError("NOT_FOUND", "project not found")

    def app_err_with_data(p):
        # Mirrors the real transcribe-job case (app.transcription.handlers.make_transcribe_handler):
        # EngineError("ALREADY_TRANSCRIBED", ..., data={"editedSegments": 1}).
        raise EngineError("ALREADY_TRANSCRIBED", "already transcribed", data={"editedSegments": 1})

    def boom(p):
        raise RuntimeError("secret internals")

    s.register("bad", bad)
    s.register("app_err", app_err)
    s.register("app_err_with_data", app_err_with_data)
    s.register("boom", boom)
    return s


def test_ping_roundtrip(engine):
    reply = engine.call("system.ping")
    assert reply == {"jsonrpc": "2.0", "id": 1, "result": {"pong": True}}


def test_unknown_method_returns_32601(server):
    [r] = run_server(server, req(1, "nope"))
    assert r["error"]["code"] == -32601
    assert r["id"] == 1


def test_malformed_line_returns_32700_and_server_continues(server):
    r1, r2 = run_server(server, "{not json", req(2, "echo", {"a": 1}))
    assert r1["error"]["code"] == -32700
    assert r1["id"] is None
    assert r2 == {"jsonrpc": "2.0", "id": 2, "result": {"a": 1}}


def test_invalid_request_shape_returns_32600(server):
    [r] = run_server(server, json.dumps({"jsonrpc": "2.0", "id": 3, "method": 5}))
    assert r["error"]["code"] == -32600


def test_invalid_params_returns_32602(server):
    [r] = run_server(server, req(1, "bad", {}))
    assert r["error"]["code"] == -32602
    assert "name is required" in r["error"]["message"]


def test_params_must_be_object(server):
    [r] = run_server(server, req(1, "echo", [1, 2]))
    assert r["error"]["code"] == -32602


def test_engine_error_maps_to_32000_with_code(server):
    [r] = run_server(server, req(1, "app_err"))
    assert r["error"]["code"] == -32000
    assert r["error"]["data"]["code"] == "NOT_FOUND"
    assert "data" not in r["error"]["data"]  # no extra payload: nothing to nest


def test_engine_error_data_reaches_the_wire_nested_under_data(server):
    """EngineError's optional `data` (e.g. ALREADY_TRANSCRIBED's editedSegments count) must reach the
    client nested under its own "data" key, never splatted into the envelope -- so it can never collide
    with (and silently clobber) the outer "code" field."""
    [r] = run_server(server, req(1, "app_err_with_data"))
    assert r["error"]["code"] == -32000
    assert r["error"]["data"]["code"] == "ALREADY_TRANSCRIBED"
    assert r["error"]["data"]["data"] == {"editedSegments": 1}


def test_unexpected_exception_hides_details(server):
    [r] = run_server(server, req(1, "boom"))
    assert r["error"]["code"] == -32603
    assert "secret" not in r["error"]["message"]


def test_notification_without_id_gets_no_reply(server):
    assert run_server(server, json.dumps({"jsonrpc": "2.0", "method": "echo", "params": {}})) == []


def test_blank_lines_ignored(server):
    assert run_server(server, "", "   ") == []


def test_crlf_input_line_parses(server):
    out = io.StringIO()
    server.serve(io.StringIO(req(7, "echo", {"x": 1}) + "\r\n"), out)
    assert json.loads(out.getvalue())["result"] == {"x": 1}


def test_arabic_payload_roundtrip_not_escaped(server):
    out = io.StringIO()
    server.serve(io.StringIO(req(1, "echo", {"name": ARABIC}) + "\n"), out)
    raw = out.getvalue()
    assert ARABIC in raw  # ensure_ascii=False: no \\u escapes
    assert json.loads(raw)["result"]["name"] == ARABIC


def test_notify_writes_notification(server):
    out = io.StringIO()
    server.attach(out)
    server.notify("engine.ready", {"engineVersion": "x"})
    assert json.loads(out.getvalue()) == {"jsonrpc": "2.0", "method": "engine.ready", "params": {"engineVersion": "x"}}
