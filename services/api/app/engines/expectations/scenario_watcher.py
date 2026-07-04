# app/engines/expectations/scenario_watcher.py
"""Expectations Engine Phase 4 (PR-4.2) — the FALSIFIER WATCHER.

Scans the engine-authored `scenario_triggers` and fires the ones whose metric
has crossed its threshold:

  * price_return triggers      → fire when the current close has crossed the
                                 scenario's fair value in the comparator
                                 direction (bear: price ≤ fair_value; bull:
                                 price ≥ fair_value). A thesis-specific price
                                 falsifier — tighter + more meaningful than the
                                 generic ±10% move watcher.
  * fundamental triggers       → fire when a new earnings print has occurred
    (revenue_growth_yoy /        since the trigger was authored — the falsifier's
     operating_margin)           resolution moment has arrived, so the belief is
                                 re-examined.

A fired trigger does two things (this is the ACC unification — analytical rigor
and the product north star are the SAME record):
  1. the symbol becomes a re-analysis candidate (the fundamental refresh);
  2. any matching user `examined_conviction` whose revisit condition ADOPTED
     this engine trigger (revisit_kind='falsifier', same metric) is resolved as
     `condition_fired` (the conviction-resolution ledger — an ACC revisit).

This module OWNS its connection and COMMITS (unlike the read-only
detect_reanalysis_candidates path, which never commits). Wired into
job_event_driven_reanalysis, gated by XE_SCENARIO_TRIGGERS_ENABLED. Ship-dark;
the prod scheduler is off, so nothing fires until launch. Never raises.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ...db import get_engine

log = logging.getLogger(__name__)

_PRICE_METRIC = "price_return"
_FUNDAMENTAL_METRICS = ("revenue_growth_yoy", "operating_margin")


def _enabled() -> bool:
    return os.getenv("XE_SCENARIO_TRIGGERS_ENABLED", "0").lower() in ("1", "true", "yes")


def _latest_close(conn, symbol: str, region: str) -> float | None:
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT close FROM market_price_daily "
                "WHERE symbol = :s AND region = :r ORDER BY ts DESC LIMIT 1"
            ), {"s": symbol.upper(), "r": region}).fetchone()
        if row and row[0]:
            return float(row[0])
    except Exception as e:
        log.debug("_latest_close(%s) miss: %s", symbol, e)
    return None


def _earnings_since(conn, symbol: str, run_ts) -> bool:
    """True if an earnings report_date falls between the trigger's authoring and
    now (the fundamental falsifier's resolution moment). Savepoint-wrapped."""
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT 1 FROM earnings_calendar "
                "WHERE UPPER(symbol) = :s AND report_date > :rts "
                "  AND report_date <= :now LIMIT 1"
            ), {"s": symbol.upper(), "rts": run_ts,
                "now": datetime.now(timezone.utc).isoformat()}).fetchone()
        return bool(row)
    except Exception as e:
        log.debug("_earnings_since(%s) miss: %s", symbol, e)
        return False


def _fires(trigger: dict, current_close: float | None, conn) -> bool:
    """Evaluate ONE active trigger against current data. Never raises."""
    metric = trigger.get("trigger_metric")
    comparator = (trigger.get("comparator") or "").lower()
    fair_value = trigger.get("fair_value")
    if metric == _PRICE_METRIC:
        if current_close is None or fair_value is None:
            return False
        if comparator == "below":
            return current_close <= float(fair_value)
        if comparator == "above":
            return current_close >= float(fair_value)
        return False
    if metric in _FUNDAMENTAL_METRICS:
        return _earnings_since(conn, trigger.get("symbol"), trigger.get("run_ts"))
    return False


def run_scenario_watch(region: str = "us", *, fire: bool = True,
                       limit: int = 500) -> dict:
    """Scan active (not-yet-fired) scenario triggers; fire the crossed ones.

    Returns {ok, fired_symbols: [...], n_scanned, n_fired, n_acc_resolved}. When
    fire=True, marks fired_at + resolves matching ACC convictions + COMMITS.
    Gated by XE_SCENARIO_TRIGGERS_ENABLED. Never raises."""
    out = {"ok": True, "fired_symbols": [], "n_scanned": 0, "n_fired": 0,
           "n_expired": 0, "n_acc_resolved": 0}
    if not _enabled():
        return {**out, "skipped": True, "reason": "feature_disabled"}
    try:
        from . import examined_conviction_bridge as ecb
    except Exception:
        ecb = None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            try:
                # ordered run_ts DESC so the FIRST row seen per (symbol, region,
                # kind) is the freshest — we dedup in Python (portable; SQLite has
                # no DISTINCT ON). fired/resolved rows are excluded up front.
                rows = conn.execute(text(
                    "SELECT id, symbol, region, run_ts, scenario_kind, "
                    "       trigger_metric, comparator, threshold, unit, "
                    "       fair_value, deadline "
                    "FROM scenario_triggers "
                    "WHERE region = :r AND fired_at IS NULL AND resolved_at IS NULL "
                    "ORDER BY run_ts DESC LIMIT :lim"
                ), {"r": region, "lim": int(limit)}).fetchall()
            except Exception as e:
                log.warning("run_scenario_watch read failed: %s", e)
                return {**out, "ok": False, "error": str(e)}

            out["n_scanned"] = len(rows)
            close_cache: dict[str, float | None] = {}
            fired_ids: list[int] = []
            expired_ids: list[int] = []
            fired_syms: set[str] = set()
            acc_resolved = 0
            seen_keys: set[tuple] = set()   # (symbol, region, kind) → freshest only
            today = datetime.now(timezone.utc).date().isoformat()

            for r in rows:
                trig = {
                    "id": r[0], "symbol": r[1], "region": r[2], "run_ts": r[3],
                    "scenario_kind": r[4], "trigger_metric": r[5],
                    "comparator": r[6], "threshold": r[7], "unit": r[8],
                    "fair_value": r[9], "deadline": r[10],
                }
                key = (trig["symbol"], trig["region"], trig["scenario_kind"])
                # FRESHEST-ONLY: a prior-run trigger for the same (symbol, kind) is
                # superseded — never evaluate its stale threshold against today's
                # price. (Belt-and-suspenders: _persist_scenario_triggers already
                # deletes prior un-fired rows, but a symbol that never re-ran could
                # still carry two.)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                # DEADLINE EXPIRY: a past-deadline falsifier is stale — retire it
                # (resolved=expired) instead of firing it indefinitely.
                dl = trig["deadline"]
                if dl and str(dl)[:10] < today:
                    expired_ids.append(trig["id"])
                    continue
                sym = trig["symbol"]
                if trig["trigger_metric"] == _PRICE_METRIC and sym not in close_cache:
                    close_cache[sym] = _latest_close(conn, sym, region)
                if _fires(trig, close_cache.get(sym), conn):
                    fired_ids.append(trig["id"])
                    fired_syms.add(sym)
                    if fire and ecb is not None:
                        try:
                            acc_resolved += ecb.resolve_convictions_for_trigger(
                                conn, sym, region, trig["trigger_metric"])
                        except Exception as e:
                            log.debug("ACC resolve(%s) miss: %s", sym, e)

            # retire expired triggers (own savepoints; committed with the fires)
            if fire and expired_ids:
                now_iso = datetime.now(timezone.utc).isoformat()
                for tid in expired_ids:
                    try:
                        with conn.begin_nested():
                            conn.execute(text(
                                "UPDATE scenario_triggers SET resolved_at = :now "
                                "WHERE id = :id"), {"now": now_iso, "id": tid})
                    except Exception as e:
                        log.debug("expire trigger(%s) miss: %s", tid, e)

            if fire and (fired_ids or expired_ids):
                now = datetime.now(timezone.utc).isoformat()
                for tid in fired_ids:
                    try:
                        with conn.begin_nested():
                            conn.execute(text(
                                "UPDATE scenario_triggers SET fired_at = :now "
                                "WHERE id = :id"), {"now": now, "id": tid})
                    except Exception as e:
                        log.debug("mark fired(%s) miss: %s", tid, e)
                conn.commit()

            out["fired_symbols"] = sorted(fired_syms)
            out["n_fired"] = len(fired_ids)
            out["n_expired"] = len(expired_ids)
            out["n_acc_resolved"] = acc_resolved
            return out
    except Exception as e:
        log.warning("run_scenario_watch failed: %s", e)
        return {**out, "ok": False, "error": str(e)}
