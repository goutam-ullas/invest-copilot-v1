from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now_utc().isoformat()


def normalize_region(region: str | None) -> str:
    r = (region or "us").strip().lower()
    return "india" if r in {"in", "india"} else "us"


def normalize_symbol(symbol: str | None) -> str:
    return str(symbol or "").upper().strip()


def is_sqlite() -> bool:
    return get_engine().dialect.name == "sqlite"


def json_bind(param: str) -> str:
    return f":{param}" if is_sqlite() else f"CAST(:{param} AS jsonb)"


def ts_bind(param: str) -> str:
    return f":{param}" if is_sqlite() else f"CAST(:{param} AS timestamptz)"


def sql_now() -> str:
    return "CURRENT_TIMESTAMP" if is_sqlite() else "now()"


def dumps_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, default=str)


def loads_json(value: Any, *, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, (bytes, bytearray)):
        try:
            value = value.decode("utf-8", errors="ignore")
        except Exception:
            return default
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed
        except Exception:
            return default
    return default


def safe_float(value: Any, default: float | None = None) -> float | None:
    try:
        if value is None:
            return default
        return float(value)
    except Exception:
        return default


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return int(default)


def table_has_column(table: str, column: str) -> bool:
    eng = get_engine()
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            try:
                rows = conn.execute(text(f"PRAGMA table_info({table})")).mappings().all()
            except Exception:
                return False
            for row in rows:
                if str(row.get("name") or "").lower() == column.lower():
                    return True
            return False
        try:
            row = conn.execute(
                text(
                    """
                    SELECT 1
                    FROM information_schema.columns
                    WHERE table_schema='public'
                      AND table_name=:table_name
                      AND column_name=:column_name
                    LIMIT 1
                    """
                ),
                {"table_name": table, "column_name": column},
            ).first()
            return bool(row)
        except Exception:
            return False


def scoped_user(user_id: str | None) -> str:
    return normalize_user_id(user_id)


def parse_db_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for k, v in list(out.items()):
        if isinstance(v, (dict, list)):
            continue
        if isinstance(v, str):
            sv = v.strip()
            if (sv.startswith("{") and sv.endswith("}")) or (sv.startswith("[") and sv.endswith("]")):
                try:
                    out[k] = json.loads(sv)
                except Exception:
                    pass
    return out
