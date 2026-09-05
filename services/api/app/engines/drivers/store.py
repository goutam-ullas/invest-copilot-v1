"""Storage for driver structures: versioned rows in `company_driver_models`.

Serving order is active > draft > fallback; rejected rows never serve. An
unreviewed (draft) structure serves with its status visible, as the plan says.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

SERVE_ORDER = ("active", "draft", "fallback")


def _js(conn, name: str) -> str:
    return f":{name}" if conn.engine.dialect.name == "sqlite" else f"CAST(:{name} AS JSONB)"


def _load(v: Any) -> Any:
    if v is None or isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return None


def _row(r) -> dict[str, Any]:
    m = dict(r._mapping)
    m["structure"] = _load(m.pop("structure_json", None)) or {}
    m["identity"] = _load(m.pop("identity_json", None)) or {}
    return m


def store_structure(conn, symbol: str, region: str, structure: dict, *, status: str,
                    identity: dict | None, authored_by: str, reason: str | None = None) -> int:
    sym = symbol.upper()
    cur = conn.execute(text("SELECT COALESCE(MAX(version), 0) FROM company_driver_models "
                            "WHERE symbol = :s AND region = :r"), {"s": sym, "r": region}).scalar() or 0
    version = int(cur) + 1
    conn.execute(text(f"""
        INSERT INTO company_driver_models
          (symbol, region, version, archetype, status, structure_json, identity_json, authored_by, reason)
        VALUES (:s, :r, :v, :a, :st, {_js(conn, 'sj')}, {_js(conn, 'ij')}, :by, :reason)
    """), {"s": sym, "r": region, "v": version, "a": str(structure.get("archetype") or "general_total"),
           "st": status, "sj": json.dumps(structure), "ij": json.dumps(identity or {}),
           "by": authored_by, "reason": reason})
    conn.commit()
    return version


def latest_structure(conn, symbol: str, region: str = "us",
                     statuses: tuple[str, ...] = SERVE_ORDER) -> dict[str, Any] | None:
    sym = symbol.upper()
    rows = conn.execute(text("""
        SELECT id, symbol, region, version, archetype, status, structure_json, identity_json,
               authored_by, reviewed_by, reason, created_at
        FROM company_driver_models WHERE symbol = :s AND region = :r
        ORDER BY version DESC"""), {"s": sym, "r": region}).fetchall()
    by_status: dict[str, dict] = {}
    for r in rows:
        m = _row(r)
        by_status.setdefault(m["status"], m)   # highest version per status
    for st in statuses:
        if st in by_status:
            return by_status[st]
    return None


def list_structures(conn, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    sql = ("SELECT id, symbol, region, version, archetype, status, structure_json, identity_json, "
           "authored_by, reviewed_by, reason, created_at FROM company_driver_models ")
    params: dict[str, Any] = {"lim": limit}
    if status:
        sql += "WHERE status = :st "
        params["st"] = status
    sql += "ORDER BY created_at DESC, symbol LIMIT :lim"
    return [_row(r) for r in conn.execute(text(sql), params).fetchall()]


def set_status(conn, symbol: str, region: str, version: int, status: str, reviewed_by: str | None) -> bool:
    if status not in ("active", "rejected", "draft"):
        return False
    n = conn.execute(text("""
        UPDATE company_driver_models SET status = :st, reviewed_by = :by
        WHERE symbol = :s AND region = :r AND version = :v"""),
        {"st": status, "by": reviewed_by, "s": symbol.upper(), "r": region, "v": int(version)}).rowcount
    if status == "active" and n:
        # one active structure per name
        conn.execute(text("""
            UPDATE company_driver_models SET status = 'draft'
            WHERE symbol = :s AND region = :r AND status = 'active' AND version <> :v"""),
            {"s": symbol.upper(), "r": region, "v": int(version)})
    conn.commit()
    return bool(n)


def ensure_fallback(conn, symbol: str, region: str = "us") -> dict[str, Any]:
    """The row that serves. Creates the fallback structure when a name has
    nothing at all, so no symbol page ever lacks a model."""
    row = latest_structure(conn, symbol, region)
    if row:
        return row
    from .model import fallback_structure
    structure, identity, reason = fallback_structure(symbol, conn)
    store_structure(conn, symbol, region, structure, status="fallback", identity=identity,
                    authored_by="fallback", reason=reason)
    return latest_structure(conn, symbol, region)  # type: ignore[return-value]
