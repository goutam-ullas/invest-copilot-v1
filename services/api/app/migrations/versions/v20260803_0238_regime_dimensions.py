"""Add the growth/inflation regime dimensions to the daily macro read."""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    json_type = "TEXT" if is_sqlite else "JSONB"
    columns = {
        "growth_state": "TEXT",
        "inflation_state": "TEXT",
        "regime_confidence": "DOUBLE PRECISION" if not is_sqlite else "REAL",
        "regime_dimensions": json_type,
    }

    if is_sqlite:
        existing = {str(row[1]) for row in conn.execute(text("PRAGMA table_info(macro_regime)"))}
        for name, typ in columns.items():
            if name not in existing:
                conn.execute(text(f"ALTER TABLE macro_regime ADD COLUMN {name} {typ}"))
    else:
        for name, typ in columns.items():
            conn.execute(text(f"ALTER TABLE macro_regime ADD COLUMN IF NOT EXISTS {name} {typ}"))


def downgrade(conn) -> None:
    # The project migration runner is forward-only in production. Keep this
    # function for tooling symmetry; SQLite cannot safely drop these columns
    # without rebuilding the table.
    return None
