"""Phase 7.14a — harvest matured verdicts at a configurable horizon.

Rationale: the default `eval_valuation_backtest` orchestrator uses
`primary_horizon=90`, which means rows must be ≥90 days old to contribute.
Dawo went live March 2026, so no verdict has matured 90d yet (as of April).

This module runs the same core compute (Spearman IC + multi-horizon hit rate)
against a shorter horizon window — 60 days by default — by fetching matured
rows at that shorter cutoff and computing realized return vs SPY benchmark.

This is clean PIT harvesting — verdicts were genuinely issued at `run_ts`;
we just measure what happened next. No look-ahead, no data contamination.

Output shape mirrors the existing predictive_accuracy orchestrator fields
(`information_coefficient`, `hit_rate_<N>d`, `quintile_spread`) so the
existing dashboard tiles consume it without UI changes, other than a
label-level 60d/90d toggle handled in the frontend.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .valuation_backtest import (
    _spearman,
    _price_on_or_after,
    _price_on_or_before,
)

log = logging.getLogger(__name__)

_BENCHMARK = "SPY"
_MIN_SAMPLES = 10
_LIMIT = 500


def _fetch_pit_universe(eng, horizon_days: int) -> list[dict[str, Any]]:
    """Load analyst_rankings rows matured at `horizon_days`, with realized return.

    Filter: `run_ts + horizon_days <= now - 1d` (the -1d avoids today's
    possibly-incomplete market data). Also dedupes multiple runs for the
    same (symbol, calendar-date) pair — prod seeds can produce 300+ dupe
    rows per symbol per day.

    Phase 7.14.1 — additionally requires the symbol to have at least one
    market_price_daily row on or after the intended exit date (i.e. the
    symbol is still actively priced). Dropped-coverage tickers (e.g.
    ARWR, ETSY, etc. — whose last price_daily entry is frozen on the
    exact run_ts) yield null realized returns and would otherwise inflate
    the "skipped" count without contributing signal.
    """
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=horizon_days + 1)).isoformat()
    # Liveness floor: require the symbol to have been priced within the
    # last 30 days. Dropped-coverage tickers (ARWR, ETSY, etc. — prices
    # frozen at their last analyst run 60+ days ago) fail this filter
    # and stay out of the sample. Actively-tracked symbols (AAPL, MSFT,
    # etc.) pass. 30d is loose enough to tolerate a brief data outage
    # but tight enough to exclude the dead universe.
    min_exit_ts = (now - timedelta(days=30)).strftime("%Y-%m-%d")

    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT ar.symbol, ar.run_ts, ar.analyst_view, ar.conviction,
                   ar.upside_pct, ar.price_snapshot
            FROM analyst_rankings ar
            WHERE ar.run_ts <= :cutoff
              AND ar.upside_pct IS NOT NULL
              AND ar.conviction IS NOT NULL
              AND ar.analyst_view IN ('POSITIVE', 'NEGATIVE', 'NEUTRAL')
              AND EXISTS (
                  SELECT 1 FROM market_price_daily mpd
                  WHERE mpd.symbol = ar.symbol
                    AND mpd.ts >= :min_exit_ts
              )
            ORDER BY ar.run_ts DESC
            LIMIT :lim
        """), {"cutoff": cutoff, "min_exit_ts": min_exit_ts,
               "lim": _LIMIT}).fetchall()

    # Python-side dedupe: keep only the latest row per (symbol, YYYY-MM-DD).
    # Portable across SQLite (tests) and Postgres (prod).
    _seen: set[tuple[str, str]] = set()
    _deduped: list = []
    for row in rows:
        sym = str(row[0])
        ts_str = str(row[1])
        day_key = ts_str[:10] if len(ts_str) >= 10 else ts_str
        key = (sym, day_key)
        if key in _seen:
            continue
        _seen.add(key)
        _deduped.append(row)
    rows = _deduped

    if not rows:
        return []

    # Parse rows + entry price from snapshot
    records: list[dict[str, Any]] = []
    import json as _json
    for row in rows:
        symbol = str(row[0])
        try:
            run_dt = datetime.fromisoformat(str(row[1]).replace("Z", "+00:00"))
        except Exception:
            continue
        view = str(row[2])
        conviction = int(row[3]) if row[3] is not None else None
        try:
            upside_pct = float(row[4])
        except (TypeError, ValueError):
            continue
        entry_price = None
        snap = row[5]
        if isinstance(snap, str):
            try:
                snap = _json.loads(snap)
            except Exception:
                snap = {}
        if isinstance(snap, dict):
            try:
                entry_price = float(snap.get("price")) if snap.get("price") else None
            except (TypeError, ValueError):
                entry_price = None

        records.append({
            "symbol": symbol,
            "run_dt": run_dt,
            "run_ts_str": run_dt.strftime("%Y-%m-%d"),
            "analyst_view": view,
            "conviction": conviction,
            "upside_pct": upside_pct,
            "entry_price": entry_price,
        })

    if not records:
        return []

    # Batch fetch prices for symbols + SPY
    all_syms = list({r["symbol"] for r in records} | {_BENCHMARK})
    min_date = min(r["run_ts_str"] for r in records)
    max_exit_dt = max(r["run_dt"] for r in records) + timedelta(days=horizon_days)
    max_exit = max_exit_dt.strftime("%Y-%m-%d")

    prices: dict[str, list[tuple[str, float]]] = defaultdict(list)
    with eng.connect() as conn:
        try:
            sym_binds = ", ".join(f":s{i}" for i in range(len(all_syms)))
            pr_rows = conn.execute(
                text(f"""
                    SELECT symbol, ts, close
                    FROM market_price_daily
                    WHERE symbol IN ({sym_binds})
                      AND ts >= :min_d AND ts <= :max_d
                    ORDER BY symbol, ts ASC
                """),
                {**{f"s{i}": s for i, s in enumerate(all_syms)},
                 "min_d": min_date, "max_d": max_exit},
            ).fetchall()
            for pr in pr_rows:
                sym = str(pr[0])
                date_str = str(pr[1])[:10]
                try:
                    close = float(pr[2])
                except (TypeError, ValueError):
                    continue
                if close > 0:
                    prices[sym].append((date_str, close))
        except Exception as e:
            log.warning("pit_harvest: price fetch failed: %s", e)

    # Phase 7.14.1: direct-SQL entry-price fallback. The batch fetch above is
    # bounded to [min_run_ts, max_run_ts + horizon], so symbols whose only
    # pre-run_ts prices lie outside that window don't land in the dict. Legacy
    # debate-era rows typically have `price_snapshot.price` missing too, so
    # we were silently dropping 100% of them. This second fallback hits
    # market_price_daily once per miss, which is fine for <500 rows.
    def _direct_price_at_or_before(symbol: str, date_str: str) -> float | None:
        try:
            with eng.connect() as _conn:
                row = _conn.execute(text("""
                    SELECT close FROM market_price_daily
                    WHERE symbol = :sym AND ts <= :date
                    ORDER BY ts DESC LIMIT 1
                """), {"sym": symbol.upper(), "date": date_str}).fetchone()
                if row and row[0]:
                    v = float(row[0])
                    return v if v > 0 else None
        except Exception:
            return None
        return None

    def _direct_price_at_or_after(symbol: str, date_str: str) -> float | None:
        try:
            with eng.connect() as _conn:
                row = _conn.execute(text("""
                    SELECT close FROM market_price_daily
                    WHERE symbol = :sym AND ts >= :date
                    ORDER BY ts ASC LIMIT 1
                """), {"sym": symbol.upper(), "date": date_str}).fetchone()
                if row and row[0]:
                    v = float(row[0])
                    return v if v > 0 else None
        except Exception:
            return None
        return None

    # Compute realized return at `horizon_days`
    enriched: list[dict[str, Any]] = []
    now_dt = datetime.now(timezone.utc)
    for rec in records:
        sym = rec["symbol"]
        run_dt = rec["run_dt"]
        entry_date = rec["run_ts_str"]
        entry_price = rec.get("entry_price")
        if entry_price is None or entry_price <= 0:
            entry_price = _price_on_or_before(prices.get(sym, []), entry_date)
        if entry_price is None or entry_price <= 0:
            # Phase 7.14.1: direct SQL fallback — batch dict may not have
            # pre-entry-date prices for this symbol.
            entry_price = _direct_price_at_or_before(sym, entry_date)
        if entry_price is None or entry_price <= 0:
            continue

        exit_dt = run_dt + timedelta(days=horizon_days)
        if exit_dt > now_dt:
            continue  # shouldn't happen after cutoff filter, defensive
        exit_date = exit_dt.strftime("%Y-%m-%d")
        p_exit = _price_on_or_after(prices.get(sym, []), exit_date)
        if p_exit is None:
            p_exit = _direct_price_at_or_after(sym, exit_date)
        if p_exit is None:
            continue

        stock_ret = (p_exit - entry_price) / entry_price

        # SPY benchmark — same direct-SQL fallback as entry/exit.
        sp_entry = _price_on_or_before(prices.get(_BENCHMARK, []), entry_date)
        if sp_entry is None or sp_entry <= 0:
            sp_entry = _direct_price_at_or_before(_BENCHMARK, entry_date)
        sp_exit = _price_on_or_after(prices.get(_BENCHMARK, []), exit_date)
        if sp_exit is None or sp_exit <= 0:
            sp_exit = _direct_price_at_or_after(_BENCHMARK, exit_date)
        spy_ret = None
        if sp_entry and sp_entry > 0 and sp_exit:
            spy_ret = (sp_exit - sp_entry) / sp_entry

        enriched.append({
            **rec,
            "entry_price": entry_price,
            "realized_return": stock_ret,
            "spy_return": spy_ret,
        })

    return enriched


def harvest_matured_verdicts(
    horizon_days: int = 60,
    region: str = "us",  # noqa: ARG001 — kept for interface parity
) -> dict[str, Any]:
    """Entry point — returns standard eval dict with IC + hit rate + quintile
    spread at the given horizon, computed from verdicts issued ≥ horizon_days ago.
    """
    try:
        eng = get_engine()
    except Exception as e:
        return {
            "ok": False, "passed": False, "skipped": True,
            "reason": f"db_unavailable: {e}",
            "metrics": {}, "failures": [],
        }

    try:
        records = _fetch_pit_universe(eng, horizon_days=horizon_days)
    except Exception as e:
        log.warning("harvest_matured_verdicts fetch failed: %s", e)
        return {
            "ok": False, "passed": False, "skipped": True,
            "reason": f"fetch_failed: {e}",
            "metrics": {}, "failures": [],
        }

    if len(records) < _MIN_SAMPLES:
        return {
            "ok": True, "passed": None, "skipped": True,
            "reason": f"only_{len(records)}_records_need_{_MIN_SAMPLES}",
            "metrics": {
                "horizon_days": horizon_days,
                "sample_size": len(records),
            },
            "failures": [],
        }

    # ── Metrics ──────────────────────────────────────────────────────────────
    xs = [r["upside_pct"] for r in records]
    ys = [r["realized_return"] for r in records]
    ic = _spearman(xs, ys)

    # Hit rate vs SPY (directional agreement with benchmark excess)
    n = len(records)
    hits = 0
    hits_denom = 0
    for r in records:
        if r.get("spy_return") is None:
            continue
        excess = r["realized_return"] - r["spy_return"]
        predicted_up = r["upside_pct"] > 0
        realized_up = excess > 0
        hits_denom += 1
        if predicted_up == realized_up:
            hits += 1
    hit_rate = (hits / hits_denom) if hits_denom > 0 else None

    # Quintile spread — top upside vs bottom upside realized returns
    sorted_records = sorted(records, key=lambda r: r["upside_pct"])
    q_size = max(1, n // 5)
    q1 = sorted_records[:q_size]
    q5 = sorted_records[-q_size:]
    q1_median = sorted([r["realized_return"] for r in q1])[len(q1) // 2] if q1 else None
    q5_median = sorted([r["realized_return"] for r in q5])[len(q5) // 2] if q5 else None
    quintile_spread = (
        q5_median - q1_median
        if (q1_median is not None and q5_median is not None)
        else None
    )

    metrics = {
        "horizon_days": horizon_days,
        "sample_size": n,
        "information_coefficient": round(ic, 4) if ic is not None else None,
        f"hit_rate_{horizon_days}d": round(hit_rate, 4) if hit_rate is not None else None,
        f"sample_size_{horizon_days}d": hits_denom,
        "quintile_spread_pct": round(quintile_spread, 4) if quintile_spread is not None else None,
        "q1_median_return": round(q1_median, 4) if q1_median is not None else None,
        "q5_median_return": round(q5_median, 4) if q5_median is not None else None,
    }

    failures: list[str] = []
    if ic is not None and ic < 0.02:
        failures.append(f"IC={ic:.4f} < 0.02 threshold")
    if hit_rate is not None and hit_rate < 0.50:
        failures.append(f"hit_rate_{horizon_days}d={hit_rate:.3f} < 0.50")

    return {
        "ok": True,
        "passed": len(failures) == 0,
        "skipped": False,
        "metrics": metrics,
        "failures": failures,
    }
