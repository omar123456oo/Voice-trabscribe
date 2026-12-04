"""RPC method registry."""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine

from app.api.rpc import RpcServer
from app.core.errors import InvalidParams
from app.database.engine import session_scope
from app.database.repositories import settings as settings_repo
from app.database.repositories.dashboard import dashboard_stats
from app.database.repositories.projects import ProjectsRepo, project_to_dto
from app.system import hardware


@dataclass
class EngineContext:
    data_dir: Path
    db: Engine


def _optional_int(p: dict, key: str, default: int, lo: int, hi: int) -> int:
    v = p.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise InvalidParams(f"{key} must be an integer between {lo} and {hi}")
    return v


def _optional_bool(p: dict, key: str, default: bool) -> bool:
    v = p.get(key, default)
    if not isinstance(v, bool):
        raise InvalidParams(f"{key} must be a boolean")
    return v


def register_methods(server: RpcServer, ctx: EngineContext) -> None:
    server.register("system.ping", lambda p: {"pong": True})
    server.register("system.info", lambda p: hardware.system_info())

    def shutdown(p: dict) -> dict:
        server.request_stop()
        return {"ok": True}

    def projects_create(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return project_to_dto(ProjectsRepo(s).create(p.get("name"), p.get("description")))

    def projects_list(p: dict) -> list[dict]:
        limit = _optional_int(p, "limit", 50, 1, 500)
        include_archived = _optional_bool(p, "includeArchived", False)
        with session_scope(ctx.db) as s:
            return [project_to_dto(x) for x in ProjectsRepo(s).list(limit, include_archived)]

    def stats(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return dashboard_stats(s, ctx.data_dir)

    def settings_get(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return settings_repo.get_all(s)

    def settings_set(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return settings_repo.set_value(s, p.get("key"), p.get("value"))

    server.register("system.shutdown", shutdown)
    server.register("projects.create", projects_create)
    server.register("projects.list", projects_list)
    server.register("dashboard.stats", stats)
    server.register("settings.get", settings_get)
    server.register("settings.set", settings_set)
