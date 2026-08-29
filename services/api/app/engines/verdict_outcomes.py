from __future__ import annotations

"""
Verdict outcomes — realized forward-return backfill (measurement backbone).

For every Lead Analyst verdict (`analyst_research`, model_version
'lead_analyst:v1'), compute the realized forward return at fixed horizons
(default 21/63/126/252 trading-ish calendar days) from `market_price_daily`,
plus the SPY return over the same window → alpha. Marks each row `matured`
once the horizon has elapsed.

This is the honest yardstick the whole pipeline lacks: it lets us validate
verdicts, the Haiku triage, and funnel channels against REALIZED returns
instead of a self-referential label. Idempotent: safe to run weekly.

`run_verdict_outcomes_backfill()` returns {"ok": bool, ...}; never raises.
"""

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

VERDICT_OUTCOMES_ENABLED = os.getenv("VERDICT_OUTCOMES_ENABLED", "1").lower() in ("1", "true", "yes")
_HORIZONS = [int(x) for x in os.getenv("VERDICT_OUTCOMES_HORIZONS", "21,63,126,252").split(",") if x.strip()]
_NEUTRAL_BAND = float(os.getenv("VERDICT_OUTCOMES_NEUTRAL_BAND", "0.05"))  # |alpha| < band → NEUTRAL "correct"
_BENCHMARK = os.getenv("VERDICT_OUTCOMES_BENCHMARK", "SPY")


def _px_on_or_before(conn, symbol: str, region: str, ts) -> float | None:
    row = conn.execute(text(
        "SELECT close FROM market_price_daily "
        "WHERE symbol = :s AND region = :r AND ts <= :t "
        "ORDER BY ts DESC LIMIT 1"
    ), {"s": symbol, "r": region, "t": ts}).fetchone()
    return float(row[0]) if row and row[0] is not None else None


def _window_return(conn, symbol: str, region: str, t0, t1) -> float | None:
    p0 = _px_on_or_before(conn, symbol, region, t0)
    p1 = _px_on_or_before(conn, symbol, region, t1)
    if p0 and p1 and p0 > 0:
        return p1 / p0 - 1.0
    return None


def _directional_correct(view: str | None, realized: float | None, alpha: float | None) -> bool | None:
    if realized is None:
        return None
    v = (view or "").upper()
    if v == "POSITIVE":
        return realized > 0
    if v == "NEGATIVE":
        return realized < 0
    if v == "NEUTRAL":
        # "Fair value" is right when it tracks the market (small alpha).
        a = alpha if alpha is not None else realized
        return abs(a) < _NEUTRAL_BAND
    return None


def run_verdict_outcomes_backfill(region: str = "us", limit: int | None = None) -> dict:
    """Compute/refresh realized-return outcomes for all v1 verdicts × horizons.
    Idempotent upsert. Returns counts."""
    if not VERDICT_OUTCOMES_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    now = datetime.now(timezone.utc)
    written = matured = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            q = (
                "SELECT symbol, run_ts, view, conviction, valuation_rank, "
                "(price_snapshot->>'price')::numeric AS entry_px, model_version "
                "FROM analyst_research "
                "WHERE model_version IN ('lead_analyst:v1', 'lead_analyst:sonnet:v1') "
                "AND view IS NOT NULL ORDER BY run_ts DESC"
            )
            if limit:
                q += f" LIMIT {int(limit)}"
            verdicts = conn.execute(text(q)).mappings().all()

            for v in verdicts:
                sym = (v["symbol"] or "").upper()
                run_ts = v["run_ts"]
                if not sym or run_ts is None:
                    continue
                entry_px = v["entry_px"]
                if entry_px is None:
                    entry_px = _px_on_or_before(conn, sym, region, run_ts)
                if not entry_px:
                    continue
                entry_px = float(entry_px)

                for hz in _HORIZONS:
                    exit_target = run_ts + timedelta(days=hz)
                    is_matured = now >= exit_target
                    exit_px = realized = bench = alpha = None
                    exit_ts = None
                    if is_matured:
                        exit_px = _px_on_or_before(conn, sym, region, exit_target)
                        if exit_px and entry_px > 0:
                            realized = exit_px / entry_px - 1.0
                            exit_ts = exit_target
                            bench = _window_return(conn, _BENCHMARK, region, run_ts, exit_target)
                            if bench is not None:
                                alpha = realized - bench
                        else:
                            # horizon elapsed but no price yet (delisted/gap) —
                            # record as not-matured so a later run can fill it.
                            is_matured = False
                    dc = _directional_correct(v["view"], realized, alpha) if is_matured else None

                    conn.execute(text("""
                        INSERT INTO verdict_outcomes
                          (symbol, region, verdict_run_ts, model_version, view, conviction,
                           valuation_rank, horizon_days, entry_ts, entry_px, exit_target_ts,
                           exit_ts, exit_px, realized_return, benchmark_return, alpha,
                           matured, directional_correct, updated_at)
                        VALUES
                          (:sym, :reg, :rts, :mv, :view, :conv, :vrank, :hz, :ets, :epx,
                           :xt, :xts, :xpx, :ret, :bench, :alpha, :mat, :dc, :now)
                        ON CONFLICT (symbol, verdict_run_ts, horizon_days) DO UPDATE SET
                          exit_ts = EXCLUDED.exit_ts,
                          exit_px = EXCLUDED.exit_px,
                          realized_return = EXCLUDED.realized_return,
                          benchmark_return = EXCLUDED.benchmark_return,
                          alpha = EXCLUDED.alpha,
                          matured = EXCLUDED.matured,
                          directional_correct = EXCLUDED.directional_correct,
                          updated_at = EXCLUDED.updated_at
                    """), {
                        "sym": sym, "reg": region, "rts": run_ts, "mv": v["model_version"],
                        "view": v["view"], "conv": v["conviction"], "vrank": v["valuation_rank"],
                        "hz": hz, "ets": run_ts, "epx": entry_px, "xt": exit_target,
                        "xts": exit_ts, "xpx": exit_px, "ret": realized, "bench": bench,
                        "alpha": alpha, "mat": is_matured, "dc": dc, "now": now,
                    })
                    written += 1
                    if is_matured:
                        matured += 1
            conn.commit()
        return {"ok": True, "verdicts": len(verdicts), "rows_written": written, "matured": matured}
    except Exception as e:
        log.exception("run_verdict_outcomes_backfill failed: %s", e)
        return {"ok": False, "error": str(e)}


def summarize_outcomes(region: str = "us") -> dict:
    """Aggregate matured outcomes by view × horizon: n, hit-rate, avg realized,
    avg alpha. The realized-return read for validating verdicts/triage/channels."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                -- view_basis IS IN THE GROUPING, and must stay there. `view`
                -- is sealed at publish and scored here, so when its definition
                -- changes (Phase 3.1: probability-weighted expected price ->
                -- the deterministic required-path read) two populations meaning
                -- different things would otherwise be averaged into one hit
                -- rate. 2,140 rows already carry the old basis. A break in the
                -- compounding calibration record that nobody can see is the one
                -- failure that cannot be repaired afterwards, because after the
                -- fact there is no way to tell which rows meant which.
                SELECT COALESCE(view_basis, 'expected_price') AS view_basis,
                       view, horizon_days,
                       COUNT(*) AS n,
                       ROUND(AVG((directional_correct)::int)::numeric, 3) AS hit_rate,
                       ROUND(AVG(realized_return)::numeric, 4) AS avg_return,
                       ROUND(AVG(alpha)::numeric, 4) AS avg_alpha
                FROM verdict_outcomes
                WHERE region = :r AND matured = TRUE
                GROUP BY COALESCE(view_basis, 'expected_price'), view, horizon_days
                ORDER BY horizon_days, view
            """), {"r": region}).mappings().all()
        return {"ok": True, "rows": [dict(r) for r in rows]}
    except Exception as e:
        log.warning("summarize_outcomes failed: %s", e)
        return {"ok": False, "error": str(e)}


def summarize_by_channel(region: str = "us") -> dict:
    """Per-FUNNEL-CHANNEL realized returns: attributes each matured verdict to
    the channel(s) that surfaced it (latest candidate_channels snapshot at/before
    the verdict), unnests, and aggregates by channel × horizon. This is the
    evidence that decides which channels (incl. paid Haiku) earn their place."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                WITH attr AS (
                  SELECT vo.realized_return, vo.alpha, vo.directional_correct, vo.horizon_days,
                         (SELECT cc.channels FROM candidate_channels cc
                          WHERE cc.symbol = vo.symbol AND cc.region = vo.region
                            AND cc.surfaced_ts <= vo.verdict_run_ts
                          ORDER BY cc.surfaced_ts DESC LIMIT 1) AS channels
                  FROM verdict_outcomes vo
                  WHERE vo.region = :r AND vo.matured = TRUE
                )
                SELECT ch AS channel, horizon_days,
                       COUNT(*) AS n,
                       ROUND(AVG((directional_correct)::int)::numeric, 3) AS hit_rate,
                       ROUND(AVG(realized_return)::numeric, 4) AS avg_return,
                       ROUND(AVG(alpha)::numeric, 4) AS avg_alpha
                FROM attr, jsonb_array_elements_text(attr.channels) ch
                WHERE attr.channels IS NOT NULL
                GROUP BY ch, horizon_days
                ORDER BY horizon_days, avg_alpha DESC NULLS LAST
            """), {"r": region}).mappings().all()
        return {"ok": True, "rows": [dict(r) for r in rows]}
    except Exception as e:
        log.warning("summarize_by_channel failed: %s", e)
        return {"ok": False, "error": str(e)}


def summarize_by_model(region: str = "us") -> dict:
    """Sonnet-vs-Opus bake-off: matured realized returns by model_version ×
    horizon. The evidence that decides whether the Opus tier earns its 5x
    premium over the Sonnet pre-screen on the SAME names."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT model_version, horizon_days,
                       COUNT(*) AS n,
                       ROUND(AVG((directional_correct)::int)::numeric, 3) AS hit_rate,
                       ROUND(AVG(realized_return)::numeric, 4) AS avg_return,
                       ROUND(AVG(alpha)::numeric, 4) AS avg_alpha
                FROM verdict_outcomes
                WHERE region = :r AND matured = TRUE
                GROUP BY model_version, horizon_days
                ORDER BY horizon_days, model_version
            """), {"r": region}).mappings().all()
        return {"ok": True, "rows": [dict(r) for r in rows]}
    except Exception as e:
        log.warning("summarize_by_model failed: %s", e)
        return {"ok": False, "error": str(e)}
