"""Phase 7.12c — add `llm_judge_scores` table for LLM-as-judge rubric caching.

Persists the Sonnet-as-judge rubric output (catalyst_specificity,
variant_perception_depth, thesis_catalyst_chain, archetype_fit, rationale)
keyed by (symbol, region, run_ts, judge_model). Composite PK provides
natural idempotence so re-running the eval doesn't double-charge the
judge model.

Zero risk — additive table only. Both SQLite and Postgres supported via
the SAVEPOINT wrapper.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    """DDL inside a SAVEPOINT — one failure doesn't abort the transaction."""
    nested = conn.begin_nested()
    try:
        conn.execute(text(sql))
        nested.commit()
    except Exception:
        nested.rollback()


def upgrade(conn) -> None:
    # Use TEXT for timestamps to stay dialect-agnostic — SQLite doesn't have
    # a native TIMESTAMPTZ and existing analyst_rankings.run_ts is TEXT in
    # the test fixtures; production Postgres stores it as TIMESTAMPTZ, so
    # TEXT comparisons are compatible in both directions.
    _safe(conn, """
        CREATE TABLE IF NOT EXISTS llm_judge_scores (
            symbol TEXT NOT NULL,
            region TEXT NOT NULL DEFAULT 'us',
            run_ts TEXT NOT NULL,
            model_version TEXT NOT NULL,
            judge_model TEXT NOT NULL,
            catalyst_specificity INTEGER,
            variant_perception_depth INTEGER,
            thesis_catalyst_chain INTEGER,
            archetype_fit INTEGER,
            rationale TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (symbol, region, run_ts, judge_model)
        )
    """)
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_ljs_run_ts ON llm_judge_scores (run_ts DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_ljs_symbol_region ON llm_judge_scores (symbol, region)")


def downgrade(conn) -> None:
    return
