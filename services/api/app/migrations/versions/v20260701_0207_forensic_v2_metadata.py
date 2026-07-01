"""Add forensic v2 coverage/applicability metadata columns."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    json_type = "TEXT" if is_sqlite else "JSONB"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    num_type = "REAL" if is_sqlite else "DOUBLE PRECISION"

    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN forensic_formula_version TEXT")
    _safe(conn, f"ALTER TABLE forensic_signals ADD COLUMN beneish_coverage {json_type}")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN beneish_band TEXT")
    _safe(conn, f"ALTER TABLE forensic_signals ADD COLUMN beneish_watch {bool_type}")
    _safe(conn, f"ALTER TABLE forensic_signals ADD COLUMN piotroski_coverage {json_type}")
    _safe(conn, f"ALTER TABLE forensic_signals ADD COLUMN cash_accruals_ratio {num_type}")
    _safe(conn, f"ALTER TABLE forensic_signals ADD COLUMN altman_applicability {json_type}")
    _safe(conn, f"ALTER TABLE forensic_signals ADD COLUMN fact_provenance {json_type}")


def downgrade(conn) -> None:
    for col in (
        "fact_provenance",
        "altman_applicability",
        "cash_accruals_ratio",
        "piotroski_coverage",
        "beneish_watch",
        "beneish_band",
        "beneish_coverage",
        "forensic_formula_version",
    ):
        _safe(conn, f"ALTER TABLE forensic_signals DROP COLUMN {col}")
