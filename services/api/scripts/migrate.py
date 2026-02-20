from __future__ import annotations

from pathlib import Path

from sqlalchemy import text

from app.db import get_engine

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "app" / "migrations" / "sql"


def _ensure_schema_table() -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    revision TEXT PRIMARY KEY
                )
                """
            )
        )


def _applied_versions() -> set[str]:
    _ensure_schema_table()
    with get_engine().connect() as conn:
        rows = conn.execute(text("SELECT revision FROM schema_migrations")).all()
    return {str(r[0]) for r in rows}


def apply_migrations() -> list[str]:
    MIGRATIONS_DIR.mkdir(parents=True, exist_ok=True)
    applied = _applied_versions()
    files = sorted([p for p in MIGRATIONS_DIR.glob("*.sql")])

    ran: list[str] = []
    for path in files:
        rev = path.stem
        if rev in applied:
            continue
        sql = path.read_text(encoding="utf-8")
        with get_engine().begin() as conn:
            conn.execute(text(sql))
            conn.execute(text("INSERT INTO schema_migrations (revision) VALUES (:rev)"), {"rev": rev})
        ran.append(rev)
    return ran
