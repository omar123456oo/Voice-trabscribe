"""JSON-RPC 2.0 server over line-delimited UTF-8 JSON streams."""

import json
import logging
import threading
from collections.abc import Callable
from typing import Any, TextIO

from app.core.errors import EngineError, InvalidParams

log = logging.getLogger(__name__)

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
APP_ERROR = -32000

Handler = Callable[[dict], Any]


class StopServing(Exception):
    """Raised by a handler (after its reply is sent) to end serve()."""


class RpcServer:
    def __init__(self) -> None:
        self._methods: dict[str, Handler] = {}
        self._out: TextIO | None = None
        self._lock = threading.Lock()
        self._stop_after_reply = False

    def register(self, name: str, fn: Handler) -> None:
        self._methods[name] = fn

    def attach(self, out: TextIO) -> None:
        self._out = out

    def request_stop(self) -> None:
        """Stop serving after the current reply has been written."""
        self._stop_after_reply = True

    def _send(self, msg: dict) -> None:
        assert self._out is not None, "server has no output stream"
        line = json.dumps(msg, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._out.write(line + "\n")
            self._out.flush()

    def notify(self, method: str, params: dict | None = None) -> None:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._send(msg)

    def _error(self, id_: Any, code: int, message: str, data: dict | None = None) -> None:
        err: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        self._send({"jsonrpc": "2.0", "id": id_, "error": err})

    def handle_line(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            self._error(None, PARSE_ERROR, "Parse error")
            return

        if not isinstance(msg, dict):
            self._error(None, INVALID_REQUEST, "Invalid request")
            return
        id_ = msg.get("id")
        is_notification = "id" not in msg
        method = msg.get("method")
        if msg.get("jsonrpc") != "2.0" or not isinstance(method, str):
            if not is_notification:
                self._error(id_, INVALID_REQUEST, "Invalid request")
            return

        fn = self._methods.get(method)
        if fn is None:
            if not is_notification:
                self._error(id_, METHOD_NOT_FOUND, f"Method not found: {method}")
            return

        params = msg.get("params", {})
        if not isinstance(params, dict):
            if not is_notification:
                self._error(id_, INVALID_PARAMS, "params must be an object")
            return

        try:
            result = fn(params)
        except InvalidParams as e:
            if not is_notification:
                self._error(id_, INVALID_PARAMS, str(e) or "Invalid params")
            return
        except EngineError as e:
            if not is_notification:
                # Nest e.data under its own "data" key rather than splatting its keys into the error
                # envelope: a future EngineError(..., data={"code": ...}) must never be able to clobber
                # the outer "code" field.
                payload: dict[str, Any] = {"code": e.code}
                if e.data:
                    payload["data"] = e.data
                self._error(id_, APP_ERROR, e.message, payload)
            return
        except Exception:
            log.exception("unhandled error in method %s", method)
            if not is_notification:
                self._error(id_, INTERNAL_ERROR, "Internal engine error")
            return

        if not is_notification:
            self._send({"jsonrpc": "2.0", "id": id_, "result": result})

    def serve(self, stdin: TextIO, stdout: TextIO) -> None:
        """Process requests until EOF or until a handler calls request_stop()."""
        self.attach(stdout)
        for line in stdin:
            self.handle_line(line)
            if self._stop_after_reply:
                break
