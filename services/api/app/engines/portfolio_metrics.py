# app/engines/portfolio_metrics.py
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Literal, TypedDict

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings
from ..migrations import has_table


Window = Literal["month", "year", "3y", "5y", "all"]

# ---------------------------------------------------------------------------
# Process-level TTL cache
# ---------------------------------------------------------------------------
_METRICS_CACHE: dict[str, tuple[float, dict]] = {}
_METRICS_CACHE_TTL = 120  # seconds


def _metrics_cache_get(key: str) -> dict | None:
    entry = _METRICS_CACHE.get(key)
    if entry and (time.monotonic() - entry[0]) < _METRICS_CACHE_TTL:
        return entry[1]
    return None


def _metrics_cache_set(key: str, value: dict) -> None:
    _METRICS_CACHE[key] = (time.monotonic(), value)


def invalidate_metrics_cache(user_id: str | None = None) -> None:
    if user_id:
        prefix = f"{user_id}:"
        keys = [k for k in _METRICS_CACHE if k.startswith(prefix)]
        for k in keys:
            _METRICS_CACHE.pop(k, None)
    else:
        _METRICS_CACHE.clear()


class PortfolioMetrics(TypedDict):
    ok: bool
    as_of: str
    window: str
    account_id: str
    total_value: float
    total_cost: float | None
    total_pnl: float | None
    total_pnl_pct: float | None
    money_weighted_return: float | None
    time_weighted_return: float | None
    cost_basis_complete: bool
    cost_basis_positions_total: int
    cost_basis_positions_known: int
    cost_basis_missing_symbols: list[str]
    notes: list[str]


def _latest_price_by_symbol(region: str, symbols: list[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    syms = sorted({str(s or "").upper().strip() for s in symbols if str(s or "").strip()})
    if not syms:
        return out
    if not has_table("market_price_daily"):
        return out

    engine = get_engine()
    with engine.connect() as conn:
        for i in range(0, len(syms), 200):
            chunk = syms[i : i + 200]
            binds = ", ".join(f":sym_{j}" for j in range(len(chunk)))
            params = {"region": region}
            for j, sym in enumerate(chunk):
                params[f"sym_{j}"] = sym
            rows = conn.execute(
                text(
                    f"""
                    SELECT p.symbol, p.close
                    FROM market_price_daily p
                    JOIN (
                      SELECT symbol, MAX(ts) AS max_ts
                      FROM market_price_daily
                      WHERE region=:region AND symbol IN ({binds})
                      GROUP BY symbol
                    ) latest
                      ON latest.symbol = p.symbol AND latest.max_ts = p.ts
                    WHERE p.region=:region
                    """
                ),
                params,
            ).mappings().all()
            for row in rows:
                sym = str(row.get("symbol") or "").upper().strip()
                close = row.get("close")
                try:
                    px = float(close)
                except Exception:
                    px = 0.0
                if sym and px > 0:
                    out[sym] = px
    return out


def compute_portfolio_metrics(
    window: Window = "year",
    account_id: str | None = None,
    region: str | None = None,
    user_id: str | None = None,
) -> PortfolioMetrics:
    """
    v1 metrics based on current positions table.
    If you later add time-series NAV / transactions, we’ll compute true MWR/TWR by window.
    """
    acct = account_id or settings.DEFAULT_ACCOUNT_ID
    reg = str(region or "us").strip().lower() or "us"
    uid = user_id or ""

    cache_key = f"{uid}:{acct}:{window}:{reg}"
    cached = _metrics_cache_get(cache_key)
    if cached is not None:
        return cached

    engine = get_engine()
    now = datetime.now(timezone.utc)

    # account_id=None or "all" → aggregate all accounts for this user
    if account_id in (None, "all", ""):
        rows_sql = text("""
            SELECT symbol, qty, avg_cost, mkt_price
            FROM portfolio_positions
            WHERE (user_id = :uid OR user_id IS NULL)
              AND COALESCE(qty, 0) <> 0
        """)
        params: dict = {"uid": uid}
    else:
        rows_sql = text("""
            SELECT symbol, qty, avg_cost, mkt_price
            FROM portfolio_positions
            WHERE account_id = :acct
              AND (user_id = :uid OR user_id IS NULL)
              AND COALESCE(qty, 0) <> 0
        """)
        params = {"acct": acct, "uid": uid}

    with engine.connect() as conn:
        rows = conn.execute(rows_sql, params).mappings().all()

    symbols = [str(r.get("symbol") or "").upper().strip() for r in rows if str(r.get("symbol") or "").strip()]
    price_fallback = _latest_price_by_symbol(reg, symbols)

    total_value = 0.0
    total_cost_known = 0.0
    positions_total = 0
    positions_known = 0
    priced_positions = 0
    for row in rows:
        sym = str(row.get("symbol") or "").upper().strip()
        try:
            qty = float(row.get("qty") or 0.0)
        except Exception:
            qty = 0.0
        try:
            avg_cost = float(row.get("avg_cost") or 0.0)
        except Exception:
            avg_cost = 0.0
        try:
            mkt_price = float(row.get("mkt_price") or 0.0)
        except Exception:
            mkt_price = 0.0

        positions_total += 1
        if avg_cost > 0:
            positions_known += 1
            total_cost_known += qty * avg_cost

        effective_price = mkt_price if mkt_price > 0 else float(price_fallback.get(sym, 0.0))
        if effective_price > 0:
            priced_positions += 1
        total_value += qty * effective_price

    cost_basis_complete = positions_total > 0 and positions_known == positions_total
    total_cost = total_cost_known if cost_basis_complete else None
    total_pnl = (total_value - total_cost_known) if cost_basis_complete else None
    total_pnl_pct = (total_pnl / total_cost_known) if (cost_basis_complete and total_cost_known > 0 and total_pnl is not None) else None

    if account_id in (None, "all", ""):
        missing_syms_sql = text("""
            SELECT symbol FROM portfolio_positions
            WHERE (user_id = :uid OR user_id IS NULL)
              AND COALESCE(qty, 0) <> 0 AND COALESCE(avg_cost, 0.0) <= 0
            ORDER BY symbol ASC LIMIT 12
        """)
        missing_params: dict = {"uid": uid}
    else:
        missing_syms_sql = text("""
            SELECT symbol FROM portfolio_positions
            WHERE account_id = :acct AND (user_id = :uid OR user_id IS NULL)
              AND COALESCE(qty, 0) <> 0 AND COALESCE(avg_cost, 0.0) <= 0
            ORDER BY symbol ASC LIMIT 12
        """)
        missing_params = {"acct": acct, "uid": uid}
    with engine.connect() as conn:
        missing_rows = conn.execute(missing_syms_sql, missing_params).mappings().all()
    missing_symbols = [str(r.get("symbol") or "").upper() for r in missing_rows if str(r.get("symbol") or "").strip()]

    notes: list[str] = []
    notes.append("v1 uses current positions only (no historical NAV yet).")
    notes.append(f"Valuation uses latest {reg.upper()} market prices when upload prices are missing.")
    if total_value == 0:
        notes.append("Market prices are unavailable for current holdings in this region; run market-data sync or use a region with coverage.")
    elif priced_positions < positions_total:
        notes.append(f"Priced {priced_positions}/{positions_total} holdings from latest market data.")
    if not cost_basis_complete:
        notes.append("Cost basis is missing for some holdings. P&L and return are hidden until avg_cost is provided.")

    # Placeholders until you add transactions or NAV history tables
    mwr = None
    twr = None

    result = {
        "ok": True,
        "as_of": now.isoformat(),
        "window": window,
        "account_id": acct,
        "total_value": round(total_value, 2),
        "total_cost": (round(total_cost, 2) if total_cost is not None else None),
        "total_pnl": (round(total_pnl, 2) if total_pnl is not None else None),
        "total_pnl_pct": (round(total_pnl_pct, 4) if total_pnl_pct is not None else None),
        "money_weighted_return": mwr,
        "time_weighted_return": twr,
        "cost_basis_complete": cost_basis_complete,
        "cost_basis_positions_total": positions_total,
        "cost_basis_positions_known": positions_known,
        "cost_basis_missing_symbols": missing_symbols,
        "notes": notes,
    }
    # Don't cache if total_value is 0 — degraded response from cold start
    if result.get("total_value", 0) > 0:
        _metrics_cache_set(cache_key, result)
    return result
