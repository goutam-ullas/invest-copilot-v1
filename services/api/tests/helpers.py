# tests/helpers.py
"""Reusable seeding helpers for Dawo backend tests."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import text


def ts_ago(hours: float = 0, days: float = 0) -> str:
    """Return an ISO timestamp N hours/days in the past."""
    dt = datetime.now(timezone.utc) - timedelta(hours=hours, days=days)
    return dt.isoformat()


def date_ago(days: int = 0) -> str:
    """Return a date string N days in the past."""
    dt = datetime.now(timezone.utc) - timedelta(days=days)
    return dt.strftime("%Y-%m-%d")


def seed_analyst_ranking(
    conn,
    symbol: str = "AAPL",
    region: str = "us",
    conviction: int = 75,
    analyst_view: str = "POSITIVE",
    upside_pct: float = 15.0,
    target_range: dict | None = None,
    run_ts: str | None = None,
    checklist_json: dict | None = None,
    user_id: str = "test-user",
) -> None:
    """Insert a single analyst_rankings row."""
    if run_ts is None:
        run_ts = ts_ago(hours=2)
    if target_range is None:
        target_range = {"target_low": 140, "target_base": 160, "target_high": 180, "confidence": 0.7}
    conn.execute(
        text("""
            INSERT INTO analyst_rankings
                (symbol, region, analyst_view, conviction, upside_pct, target_range,
                 run_ts, checklist_json, user_id, rank, analyst_score)
            VALUES
                (:sym, :region, :view, :conv, :upside, :tr, :ts, :cl, :uid, 1, 70)
        """),
        {
            "sym": symbol,
            "region": region,
            "view": analyst_view,
            "conv": conviction,
            "upside": upside_pct,
            "tr": json.dumps(target_range),
            "ts": run_ts,
            "cl": json.dumps(checklist_json or {}),
            "uid": user_id,
        },
    )


def seed_market_prices(
    conn,
    symbol: str = "AAPL",
    region: str = "us",
    num_days: int = 100,
    start_price: float = 150.0,
    daily_return: float = 0.001,
) -> None:
    """Insert synthetic daily price data for a symbol."""
    price = start_price
    for i in range(num_days):
        dt = datetime.now(timezone.utc) - timedelta(days=num_days - i)
        conn.execute(
            text("""
                INSERT INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES (:sym, :region, :ts, :c, :vol)
            """),
            {
                "sym": symbol,
                "region": region,
                "ts": dt.strftime("%Y-%m-%d"),
                "c": price,
                "vol": 1_000_000,
            },
        )
        price *= (1 + daily_return)


def seed_portfolio_position(
    conn,
    user_id: str = "test-user",
    account_id: str = "primary",
    symbol: str = "AAPL",
    qty: float = 100,
    avg_cost: float = 120.0,
    mkt_value: float | None = None,
) -> None:
    """Insert a portfolio position."""
    conn.execute(
        text("""
            INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, avg_cost, mkt_value)
            VALUES (:uid, :aid, :sym, :qty, :cost, :mv)
        """),
        {
            "uid": user_id,
            "aid": account_id,
            "sym": symbol,
            "qty": qty,
            "cost": avg_cost,
            "mv": mkt_value or qty * avg_cost * 1.2,
        },
    )


# ---------------------------------------------------------------------------
# Company archetypes for output sanity tests
# ---------------------------------------------------------------------------

ARCHETYPES = {
    "megacap_stable": {
        "revenue_base": 400e9, "oi_margin": 0.20, "da_pct": 0.03,
        "growth": 0.05, "capex_pct": 0.03, "shares": 15e9,
        "market_cap": 3e12, "price": 200.0, "beta": 1.1,
    },
    "profitability_inflection": {
        "revenue_base": 15e9, "growth": 0.30,
        "oi_margins": [-0.20, -0.15, -0.05, 0.10, 0.15],
        "da_pct": 0.02, "capex_pct": 0.05, "shares": 2e9,
        "market_cap": 150e9, "price": 75.0, "beta": 1.4,
    },
    "mature_value": {
        "revenue_base": 90e9, "oi_margin": 0.25, "da_pct": 0.04,
        "growth": 0.02, "capex_pct": 0.03, "shares": 2.4e9,
        "market_cap": 400e9, "price": 165.0, "beta": 0.7,
    },
    "high_growth_saas": {
        "revenue_base": 3e9, "growth": 0.35,
        "oi_margins": [-0.05, 0.00, 0.05, 0.10, 0.15],
        "da_pct": 0.02, "capex_pct": 0.06, "shares": 350e6,
        "market_cap": 60e9, "price": 170.0, "beta": 1.6,
    },
    "declining_cyclical": {
        "revenue_base": 20e9, "oi_margin": 0.08, "da_pct": 0.05,
        "growth": -0.03, "capex_pct": 0.04, "shares": 500e6,
        "market_cap": 8e9, "price": 16.0, "beta": 1.3,
    },
}


def seed_archetype(conn, archetype: str, symbol: str) -> None:
    """Seed company_facts + screen_results for a company archetype.

    Supported archetypes: megacap_stable, profitability_inflection,
    mature_value, high_growth_saas, declining_cyclical.
    """
    cfg = ARCHETYPES[archetype]
    rev_base = cfg["revenue_base"]
    growth = cfg["growth"]
    da_pct = cfg["da_pct"]
    capex_pct = cfg["capex_pct"]
    shares = cfg["shares"]

    # Per-year OI margins: either constant or a list
    margins = cfg.get("oi_margins")
    if margins is None:
        margins = [cfg["oi_margin"]] * 5

    for i in range(5):
        yr = 2019 + i
        pe = f"{yr}-12-31"
        rev = rev_base * ((1 + growth) ** i)
        oi = rev * margins[i]
        facts = [
            ("Revenues", "USD", rev),
            ("OperatingIncomeLoss", "USD", oi),
            ("DepreciationDepletionAndAmortization", "USD", rev * da_pct),
            ("PaymentsToAcquirePropertyPlantAndEquipment", "USD", rev * capex_pct),
            ("CommonStockSharesOutstanding", "shares", shares),
        ]
        for concept, unit, value in facts:
            conn.execute(
                text(
                    "INSERT INTO company_facts "
                    "(symbol, concept, unit, value, period_end, fy, fp, form) "
                    "VALUES (:s, :c, :u, :v, :pe, :fy, 'FY', '10-K')"
                ),
                {"s": symbol, "c": concept, "u": unit, "v": value, "pe": pe, "fy": yr},
            )

    # screen_results
    conn.execute(
        text(
            "INSERT INTO screen_results "
            "(symbol, region, market_cap, price, beta, run_ts) "
            "VALUES (:s, 'us', :mc, :p, :b, '2026-04-01')"
        ),
        {"s": symbol, "mc": cfg["market_cap"], "p": cfg["price"], "b": cfg.get("beta")},
    )

    # symbol_enrichment for beta
    if cfg.get("beta"):
        conn.execute(
            text(
                "INSERT INTO symbol_enrichment (symbol, beta) VALUES (:s, :b)"
            ),
            {"s": symbol, "b": cfg["beta"]},
        )


def seed_analysis_packet(
    conn,
    symbol: str = "AAPL",
    region: str = "us",
    user_id: str = "test-user",
    checklist_json: dict | None = None,
    run_ts: str | None = None,
    packet_id: str | None = None,
) -> None:
    """Insert an analyst_analysis_packets row (used by shared_fundamentals_analyst)."""
    if run_ts is None:
        run_ts = ts_ago(hours=1)
    if packet_id is None:
        packet_id = f"pkt-{symbol}-{run_ts}"
    if checklist_json is None:
        checklist_json = {
            "signals_merged": {"pe_ratio": 25.5, "revenue_growth": 0.12},
            "facts_availability": {"has_10k": True, "has_10q": True},
            "data_quality": {"score_0_100": 78},
            "red_flags": ["high_accruals_ratio"],
        }
    conn.execute(
        text("""
            INSERT INTO analyst_analysis_packets
                (packet_id, symbol, region, user_id, run_ts, checklist_json, thesis, risks)
            VALUES
                (:pid, :sym, :region, :uid, :ts, :cl, :thesis, :risks)
        """),
        {
            "pid": packet_id,
            "sym": symbol,
            "region": region,
            "uid": user_id,
            "ts": run_ts,
            "cl": json.dumps(checklist_json),
            "thesis": "Strong fundamentals with growth potential.",
            "risks": "Valuation premium relative to sector.",
        },
    )
