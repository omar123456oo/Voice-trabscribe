"""Logos printed on PDF reports.

- The application logo is bundled (`assets/app-logo.png`) and always printed.
- The user may add their own logo (for example an organization's). The chosen image is validated,
  scaled down and stored as a PNG copy in `<data dir>/branding/report-logo.png`; the original file is
  never touched or referenced again.
"""

from __future__ import annotations

import base64
import io
import uuid
from pathlib import Path

from app.core.errors import EngineError

APP_LOGO = Path(__file__).resolve().parent / "assets" / "app-logo.png"

_MAX_INPUT_BYTES = 20 * 1024 * 1024
_MAX_SIDE_PX = 800
_PREVIEW_SIDE_PX = 240
_ALLOWED_FORMATS = {"PNG", "JPEG", "WEBP", "BMP", "GIF"}


def _dir(data_dir: Path) -> Path:
    return data_dir / "branding"


def report_logo_path(data_dir: Path) -> Path | None:
    p = _dir(data_dir) / "report-logo.png"
    return p if p.is_file() else None


def _preview(path: Path) -> str:
    from PIL import Image

    with Image.open(path) as im:
        im.thumbnail((_PREVIEW_SIDE_PX, _PREVIEW_SIDE_PX))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def get_branding(data_dir: Path) -> dict:
    p = report_logo_path(data_dir)
    return {"reportLogo": _preview(p) if p else None}


def set_report_logo(data_dir: Path, source: str) -> dict:
    from PIL import Image, UnidentifiedImageError

    src = Path(source)
    if not src.is_file():
        raise EngineError("FILE_NOT_FOUND", "The image was not found")
    if src.stat().st_size > _MAX_INPUT_BYTES:
        raise EngineError("INVALID_IMAGE", "The image is larger than 20 MB")
    try:
        with Image.open(src) as im:
            if im.format not in _ALLOWED_FORMATS:
                raise EngineError("INVALID_IMAGE", "Choose a PNG, JPEG, WebP, BMP or GIF image")
            im.load()
            img = im.convert("RGBA")
    except (UnidentifiedImageError, OSError) as e:
        raise EngineError("INVALID_IMAGE", "The file is not a readable image") from e
    img.thumbnail((_MAX_SIDE_PX, _MAX_SIDE_PX))
    out_dir = _dir(data_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / "report-logo.png"
    tmp = out_dir / f".report-logo-{uuid.uuid4().hex}.png"
    try:
        img.save(tmp, format="PNG")
        tmp.replace(dest)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise EngineError("WRITE_FAILED", "Could not save the logo") from e
    return get_branding(data_dir)


def remove_report_logo(data_dir: Path) -> dict:
    p = report_logo_path(data_dir)
    if p:
        p.unlink(missing_ok=True)
    return get_branding(data_dir)
