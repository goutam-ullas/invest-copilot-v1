"""Allocation-batch columns on examined_conviction (Macro Desk Track B).

Track B captures a TOP-DOWN "deploy new capital" allocation as a single
authoring act spread across N symbols: one allocation plan -> N
examined_conviction rows that share an `allocation_batch_id` and each carry
the symbol's `allocation_pct` of that plan. Both columns are additive +
nullable so every existing single-symbol row is untouched (NULL on both). The
N rows are recorded with stance_action='add' / trigger_provenance='pull' so
they satisfy the shared ACC examined-gate and count toward ACC.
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
    # allocation_batch_id links the N rows of one deploy-new-capital plan;
    # allocation_pct is this symbol's % of that plan. Both NULL for the
    # existing single-symbol "confident hold, because ->" rows.
    _safe(conn, "ALTER TABLE examined_conviction ADD COLUMN allocation_batch_id TEXT")
    _safe(conn, "ALTER TABLE examined_conviction ADD COLUMN allocation_pct REAL")
    _safe(conn, (
        "CREATE INDEX IF NOT EXISTS ix_ec_alloc_batch "
        "ON examined_conviction(allocation_batch_id)"
    ))


def downgrade(conn) -> None:
    return  # additive; not reversed (house style)
