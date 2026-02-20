from __future__ import annotations

from typing import Any

from sqlalchemy import text

from ...db import get_engine
from ...migrations import require_table


def ensure_doc_ingestion_control_table(default_enabled: bool) -> None:
    require_table("doc_ingestion_control")
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO doc_ingestion_control (id, enabled)
                VALUES (1, :enabled)
                ON CONFLICT (id) DO NOTHING
                """
            ),
            {"enabled": bool(default_enabled)},
        )


def get_doc_ingestion_enabled(default_enabled: bool) -> bool:
    ensure_doc_ingestion_control_table(default_enabled)
    with get_engine().connect() as conn:
        row = conn.execute(
            text("SELECT enabled FROM doc_ingestion_control WHERE id = 1")
        ).mappings().first()
    if not row:
        return bool(default_enabled)
    return bool(row.get("enabled"))


def set_doc_ingestion_enabled(enabled: bool, default_enabled: bool) -> dict[str, Any]:
    ensure_doc_ingestion_control_table(default_enabled)
    with get_engine().begin() as conn:
        row = conn.execute(
            text(
                """
                INSERT INTO doc_ingestion_control (id, enabled, updated_at)
                VALUES (1, :enabled, now())
                ON CONFLICT (id) DO UPDATE
                SET enabled = EXCLUDED.enabled,
                    updated_at = now()
                RETURNING id, enabled, updated_at
                """
            ),
            {"enabled": bool(enabled)},
        ).mappings().first()
    return dict(row or {"id": 1, "enabled": bool(enabled)})
