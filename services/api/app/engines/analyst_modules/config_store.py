from __future__ import annotations

from typing import Any

from sqlalchemy import text

from ...db import get_engine
from ...migrations import require_table
from ...core.user_scope import normalize_user_id


def ensure_table() -> None:
    require_table("analyst_config")
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE analyst_config ADD COLUMN IF NOT EXISTS user_id TEXT"))
        conn.execute(
            text("UPDATE analyst_config SET user_id = :user_id WHERE user_id IS NULL OR user_id = ''"),
            {"user_id": normalize_user_id(None)},
        )


def get_row(user_id: str | None = None) -> dict[str, Any] | None:
    uid = normalize_user_id(user_id)
    engine = get_engine()
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT *
                FROM analyst_config
                WHERE user_id = :user_id
                ORDER BY updated_at DESC NULLS LAST, id DESC
                LIMIT 1
                """
            ),
            {"user_id": uid},
        ).mappings().first()
        if not row:
            row = conn.execute(text("SELECT * FROM analyst_config WHERE id=1")).mappings().first()
    return dict(row) if row else None


def insert_default(values: dict[str, Any], user_id: str | None = None) -> None:
    uid = normalize_user_id(user_id)
    engine = get_engine()
    with engine.begin() as conn:
        existing = conn.execute(
            text("SELECT id FROM analyst_config WHERE user_id = :user_id ORDER BY id DESC LIMIT 1"),
            {"user_id": uid},
        ).mappings().first()
        if existing:
            return
        next_id = conn.execute(text("SELECT COALESCE(MAX(id), 0) + 1 AS id FROM analyst_config")).mappings().first()
        payload = dict(values)
        payload["id"] = int((next_id or {}).get("id") or 1)
        payload["user_id"] = uid
        conn.execute(
            text(
                """
                INSERT INTO analyst_config (
                  id, user_id, min_evidence_docs, evidence_max_docs, evidence_excerpt_chars,
                  facts_enabled, facts_max_periods, facts_min_points,
                  facts_target_unit, facts_require_unit, llm_disabled, updated_at
                ) VALUES (
                  :id, :user_id, :min_evidence_docs, :evidence_max_docs, :evidence_excerpt_chars,
                  :facts_enabled, :facts_max_periods, :facts_min_points,
                  :facts_target_unit, :facts_require_unit, :llm_disabled, now()
                )
                """
            ),
            payload,
        )


def upsert(values: dict[str, Any], user_id: str | None = None) -> dict[str, Any]:
    uid = normalize_user_id(user_id)
    engine = get_engine()
    with engine.begin() as conn:
        existing = conn.execute(
            text("SELECT id FROM analyst_config WHERE user_id = :user_id ORDER BY updated_at DESC NULLS LAST, id DESC LIMIT 1"),
            {"user_id": uid},
        ).mappings().first()
        payload = dict(values)
        payload["user_id"] = uid
        if existing:
            payload["id"] = int(existing["id"])
            conn.execute(
                text(
                    """
                    UPDATE analyst_config
                    SET min_evidence_docs = :min_evidence_docs,
                        evidence_max_docs = :evidence_max_docs,
                        evidence_excerpt_chars = :evidence_excerpt_chars,
                        facts_enabled = :facts_enabled,
                        facts_max_periods = :facts_max_periods,
                        facts_min_points = :facts_min_points,
                        facts_target_unit = :facts_target_unit,
                        facts_require_unit = :facts_require_unit,
                        llm_disabled = :llm_disabled,
                        user_id = :user_id,
                        updated_at = now()
                    WHERE id = :id
                    """
                ),
                payload,
            )
        else:
            next_id = conn.execute(text("SELECT COALESCE(MAX(id), 0) + 1 AS id FROM analyst_config")).mappings().first()
            payload["id"] = int((next_id or {}).get("id") or 1)
            conn.execute(
                text(
                    """
                    INSERT INTO analyst_config (
                      id, user_id, min_evidence_docs, evidence_max_docs, evidence_excerpt_chars,
                      facts_enabled, facts_max_periods, facts_min_points,
                      facts_target_unit, facts_require_unit, llm_disabled, updated_at
                    ) VALUES (
                      :id, :user_id, :min_evidence_docs, :evidence_max_docs, :evidence_excerpt_chars,
                      :facts_enabled, :facts_max_periods, :facts_min_points,
                      :facts_target_unit, :facts_require_unit, :llm_disabled, now()
                    )
                    """
                ),
                payload,
            )
    return payload
