from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"

    def _safe(sql: str) -> None:
        try:
            with conn.begin_nested():
                conn.execute(text(sql))
        except Exception:
            pass

    bool_default = "INTEGER DEFAULT 1" if is_sqlite else "BOOLEAN DEFAULT TRUE"
    _safe(f"ALTER TABLE tax_config ADD COLUMN tax_aware_enabled {bool_default}")
