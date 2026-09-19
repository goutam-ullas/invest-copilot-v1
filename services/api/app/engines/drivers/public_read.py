"""Public read pages (2026-09-11): the read for a covered name, with nothing
that belongs to a person. Server-rendered by the site at /read/<SYMBOL> so a
search for "what does NVDA's price assume" lands on Dawo's own answer.

Only names with an active structure are served; the read is the same
deterministic consult the app runs, with the user context stripped (no
occasion, capture or record) and cached in-process for an hour.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

_CACHE: dict[str, tuple[float, dict]] = {}
_TTL_S = 3600
_USER_KEYS = ("occasion", "capture", "record", "coverage", "case")


def _payload(out: dict) -> dict:
    read = {k: v for k, v in out.items() if k not in _USER_KEYS}
    read["public"] = True
    read["note"] = ("Research, not advice. Every figure is a dated print from a filing or release you can open; "
                    "nothing here is a verdict to adopt, and the view on any name is yours to write.")
    return read


def _ensure_cache_table(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS driver_public_read_cache (
            symbol TEXT NOT NULL,
            region TEXT NOT NULL,
            version INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (symbol, region, version)
        )
    """))


def _fresh(updated_at: Any) -> bool:
    if not updated_at:
        return False
    try:
        if isinstance(updated_at, datetime):
            dt = updated_at
        else:
            dt = datetime.fromisoformat(str(updated_at).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() < _TTL_S
    except Exception:
        return False


def _load_persistent(conn, symbol: str, region: str, version: int) -> dict | None:
    try:
        _ensure_cache_table(conn)
        row = conn.execute(text("""
            SELECT payload_json, updated_at
            FROM driver_public_read_cache
            WHERE symbol = :s AND region = :r AND version = :v
            ORDER BY updated_at DESC
            LIMIT 1
        """), {"s": symbol.upper(), "r": region, "v": int(version)}).fetchone()
        if not row or not _fresh(row[1]):
            return None
        payload = json.loads(row[0] or "{}")
        return payload if isinstance(payload, dict) and payload.get("ok") else None
    except Exception as e:
        log.debug("public_read cache load skipped for %s: %s", symbol, e)
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def store_public_read(out: dict, region: str = "us", *, conn=None) -> None:
    """Persist a sanitized public read for fast public pages.

    The caller may pass a user consultation; user-specific fields are stripped
    before storage.
    """
    if not out.get("ok") or not out.get("symbol"):
        return
    version = ((out.get("structure") or {}).get("version"))
    if version is None:
        return
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        _ensure_cache_table(conn)
        read = _payload(out)
        conn.execute(text("DELETE FROM driver_public_read_cache WHERE symbol = :s AND region = :r AND version = :v"),
                     {"s": str(out["symbol"]).upper(), "r": region, "v": int(version)})
        conn.execute(text("""
            INSERT INTO driver_public_read_cache (symbol, region, version, payload_json, updated_at)
            VALUES (:s, :r, :v, :p, CURRENT_TIMESTAMP)
        """), {"s": str(out["symbol"]).upper(), "r": region, "v": int(version), "p": json.dumps(read, default=str)})
        try:
            conn.commit()
        except Exception:
            pass
        _CACHE[f"{region}:{str(out['symbol']).upper()}"] = (time.time(), read)
    except Exception as e:
        log.debug("public_read cache store skipped for %s: %s", out.get("symbol"), e)
        try:
            conn.rollback()
        except Exception:
            pass
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass


def covered_names(region: str = "us") -> list[dict]:
    """Names with an active structure, with the date of their latest read."""
    from ...db import get_engine
    try:
        with get_engine().connect() as conn:
            # One row per name: its highest active version, and the date of its latest persisted read.
            rows = conn.execute(text(
                "SELECT s.symbol, MAX(s.version) AS version, MAX(s.archetype) AS archetype, "
                "(SELECT MAX(as_of) FROM driver_values v WHERE v.symbol = s.symbol AND v.region = s.region) AS as_of "
                "FROM company_driver_models s WHERE s.region = :r AND s.status = 'active' GROUP BY s.symbol, s.region ORDER BY s.symbol"),
                {"r": region}).fetchall()
    except Exception as e:
        log.warning("covered_names: %s", e)
        return []
    return [{"symbol": r[0], "version": r[1], "archetype": r[2], "as_of": str(r[3])[:10] if r[3] else None} for r in rows]


def public_read(symbol: str, region: str = "us") -> dict:
    sym = symbol.upper()
    key = f"{region}:{sym}"
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < _TTL_S:
        return hit[1]
    try:
        from .store import latest_structure
        from ...db import get_engine
        with get_engine().connect() as conn:
            row = latest_structure(conn, sym, region)
        if not row or row.get("status") != "active":
            return {"ok": False, "symbol": sym, "reason": "no active structure"}
        with get_engine().connect() as conn:
            persisted = _load_persistent(conn, sym, region, int(row["version"]))
        if persisted:
            _CACHE[key] = (time.time(), persisted)
            return persisted
        from .consultation import consult
        out = consult(sym, region, persist=False, user_id=None)
        if not out.get("ok"):
            return {"ok": False, "symbol": sym, "reason": out.get("reason") or out.get("error") or "no read"}
        read = _payload(out)
        _CACHE[key] = (time.time(), read)
        try:
            store_public_read(read, region)
        except Exception:
            pass
        return read
    except Exception as e:
        log.exception("public_read(%s): %s", sym, e)
        return {"ok": False, "symbol": sym, "error": str(e)[:200]}
