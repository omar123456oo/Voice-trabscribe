"""RPC method registry."""

from dataclasses import dataclass
from pathlib import Path

from app.api.rpc import RpcServer
from app.system import hardware


@dataclass
class EngineContext:
    data_dir: Path


def register_methods(server: RpcServer, ctx: EngineContext) -> None:
    server.register("system.ping", lambda p: {"pong": True})
    server.register("system.info", lambda p: hardware.system_info())

    def shutdown(p: dict) -> dict:
        server.request_stop()
        return {"ok": True}

    server.register("system.shutdown", shutdown)
