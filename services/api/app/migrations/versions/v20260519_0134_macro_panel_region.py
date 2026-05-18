# app/migrations/versions/v20260519_0134_macro_panel_region.py
"""
Migration 0134: Add `region` column to macro_panel.

PR 3 of the global macro coverage buildout. The Macro Research tab
gains a region selector (US / EU / GB / JP / CN) so users can switch
panels by region. The column lets the snapshot endpoint filter on
`region` and lets the engine tag intl indicators correctly on
insert.

Existing 39 indicators (PR 1 + 2) get `region='US'` on the
migration since they were inserted under the US default. The PR 3
new intl indicators (regional inflation, labor, etc.) are tagged
with their actual region on insert via the engine's new
`region` field on MacroSeries.

Index: add (region, asof_date DESC) for the snapshot region filter.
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

    # Add the region column with US default. Both engines tolerate
    # `IF NOT EXISTS`-style guarding via the _safe wrapper.
    if is_sqlite:
        _safe(conn, "ALTER TABLE macro_panel ADD COLUMN region TEXT NOT NULL DEFAULT 'US'")
    else:
        _safe(conn, "ALTER TABLE macro_panel ADD COLUMN IF NOT EXISTS region TEXT NOT NULL DEFAULT 'US'")

    # Tag the regional series added in PR 1 with their actual region.
    # New ingestions write the correct region on insert; this UPDATE
    # backfills the already-loaded historical rows.
    _safe(conn, """
        UPDATE macro_panel SET region = 'GB'
        WHERE indicator IN ('gb_10y_monthly', 'boe_rate')
    """)
    _safe(conn, """
        UPDATE macro_panel SET region = 'EU'
        WHERE indicator IN ('de_10y_monthly', 'ecb_depo_rate', 'eu_hy_oas')
    """)
    _safe(conn, """
        UPDATE macro_panel SET region = 'JP'
        WHERE indicator IN ('jp_10y_monthly', 'boj_rate')
    """)

    # Cross-asset stays region='global' for the new commodities + FX
    # added in PR 2 (they affect all markets). Existing global signals
    # (vixcls, dtwexbgs, dcoilwtico) already live under US default —
    # we'll re-tag the new ones on insert; legacy stays US for
    # backward-compatibility.
    _safe(conn, """
        UPDATE macro_panel SET region = 'global'
        WHERE indicator IN ('dcoilbrenteu', 'usd_jpy', 'usd_cny',
                            'copper_monthly', 'iron_ore_monthly')
    """)

    _safe(conn,
        "CREATE INDEX IF NOT EXISTS idx_macro_panel_region "
        "ON macro_panel(region, asof_date DESC)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS idx_macro_panel_region")
    # SQLite can't drop columns easily; Postgres can. _safe absorbs the
    # error for SQLite + skips silently.
    _safe(conn, "ALTER TABLE macro_panel DROP COLUMN region")
