# app/engines/expectations/examined_conviction_bridge.py
"""Expectations Engine Phase 4 (PR-4.2) — the ACC bridge.

When an engine scenario trigger FIRES, resolve any user `examined_conviction`
that ADOPTED that trigger as a structured revisit condition (revisit_kind=
'falsifier', matching metric). This is the unification the north star rests on:
the SAME falsifiable record that drives the analytical re-analysis also resolves
the user's authored conviction — Authored-Conviction Coverage (ACC) and
analytical rigor become one artifact.

A resolved conviction is marked `resolved_outcome='condition_fired'` +
`resolved_at`. It is NOT deleted and NOT re-authored — the user still owns the
belief; the record just notes the falsifier fired so the loop can prompt a
revisit. Isolated from examined_conviction.py's core write path (additive).

Uses the CALLER's connection (savepoint-wrapped; the caller commits). Returns
counts; never raises.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import text

log = logging.getLogger(__name__)


def resolve_convictions_for_trigger(conn, symbol: str, region: str,
                                    metric: str) -> int:
    """Mark every un-resolved falsifier conviction on (symbol, region) whose
    adopted revisit metric matches `metric` as condition_fired. Returns the
    count. Savepoint-wrapped — the caller commits. Never raises."""
    if not symbol or not metric:
        return 0
    now = datetime.now(timezone.utc).isoformat()
    try:
        with conn.begin_nested():
            res = conn.execute(text(
                "UPDATE examined_conviction "
                "SET resolved_outcome = 'condition_fired', resolved_at = :now "
                "WHERE UPPER(symbol) = :s AND region = :r "
                "  AND revisit_kind = 'falsifier' AND revisit_metric = :m "
                "  AND resolved_outcome IS NULL"
            ), {"now": now, "s": symbol.upper(), "r": region, "m": metric})
        # rowcount is reliable on both psycopg2 and sqlite for UPDATE
        return int(res.rowcount or 0)
    except Exception as e:
        log.debug("resolve_convictions_for_trigger(%s,%s) miss: %s",
                  symbol, metric, e)
        return 0


def suggest_revisit_from_scenarios(conn, symbol: str, region: str = "us") -> dict | None:
    """Return the engine's BEAR scenario trigger for a symbol as a ready-to-adopt
    structured revisit condition (so the capture UI can offer 'watch for X').
    Reads the freshest scenario_triggers row for the bear kind. Savepoint-wrapped.
    Returns {metric, comparator, threshold, unit, deadline, prose} or None."""
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT trigger_metric, comparator, threshold, unit, deadline, "
                "       rationale, run_ts "
                "FROM scenario_triggers "
                "WHERE UPPER(symbol) = :s AND region = :r AND scenario_kind = 'bear' "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol.upper(), "r": region}).fetchone()
        if not row:
            return None
        return {
            "metric": row[0], "comparator": row[1], "threshold": row[2],
            "unit": row[3], "deadline": row[4], "prose": row[5],
            "source_run_ts": row[6], "kind": "falsifier",
        }
    except Exception as e:
        log.debug("suggest_revisit_from_scenarios(%s) miss: %s", symbol, e)
        return None
