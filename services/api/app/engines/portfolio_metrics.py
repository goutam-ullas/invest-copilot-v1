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
    total_cost: float
    total_pnl: float
    total_pnl_pct: float | None
    money_weighted_return: float | None
    time_weighted_return: float | None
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
            COALESCE(SUM(qty * COALESCE(avg_cost, 0.0)), 0.0) AS total_cost
        FROM portfolio_positions
        WHERE account_id = :acct
          AND COALESCE(qty, 0) <> 0
    """)

    with engine.connect() as conn:
        row = conn.execute(sql, {"acct": acct}).mappings().first() or {}

    total_value = float(row.get("total_value") or 0.0)
    total_cost = float(row.get("total_cost") or 0.0)
    total_pnl = total_value - total_cost
    total_pnl_pct = (total_pnl / total_cost) if total_cost > 0 else None

    notes: list[str] = []
    notes.append("v1 uses current positions only (no historical NAV yet).")
    if total_value == 0:
        notes.append("Market prices are 0 for some/all positions; add pricing to get real portfolio value.")

    # Placeholders until you add transactions or NAV history tables
    mwr = None
    twr = None

    return {
        "ok": True,
        "as_of": now.isoformat(),
        "window": window,
        "account_id": acct,
        "total_value": round(total_value, 2),
        "total_cost": round(total_cost, 2),
        "total_pnl": round(total_pnl, 2),
        "total_pnl_pct": (round(total_pnl_pct, 4) if total_pnl_pct is not None else None),
        "money_weighted_return": mwr,
        "time_weighted_return": twr,
        "notes": notes,
    }