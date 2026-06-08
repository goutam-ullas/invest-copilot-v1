"""Valuation edits — persist a user's reworked valuation per (user, symbol).

The store behind "Save my model": method weights, scenario probabilities, and
per-scenario DCF assumption overrides the user dialed in. Upsert on
(user_id, symbol, region). Follows the house engine contract — returns
{"ok": bool, ...}, never raises; the per-symbol fetch returns dict | None.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

VALUATION_EDITS_ENABLED = os.getenv("VALUATION_EDITS_ENABLED", "1").lower() in ("1", "true", "yes")


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _loads(v):
    if v is None or isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return None


def save_valuation_edits(
    user_id: str,
    symbol: str,
    assumptions: dict | None = None,
    method_weights: dict | None = None,
    probabilities: dict | None = None,
    region: str = "us",
) -> dict:
    """Upsert the user's edited valuation for a symbol. Never raises."""
    if not VALUATION_EDITS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    sym = (symbol or "").upper().strip()
    if not sym or not user_id:
        return {"ok": False, "error": "symbol and user_id required"}
    # Nothing to save → treat as a clear (delete any prior edits).
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Portable upsert: delete the prior row, insert the fresh one
            # (avoids ON CONFLICT dialect differences between SQLite and PG).
            conn.execute(text(
                "DELETE FROM valuation_edits "
                "WHERE user_id = :uid AND symbol = :sym AND region = :region"
            ), {"uid": user_id, "sym": sym, "region": region})
            if assumptions or method_weights or probabilities:
                conn.execute(text("""
                    INSERT INTO valuation_edits
                        (user_id, symbol, region, assumptions_json, method_weights,
                         probabilities, updated_at)
                    VALUES (:uid, :sym, :region, :a, :w, :p, :now)
                """), {
                    "uid": user_id, "sym": sym, "region": region,
                    "a": json.dumps(assumptions) if assumptions else None,
                    "w": json.dumps(method_weights) if method_weights else None,
                    "p": json.dumps(probabilities) if probabilities else None,
                    "now": _now_utc(),
                })
            conn.commit()
        return {"ok": True, "symbol": sym}
    except Exception as e:
        log.warning("save_valuation_edits(%s, %s) failed: %s", user_id, sym, e)
        return {"ok": False, "error": str(e)}


def get_valuation_edits(user_id: str, symbol: str, region: str = "us") -> dict | None:
    """Return the user's saved valuation edits for a symbol, or None."""
    sym = (symbol or "").upper().strip()
    if not sym or not user_id:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT assumptions_json, method_weights, probabilities, updated_at
                FROM valuation_edits
                WHERE user_id = :uid AND symbol = :sym AND region = :region
                LIMIT 1
            """), {"uid": user_id, "sym": sym, "region": region}).mappings().first()
        if not row:
            return None
        return {
            "symbol": sym,
            "region": region,
            "assumptions": _loads(row.get("assumptions_json")),
            "method_weights": _loads(row.get("method_weights")),
            "probabilities": _loads(row.get("probabilities")),
            "updated_at": row.get("updated_at"),
        }
    except Exception as e:
        log.warning("get_valuation_edits(%s, %s) failed: %s", user_id, sym, e)
        return None
