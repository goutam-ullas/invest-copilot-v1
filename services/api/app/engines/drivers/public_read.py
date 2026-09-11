"""Public read pages (2026-09-11): the read for a covered name, with nothing
that belongs to a person. Server-rendered by the site at /read/<SYMBOL> so a
search for "what does NVDA's price assume" lands on Dawo's own answer.

Only names with an active structure are served; the read is the same
deterministic consult the app runs, with the user context stripped (no
occasion, capture or record) and cached in-process for an hour.
"""
from __future__ import annotations

import logging
import time
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

_CACHE: dict[str, tuple[float, dict]] = {}
_TTL_S = 3600
_USER_KEYS = ("occasion", "capture", "record", "coverage", "case")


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
        from .consultation import consult
        out = consult(sym, region, persist=False, user_id=None)
        if not out.get("ok"):
            return {"ok": False, "symbol": sym, "reason": out.get("reason") or out.get("error") or "no read"}
        read = {k: v for k, v in out.items() if k not in _USER_KEYS}
        read["public"] = True
        read["note"] = ("Research, not advice. Every figure is a dated print from a filing or release you can open; "
                        "nothing here is a verdict to adopt, and the view on any name is yours to write.")
        _CACHE[key] = (time.time(), read)
        return read
    except Exception as e:
        log.exception("public_read(%s): %s", sym, e)
        return {"ok": False, "symbol": sym, "error": str(e)[:200]}
