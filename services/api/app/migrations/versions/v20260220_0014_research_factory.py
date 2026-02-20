from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    json_type = "TEXT" if is_sqlite else "JSONB"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS user_investment_policy (
              user_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              goals_json {json_type} NULL,
              constraints_json {json_type} NULL,
              risk_profile TEXT NULL,
              horizon_years INTEGER NULL,
              liquidity_need TEXT NULL,
              tax_profile TEXT NULL,
              ips_json {json_type} NULL,
              source TEXT NULL,
              version INTEGER NOT NULL DEFAULT 1,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr},
              PRIMARY KEY (user_id, region)
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_user_investment_policy_scope_time
            ON user_investment_policy (user_id, region, updated_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS shared_symbol_packet_runs (
              run_id TEXT PRIMARY KEY,
              region TEXT NOT NULL DEFAULT 'us',
              status TEXT NOT NULL,
              symbols_total INTEGER NOT NULL DEFAULT 0,
              symbols_written INTEGER NOT NULL DEFAULT 0,
              error TEXT NULL,
              breakdown_json {json_type} NULL,
              started_at {ts_type} NOT NULL DEFAULT {now_expr},
              completed_at {ts_type} NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_shared_symbol_packet_runs_region_time
            ON shared_symbol_packet_runs (region, started_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS shared_symbol_packets (
              packet_id TEXT PRIMARY KEY,
              symbol TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              asof_ts {ts_type} NOT NULL,
              fundamentals_json {json_type} NULL,
              valuation_json {json_type} NULL,
              industry_json {json_type} NULL,
              management_json {json_type} NULL,
              news_json {json_type} NULL,
              risk_json {json_type} NULL,
              quality_score DOUBLE PRECISION NULL,
              freshness_score DOUBLE PRECISION NULL,
              source_refs_json {json_type} NULL,
              claim_summary_json {json_type} NULL,
              version INTEGER NOT NULL DEFAULT 1,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_shared_symbol_packets_symbol_region_asof
            ON shared_symbol_packets (symbol, region, asof_ts)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_shared_symbol_packets_scope_time
            ON shared_symbol_packets (symbol, region, asof_ts DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS user_candidate_sets (
              candidate_id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              symbol TEXT NOT NULL,
              fit_score DOUBLE PRECISION NULL,
              fit_reasons_json {json_type} NULL,
              excluded_reasons_json {json_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_user_candidate_sets_run_scope_symbol
            ON user_candidate_sets (run_id, user_id, region, symbol)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_user_candidate_sets_scope_time
            ON user_candidate_sets (user_id, region, created_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS user_recommendations (
              recommendation_id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              symbol TEXT NOT NULL,
              action TEXT NOT NULL,
              confidence DOUBLE PRECISION NULL,
              position_size_pct DOUBLE PRECISION NULL,
              target_json {json_type} NULL,
              risk_json {json_type} NULL,
              thesis TEXT NULL,
              why_now TEXT NULL,
              industry_context_json {json_type} NULL,
              management_context_json {json_type} NULL,
              key_risks_json {json_type} NULL,
              falsifiers_json {json_type} NULL,
              triggers_json {json_type} NULL,
              evidence_refs_json {json_type} NULL,
              data_quality_score DOUBLE PRECISION NULL,
              freshness_score DOUBLE PRECISION NULL,
              status TEXT NOT NULL DEFAULT 'draft',
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_user_recommendations_run_scope_symbol
            ON user_recommendations (run_id, user_id, region, symbol)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_user_recommendations_scope_time
            ON user_recommendations (user_id, region, updated_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS recommendation_gate_audit (
              audit_id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              passed {bool_type} NOT NULL,
              reasons_json {json_type} NULL,
              thresholds_json {json_type} NULL,
              metrics_json {json_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_recommendation_gate_audit_run_scope
            ON recommendation_gate_audit (run_id, user_id, region)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_recommendation_gate_audit_scope_time
            ON recommendation_gate_audit (user_id, region, created_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS user_portfolio_proposals (
              proposal_id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              proposal_json {json_type} NOT NULL,
              constraints_check_json {json_type} NULL,
              risk_budget_json {json_type} NULL,
              status TEXT NOT NULL DEFAULT 'proposed',
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_user_portfolio_proposals_scope_time
            ON user_portfolio_proposals (user_id, region, updated_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS user_rebalance_plans (
              plan_id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              trigger_type TEXT NOT NULL,
              plan_json {json_type} NOT NULL,
              impact_json {json_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_user_rebalance_plans_scope_time
            ON user_rebalance_plans (user_id, region, updated_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS evaluation_runs (
              eval_id TEXT PRIMARY KEY,
              eval_type TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              status TEXT NOT NULL,
              config_json {json_type} NULL,
              summary_json {json_type} NULL,
              error TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              started_at {ts_type} NULL,
              completed_at {ts_type} NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_evaluation_runs_type_region_time
            ON evaluation_runs (eval_type, region, created_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS evaluation_metrics (
              metric_id TEXT PRIMARY KEY,
              eval_id TEXT NOT NULL,
              cohort TEXT NULL,
              symbol TEXT NULL,
              metric_name TEXT NOT NULL,
              metric_value DOUBLE PRECISION NULL,
              metric_json {json_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_evaluation_metrics_eval
            ON evaluation_metrics (eval_id, metric_name)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_evaluation_metrics_symbol
            ON evaluation_metrics (symbol, metric_name)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS claim_graph (
              claim_id TEXT PRIMARY KEY,
              packet_id TEXT NULL,
              symbol TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              domain TEXT NOT NULL,
              claim_type TEXT NULL,
              claim_text TEXT NOT NULL,
              agent_name TEXT NULL,
              confidence DOUBLE PRECISION NULL,
              claim_ts {ts_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_claim_graph_scope_time
            ON claim_graph (symbol, region, created_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS claim_evidence_links (
              link_id TEXT PRIMARY KEY,
              claim_id TEXT NOT NULL,
              source_id TEXT NOT NULL,
              source_kind TEXT NULL,
              source_url TEXT NULL,
              quote_span TEXT NULL,
              relevance_score DOUBLE PRECISION NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_claim_evidence_links_claim
            ON claim_evidence_links (claim_id)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS contradiction_log (
              contradiction_id TEXT PRIMARY KEY,
              symbol TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              claim_a_id TEXT NULL,
              claim_b_id TEXT NULL,
              resolution_status TEXT NOT NULL DEFAULT 'open',
              resolution_note TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_contradiction_log_scope_time
            ON contradiction_log (symbol, region, updated_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS source_quality_registry (
              source_id TEXT PRIMARY KEY,
              source_name TEXT NOT NULL,
              source_tier TEXT NOT NULL,
              trust_score DOUBLE PRECISION NULL,
              latency_ms_p50 DOUBLE PRECISION NULL,
              failure_rate DOUBLE PRECISION NULL,
              metadata_json {json_type} NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS research_packet_versions (
              version_id TEXT PRIMARY KEY,
              packet_id TEXT NOT NULL,
              symbol TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              packet_version INTEGER NOT NULL,
              packet_json {json_type} NOT NULL,
              source_refs_json {json_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_research_packet_versions_scope_time
            ON research_packet_versions (symbol, region, created_at DESC)
            """
        )
    )
