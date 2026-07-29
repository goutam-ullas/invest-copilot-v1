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
from datetime import date, datetime, timezone, timedelta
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
_DIRECTION_MAP = {
    "BUY": 1, "HOLD": 0, "SELL": -1,           # Legacy
    "POSITIVE": 1, "NEUTRAL": 0, "NEGATIVE": -1,  # v2 assessment
}


# ---------------------------------------------------------------------------
# Record a prediction (called after Lead Analyst finalize)
# ---------------------------------------------------------------------------

def _coerce_int_defensive(v: Any) -> int | None:
    """Phase 7.6d \u2014 defensive int coercion for values that may arrive from
    Opus 4.7 with concatenated XML-like trailers. Observed failure:
    `conviction` arrived as the string
        `55</conviction_score>\\n<parameter name=\"risks\">[...`
    which broke psycopg2's integer cast with a useful but hard-to-debug
    `invalid input syntax for type integer` error.

    Strategy: if `v` is already int/None, pass through. If str, strip
    leading/trailing whitespace, extract leading digits (with optional
    leading '-'), coerce. Fail silently to None \u2014 we prefer losing a
    single conviction value to failing the whole persistence.
    """
    if v is None:
        return None
    if isinstance(v, bool):  # bool is subclass of int; avoid surprises
        return int(v)
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        try:
            return int(v)
        except (ValueError, OverflowError):
            return None
    if isinstance(v, str):
        s = v.strip()
        # Extract leading digits (with optional '-' sign)
        import re
        m = re.match(r"^(-?\d+)", s)
        if m:
            try:
                return int(m.group(1))
            except (ValueError, OverflowError):
                return None
    return None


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
    # Phase 7.6d \u2014 defensive coercion. Opus 4.7 has been observed emitting
    # malformed tool-call output where field values carry XML-like
    # trailers from adjacent parameters, breaking the psycopg2 integer
    # cast on `conviction`. Coerce to a clean int (or None) before the
    # insert so a single malformed field doesn't nuke the whole row.
    conviction = _coerce_int_defensive(conviction)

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


def _as_naive_utc(v: Any) -> datetime | None:
    """Coerce a timestamp of unknown shape (datetime | date | ISO string) to a
    naive-UTC datetime.

    The DB driver decides the type: Postgres hands back `datetime` for
    TIMESTAMPTZ columns while SQLite hands back `str`. The old code called
    `run_ts.replace("Z", "+00:00")` unconditionally, which raises TypeError on a
    datetime (`datetime.replace` takes keyword date parts) — so on Postgres every
    lookup failed and the error was swallowed. Normalizing to naive UTC also
    keeps arithmetic safe when one side is tz-aware and the other is not.
    """
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).replace(tzinfo=None) if v.tzinfo else v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    try:
        parsed = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:
        return None
    return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed


def _get_price_at_offset(
    conn, symbol: str, run_ts: Any, trading_days: int, region: str
) -> float | None:
    """Closing price closest to N trading days after run_ts (±5 calendar days).

    Deliberately dialect-agnostic: the window is selected in SQL and the
    closest-to-target pick happens in Python. The previous version ordered by
    `EXTRACT(EPOCH FROM ts::timestamp - :target::timestamp)`, but SQLAlchemy's
    named-parameter scanner does not substitute `:target` when it is immediately
    followed by a `::` cast — Postgres then raised a syntax error, which aborted
    the surrounding transaction so every later statement failed too. Fetching a
    ≤11-row window and comparing in Python removes both the dialect split and
    that failure mode.
    """
    anchor = _as_naive_utc(run_ts)
    if anchor is None:
        return None
    calendar_days = int(trading_days * 365 / 252)
    target_date = anchor + timedelta(days=calendar_days)
    lo = (target_date - timedelta(days=5)).strftime("%Y-%m-%d")
    # Inclusive upper bound: a bare date compares as midnight, so extend by a day
    # to keep same-day intraday timestamps inside the window.
    hi = (target_date + timedelta(days=6)).strftime("%Y-%m-%d")

    try:
        rows = conn.execute(text("""
            SELECT ts, close FROM market_price_daily
            WHERE symbol = :sym AND region = :reg
              AND ts >= :lo AND ts < :hi
              AND close IS NOT NULL
        """), {"sym": symbol, "reg": region, "lo": lo, "hi": hi}).fetchall()
    except Exception as e:
        log.warning("_get_price_at_offset(%s) query failed: %s", symbol, e)
        return None

    best_close = None
    best_gap: float | None = None
    for ts_val, close in rows:
        when = _as_naive_utc(ts_val)
        if when is None or close is None:
            continue
        gap = abs((when - target_date).total_seconds())
        if best_gap is None or gap < best_gap:
            best_gap, best_close = gap, close

    try:
        return float(best_close) if best_close is not None else None
    except (TypeError, ValueError):
        return None


# NEUTRAL/HOLD counts as a hit when the realized move stayed inside this band
# (aligned with verdict_outcomes' NEUTRAL definition).
_HOLD_HIT_BAND = 0.05


def _entry_price_at(conn, symbol: str, run_ts: Any, region: str) -> float | None:
    """Close on or before the prediction's run_ts — the entry price the
    directional call is judged against."""
    try:
        ts = str(run_ts)
        # Normalize to end-of-day so any same-day row qualifies regardless of
        # stored timestamp format (see the G8 lexicographic-comparison bug).
        ts_iso = ts[:10] + "T23:59:59+00:00"
        row = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND region = :reg AND ts <= :ts
            ORDER BY ts DESC LIMIT 1
        """), {"sym": symbol, "reg": region, "ts": ts_iso}).fetchone()
        if row and row[0] is not None:
            px = float(row[0])
            return px if px > 0 else None
    except Exception:
        return None
    return None


def _compute_methodology_accuracy(conn) -> int:
    """Aggregate prediction results into methodology_accuracy table.

    PR-0.4 hit-definition fix: direction used to be judged as actual vs
    `predicted_target * 0.97` — "did the price approach the target" — which
    conflated target accuracy with directional skill and disagreed with
    every other scorer. A hit is now PREDICTED DIRECTION vs the ENTRY price:
    BUY → price above entry at the horizon, SELL → below, HOLD → within
    ±5% of entry. Predictions with no resolvable entry price drop out of
    the hit-rate denominator (MAPE is unaffected — it stays target-based).
    """
    records_written = 0

    entry_cache: dict[tuple[str, str], float | None] = {}

    for horizon_label, trading_days in _HORIZON_DAYS.items():
        col_actual = f"actual_price_{horizon_label}"
        col_error = f"error_{horizon_label}"

        # Get all predictions with filled actuals for this horizon
        rows = conn.execute(text(f"""
            SELECT methodology_used, sector, predicted_view, predicted_target,
                   {col_actual}, {col_error}, symbol, run_ts, region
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
            symbol, run_ts, region = row[6], row[7], row[8] or "us"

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
                    "symbol": symbol,
                    "run_ts": run_ts,
                    "region": region,
                })

        # Compute accuracy per group
        now_ts = datetime.now(timezone.utc).isoformat()
        for (method, sector), preds in groups.items():
            if len(preds) < _MIN_SAMPLE_SIZE:
                continue  # cheap pre-filter (dir_evaluable <= len(preds))

            # Hit rate: predicted direction vs entry price at run_ts
            hits = 0
            dir_evaluable = 0
            abs_errors = []
            for p in preds:
                if p["error"] is not None:
                    abs_errors.append(abs(p["error"]))

                pred_dir = _DIRECTION_MAP.get(p["view"], 0)
                if not p["actual"] or not p["symbol"]:
                    continue
                cache_key = (str(p["symbol"]), str(p["run_ts"]))
                if cache_key not in entry_cache:
                    entry_cache[cache_key] = _entry_price_at(
                        conn, str(p["symbol"]), p["run_ts"], str(p["region"]))
                entry = entry_cache[cache_key]
                if not entry:
                    continue  # no entry price — direction not judgeable
                dir_evaluable += 1
                realized_move = (float(p["actual"]) / entry) - 1.0
                if pred_dir == 0:  # HOLD
                    if abs(realized_move) < _HOLD_HIT_BAND:
                        hits += 1
                elif pred_dir > 0 and realized_move > 0:
                    hits += 1
                elif pred_dir < 0 and realized_move < 0:
                    hits += 1

            # The min-sample gate and the persisted sample_size both use the
            # hit-rate DENOMINATOR (dir_evaluable) — predictions without a
            # resolvable entry price don't judge direction, so counting them
            # would surface a 2-point hit rate as "N=25" in the LA prompt.
            if dir_evaluable < _MIN_SAMPLE_SIZE:
                continue
            hit_rate = hits / dir_evaluable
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
                "n": dir_evaluable,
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


# ---------------------------------------------------------------------------
# Benchmark reference set (for relative ranking)
# ---------------------------------------------------------------------------

_benchmark_cache: dict[str, tuple[str, float]] = {}  # key -> (table_str, timestamp)
_BENCHMARK_CACHE_TTL = 86400  # 24 hours

import time as _time


def build_benchmark_reference(conn=None) -> str:
    """
    Build a benchmark reference table from universe_scores for prompt injection.

    Selects ~9 symbols spanning the full composite_score distribution
    at percentiles P5, P15, P25, P35, P50, P65, P75, P85, P95.

    Returns a formatted table string suitable for the Lead Analyst prompt.
    Cached for 24h. Returns empty string if no data available.
    """
    global _benchmark_cache
    now = _time.time()

    cache_entry = _benchmark_cache.get("latest")
    if cache_entry and (now - cache_entry[1]) < _BENCHMARK_CACHE_TTL:
        return cache_entry[0]

    try:
        owns_conn = False
        if conn is None:
            eng = get_engine()
            conn = eng.connect()
            owns_conn = True

        try:
            # Get the latest run_ts from universe_scores
            latest_ts = conn.execute(text(
                "SELECT MAX(run_ts) FROM universe_scores"
            )).scalar()

            if not latest_ts:
                return ""

            # Get all scored symbols from latest run
            rows = conn.execute(text("""
                SELECT symbol, sector, upside_pct, score_quality, score_composite, view
                FROM universe_scores
                WHERE run_ts = :ts AND score_composite IS NOT NULL
                ORDER BY score_composite ASC
            """), {"ts": latest_ts}).fetchall()

            if len(rows) < 9:
                return ""

            # Pick symbols at percentiles
            n = len(rows)
            percentiles = [5, 15, 25, 35, 50, 65, 75, 85, 95]
            selected = []
            for p in percentiles:
                idx = min(int(n * p / 100), n - 1)
                r = rows[idx]
                selected.append({
                    "rank": p,
                    "symbol": r[0],
                    "sector": (r[1] or "Unknown")[:18],
                    "upside": f"{float(r[2] or 0)*100:+.0f}%" if r[2] is not None else "N/A",
                    "quality": f"{float(r[3] or 0):.0f}" if r[3] is not None else "N/A",
                    "composite": f"{float(r[4] or 0):.0f}" if r[4] is not None else "N/A",
                    "view": r[5] or "N/A",
                })

            # Format as table
            lines = [
                "## BENCHMARK SCALE",
                "",
                "Below are reference symbols from the universe, spanning the full valuation",
                "spectrum (scored by the same quant engines you have access to). After your",
                "analysis, you MUST place the current symbol on this scale by assigning a",
                "valuation_rank (1-100).",
                "",
                f"{'Rank':>4}  {'Symbol':<8} {'Sector':<18} {'Upside':>8} {'Quality':>7} {'Composite':>9} {'View':<10}",
                "-" * 75,
            ]
            for s in reversed(selected):  # Show highest rank first
                lines.append(
                    f"{s['rank']:>4}  {s['symbol']:<8} {s['sector']:<18} "
                    f"{s['upside']:>8} {s['quality']:>7} {s['composite']:>9} {s['view']:<10}"
                )
            lines.extend([
                "",
                "Your valuation_rank indicates where the stock falls on this scale.",
                "A rank of 80 means 'more attractively valued than ~80% of the universe.'",
                "Your rank MUST be consistent with your POSITIVE/NEUTRAL/NEGATIVE assessment:",
                "  rank > 70 → should be POSITIVE in most cases",
                "  rank 30-70 → typically NEUTRAL",
                "  rank < 30 → should be NEGATIVE in most cases",
            ])

            result = "\n".join(lines)
            _benchmark_cache["latest"] = (result, now)
            return result

        finally:
            if owns_conn:
                conn.close()

    except Exception as e:
        log.warning("build_benchmark_reference failed: %s", e)
        return ""
