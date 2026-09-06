"""Every call this user has made, at either altitude, in one shape.

Two tables hold decisions and both stay:

    examined_conviction   a call about a HOLDING   (hold/add/trim/exit)
    transition_ips        a call about the SHAPE   (a mix and a drift band)

They are structurally parallel — each carries a rationale, a revisit condition,
and a version history — but they have separate write paths, separate guards and
separate histories. Merging the tables would be a migration with real risk and
no benefit: the only thing that needs them together is READING, so the union
lives here.

The shape is deliberately flat and altitude-tagged, because the surfaces that
consume it — the payback block, and later calibration — do not care which table
a decision came from. They care what was decided, why, and whether it still
holds.

`subject` is a symbol at the holding altitude and the literal "portfolio" at the
other. That is not a placeholder: a policy IS a call about a subject, and giving
it a subject is what lets one query serve both.

Engine pattern: returns a list, never raises.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


def _loads(v: Any) -> Any:
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return None
    return v


def _holdings(conn, user_id: str, symbol: str | None) -> list[dict]:
    try:
        sql = """
            SELECT symbol, stance_action, reason, revisit_condition,
                   created_at, context_json, resolved_outcome, region
            FROM examined_conviction
            WHERE user_id = :u
        """
        params: dict[str, Any] = {"u": user_id}
        if symbol:
            sql += " AND symbol = :s"
            params["s"] = symbol.upper()
        rows = conn.execute(text(sql + " ORDER BY created_at DESC"), params).fetchall()
    except Exception as e:
        log.warning("decision_record._holdings(%s) failed: %s", user_id, e)
        return []
    return [{
        "altitude": "holding",
        "subject": r[0],
        "call": r[1],
        "because": r[2],
        "revisit": r[3],
        "recorded_at": str(r[4]) if r[4] else None,
        "context": _loads(r[5]) or {},
        "outcome": r[6],
        "region": r[7],
    } for r in rows]


def _portfolio(conn, user_id: str) -> list[dict]:
    try:
        rows = conn.execute(text("""
            SELECT rationale, revisit_json, drift_band_pct, review_cadence,
                   target_json, created_at, superseded_at, version
            FROM transition_ips
            WHERE user_id = :u
            ORDER BY created_at DESC
        """), {"u": user_id}).fetchall()
    except Exception as e:
        # The table may not exist on an install that never used the Plan
        # surface. That is an absence of portfolio calls, not an error.
        log.debug("decision_record._portfolio(%s) skipped: %s", user_id, e)
        return []
    out = []
    for r in rows:
        revisit = _loads(r[1])
        if isinstance(revisit, list):
            revisit = "; ".join(str(x) for x in revisit if x) or None
        out.append({
            "altitude": "portfolio",
            "subject": "portfolio",
            # A policy IS a call — "this is the shape I want" — so it reads
            # with the same verb rather than a special one.
            "call": "policy",
            "because": r[0],
            "revisit": revisit,
            "recorded_at": str(r[5]) if r[5] else None,
            "context": {"target": _loads(r[4]), "drift_band_pct": r[2],
                        "review_cadence": r[3], "version": r[7]},
            # A superseded policy is not a resolved one — it was replaced, and
            # calling that an outcome would score a change of mind as a result.
            "outcome": None,
            "superseded_at": str(r[6]) if r[6] else None,
        })
    return out


def for_user(conn, user_id: str, *, symbol: str | None = None,
             include_portfolio: bool = True, limit: int = 50) -> list[dict]:
    """Both altitudes, newest first. Never raises."""
    try:
        rows = _holdings(conn, user_id, symbol)
        if include_portfolio and not symbol:
            rows += _portfolio(conn, user_id)
        rows.sort(key=lambda d: d.get("recorded_at") or "", reverse=True)
        return rows[:limit]
    except Exception as e:
        log.warning("decision_record.for_user(%s) failed: %s", user_id, e)
        return []


def driver_scores(conn, user_id: str, symbol: str, region: str = "us", limit: int = 12) -> list[dict]:
    """The record at driver level (Phase 4): for each capture that authored
    driver values, every authored value beside the latest observation printed
    after it. This is what compounds -- beliefs scored where they live."""
    from sqlalchemy import text as _t
    out: list[dict] = []
    try:
        rows = conn.execute(_t("""
            SELECT id, created_at, stance_action, reason, repriced_value, user_driver_values_json,
                   revisit_driver_id, revisit_comparator, revisit_threshold, resolved_outcome
            FROM examined_conviction WHERE user_id = :u AND symbol = :s AND user_driver_values_json IS NOT NULL
            ORDER BY created_at DESC LIMIT :n"""), {"u": user_id, "s": symbol.upper(), "n": limit}).fetchall()
        for cid, created, action, reason, repriced, dv, rdid, comp, thr, outcome in rows:
            vals = _loads(dv) or {}
            since = str(created)[:10] if created else "1900-01-01"
            scored = []
            for did, v in vals.items():
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    continue
                obs = conn.execute(_t("""SELECT period_end, value, source FROM driver_kpi_observations
                                         WHERE symbol = :s AND region = :r AND driver_id = :d AND period_end > :since
                                         ORDER BY period_end DESC LIMIT 1"""),
                                   {"s": symbol.upper(), "r": region, "d": did, "since": since}).fetchone()
                scored.append({"driver_id": did, "authored": v,
                               "printed": float(obs[1]) if obs else None, "printed_at": str(obs[0])[:10] if obs else None,
                               "source": obs[2] if obs else None,
                               "delta": (float(obs[1]) - v) if obs else None})
            out.append({"conviction_id": cid, "recorded_at": str(created), "stance_action": action, "reason": reason,
                        "repriced_value": repriced, "revisit": {"driver_id": rdid, "comparator": comp, "threshold": thr},
                        "resolved_outcome": outcome, "drivers": scored})
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("decision_record.driver_scores(%s, %s) failed: %s", user_id, symbol, e)
    return out


def latest(conn, user_id: str, subject: str) -> dict | None:
    """The most recent call about one subject — a symbol, or "portfolio"."""
    if subject == "portfolio":
        rows = _portfolio(conn, user_id)
    else:
        rows = _holdings(conn, user_id, subject)
    return rows[0] if rows else None
