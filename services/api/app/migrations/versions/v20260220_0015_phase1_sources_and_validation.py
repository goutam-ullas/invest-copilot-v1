from __future__ import annotations

from sqlalchemy import text


def _add_postgres_tenant_constraints(conn) -> None:
    table_targets = [
        "user_investment_policy",
        "user_candidate_sets",
        "user_recommendations",
        "user_portfolio_proposals",
        "user_rebalance_plans",
        "recommendation_gate_audit",
    ]
    existing_tables = {
        str(r[0])
        for r in conn.execute(
            text(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema='public'
                """
            )
        ).all()
    }
    existing_constraints = {
        str(r[0])
        for r in conn.execute(
            text(
                """
                SELECT conname
                FROM pg_constraint
                """
            )
        ).all()
    }

    for table in table_targets:
        if table not in existing_tables:
            continue
        user_ck = f"ck_{table}_user_id_nonempty"
        region_ck = f"ck_{table}_region_scope"
        if user_ck not in existing_constraints:
            conn.execute(
                text(
                    f"""
                    ALTER TABLE {table}
                    ADD CONSTRAINT {user_ck}
                    CHECK (length(btrim(user_id)) > 0) NOT VALID
                    """
                )
            )
        if region_ck not in existing_constraints:
            conn.execute(
                text(
                    f"""
                    ALTER TABLE {table}
                    ADD CONSTRAINT {region_ck}
                    CHECK (lower(region) IN ('us', 'india')) NOT VALID
                    """
                )
            )


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    json_type = "TEXT" if is_sqlite else "JSONB"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    bool_false = "0" if is_sqlite else "FALSE"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS external_source_snapshots (
              snapshot_id TEXT PRIMARY KEY,
              source_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              asof_ts {ts_type} NOT NULL,
              status TEXT NOT NULL DEFAULT 'ok',
              record_count INTEGER NOT NULL DEFAULT 0,
              freshness_score DOUBLE PRECISION NULL,
              payload_json {json_type} NULL,
              source_refs_json {json_type} NULL,
              error TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_external_source_snapshots_source_region_asof
            ON external_source_snapshots (source_id, region, asof_ts)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_external_source_snapshots_scope_time
            ON external_source_snapshots (source_id, region, updated_at DESC)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_external_source_snapshots_region_time
            ON external_source_snapshots (region, updated_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS production_validation_runs (
              validation_run_id TEXT PRIMARY KEY,
              region TEXT NOT NULL DEFAULT 'us',
              run_scope TEXT NOT NULL DEFAULT 'ops',
              status TEXT NOT NULL,
              strict_mode {bool_type} NOT NULL DEFAULT {bool_false},
              summary_json {json_type} NULL,
              blockers_json {json_type} NULL,
              warnings_json {json_type} NULL,
              error TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              completed_at {ts_type} NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_production_validation_runs_region_time
            ON production_validation_runs (region, created_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS production_validation_findings (
              finding_id TEXT PRIMARY KEY,
              validation_run_id TEXT NOT NULL,
              check_name TEXT NOT NULL,
              severity TEXT NOT NULL,
              passed {bool_type} NOT NULL DEFAULT {bool_false},
              details_json {json_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_production_validation_findings_run
            ON production_validation_findings (validation_run_id, severity)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_production_validation_findings_name_time
            ON production_validation_findings (check_name, created_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS tenant_hardening_audit (
              audit_id TEXT PRIMARY KEY,
              validation_run_id TEXT NULL,
              check_name TEXT NOT NULL,
              table_name TEXT NULL,
              passed {bool_type} NOT NULL DEFAULT {bool_false},
              details_json {json_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_tenant_hardening_audit_run
            ON tenant_hardening_audit (validation_run_id, created_at DESC)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_tenant_hardening_audit_table
            ON tenant_hardening_audit (table_name, created_at DESC)
            """
        )
    )

    if not is_sqlite:
        _add_postgres_tenant_constraints(conn)
