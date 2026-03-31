# app/migrations/versions/v20260401_0068_seed_etf_constituents.py
"""Seed ETF constituent data for sector look-through analysis."""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    from app.engines.portfolio_overlap import seed_common_etf_data
    seed_common_etf_data(conn)
