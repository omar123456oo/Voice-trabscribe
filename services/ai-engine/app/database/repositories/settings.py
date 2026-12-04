"""Application settings (allowlisted keys only)."""

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import InvalidParams
from app.database.models import AppSetting, utc_now

# Keep in sync with packages/shared-contracts/src/models.ts (settingSchemas).
ALLOWED_VALUES: dict[str, tuple[str, ...]] = {
    "ui.language": ("en", "ar"),
    "ui.theme": ("light", "dark", "system"),
}


def get_all(s: Session) -> dict:
    out = {}
    for row in s.scalars(select(AppSetting).where(AppSetting.key.in_(ALLOWED_VALUES))):
        out[row.key] = json.loads(row.value_json)
    return out


def set_value(s: Session, key: object, value: object) -> dict:
    if key not in ALLOWED_VALUES:
        raise InvalidParams("unknown setting key")
    if value not in ALLOWED_VALUES[key]:
        raise InvalidParams(f"invalid value for {key}")
    row = s.get(AppSetting, key)
    if row is None:
        s.add(AppSetting(key=key, value_json=json.dumps(value)))
    else:
        row.value_json = json.dumps(value)
        row.updated_at = utc_now()
    s.flush()
    return get_all(s)
