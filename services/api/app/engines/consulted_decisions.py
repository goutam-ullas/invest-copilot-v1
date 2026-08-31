"""Consulted Decisions — the north-star rollup.

    The share of portfolio DOLLARS whose DECISION MOMENTS in the last 90 days
    were CONSULTED.

Three definitions carry the whole metric, and each exists to stop it decaying
into an engagement number.

A DECISION MOMENT is a trade we observed, or an occasion we surfaced on a held
name. Both, because a reasoned hold is the outcome we most want and a
trade-only metric would score it zero.

CONSULTED means the analysis was opened AND engaged with — a question, a moved
assumption, an expanded case, an export, or a recorded call. Opening alone is
not consultation: a glance at a card is not reliance, and counting it would let
the number rise by making cards more tempting rather than more useful.

DOLLAR-WEIGHTED, so a resolved question on 30% of the portfolio outranks ten on
rounding errors, and OCCASION-GATED, so the only way to raise the denominator
is for something real to happen. Without the gate, the metric is optimised by
manufacturing occasions — which is the failure mode of every engagement metric
ever shipped.

Engine pattern: returns {"ok": bool, ...}, never raises.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

WINDOW_DAYS = int(os.getenv("CONSULTED_WINDOW_DAYS", "90"))

# Opening is not consulting. These are the acts that count.
ENGAGED_HOWS = ("recorded", "asked", "adjusted", "traded", "exported", "unchanged")


def compute(conn, user_id: str, as_of: str | None = None) -> dict:
    """One user's score for the window ending `as_of`. Never raises."""
    try:
        day = as_of or date.today().isoformat()
        cutoff = (datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
                  - timedelta(days=WINDOW_DAYS)).strftime("%Y-%m-%d %H:%M:%S")

        rows = conn.execute(text("""
            SELECT symbol, exposure_pct, opened_at, resolved_at, resolved_how
            FROM user_occasion
            WHERE user_id = :u AND surfaced_at >= :c
        """), {"u": user_id, "c": cutoff}).fetchall()

        moments = len(rows)
        dollars_total = 0.0
        dollars_consulted = 0.0
        consulted = 0
        per_symbol: dict[str, dict] = {}

        for sym, expo, opened, resolved, how in rows:
            w = float(expo or 0.0)
            dollars_total += w
            # Opened AND engaged. Either alone is not consultation.
            is_consulted = bool(opened) and (how in ENGAGED_HOWS)
            if is_consulted:
                consulted += 1
                dollars_consulted += w
            s = per_symbol.setdefault(sym, {"moments": 0, "consulted": 0, "exposure_pct": w})
            s["moments"] += 1
            s["consulted"] += 1 if is_consulted else 0

        score = (dollars_consulted / dollars_total) if dollars_total > 0 else None
        return {
            "ok": True,
            "user_id": user_id,
            "as_of": day,
            "window_days": WINDOW_DAYS,
            "moments": moments,
            "consulted": consulted,
            "dollars_total": round(dollars_total, 4),
            "dollars_consulted": round(dollars_consulted, 4),
            # None, not zero, when nothing happened. A user with no decision
            # moments has not failed to consult us — there was nothing to
            # consult about, and scoring that as 0% would punish a quiet
            # quarter exactly as hard as being ignored.
            "score": round(score, 4) if score is not None else None,
            "by_symbol": per_symbol,
        }
    except Exception as e:
        log.warning("consulted_decisions.compute(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def snapshot(conn, user_id: str, as_of: str | None = None) -> dict:
    """Persist the day's score. Idempotent per (user, date)."""
    res = compute(conn, user_id, as_of=as_of)
    if not res.get("ok"):
        return res
    try:
        is_sqlite = conn.engine.dialect.name == "sqlite"
        upd = ("ON CONFLICT (user_id, snapshot_date) DO UPDATE SET "
               "moments = EXCLUDED.moments, consulted = EXCLUDED.consulted, "
               "dollars_total = EXCLUDED.dollars_total, "
               "dollars_consulted = EXCLUDED.dollars_consulted, "
               "score = EXCLUDED.score, detail_json = EXCLUDED.detail_json"
               if not is_sqlite else
               "ON CONFLICT (user_id, snapshot_date) DO UPDATE SET "
               "moments = excluded.moments, consulted = excluded.consulted, "
               "dollars_total = excluded.dollars_total, "
               "dollars_consulted = excluded.dollars_consulted, "
               "score = excluded.score, detail_json = excluded.detail_json")
        conn.execute(text(f"""
            INSERT INTO consulted_decisions_daily
              (user_id, snapshot_date, moments, consulted, dollars_total,
               dollars_consulted, score, detail_json)
            VALUES (:u, :d, :m, :c, :dt, :dc, :s, :j)
            {upd}
        """), {"u": user_id, "d": res["as_of"], "m": res["moments"],
               "c": res["consulted"], "dt": res["dollars_total"],
               "dc": res["dollars_consulted"], "s": res["score"],
               "j": json.dumps(res.get("by_symbol") or {}, default=str)})
        return {**res, "persisted": True}
    except Exception as e:
        log.warning("consulted_decisions.snapshot(%s) failed: %s", user_id, e)
        return {**res, "persisted": False, "error": str(e)}


def diagnostics(conn, user_id: str, as_of: str | None = None) -> dict:
    """The layer under the north star — the numbers that say WHY it moved."""
    try:
        day = as_of or date.today().isoformat()
        cutoff = (datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
                  - timedelta(days=WINDOW_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
        rows = conn.execute(text("""
            SELECT opened_at, surfaced_at, resolved_how
            FROM user_occasion WHERE user_id = :u AND surfaced_at >= :c
        """), {"u": user_id, "c": cutoff}).fetchall()
        n = len(rows) or 0
        opened = sum(1 for r in rows if r[0])
        engaged = sum(1 for r in rows if r[2] in ENGAGED_HOWS)
        deep = sum(1 for r in rows if r[2] in ("asked", "adjusted", "recorded"))
        return {
            "ok": True,
            # Did we earn the right to interrupt?
            "return_on_trigger": round(opened / n, 4) if n else None,
            # Of those opened, how many were actually used?
            "engagement_rate": round(engaged / n, 4) if n else None,
            # Curiosity, as distinct from compliance.
            "interrogation_rate": round(deep / n, 4) if n else None,
            "moments": n,
        }
    except Exception as e:
        log.warning("consulted_decisions.diagnostics(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}
