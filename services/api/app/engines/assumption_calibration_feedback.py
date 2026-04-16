"""Quarterly calibration feedback loop.

Level 4 of the assumption-calibration plan. Closes the loop: the Level-1
calibrator produces a row per symbol; a year later earnings actuals land
in `earnings_actuals` and revenue is refreshed in the fundamentals
pipeline. This engine compares what was predicted vs. what happened,
aggregates the signed error per (sector, dimension), and writes a
bias-correction row that the next calibrator run will subtract before
writing its output.

Gated end-to-end by CALIBRATION_FEEDBACK_ENABLED so we can run the
regressor and inspect `assumption_bias_corrections` without altering
calibrator output until we're ready.

Contract: never raises. Returns
  {ok, sectors_adjusted, dimensions_adjusted, errors, skipped?: true}
matching the other batch engines in this tree.
"""
from __future__ import annotations

import logging
import os
import statistics
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Feature flag
# ---------------------------------------------------------------------------
CALIBRATION_FEEDBACK_ENABLED = os.getenv(
    "CALIBRATION_FEEDBACK_ENABLED", "0"
).lower() in ("1", "true", "yes")

# ---------------------------------------------------------------------------
# What dimensions we correct
# ---------------------------------------------------------------------------
# Growth is the dimension we can actually regress against revealed data
# (year-over-year revenue growth is observable). Margin/exit-multiple
# corrections require longer cycles — we scaffold the table for them but
# only populate growth for now.
_CORRECTABLE_DIMENSIONS = ("growth_base",)

# Clip any single-symbol error to this envelope so one huge outlier can't
# dominate the sector median. 50 pp (0.50) is already extreme.
_ERROR_CLIP = 0.50

# Bias corrections are capped to this envelope. A 10 pp systemic bias would
# be a serious calibration failure — beyond that we want a human to look,
# not to keep piling on corrections.
_BIAS_CLIP = 0.10

# Minimum sample to write a bias row. Below this we can't distinguish
# sector bias from individual noise.
_MIN_SAMPLE = 3


# ---------------------------------------------------------------------------
# Read-side helpers
# ---------------------------------------------------------------------------


def _load_historical_predictions(conn, lookback_quarters: int) -> list[dict]:
    """Return symbol_assumptions_history rows old enough to evaluate.

    We want rows whose `snapshot_ts` is roughly (lookback_quarters * 90)
    days old — the oldest ones we have, so the realized-growth window
    covers close to a year. Returned rows carry growth_base + snapshot_ts.
    """
    is_sqlite = conn.engine.dialect.name == "sqlite"
    # Pull everything older than a ~1-quarter buffer from today. The caller
    # decides how far back to look via `lookback_quarters`.
    days = max(lookback_quarters, 1) * 90

    if is_sqlite:
        sql = text(f"""
            SELECT symbol, region, growth_base, snapshot_ts
            FROM symbol_assumptions_history
            WHERE growth_base IS NOT NULL
              AND snapshot_ts <= datetime('now', '-{days} days')
              AND snapshot_ts >= datetime('now', '-{days + 365} days')
            ORDER BY symbol, snapshot_ts
        """)
    else:
        sql = text(f"""
            SELECT symbol, region, growth_base, snapshot_ts
            FROM symbol_assumptions_history
            WHERE growth_base IS NOT NULL
              AND snapshot_ts <= now() - interval '{days} days'
              AND snapshot_ts >= now() - interval '{days + 365} days'
            ORDER BY symbol, snapshot_ts
        """)
    try:
        rows = conn.execute(sql).fetchall()
    except Exception as e:
        log.warning("feedback: load history failed: %s", e)
        return []

    out: list[dict] = []
    for r in rows:
        out.append({
            "symbol": r[0],
            "region": r[1],
            "growth_base_pred": r[2],
            "snapshot_ts": r[3],
        })
    return out


def _realized_growth_for(symbol: str, region: str, conn) -> float | None:
    """Derive realized revenue growth over the past ~4 quarters.

    The canonical source is `earnings_actuals` — we sum actual_eps for the
    most recent four periods vs. the prior four as a growth proxy.
    Fundamentals-based revenue growth would be a stronger signal but
    earnings_actuals is populated daily and is the table the rest of the
    stack uses for surprise tracking, so start there.
    """
    try:
        rows = conn.execute(text("""
            SELECT period_end, actual_eps
            FROM earnings_actuals
            WHERE symbol = :sym AND actual_eps IS NOT NULL
            ORDER BY period_end DESC
            LIMIT 8
        """), {"sym": symbol.upper()}).fetchall()
    except Exception as e:
        log.debug("feedback: earnings_actuals lookup failed for %s: %s", symbol, e)
        return None

    if len(rows) < 8:
        return None

    recent = [float(r[1]) for r in rows[:4] if r[1] is not None]
    prior = [float(r[1]) for r in rows[4:8] if r[1] is not None]
    if len(recent) < 4 or len(prior) < 4:
        return None

    recent_sum = sum(recent)
    prior_sum = sum(prior)
    if prior_sum == 0 or (prior_sum < 0 and recent_sum < 0):
        # Growth rate of a negative base is mathematically ambiguous and
        # would pollute the regression. Skip.
        return None

    # If prior sum is negative but recent positive (company turned
    # profitable), the growth number becomes degenerate — skip too.
    if prior_sum < 0 < recent_sum:
        return None

    return (recent_sum / prior_sum) - 1.0


def _symbol_sector(symbol: str, conn) -> str | None:
    """Fast per-symbol sector lookup. Falls back to enrichment engine's
    canonical source (screen_results / symbol_enrichment_cache)."""
    try:
        # Try enrichment engine first — it already wraps screen_results
        # with sensible fallbacks.
        from .symbol_enrichment import get_enriched_symbols
        enr = (get_enriched_symbols([symbol]) or {}).get(symbol.upper()) or {}
        sec = enr.get("sector")
        if sec:
            return sec.strip() or None
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Regression
# ---------------------------------------------------------------------------


def _aggregate_bias(
    pairs: list[tuple[str, float, float]],
    conn,
) -> dict[str, tuple[float, int]]:
    """
    pairs: list of (symbol, predicted_growth_base, realized_growth)

    Returns {sector: (bias, sample_size)} where bias = median(predicted - realized).
    Positive bias = calibrator is overestimating — next run should subtract
    the bias from its raw output.
    """
    per_sector: dict[str, list[float]] = {}
    for symbol, pred, real in pairs:
        err = pred - real
        # Clip extreme outliers before accumulating.
        err = max(-_ERROR_CLIP, min(_ERROR_CLIP, err))
        sector = _symbol_sector(symbol, conn)
        if not sector:
            continue
        per_sector.setdefault(sector, []).append(err)

    out: dict[str, tuple[float, int]] = {}
    for sector, errs in per_sector.items():
        if len(errs) < _MIN_SAMPLE:
            continue
        bias = statistics.median(errs)
        bias = max(-_BIAS_CLIP, min(_BIAS_CLIP, bias))
        out[sector] = (round(bias, 4), len(errs))
    return out


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def _upsert_bias(
    conn,
    sector: str,
    dimension: str,
    bias: float,
    sample_size: int,
    is_sqlite: bool,
) -> None:
    params = {
        "sector": sector,
        "dim": dimension,
        "bias": bias,
        "n": sample_size,
    }
    if is_sqlite:
        conn.execute(text("""
            INSERT INTO assumption_bias_corrections
              (sector, dimension, bias, sample_size, last_updated)
            VALUES (:sector, :dim, :bias, :n, CURRENT_TIMESTAMP)
            ON CONFLICT (sector, dimension) DO UPDATE SET
              bias = excluded.bias,
              sample_size = excluded.sample_size,
              last_updated = CURRENT_TIMESTAMP
        """), params)
    else:
        conn.execute(text("""
            INSERT INTO assumption_bias_corrections
              (sector, dimension, bias, sample_size, last_updated)
            VALUES (:sector, :dim, :bias, :n, now())
            ON CONFLICT (sector, dimension) DO UPDATE SET
              bias = EXCLUDED.bias,
              sample_size = EXCLUDED.sample_size,
              last_updated = now()
        """), params)


# ---------------------------------------------------------------------------
# Public batch entry point
# ---------------------------------------------------------------------------


def run_calibration_feedback(lookback_quarters: int = 4) -> dict:
    """
    Recompute bias corrections from the past ~lookback_quarters worth of
    predictions vs. realizations. Returns
      {ok, sectors_adjusted, dimensions_adjusted, errors}
    Gated by CALIBRATION_FEEDBACK_ENABLED — returns {ok, skipped: True}
    when disabled.
    """
    if not CALIBRATION_FEEDBACK_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    sectors_adjusted = 0
    dimensions_adjusted = 0
    errors = 0

    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"

        with eng.connect() as conn:
            # 1. Load predictions old enough to evaluate
            preds = _load_historical_predictions(conn, lookback_quarters)
            if not preds:
                return {
                    "ok": True,
                    "sectors_adjusted": 0,
                    "dimensions_adjusted": 0,
                    "errors": 0,
                    "note": "no_predictions_in_window",
                }

            # Dedupe per symbol — we want ONE prediction per symbol, the
            # oldest-that-fits. Multiple rows for the same symbol would
            # overweight active-coverage names.
            seen: set[str] = set()
            unique_preds: list[dict] = []
            for p in preds:
                sym = (p["symbol"] or "").upper()
                if sym in seen:
                    continue
                seen.add(sym)
                unique_preds.append(p)

            # 2. Build (symbol, pred, realized) triples
            pairs: list[tuple[str, float, float]] = []
            for p in unique_preds:
                real = _realized_growth_for(p["symbol"], p["region"], conn)
                if real is None:
                    continue
                try:
                    pred = float(p["growth_base_pred"])
                except (TypeError, ValueError):
                    continue
                pairs.append((p["symbol"].upper(), pred, real))

            if not pairs:
                return {
                    "ok": True,
                    "sectors_adjusted": 0,
                    "dimensions_adjusted": 0,
                    "errors": 0,
                    "note": "no_realizations",
                }

            # 3. Aggregate per sector (for each correctable dimension)
            # Today we only correct growth_base — other dimensions are
            # scaffolded for when we add longer-horizon signals.
            for dimension in _CORRECTABLE_DIMENSIONS:
                sector_bias = _aggregate_bias(pairs, conn)
                for sector, (bias, n) in sector_bias.items():
                    try:
                        _upsert_bias(
                            conn, sector, dimension, bias, n, is_sqlite
                        )
                        sectors_adjusted += 1
                        dimensions_adjusted += 1
                    except Exception as e:
                        log.warning(
                            "feedback: upsert %s/%s failed: %s",
                            sector, dimension, e,
                        )
                        errors += 1
            conn.commit()

        return {
            "ok": True,
            "sectors_adjusted": sectors_adjusted,
            "dimensions_adjusted": dimensions_adjusted,
            "errors": errors,
        }

    except Exception as e:
        log.exception("run_calibration_feedback failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Read-side helper — used by assumption_calibrator to apply corrections
# ---------------------------------------------------------------------------


def load_bias_corrections(conn=None) -> dict[tuple[str, str], float]:
    """
    Return `{(sector, dimension): bias}` from assumption_bias_corrections.
    Empty dict if table doesn't exist or read fails — safe to call before
    running the migration (calibrator then falls back to default).
    """
    owns_conn = False
    if conn is None:
        try:
            eng = get_engine()
            conn = eng.connect()
            owns_conn = True
        except Exception:
            return {}

    try:
        rows = conn.execute(text("""
            SELECT sector, dimension, bias
            FROM assumption_bias_corrections
        """)).fetchall()
    except Exception as e:
        log.debug("load_bias_corrections: %s", e)
        if owns_conn:
            try:
                conn.close()
            except Exception:
                pass
        return {}

    if owns_conn:
        try:
            conn.close()
        except Exception:
            pass

    out: dict[tuple[str, str], float] = {}
    for r in rows:
        try:
            out[(str(r[0]), str(r[1]))] = float(r[2])
        except (TypeError, ValueError):
            continue
    return out
