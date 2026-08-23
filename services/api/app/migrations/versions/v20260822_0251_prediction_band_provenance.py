# app/migrations/versions/v20260822_0251_prediction_band_provenance.py
"""Record WHICH band scored each prediction.

A NEUTRAL hit rate is meaningless without the band that produced it, and rows
scored under different bands are not comparable. The fixed +/-5% band is being
replaced by one scaled to each name's excess-return volatility and the claim's
horizon; the existing 1,659 scored rows were scored under the old one and must
not be silently mixed with rows scored under the new one.

So every scored row records its band. Existing rows are backfilled to
`fixed:v0` — which is true of them — rather than left NULL, so "unknown band" and
"the old band" stay distinguishable.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE analyst_predictions ADD COLUMN band_id TEXT")
    _safe(conn, "ALTER TABLE analyst_predictions ADD COLUMN neutral_band REAL")
    # Every row that exists today was scored under the fixed band. Stating that
    # is more useful than NULL: it separates "scored under the old rule" from
    # "never scored", which a NULL would conflate.
    _safe(conn, "UPDATE analyst_predictions SET band_id = 'fixed:v0' "
                "WHERE band_id IS NULL AND excess_return_3m IS NOT NULL")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_analyst_predictions_band "
                "ON analyst_predictions(band_id)")
