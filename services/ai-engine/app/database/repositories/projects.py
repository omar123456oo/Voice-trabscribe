"""Project persistence."""

from sqlalchemy import literal_column, or_, select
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

    @staticmethod
    def _clean_name(name: object) -> str:
        if not isinstance(name, str) or not name.strip():
            raise InvalidParams("name is required")
        name = name.strip()
        if len(name) > NAME_MAX:
            raise InvalidParams(f"name must be at most {NAME_MAX} characters")
        return name

    def create(self, name: str, description: str | None) -> Project:
        name = self._clean_name(name)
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

    def rename(self, project_id: str, name: str) -> Project:
        p = self.get(project_id)
        p.name = self._clean_name(name)
        p.updated_at = utc_now()
        self.s.flush()
        return p

    def set_archived(self, project_id: str, archived: bool) -> Project:
        p = self.get(project_id)
        p.status = "archived" if archived else "active"
        p.updated_at = utc_now()
        self.s.flush()
        return p

    def delete(self, project_id: str) -> None:
        """Delete the project row; recordings, jobs and all dependent rows go with it (ON DELETE CASCADE)."""
        self.s.delete(self.get(project_id))
        self.s.flush()

    def list(
        self,
        limit: int = 50,
        include_archived: bool = False,
        query: str | None = None,
        status: str | None = None,
    ) -> list[Project]:
        q = select(Project)
        status = status or ("all" if include_archived else "active")
        if status != "all":
            q = q.where(Project.status == status)
        if query and query.strip():
            text = query.strip()
            q = q.where(
                or_(Project.name.contains(text, autoescape=True), Project.description.contains(text, autoescape=True))
            )
        # rowid breaks ties between projects created within the same microsecond
        q = q.order_by(Project.updated_at.desc(), literal_column("projects.rowid").desc()).limit(limit)
        return list(self.s.scalars(q))
