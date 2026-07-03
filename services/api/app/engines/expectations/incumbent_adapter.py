# app/engines/expectations/incumbent_adapter.py
"""Map persisted Lead Analyst verdicts into forecast_ledger rows.

One-off backfill (PR-0.3) + a small nightly sweep so new LA runs keep
accruing while the LA remains the serving engine. This is a HISTORICAL
REFERENCE SERIES on the scoreboard, not a parallel A/B arm — pre-launch
decision: direct migration, no shadow quarter (see
~/.claude/plans/implement-expectations-engine.md, ground rule 1).

Per lead_analyst:v1 row in analyst_research, two ledger objects:

  price_quantiles  target_range low/base/high → p10/p50/p90 at 365d (the
                   LA's targets are 12-month, sell-side convention;
                   horizon_days is CALENDAR days — see common.py).
                   These are the LA's scenario targets, not calibrated
                   quantiles — scoring them AS a quantile triple is the
                   point: it measures the incumbent's implicit intervals.
                   The published expected price is carried in the payload
                   (checklist top-level → stress_summary fallback — the
                   headline number lives under stress_summary for most rows).
  event_prob       scenario_probabilities {bull,base,bear} → three typed
                   events on the LA's own ±10% verdict band at 365d.

Consensus snapshot / spot / idio vol are frozen PIT at each row's run_ts
(all source lookups filter to <= run_ts — no lookahead).

Flag-gated (XE_INCUMBENT_LEDGER_ENABLED, default off). Never raises.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from . import common

log = logging.getLogger(__name__)

INCUMBENT_MODEL_VERSIONS = ("lead_analyst:v1", "lead_analyst:sonnet:v1")
# The LA's target_range is a 12-month forecast (sell-side convention) and
# horizon_days is CALENDAR days → 365, not 252 (trading days).
TARGET_HORIZON_DAYS = 365
# The LA's verdict band: expected price ±10% of spot → POSITIVE/NEGATIVE.
VERDICT_BAND = 0.10


def _flag_enabled() -> bool:
    return os.getenv("XE_INCUMBENT_LEDGER_ENABLED", "0").lower() in ("1", "true", "yes")


def _loads(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            out = json.loads(raw)
            return out if isinstance(out, dict) else {}
        except Exception:
            return {}
    return {}


def _safe_float(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def resolve_expected_price(checklist: dict) -> float | None:
    """Published expected price: checklist top-level → stress_summary.
    (The headline number lives under stress_summary.expected_price for most
    LA rows — see the valuation-editability gotcha.)"""
    v = _safe_float(checklist.get("expected_price"))
    if v is not None and v > 0:
        return v
    stress = checklist.get("stress_summary")
    if isinstance(stress, dict):
        v = _safe_float(stress.get("expected_price"))
        if v is not None and v > 0:
            return v
    return None


def build_target_quantiles(target_range: dict, checklist: dict,
                           view: str | None, conviction: Any,
                           upside_pct: Any) -> dict | None:
    if not isinstance(target_range, dict) or not target_range.get("available"):
        return None
    low = _safe_float(target_range.get("target_low"))
    base = _safe_float(target_range.get("target_base"))
    high = _safe_float(target_range.get("target_high"))
    if not (low and base and high) or not (0 < low <= base <= high):
        return None
    return {
        "quantiles": {"p10": low, "p50": base, "p90": high},
        "basis": "target_range",
        "expected_price": resolve_expected_price(checklist),
        "view": view,
        "conviction": conviction,
        "upside_pct": _safe_float(upside_pct),
    }


def build_scenario_events(checklist: dict) -> dict | None:
    probs = checklist.get("scenario_probabilities")
    if not isinstance(probs, dict):
        return None
    bull = _safe_float(probs.get("bull"))
    base = _safe_float(probs.get("base"))
    bear = _safe_float(probs.get("bear"))
    vals = [v for v in (bull, base, bear) if v is not None]
    if len(vals) < 2 or not all(0.0 <= v <= 1.0 for v in vals):
        return None
    total = sum(vals)
    if not (0.9 <= total <= 1.1):
        return None
    events = []
    if bull is not None:
        events.append({"key": "bull", "p": bull, "kind": "return_above",
                       "threshold": VERDICT_BAND})
    if bear is not None:
        events.append({"key": "bear", "p": bear, "kind": "return_below",
                       "threshold": -VERDICT_BAND})
    if base is not None:
        events.append({"key": "base", "p": base, "kind": "return_within",
                       "lo": -VERDICT_BAND, "hi": VERDICT_BAND})
    return {"events": events, "basis": "scenario_probabilities_vs_verdict_band"}


def _ledger_symbol_day_exists(conn, symbol: str, region: str,
                              object_type: str, run_ts: Any) -> bool:
    """True when ANY incumbent ledger row already exists for this
    (symbol, calendar-day-of-run_ts, object_type). The ledger unique key
    includes run_ts, so an event-driven re-analysis later the same day
    would otherwise insert a second symbol-day row on the next sweep.
    Bounded to the single day (not open-ended) so a newest-first historical
    backfill never suppresses older days."""
    try:
        mv_binds = ", ".join(f":mv{i}" for i in range(len(INCUMBENT_MODEL_VERSIONS)))
        row = conn.execute(text(
            "SELECT 1 FROM forecast_ledger "
            "WHERE symbol = :s AND region = :r AND object_type = :ot "
            f"  AND model_version IN ({mv_binds}) "
            "  AND run_ts >= :d0 AND run_ts <= :d1 LIMIT 1"
        ), {
            "s": symbol.upper(), "r": region, "ot": object_type,
            **{f"mv{i}": mv for i, mv in enumerate(INCUMBENT_MODEL_VERSIONS)},
            "d0": common._day_start(run_ts), "d1": common._day_end(run_ts),
        }).fetchone()
        return bool(row)
    except Exception as e:
        log.debug("_ledger_symbol_day_exists(%s) failed: %s", symbol, e)
        return False


def run_incumbent_backfill(region: str = "us", limit: int | None = None,
                           since: datetime | None = None) -> dict[str, Any]:
    """Sweep persisted LA verdicts into the ledger. Idempotent (the ledger's
    unique key skips rows already written); day-deduped (latest run per
    symbol-day, mirroring pit_harvest's rule — enforced both in-memory
    within a sweep and against the ledger across sweeps). Never raises."""
    if not _flag_enabled():
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    written = rows_seen = skipped_no_data = 0
    try:
        eng = common.get_engine()
        with eng.connect() as conn:
            mv_binds = ", ".join(f":mv{i}" for i in range(len(INCUMBENT_MODEL_VERSIONS)))
            q = (
                "SELECT symbol, region, run_ts, model_version, view, conviction, "
                "       upside_pct, target_range, checklist_json, price_snapshot "
                "FROM analyst_research "
                f"WHERE model_version IN ({mv_binds}) "
                "  AND region = :reg AND view IS NOT NULL "
            )
            params: dict[str, Any] = {
                **{f"mv{i}": mv for i, mv in enumerate(INCUMBENT_MODEL_VERSIONS)},
                "reg": region,
            }
            if since is not None:
                q += " AND run_ts >= :since "
                params["since"] = common._day_start(since)
            q += " ORDER BY run_ts DESC"
            if limit:
                q += f" LIMIT {int(limit)}"
            rows = conn.execute(text(q), params).mappings().all()

            seen_days: set[tuple[str, str]] = set()
            for row in rows:
                rows_seen += 1
                sym = (row["symbol"] or "").upper()
                run_ts = row["run_ts"]
                if not sym or run_ts is None:
                    continue
                day_key = (sym, str(run_ts)[:10])
                if day_key in seen_days:
                    continue  # keep only the latest run per symbol-day
                seen_days.add(day_key)

                checklist = _loads(row["checklist_json"])
                target_payload = build_target_quantiles(
                    _loads(row["target_range"]), checklist,
                    row["view"], row["conviction"], row["upside_pct"])
                event_payload = build_scenario_events(checklist)
                if target_payload is None and event_payload is None:
                    skipped_no_data += 1
                    continue

                spot = _safe_float(_loads(row["price_snapshot"]).get("price"))
                if not spot or spot <= 0:
                    spot = common.px_on_or_before(conn, sym, region, run_ts)
                if not spot:
                    skipped_no_data += 1
                    continue
                snap = common.consensus_snapshot(conn, sym, region, run_ts)
                iv = common.idio_vol_daily(conn, sym, region, run_ts)
                resolve_at = common._to_dt(run_ts) + timedelta(days=TARGET_HORIZON_DAYS)

                mv = str(row["model_version"])
                for object_type, payload in (
                    ("price_quantiles", target_payload),
                    ("event_prob", event_payload),
                ):
                    if payload is None:
                        continue
                    if _ledger_symbol_day_exists(conn, sym, region,
                                                 object_type, run_ts):
                        continue  # an earlier sweep already wrote this day
                    if common.insert_ledger_row(
                        conn, symbol=sym, region=region, run_ts=run_ts,
                        model_version=mv, object_type=object_type,
                        payload=payload, horizon_days=TARGET_HORIZON_DAYS,
                        resolve_at=resolve_at,
                        consensus_snapshot_json=snap or None,
                        spot_at_publish=spot, idio_vol_at_publish=iv,
                    ):
                        written += 1
            conn.commit()
        return {"ok": True, "rows_seen": rows_seen, "rows_written": written,
                "skipped_no_data": skipped_no_data}
    except Exception as e:
        log.exception("run_incumbent_backfill failed: %s", e)
        return {"ok": False, "error": str(e)}


def run_incumbent_sweep(region: str = "us", lookback_days: int = 7,
                        limit: int = 500) -> dict[str, Any]:
    """Nightly incremental sweep — new LA verdicts from the last few days.
    Called by forecast_resolver.run_nightly_ledger_cycle."""
    since = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    return run_incumbent_backfill(region=region, limit=limit, since=since)
