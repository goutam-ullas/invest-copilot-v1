# app/engines/analyst_calibration.py
"""
Calibration Layer — tracks Lead Analyst prediction accuracy over time.

Weekly job:
1. Fetches predictions from `analyst_predictions` table
2. Joins with `market_price_daily` for actual prices at +63/+126/+252 trading days
3. Computes hit rate + MAPE per (methodology, sector, time_horizon)
4. Updates `methodology_accuracy` table
5. Provides `fetch_calibration_context(sector)` for the Lead Analyst prompt

This enables the Lead Analyst to self-calibrate: "consensus_dcf had 72% accuracy
in Tech (N=45) but only 55% in Financials (N=23)."
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

CALIBRATION_ENABLED = os.getenv("CALIBRATION_ENABLED", "1").lower() in ("1", "true", "yes")

# Trading day offsets for evaluation windows
_HORIZON_DAYS = {
    "3m": 63,   # ~3 months of trading days
    "6m": 126,  # ~6 months
    "12m": 252, # ~12 months
}

# Minimum predictions needed for reliable accuracy stats
_MIN_SAMPLE_SIZE = int(os.getenv("CALIBRATION_MIN_SAMPLE", "5"))

# Hit rate definition: predicted direction matches actual direction
# (e.g., BUY → price went up, SELL → price went down)
_DIRECTION_MAP = {"BUY": 1, "HOLD": 0, "SELL": -1}


# ---------------------------------------------------------------------------
# Record a prediction (called after Lead Analyst finalize)
# ---------------------------------------------------------------------------

def record_prediction(
    symbol: str,
    predicted_target: float | None,
    predicted_view: str | None,
    methodology_used: list[str] | None,
    conviction: int | None,
    sector: str | None,
    current_price: float | None,
    region: str = "us",
    conn: Any = None,
) -> bool:
    """
    Record a Lead Analyst prediction for future calibration.

    Returns True on success, False on failure (never raises).
    """
    try:
        owns_conn = False
        if conn is None:
            eng = get_engine()
            conn = eng.connect()
            owns_conn = True

        try:
            conn.execute(text("""
                INSERT INTO analyst_predictions
                    (symbol, region, run_ts, predicted_target, predicted_view,
                     methodology_used, conviction, sector)
                VALUES
                    (:sym, :reg, :ts, :target, :view, :methods, :conv, :sector)
            """), {
                "sym": symbol,
                "reg": region,
                "ts": datetime.now(timezone.utc).isoformat(),
                "target": predicted_target,
                "view": predicted_view,
                "methods": json.dumps(methodology_used or []),
                "conv": conviction,
                "sector": sector,
            })
            conn.commit()
            return True
        finally:
            if owns_conn:
                conn.close()
    except Exception as e:
        log.warning("record_prediction(%s) failed: %s", symbol, e)
        return False


# ---------------------------------------------------------------------------
# Update calibration (weekly job)
# ---------------------------------------------------------------------------

def run_calibration_update(region: str = "us") -> dict:
    """
    Weekly calibration update: fill in actual prices and recompute accuracy.

    1. Find predictions that are old enough to evaluate but haven't been filled yet
    2. Look up actual prices at +3m/+6m/+12m
    3. Compute error metrics
    4. Aggregate into methodology_accuracy table
    """
    if not CALIBRATION_ENABLED:
        return {"ok": True, "skipped": True, "reason": "calibration_disabled"}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            updated = _fill_actual_prices(conn, region)
            accuracy = _compute_methodology_accuracy(conn)
            conn.commit()

        return {
            "ok": True,
            "predictions_updated": updated,
            "accuracy_records": accuracy,
        }
    except Exception as e:
        log.exception("run_calibration_update failed: %s", e)
        return {"ok": False, "error": str(e)}


def _fill_actual_prices(conn, region: str) -> int:
    """Fill in actual prices for predictions that are old enough to evaluate."""
    now = datetime.now(timezone.utc)
    updated = 0

    for horizon_label, trading_days in _HORIZON_DAYS.items():
        # Calendar days ≈ trading_days * 365/252
        calendar_days = int(trading_days * 365 / 252)
        cutoff = (now - timedelta(days=calendar_days)).isoformat()

        col_actual = f"actual_price_{horizon_label}"
        col_error = f"error_{horizon_label}"

        # Find predictions old enough to evaluate but not yet filled
        rows = conn.execute(text(f"""
            SELECT id, symbol, run_ts, predicted_target
            FROM analyst_predictions
            WHERE region = :reg
              AND run_ts <= :cutoff
              AND {col_actual} IS NULL
              AND predicted_target IS NOT NULL
            LIMIT 500
        """), {"reg": region, "cutoff": cutoff}).fetchall()

        for row in rows:
            pred_id, symbol, run_ts, target = row[0], row[1], row[2], row[3]

            # Find actual price at approximately +N trading days from prediction
            actual_price = _get_price_at_offset(conn, symbol, run_ts, trading_days, region)
            if actual_price is None:
                continue

            # Compute error
            error_pct = (actual_price - target) / target if target and target != 0 else None

            conn.execute(text(f"""
                UPDATE analyst_predictions
                SET {col_actual} = :actual, {col_error} = :error
                WHERE id = :id
            """), {"actual": actual_price, "error": error_pct, "id": pred_id})
            updated += 1

    return updated


def _get_price_at_offset(
    conn, symbol: str, run_ts: str, trading_days: int, region: str
) -> float | None:
    """Get the closing price approximately N trading days after run_ts."""
    try:
        # Convert trading days to calendar days and find closest price
        calendar_days = int(trading_days * 365 / 252)
        target_date = datetime.fromisoformat(run_ts.replace("Z", "+00:00")) + timedelta(days=calendar_days)
        target_str = target_date.strftime("%Y-%m-%d")

        # Get the closest available price (within ±5 calendar days)
        row = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND region = :reg
              AND ts BETWEEN :lo AND :hi
            ORDER BY ABS(EXTRACT(EPOCH FROM ts::timestamp - :target::timestamp))
            LIMIT 1
        """), {
            "sym": symbol,
            "reg": region,
            "lo": (target_date - timedelta(days=5)).strftime("%Y-%m-%d"),
            "hi": (target_date + timedelta(days=5)).strftime("%Y-%m-%d"),
            "target": target_str,
        }).fetchone()

        if row and row[0]:
            return float(row[0])
    except Exception as e:
        # Fallback for SQLite (no EXTRACT / EPOCH)
        try:
            calendar_days = int(trading_days * 365 / 252)
            target_date = datetime.fromisoformat(run_ts.replace("Z", "+00:00")) + timedelta(days=calendar_days)
            lo = (target_date - timedelta(days=5)).strftime("%Y-%m-%d")
            hi = (target_date + timedelta(days=5)).strftime("%Y-%m-%d")

            row = conn.execute(text("""
                SELECT close FROM market_price_daily
                WHERE symbol = :sym AND region = :reg
                  AND ts BETWEEN :lo AND :hi
                ORDER BY ts DESC LIMIT 1
            """), {"sym": symbol, "reg": region, "lo": lo, "hi": hi}).fetchone()

            if row and row[0]:
                return float(row[0])
        except Exception:
            pass
    return None


def _compute_methodology_accuracy(conn) -> int:
    """Aggregate prediction results into methodology_accuracy table."""
    records_written = 0

    for horizon_label, trading_days in _HORIZON_DAYS.items():
        col_actual = f"actual_price_{horizon_label}"
        col_error = f"error_{horizon_label}"

        # Get all predictions with filled actuals for this horizon
        rows = conn.execute(text(f"""
            SELECT methodology_used, sector, predicted_view, predicted_target,
                   {col_actual}, {col_error}
            FROM analyst_predictions
            WHERE {col_actual} IS NOT NULL AND {col_error} IS NOT NULL
        """)).fetchall()

        if not rows:
            continue

        # Group by (methodology, sector)
        from collections import defaultdict
        groups: dict[tuple[str, str], list] = defaultdict(list)

        for row in rows:
            methods_json, sector = row[0], row[1] or "Unknown"
            view, target, actual, error = row[2], row[3], row[4], row[5]

            try:
                methods = json.loads(methods_json) if isinstance(methods_json, str) else methods_json
            except Exception:
                methods = ["unknown"]

            if not methods:
                methods = ["unknown"]

            # Each methodology gets credit for this prediction
            for method in methods:
                groups[(method, sector)].append({
                    "view": view,
                    "target": target,
                    "actual": actual,
                    "error": error,
                })

        # Compute accuracy per group
        now_ts = datetime.now(timezone.utc).isoformat()
        for (method, sector), preds in groups.items():
            if len(preds) < _MIN_SAMPLE_SIZE:
                continue

            # Hit rate: predicted direction matched actual direction
            hits = 0
            abs_errors = []
            for p in preds:
                if p["error"] is not None:
                    abs_errors.append(abs(p["error"]))

                pred_dir = _DIRECTION_MAP.get(p["view"], 0)
                if p["target"] and p["actual"]:
                    actual_dir = 1 if p["actual"] > p["target"] * 0.97 else (-1 if p["actual"] < p["target"] * 0.97 else 0)
                    if pred_dir == 0:  # HOLD
                        # HOLD is a hit if price stayed within ±3% of target
                        if abs(p["error"] or 0) < 0.03:
                            hits += 1
                    elif pred_dir * actual_dir > 0:
                        hits += 1

            hit_rate = hits / len(preds) if preds else 0
            mape = sum(abs_errors) / len(abs_errors) if abs_errors else None

            # Upsert into methodology_accuracy
            conn.execute(text("""
                INSERT INTO methodology_accuracy
                    (methodology, sector, time_horizon_days, hit_rate, mape, sample_size, updated_at)
                VALUES
                    (:method, :sector, :days, :hit, :mape, :n, :ts)
                ON CONFLICT (methodology, sector, time_horizon_days)
                DO UPDATE SET
                    hit_rate = :hit,
                    mape = :mape,
                    sample_size = :n,
                    updated_at = :ts
            """), {
                "method": method,
                "sector": sector,
                "days": trading_days,
                "hit": round(hit_rate, 4),
                "mape": round(mape, 4) if mape is not None else None,
                "n": len(preds),
                "ts": now_ts,
            })
            records_written += 1

    return records_written


# ---------------------------------------------------------------------------
# Fetch calibration context for Lead Analyst prompt
# ---------------------------------------------------------------------------

def fetch_calibration_context(sector: str | None, region: str = "us") -> str | None:
    """
    Build a compact calibration context string for the Lead Analyst prompt.

    Returns something like:
        "Methodology accuracy (3m horizon, your sector):
         revenue_dcf: 68% hit rate, 12% MAPE (N=34)
         ev_revenue_regression: 72% hit rate, 9% MAPE (N=28)
         Overall sector avg: 65% hit rate"

    Returns None if no calibration data available.
    """
    if not sector:
        return None

    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT methodology, time_horizon_days, hit_rate, mape, sample_size
                FROM methodology_accuracy
                WHERE sector = :sector
                  AND sample_size >= :min_n
                ORDER BY time_horizon_days, methodology
            """), {"sector": sector, "min_n": _MIN_SAMPLE_SIZE}).fetchall()

            if not rows:
                return None

            lines = [f"Methodology accuracy for {sector} sector:"]
            current_horizon = None

            for row in rows:
                method, days, hit, mape, n = row[0], row[1], row[2], row[3], row[4]
                horizon_label = {63: "3m", 126: "6m", 252: "12m"}.get(days, f"{days}d")

                if days != current_horizon:
                    lines.append(f"\n  {horizon_label} horizon:")
                    current_horizon = days

                mape_str = f"{mape*100:.1f}% MAPE" if mape is not None else "MAPE N/A"
                lines.append(f"    {method}: {hit*100:.0f}% hit rate, {mape_str} (N={n})")

            return "\n".join(lines)

    except Exception as e:
        log.warning("fetch_calibration_context(%s) failed: %s", sector, e)
        return None
