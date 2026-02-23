# app/engines/portfolio_metrics.py
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, TypedDict

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings


Window = Literal["month", "year", "3y", "5y", "all"]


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


def compute_portfolio_metrics(window: Window = "year", account_id: str | None = None) -> PortfolioMetrics:
    """
    v1 metrics based on current positions table.
    If you later add time-series NAV / transactions, we’ll compute true MWR/TWR by window.
    """
    acct = account_id or settings.DEFAULT_ACCOUNT_ID
    engine = get_engine()
    now = datetime.now(timezone.utc)

    # NOTE:
    # - mkt_price/mkt_value may be 0 until you add pricing.
    # - total_value falls back to qty * mkt_price; if that's 0, it will be 0.
    sql = text("""
        SELECT
            COALESCE(SUM(qty * COALESCE(mkt_price, 0.0)), 0.0) AS total_value,
            COALESCE(SUM(CASE WHEN COALESCE(avg_cost, 0.0) > 0 THEN qty * avg_cost ELSE 0.0 END), 0.0) AS total_cost_known,
            COALESCE(SUM(CASE WHEN COALESCE(qty, 0) <> 0 THEN 1 ELSE 0 END), 0) AS positions_total,
            COALESCE(SUM(CASE WHEN COALESCE(qty, 0) <> 0 AND COALESCE(avg_cost, 0.0) > 0 THEN 1 ELSE 0 END), 0) AS positions_known
        FROM portfolio_positions
        WHERE account_id = :acct
          AND COALESCE(qty, 0) <> 0
    """)

    with engine.connect() as conn:
        row = conn.execute(sql, {"acct": acct}).mappings().first() or {}

    total_value = float(row.get("total_value") or 0.0)
    total_cost_known = float(row.get("total_cost_known") or 0.0)
    positions_total = int(row.get("positions_total") or 0)
    positions_known = int(row.get("positions_known") or 0)
    cost_basis_complete = positions_total > 0 and positions_known == positions_total
    total_cost = total_cost_known if cost_basis_complete else None
    total_pnl = (total_value - total_cost_known) if cost_basis_complete else None
    total_pnl_pct = (total_pnl / total_cost_known) if (cost_basis_complete and total_cost_known > 0 and total_pnl is not None) else None

    missing_syms_sql = text("""
        SELECT symbol
        FROM portfolio_positions
        WHERE account_id = :acct
          AND COALESCE(qty, 0) <> 0
          AND COALESCE(avg_cost, 0.0) <= 0
        ORDER BY symbol ASC
        LIMIT 12
    """)
    with engine.connect() as conn:
        missing_rows = conn.execute(missing_syms_sql, {"acct": acct}).mappings().all()
    missing_symbols = [str(r.get("symbol") or "").upper() for r in missing_rows if str(r.get("symbol") or "").strip()]

    notes: list[str] = []
    notes.append("v1 uses current positions only (no historical NAV yet).")
    if total_value == 0:
        notes.append("Market prices are 0 for some/all positions; add pricing to get real portfolio value.")
    if not cost_basis_complete:
        notes.append("Cost basis is missing for some holdings. P&L and return are hidden until avg_cost is provided.")

    # Placeholders until you add transactions or NAV history tables
    mwr = None
    twr = None

    return {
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
