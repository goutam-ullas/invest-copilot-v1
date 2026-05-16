# app/migrations/versions/v20260516_0131_forensic_altman_z.py
"""
Migration 0131: Add altman_z column to forensic_signals.

The ForensicsGrid component on the Quality tab had been rendering "—"
for the Altman Z bankruptcy-distance card on every symbol because the
column didn't exist anywhere in the backend. This migration adds the
column; the engine (`forensic_signals.py`) is updated in the same
shipment to compute the value from XBRL balance-sheet data.

Altman Z formula (classic 1968 manufacturing variant):
    Z = 1.2(WC/TA) + 1.4(RE/TA) + 3.3(EBIT/TA) + 0.6(MVE/TL) + 1.0(Sales/TA)

  WC  = Working capital = Current assets − Current liabilities
  TA  = Total assets
  RE  = Retained earnings
  EBIT = Operating income (proxy)
  MVE = Market value of equity (market cap, from price_snapshot)
  TL  = Total liabilities
  Sales = Revenue

Bands:
  Z > 2.99 → safe
  1.81 ≤ Z ≤ 2.99 → grey zone
  Z < 1.81 → distress

Idempotent: ADD COLUMN IF NOT EXISTS / try/except wrapper.
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    num_type = "REAL" if is_sqlite else "DOUBLE PRECISION"
    _safe(conn, f"ALTER TABLE forensic_signals ADD COLUMN altman_z {num_type}")


def downgrade(conn) -> None:
    _safe(conn, "ALTER TABLE forensic_signals DROP COLUMN altman_z")
