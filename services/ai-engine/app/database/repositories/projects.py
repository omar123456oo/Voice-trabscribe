"""Project persistence."""

from sqlalchemy import literal_column, select
from sqlalchemy.orm import Session

from app.core.errors import EngineError, InvalidParams
from app.database.models import Project, utc_now

NAME_MAX = 200
DESCRIPTION_MAX = 2000


def project_to_dto(p: Project) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "status": p.status,
        "createdAt": p.created_at,
        "updatedAt": p.updated_at,
    }


class ProjectsRepo:
    def __init__(self, session: Session):
        self.s = session

    def create(self, name: str, description: str | None) -> Project:
        if not isinstance(name, str) or not name.strip():
            raise InvalidParams("name is required")
        name = name.strip()
        if len(name) > NAME_MAX:
            raise InvalidParams(f"name must be at most {NAME_MAX} characters")
        if description is not None:
            if not isinstance(description, str):
                raise InvalidParams("description must be a string")
            description = description.strip() or None
            if description and len(description) > DESCRIPTION_MAX:
                raise InvalidParams(f"description must be at most {DESCRIPTION_MAX} characters")
        now = utc_now()
        p = Project(name=name, description=description, status="active", created_at=now, updated_at=now)
        self.s.add(p)
        self.s.flush()
        return p

    def get(self, project_id: str) -> Project:
        p = self.s.get(Project, project_id) if isinstance(project_id, str) else None
        if p is None:
            raise EngineError("NOT_FOUND", "Project not found")
        return p

    def list(self, limit: int = 50, include_archived: bool = False) -> list[Project]:
        q = select(Project)
        if not include_archived:
            q = q.where(Project.status == "active")
        # rowid breaks ties between projects created within the same microsecond
        q = q.order_by(Project.updated_at.desc(), literal_column("projects.rowid").desc()).limit(limit)
        return list(self.s.scalars(q))
