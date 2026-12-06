"""Model registry persistence: catalog entries installed under <dataDir>/models/<kind>/<name>-<version>/.

Mirrors app.database.repositories.projects's shape (a plain repo class over a session),
but files on disk are part of this entity's lifecycle: delete() removes them too.
"""

import shutil
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audio import storage
from app.core.errors import EngineError
from app.database.models import ModelRegistryEntry


def model_to_dto(m: ModelRegistryEntry) -> dict:
    return {
        "id": m.id,
        "kind": m.kind,
        "name": m.name,
        "version": m.version,
        "sizeBytes": m.size_bytes,
        "licence": m.licence,
        "status": m.status,
        "installedAt": m.installed_at,
    }


class ModelRegistryRepo:
    def __init__(self, session: Session):
        self.s = session

    def create(
        self,
        *,
        kind: str,
        name: str,
        version: str,
        path: str,
        sha256: str,
        size_bytes: int,
        licence: str,
        status: str,
    ) -> ModelRegistryEntry:
        m = ModelRegistryEntry(
            kind=kind,
            name=name,
            version=version,
            path=path,
            sha256=sha256,
            size_bytes=size_bytes,
            licence=licence,
            status=status,
        )
        self.s.add(m)
        self.s.flush()
        return m

    def list(self) -> list[ModelRegistryEntry]:
        q = select(ModelRegistryEntry).order_by(ModelRegistryEntry.installed_at.desc())
        return list(self.s.scalars(q))

    def get(self, model_id: str) -> ModelRegistryEntry:
        m = self.s.get(ModelRegistryEntry, model_id) if isinstance(model_id, str) else None
        if m is None:
            raise EngineError("NOT_FOUND", "Model not found")
        return m

    def find_by_path(self, path: str) -> ModelRegistryEntry | None:
        return self.s.scalar(select(ModelRegistryEntry).where(ModelRegistryEntry.path == path))

    def find_by_kind_and_name(self, kind: str, name: str) -> ModelRegistryEntry | None:
        return self.s.scalar(
            select(ModelRegistryEntry).where(ModelRegistryEntry.kind == kind, ModelRegistryEntry.name == name)
        )

    def delete(self, model_id: str, data_dir: Path) -> None:
        """Delete the row, then its installed directory and (if left empty) its kind folder.

        `path` is stored relative to `data_dir` (same convention as `recordings.original_path`),
        so the absolute directory is resolved here -- through `resolve_inside_models`, the same
        containment check `install.py` uses, so a row with a tampered/invalid `path` can never
        cause an `rmtree` outside `<data_dir>/models`.
        """
        m = self.get(model_id)
        model_dir = storage.resolve_inside_models(data_dir, m.path)
        self.s.delete(m)
        self.s.flush()
        if model_dir is None:
            return
        if model_dir.exists():
            shutil.rmtree(model_dir, ignore_errors=True)
            kind_dir = model_dir.parent
            try:
                if kind_dir.is_dir() and not any(kind_dir.iterdir()):
                    kind_dir.rmdir()
            except OSError:
                pass
