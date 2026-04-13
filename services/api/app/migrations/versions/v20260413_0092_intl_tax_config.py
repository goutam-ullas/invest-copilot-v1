# app/migrations/versions/v20260413_0092_intl_tax_config.py
"""Add multi-jurisdiction fields to tax_config: citizenship, tax_residence,
nra_status, non_domiciled. Backfill tax_residence from existing jurisdiction."""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    # Add new columns to tax_config
    _safe(conn, "ALTER TABLE tax_config ADD COLUMN citizenship TEXT DEFAULT 'US'")
    _safe(conn, "ALTER TABLE tax_config ADD COLUMN tax_residence TEXT DEFAULT 'US'")
    _safe(conn, "ALTER TABLE tax_config ADD COLUMN nra_status INTEGER DEFAULT 0")
    _safe(conn, "ALTER TABLE tax_config ADD COLUMN non_domiciled INTEGER DEFAULT 0")

    # Backfill tax_residence from existing jurisdiction column
    # jurisdiction='US' → tax_residence='US', jurisdiction='UK' → tax_residence='GB'
    _safe(conn, """
        UPDATE tax_config SET tax_residence = CASE
            WHEN jurisdiction = 'UK' THEN 'GB'
            WHEN jurisdiction IS NOT NULL THEN jurisdiction
            ELSE 'US'
        END
        WHERE tax_residence IS NULL OR tax_residence = 'US'
    """)

    # Backfill citizenship = 'US' for existing rows (safe default)
    _safe(conn, """
        UPDATE tax_config SET citizenship = 'US'
        WHERE citizenship IS NULL
    """)
