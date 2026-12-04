"""What a job handler receives."""

import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine


class JobCancelled(Exception):
    """Raised inside a handler when the user cancelled the job."""


def _disk_free(path: Path) -> int:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


@dataclass
class JobContext:
    job_id: str
    project_id: str | None
    params: dict[str, Any]
    db: Engine
    data_dir: Path
    progress: Callable[[float, str | None], None]
    check_cancelled: Callable[[], None]
    free_space: Callable[[Path], int] = _disk_free
    on_recording: Callable[[str], None] = field(default=lambda rid: None)
