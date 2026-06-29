"""deploy_reviews — Deploy Verification Agent verdict (Part B3).

2026-06-29 — Holistic-agentic build. Deployment (`run_research_plan`) produced an
allocation with NO "what could go wrong with this plan" check. The Deploy
Verification Agent adversarially stress-tests a proposed allocation BEFORE the
user captures conviction (apply-plan what-if → stress → adversarial → finalize),
and persists the verdict here so it becomes part of the authored decision's
evidence record. Optionally linked to an examined_conviction allocation batch.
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
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS deploy_reviews (
                id                   {pk},
                user_id              TEXT NOT NULL,
                run_ts               {ts_type} DEFAULT {now_expr},
                allocation_batch_id  TEXT,
                verdict              TEXT,
                sizing_critique      TEXT,
                worst_case_drawdown  TEXT,
                regime_fit           TEXT,
                plan_summary_json    {json_type},
                risks_json           {json_type},
                checklist_json       {json_type},
                model_version        TEXT NOT NULL DEFAULT 'deploy_verify:v1',
                created_at           {ts_type} DEFAULT {now_expr}
            )
            """
        )
    )

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_deploy_reviews_user "
        "ON deploy_reviews(user_id, run_ts DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_deploy_reviews_batch "
        "ON deploy_reviews(allocation_batch_id)",
    )
