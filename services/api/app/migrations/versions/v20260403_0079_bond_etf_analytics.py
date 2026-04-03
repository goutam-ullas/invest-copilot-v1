# app/migrations/versions/v20260403_0079_bond_etf_analytics.py
"""Add bond-specific columns to etf_analysis/etf_reference + treasury yield curve table."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    date_type = "TEXT" if is_sqlite else "DATE"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    # ── Bond-specific columns on etf_analysis ──
    _safe(conn, "ALTER TABLE etf_analysis ADD COLUMN effective_duration REAL")
    _safe(conn, "ALTER TABLE etf_analysis ADD COLUMN avg_maturity_years REAL")
    _safe(conn, "ALTER TABLE etf_analysis ADD COLUMN yield_to_maturity REAL")
    _safe(conn, "ALTER TABLE etf_analysis ADD COLUMN avg_coupon REAL")
    _safe(conn, "ALTER TABLE etf_analysis ADD COLUMN credit_quality TEXT")
    _safe(conn, f"ALTER TABLE etf_analysis ADD COLUMN credit_quality_json {json_type}")
    _safe(conn, f"ALTER TABLE etf_analysis ADD COLUMN maturity_profile_json {json_type}")
    _safe(conn, "ALTER TABLE etf_analysis ADD COLUMN bond_sub_type TEXT")

    # ── Bond-specific columns on etf_reference ──
    _safe(conn, "ALTER TABLE etf_reference ADD COLUMN duration REAL")
    _safe(conn, "ALTER TABLE etf_reference ADD COLUMN avg_maturity REAL")
    _safe(conn, "ALTER TABLE etf_reference ADD COLUMN credit_quality TEXT")
    _safe(conn, "ALTER TABLE etf_reference ADD COLUMN bond_sub_type TEXT")

    # ── Treasury yield curve table ──
    if is_sqlite:
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS treasury_yield_curve (
                date        TEXT NOT NULL,
                tenor       TEXT NOT NULL,
                yield_pct   REAL NOT NULL,
                created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (date, tenor)
            )
        """))
    else:
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS treasury_yield_curve (
                date        DATE NOT NULL,
                tenor       TEXT NOT NULL,
                yield_pct   REAL NOT NULL,
                created_at  TIMESTAMPTZ DEFAULT now(),
                PRIMARY KEY (date, tenor)
            )
        """))

    # ── Seed bond ETF metrics (static, updated quarterly) ──
    # These are approximate as of Q1 2026
    _BOND_SEEDS = [
        # (symbol, duration, avg_maturity, credit_quality, bond_sub_type)
        ("BND", 6.1, 8.5, "AA", "aggregate"),
        ("AGG", 6.2, 8.4, "AA", "aggregate"),
        ("BNDX", 7.5, 9.8, "A", "international"),
        ("TLT", 16.8, 25.2, "AAA", "treasury"),
        ("IEF", 7.4, 8.5, "AAA", "treasury"),
        ("SHY", 1.9, 2.0, "AAA", "treasury"),
        ("TIP", 6.5, 7.8, "AAA", "tips"),
        ("LQD", 8.3, 12.5, "A", "corporate_ig"),
        ("HYG", 3.8, 5.2, "BB", "corporate_hy"),
        ("JNK", 3.6, 5.0, "BB", "corporate_hy"),
        ("MUB", 5.8, 12.0, "AA", "municipal"),
        ("VCIT", 5.6, 7.5, "A", "corporate_ig"),
        ("VCSH", 2.6, 3.0, "A", "corporate_ig"),
        ("VGIT", 5.0, 5.7, "AAA", "treasury"),
        ("VGSH", 2.0, 2.1, "AAA", "treasury"),
        ("VGLT", 14.8, 23.5, "AAA", "treasury"),
        ("SCHZ", 6.0, 8.2, "AA", "aggregate"),
        ("SCHO", 1.9, 2.0, "AAA", "treasury"),
        ("SCHR", 4.9, 5.5, "AAA", "treasury"),
        ("BSV", 2.6, 2.9, "AA", "aggregate"),
        ("BIV", 5.8, 7.1, "AA", "aggregate"),
        ("BLV", 13.9, 22.0, "A", "aggregate"),
        ("GOVT", 6.0, 7.5, "AAA", "treasury"),
        ("MBB", 5.3, 6.5, "AAA", "mbs"),
        ("VMBS", 5.2, 6.4, "AAA", "mbs"),
        ("FLOT", 0.1, 0.3, "A", "corporate_ig"),
        ("SHV", 0.3, 0.4, "AAA", "treasury"),
        ("IGSB", 2.5, 2.9, "A", "corporate_ig"),
        ("IGIB", 5.4, 7.0, "A", "corporate_ig"),
        ("USIG", 6.5, 9.0, "A", "corporate_ig"),
        ("TOTL", 5.5, 7.0, "AA", "aggregate"),
        ("BOND", 5.8, 7.3, "AA", "aggregate"),
        ("FBND", 5.6, 7.1, "AA", "aggregate"),
        ("JPST", 0.4, 0.5, "AA", "corporate_ig"),
        ("MINT", 0.2, 0.3, "AA", "corporate_ig"),
        ("NEAR", 0.5, 0.6, "AA", "corporate_ig"),
        ("GSY", 0.4, 0.5, "AA", "corporate_ig"),
        ("EMB", 7.0, 12.0, "BB", "international"),
        ("VWOB", 7.2, 12.5, "BB", "international"),
        ("SGOV", 0.1, 0.2, "AAA", "treasury"),
    ]

    for sym, dur, mat, cq, bst in _BOND_SEEDS:
        _safe(conn, f"""
            UPDATE etf_reference
            SET duration = {dur}, avg_maturity = {mat},
                credit_quality = '{cq}', bond_sub_type = '{bst}'
            WHERE symbol = '{sym}'
        """)
