"""Phase 7.14b — Point-in-time backtest engine (deterministic methods only).

Replays DCF (and optionally peer comps) as-of historical anchor dates using
only data filed/priced at or before the anchor. No LLM, no full Lead Analyst
loop — just the deterministic valuation math with PIT-filtered inputs.

Outputs rows to `pit_backtest_runs`:
  (anchor_date, symbol, region, method, entry_price, implied_price,
   realized_90d_return, realized_180d_return, realized_365d_return)

Composite PK `(anchor_date, symbol, region, method)` → batch reruns are
idempotent.

Consumed by the `/engines/ops/pit-backtest/recent` aggregator route which
feeds Section 2a of the founder dashboard.

## PIT feasibility (per audit on 2026-04-20)

| Method | Earliest anchor | Notes |
|---|---|---|
| DCF | 2021-04 | Limited by market_price_daily range. `company_facts.filed` is PIT-safe. |
| Peer (comps) | 2026-03-01 | `comps_analysis.run_ts` history starts 2026-03. Earlier anchors skip. |
| Forward P/E | 2026-03-23 | Needs consensus_estimates.fetched_at history. |
| PEG | 2026-03-23 | Same as Forward P/E. |
| Reverse DCF | 2026-03-23 | Needs consensus growth at anchor. |
| Consensus PT | N/A | sell_side_ratings has only 5 days of history. |

This module ships DCF + Peer today; other methods get added as their
supporting history accrues.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.forward_model import (
    _extract_historical,
    _project_scenario,
    WACC_RISK_FREE,
    WACC_ERP,
)

log = logging.getLogger(__name__)

# Conservative flat WACC for PIT DCF (don't try to reconstruct historical beta).
# WACC_RISK_FREE + beta(1.0) × WACC_ERP + 1.0% market risk premium.
_PIT_DCF_WACC = WACC_RISK_FREE + 1.0 * WACC_ERP + 0.01


def _price_at_or_before(conn, symbol: str, anchor_date: str) -> float | None:
    """Return the closing price on or before anchor_date for `symbol`."""
    try:
        row = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND ts <= :anchor
            ORDER BY ts DESC LIMIT 1
        """), {"sym": symbol.upper(), "anchor": anchor_date}).fetchone()
        if row and row[0]:
            return float(row[0])
    except Exception as e:
        log.debug("_price_at_or_before(%s, %s) failed: %s", symbol, anchor_date, e)
    return None


def _price_at_or_after(conn, symbol: str, target_date: str) -> float | None:
    """Return the earliest close on or after target_date for `symbol`."""
    try:
        row = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND ts >= :target
            ORDER BY ts ASC LIMIT 1
        """), {"sym": symbol.upper(), "target": target_date}).fetchone()
        if row and row[0]:
            return float(row[0])
    except Exception as e:
        log.debug("_price_at_or_after(%s, %s) failed: %s", symbol, target_date, e)
    return None


def compute_dcf_pit(symbol: str, anchor_date: str, conn) -> float | None:
    """Compute DCF-implied equity price per share as-of `anchor_date`.

    Uses `_extract_historical(symbol, conn, anchor_date=anchor_date)` to read
    only company_facts filed at or before the anchor, then `_project_scenario`
    (pure function, no DB) for the base scenario.

    Returns None when historical data is insufficient (<3 years of pre-anchor
    filings) or projection fails.
    """
    try:
        hist = _extract_historical(symbol, conn, anchor_date=anchor_date)
    except Exception as e:
        log.debug("compute_dcf_pit(%s, %s): _extract_historical failed: %s",
                  symbol, anchor_date, e)
        return None
    if not hist:
        return None

    try:
        sc = _project_scenario(
            historical=hist,
            scenario="base",
            consensus_anchor=None,  # don't use NTM consensus — would leak future
            wacc=_PIT_DCF_WACC,
            assumptions=None,
            wacc_curve_bps=None,
        )
        price = sc.get("implied_price")
        if price is None or not isinstance(price, (int, float)):
            return None
        if price <= 0 or price > 1e6:  # sanity — reject degenerate outputs
            return None
        return float(price)
    except Exception as e:
        log.debug("compute_dcf_pit(%s, %s): project failed: %s",
                  symbol, anchor_date, e)
        return None


def compute_peer_pit(symbol: str, anchor_date: str, conn) -> float | None:
    """Return the regression_implied_value from the closest comps_analysis row
    with run_ts <= anchor_date. Returns None if no historical comps run exists
    before the anchor (pre-2026-03-01 anchors will typically return None).
    """
    try:
        row = conn.execute(text("""
            SELECT regression_implied_value
            FROM comps_analysis
            WHERE symbol = :sym AND run_ts <= :anchor
            ORDER BY run_ts DESC LIMIT 1
        """), {"sym": symbol.upper(), "anchor": anchor_date}).fetchone()
        if row and row[0] is not None:
            v = float(row[0])
            if v > 0 and v < 1e6:
                return v
    except Exception as e:
        log.debug("compute_peer_pit(%s, %s) failed: %s", symbol, anchor_date, e)
    return None


def run_anchor(
    anchor_date: str,
    symbols: list[str],
    region: str = "us",
    conn=None,
) -> dict[str, int]:
    """Compute PIT method prices + forward returns for `symbols` at `anchor_date`.

    Writes rows to `pit_backtest_runs` idempotently (composite PK upsert).
    Returns counters for what succeeded / was skipped.
    """
    now_utc = datetime.now(timezone.utc)
    eng = None
    if conn is None:
        eng = get_engine()
        conn = eng.connect()

    try:
        anchor_dt = datetime.fromisoformat(anchor_date).replace(tzinfo=timezone.utc)
    except ValueError:
        return {"skipped": len(symbols), "reason": "bad_anchor_date"}

    # Forward-return target dates (string form for SQL)
    def _plus(days: int) -> str:
        from datetime import timedelta
        return (anchor_dt.replace(tzinfo=timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d")

    stats: dict[str, int] = {"attempted": 0, "dcf_written": 0, "peer_written": 0, "no_entry_price": 0}
    dialect = conn.engine.dialect.name if hasattr(conn, "engine") else "postgresql"

    def _upsert(sym: str, method: str, entry_price: float | None,
                implied_price: float | None, r90: float | None,
                r180: float | None, r365: float | None) -> None:
        params = {
            "ad": anchor_date, "sym": sym.upper(), "region": region,
            "method": method, "ep": entry_price, "ip": implied_price,
            "r90": r90, "r180": r180, "r365": r365,
            "ca": now_utc.isoformat(),
        }
        if dialect == "postgresql":
            conn.execute(text("""
                INSERT INTO pit_backtest_runs
                  (anchor_date, symbol, region, method, entry_price, implied_price,
                   realized_90d_return, realized_180d_return, realized_365d_return,
                   computed_at)
                VALUES (:ad, :sym, :region, :method, :ep, :ip, :r90, :r180, :r365, :ca)
                ON CONFLICT (anchor_date, symbol, region, method) DO UPDATE SET
                  entry_price = EXCLUDED.entry_price,
                  implied_price = EXCLUDED.implied_price,
                  realized_90d_return = EXCLUDED.realized_90d_return,
                  realized_180d_return = EXCLUDED.realized_180d_return,
                  realized_365d_return = EXCLUDED.realized_365d_return,
                  computed_at = EXCLUDED.computed_at
            """), params)
        else:
            conn.execute(text("""
                INSERT OR REPLACE INTO pit_backtest_runs
                  (anchor_date, symbol, region, method, entry_price, implied_price,
                   realized_90d_return, realized_180d_return, realized_365d_return,
                   computed_at)
                VALUES (:ad, :sym, :region, :method, :ep, :ip, :r90, :r180, :r365, :ca)
            """), params)

    for sym in symbols:
        stats["attempted"] += 1
        entry_price = _price_at_or_before(conn, sym, anchor_date)
        if entry_price is None or entry_price <= 0:
            stats["no_entry_price"] += 1
            continue

        # Realized returns — only fill if market data exists at target date
        def _ret(days: int) -> float | None:
            p = _price_at_or_after(conn, sym, _plus(days))
            if p is None or p <= 0:
                return None
            # Anti-look-ahead: if target_date > now - 1d, skip (not matured)
            from datetime import timedelta
            target_dt = anchor_dt + timedelta(days=days)
            if target_dt > now_utc - timedelta(days=1):
                return None
            return (p - entry_price) / entry_price

        r90 = _ret(90)
        r180 = _ret(180)
        r365 = _ret(365)

        # DCF
        dcf_price = compute_dcf_pit(sym, anchor_date, conn)
        if dcf_price is not None:
            _upsert(sym, "dcf", entry_price, dcf_price, r90, r180, r365)
            stats["dcf_written"] += 1

        # Peer (only fires for anchors ≥ 2026-03-01 with comps_analysis history)
        peer_price = compute_peer_pit(sym, anchor_date, conn)
        if peer_price is not None:
            _upsert(sym, "peer", entry_price, peer_price, r90, r180, r365)
            stats["peer_written"] += 1

    try:
        conn.commit()
    except Exception:
        pass

    if eng is not None:
        try:
            conn.close()
        except Exception:
            pass

    return stats
