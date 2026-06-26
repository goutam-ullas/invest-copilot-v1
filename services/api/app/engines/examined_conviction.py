"""Examined conviction — the user-authored conviction artifact + ACC measurement.

The write-path behind "confident hold, because ->": one append-only row per
authoring act in `examined_conviction`, plus `compute_acc` — Authored-Conviction
Coverage, the share of a user's portfolio dollar-weight under a qualifying
trailing-window conviction they authored and chose to keep holding.

Load-bearing mechanic: the **price-trigger gate** — a conviction examined off a
price move only counts if the recorded action is a reasoned hold/add
(inaction-under-noise), never a price-triggered trim (reaction-to-noise). An
in-window `valuation_edits` row counts unconditionally (editing a DCF is
deliberate authoring, not a noise-trim) — capture before surface.

Follows the house engine contract: env-gated, returns {"ok": bool, ...},
never raises; per-user fetches return dict | None.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

EXAMINED_CONVICTION_ENABLED = os.getenv("EXAMINED_CONVICTION_ENABLED", "1").lower() in ("1", "true", "yes")
ACC_WINDOW_DAYS = int(os.getenv("ACC_WINDOW_DAYS", "90"))

_HOLD_ACTIONS = ("hold", "add")
_PROVENANCE = ("price", "filing", "guidance", "rating", "pull")
_ACTIONS = ("hold", "add", "trim", "exit")


def record_examined_conviction(user_id, symbol, *, stance_action, reason,
                               stance=None, conviction=None, revisit_condition=None,
                               revisit_by=None, trigger_provenance="pull",
                               source_artifact="stance", grounded_signals=0,
                               region="us") -> dict:
    """Append a user-authored conviction artifact. Validates non-empty reason +
    enum fields at the engine boundary. Returns {ok}. Never raises."""
    if not EXAMINED_CONVICTION_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        sym = (symbol or "").upper().strip()
        reason = (reason or "").strip()
        if not user_id or not sym:
            return {"ok": False, "error": "missing_user_or_symbol"}
        if not reason:                                  # anti-hollow guard (brake B at source)
            return {"ok": False, "error": "reason_required"}
        if stance_action not in _ACTIONS:
            return {"ok": False, "error": "bad_stance_action"}
        prov = trigger_provenance if trigger_provenance in _PROVENANCE else "pull"
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                INSERT INTO examined_conviction
                  (user_id, symbol, region, stance, stance_action, conviction, reason,
                   revisit_condition, revisit_by, trigger_provenance, source_artifact,
                   grounded_signals)
                VALUES (:u,:s,:r,:st,:sa,:c,:rs,:rc,:rb,:tp,:src,:gs)
            """), {"u": user_id, "s": sym, "r": region, "st": stance, "sa": stance_action,
                   "c": conviction, "rs": reason, "rc": revisit_condition, "rb": revisit_by,
                   "tp": prov, "src": source_artifact, "gs": int(grounded_signals or 0)})
            conn.commit()
        return {"ok": True, "symbol": sym}
    except Exception as e:
        log.warning("record_examined_conviction(%s,%s) failed: %s", user_id, symbol, e)
        return {"ok": False, "error": str(e)}


def compute_acc(user_id: str, region: str = "us") -> dict:
    """Compute the user's ACC right now. Reads portfolio_positions x
    (examined_conviction gated + valuation_edits). Returns {ok, acc_weight_pct, ...}."""
    if not user_id:
        return {"ok": False, "error": "no_user"}
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=ACC_WINDOW_DAYS)).isoformat()
        eng = get_engine()
        with eng.connect() as conn:
            # portfolio_positions has NO region column -> match artifacts by user+symbol.
            rows = conn.execute(text("""
                SELECT pp.symbol AS symbol, COALESCE(pp.mkt_value, 0) AS mv,
                  CASE WHEN EXISTS (
                    SELECT 1 FROM examined_conviction ec
                    WHERE ec.user_id = :u AND ec.symbol = pp.symbol
                      AND ec.created_at >= :cut
                      AND (ec.trigger_provenance <> 'price' OR ec.stance_action IN ('hold','add'))
                  ) OR EXISTS (
                    SELECT 1 FROM valuation_edits ve
                    WHERE ve.user_id = :u AND ve.symbol = pp.symbol
                      AND ve.updated_at >= :cut
                  ) THEN 1 ELSE 0 END AS examined
                FROM portfolio_positions pp
                WHERE pp.user_id = :u
            """), {"u": user_id, "cut": cutoff}).fetchall()
            # brake aggregates (gated artifacts only — same price-trigger gate as the numerator)
            brakes = conn.execute(text("""
                SELECT trigger_provenance, grounded_signals FROM examined_conviction
                WHERE user_id = :u AND created_at >= :cut
                  AND (trigger_provenance <> 'price' OR stance_action IN ('hold','add'))
            """), {"u": user_id, "cut": cutoff}).fetchall()
        total = sum(float(r._mapping["mv"]) for r in rows) or 0.0
        examined_val = sum(float(r._mapping["mv"]) for r in rows if r._mapping["examined"])
        held = len(rows)
        examined_n = sum(1 for r in rows if r._mapping["examined"])
        counted = len(brakes)
        price_share = (sum(1 for b in brakes if b._mapping["trigger_provenance"] == "price") / counted) if counted else 0.0
        depths = sorted(int(b._mapping["grounded_signals"] or 0) for b in brakes)
        med_depth = depths[len(depths) // 2] if depths else 0
        return {"ok": True, "user_id": user_id,
                "total_portfolio_value": round(total, 2),
                "held_positions": held, "examined_positions": examined_n,
                "acc_weight_pct": round(100.0 * examined_val / total, 1) if total else 0.0,
                "acc_count_pct": round(100.0 * examined_n / held, 1) if held else 0.0,
                "price_triggered_share": round(price_share, 3),
                "median_grounding_depth": med_depth}
    except Exception as e:
        log.warning("compute_acc(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}
