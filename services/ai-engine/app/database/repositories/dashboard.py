"""Dashboard statistics, computed from real data only."""

import logging
import os
import shutil
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models import ModelRegistryEntry, ProcessingJob, Project, Recording
from app.database.repositories.projects import ProjectsRepo, project_to_dto

log = logging.getLogger(__name__)

RECENT_LIMIT = 5


def dir_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path, onerror=lambda e: log.debug("walk error: %s", e)):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def _count(s: Session, stmt) -> int:
    return int(s.scalar(stmt) or 0)


def dashboard_stats(s: Session, data_dir: Path) -> dict:
    jobs = dict.fromkeys(("queued", "running", "failed", "completed"), 0)
    for status, n in s.execute(select(ProcessingJob.status, func.count()).group_by(ProcessingJob.status)):
        if status in jobs:
            jobs[status] = int(n)

    disk = shutil.disk_usage(data_dir)
    return {
        "totalProjects": _count(s, select(func.count()).select_from(Project)),
        "totalRecordings": _count(s, select(func.count()).select_from(Recording)),
        "processedRecordings": _count(
            s, select(func.count()).select_from(Recording).where(Recording.status == "processed")
        ),
        "jobs": jobs,
        "storage": {
            "dataDirBytes": dir_size(data_dir),
            "diskFreeBytes": int(disk.free),
            "diskTotalBytes": int(disk.total),
        },
        "models": {
            "installed": _count(
                s,
                select(func.count())
                .select_from(ModelRegistryEntry)
                .where(ModelRegistryEntry.status.in_(("installed", "verified"))),
            ),
            "verified": _count(
                s, select(func.count()).select_from(ModelRegistryEntry).where(ModelRegistryEntry.status == "verified")
            ),
        },
        "recentProjects": [project_to_dto(p) for p in ProjectsRepo(s).list(limit=RECENT_LIMIT)],
    }
