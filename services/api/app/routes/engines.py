from __future__ import annotations
# app/routes/engines.py
import os
import json
import time

from fastapi import APIRouter, BackgroundTasks, HTTPException, Depends, Header, Query, Body, UploadFile, File
from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from typing import Optional, Any, Literal
from datetime import datetime, timezone, timedelta
from functools import lru_cache

from ..core.auth import require_api_key
from ..core.config import settings
from ..core.rate_limit import rate_limit
from ..core.ops_control import DEFAULT_OPS_CONFIG, get_ops_control_config, set_ops_control_config
from ..core.user_scope import get_authenticated_user_id, get_request_user_id, normalize_user_id, require_plan
from ..llm.registry import list_llm_configs, set_llm_config
from ..security.api_key_auth import require_pro_via_key_or_jwt, require_tools_access
from ..db import get_engine
from ..utils.serialize import serialize_row
from ..data import market_data
from ..engines.expectations import read_pref

from ..engines.screener import (
    discovery_task,
    run_hybrid_screener_configurable,
    set_active_config_db,
    get_active_config_db,
)

from ..engines.docloader import (
    run_doc_loader_latest,
    run_doc_loader_bulk_facts_baseline,
    get_docloader_latest_meta,
    get_docloader_bulk_facts_latest_meta,
    get_doc_coverage_top_screener,
    backfill_doc_embeddings,
    get_doc_ingestion_enabled,
    set_doc_ingestion_enabled,
)
from ..engines.backfill import (
    capture_ops_baseline,
    get_latest_ops_baseline,
    compute_doc_ingestion_status,
    run_doc_object_store_backfill,
    get_doc_object_store_backfill_latest_meta,
    run_analysis_packets_backfill,
    run_shared_symbol_packets_history_backfill,
    get_packets_backfill_latest_meta,
    run_market_price_sync,
    get_market_price_sync_latest_meta,
    run_targeted_symbol_price_backfill,
)

from ..workers.durable_jobs import queue

from ..engines.analyst import (
    run_analyst_latest,
    get_latest_rankings,
    get_latest_meta as get_analyst_latest_meta,
    get_research as get_analyst_research,
    get_ideas_today,
    get_latest_changes as get_analyst_changes,
    DISCLOSURE_TEXT,
    get_analyst_config_db,
    set_analyst_config_db,
)
from ..integrations.openai_llm import call_openai_json, LLMError
from ..engines.analyst_deep_dive import (
    run_analyst_deep_dive,
    get_latest_deep_insight,
    list_latest_deep_insights,
)
from ..engines.shared_analyst_agents import (
    run_shared_analyst_refresh,
    run_shared_deep_dive_tool,
    run_shared_quality_eval_tool,
)
from ..engines.industry_analyst import (
    run_industry_analyst_latest,
    get_latest_industry_analyst_meta,
    list_latest_industry_insights,
)
from ..engines.shared_data_agent import run_shared_data_refresh
from ..engines.quality_eval import (
    run_quality_eval,
    get_latest_quality_eval,
)
from ..engines.analyst_agent import (
    append_agent_message,
    create_agent_session,
    generate_agent_artifact,
    get_agent_artifact,
    get_agent_session,
    list_agent_artifacts,
    run_agent_artifact,
)
from ..engines.analyst_modules import profile_store as analyst_profile_store
from ..engines.shared_research_orchestrator import (
    run_shared_research_refresh,
    get_latest_shared_research_meta,
)
from ..engines.user_strategy_agent import (
    plan_user_strategy,
    get_user_strategy,
)
from ..engines.user_analyst_orchestrator import (
    run_user_analyst,
    run_user_recommendations_history_backfill,
    get_latest_user_analyst_meta,
    get_latest_user_recommendations,
    get_latest_user_candidates,
)
from ..engines.recommendation_gate import (
    run_recommendation_gate,
    get_latest_gate_audit,
)
from ..engines.user_feedback import (
    record_user_recommendation_feedback,
    list_user_recommendation_feedback,
)
from ..engines.portfolio_constructor import (
    construct_portfolio,
    get_latest_portfolio_proposal,
)
from ..engines.rebalance_worker import (
    plan_rebalance,
    get_latest_rebalance_plan,
)
from ..engines.eval_recommendation import (
    run_recommendation_eval,
    get_latest_recommendation_eval,
)
from ..engines.eval_calibration import (
    run_calibration_eval,
    get_latest_calibration_eval,
)
from ..engines.eval_outcomes_pit import (
    get_latest_outcomes_pit_run,
    run_outcomes_pit_materialization,
)
from ..engines.source_registry import (
    get_external_data_sources_report,
    sync_source_quality_registry,
)
from ..engines.phase1_sources import (
    run_phase1_sources_refresh,
    list_latest_phase1_snapshots,
)
from ..engines.production_validation import (
    run_production_validation,
    get_latest_production_validation,
)


@lru_cache(maxsize=1024)
def _table_has_column(table: str, column: str) -> bool:
    engine = get_engine()
    with engine.connect() as conn:
        if engine.dialect.name == "sqlite":
            try:
                rows = conn.execute(text(f"PRAGMA table_info({table})")).mappings().all()
            except Exception:
                return False
            return any(str(r.get("name") or "").lower() == column.lower() for r in rows)
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema='public'
                  AND table_name=:t
                  AND column_name=:c
                LIMIT 1
                """
            ),
            {"t": table, "c": column},
        ).first()
    return bool(row)


@lru_cache(maxsize=512)
def _table_exists(table: str) -> bool:
    engine = get_engine()
    with engine.connect() as conn:
        if engine.dialect.name == "sqlite":
            try:
                row = conn.execute(
                    text(
                        """
                        SELECT 1
                        FROM sqlite_master
                        WHERE type='table' AND name=:t
                        LIMIT 1
                        """
                    ),
                    {"t": table},
                ).first()
            except Exception:
                return False
            return bool(row)
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema='public'
                  AND table_name=:t
                LIMIT 1
                """
            ),
            {"t": table},
        ).first()
    return bool(row)


def _discovery_region_filter_sql(region: str | None) -> str:
    has_country = _table_has_column("screen_universe", "country")
    r = (region or "us").strip().lower()
    if r == "india":
        if has_country:
            return "AND (UPPER(COALESCE(country, '')) = 'INDIA' OR UPPER(symbol) LIKE '%.NS')"
        return "AND UPPER(symbol) LIKE '%.NS'"
    if has_country:
        return (
            "AND (UPPER(COALESCE(country, '')) = 'UNITED STATES' "
            "OR ((country IS NULL OR country = '') AND UPPER(symbol) NOT LIKE '%.NS'))"
        )
    return "AND UPPER(symbol) NOT LIKE '%.NS'"


def _latest_discovery_meta(region: str | None = None) -> dict[str, Any]:
    has_run_ts = _table_has_column("screen_universe", "run_ts")
    if not has_run_ts:
        return {"run_ts": None, "status": "missing", "symbols": 0, "region": region or "us"}

    region_filter = _discovery_region_filter_sql(region)
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                f"""
                SELECT MAX(run_ts) AS run_ts
                FROM screen_universe
                WHERE symbol IS NOT NULL AND symbol <> ''
                {region_filter}
                """
            )
        ).mappings().first()

        run_ts = row.get("run_ts") if row else None
        if not run_ts:
            return {"run_ts": None, "status": "missing", "symbols": 0, "region": region or "us"}

        c_row = conn.execute(
            text(
                f"""
                SELECT COUNT(DISTINCT symbol) AS symbols
                FROM screen_universe
                WHERE run_ts = :rt
                  AND symbol IS NOT NULL AND symbol <> ''
                  {region_filter}
                """
            ),
            {"rt": run_ts},
        ).mappings().first()

    symbols = int((c_row or {}).get("symbols") or 0)
    return {"run_ts": run_ts, "status": "complete", "symbols": symbols, "region": region or "us"}


def _latest_screener_meta_fast(region: str | None, user_id: str) -> dict[str, Any]:
    sql_with_scope = (
        "SELECT run_ts, status, rows_written, error, started_at, completed_at, "
        "universe_run_ts, data_cutoff, top_symbol, top_score, symbols_total, symbols_processed "
        "FROM screener_runs "
        "WHERE region = :region AND user_id = :user_id "
        "ORDER BY run_ts DESC "
        "LIMIT 1"
    )
    sql_fallback = (
        "SELECT run_ts, status, rows_written, error, started_at, completed_at, "
        "universe_run_ts, data_cutoff, top_symbol, top_score, symbols_total, symbols_processed "
        "FROM screener_runs "
        "ORDER BY run_ts DESC "
        "LIMIT 1"
    )
    with get_engine().connect() as conn:
        try:
            row = conn.execute(
                text(sql_with_scope),
                {
                    "region": (region or "us").strip().lower() or "us",
                    "user_id": normalize_user_id(user_id),
                },
            ).mappings().first()
        except Exception:
            row = None
        if not row:
            try:
                row = conn.execute(text(sql_fallback)).mappings().first()
            except Exception:
                row = None
    return dict(row) if row else {}


def _latest_docloader_meta_fast() -> dict[str, Any]:
    with get_engine().connect() as conn:
        try:
            row = conn.execute(
                text(
                    """
                    SELECT run_ts, status, error, created_at, symbols_processed, inserted_total, target_run_ts, breakdown_json
                    FROM docloader_runs
                    ORDER BY run_ts DESC
                    LIMIT 1
                    """
                )
            ).mappings().first()
        except Exception:
            row = None
    if not row:
        return {}
    out = dict(row)
    breakdown = _json_obj(out.get("breakdown_json"), {})
    if isinstance(breakdown, dict):
        out["coverage_docs"] = _json_obj(breakdown.get("coverage_docs"), {})
        out["coverage_facts"] = _json_obj(breakdown.get("coverage_facts"), {})
        out["tunables"] = _json_obj(breakdown.get("tunables"), {})
    out.pop("breakdown_json", None)
    return out


router = APIRouter(prefix="/engines", tags=["engines"])


def _universe_table_for_region(region: str | None) -> str:
    r = (region or "us").strip().lower()
    if r == "india":
        return settings.UNIVERSE_INDIA_TABLE
    return settings.UNIVERSE_US_TABLE


def _ops_user_id() -> str:
    # Ops panel controls shared/service scope only (API key protected).
    return normalize_user_id(settings.DEFAULT_USER_ID)


def _latest_running_run_for(job_name: str) -> dict[str, Any] | None:
    # Reconcile stale/orphaned durable runs before admission checks so
    # rolling deploys don't permanently block new ops jobs.
    try:
        queue.list_recent(limit=1)
    except Exception:
        pass
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT run_id, job_name, status, started_at, updated_at, payload_json, last_error
                FROM engine_run_state
                WHERE job_name = :job_name
                  AND status = 'running'
                ORDER BY COALESCE(started_at, updated_at) DESC
                LIMIT 1
                """
            ),
            {"job_name": job_name},
        ).mappings().first()
    return dict(row) if row else None


def _latest_running_screener_run(*, region: str | None, user_id: str | None) -> dict[str, Any] | None:
    has_region = _table_has_column("screener_runs", "region")
    has_user = _table_has_column("screener_runs", "user_id")
    where = ["status = 'running'"]
    params: dict[str, Any] = {}
    if has_region and region:
        where.append("region = :region")
        params["region"] = (region or "us").strip().lower()
    if has_user and user_id:
        where.append("user_id = :user_id")
        params["user_id"] = normalize_user_id(user_id)

    sql = (
        "SELECT run_ts, status, error, started_at, completed_at, rows_written, top_symbol"
        " FROM screener_runs"
        f" WHERE {' AND '.join(where)}"
        " ORDER BY started_at DESC NULLS LAST, run_ts DESC"
        " LIMIT 1"
    )
    try:
        with get_engine().connect() as conn:
            row = conn.execute(text(sql), params).mappings().first()
    except Exception:
        return None
    return dict(row) if row else None


def _parse_ts(ts: Any) -> datetime | None:
    if not ts:
        return None
    if isinstance(ts, datetime):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _derive_stage_status(meta: Any, *, stale_after_minutes: int) -> str:
    if not isinstance(meta, dict):
        return "missing"
    raw = str(meta.get("status") or "").strip().lower()
    run_ts = _parse_ts(meta.get("run_ts"))
    started_at = _parse_ts(meta.get("started_at")) or run_ts
    completed_at = _parse_ts(meta.get("completed_at"))

    if raw in {"failed", "error"}:
        return "failed"
    if raw in {"running", "started", "in_progress"}:
        if started_at:
            age_min = (datetime.now(timezone.utc) - started_at).total_seconds() / 60.0
            if age_min > float(stale_after_minutes):
                return "stalled"
        return "running"
    if raw in {"complete", "completed", "success", "succeeded", "ready", "ok"}:
        return "complete"
    if completed_at:
        return "complete"
    if run_ts:
        return "complete"
    return "missing"


def _derive_stage_status_from_run_row(run_row: Any, *, stale_after_minutes: int) -> str:
    if not isinstance(run_row, dict):
        return "missing"

    raw = str(run_row.get("status") or "").strip().lower()
    started_at = _parse_ts(run_row.get("started_at")) or _parse_ts(run_row.get("updated_at")) or _parse_ts(run_row.get("created_at"))

    if raw == "error":
        return "failed"
    if raw == "success":
        return "complete"
    if raw in {"running", "queued"}:
        if raw == "running" and started_at:
            age_min = (datetime.now(timezone.utc) - started_at).total_seconds() / 60.0
            if age_min > float(stale_after_minutes):
                return "stalled"
        return "running"
    return "missing"


# -------------------------
# Request models
# -------------------------
class RunReq(BaseModel):
    top_n: int | None = None
    process_limit: int | None = None


class AnalystRunIdeasReq(BaseModel):
    top_n: int | None = None
    process_limit: int | None = None
    ideas_limit: int | None = 10


class AnalystPipelineReq(BaseModel):
    top_n: int | None = None
    process_limit: int | None = None
    ideas_limit: int | None = 10
    doc_limit: int | None = None
    deep_dive_top_n: int | None = None
    target_run_ts: str | None = None


class AnalystDeepDiveReq(BaseModel):
    symbols: list[str] | None = None
    top_n: int | None = None
    run_ref: str | None = None
    changed_only: bool | None = None
    max_symbols: int | None = None
    runtime_budget_seconds: int | None = None


class AnalystQualityEvalReq(BaseModel):
    sample_size: int | None = 25
    data_ready_only: bool = True


class AnalystAgentSessionReq(BaseModel):
    objective: str = Field(..., min_length=3, max_length=3000)
    strategy_note: str | None = Field(default=None, max_length=3000)
    risk_profile: str | None = Field(default=None, max_length=300)
    region: str | None = Field(default="us")


class AnalystAgentMessageReq(BaseModel):
    message: str = Field(..., min_length=1, max_length=5000)


class AnalystAgentArtifactReq(BaseModel):
    force_new_version: bool = False
    use_llm: bool = True


class AnalystAgentRunReq(BaseModel):
    artifact_id: str | None = None
    region: str | None = None


class DocLoaderRunReq(BaseModel):
    limit: int | None = None
    target_run_ts: str | None = None
    # Keep "as_is" as a backwards-compatible alias.
    mode: Literal["all", "missing_only", "as_is"] = "all"


class DocLoaderBulkFactsReq(BaseModel):
    limit_symbols: int | None = None
    target_run_ts: str | None = None


class DocLoaderBackfillReq(BaseModel):
    batch: int | None = None
    target_run_ts: str | None = None


class OpsBaselineCaptureReq(BaseModel):
    region: str | None = "us"
    notes: str | None = None
    top_n: int | None = None
    sample_missing: int = 25


class DocObjectStoreBackfillReq(BaseModel):
    limit: int | None = None
    batch_size: int = 200
    trim_db_content: bool | None = None


class AnalystPacketsBackfillReq(BaseModel):
    limit: int | None = None
    batch_size: int = 500
    filter_user_id: str | None = None
    filter_region: str | None = None


class SharedPacketsHistoryBackfillReq(BaseModel):
    limit: int | None = None
    batch_size: int = 500
    filter_region: str | None = None
    start_run_ts: str | None = None
    end_run_ts: str | None = None
    include_user_recommendations: bool = True


class MarketDataSyncReq(BaseModel):
    limit_symbols: int | None = None
    batch_size: int = 100
    lookback_days: int = 400
    force_refresh: bool = False


class SymbolPriceBackfillReq(BaseModel):
    user_ids: list[str] | None = None
    symbols: list[str] | None = None
    lookback_days: int = 400
    force_refresh: bool = True


class SharedDataRefreshReq(BaseModel):
    discovery: bool = True
    docloader_bulk_facts: bool = False
    docloader: bool = True
    market_data_sync: bool = False
    doc_limit: int | None = None
    target_run_ts: str | None = None
    doc_mode: str | None = "missing_only"
    bulk_limit_symbols: int | None = None
    market_limit_symbols: int | None = None
    market_batch_size: int = 100
    market_lookback_days: int = 400
    market_force_refresh: bool = False


class SharedAnalystRefreshReq(BaseModel):
    top_n: int | None = None
    process_limit: int | None = None
    ideas_limit: int | None = 10
    valuation_methodology: str | None = None
    run_industry_step: bool = True
    industry_top_n: int | None = None
    industry_min_symbols: int = 3
    run_quality_eval_step: bool = False
    quality_eval_sample_size: int | None = 25
    quality_eval_data_ready_only: bool = True


class IndustryAnalystReq(BaseModel):
    top_n: int | None = 500
    min_symbols_per_industry: int = 3


class DocIngestionToggleReq(BaseModel):
    enabled: bool


class SharedResearchRefreshReq(BaseModel):
    top_n: int = 250
    symbols: list[str] | None = None


class UserStrategyPlanReq(BaseModel):
    goals_text: str | None = None
    goals_json: dict[str, Any] | None = None
    constraints_json: dict[str, Any] | None = None
    risk_profile: str | None = None
    horizon_years: int | None = None
    liquidity_need: str | None = None
    tax_profile: str | None = None
    use_llm: bool = True


class OpsUserStrategyPlanReq(UserStrategyPlanReq):
    user_id: str


class UserAnalystRunReq(BaseModel):
    candidate_limit: int = 120
    recommendation_limit: int = 12
    run_gate: bool = True


class UserRecommendationsBackfillReq(BaseModel):
    user_ids: list[str] | None = None
    days: int = 240
    day_step: int = 2
    candidate_limit: int = 120
    recommendation_limit: int = 12
    run_gate: bool = True
    confidence_model_version: str | None = None


class UserRecommendationGateReq(BaseModel):
    run_id: str
    min_confidence: float = 0.55
    min_freshness_score: float = 45.0
    min_data_quality_score: float = 50.0
    min_evidence_refs: int = 2


class UserRecommendationFeedbackReq(BaseModel):
    verdict: Literal["agree", "disagree", "not_sure"]
    recommendation_id: str | None = None
    run_id: str | None = None
    symbol: str | None = None
    reason_tags: list[str] | None = None
    note: str | None = None
    context_json: dict[str, Any] | None = None


class UserPortfolioConstructReq(BaseModel):
    run_id: str | None = None
    max_positions: int | None = None


class UserRebalancePlanReq(BaseModel):
    trigger_type: str = "scheduled"
    drift_threshold: float = 0.03


class EvalRecommendationReq(BaseModel):
    max_rows: int = 2000
    mode: str = "offline"
    rolling_windows_days: list[int] | None = None
    min_hit_rate: float = 0.52
    max_calibration_error: float = 0.12
    max_avg_buy_drawdown: float = 0.18
    max_turnover_cost_bps: float = 35.0
    min_gate_pass_rate: float = 0.35
    min_outcomes: int = 30
    min_segment_outcomes: int = 20
    min_active_segments: int = 2
    hold_band: float = 0.03
    turnover_cost_bps: float = 10.0
    train_window_days: int = 365
    test_window_days: int = 180
    enforce_time_split: bool = True
    max_avg_decision_regret: float = 0.08
    synthesize_shadow_segments: bool = True
    calibration_bins: int = 10
    min_segment_calibration_samples: int = 40
    required_consecutive_passes: int = 5
    drift_hit_rate_drop_limit: float = 0.05
    drift_calibration_increase_limit: float = 0.03
    symbol_embargo_days: int = 14
    require_symbol_disjoint_split: bool = False
    min_alpha_vs_hold: float = 0.0
    min_alpha_vs_benchmark: float = 0.0
    confidence_model_version: str | None = None
    strict_offline_active_segment_requirement: bool = True
    allow_proxy_offline: bool = False


class EvalCalibrationReq(BaseModel):
    max_rows: int = 3000
    mode: str = "offline"
    rolling_windows_days: list[int] | None = None
    max_calibration_error: float = 0.12
    min_outcomes: int = 30
    min_segment_outcomes: int = 20
    min_active_segments: int = 2
    hold_band: float = 0.03
    train_window_days: int = 365
    test_window_days: int = 180
    enforce_time_split: bool = True
    synthesize_shadow_segments: bool = True
    calibration_bins: int = 10
    min_segment_calibration_samples: int = 40
    required_consecutive_passes: int = 5
    drift_calibration_increase_limit: float = 0.03
    symbol_embargo_days: int = 14
    require_symbol_disjoint_split: bool = False
    confidence_model_version: str | None = None
    strict_offline_active_segment_requirement: bool = True
    allow_proxy_offline: bool = False


class EvalOutcomesPitReq(BaseModel):
    max_rows: int = 50000
    lookback_days: int = 730
    mature_only: bool = False


class AnalystConfig(BaseModel):
    min_evidence_docs: int | None = None
    evidence_max_docs: int | None = None
    evidence_excerpt_chars: int | None = None
    facts_enabled: bool | None = None
    facts_max_periods: int | None = None
    facts_min_points: int | None = None
    facts_target_unit: str | None = None
    facts_require_unit: bool | None = None
    llm_disabled: bool | None = None


class AnalystProfileReq(BaseModel):
    screener_methodology: str | None = None
    valuation_methodology: str | None = None
    methodology_visibility: str | None = None
    risk_profile: str | None = None


class OpsControlConfigReq(BaseModel):
    stale_screener_minutes: int | None = None
    stale_docloader_minutes: int | None = None
    durable_global_timeout_minutes: int | None = None
    durable_docloader_timeout_minutes: int | None = None
    durable_analyst_pipeline_timeout_minutes: int | None = None


class LLMConfigPatchReq(BaseModel):
    provider: Literal["anthropic", "openai"] | None = None
    tier: Literal["deep", "balanced", "fast", "bulk"] | None = None
    model_override: str | None = None
    fallback_provider: Literal["anthropic", "openai"] | None = None
    fallback_model_override: str | None = None
    options_json: dict[str, Any] | None = None


class SourceRegistrySyncReq(BaseModel):
    region: str | None = Field(default=None)


class Phase1SourcesRefreshReq(BaseModel):
    region: str | None = Field(default=None)
    source_ids: list[str] | None = Field(default=None)
    allow_external: bool = False
    strict: bool = False


class ProductionValidationRunReq(BaseModel):
    region: str | None = Field(default=None)
    strict: bool = True


# --- SCREENER CONFIG ---
class ScreenerConfig(BaseModel):
    region: str | None = Field("us")
    mode: str = Field("category_winners")
    w_growth: float = Field(0.2, ge=0, le=1)
    w_mom: float = Field(0.2, ge=0, le=1)
    w_value: float = Field(0.2, ge=0, le=1)
    w_quality: float = Field(0.2, ge=0, le=1)
    w_risk: float = Field(0.2, ge=0, le=1)
    rationale: str = "Default balanced strategy"


class SymbolLookupRow(BaseModel):
    symbol: str
    name: str | None = None
    source: str | None = None


def _run_state_row(state: Any) -> dict[str, Any]:
    return {
        "run_id": state.run_id,
        "job_name": state.job_name,
        "status": state.status,
        "attempt_count": state.attempt_count,
        "max_attempts": state.max_attempts,
        "retryable": state.retryable,
        "last_error": state.last_error,
        "payload": state.payload_json,
        "result": state.result_json,
        "created_at": state.created_at,
        "started_at": state.started_at,
        "finished_at": state.finished_at,
        "updated_at": state.updated_at,
        "worker_id": getattr(state, "worker_id", None),
        "last_heartbeat_at": getattr(state, "last_heartbeat_at", None),
        "lease_expires_at": getattr(state, "lease_expires_at", None),
        "idempotency_key": getattr(state, "idempotency_key", None),
    }


def _list_recent_runs_fast(limit: int = 50) -> list[dict[str, Any]]:
    lim = max(1, min(int(limit or 50), 200))
    sql_full = """
        SELECT run_id, job_name, status, attempt_count, max_attempts, retryable,
               last_error, payload_json, result_json, created_at, started_at,
               finished_at, updated_at, worker_id, last_heartbeat_at, lease_expires_at, idempotency_key
        FROM engine_run_state
        ORDER BY COALESCE(updated_at, created_at) DESC
        LIMIT :lim
    """
    sql_min = """
        SELECT run_id, job_name, status, attempt_count, max_attempts, retryable,
               last_error, payload_json, result_json, created_at, started_at,
               finished_at, updated_at
        FROM engine_run_state
        ORDER BY COALESCE(updated_at, created_at) DESC
        LIMIT :lim
    """
    with get_engine().connect() as conn:
        try:
            rows = conn.execute(text(sql_full), {"lim": lim}).mappings().all()
        except Exception:
            try:
                rows = conn.execute(text(sql_min), {"lim": lim}).mappings().all()
            except Exception:
                rows = []
    out: list[dict[str, Any]] = []
    for r in rows:
        row = dict(r)
        out.append(
            {
                "run_id": row.get("run_id"),
                "job_name": row.get("job_name"),
                "status": row.get("status"),
                "attempt_count": row.get("attempt_count"),
                "max_attempts": row.get("max_attempts"),
                "retryable": bool(row.get("retryable")),
                "last_error": row.get("last_error"),
                "payload": _json_obj(row.get("payload_json"), {}),
                "result": _json_obj(row.get("result_json"), {}),
                "created_at": row.get("created_at"),
                "started_at": row.get("started_at"),
                "finished_at": row.get("finished_at"),
                "updated_at": row.get("updated_at"),
                "worker_id": row.get("worker_id"),
                "last_heartbeat_at": row.get("last_heartbeat_at"),
                "lease_expires_at": row.get("lease_expires_at"),
                "idempotency_key": row.get("idempotency_key"),
            }
        )
    return out


def _ops_control_config_fast() -> dict[str, Any]:
    out = dict(DEFAULT_OPS_CONFIG or {})
    with get_engine().connect() as conn:
        try:
            row = conn.execute(
                text(
                    """
                    SELECT stale_screener_minutes, stale_docloader_minutes,
                           durable_global_timeout_minutes, durable_docloader_timeout_minutes,
                           durable_analyst_pipeline_timeout_minutes, updated_at
                    FROM ops_control_config
                    WHERE id = 1
                    """
                )
            ).mappings().first()
        except Exception:
            row = None
    if not row:
        return out
    rowd = dict(row)
    out.update(
        {
            "stale_screener_minutes": int(rowd.get("stale_screener_minutes") or out.get("stale_screener_minutes") or 90),
            "stale_docloader_minutes": int(rowd.get("stale_docloader_minutes") or out.get("stale_docloader_minutes") or 180),
            "durable_global_timeout_minutes": rowd.get("durable_global_timeout_minutes"),
            "durable_docloader_timeout_minutes": rowd.get("durable_docloader_timeout_minutes"),
            "durable_analyst_pipeline_timeout_minutes": rowd.get("durable_analyst_pipeline_timeout_minutes"),
            "updated_at": rowd.get("updated_at"),
        }
    )
    return out


@router.get("/runs")
def run_state_list(limit: int = 25):
    rows = queue.list_recent(limit=limit)
    return {"count": len(rows), "results": [_run_state_row(s) for s in rows]}


@router.get("/runs/{run_id}")
def run_state_get(run_id: str):
    state = queue.get(run_id)
    if not state:
        raise HTTPException(status_code=404, detail="run_id not found")
    return _run_state_row(state)


# -------------------------
# Analyst response shaping (dual-channel)
# -------------------------
def _as_dict(x: Any) -> dict[str, Any]:
    if isinstance(x, dict):
        return x
    return {}


def _as_list(x: Any) -> list[Any]:
    if isinstance(x, list):
        return x
    return []


def _build_data_quality_v1(checklist: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
    data_quality = checklist.get("data_quality") if isinstance(checklist.get("data_quality"), dict) else {}
    evidence_count = int(checklist.get("evidence_count") or 0)
    facts_av = checklist.get("facts_availability") if isinstance(checklist.get("facts_availability"), dict) else {}
    price_sanity = str(checklist.get("price_sanity") or "unknown")
    provider_errors = checklist.get("provider_errors") if isinstance(checklist.get("provider_errors"), list) else []

    score = _to_num(data_quality.get("score_0_100"))
    if score is None:
        score = 35.0 if price_sanity != "ok" else 55.0

    reasons: list[str] = []
    if evidence_count < 2:
        reasons.append("low_evidence")
    if facts_av and not any(bool(v) for v in facts_av.values() if isinstance(v, bool)):
        reasons.append("limited_facts")
    if price_sanity != "ok":
        reasons.append("price_sanity")
    if provider_errors:
        reasons.append("provider_errors")

    freshness = "fresh"
    ps = out.get("price_snapshot") if isinstance(out.get("price_snapshot"), dict) else None
    asof = ps.get("asof_ts") if isinstance(ps, dict) else None
    if not asof:
        freshness = "unknown"
    else:
        try:
            dt = datetime.fromisoformat(str(asof).replace("Z", "+00:00"))
            age_h = (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0
            freshness = "stale" if age_h > 48 else ("aging" if age_h > 24 else "fresh")
        except Exception:
            freshness = "unknown"

    label = "high" if score >= 75 else ("medium" if score >= 50 else "low")
    return {
        "score": round(float(score), 1),
        "label": label,
        "freshness": freshness,
        "price_sanity": price_sanity,
        "reason_codes": reasons,
        "provider_errors_count": len(provider_errors),
        "evidence_count": evidence_count,
    }


def _compute_tech_interpretations(tech: dict[str, Any], full: dict[str, Any]) -> list[dict[str, Any]]:
    """Plain-English interpretations of multi-signal technical patterns."""
    out: list[dict[str, Any]] = []
    macd = tech.get("macd_signal_str")
    squeeze = tech.get("bb_squeeze")
    vol_ratio = tech.get("volume_ratio_20d")
    obv_div = tech.get("obv_divergence")
    obv_trend = tech.get("obv_trend")
    stoch = tech.get("stoch_k")
    rsi = full.get("rsi_14")
    mom3 = full.get("price_momentum_3m")
    climax = tech.get("volume_climax")

    if macd == "bullish_cross" and squeeze and vol_ratio and vol_ratio > 1.5:
        out.append({"id": "macd_bollinger_breakout", "tone": "good",
                     "label": "Breakout setup forming",
                     "detail": "Momentum turning positive while price was compressed — typically precedes a directional move"})
    if obv_div and mom3 is not None and mom3 > 0.05:
        out.append({"id": "volume_divergence", "tone": "warn",
                     "label": "Volume not confirming price rise",
                     "detail": "Price rising but buying volume fading — trend may be weakening"})
    if stoch is not None and stoch < 20 and rsi is not None and rsi < 30:
        if climax == "climax_bottom":
            out.append({"id": "oversold_reversal", "tone": "good",
                         "label": "Oversold with potential reversal",
                         "detail": "Multiple indicators show extreme selling — setups like this bounce more often than not"})
    if stoch is not None and stoch > 80 and rsi is not None and rsi > 70:
        if obv_trend == "falling":
            out.append({"id": "overbought_distribution", "tone": "warn",
                         "label": "Overbought, distribution underway",
                         "detail": "Overbought on multiple measures with fading volume — pullback risk elevated"})
    if not out:
        if macd == "bullish_cross":
            out.append({"id": "macd_bullish", "tone": "good",
                         "label": "Momentum turning positive",
                         "detail": "Short-term trend shifting upward"})
        elif macd == "bearish_cross":
            out.append({"id": "macd_bearish", "tone": "warn",
                         "label": "Momentum turning negative",
                         "detail": "Short-term trend shifting downward"})
        if squeeze:
            out.append({"id": "bollinger_squeeze", "tone": "info",
                         "label": "Low volatility, move building",
                         "detail": "Price range compressed to unusually tight levels — a directional move often follows"})
    return out


def _strip_deep_fields(row: dict[str, Any]) -> dict[str, Any]:
    """Strip deep research fields for Starter users — keep verdict-level card only."""
    keep = {"symbol", "analyst_view", "conviction", "run_ts", "region", "sector",
            "what_changed", "gated"}
    out = {k: v for k, v in row.items() if k in keep}
    out["thesis"] = (row.get("research") or row.get("narrative") or {}).get("thesis") or row.get("thesis")
    out["gated"] = True
    out["upgrade_feature"] = "research_deep"
    return out


def _shape_analyst_row_dual_channel(row: dict[str, Any]) -> dict[str, Any]:
    """
    Keeps backward compatibility but adds:
      - facts: { availability, signals_facts, signals_merged, series }
      - narrative: { summary, quotes, catalysts, red_flags }
      - signals: best merged signals for UI convenience
      - confidence/scenario metadata for retail UX
      - what_changed placeholder (backfilled in latest-bundle)
    """
    out = dict(row or {})
    checklist = _as_dict(out.get("checklist_json"))

    facts_series = checklist.get("facts") if isinstance(checklist.get("facts"), dict) else None
    facts_availability = checklist.get("facts_availability") if isinstance(checklist.get("facts_availability"), dict) else None

    signals_facts = checklist.get("signals_facts") if isinstance(checklist.get("signals_facts"), dict) else None
    signals_merged = checklist.get("signals_merged") if isinstance(checklist.get("signals_merged"), dict) else None

    # LLM signals might live under "signals" in v2, and "signals_llm" in v3
    signals_llm = None
    if isinstance(checklist.get("signals_llm"), dict):
        signals_llm = checklist.get("signals_llm")
    elif isinstance(checklist.get("signals"), dict):
        signals_llm = checklist.get("signals")

    quotes = _as_list(checklist.get("quotes"))
    catalysts = _as_list(checklist.get("catalysts"))
    red_flags = _as_list(checklist.get("red_flags"))

    # Best signals: merged > facts > llm
    signals_best = signals_merged or signals_facts or signals_llm

    target_range = out.get("target_range")
    data_quality = checklist.get("data_quality") if isinstance(checklist.get("data_quality"), dict) else None
    target_conf = target_range.get("confidence") if isinstance(target_range, dict) else None
    signal_conf = None
    if isinstance(signals_best, dict):
        vals = [v.get("confidence") for v in signals_best.values() if isinstance(v, dict) and v.get("confidence") is not None]
        if vals:
            signal_conf = sum(float(v) for v in vals) / len(vals)

    out["facts"] = {
        "availability": facts_availability,
        "signals_facts": signals_facts,
        "signals_merged": signals_merged,
        "series": facts_series,
    }

    # For rankings we don’t have full thesis/risks; keep it tight
    out["narrative"] = {
        "summary": out.get("explanation_short") or None,
        "quotes": quotes,
        "catalysts": catalysts,
        "red_flags": red_flags,
    }

    out["confidence"] = {
        "overall": data_quality.get("score_0_100") if isinstance(data_quality, dict) else None,
        "grade": data_quality.get("grade") if isinstance(data_quality, dict) else None,
        "target": target_conf,
        "signals": signal_conf,
    }

    out["scenario"] = {
        "base": target_range.get("target_base") if isinstance(target_range, dict) else None,
        "bull": target_range.get("target_high") if isinstance(target_range, dict) else None,
        "bear": target_range.get("target_low") if isinstance(target_range, dict) else None,
        "available": target_range.get("available") if isinstance(target_range, dict) else False,
        "reason": target_range.get("reason") if isinstance(target_range, dict) else None,
    }

    # What our methods say about today's price — the replacement for the
    # verdict label. List surfaces (opportunities, screener, chat cards) read
    # from this shaper, so without it they can only render POSITIVE / NEUTRAL /
    # NEGATIVE, which on the eight demo symbols was NEUTRAL for every row.
    # Absent on rows written before the per-method matrix; the UI falls back.
    out["methods_vs_price"] = (
        checklist.get("methods_vs_price")
        or (_as_dict(checklist.get("valuation_by_method")) or {}).get("methods_vs_price")
    )
    # True when the verdict was manufactured rather than analysed (the loop hit
    # its iteration cap, or the API errored). Surfaced so a list cannot present
    # a fabricated NEUTRAL as though it were analysis.
    out["analysis_degraded"] = bool(checklist.get("analysis_degraded")) or (
        checklist.get("methodology_used") in (["timeout_fallback"], ["error_fallback"])
    )

    out["what_changed"] = None
    out["data_quality_v1"] = _build_data_quality_v1(checklist, out)

    # Convenience
    out["signals"] = signals_best
    out["price_snapshot"] = out.get("price_snapshot")
    out["target_range"] = target_range
    out["upside_pct"] = out.get("upside_pct")
    out["why_now"] = out.get("why_now")

    # Debate data (adversarial pipeline)
    debate_raw = checklist.get("debate")
    if isinstance(debate_raw, dict):
        out["debate"] = debate_raw
        out["probability_bull"] = debate_raw.get("probability_bull") or checklist.get("debate_probability_bull")
        out["primary_risk"] = (debate_raw.get("adjudication") or {}).get("primary_risk")
    out["debate_used"] = bool(checklist.get("adversarial_debate_used"))

    return out


def _fetch_previous_rankings_by_symbol(
    run_ts: Any,
    region: str | None = None,
    user_id: str | None = None,
) -> dict[str, dict[str, Any]]:
    if not run_ts:
        return {}
    has_region = _table_has_column("analyst_rankings", "region")
    has_user = _table_has_column("analyst_rankings", "user_id")
    with get_engine().connect() as conn:
        sql = "SELECT MAX(run_ts) AS run_ts FROM analyst_rankings WHERE run_ts < :run_ts"
        params: dict[str, Any] = {"run_ts": run_ts}
        if region and has_region:
            sql += " AND region = :region"
            params["region"] = region
        if user_id and has_user:
            sql += " AND user_id = :user_id"
            params["user_id"] = user_id
        prev = conn.execute(text(sql), params).mappings().first()
        prev_ts = prev.get("run_ts") if prev else None
        if not prev_ts:
            return {}

        rows_sql = """
            SELECT symbol, rank, analyst_view, analyst_score, upside_pct, target_range, why_now
            FROM analyst_rankings
            WHERE run_ts = :run_ts
        """
        rows_params: dict[str, Any] = {"run_ts": prev_ts}
        if region and has_region:
            rows_sql += " AND region = :region"
            rows_params["region"] = region
        if user_id and has_user:
            rows_sql += " AND user_id = :user_id"
            rows_params["user_id"] = user_id

        rows = conn.execute(text(rows_sql), rows_params).mappings().all()
    return {str(r.get("symbol") or "").upper(): dict(r) for r in rows if r.get("symbol")}


def _to_num(v: Any) -> float | None:
    try:
        return float(v)
    except Exception:
        return None


def _build_what_changed(curr: dict[str, Any], prev: dict[str, Any] | None) -> dict[str, Any] | None:
    if not prev:
        return {"status": "new", "summary": "New in latest run"}

    rank_now = _to_num(curr.get("rank"))
    rank_prev = _to_num(prev.get("rank"))
    score_now = _to_num(curr.get("score"))
    score_prev = _to_num(prev.get("analyst_score"))
    upside_now = _to_num(curr.get("upside_pct"))
    upside_prev = _to_num(prev.get("upside_pct"))
    view_now = str(curr.get("view") or "")
    view_prev = str(prev.get("analyst_view") or "")

    rank_delta = int(rank_prev - rank_now) if rank_now is not None and rank_prev is not None else None
    score_delta = round(score_now - score_prev, 2) if score_now is not None and score_prev is not None else None
    upside_delta = round(upside_now - upside_prev, 4) if upside_now is not None and upside_prev is not None else None

    parts: list[str] = []
    if rank_delta:
        parts.append(f"Rank {'up' if rank_delta > 0 else 'down'} {abs(rank_delta)}")
    if score_delta is not None and abs(score_delta) >= 0.1:
        parts.append(f"Score {'+' if score_delta >= 0 else ''}{score_delta}")
    if upside_delta is not None and abs(upside_delta) >= 0.01:
        pct = round(upside_delta * 100.0, 1)
        parts.append(f"Upside {'+' if pct >= 0 else ''}{pct}pp")
    if view_now and view_prev and view_now != view_prev:
        parts.append(f"View {view_prev}→{view_now}")

    return {
        "status": "changed" if parts else "unchanged",
        "rank_delta": rank_delta,
        "score_delta": score_delta,
        "upside_delta": upside_delta,
        "view_prev": view_prev or None,
        "view_now": view_now or None,
        "summary": "; ".join(parts) if parts else "No material change",
    }


def _backfill_valuation_metrics(symbol: str, region: str = "us") -> dict[str, Any]:
    """Backfill NULL valuation metrics from multiple sources."""
    result: dict[str, Any] = {}
    try:
        from ..db import get_engine
        import json as _json
        eng = get_engine()
        with eng.connect() as conn:
            # 52w high/low from market_price_daily
            row52 = conn.execute(text("""
                SELECT MIN(close) AS low_52w, MAX(close) AS high_52w
                FROM market_price_daily
                WHERE symbol = :sym AND region = :reg
                  AND ts >= CURRENT_DATE - INTERVAL '365 days'
            """), {"sym": symbol, "reg": region}).fetchone()
            if row52:
                m = row52._mapping
                if m.get("high_52w"): result["52w_high"] = float(m["high_52w"])
                if m.get("low_52w"): result["52w_low"] = float(m["low_52w"])

            # pe_fwd, ev_ebitda, fcf_yield, market_cap from universe_scores
            urow = conn.execute(text("""
                SELECT pe_fwd, ps_fwd, ev_ebitda, fcf_yield, market_cap
                FROM universe_scores
                WHERE symbol = :sym AND region = :reg
                ORDER BY run_ts DESC LIMIT 1
            """), {"sym": symbol, "reg": region}).fetchone()
            if urow:
                m = urow._mapping
                for k in ("pe_fwd", "ps_fwd", "ev_ebitda", "fcf_yield", "market_cap"):
                    if m.get(k) is not None:
                        result.setdefault(k, float(m[k]))

            # ev_ebitda, div_yield fallback from screen_results
            if not result.get("ev_ebitda") or not result.get("div_yield"):
                try:
                    srow = conn.execute(text("""
                        SELECT pe_fwd, ev_ebitda, market_cap, div_yield
                        FROM screen_results
                        WHERE symbol = :sym AND region = :reg
                        ORDER BY run_ts DESC LIMIT 1
                    """), {"sym": symbol, "reg": region}).fetchone()
                    if srow:
                        m = srow._mapping
                        for k in ("pe_fwd", "ev_ebitda", "market_cap", "div_yield"):
                            if m.get(k) is not None:
                                result.setdefault(k, float(m[k]))
                except Exception:
                    pass  # column may not exist in older schemas

            # beta, div_yield, fcf_yield from analyst_research.price_snapshot (JSONB)
            if not result.get("beta") or not result.get("div_yield") or not result.get("fcf_yield"):
                ps_row = conn.execute(text("""
                    SELECT price_snapshot FROM analyst_research
                    WHERE symbol = :sym AND region = :reg
                    ORDER BY run_ts DESC LIMIT 1
                """), {"sym": symbol, "reg": region}).fetchone()
                if ps_row:
                    raw_ps = ps_row[0]
                    if isinstance(raw_ps, str):
                        try: raw_ps = _json.loads(raw_ps)
                        except Exception: raw_ps = None
                    if isinstance(raw_ps, dict):
                        for k in ("beta", "div_yield", "fcf_yield", "market_cap"):
                            if raw_ps.get(k) is not None:
                                result.setdefault(k, float(raw_ps[k]))

            # Live FMP profile fallback for beta, market_cap, div_yield
            if not result.get("beta") or not result.get("market_cap"):
                try:
                    from ..integrations.fmp import get_company_profile as _fmp_profile
                    prof = _fmp_profile(symbol)
                    if prof:
                        _b = prof.get("beta")
                        if _b is not None:
                            result.setdefault("beta", float(_b))
                        _d = prof.get("lastDiv")
                        if _d is not None and float(_d) > 0:
                            _p = prof.get("price")
                            if _p and float(_p) > 0:
                                result.setdefault("div_yield", round(float(_d) / float(_p) * 100, 2))
                        _mc = prof.get("mktCap")
                        if _mc is not None:
                            result.setdefault("market_cap", float(_mc))
                except Exception:
                    pass

            # Live FMP fallback for pe_fwd, ev_ebitda, fcf_yield.
            # 2026-05-17 — FMP renamed the response keys on /key-metrics
            # (peRatio, enterpriseValueOverEBITDA, dividendYield all
            # return null now). Read from /ratios for valuation +
            # /key-metrics for EV/EBITDA + free-cash-flow yield.
            if not result.get("pe_fwd") or not result.get("ev_ebitda") or not result.get("fcf_yield"):
                try:
                    from ..integrations.fmp import get_key_metrics as _fmp_km, get_ratios as _fmp_ratios
                    km_list = _fmp_km(symbol, period="annual", limit=1)
                    rt_list = _fmp_ratios(symbol, period="annual", limit=1)
                    km = km_list[0] if (km_list and isinstance(km_list, list) and km_list[0]) else {}
                    rt = rt_list[0] if (rt_list and isinstance(rt_list, list) and rt_list[0]) else {}
                    # P/E — prefer /ratios.priceToEarningsRatio; backstop
                    # to 1 / km.earningsYield
                    if not result.get("pe_fwd"):
                        pe_v = rt.get("priceToEarningsRatio")
                        if pe_v is None:
                            ey = km.get("earningsYield")
                            if ey and float(ey) != 0:
                                pe_v = 1.0 / float(ey)
                        if pe_v is not None:
                            result.setdefault("pe_fwd", round(float(pe_v), 2))
                    # EV/EBITDA — /key-metrics.evToEBITDA (capital EBITDA)
                    if not result.get("ev_ebitda") and km.get("evToEBITDA") is not None:
                        result.setdefault("ev_ebitda", round(float(km["evToEBITDA"]), 2))
                    # FCF yield — /key-metrics.freeCashFlowYield (no TTM suffix)
                    if not result.get("fcf_yield") and km.get("freeCashFlowYield") is not None:
                        result.setdefault("fcf_yield", round(float(km["freeCashFlowYield"]) * 100, 2))
                    # Dividend yield no longer in /key-metrics; compute
                    # downstream from profile.lastDiv/price if needed
                except Exception:
                    pass
    except Exception as e:
        logger.warning("_backfill_valuation_metrics(%s) failed: %s", symbol, e)
    return result


def _enrich_price_snapshot_fundamentals(symbol: str, ps: Any) -> dict[str, Any]:
    """F13 — enrich `price_snapshot` with beta, market_cap, 52w range, and
    div_yield from FMP profile (with Finnhub fallback) when missing.

    The Lead Analyst only persists `{"price": <px>}` to the row's
    price_snapshot. The frontend relies on a separate
    /engines/price-snapshot fetch + client-side merge to populate the
    Key Metrics grid. When that live fetch fails (auth-expiry, transient
    error, or any rendering-pipeline issue), the user sees an empty
    Key Metrics section. Enriching here at read-time makes the response
    self-contained — Key Metrics renders even without the parallel
    live-snapshot fetch succeeding.

    FMP integrations are cached, so per-request cost is minimal in
    steady state. Errors fall through silently — degrade to
    pre-enrichment shape on any provider failure.
    """
    base = ps if isinstance(ps, dict) else {}
    out: dict[str, Any] = dict(base)
    needs = (
        out.get("beta") is None
        or out.get("market_cap") is None
        or out.get("52w_high") is None
        or out.get("52w_low") is None
        or out.get("div_yield") is None
    )
    if not needs:
        return out

    def _sf(v: Any) -> float | None:
        try:
            return float(v) if v is not None else None
        except Exception:
            return None

    # Primary: FMP profile
    try:
        from app.integrations.fmp import get_company_profile as _fmp_profile
        prof = _fmp_profile(symbol) or {}
        if out.get("beta") is None:
            out["beta"] = _sf(prof.get("beta"))
        if out.get("market_cap") is None:
            out["market_cap"] = _sf(prof.get("marketCap")) or _sf(prof.get("mktCap"))
        rng = prof.get("range", "")
        if isinstance(rng, str) and "-" in rng:
            lo, hi = rng.split("-", 1)
            if out.get("52w_low") is None:
                out["52w_low"] = _sf(lo.strip())
            if out.get("52w_high") is None:
                out["52w_high"] = _sf(hi.strip())
    except Exception:
        pass

    # Fallback: Finnhub basic_financials. FMP free tier sometimes drops
    # market_cap; Finnhub is the canonical fallback for div_yield.
    try:
        if (
            out.get("beta") is None
            or out.get("market_cap") is None
            or out.get("52w_high") is None
            or out.get("52w_low") is None
            or out.get("div_yield") is None
        ):
            from app.integrations.finnhub import get_basic_financials as _fh_basic
            bf = _fh_basic(symbol) or {}
            if out.get("beta") is None:
                out["beta"] = _sf(bf.get("beta"))
            if out.get("market_cap") is None:
                # Finnhub returns marketCapitalization in millions
                mc_mil = _sf(bf.get("marketCapitalization"))
                if mc_mil and mc_mil > 0:
                    out["market_cap"] = mc_mil * 1_000_000.0
            if out.get("52w_high") is None:
                out["52w_high"] = _sf(bf.get("52WeekHigh"))
            if out.get("52w_low") is None:
                out["52w_low"] = _sf(bf.get("52WeekLow"))
            if out.get("div_yield") is None:
                out["div_yield"] = _sf(bf.get("dividendYieldIndicatedAnnual"))
    except Exception:
        pass

    return out


def _shape_research_dual_channel(row: dict[str, Any]) -> dict[str, Any]:
    """
    Research endpoint is richer: includes thesis/risks plus the same facts panel.
    """
    out = dict(row or {})
    checklist = _as_dict(out.get("checklist_json"))

    # F13 — backfill the LA-persisted price_snapshot with fundamental
    # fields (beta, market_cap, 52w range, div_yield) so the frontend's
    # Key Metrics grid renders independent of the parallel live-snapshot
    # fetch outcome. Symbol may be missing on legacy/ETF rows; skip.
    _sym_for_enrich = (out.get("symbol") or "").strip().upper() if out.get("symbol") else ""
    if _sym_for_enrich:
        try:
            out["price_snapshot"] = _enrich_price_snapshot_fundamentals(
                _sym_for_enrich, out.get("price_snapshot")
            )
        except Exception:
            pass

    facts_series = checklist.get("facts") if isinstance(checklist.get("facts"), dict) else None
    facts_availability = checklist.get("facts_availability") if isinstance(checklist.get("facts_availability"), dict) else None
    signals_facts = checklist.get("signals_facts") if isinstance(checklist.get("signals_facts"), dict) else None
    signals_merged = checklist.get("signals_merged") if isinstance(checklist.get("signals_merged"), dict) else None

    signals_llm = None
    if isinstance(checklist.get("signals_llm"), dict):
        signals_llm = checklist.get("signals_llm")
    elif isinstance(checklist.get("signals"), dict):
        signals_llm = checklist.get("signals")

    quotes = _as_list(checklist.get("quotes"))
    catalysts = _as_list(checklist.get("catalysts"))
    red_flags = _as_list(checklist.get("red_flags"))

    signals_best = signals_merged or signals_facts or signals_llm

    # ── Fill signal gaps from top-level checklist keys ──
    # Many symbols have revenue_trend, profitability_or_fcf etc. as top-level
    # checklist keys but NOT inside signals_merged. Extract them.
    if not isinstance(signals_best, dict):
        signals_best = {}
    _ck_signal_map = {
        "revenue_trend": "revenue_trend",
        "profitability_fcf": "profitability_or_fcf",
        "balance_sheet": "balance_sheet_risk",
        "guidance_outlook": "guidance_outlook",
        "price_momentum_signal": "price_momentum_signal",
    }
    for sig_key, ck_key in _ck_signal_map.items():
        if not signals_best.get(sig_key):
            val = checklist.get(ck_key)
            if val is not None:
                if isinstance(val, dict):
                    signals_best[sig_key] = val
                elif isinstance(val, str) and val.strip() and val.strip() != "unknown":
                    signals_best[sig_key] = {"label": val.strip(), "confidence": 0.40}
    # Also backfill from signals_llm if signals_best has gaps
    if signals_llm and isinstance(signals_llm, dict):
        for k in ("revenue_trend", "profitability_fcf", "balance_sheet", "guidance_outlook"):
            if k not in signals_best and k in signals_llm:
                signals_best[k] = signals_llm[k]

    # ── Derive missing signals from available checklist data ──
    # When explicit signal keys are null, synthesize from forensic/financial data
    if not signals_best.get("balance_sheet"):
        _pf = checklist.get("piotroski_f")
        _wc = checklist.get("working_capital_signal")
        _ic = checklist.get("interest_coverage_signal")
        if _pf is not None and isinstance(_pf, (int, float)):
            if _pf >= 7:
                signals_best["balance_sheet"] = {"label": "strong", "confidence": 0.65, "note": f"Piotroski F-Score {int(_pf)}/9"}
            elif _pf >= 4:
                signals_best["balance_sheet"] = {"label": "adequate", "confidence": 0.55, "note": f"Piotroski F-Score {int(_pf)}/9"}
            else:
                signals_best["balance_sheet"] = {"label": "risky", "confidence": 0.60, "note": f"Piotroski F-Score {int(_pf)}/9"}
        elif isinstance(_wc, dict) and _wc.get("label"):
            _lbl = _wc["label"]
            if _lbl in ("improving", "stable"):
                signals_best["balance_sheet"] = {"label": "adequate", "confidence": 0.45, "note": f"Working capital {_lbl}"}
            else:
                signals_best["balance_sheet"] = {"label": _lbl, "confidence": 0.40}

    if not signals_best.get("profitability_fcf"):
        _ea = checklist.get("earnings_accrual_signal")
        _es = checklist.get("earnings_sustainability")
        _ar = checklist.get("accruals_ratio")
        if isinstance(_ea, dict) and _ea.get("label"):
            _lbl = _ea["label"]
            if _lbl == "high_quality":
                signals_best["profitability_fcf"] = {"label": "strong", "confidence": 0.60, "note": "High earnings quality, cash-backed"}
            elif _lbl in ("moderate_quality", "normal"):
                signals_best["profitability_fcf"] = {"label": "adequate", "confidence": 0.50, "note": "Moderate earnings quality"}
            else:
                signals_best["profitability_fcf"] = {"label": "weak", "confidence": 0.55, "note": f"Earnings quality: {_lbl}"}
        elif isinstance(_es, (int, float)):
            if _es >= 80:
                signals_best["profitability_fcf"] = {"label": "strong", "confidence": 0.50, "note": f"Earnings sustainability {int(_es)}%"}
            elif _es >= 50:
                signals_best["profitability_fcf"] = {"label": "adequate", "confidence": 0.45}
            else:
                signals_best["profitability_fcf"] = {"label": "weak", "confidence": 0.50}

    if not signals_best.get("revenue_trend"):
        _ba = checklist.get("beat_acceleration_signal")
        _cg = checklist.get("competitive_growth")
        _consensus = checklist.get("consensus")
        if isinstance(_ba, dict) and _ba.get("label"):
            _lbl = _ba["label"]
            if "acceleration" in _lbl:
                signals_best["revenue_trend"] = {"label": "improving", "confidence": 0.50, "note": f"Beat trend: {_lbl}"}
            elif "deceleration" in _lbl:
                signals_best["revenue_trend"] = {"label": "slowing", "confidence": 0.50, "note": f"Beat trend: {_lbl}"}
            else:
                signals_best["revenue_trend"] = {"label": "stable", "confidence": 0.40, "note": f"Beat trend: {_lbl}"}
        elif isinstance(_cg, dict) and _cg.get("label") and _cg["label"] != "unknown":
            signals_best["revenue_trend"] = {"label": _cg["label"], "confidence": _cg.get("confidence", 0.40)}

    if not signals_best.get("guidance_outlook"):
        _gd = checklist.get("guidance_direction")
        _fe = checklist.get("forward_estimate_signal")
        if isinstance(_gd, str) and _gd not in ("unknown", ""):
            if _gd in ("raised", "upbeat"):
                signals_best["guidance_outlook"] = {"label": "positive", "confidence": 0.55}
            elif _gd in ("lowered", "cautious"):
                signals_best["guidance_outlook"] = {"label": "negative", "confidence": 0.55}
            elif _gd in ("maintained", "not_given"):
                signals_best["guidance_outlook"] = {"label": "neutral", "confidence": 0.30}
        elif isinstance(_fe, dict) and _fe.get("label") and _fe["label"] != "unknown":
            _lbl = _fe["label"]
            if _lbl in ("improving", "strong"):
                signals_best["guidance_outlook"] = {"label": "positive", "confidence": 0.45, "note": "Based on forward estimates"}
            elif _lbl in ("deteriorating", "weak"):
                signals_best["guidance_outlook"] = {"label": "negative", "confidence": 0.45, "note": "Based on forward estimates"}
            else:
                signals_best["guidance_outlook"] = {"label": "neutral", "confidence": 0.35, "note": "Based on forward estimates"}
        else:
            # Last resort: check if consensus estimates show growth
            _consensus = checklist.get("consensus")
            if isinstance(_consensus, dict):
                _fwd_eps = _consensus.get("fwd_eps_growth") or _consensus.get("ntm_eps_est")
                if _fwd_eps is not None:
                    signals_best["guidance_outlook"] = {"label": "neutral", "confidence": 0.25, "note": "No explicit guidance; based on consensus"}

    # Structured bull/bear cases from LLM — normalize strings → {title, body}
    def _normalize_cases(cases: list) -> list:
        result = []
        for c in cases:
            if isinstance(c, str) and c.strip():
                result.append({"title": "", "body": c.strip()})
            elif isinstance(c, dict) and (c.get("title") or c.get("body")):
                result.append(c)
        return result

    # Phase 7.10e — when bull/bear cases are missing `source_line` (the
    # filing-citation pill), fall back to the matching scenario's catalyst
    # text so the UI can surface SOME attribution rather than nothing. The
    # deeper fix (actual 10-Q / transcript source_line) is a filing-evidence
    # ingestion gap not addressable from here.
    def _enrich_cases_with_scenario_fallback(
        cases: list[dict], scenario_name: str,
    ) -> list[dict]:
        psa = checklist.get("per_scenario_assumptions") or {}
        bundle = psa.get(scenario_name) or {} if isinstance(psa, dict) else {}
        catalyst = bundle.get("catalyst") if isinstance(bundle, dict) else None
        if not catalyst:
            return cases
        out = []
        for c in cases:
            if isinstance(c, dict):
                cc = dict(c)
                # A case already carries its own attribution if it has a
                # source_line / filing_evidence / peer_analog OR an inline
                # [^E0xx] evidence marker in the body (LA-authored cases cite
                # this way). In that case do NOT append a generic catalyst pill
                # — it would be redundant and identical across sibling cases.
                _body = str(cc.get("body") or "")
                has_citation = bool(
                    cc.get("source_line")
                    or cc.get("filing_evidence")
                    or cc.get("peer_analog")
                    or "[^E" in _body  # inline LA-authored evidence marker, e.g. [^E008]
                )
                if not has_citation:
                    label = {
                        "bull": "Bull catalyst",
                        "bear": "Bear catalyst",
                        "base": "Central-case path",
                    }.get(scenario_name, "Catalyst")
                    cc["source_line"] = f"{label}: {catalyst}"
                    cc["_source_line_fallback"] = "scenario_catalyst"
                out.append(cc)
            else:
                out.append(c)
        return out

    bull_cases = _enrich_cases_with_scenario_fallback(
        _normalize_cases(_as_list(checklist.get("bull_cases"))),
        "bull",
    )
    bear_cases = _enrich_cases_with_scenario_fallback(
        _normalize_cases(_as_list(checklist.get("bear_cases"))),
        "bear",
    )

    # Base-case structural supports. The LA *may* author `base_cases` on
    # finalize_report, but it's an optional field (not reconciler-gated to avoid
    # retries) so it is usually empty — unlike bull/bear, which the frontend
    # backfills from the `bull_champion` / `adversarial_challenge` tool blocks.
    # There is no "base champion" tool, so without a fallback the base card
    # renders no supporting evidence. Synthesize supports from the base
    # scenario's own assumptions (catalyst + evidence_citations) so the base
    # column reaches parity with bull/bear. Read-path only — benefits every
    # existing row with no re-run.
    def _synthesize_base_cases() -> list[dict]:
        psa = checklist.get("per_scenario_assumptions") or {}
        base = psa.get("base") if isinstance(psa, dict) else None
        if not isinstance(base, dict):
            return []
        catalyst = (base.get("catalyst") or "").strip()
        attribution = f"Central-case path: {catalyst}" if catalyst else "Central-case assumption"
        out: list[dict] = []
        if catalyst:
            out.append({
                "title": "Most-likely path",
                "body": catalyst,
                "source_line": attribution,
                "_base_fallback": "scenario_assumptions",
            })
        cites = base.get("evidence_citations")
        if isinstance(cites, list):
            for c in cites:
                if isinstance(c, dict):
                    claim = (c.get("claim") or c.get("text") or "").strip()
                    src = c.get("source") or c.get("evidence_id")
                elif isinstance(c, str):
                    claim, src = c.strip(), None
                else:
                    continue
                if not claim or len(claim) < 12:
                    continue
                words = claim.split()
                title = " ".join(words[:8]) + ("…" if len(words) > 8 else "")
                out.append({
                    "title": title,
                    "body": claim,
                    "source_line": (f"Base-case evidence: {src}" if src else attribution),
                    "_base_fallback": "scenario_assumptions",
                })
                if len(out) >= 5:
                    break
        return out

    # Prefer LA-authored base_cases (richer prose + inline [^E0xx] citations);
    # enrich any lacking an explicit source pill with the base catalyst so the
    # evidence floor is never lost. When the LA authored none, synthesize from
    # the base scenario's evidence_citations (read-path fallback).
    base_cases = _enrich_cases_with_scenario_fallback(
        _normalize_cases(_as_list(checklist.get("base_cases"))),
        "base",
    )
    if not base_cases:
        base_cases = _normalize_cases(_as_list(_synthesize_base_cases()))

    # Phase 7.10e — apply the same source_line fallback to
    # `bull_champion.items` / `adversarial_challenge.items` which the
    # frontend's `extractCases` prefers over `narrative.bull_cases`. Mutate
    # the checklist's copy in-place so the flattened response also
    # carries the fallback pills. Preserves original data shape.
    for _tool_key, _scen in (
        ("bull_champion", "bull"),
        ("adversarial_challenge", "bear"),
    ):
        _tool_block = checklist.get(_tool_key)
        if isinstance(_tool_block, dict):
            _items = _tool_block.get("items")
            if isinstance(_items, list) and _items:
                _enriched_items = _enrich_cases_with_scenario_fallback(
                    [i for i in _items if isinstance(i, dict)],
                    _scen,
                )
                # Only overwrite when we actually added fallbacks (avoid
                # mutating when source_lines already existed)
                if any(
                    i.get("_source_line_fallback") == "scenario_catalyst"
                    for i in _enriched_items
                ):
                    checklist[_tool_key] = {**_tool_block, "items": _enriched_items}

    # Scenario triggers (bear/base/bull with metric+threshold+price)
    scenarios = checklist.get("scenarios") if isinstance(checklist.get("scenarios"), dict) else None

    # Monitoring: falsifier + watch_triggers
    monitoring = checklist.get("monitoring") if isinstance(checklist.get("monitoring"), dict) else None

    # Scorecard components (quality, valuation, risk, evidence, momentum)
    scorecard = {}
    for key in ("composite_score", "quality_score", "valuation_score", "risk_score",
                "data_quality_score", "evidence_grade"):
        if checklist.get(key) is not None:
            scorecard[key] = checklist[key]
    # Add momentum from price signals if available
    if isinstance(checklist.get("price_signals"), dict):
        ps = checklist["price_signals"]
        if ps.get("momentum_3m") is not None:
            scorecard["momentum_3m"] = ps["momentum_3m"]
        if ps.get("rsi_14d") is not None:
            scorecard["rsi_14d"] = ps["rsi_14d"]

    # Forensic signals from checklist
    forensic = checklist.get("forensic_signals") if isinstance(checklist.get("forensic_signals"), dict) else None

    # Valuation metrics for key metrics grid
    valuation = checklist.get("valuation") if isinstance(checklist.get("valuation"), dict) else None
    if not valuation:
        valuation = checklist.get("valuation_metrics") if isinstance(checklist.get("valuation_metrics"), dict) else None

    # Debate agent output (bull/bear/adjudication) — only present for active_coverage
    debate = checklist.get("debate") if isinstance(checklist.get("debate"), dict) else None

    # Fallback: extract bull/bear from debate adjudication if top-level cases empty
    if not bull_cases and isinstance(debate, dict):
        adj = debate.get("adjudication") if isinstance(debate.get("adjudication"), dict) else debate
        bull_cases = _normalize_cases(_as_list(adj.get("bull_cases")))
    if not bear_cases and isinstance(debate, dict):
        adj = debate.get("adjudication") if isinstance(debate.get("adjudication"), dict) else debate
        bear_cases = _normalize_cases(_as_list(adj.get("bear_cases")))

    # Backfill missing valuation metrics from alternate data sources
    symbol = out.get("symbol")
    region = out.get("region") or "us"
    _val_missing = not valuation or not valuation.get("pe_fwd") or not valuation.get("beta") or not valuation.get("ev_ebitda") or not valuation.get("div_yield") or not valuation.get("fcf_yield")
    if symbol and _val_missing:
        try:
            backfill = _backfill_valuation_metrics(symbol, region)
            if backfill:
                if not valuation:
                    valuation = {}
                for k, v in backfill.items():
                    if valuation.get(k) is None:
                        valuation[k] = v
        except Exception:
            pass

    # ── Enrich momentum signal if "unknown" — recompute from current price history ──
    _mom_sig = (signals_best or {}).get("price_momentum_signal") if isinstance(signals_best, dict) else None
    if not _mom_sig or not isinstance(_mom_sig, dict):
        _mom_sig = checklist.get("price_momentum_signal")
    _mom_label = (_mom_sig or {}).get("label") if isinstance(_mom_sig, dict) else None
    if symbol and (not _mom_label or _mom_label == "unknown"):
        try:
            from ..data import market_data as _md
            _hist = _md.fetch_daily_history(symbol, lookback_days=400, region=region)
            if _hist:
                _ps_comp = _md.compute_price_signals(_hist)
                _m3 = _ps_comp.get("price_momentum_3m") if isinstance(_ps_comp, dict) else None
                if _m3 is not None:
                    # Inline classification — mirrors analyst._classify_price_momentum (analyst.py:771)
                    _m = float(_m3)
                    if _m > 0.15:
                        _lbl, _cf = "strong", 0.65
                    elif _m > 0.05:
                        _lbl, _cf = "positive", 0.60
                    elif _m >= -0.10:
                        _lbl, _cf = "neutral", 0.50
                    elif _m >= -0.20:
                        _lbl, _cf = "weak", 0.60
                    else:
                        _lbl, _cf = "negative", 0.65
                    _fresh_mom = {"label": _lbl, "confidence": _cf, "mom_3m_pct": round(_m * 100, 1)}
                    if signals_best and isinstance(signals_best, dict):
                        signals_best["price_momentum_signal"] = _fresh_mom
                    if _ps_comp.get("price_momentum_3m") is not None:
                        scorecard["momentum_3m"] = round(float(_ps_comp["price_momentum_3m"]) * 100, 1)
                    if _ps_comp.get("rsi_14") is not None:
                        scorecard["rsi_14d"] = round(float(_ps_comp["rsi_14"]), 1)
        except Exception:
            pass

    # ── Advanced technicals enrichment (always, not just when momentum unknown) ──
    _adv_tech: dict[str, Any] | None = None
    if symbol:
        try:
            from ..data import market_data as _md_at
            _hist_at = _md_at.fetch_daily_history(symbol, lookback_days=400, region=region)
            if _hist_at:
                _ps_at = _md_at.compute_price_signals(_hist_at)
                if isinstance(_ps_at, dict):
                    _tech: dict[str, Any] = {}
                    for _atk in ("macd_signal_str", "macd_histogram", "bb_pct_b",
                                 "bb_squeeze", "obv_trend", "obv_divergence",
                                 "volume_climax", "stoch_k", "stoch_d",
                                 "stoch_signal", "pivot", "pivot_s1", "pivot_r1",
                                 "volume_ratio_20d"):
                        if _ps_at.get(_atk) is not None:
                            _tech[_atk] = _ps_at[_atk]
                    if _tech:
                        _tech["interpretations"] = _compute_tech_interpretations(_tech, _ps_at)
                        _adv_tech = _tech
        except Exception:
            pass

    # ── Consensus dispersion enrichment ──
    _consensus_disp: dict[str, Any] | None = None
    if symbol:
        try:
            from ..engines.consensus_engine import fetch_consensus_signals
            _cs = fetch_consensus_signals(symbol)
            if isinstance(_cs, dict) and _cs.get("eps_dispersion") is not None:
                _consensus_disp = {
                    "eps_dispersion": _cs["eps_dispersion"],
                    "dispersion_signal": _cs.get("dispersion_signal"),
                    "consensus_conviction": _cs.get("consensus_conviction"),
                    "eps_est_high": _cs.get("eps_est_high"),
                    "eps_est_low": _cs.get("eps_est_low"),
                    "num_analysts": _cs.get("num_analysts"),
                }
        except Exception:
            pass

    # ── Superinvestor signal enrichment ──
    _superinvestor: dict[str, Any] | None = None
    if symbol:
        try:
            from ..engines.superinvestor_engine import fetch_superinvestor_signal
            _si = fetch_superinvestor_signal(symbol)
            if isinstance(_si, dict) and _si.get("has_known_holders"):
                _superinvestor = _si
        except Exception:
            pass

    # ── Supply-chain concentration enrichment (customer/supplier counterparties) ──
    _supply_chain: dict[str, Any] | None = None
    if symbol:
        try:
            from ..engines.supply_chain_engine import (
                get_concentration_summary as _get_sc_summary,
                get_latest_supply_chain as _get_sc_edges,
                SUPPLY_CHAIN_ENABLED as _SC_ON,
            )
            if _SC_ON:
                _scs = _get_sc_summary(symbol)
                if _scs:
                    _edges = _get_sc_edges(symbol) or []
                    def _party(rel):
                        return [
                            {"name": e.get("counterparty_name"), "symbol": e.get("counterparty_symbol"),
                             "concentration_pct": e.get("concentration_pct")}
                            for e in _edges if e.get("relation_type") == rel
                        ][:8]
                    _supply_chain = {
                        **_scs,
                        "customers": _party("customer"),
                        "suppliers": _party("supplier"),
                        "as_of": _edges[0].get("as_of") if _edges else None,
                    }
        except Exception:
            pass

    # ── Enrich guidance_outlook: treat "not_given" as neutral rather than unknown ──
    _guidance = (signals_best or {}).get("guidance_outlook") if isinstance(signals_best, dict) else None
    _g_label = (_guidance or {}).get("label") if isinstance(_guidance, dict) else None
    if symbol and (not _g_label or _g_label == "unknown"):
        # First check checklist, then fall back to filing_sentiment table directly
        _gd = checklist.get("guidance_direction")
        if not _gd or _gd == "unknown":
            try:
                from ..engines.filing_sentiment import fetch_filing_sentiment as _fetch_fs
                _fs_row = _fetch_fs(symbol)
                if _fs_row and isinstance(_fs_row, dict):
                    _gd = _fs_row.get("guidance_direction")
            except Exception:
                pass
        if _gd in ("not_given", "maintained"):
            if signals_best and isinstance(signals_best, dict):
                signals_best["guidance_outlook"] = {
                    "label": "neutral", "confidence": 0.30,
                    "note": "No forward guidance provided in latest filing" if _gd == "not_given"
                    else "Management maintained existing guidance",
                }
        elif _gd in ("raised", "upbeat"):
            if signals_best and isinstance(signals_best, dict):
                signals_best["guidance_outlook"] = {
                    "label": "positive", "confidence": 0.55,
                    "note": "Management raised or gave upbeat forward guidance",
                }
        elif _gd in ("lowered", "cautious"):
            if signals_best and isinstance(signals_best, dict):
                signals_best["guidance_outlook"] = {
                    "label": "negative", "confidence": 0.55,
                    "note": "Management lowered or gave cautious forward guidance",
                }

    # Phase 7.7c \u2014 surface the Phase 7.5+7.6 per-scenario payload to the
    # frontend. The Lead Analyst persists modeling_frame +
    # per_scenario_assumptions + per_scenario_method_prices +
    # per_scenario_blended_prices + reconciliation_insights to
    # checklist_json, but the previous response omitted them entirely \u2014
    # all the scenario-pipeline reasoning was invisible to the UI.
    # Surface as a single `scenario_detail` block when ANY of the keys are
    # present (graceful absence for pre-Phase-7.5 rows + ETF rows).
    scenario_detail: dict[str, Any] = {}
    for _key in (
        "modeling_frame",
        "per_scenario_assumptions",
        "per_scenario_method_prices",
        "per_scenario_blended_prices",
        "reconciliation_insights",
        # Phase L1 — narrative sensitivity drivers (business-specific
        # tornado chart on Valuation tab; distinct from sensitivity_analysis
        # which shocks generic DCF inputs).
        "narrative_sensitivity",
    ):
        _v = checklist.get(_key)
        if _v:
            scenario_detail[_key] = _v

    # Phase 3 — advisory per-scenario numeric consistency. Computed read-time
    # from the persisted per-scenario method + blended prices (backfill-free,
    # covers historical rows); attaches numeric_consistency onto each
    # per_scenario_assumptions[scen]. Never blocks — display/transparency only.
    try:
        if scenario_detail.get("per_scenario_assumptions"):
            from app.engines.scenario_consistency import attach_numeric_consistency
            attach_numeric_consistency(scenario_detail)
    except Exception as _nce:
        log.debug("numeric consistency attach failed: %s", _nce)

    # Phase 7.25/B8 — aggregate every provenance pointer the research row
    # carries into a single top-level `sources[]` array. The Research-card
    # Sources strip (apps/web/src/components/symbol/shared/CoverageFooter)
    # renders one CitationPill per entry. Each entry is {label, tooltip,
    # url?} so the frontend can treat them uniformly regardless of where
    # in the checklist the upstream data came from.
    #
    # Fall back silently on any missing input — the strip degrades
    # gracefully on legacy rows and ETFs. The aggregator takes the first
    # populated source in each category, so there's one pill per source
    # kind (filing, earnings call, segment FY, consensus, live quote).
    sources: list[dict[str, Any]] = []
    _ps = out.get("price_snapshot") if isinstance(out.get("price_snapshot"), dict) else {}

    # (a) 10-K filing evidence — grab accession from bull/adversarial items
    try:
        _champs = []
        for _coll in (checklist.get("bull_champion"), checklist.get("adversarial_challenge")):
            if isinstance(_coll, dict):
                _items = _coll.get("items") or []
                if isinstance(_items, list):
                    _champs.extend(_items)
        _acc = None
        _src_line = None
        _src_url = None
        for _it in _champs:
            if not isinstance(_it, dict):
                continue
            if _it.get("source_line") and _it.get("source_url"):
                _src_line = _it.get("source_line")
                _src_url = _it.get("source_url")
                # source_line looks like "10-K Item 1A · Accession 0000320193-25-..."
                import re as _re
                _m = _re.search(r"Accession\s+([\w-]+)", str(_src_line))
                if _m:
                    _acc = _m.group(1)
                break
        if _acc:
            sources.append({
                "label": f"10-K · {_acc}",
                "tooltip": _src_line or f"Accession {_acc}",
                "url": _src_url,
                "kind": "filing",
            })
    except Exception as _e:
        log.debug("sources[] filing aggregate failed: %s", _e)

    # (b) Sell-side consensus — analyst_count + fetched_at from
    # sell_side_meta (populated by consensus_engine when the ratings
    # pull succeeded). `ck.sell_side_pt` alone is enough to emit a
    # pill even without meta.
    try:
        _sm = (
            checklist.get("sell_side_meta")
            or checklist.get("sell_side")
            or {}
        )
        if isinstance(_sm, dict) and (_sm.get("analyst_count") or _sm.get("fetched_at")):
            _ac = _sm.get("analyst_count")
            _fa = _sm.get("fetched_at") or _sm.get("as_of")
            _provider = _sm.get("provider") or "FMP"
            _bits: list[str] = []
            if isinstance(_ac, (int, float)) and _ac:
                _bits.append(f"{int(_ac)} analysts")
            if _fa:
                _bits.append(str(_fa)[:10])
            if _provider:
                _bits.append(str(_provider))
            sources.append({
                "label": f"Street · {' · '.join(_bits[:2])}" if _bits else "Street consensus",
                "tooltip": f"Sell-side consensus from {_provider}, {_ac or '?'} analysts, as of {str(_fa or '')[:10]}",
                "url": None,
                "kind": "consensus",
            })
        elif isinstance(checklist.get("sell_side_pt"), (int, float)):
            sources.append({
                "label": "Street consensus",
                "tooltip": "Sell-side consensus target (no analyst count / as-of on record)",
                "url": None,
                "kind": "consensus",
            })
    except Exception as _e:
        log.debug("sources[] consensus aggregate failed: %s", _e)

    # (c) Transcript / earnings call — exact call_date when persisted.
    try:
        _tm = checklist.get("transcript_meta") or {}
        _call_date = _tm.get("call_date") or _tm.get("event_date")
        _quarter = _tm.get("quarter_label") or checklist.get("transcript_quarter")
        _turl = _tm.get("url")
        if _call_date or _quarter:
            _label = (
                f"Earnings call · {str(_call_date)[:10]}"
                if _call_date
                else f"Earnings call · {_quarter}"
            )
            sources.append({
                "label": _label,
                "tooltip": f"Earnings call signals extracted from the {_quarter or str(_call_date)[:10]} transcript",
                "url": _turl,
                "kind": "transcript",
            })
    except Exception as _e:
        log.debug("sources[] transcript aggregate failed: %s", _e)

    # (d) Segment data vintage — first segment_model entry's fy/fp.
    try:
        _seg = checklist.get("segment_model") or {}
        _seg_fy = _seg.get("fy") or _seg.get("fiscal_year") if isinstance(_seg, dict) else None
        _seg_fp = _seg.get("fp") or _seg.get("period") if isinstance(_seg, dict) else None
        if _seg_fy:
            sources.append({
                "label": f"Segments · {_seg_fp or 'FY'} {_seg_fy}",
                "tooltip": f"Revenue segmentation from the {_seg_fp or 'FY'} {_seg_fy} 10-K (via FMP segmentation feed)",
                "url": None,
                "kind": "segment",
            })
    except Exception as _e:
        log.debug("sources[] segment aggregate failed: %s", _e)

    # (e) Live-quote provider — from the price_snapshot written at read time.
    try:
        _src = _ps.get("source") if isinstance(_ps, dict) else None
        if isinstance(_src, str) and _src:
            sources.append({
                "label": f"Quote · {_src}",
                "tooltip": f"Live intraday price via {_src}",
                "url": None,
                "kind": "quote",
            })
    except Exception as _e:
        log.debug("sources[] quote aggregate failed: %s", _e)

    # Phase 1 — unified evidence ledger for the page-level "Sources &
    # independence" panel. Unions the evidence the scenarios actually cited
    # (per_scenario_assumptions[*].evidence_resolved) with the briefing ledger
    # blocks so the panel reflects the REAL evidence set (the stale briefing-
    # only ledger undercounted — AAPL showed 3). Flag-gated; falls back to the
    # legacy briefing ledger when off or when there's nothing to unify.
    _evidence_ledger = checklist.get("evidence_provenance")
    try:
        if os.getenv("LA_CANONICAL_LEDGER", "1").lower() in ("1", "true", "yes"):
            from app.engines.scenario_provenance import build_unified_ledger
            _unified = build_unified_ledger(checklist)
            if _unified:
                _evidence_ledger = _unified
    except Exception as _le:
        log.debug("unified evidence ledger failed: %s", _le)

    # Phase B — verifiable-identifier enrichment (read-time, deterministic).
    # Independent/market citations carried no source_url, so the only links on
    # the page were SEC filings — contradicting the "% independent" claim. Here
    # we attach the honest verifiable identifier per source (real URL for news/
    # filings; provider + as-of for sell-side/consensus/market). Lights up
    # historical rows with no re-analysis. Never blocks render.
    if _sym_for_enrich:
        try:
            from app.engines.scenario_provenance import enrich_evidence_links
            from app.db import get_engine as _ge
            _cache: dict = {}
            with _ge().connect() as _ec:
                if isinstance(scenario_detail, dict):
                    _psa = scenario_detail.get("per_scenario_assumptions")
                    if isinstance(_psa, dict):
                        for _scen in _psa.values():
                            if isinstance(_scen, dict) and _scen.get("evidence_resolved"):
                                enrich_evidence_links(_sym_for_enrich, _scen["evidence_resolved"], _ec, _cache)
                if isinstance(_evidence_ledger, dict) and _evidence_ledger.get("blocks"):
                    enrich_evidence_links(_sym_for_enrich, _evidence_ledger["blocks"], _ec, _cache)
        except Exception as _ee:
            log.debug("evidence-link enrichment failed: %s", _ee)

    # Phase L2 follow-up — fallback for force-accepted runs that dropped
    # per-scenario evidence_resolved (e.g. AAPL exhausted its 3 reconciliation
    # retries citing wrong sell-side PT values; the force-accept path bypasses
    # propose_scenarios persistence). Without this, the per-scenario "Evidence
    # & independence" panel renders only the numeric divergence callout and
    # the user sees no actual sources. Backfill from the (already enriched)
    # briefing-level ledger so the panel surfaces the real evidence the LA
    # had access to. Deterministic, lights up historical rows too, never
    # blocks render.
    try:
        if (
            isinstance(scenario_detail, dict)
            and isinstance(_evidence_ledger, dict)
            and _evidence_ledger.get("blocks")
        ):
            _psa = scenario_detail.get("per_scenario_assumptions")
            _ledger_blocks = _evidence_ledger["blocks"]
            if isinstance(_psa, dict):
                _ind_ratio = _evidence_ledger.get("independence_ratio")
                _ind_total = int(_evidence_ledger.get("total_blocks") or 0)
                _ind_indep = int(_evidence_ledger.get("independent_blocks") or 0)
                for _scen in _psa.values():
                    if not isinstance(_scen, dict):
                        continue
                    if _scen.get("evidence_resolved"):
                        continue
                    fallback = []
                    for _b in _ledger_blocks:
                        if not isinstance(_b, dict):
                            continue
                        _label = _b.get("block") or _b.get("label")
                        if not _label:
                            continue
                        fallback.append({
                            "evidence_id": None,
                            "source_line": _label,
                            "provenance_label": _label,
                            "provenance": _b.get("provenance"),
                            "source_url": _b.get("source_url"),
                            "provider": _b.get("provider"),
                            "as_of": _b.get("as_of"),
                            "source_tier": _b.get("source_tier"),
                            "trust_score": _b.get("trust_score"),
                            "_fallback_symbol_wide": True,
                        })
                    if fallback:
                        _scen["evidence_resolved"] = fallback
                        if not _scen.get("independence"):
                            _scen["independence"] = {
                                "classified": _ind_total,
                                "has_independent": _ind_indep > 0,
                                "independence_ratio": _ind_ratio if _ind_ratio is not None else 0.0,
                            }
    except Exception as _fe:
        log.debug("scenario evidence symbol-wide fallback failed: %s", _fe)

    # ── Evidence Ledger v2 — rich per-claim source cards grouped into the
    # three reader-facing buckets. Present only on rows analyzed with
    # EVIDENCE_LEDGER_V2_ENABLED=1; null on legacy rows (the frontend falls
    # back to the legacy SourcesIndependencePanel pills + citation pool).
    # Every label runs through friendly_labels so no internal jargon leaks.
    evidence_v2: list[dict[str, Any]] | None = None
    evidence_buckets: dict[str, Any] | None = None
    try:
        _raw_ledger = checklist.get("evidence_ledger_v2")
        if isinstance(_raw_ledger, list) and _raw_ledger:
            from app.engines.evidence_ledger import shape_ledger_for_reader as _shape_ledger
            _shaped = _shape_ledger(_raw_ledger)
            evidence_v2 = _shaped["evidence"]
            evidence_buckets = _shaped["evidence_buckets"]
    except Exception as _ev2e:
        log.debug("evidence_ledger_v2 shaping failed: %s", _ev2e)

    # Return the same dual channel blocks, plus preserve raw checklist_json
    return {
        "research": out,  # keep your existing shape expectation compatible
        "facts": {
            "availability": facts_availability,
            "signals_facts": signals_facts,
            "signals_merged": signals_merged,
            "series": facts_series,
        },
        "narrative": {
            "summary": out.get("insight") or out.get("explanation_short") or out.get("thesis"),
            "thesis": out.get("thesis"),
            "risks": out.get("risks"),
            "quotes": quotes,
            "catalysts": catalysts,
            "red_flags": red_flags,
            "bull_cases": bull_cases,
            "bear_cases": bear_cases,
            "base_cases": base_cases,
            # Phase 7.26/D4 — inline citation bibliography used by
            # CitedProse (D5) to render numbered superscripts + a
            # "Sources" bibliography under the thesis paragraph. Empty
            # list on legacy rows / ETFs.
            "citations": checklist.get("citations") or [],
        },
        "signals": signals_best,
        "price_snapshot": out.get("price_snapshot"),
        "target_range": out.get("target_range"),
        "upside_pct": out.get("upside_pct"),
        "why_now": out.get("why_now"),
        "scenarios": scenarios,
        "scenario_detail": scenario_detail or None,
        # Briefing-level evidence-independence ledger (evidence_provenance.py):
        # the source-class mix + independence ratio behind the whole analysis.
        # Powers the page-level "Sources & independence" panel. null on rows
        # that predate the ledger / ETFs.
        "evidence_provenance": _evidence_ledger,
        # Evidence Ledger v2 — rich per-claim source cards (excerpt / datapoint
        # / source name / as-of / working deep link) + the three reader-facing
        # buckets. null on legacy rows → frontend uses the legacy panel.
        "evidence": evidence_v2,
        "evidence_buckets": evidence_buckets,
        # Additive view↔target divergence flag (e.g. NEUTRAL with large
        # probability-weighted upside). null when consistent. The view is never
        # flipped; this only surfaces the tension for transparency.
        "view_target_divergence": checklist.get("view_target_divergence"),
        # Phase 4 — probability trail (base rate → analyst tilt → cited
        # evidence). Advisory; null on rows that predate it.
        "probability_trail": checklist.get("probability_trail"),
        # Phase X — Monte Carlo price distribution, attached either at
        # persist_verdict time (new LA rows) or lazily by get_research
        # (legacy rows). null on ETFs / pre-Phase-7.5 / insufficient inputs.
        "price_distribution": (
            (out.get("checklist_json") or {}).get("price_distribution")
            if isinstance(out.get("checklist_json"), dict)
            else None
        ),
        "monitoring": monitoring,
        "scorecard": scorecard,
        "forensic": forensic,
        "valuation": valuation,
        "debate": debate,
        "sources": sources,
        "consensus_dispersion": _consensus_disp,
        "superinvestor": _superinvestor,
        "advanced_technicals": _adv_tech,
        "supply_chain": _supply_chain,
    }


# -------------------------
# Screener routes
# -------------------------
def _build_screener_config_for_region(region: str | None, user_id: str | None = None) -> dict[str, Any] | None:
    if not region:
        return None
    config = get_active_config_db(user_id=user_id, region=region)
    config["region"] = region
    return config


@router.get("/screener/config")
def get_screener_config(user_id: str = Depends(get_authenticated_user_id)):
    config = get_active_config_db(user_id=user_id)
    return {"config": config}


@router.post("/screener/config")
def update_screener_config(config: ScreenerConfig, user_id: str = Depends(get_authenticated_user_id)):
    row = set_active_config_db(config.model_dump(), user_id=user_id)
    return {"ok": True, "message": "Strategy updated.", "config": row}


@router.post("/screener/discovery", dependencies=[Depends(require_api_key)])
async def trigger_discovery(background_tasks: BackgroundTasks, region: str | None = None):
    # Backward-compatible alias. Prefer /engines/discovery/run.
    background_tasks.add_task(discovery_task, region=region)
    return {
        "ok": True,
        "message": "Discovery started (refreshing candidates).",
        "region": region or "us",
        "alias_of": "/engines/discovery/run",
    }


@router.post("/screener/hybrid-run")
async def trigger_hybrid_run(
    background_tasks: BackgroundTasks,
    mode: str | None = None,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    # Backward-compatible alias. Prefer /engines/screener/run.
    existing = _latest_running_screener_run(region=region, user_id=user_id)
    if existing:
        return {
            "ok": True,
            "message": "Screener already running.",
            "mode": mode,
            "region": region or "us",
            "alias_of": "/engines/screener/run",
            "run": serialize_row(existing),
        }
    config = _build_screener_config_for_region(region, user_id=user_id)
    background_tasks.add_task(run_hybrid_screener_configurable, config=config, mode=mode, user_id=user_id)
    return {
        "ok": True,
        "message": "Hybrid screening started.",
        "mode": mode,
        "region": region or "us",
        "alias_of": "/engines/screener/run",
    }


@router.post("/discovery/run", dependencies=[Depends(require_api_key)])
async def discovery_run(background_tasks: BackgroundTasks, region: str | None = None):
    """
    Step 1: refresh/prepare discovery candidates for the selected region.
    """
    background_tasks.add_task(discovery_task, region=region)
    return {
        "ok": True,
        "step": "discovery",
        "message": "Discovery step started.",
        "region": region or "us",
    }


@router.get("/discovery/latest-meta")
def discovery_latest_meta(region: str | None = None):
    return {"meta": serialize_row(_latest_discovery_meta(region=region))}


@router.post("/screener/run")
async def screener_run(
    background_tasks: BackgroundTasks,
    mode: str | None = None,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """
    Step 2: run hybrid screening and ranking.
    """
    existing = _latest_running_screener_run(region=region, user_id=user_id)
    if existing:
        return {
            "ok": True,
            "step": "screener",
            "message": "Screener already running.",
            "mode": mode,
            "region": region or "us",
            "run": serialize_row(existing),
        }
    config = _build_screener_config_for_region(region, user_id=user_id)
    background_tasks.add_task(run_hybrid_screener_configurable, config=config, mode=mode, user_id=user_id)
    return {
        "ok": True,
        "step": "screener",
        "message": "Screener step started.",
        "mode": mode,
        "region": region or "us",
    }


# ── Reanalysis manual-gate queue (2026-05-24) ───────────────────────────────
# Event-driven reanalysis + net-new-eligible crons enqueue triggered symbols
# here instead of auto-running the Lead Analyst. The founder dashboard lists
# pending candidates; an operator approves (→ durable LA job on the chosen
# model) or dismisses each.
@router.get("/ops/reanalysis-queue", dependencies=[Depends(require_api_key)])
def ops_reanalysis_queue(status: str = "pending", region: str | None = None, limit: int = 200):
    from app.engines.reanalysis_queue import list_queue
    return list_queue(status=status, region=region, limit=limit)


@router.get("/ops/llm-spend", dependencies=[Depends(require_api_key)])
def ops_llm_spend(hours: int = 24):
    """Anthropic spend breakdown by feature × model over the last `hours`,
    from the llm_usage ledger (per-call cost attribution). This is the read
    that makes previously-untracked autonomous spend visible on the dashboard."""
    from app.integrations.llm_usage import summarize_spend
    return summarize_spend(hours=hours)


@router.get("/ops/user-activity", dependencies=[Depends(require_api_key)])
def ops_user_activity(
    email: str | None = None,
    user_id: str | None = None,
    hours: int = 48,
    limit: int = 200,
):
    """Cookie-independent beta usage audit for authenticated users.

    Reads the minimal `app_user_activity` ledger written by ActivityMiddleware.
    It intentionally returns route templates and coarse geo headers only, never
    request bodies, response bodies, query strings, raw IPs, or emails from the
    activity rows themselves.
    """
    hours = max(1, min(int(hours or 48), 24 * 90))
    limit = max(1, min(int(limit or 200), 500))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    resolved_user_id = normalize_user_id(user_id) if user_id else None
    resolved_email: str | None = None

    try:
        with get_engine().connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            cutoff_param = cutoff.strftime("%Y-%m-%d %H:%M:%S") if is_sqlite else cutoff
            if email:
                row = conn.execute(
                    text(
                        """
                        SELECT id, email
                        FROM app_users
                        WHERE lower(email) = lower(:email)
                        LIMIT 1
                        """
                    ),
                    {"email": email.strip()},
                ).fetchone()
                if not row:
                    return {
                        "ok": True,
                        "email": email.strip(),
                        "user_id": None,
                        "hours": hours,
                        "count": 0,
                        "items": [],
                    }
                resolved_user_id = str(row[0])
                resolved_email = str(row[1]) if row[1] else None

            where = ["a.ts >= :cutoff"]
            params: dict[str, Any] = {"cutoff": cutoff_param, "limit": limit}
            if resolved_user_id:
                where.append("CAST(a.user_id AS TEXT) = CAST(:user_id AS TEXT)")
                params["user_id"] = resolved_user_id

            rows = conn.execute(
                text(
                    f"""
                    SELECT
                      a.ts, a.user_id, u.email, a.feature, a.route_template,
                      a.method, a.status_code, a.geo_country, a.geo_region,
                      a.geo_city, a.runtime_region, a.is_demo
                    FROM app_user_activity a
                    LEFT JOIN app_users u
                      ON CAST(a.user_id AS TEXT) = CAST(u.id AS TEXT)
                    WHERE {' AND '.join(where)}
                    ORDER BY a.ts DESC
                    LIMIT :limit
                    """
                ),
                params,
            ).fetchall()

        items = [
            {
                "ts": str(r[0]) if r[0] is not None else None,
                "user_id": str(r[1]) if r[1] is not None else None,
                "email": str(r[2]) if r[2] is not None else resolved_email,
                "feature": r[3],
                "route_template": r[4],
                "method": r[5],
                "status_code": r[6],
                "geo_country": r[7],
                "geo_region": r[8],
                "geo_city": r[9],
                "runtime_region": r[10],
                "is_demo": bool(r[11]),
            }
            for r in rows
        ]
        return {
            "ok": True,
            "email": resolved_email or (email.strip() if email else None),
            "user_id": resolved_user_id,
            "hours": hours,
            "count": len(items),
            "last_seen_at": items[0]["ts"] if items else None,
            "items": items,
        }
    except Exception as e:
        log.warning("ops_user_activity failed: %s", e)
        return {"ok": False, "error": str(e), "items": []}


@router.post("/ops/reanalysis-queue/{queue_id}/approve", dependencies=[Depends(require_api_key)])
def ops_reanalysis_approve(
    queue_id: int,
    model: str | None = None,
    provider: str | None = None,
    tier: str | None = None,
    model_override: str | None = None,
):
    """Approve a queued candidate → enqueue a Lead Analyst run.

    Back-compat: model=opus|sonnet still works. New callers should pass
    provider/tier/model_override and let the LLM registry resolve the model.
    """
    from app.engines.reanalysis_queue import approve
    return approve(
        queue_id,
        model=model,
        provider=provider,
        tier=tier,
        model_override=model_override,
        operator=_ops_user_id(),
    )


@router.post("/ops/reanalysis-queue/{queue_id}/dismiss", dependencies=[Depends(require_api_key)])
def ops_reanalysis_dismiss(queue_id: int):
    from app.engines.reanalysis_queue import dismiss
    return dismiss(queue_id, operator=_ops_user_id())


@router.post("/ops/screener/run", dependencies=[Depends(require_api_key)])
async def ops_screener_run(
    background_tasks: BackgroundTasks,
    mode: str | None = None,
    region: str | None = None,
):
    user_id = _ops_user_id()
    existing = _latest_running_screener_run(region=region, user_id=user_id)
    if existing:
        return {
            "ok": True,
            "step": "screener",
            "message": "Screener already running.",
            "mode": mode,
            "region": region or "us",
            "scope": "service",
            "run": serialize_row(existing),
        }
    config = _build_screener_config_for_region(region, user_id=user_id)
    background_tasks.add_task(run_hybrid_screener_configurable, config=config, mode=mode, user_id=user_id)
    return {
        "ok": True,
        "step": "screener",
        "message": "Screener step started.",
        "mode": mode,
        "region": region or "us",
        "scope": "service",
    }


@router.get("/screener/latest-meta")
def screener_latest_meta(region: str | None = None, user_id: str = Depends(get_authenticated_user_id)):
    engine = get_engine()
    has_region = _table_has_column("screener_runs", "region")
    has_user = _table_has_column("screener_runs", "user_id")
    with engine.connect() as conn:
        select_cols = [
            "run_ts",
            "mode",
            "mode_label",
            "status",
            "started_at",
            "completed_at",
            "rows_written",
            "universe_run_ts",
            "data_cutoff",
            "w_growth", "w_mom", "w_value", "w_quality", "w_risk",
            "rationale",
            "top_symbol", "top_name", "top_score", "top_risk_band",
            "error",
        ]
        optional_cols = [
            "symbols_total",
            "symbols_processed",
            "enrich_failures",
            "last_symbol",
            "heartbeat_at",
            "updated_at",
        ]
        for c in optional_cols:
            if _table_has_column("screener_runs", c):
                select_cols.append(c)
        if has_region:
            select_cols.insert(3, "region")
        sql = f"SELECT {', '.join(select_cols)} FROM screener_runs"
        params: dict[str, Any] = {}
        where: list[str] = []
        if region and has_region:
            where.append("region = :region")
            params["region"] = region
        if has_user:
            where.append("user_id = :user_id")
            params["user_id"] = user_id
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY started_at DESC LIMIT 1"

        meta = conn.execute(text(sql), params).mappings().first()

    shaped = serialize_row(dict(meta)) if meta else None
    if isinstance(shaped, dict):
        total = shaped.get("symbols_total")
        done = shaped.get("symbols_processed")
        try:
            total_i = int(total) if total is not None else 0
            done_i = int(done) if done is not None else 0
            if total_i > 0:
                shaped["progress_pct"] = round((max(0, min(done_i, total_i)) / float(total_i)) * 100.0, 2)
        except Exception:
            pass

    return {"meta": shaped}


@router.get("/ops/screener/latest-meta", dependencies=[Depends(require_api_key)])
def ops_screener_latest_meta(region: str | None = None):
    return screener_latest_meta(region=region, user_id=_ops_user_id())


@router.get("/ops/llm-cost", dependencies=[Depends(require_api_key)])
def ops_llm_cost(days: int = 7, region: str = "us"):
    """Phase 7.9c — aggregate `checklist_json.llm_usage` telemetry shipped
    by Phase 7.8b. Unlocks the Opus-vs-Sonnet cost-tiering decision by
    showing actual $/symbol at scale, grouped by model, across a rolling
    window of nightly runs.

    Query params:
        days (default 7)  — rolling window in days
        region (default us)

    Response shape:
        {
            "days": 7,
            "region": "us",
            "n_total": 123,
            "window_start": "2026-04-13T...",
            "by_model": {
                "claude-opus-4-8": {
                    "n_symbols": 95,
                    "total_cost_usd": 243.15,
                    "mean_cost_usd": 2.560,
                    "median_cost_usd": 2.470,
                    "p95_cost_usd": 3.850,
                    "mean_cache_hit_rate": 0.682,
                    "total_input_tokens": 12345678,
                    "total_output_tokens": 987654,
                    "total_cache_read_tokens": 23456789
                }
            }
        }

    Returns empty `by_model` when no rows carry `llm_usage` (e.g. before
    Phase 7.8b nightly runs populate it).
    """
    days = max(1, min(int(days or 7), 90))  # clamp 1..90

    from datetime import datetime, timezone, timedelta
    import json as _json

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    eng = get_engine()
    # Portable SQL (SQLite + Postgres). We pull the raw JSON then parse in
    # Python because the `checklist_json->'llm_usage'->>...` / `? 'key'`
    # operators are Postgres-only and this route runs in tests against
    # SQLite too. Filtering the candidate set by run_ts keeps the volume
    # manageable (days clamped to 90).
    raw: list = []
    try:
        with eng.connect() as conn:
            raw = conn.execute(text("""
                SELECT symbol, run_ts, checklist_json
                FROM analyst_research
                WHERE region = :reg
                  AND run_ts > :cutoff
                ORDER BY run_ts DESC
            """), {"reg": region, "cutoff": cutoff}).fetchall()
    except Exception as e:
        # Table may not exist in some environments (SQLite tests, fresh
        # install). Return empty aggregates rather than 500.
        import logging as _logging
        _logging.getLogger(__name__).debug(
            "ops_llm_cost: query failed, returning empty: %s", e,
        )
        raw = []

    by_model: dict[str, list[dict]] = {}
    by_group: dict[tuple[str, str, str, str | None], list[dict]] = {}
    for sym, run_ts, cj in raw:
        # checklist_json comes as dict (Postgres JSONB) or string (SQLite)
        if isinstance(cj, str):
            try:
                cj = _json.loads(cj)
            except Exception:
                continue
        if not isinstance(cj, dict):
            continue
        usage = cj.get("llm_usage")
        if not isinstance(usage, dict):
            continue
        mdl = usage.get("model") or "unknown"
        provider = usage.get("provider")
        if not provider:
            provider = "anthropic" if str(mdl).startswith("claude-") else ("openai" if str(mdl).startswith(("gpt-", "o")) else "unknown")
        use_case = usage.get("use_case") or "lead_analyst"
        tier = usage.get("tier")
        row = {
            "symbol": sym,
            "run_ts": run_ts,
            "cost": usage.get("estimated_cost_usd"),
            "cache_hit": usage.get("cache_hit_rate"),
            "input_toks": usage.get("input_tokens") or 0,
            "output_toks": usage.get("output_tokens") or 0,
            "cache_read": usage.get("cache_read_input_tokens") or 0,
            "cache_create": usage.get("cache_creation_input_tokens") or 0,
        }
        by_model.setdefault(mdl, []).append(row)
        by_group.setdefault((str(provider), str(use_case), str(mdl), str(tier) if tier else None), []).append(row)

    def _pct(vs: list[float], p: float) -> float | None:
        if not vs:
            return None
        sv = sorted(vs)
        idx = min(int(len(sv) * p), len(sv) - 1)
        return round(sv[idx], 3)

    def _summarize_rows(rs: list[dict]) -> dict:
        costs = [float(x["cost"]) for x in rs if x.get("cost") is not None]
        hits = [float(x["cache_hit"]) for x in rs if x.get("cache_hit") is not None]
        return {
            "n_symbols": len(rs),
            "total_cost_usd": round(sum(costs), 2) if costs else 0.0,
            "mean_cost_usd": round(sum(costs) / len(costs), 3) if costs else None,
            "median_cost_usd": _pct(costs, 0.5),
            "p95_cost_usd": _pct(costs, 0.95) if len(costs) >= 20 else None,
            "mean_cache_hit_rate": (
                round(sum(hits) / len(hits), 3) if hits else None
            ),
            "total_input_tokens": sum(
                int(x["input_toks"] or 0) for x in rs
            ),
            "total_output_tokens": sum(
                int(x["output_toks"] or 0) for x in rs
            ),
            "total_cache_read_tokens": sum(
                int(x["cache_read"] or 0) for x in rs
            ),
            "total_cache_creation_tokens": sum(
                int(x["cache_create"] or 0) for x in rs
            ),
        }

    summary: dict[str, dict] = {}
    for mdl, rs in by_model.items():
        summary[mdl] = _summarize_rows(rs)

    grouped_rows: list[dict] = []
    for (provider, use_case, mdl, tier), rs in by_group.items():
        row = _summarize_rows(rs)
        row.update({
            "provider": provider,
            "use_case": use_case,
            "model": mdl,
            "tier": tier,
        })
        grouped_rows.append(row)
    grouped_rows.sort(key=lambda r: float(r.get("total_cost_usd") or 0), reverse=True)

    return {
        "days": days,
        "region": region,
        "n_total": sum(len(rs) for rs in by_model.values()),
        "window_start": (
            datetime.now(timezone.utc) - timedelta(days=days)
        ).isoformat(),
        "by_model": summary,
        "rows": grouped_rows,
    }


@router.get("/ops/llm-judge/recent", dependencies=[Depends(require_api_key)])
def ops_llm_judge_recent(days: int = 30, region: str = "us"):
    """Phase 7.13a — aggregate llm_judge_scores (Phase 7.12c) into 7d / 30d
    averages + top movers for the founder dashboard.

    Query params:
        days (default 30)  — outer window, clamped 1..180
        region (default us)

    Response shape:
        {
            "ok": True,
            "days": 30,
            "n_scored": 120,
            "n_scored_7d": 30,
            "averages_7d": {
                "catalyst_specificity": 2.3,
                "variant_perception_depth": 2.1,
                "thesis_catalyst_chain": 2.0,
                "archetype_fit": 2.4
            },
            "averages_30d": { ... },
            "latest_run_ts": "2026-04-20T03:00:00Z",
            "top_movers": [
                {"symbol": "TSLA", "dimension": "catalyst_specificity",
                 "delta": 1, "prev": 1, "current": 2, "run_ts": "..."}
            ]
        }

    Returns `{"ok": True, "skipped": True, "reason": ...}` when the
    llm_judge_scores table is empty or missing (graceful absence —
    consistent with other eval endpoints).
    """
    from datetime import datetime, timezone, timedelta

    # Clamp explicitly so 0/negative don't fall through to the default via `or`.
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 30
    days = max(1, min(days, 180))
    now_utc = datetime.now(timezone.utc)
    cutoff_outer = (now_utc - timedelta(days=days)).isoformat()
    cutoff_7d = (now_utc - timedelta(days=7)).isoformat()

    eng = get_engine()
    rows_outer: list = []
    try:
        with eng.connect() as conn:
            rows_outer = conn.execute(text("""
                SELECT symbol, run_ts,
                       catalyst_specificity, variant_perception_depth,
                       thesis_catalyst_chain, archetype_fit
                FROM llm_judge_scores
                WHERE region = :reg
                  AND run_ts >= :cutoff
                ORDER BY run_ts DESC
                LIMIT 2000
            """), {"reg": region, "cutoff": cutoff_outer}).fetchall()
    except Exception as e:
        import logging as _logging
        _logging.getLogger(__name__).debug(
            "ops_llm_judge_recent: query failed: %s", e,
        )
        return {
            "ok": True, "skipped": True,
            "reason": "llm_judge_scores table missing or empty",
            "days": days, "n_scored": 0,
        }

    if not rows_outer:
        return {
            "ok": True, "skipped": True,
            "reason": "no rows in window",
            "days": days, "n_scored": 0,
        }

    _DIMS = (
        "catalyst_specificity",
        "variant_perception_depth",
        "thesis_catalyst_chain",
        "archetype_fit",
    )

    def _avg(rows: list, idx: int) -> float | None:
        vals = [r[idx] for r in rows if isinstance(r[idx], int)]
        if not vals:
            return None
        return round(sum(vals) / len(vals), 3)

    # 7d subset (rows_outer is DESC-sorted by run_ts → just filter)
    rows_7d = [r for r in rows_outer if str(r[1]) >= cutoff_7d]

    # _DIMS order matches SELECT column positions 2..5
    averages_30d = {d: _avg(rows_outer, i + 2) for i, d in enumerate(_DIMS)}
    averages_7d = {d: _avg(rows_7d, i + 2) for i, d in enumerate(_DIMS)}

    # Top movers: per-symbol, compare most-recent 7d score vs prior score
    # within the 30d window for each dimension. Keep the 5 largest |delta|.
    movers: list[dict] = []
    by_sym: dict[str, list] = {}
    for row in rows_outer:
        by_sym.setdefault(str(row[0]), []).append(row)
    for sym, srows in by_sym.items():
        if len(srows) < 2:
            continue
        # srows is DESC-sorted by run_ts; [0] is latest, [1] is previous
        latest, prev = srows[0], srows[1]
        for i, d in enumerate(_DIMS):
            cur = latest[i + 2]
            pr = prev[i + 2]
            if not isinstance(cur, int) or not isinstance(pr, int):
                continue
            delta = cur - pr
            if delta == 0:
                continue
            movers.append({
                "symbol": sym,
                "dimension": d,
                "delta": delta,
                "prev": pr,
                "current": cur,
                "run_ts": str(latest[1]),
            })
    movers.sort(key=lambda m: abs(m["delta"]), reverse=True)

    return {
        "ok": True,
        "days": days,
        "n_scored": len(rows_outer),
        "n_scored_7d": len(rows_7d),
        "averages_7d": averages_7d,
        "averages_30d": averages_30d,
        "latest_run_ts": str(rows_outer[0][1]) if rows_outer else None,
        "top_movers": movers[:5],
    }


@router.get("/ops/forward-pe-backtest/recent", dependencies=[Depends(require_api_key)])
def ops_forward_pe_backtest_recent(days: int = 30, region: str = "us"):
    """Phase Q8d (2026-05-13) — aggregate forward_pe_backtest_runs into
    the founder dashboard contract: mean absolute error, mean Haiku
    judge score, miss rate, error-bucket histogram, worst-offender
    table (top 10), best-rationale table (top 10).

    Returns `{ok: true, skipped: true, reason: ...}` when the table
    is empty or missing — matches the graceful-absence pattern used by
    `ops_llm_judge_recent` / `ops_pit_backtest_recent` so the
    dashboard renders an empty-state row instead of throwing.
    """
    try:
        from ..engines.forward_pe_backtest import aggregate_recent
        return aggregate_recent(days=days, region=region)
    except Exception as e:
        import logging as _logging
        _logging.getLogger(__name__).debug(
            "ops_forward_pe_backtest_recent: aggregate failed: %s", e,
        )
        return {
            "ok": True, "skipped": True,
            "reason": f"aggregate_error:{e}",
            "days": days, "n_scored": 0,
        }


@router.get("/ops/pit-backtest/recent", dependencies=[Depends(require_api_key)])
def ops_pit_backtest_recent(region: str = "us"):
    """Phase 7.14b — aggregate pit_backtest_runs into the founder dashboard
    Section 2a contract: per-method hit rate / bias / MAE at 90/180/365
    horizons + per-anchor trend data for the sparkline.

    Skipped methods (no PIT coverage yet) return `{skipped: true, reason: ...}`
    so the UI renders the honest "—" row with the reason inline.

    Response shape:
      {
        "ok": True,
        "n_observations": <total rows in window>,
        "anchors": ["2024-10-01", ...],         # sorted ASC
        "last_run_ts": "...",
        "methods": {
          "dcf": {
            "sample_size": N,
            "coverage_status": "ok" | "partial",
            "per_horizon": {
              "90":  {"hit_rate": ..., "bias": ..., "mae": ..., "n": ...},
              "180": {...},
              "365": {...}
            },
            "per_anchor": [
              {"anchor": "2024-10-01", "hit_rate_90d": 0.61, "n": 70},
              ...
            ]
          },
          "peer":        {...},
          "forward_pe":  {"skipped": true, "reason": "..."},
          "peg":         {"skipped": true, "reason": "..."},
          "consensus_pt": {"skipped": true, "reason": "..."},
        }
      }
    """
    _METHODS_ORDER = ["dcf", "peer", "forward_pe", "peg", "consensus_pt"]
    _SKIP_REASONS = {
        "forward_pe":   "consensus_estimates has <30d history",
        "peg":          "consensus_estimates has <30d history",
        "consensus_pt": "sell_side_ratings history not retained",
    }

    eng = get_engine()
    try:
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT anchor_date, symbol, method, entry_price, implied_price,
                       realized_90d_return, realized_180d_return, realized_365d_return,
                       computed_at
                FROM pit_backtest_runs
                WHERE region = :reg
                ORDER BY anchor_date ASC, symbol ASC, method ASC
            """), {"reg": region}).fetchall()
    except Exception as e:
        import logging as _logging
        _logging.getLogger(__name__).debug(
            "ops_pit_backtest_recent: query failed: %s", e,
        )
        return {
            "ok": True, "skipped": True,
            "reason": "pit_backtest_runs table missing or empty",
            "n_observations": 0,
        }

    if not rows:
        return {
            "ok": True, "skipped": True,
            "reason": "no_anchor_runs_yet",
            "n_observations": 0,
        }

    # ── Aggregate ────────────────────────────────────────────────────────────
    anchors_seen: set[str] = set()
    latest_computed_at = None

    # method → horizon → list of (implied_upside, realized_return)
    per_method_horizon: dict[str, dict[str, list[tuple[float, float]]]] = {}
    # method → anchor → list of (implied_upside, realized_90d_return)
    per_method_anchor: dict[str, dict[str, list[tuple[float, float]]]] = {}

    for row in rows:
        anchor_date = str(row[0])
        method = str(row[2])
        try:
            entry = float(row[3]) if row[3] is not None else None
            implied = float(row[4]) if row[4] is not None else None
        except (TypeError, ValueError):
            continue
        if entry is None or entry <= 0 or implied is None:
            continue
        implied_upside = (implied - entry) / entry

        anchors_seen.add(anchor_date)

        computed_at = row[8]
        if computed_at and (latest_computed_at is None or str(computed_at) > str(latest_computed_at)):
            latest_computed_at = computed_at

        r90 = row[5]
        r180 = row[6]
        r365 = row[7]

        mh = per_method_horizon.setdefault(method, {"90": [], "180": [], "365": []})
        if r90 is not None:
            mh["90"].append((implied_upside, float(r90)))
        if r180 is not None:
            mh["180"].append((implied_upside, float(r180)))
        if r365 is not None:
            mh["365"].append((implied_upside, float(r365)))

        if r90 is not None:
            ma = per_method_anchor.setdefault(method, {})
            ma.setdefault(anchor_date, []).append((implied_upside, float(r90)))

    # ── Compute per-method blocks ────────────────────────────────────────────
    def _horizon_block(pairs: list[tuple[float, float]]) -> dict:
        n = len(pairs)
        if n < 3:
            return {"hit_rate": None, "bias": None, "mae": None, "n": n}
        hits = sum(1 for iu, r in pairs if (iu >= 0) == (r >= 0))
        signed_errs = [iu - r for iu, r in pairs]
        bias = sum(signed_errs) / n
        mae = sum(abs(e) for e in signed_errs) / n
        return {
            "hit_rate": round(hits / n, 4),
            "bias": round(bias, 4),
            "mae": round(mae, 4),
            "n": n,
        }

    methods_out: dict[str, Any] = {}

    for method in _METHODS_ORDER:
        if method not in per_method_horizon:
            methods_out[method] = {
                "skipped": True,
                "reason": _SKIP_REASONS.get(method, "no PIT data yet"),
            }
            continue

        mh = per_method_horizon[method]
        sample_size = max(len(mh["90"]), len(mh["180"]), len(mh["365"]))
        # Coverage status — did this method run on every anchor?
        method_anchors = set(per_method_anchor.get(method, {}).keys())
        coverage_status = "ok" if method_anchors == anchors_seen else "partial"

        per_anchor_list = []
        for anchor in sorted(anchors_seen):
            anchor_pairs = per_method_anchor.get(method, {}).get(anchor, [])
            if not anchor_pairs:
                continue
            hits = sum(1 for iu, r in anchor_pairs if (iu >= 0) == (r >= 0))
            n = len(anchor_pairs)
            per_anchor_list.append({
                "anchor": anchor,
                "hit_rate_90d": round(hits / n, 4) if n > 0 else None,
                "n": n,
            })

        methods_out[method] = {
            "sample_size": sample_size,
            "coverage_status": coverage_status,
            "per_horizon": {
                "90":  _horizon_block(mh["90"]),
                "180": _horizon_block(mh["180"]),
                "365": _horizon_block(mh["365"]),
            },
            "per_anchor": per_anchor_list,
        }

    return {
        "ok": True,
        "n_observations": len(rows),
        "anchors": sorted(anchors_seen),
        "last_run_ts": str(latest_computed_at) if latest_computed_at else None,
        "methods": methods_out,
    }


@router.get("/ops/stale-jobs", dependencies=[Depends(require_api_key)])
def ops_stale_jobs(region: str = "us"):
    """Phase 7.15d — list cron jobs whose last successful run is older than
    the expected cadence defined in `cron_expected_cadence`.

    Response shape:
      {
        "ok": True,
        "n_stale": 2,
        "n_critical_stale": 1,
        "jobs": [
          {
            "job_name": "docloader.scheduled",
            "max_age_hours": 72,
            "is_critical": true,
            "last_run_ts": "2026-04-19T02:00:00Z",
            "age_hours": 41.3,
            "description": "SEC filings ingestion ..."
          },
          ...
        ]
      }

    Empty `jobs` array means all expected crons are within cadence.
    Dashboard status-strip pill reads `n_critical_stale` for the red/
    green toggle.
    """
    from datetime import datetime, timezone
    eng = get_engine()
    now_utc = datetime.now(timezone.utc)

    try:
        with eng.connect() as conn:
            cadence_rows = conn.execute(text("""
                SELECT job_name, region, max_age_hours, is_critical, description
                FROM cron_expected_cadence
                WHERE region = :region
            """), {"region": region}).mappings().all()

            # Latest run per job_name
            latest_rows = conn.execute(text("""
                SELECT job_name, MAX(created_at) AS last_run
                FROM engine_run_state
                GROUP BY job_name
            """)).mappings().all()
    except Exception as e:
        import logging as _logging
        _logging.getLogger(__name__).debug(
            "ops_stale_jobs: query failed: %s", e,
        )
        return {
            "ok": True, "skipped": True,
            "reason": "cron_expected_cadence or engine_run_state unavailable",
            "n_stale": 0, "n_critical_stale": 0, "jobs": [],
        }

    latest_by_job: dict[str, datetime] = {}
    for r in latest_rows:
        jn = r.get("job_name")
        lr = r.get("last_run")
        if not jn or lr is None:
            continue
        if isinstance(lr, str):
            try:
                lr = datetime.fromisoformat(lr.replace("Z", "+00:00"))
            except Exception:
                continue
        if not isinstance(lr, datetime):
            continue
        if lr.tzinfo is None:
            lr = lr.replace(tzinfo=timezone.utc)
        latest_by_job[str(jn)] = lr

    stale: list[dict] = []
    for row in cadence_rows:
        jn = str(row["job_name"])
        max_h = int(row["max_age_hours"] or 0)
        is_crit = bool(row["is_critical"])
        desc = row.get("description") or ""

        last_run = latest_by_job.get(jn)
        if last_run is None:
            # Job never recorded any run → count as stale if critical
            stale.append({
                "job_name": jn,
                "max_age_hours": max_h,
                "is_critical": is_crit,
                "last_run_ts": None,
                "age_hours": None,
                "description": desc,
            })
            continue

        age_s = (now_utc - last_run).total_seconds()
        age_h = age_s / 3600.0
        if age_h > max_h:
            stale.append({
                "job_name": jn,
                "max_age_hours": max_h,
                "is_critical": is_crit,
                "last_run_ts": last_run.isoformat(),
                "age_hours": round(age_h, 1),
                "description": desc,
            })

    # Sort: critical first, then age DESC
    stale.sort(key=lambda s: (not s["is_critical"], -(s["age_hours"] or 1e9)))

    return {
        "ok": True,
        "n_stale": len(stale),
        "n_critical_stale": sum(1 for s in stale if s["is_critical"]),
        "jobs": stale,
    }


@router.get("/ops/covered-universe", dependencies=[Depends(require_api_key)])
def ops_covered_universe(region: str = "us"):
    """Phase 7.16d — canonical covered universe surface.

    Returns the full get_covered_universe() dict so the founder dashboard
    can show held / opportunities / recently_researched counts + the
    overlap stats. Includes `held_fresh_pct` for a top-level refresh
    health score on the held cohort specifically.

    Response shape matches `covered_universe.get_covered_universe()` with
    an added `held_fresh_pct` field computed across critical sources
    (price, consensus, ratings, technical).
    """
    try:
        from ..engines.covered_universe import get_covered_universe
        from datetime import datetime, timezone, timedelta
        cov = get_covered_universe(region=region)
    except Exception as e:
        import logging as _logging
        _logging.getLogger(__name__).debug(
            "ops_covered_universe: get_covered_universe failed: %s", e,
        )
        return {
            "ok": False, "skipped": True,
            "reason": f"get_covered_universe_failed: {e}",
            "held": [], "opportunities": [], "recently_researched": [], "all": [],
        }

    # ── held_fresh_pct: of (held × critical_sources), what fraction are
    #    still within their max_age threshold? Gives a single-number health.
    critical_sources = ["price", "consensus", "ratings", "technical"]
    held_fresh_pct: float | None = None
    n_failing_held: int = 0

    if cov["held"]:
        try:
            from ..engines.symbol_priority import FRESHNESS_HOURS
            eng = get_engine()
            now = datetime.now(timezone.utc)
            total_checks = 0
            fresh_checks = 0
            failing_symbols: set = set()
            with eng.connect() as conn:
                # Single query for all (symbol, source) combos we care about.
                held_set_sql = ", ".join(f":s{i}" for i in range(len(cov["held"])))
                src_set_sql = ", ".join(f":src{i}" for i in range(len(critical_sources)))
                params: dict = {"region": region}
                for i, s in enumerate(cov["held"]):
                    params[f"s{i}"] = s
                for i, s in enumerate(critical_sources):
                    params[f"src{i}"] = s
                rows = conn.execute(text(f"""
                    SELECT symbol, source, last_refreshed,
                           COALESCE(consecutive_failures, 0) AS cf
                    FROM data_freshness
                    WHERE symbol IN ({held_set_sql})
                      AND source IN ({src_set_sql})
                      AND region = :region
                """), params).fetchall()

                # Build a (symbol, source) → (last_refreshed, consecutive_failures) map
                by_key: dict = {}
                for r in rows:
                    by_key[(str(r[0]).upper(), str(r[1]))] = (r[2], int(r[3] or 0))

                for sym in cov["held"]:
                    for src in critical_sources:
                        max_h = FRESHNESS_HOURS.get(src, 24)
                        cutoff = now - timedelta(hours=max_h)
                        total_checks += 1
                        last, cf = by_key.get((sym.upper(), src), (None, 0))
                        if cf >= 5:
                            failing_symbols.add(sym)
                        if last is not None:
                            if isinstance(last, str):
                                try:
                                    last = datetime.fromisoformat(last.replace("Z", "+00:00"))
                                except Exception:
                                    last = None
                            if last is not None and (last.tzinfo is None or True):
                                if last.tzinfo is None:
                                    last = last.replace(tzinfo=timezone.utc)
                                if last >= cutoff:
                                    fresh_checks += 1

            if total_checks > 0:
                held_fresh_pct = round(100 * fresh_checks / total_checks, 1)
            n_failing_held = len(failing_symbols)
        except Exception as e:
            import logging as _logging
            _logging.getLogger(__name__).debug(
                "ops_covered_universe: held_fresh_pct calc failed: %s", e,
            )

    return {
        "ok": True,
        **cov,
        "held_fresh_pct": held_fresh_pct,
        "n_failing_held": n_failing_held,
        "critical_sources": critical_sources,
    }


@router.get("/screener/status")
async def get_screener_status(region: str | None = None):
    engine = get_engine()
    region_filter = _discovery_region_filter_sql(region) if region else ""
    with engine.connect() as conn:
        count = conn.execute(
            text(
                f"""
                SELECT COUNT(*)
                FROM screen_universe
                WHERE symbol IS NOT NULL AND symbol <> ''
                {region_filter}
                """
            )
        ).scalar()
    return {"region": region or "all", "universe_count": count or 0}


@router.get("/screener/latest")
def screener_latest(limit: int = 50, region: str | None = None, user_id: str = Depends(get_authenticated_user_id)):
    engine = get_engine()
    has_run_region = _table_has_column("screener_runs", "region")
    has_res_region = _table_has_column("screen_results", "region")
    has_run_user = _table_has_column("screener_runs", "user_id")
    has_res_user = _table_has_column("screen_results", "user_id")
    with engine.connect() as conn:
        sql = """
            SELECT run_ts
            FROM screener_runs
            WHERE status='complete'
        """
        params: dict[str, Any] = {}
        if region and has_run_region:
            sql += " AND region = :region"
            params["region"] = region
        if has_run_user:
            sql += " AND user_id = :user_id"
            params["user_id"] = user_id
        sql += " ORDER BY started_at DESC LIMIT 1"

        meta = conn.execute(text(sql), params).mappings().first()

        run_ts = meta["run_ts"] if meta and meta.get("run_ts") else None
        if not run_ts:
            fsql = "SELECT MAX(run_ts) AS run_ts FROM screen_results"
            fparams: dict[str, Any] = {}
            where: list[str] = []
            if region and has_res_region:
                where.append("region = :region")
                fparams["region"] = region
            if has_res_user:
                where.append("user_id = :user_id")
                fparams["user_id"] = user_id
            if where:
                fsql += " WHERE " + " AND ".join(where)
            fallback = conn.execute(text(fsql), fparams).mappings().first()
            run_ts = fallback["run_ts"] if fallback and fallback.get("run_ts") else None

        if not run_ts:
            return {"count": 0, "results": []}

        rsql = """
            SELECT *
            FROM screen_results
            WHERE run_ts = :run_ts
        """
        rparams: dict[str, Any] = {"run_ts": run_ts, "limit": int(limit)}
        if region and has_res_region:
            rsql += " AND region = :region"
            rparams["region"] = region
        if has_res_user:
            rsql += " AND user_id = :user_id"
            rparams["user_id"] = user_id
        rsql += " ORDER BY score_total DESC LIMIT :limit"

        rows = conn.execute(text(rsql), rparams).mappings().all()

    return {"count": len(rows), "results": [serialize_row(dict(r)) for r in rows]}


@router.get("/symbol-lookup")
def symbol_lookup(
    q: str = Query(..., min_length=1, description="Ticker or company name"),
    region: str | None = None,
    limit: int = Query(8, ge=1, le=25),
):
    """
    Region-aware symbol lookup over configured universe tables.
    Used by UI quick lookup so symbols outside the current shortlist (e.g., NFLX)
    can still open detailed research.
    """
    query = q.strip()
    if not query:
        return {"count": 0, "results": []}

    table = _universe_table_for_region(region)
    params = {
        "q_upper": query.upper(),
        "q_like": f"%{query}%",
        "q_prefix": f"{query}%",
        "limit": int(limit),
    }
    sql = text(
        f"""
        WITH ranked AS (
            SELECT
                symbol,
                name,
                CASE
                    WHEN UPPER(symbol) = :q_upper THEN 0
                    WHEN UPPER(symbol) LIKE UPPER(:q_prefix) THEN 1
                    WHEN UPPER(COALESCE(name, '')) = :q_upper THEN 2
                    WHEN UPPER(COALESCE(name, '')) LIKE UPPER(:q_prefix) THEN 3
                    WHEN UPPER(COALESCE(name, '')) LIKE UPPER(:q_like) THEN 4
                    ELSE 5
                END AS rank_bucket
            FROM {table}
            WHERE UPPER(symbol) = :q_upper
               OR UPPER(symbol) LIKE UPPER(:q_prefix)
               OR UPPER(COALESCE(name, '')) LIKE UPPER(:q_like)
        )
        SELECT symbol, name
        FROM ranked
        ORDER BY rank_bucket ASC, symbol ASC
        LIMIT :limit
        """
    )
    with get_engine().connect() as conn:
        rows = conn.execute(sql, params).mappings().all()

    out = [
        {"symbol": str(r.get("symbol") or "").upper(), "name": r.get("name"), "source": table}
        for r in rows
        if r.get("symbol")
    ]
    return {"count": len(out), "results": out}


# -------------------------
# Doc Loader routes
# -------------------------
@router.post("/doc-loader/run", dependencies=[Depends(require_api_key)])
async def doc_loader_run(background_tasks: BackgroundTasks, req: DocLoaderRunReq, region: str | None = None):
    if not get_doc_ingestion_enabled():
        return {
            "ok": False,
            "message": "Doc ingestion is disabled by toggle.",
            "ingestion_enabled": False,
            "limit": req.limit,
            "target_run_ts": req.target_run_ts,
            "mode": req.mode,
            "region": region or "us",
        }

    running = _latest_running_run_for("docloader.run_latest")
    if running:
        return {
            "ok": False,
            "message": "Doc loader already running.",
            "region": region or "us",
            "limit": req.limit,
            "target_run_ts": req.target_run_ts,
            "mode": req.mode,
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
        }

    state = queue.submit(
        job_name="docloader.run_latest",
        payload={"limit": req.limit, "target_run_ts": req.target_run_ts, "mode": req.mode, "region": region},
        max_attempts=2,
        fn=lambda: run_doc_loader_latest(req.limit, req.target_run_ts, region, req.mode),
    )
    return {
        "ok": True,
        "message": "Doc loader started.",
        "limit": req.limit,
        "target_run_ts": req.target_run_ts,
        "mode": req.mode,
        "region": region or "us",
        "run_id": state.run_id,
        "run_status": state.status,
    }


@router.get("/doc-loader/config")
def doc_loader_config():
    return {"enabled": bool(get_doc_ingestion_enabled())}


@router.post("/doc-loader/config")
def doc_loader_set_config(req: DocIngestionToggleReq):
    row = set_doc_ingestion_enabled(req.enabled)
    return {"ok": True, "config": serialize_row(row)}


@router.get("/doc-loader/latest-meta")
def doc_loader_latest_meta():
    meta = get_docloader_latest_meta()
    return {"meta": serialize_row(meta) if meta else None}


@router.post("/ops/doc-loader/bulk-facts/run", dependencies=[Depends(require_api_key)])
def ops_doc_loader_bulk_facts_run(req: DocLoaderBulkFactsReq, region: str | None = None):
    running = _latest_running_run_for("docloader.bulk_facts_baseline")
    if running:
        return {
            "ok": False,
            "message": "Doc loader bulk-facts baseline already running.",
            "region": region or "us",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
        }

    reg = (region or "us").strip().lower() or "us"
    payload = {"region": reg, "limit_symbols": req.limit_symbols, "target_run_ts": req.target_run_ts}
    state = queue.submit(
        job_name="docloader.bulk_facts_baseline",
        payload=payload,
        max_attempts=2,
        fn=lambda: run_doc_loader_bulk_facts_baseline(
            region=reg,
            limit_symbols=req.limit_symbols,
            target_run_ts=req.target_run_ts,
        ),
    )
    return {
        "ok": True,
        "message": "Doc loader bulk-facts baseline started.",
        "run_id": state.run_id,
        "run_status": state.status,
        **payload,
    }


@router.get("/ops/doc-loader/bulk-facts/latest-meta", dependencies=[Depends(require_api_key)])
def ops_doc_loader_bulk_facts_latest_meta():
    meta = get_docloader_bulk_facts_latest_meta()
    return {"meta": serialize_row(meta) if meta else None}


@router.get("/doc-loader/coverage")
def doc_loader_coverage(limit: int = 50, region: str | None = None):
    resp = get_doc_coverage_top_screener(limit=int(limit), region=region)
    if not resp.get("ok"):
        raise HTTPException(status_code=400, detail=resp.get("error") or "coverage failed")
    return serialize_row(resp)


@router.post("/doc-loader/backfill-embeddings")
async def doc_loader_backfill_embeddings(
    background_tasks: BackgroundTasks,
    req: DocLoaderBackfillReq,
):
    background_tasks.add_task(
        backfill_doc_embeddings,
        target_run_ts=req.target_run_ts,
        batch=req.batch,
    )
    return {
        "ok": True,
        "message": "Embedding backfill started.",
        "batch": req.batch,
        "target_run_ts": req.target_run_ts,
    }


# -------------------------
# Ops migration/backfill routes
# -------------------------
@router.post("/ops/baseline/capture", dependencies=[Depends(require_api_key)])
def ops_baseline_capture(req: OpsBaselineCaptureReq):
    region = (req.region or "us").strip().lower() or "us"
    summary = ops_summary(region=region)
    ingestion_status = compute_doc_ingestion_status(
        region=region,
        top_n=req.top_n,
        sample_missing=req.sample_missing,
    )
    if isinstance(summary, dict):
        summary["doc_ingestion_status"] = ingestion_status
    doc_meta = summary.get("docloader_meta") if isinstance(summary, dict) else {}
    doc_tunables = doc_meta.get("tunables") if isinstance(doc_meta, dict) else {}
    tunables = {
        "docloader_tunables": doc_tunables if isinstance(doc_tunables, dict) else {},
        "ops_config": summary.get("ops_config") if isinstance(summary, dict) else {},
        "capture": {
            "top_n": req.top_n,
            "sample_missing": int(req.sample_missing or 25),
        },
    }
    baseline = capture_ops_baseline(
        user_id=_ops_user_id(),
        region=region,
        summary=summary if isinstance(summary, dict) else {},
        tunables=tunables,
        notes=req.notes,
    )
    return {"ok": True, "baseline": serialize_row(baseline)}


@router.get("/ops/baseline/latest", dependencies=[Depends(require_api_key)])
def ops_baseline_latest(region: str | None = None):
    baseline = get_latest_ops_baseline(user_id=_ops_user_id(), region=region)
    return {"baseline": serialize_row(baseline) if baseline else None}


@router.get("/ops/doc-loader/ingestion-status", dependencies=[Depends(require_api_key)])
def ops_doc_loader_ingestion_status(
    region: str | None = None,
    top_n: int | None = None,
    sample_missing: int = 25,
):
    status = compute_doc_ingestion_status(
        region=region,
        top_n=top_n,
        sample_missing=sample_missing,
    )
    return {"status": serialize_row(status)}


@router.post("/ops/doc-loader/object-store-backfill/run", dependencies=[Depends(require_api_key)])
def ops_doc_loader_object_store_backfill_run(req: DocObjectStoreBackfillReq):
    running = _latest_running_run_for("docloader.object_store_backfill")
    if running:
        return {
            "ok": False,
            "message": "Doc object-store backfill already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
        }

    payload = {
        "limit": req.limit,
        "batch_size": req.batch_size,
        "trim_db_content": req.trim_db_content,
    }
    state = queue.submit(
        job_name="docloader.object_store_backfill",
        payload=payload,
        max_attempts=2,
        fn=lambda: run_doc_object_store_backfill(
            limit=req.limit,
            batch_size=req.batch_size,
            trim_db_content=req.trim_db_content,
        ),
    )
    return {
        "ok": True,
        "message": "Doc object-store backfill started.",
        "run_id": state.run_id,
        "run_status": state.status,
        **payload,
    }


@router.get("/ops/doc-loader/object-store-backfill/latest-meta", dependencies=[Depends(require_api_key)])
def ops_doc_loader_object_store_backfill_latest_meta():
    meta = get_doc_object_store_backfill_latest_meta()
    return {"meta": serialize_row(meta) if meta else None}


@router.post("/ops/analyst/packets-backfill/run", dependencies=[Depends(require_api_key)])
def ops_analyst_packets_backfill_run(req: AnalystPacketsBackfillReq):
    running = _latest_running_run_for("analyst.packets_backfill")
    if running:
        return {
            "ok": False,
            "message": "Analyst packets backfill already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
        }

    payload = {
        "limit": req.limit,
        "batch_size": req.batch_size,
        "filter_user_id": req.filter_user_id,
        "filter_region": req.filter_region,
    }
    state = queue.submit(
        job_name="analyst.packets_backfill",
        payload=payload,
        max_attempts=2,
        fn=lambda: run_analysis_packets_backfill(
            limit=req.limit,
            batch_size=req.batch_size,
            filter_user_id=req.filter_user_id,
            filter_region=req.filter_region,
        ),
    )
    return {
        "ok": True,
        "message": "Analyst packets backfill started.",
        "run_id": state.run_id,
        "run_status": state.status,
        **payload,
    }


@router.get("/ops/analyst/packets-backfill/latest-meta", dependencies=[Depends(require_api_key)])
def ops_analyst_packets_backfill_latest_meta():
    meta = get_packets_backfill_latest_meta()
    return {"meta": serialize_row(meta) if meta else None}


@router.post("/ops/shared-research/packets-history-backfill/run", dependencies=[Depends(require_api_key)])
def ops_shared_packets_history_backfill_run(req: SharedPacketsHistoryBackfillReq):
    running = _latest_running_run_for("shared.symbol_packets.history_backfill")
    if running:
        return {
            "ok": False,
            "message": "Shared packet history backfill already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
        }
    payload = {
        "limit": req.limit,
        "batch_size": req.batch_size,
        "filter_region": req.filter_region,
        "start_run_ts": req.start_run_ts,
        "end_run_ts": req.end_run_ts,
        "include_user_recommendations": bool(req.include_user_recommendations),
    }
    state = queue.submit(
        job_name="shared.symbol_packets.history_backfill",
        payload=payload,
        max_attempts=1,
        fn=lambda: run_shared_symbol_packets_history_backfill(
            limit=req.limit,
            batch_size=req.batch_size,
            filter_region=req.filter_region,
            start_run_ts=req.start_run_ts,
            end_run_ts=req.end_run_ts,
            include_user_recommendations=bool(req.include_user_recommendations),
        ),
    )
    return {
        "ok": True,
        "message": "Shared packet history backfill started.",
        "run_id": state.run_id,
        "run_status": state.status,
        **payload,
    }


@router.post("/ops/user/recommendations/history-backfill/run", dependencies=[Depends(require_api_key)])
def ops_user_recommendations_history_backfill_run(
    req: UserRecommendationsBackfillReq,
    region: str | None = None,
):
    running = _latest_running_run_for("user.recommendations.backfill")
    if running:
        return {
            "ok": False,
            "message": "User recommendations history backfill already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
        }
    reg = (region or "us").strip().lower() or "us"
    payload = {
        "region": reg,
        "user_ids": req.user_ids,
        "days": int(req.days or 240),
        "day_step": int(req.day_step or 2),
        "candidate_limit": int(req.candidate_limit or 120),
        "recommendation_limit": int(req.recommendation_limit or 12),
        "run_gate": bool(req.run_gate),
        "confidence_model_version": req.confidence_model_version,
    }
    state = queue.submit(
        job_name="user.recommendations.backfill",
        payload=payload,
        max_attempts=1,
        fn=lambda: run_user_recommendations_history_backfill(
            region=reg,
            user_ids=req.user_ids,
            days=int(req.days or 240),
            day_step=int(req.day_step or 2),
            candidate_limit=int(req.candidate_limit or 120),
            recommendation_limit=int(req.recommendation_limit or 12),
            run_gate=bool(req.run_gate),
            confidence_model_version=req.confidence_model_version,
        ),
    )
    return {
        "ok": True,
        "message": "User recommendations history backfill started.",
        "run_id": state.run_id,
        "run_status": state.status,
        **payload,
    }


@router.post("/ops/market-data/sync/run", dependencies=[Depends(require_api_key)])
def ops_market_data_sync_run(req: MarketDataSyncReq, region: str | None = None):
    running = _latest_running_run_for("market_data.sync_prices")
    if running:
        return {
            "ok": False,
            "message": "Market-data sync already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
        }

    reg = (region or "us").strip().lower() or "us"
    payload = {
        "region": reg,
        "limit_symbols": req.limit_symbols,
        "batch_size": req.batch_size,
        "lookback_days": req.lookback_days,
        "force_refresh": req.force_refresh,
    }
    state = queue.submit(
        job_name="market_data.sync_prices",
        payload=payload,
        max_attempts=2,
        fn=lambda: run_market_price_sync(
            region=reg,
            limit_symbols=req.limit_symbols,
            batch_size=req.batch_size,
            lookback_days=req.lookback_days,
            force_refresh=req.force_refresh,
        ),
    )
    return {
        "ok": True,
        "message": "Market-data sync started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
        **payload,
    }


@router.post("/ops/market-data/symbols/backfill", dependencies=[Depends(require_api_key)])
def ops_market_data_symbols_backfill(req: SymbolPriceBackfillReq, region: str | None = None):
    """Fetch price history for all symbols appearing in user_recommendations
    for the given user_ids (+ any explicit symbols list).  Targets market_price_daily
    gaps for eval cohorts whose symbols are not yet in screen_universe.
    """
    reg = (region or "us").strip().lower() or "us"
    payload = {
        "region": reg,
        "user_ids": req.user_ids,
        "symbols": req.symbols,
        "lookback_days": req.lookback_days,
        "force_refresh": req.force_refresh,
    }
    state = queue.submit(
        job_name="market_data.symbols_backfill",
        payload=payload,
        max_attempts=1,
        fn=lambda: run_targeted_symbol_price_backfill(
            user_ids=req.user_ids,
            symbols=req.symbols,
            region=reg,
            lookback_days=req.lookback_days,
            force_refresh=req.force_refresh,
        ),
    )
    return {
        "ok": True,
        "message": "Symbol price backfill queued.",
        "run_id": state.run_id,
        "run_status": state.status,
        **payload,
    }


@router.get("/ops/market-data/sync/latest-meta", dependencies=[Depends(require_api_key)])
def ops_market_data_sync_latest_meta():
    meta = get_market_price_sync_latest_meta()
    return {"meta": serialize_row(meta) if meta else None}


@router.post("/ops/shared-data/refresh", dependencies=[Depends(require_api_key)])
def ops_shared_data_refresh(
    req: SharedDataRefreshReq,
    region: str | None = None,
):
    running = _latest_running_run_for("shared_data.refresh")
    if running:
        return {
            "ok": False,
            "message": "Shared-data refresh already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
            "scope": "service",
        }

    reg = (region or "us").strip().lower() or "us"
    payload = {
        "region": reg,
        "discovery": bool(req.discovery),
        "docloader_bulk_facts": bool(req.docloader_bulk_facts),
        "docloader": bool(req.docloader),
        "market_data_sync": bool(req.market_data_sync),
        "doc_limit": req.doc_limit,
        "target_run_ts": req.target_run_ts,
        "doc_mode": req.doc_mode,
        "bulk_limit_symbols": req.bulk_limit_symbols,
        "market_limit_symbols": req.market_limit_symbols,
        "market_batch_size": req.market_batch_size,
        "market_lookback_days": req.market_lookback_days,
        "market_force_refresh": bool(req.market_force_refresh),
    }
    state = queue.submit(
        job_name="shared_data.refresh",
        payload=payload,
        max_attempts=2,
        fn=lambda: run_shared_data_refresh(
            region=reg,
            discovery=bool(req.discovery),
            docloader_bulk_facts=bool(req.docloader_bulk_facts),
            docloader=bool(req.docloader),
            market_data_sync=bool(req.market_data_sync),
            doc_limit=req.doc_limit,
            target_run_ts=req.target_run_ts,
            doc_mode=req.doc_mode,
            bulk_limit_symbols=req.bulk_limit_symbols,
            market_limit_symbols=req.market_limit_symbols,
            market_batch_size=req.market_batch_size,
            market_lookback_days=req.market_lookback_days,
            market_force_refresh=bool(req.market_force_refresh),
        ),
    )
    return {
        "ok": True,
        "message": "Shared-data refresh started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
        **payload,
    }


@router.post("/ops/shared-analyst/refresh", dependencies=[Depends(require_api_key)])
def ops_shared_analyst_refresh(
    req: SharedAnalystRefreshReq,
    region: str | None = None,
):
    running = _latest_running_run_for("shared_analyst.refresh")
    if running:
        return {
            "ok": False,
            "message": "Shared-analyst refresh already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
            "scope": "service",
        }

    user_id = _ops_user_id()
    reg = (region or "us").strip().lower() or "us"
    effective_limit = req.process_limit if req.process_limit is not None else req.top_n
    payload = {
        "region": reg,
        "user_id": user_id,
        "top_n": req.top_n,
        "process_limit": effective_limit,
        "ideas_limit": req.ideas_limit,
        "valuation_methodology": req.valuation_methodology,
        "run_industry_step": bool(req.run_industry_step),
        "industry_top_n": req.industry_top_n,
        "industry_min_symbols": int(req.industry_min_symbols or 3),
        "run_quality_eval_step": bool(req.run_quality_eval_step),
        "quality_eval_sample_size": req.quality_eval_sample_size,
        "quality_eval_data_ready_only": bool(req.quality_eval_data_ready_only),
    }
    state = queue.submit(
        job_name="shared_analyst.refresh",
        payload=payload,
        max_attempts=2,
        fn=lambda: run_shared_analyst_refresh(
            region=reg,
            user_id=user_id,
            top_n=req.top_n,
            process_limit=effective_limit,
            ideas_limit=int(req.ideas_limit or 10),
            valuation_methodology=req.valuation_methodology,
            run_industry_step=bool(req.run_industry_step),
            industry_top_n=req.industry_top_n,
            industry_min_symbols=int(req.industry_min_symbols or 3),
            run_quality_eval_step=bool(req.run_quality_eval_step),
            quality_eval_sample_size=int(req.quality_eval_sample_size or 25),
            quality_eval_data_ready_only=bool(req.quality_eval_data_ready_only),
        ),
    )
    return {
        "ok": True,
        "message": "Shared-analyst refresh started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
        **payload,
    }


# -------------------------
# Analyst routes
# -------------------------
@router.post("/analyst/run")
def analyst_run(req: RunReq, region: str | None = None, user_id: str = Depends(get_authenticated_user_id)):
    # Default behavior: if caller sets top_n but not process_limit, keep processing bounded.
    effective_limit = req.process_limit if req.process_limit is not None else req.top_n
    return run_analyst_latest(top_n=req.top_n, process_limit=effective_limit, region=region, user_id=user_id)


@router.post("/analyst/run-with-ideas")
def analyst_run_with_ideas(req: AnalystRunIdeasReq, region: str | None = None, user_id: str = Depends(get_authenticated_user_id)):
    return _analyst_run_with_ideas_task(req, region, user_id)


@router.post("/analyst/refresh/{symbol}")
def analyst_refresh_symbol(
    symbol: str,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """User-triggered Lead Analyst refresh from the symbol-hero stale-verdict
    banner. Wraps ensure_analysis_for_click so quota / coverage / queue logic
    stays consistent with the click-to-trigger research route. Returns:

      {"status": "ready",   "cached": True}
      {"status": "pending", "enqueued": True, "run_id": "..."}
      {"status": "blocked", "reason": "starter_quota" | "enqueue_failed" | ...}

    Replaces the misnamed /analyst/deep-dive/run path the frontend used to call
    for "Re-analyze now" — that path runs a different deterministic deep_insights
    builder, not the Lead Analyst.
    """
    from ..engines.analysis_eligibility import ensure_analysis_for_click
    sym = (symbol or "").strip().upper()
    if not sym:
        raise HTTPException(status_code=400, detail="symbol required")
    return ensure_analysis_for_click(user_id=user_id, symbol=sym, region=region or "us")


@router.get("/analyst/runs/active")
def analyst_runs_active(user_id: str = Depends(get_authenticated_user_id)):
    """Phase C.1 (2026-05-20) — list in-flight LA runs for the
    authenticated user. Powers the TopNav "N analyses running" badge.
    Reads from analyst_run_progress (Phase B table) filtered to
    queued|running rows started in the last 30 minutes."""
    from ..engines.notifications import list_active_runs
    return {"ok": True, "runs": list_active_runs(user_id)}


@router.get("/notifications")
def notifications_list(
    limit: int = 50,
    only_unread: bool = False,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Phase C.1 (2026-05-20) — paginated list of user notifications,
    newest first. `only_unread=true` filters out already-opened rows
    for the TopNav bell dropdown."""
    from ..engines.notifications import list_for_user, unread_count
    items = list_for_user(user_id, limit=limit, only_unread=only_unread)
    return {"ok": True, "items": items, "unread_count": unread_count(user_id)}


@router.post("/notifications/{notif_id}/read")
def notifications_mark_read(
    notif_id: int,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Flip `opened_at`. Decrements the unread badge."""
    from ..engines.notifications import mark_opened
    return mark_opened(notif_id, user_id)


@router.post("/notifications/{notif_id}/dismiss")
def notifications_mark_dismissed(
    notif_id: int,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Flip `dismissed_at`. Removes the row from list responses."""
    from ..engines.notifications import mark_dismissed
    return mark_dismissed(notif_id, user_id)


class _PushTokenBody(BaseModel):
    platform: str           # 'web' | 'expo'
    token: str              # Expo token, or JSON-encoded web-push subscription


@router.post("/notifications/push-token")
def register_push_token(
    body: _PushTokenBody,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Register a device for push (web VAPID or Expo). Stored regardless of
    PUSH_FANOUT_ENABLED; delivery is gated by that flag + creds (shipped dark)."""
    from ..engines.push_fanout import register_token
    return {"ok": register_token(user_id, body.platform, body.token)}


@router.delete("/notifications/push-token")
def revoke_push_token(
    token: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.push_fanout import revoke_token
    return {"ok": revoke_token(user_id, token)}


@router.get("/thesis-health")
def thesis_health_route(
    symbols: str | None = None,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Per-holding thesis-health bands (on_track / watch / threatened /
    playing_out) — surfaces `thesis_health.compute_thesis_health`, which
    was previously backend-only. Powers the weekly "your thesis is at
    risk" signal + the event-notification prioritisation. Defaults to the
    user's held + watched symbols when `symbols` isn't supplied."""
    import logging as _logging
    from ..engines.thesis_health import compute_thesis_health
    syms: list[str] = []
    if symbols:
        syms = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    else:
        try:
            from ..db import get_engine
            from sqlalchemy import text as _text
            eng = get_engine()
            with eng.connect() as conn:
                rows = conn.execute(_text(
                    "SELECT DISTINCT symbol FROM portfolio_positions "
                    "WHERE user_id = :uid AND COALESCE(qty, 0) <> 0"
                ), {"uid": user_id}).fetchall()
                syms = [str(r[0]).upper() for r in rows if r[0]]
                wl = conn.execute(_text(
                    "SELECT DISTINCT symbol FROM watchlist_items "
                    "WHERE user_id = :uid AND region = :reg"
                ), {"uid": user_id, "reg": region}).fetchall()
                syms += [str(r[0]).upper() for r in wl if r[0]]
            syms = sorted(set(syms))
        except Exception as e:
            _logging.getLogger(__name__).warning("thesis-health holdings lookup failed: %s", e)
            syms = []
    if not syms:
        return {"ok": True, "items": []}
    items = compute_thesis_health(user_id, syms[:100])
    return {"ok": True, "items": items}


@router.get("/analyst/progress/stages")
def analyst_progress_stages():
    """Phase B (2026-05-20) — canonical stage catalogue for the
    AnalysisProgressChecklist. Read-only; safe to call unauthenticated
    since the labels are public reference data, not user-scoped. The
    frontend caches the response for the session."""
    from ..engines.analyst_progress import stages_reference
    return {"ok": True, "stages": stages_reference()}


@router.get("/analyst/progress/{run_id}")
def analyst_progress_get(
    run_id: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Phase B (2026-05-20) — per-run progress snapshot for the
    AnalysisProgressChecklist. Returns the current stage index + name,
    completed indices, status, elapsed time, and error reason (when
    failed). Auth-gated: only the user who triggered the run can read
    its progress.

    Returns 404 when no progress row exists for the run_id (e.g. the
    run pre-dates the Phase B instrumentation). Callers should fall
    back to the Phase A spinner UX on 404.
    """
    from ..engines.analyst_progress import get_progress
    rid = (run_id or "").strip()
    if not rid:
        raise HTTPException(status_code=400, detail="run_id required")
    progress = get_progress(rid)
    if progress is None:
        raise HTTPException(status_code=404, detail="No progress row for run_id")
    # Auth-gate: own-run-only. user_id may be None on the progress row
    # for older instrumentation or non-user-scoped runs — those are
    # permissive to avoid breaking system jobs surfaced via the same
    # endpoint.
    row_user = progress.get("user_id")
    if row_user and row_user != user_id:
        raise HTTPException(status_code=403, detail="Not authorized for this run")
    return {"ok": True, **progress}


@router.post("/analyst/deep-dive/run")
def analyst_deep_dive_run(
    req: AnalystDeepDiveReq,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """
    On-demand Lead Analyst run — metered at $5 per symbol (Phase 7.45).

    Debit precedence per-symbol: consume a Pro monthly free run if available,
    else $5 from the user's wallet. Returns HTTP 402 when the user has
    insufficient credit. Per-symbol debits are independent so the user can
    still pay for the first N symbols if the (N+1)th would exceed balance.
    """
    symbols = [str(s or "").upper().strip() for s in (req.symbols or []) if str(s or "").strip()]
    symbols = list(dict.fromkeys(symbols))

    # Guard against ops-style "analyze the whole universe" coming through the
    # user-facing route. Batch paths live under /ops/analyst/*.
    if not symbols:
        raise HTTPException(
            status_code=400,
            detail="At least one symbol is required. Multi-symbol batch runs go through /ops/analyst/deep-dive/run.",
        )

    # Debit wallet up-front. Each successful debit writes a ledger row keyed
    # by `analysis:{run_ref}:{symbol}` so the worker can refund on failure.
    #
    # Phase 7.51 (Option A bundle) — symbols already covered by a recent
    # paid analysis (within COVERAGE_DAYS_DEFAULT, default 30) skip the
    # debit entirely. This makes "$5 buys 30 days of NVDA" honest: a user
    # re-running NVDA after earnings doesn't pay twice. We still write a
    # $0 `covered_reanalysis` ledger row so the user sees in
    # /settings/wallet that this symbol's refresh ran free under the bundle.
    from ..engines.wallet import (
        debit_analysis_or_402,
        is_symbol_covered,
        mark_covered_reanalysis,
    )
    run_ref = req.run_ref or f"rr_{int(datetime.now(timezone.utc).timestamp())}"
    charged: list[dict] = []
    for sym in symbols:
        ref_id = f"analysis:{run_ref}:{sym}"
        if is_symbol_covered(user_id, sym):
            mark_covered_reanalysis(
                user_id=user_id,
                symbol=sym,
                ref_id=ref_id,
                metadata={"region": region, "run_ref": run_ref},
            )
            charged.append({
                "symbol": sym,
                "ref_id": None,
                "charged": "covered",
                "cost_cents": 0,
            })
            continue
        debit = debit_analysis_or_402(
            user_id=user_id,
            ref_id=ref_id,
            metadata={"symbol": sym, "region": region, "run_ref": run_ref},
        )
        charged.append({"symbol": sym, "ref_id": ref_id, **{k: v for k, v in debit.items() if k != "balance_cents"}})

    state = queue.submit(
        job_name="analyst.deep_dive",
        payload={
            "region": region,
            "user_id": user_id,
            "symbols": symbols if symbols else None,
            "top_n": req.top_n,
            "run_ref": run_ref,
            "changed_only": req.changed_only,
            "max_symbols": req.max_symbols,
            "runtime_budget_seconds": req.runtime_budget_seconds,
            # ref_ids for per-symbol refund on failure.
            "wallet_debit_refs": [c["ref_id"] for c in charged],
        },
        max_attempts=2,
        fn=lambda: run_analyst_deep_dive(
            user_id=user_id,
            region=region,
            symbols=symbols if symbols else None,
            top_n=req.top_n,
            run_ref=run_ref,
            changed_only=req.changed_only,
            max_symbols=req.max_symbols,
            runtime_budget_seconds=req.runtime_budget_seconds,
        ),
    )
    return {
        "ok": True,
        "message": "Analyst deep-dive started.",
        "region": region or "us",
        "symbols": symbols if symbols else None,
        "top_n": req.top_n,
        "run_ref": run_ref,
        "changed_only": req.changed_only,
        "max_symbols": req.max_symbols,
        "runtime_budget_seconds": req.runtime_budget_seconds,
        "run_id": state.run_id,
        "run_status": state.status,
        "wallet_charges": charged,
    }


@router.get("/analyst/deep-dive/latest")
def analyst_deep_dive_latest(
    symbol: str,
    region: str | None = None,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    row = get_latest_deep_insight(symbol=symbol, user_id=user_id, region=region)
    return {"insight": serialize_row(row) if row else None}


@router.get("/analyst/deep-dive/list")
def analyst_deep_dive_list(
    limit: int = 20,
    region: str | None = None,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    rows = list_latest_deep_insights(user_id=user_id, region=region, limit=limit)
    shaped = [serialize_row(r) for r in rows]
    return {"count": len(shaped), "results": shaped}


@router.get("/analyst/history/{symbol}")
def analyst_conviction_history(
    symbol: str,
    region: str | None = None,
    limit: int = 12,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Per-symbol conviction + verdict TIMELINE — how Dawo's view evolved over
    the latest N Lead Analyst runs, with the change + a heuristic trigger reason
    per step ("Dawo was 75% POSITIVE on TSLA in March; what changed?"). Surfaces
    already-persisted `analyst_research` rows; runs no new analysis. Free (a
    trust signal, shown-not-hidden). Never raises → empty timeline on error.
    """
    from ..db import get_engine
    from datetime import date as _date
    sym = (symbol or "").strip().upper()
    if not sym:
        raise HTTPException(status_code=400, detail="symbol required")
    n = max(2, min(int(limit or 12), 40))
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Fetch a generous window then collapse to ONE row per calendar day
            # (the day's latest run) — analyst_research accrues several re-runs
            # per day (batch + event-driven), and a timeline of intra-day
            # verdict flapping is noise, not evolution. Day-dedup in Python keeps
            # this dialect-portable (no DISTINCT ON / window fns).
            raw = list(conn.execute(text(f"""
                SELECT run_ts, view, conviction, upside_pct
                FROM analyst_research
                WHERE UPPER(symbol) = :sym
                  AND {read_pref.mv_filter()}
                  AND view IS NOT NULL
                ORDER BY run_ts DESC
                LIMIT 300
            """), {"sym": sym}).mappings().all())
            rows: list = []
            seen_days: set[str] = set()
            for r in raw:  # newest-first → first seen per day is the day's latest
                day = str(r.get("run_ts"))[:10]
                if day in seen_days:
                    continue
                seen_days.add(day)
                rows.append(r)
                if len(rows) >= n:
                    break
            earn = conn.execute(text("""
                SELECT reported_at FROM earnings_actuals
                WHERE UPPER(symbol) = :sym AND reported_at IS NOT NULL
                ORDER BY reported_at DESC LIMIT 12
            """), {"sym": sym}).fetchall()
        earn_dates = [str(r[0])[:10] for r in earn if r[0]]
    except Exception as e:
        log.warning("analyst/history(%s) failed: %s", sym, e)
        return {"symbol": sym, "count": 0, "points": []}

    points: list[dict[str, Any]] = []
    for i, r in enumerate(rows):  # newest-first
        older = rows[i + 1] if i + 1 < len(rows) else None
        view = str(r.get("view") or "")
        conv = r.get("conviction")
        ups = r.get("upside_pct")
        change = None
        if older is not None:
            ov = str(older.get("view") or "")
            oc = older.get("conviction")
            cd = int(round(float(conv) - float(oc))) if conv is not None and oc is not None else None
            view_changed = bool(view and ov and view != ov)
            change = {
                "view_prev": ov or None, "view_now": view or None,
                "conviction_delta": cd, "view_changed": view_changed,
            }
            if view_changed:
                trigger = f"Verdict {ov} → {view}"
            elif cd is not None and abs(cd) >= 5:
                trigger = f"Conviction {'+' if cd > 0 else ''}{cd}"
            else:
                trigger = "Refresh — view held"
            # Heuristic causality (v1, no migration): flag a nearby earnings report.
            try:
                run_d = str(r.get("run_ts"))[:10]
                for ed in earn_dates:
                    if ed <= run_d and (_date.fromisoformat(run_d) - _date.fromisoformat(ed)).days <= 6:
                        trigger += " · around earnings"
                        break
            except Exception:
                pass
        else:
            trigger = "First tracked view"
        points.append({
            "run_ts": str(r.get("run_ts")),
            "view": view or None,
            "conviction": int(conv) if conv is not None else None,
            "upside_pct": float(ups) if ups is not None else None,
            "change": change,
            "trigger_reason": trigger,
        })
    return {"symbol": sym, "count": len(points), "points": points}


@router.get("/compare")
def compare_symbols_route(
    symbols: str,
    dimensions: str | None = None,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Head-to-head comparison of 2-8 symbols (the `#compare/A,B` route) — drives
    the existing `compare_symbols` copilot tool directly, no chat turn. Returns
    the {symbols, dimensions, per_symbol} matrix CompareResultCard renders.
    Authenticated (not Pro-gated): the per-symbol deep tools inside self-gate
    for Starter (upgrade prompts in the matrix — show-don't-hide)."""
    syms = [s.strip().upper() for s in (symbols or "").split(",") if s.strip()]
    syms = list(dict.fromkeys(syms))
    if len(syms) < 2:
        raise HTTPException(status_code=400, detail="Need at least 2 distinct symbols to compare.")
    params: dict[str, Any] = {"symbols": syms[:8]}
    if dimensions:
        dims = [d.strip().lower() for d in dimensions.split(",") if d.strip()]
        if dims:
            params["dimensions"] = dims
    from ..engines.copilot_tools import run_tool
    res = run_tool("compare_symbols", params, user_id=user_id)
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("error") or "compare failed")
    return res.get("result") or {}


@router.get("/earnings/recap/{symbol}")
def earnings_recap_route(
    symbol: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Post-earnings recap for a symbol — most recent report (actual vs
    estimate / beat-miss) + Dawo's pre-earnings view & whether it shifted +
    management's guidance credibility. `{recap: {...} | null}`. Free; never
    raises (null when no recent report)."""
    from ..engines.earnings_engine import get_earnings_recap
    return {"recap": get_earnings_recap((symbol or "").upper())}


@router.post("/analyst/industry/run")
def analyst_industry_run(
    req: IndustryAnalystReq,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    reg = (region or "us").strip().lower() or "us"
    payload = {
        "region": reg,
        "user_id": normalize_user_id(user_id),
        "top_n": req.top_n,
        "min_symbols_per_industry": int(req.min_symbols_per_industry or 3),
    }
    state = queue.submit(
        job_name="analyst.industry",
        payload=payload,
        max_attempts=2,
        fn=lambda: run_industry_analyst_latest(
            region=reg,
            user_id=normalize_user_id(user_id),
            top_n=req.top_n,
            min_symbols_per_industry=int(req.min_symbols_per_industry or 3),
        ),
    )
    return {
        "ok": True,
        "message": "Industry analyst started.",
        "run_id": state.run_id,
        "run_status": state.status,
        **payload,
    }


@router.get("/analyst/industry/latest")
def analyst_industry_latest(
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    row = get_latest_industry_analyst_meta(region=region, user_id=user_id)
    return {"meta": serialize_row(row) if row else None}


@router.get("/analyst/industry/list")
def analyst_industry_list(
    limit: int = 25,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    rows = list_latest_industry_insights(region=region, user_id=user_id, limit=limit)
    return {"count": len(rows), "results": [serialize_row(r) for r in rows]}


@router.post("/ops/analyst/industry/run", dependencies=[Depends(require_api_key)])
def ops_analyst_industry_run(
    req: IndustryAnalystReq,
    region: str | None = None,
):
    running = _latest_running_run_for("analyst.industry")
    if running:
        return {
            "ok": False,
            "message": "Industry analyst already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
            "scope": "service",
        }
    user_id = _ops_user_id()
    reg = (region or "us").strip().lower() or "us"
    payload = {
        "region": reg,
        "user_id": user_id,
        "top_n": req.top_n,
        "min_symbols_per_industry": int(req.min_symbols_per_industry or 3),
    }
    state = queue.submit(
        job_name="analyst.industry",
        payload=payload,
        max_attempts=2,
        fn=lambda: run_industry_analyst_latest(
            region=reg,
            user_id=user_id,
            top_n=req.top_n,
            min_symbols_per_industry=int(req.min_symbols_per_industry or 3),
        ),
    )
    return {
        "ok": True,
        "message": "Industry analyst started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
        **payload,
    }


@router.get("/ops/analyst/industry/latest", dependencies=[Depends(require_api_key)])
def ops_analyst_industry_latest(region: str | None = None):
    row = get_latest_industry_analyst_meta(region=region, user_id=_ops_user_id())
    return {"meta": serialize_row(row) if row else None}


@router.get("/ops/analyst/industry/list", dependencies=[Depends(require_api_key)])
def ops_analyst_industry_list(limit: int = 25, region: str | None = None):
    rows = list_latest_industry_insights(region=region, user_id=_ops_user_id(), limit=limit)
    return {"count": len(rows), "results": [serialize_row(r) for r in rows], "scope": "service"}


@router.post("/analyst/quality-eval/run")
def analyst_quality_eval_run(
    req: AnalystQualityEvalReq,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    sample_size = int(req.sample_size or 25)
    data_ready_only = bool(req.data_ready_only)
    state = queue.submit(
        job_name="analyst.quality_eval",
        payload={"region": region, "user_id": user_id, "sample_size": sample_size, "data_ready_only": data_ready_only},
        max_attempts=2,
        fn=lambda: run_quality_eval(
            user_id=user_id,
            region=region,
            sample_size=sample_size,
            data_ready_only=data_ready_only,
        ),
    )
    return {
        "ok": True,
        "message": "Analyst quality evaluation started.",
        "region": region or "us",
        "sample_size": sample_size,
        "data_ready_only": data_ready_only,
        "run_id": state.run_id,
        "run_status": state.status,
    }


@router.get("/analyst/quality-eval/latest")
def analyst_quality_eval_latest(
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    row = get_latest_quality_eval(user_id=user_id, region=region)
    return {"eval": serialize_row(row) if row else None}


@router.get("/ops/analyst/quality-eval/latest", dependencies=[Depends(require_api_key)])
def ops_analyst_quality_eval_latest(region: str | None = None):
    row = get_latest_quality_eval(user_id=_ops_user_id(), region=region)
    return {"eval": serialize_row(row) if row else None}


@router.post("/ops/analyst/quality-eval/run", dependencies=[Depends(require_api_key)])
def ops_analyst_quality_eval_run(
    req: AnalystQualityEvalReq,
    region: str | None = None,
):
    user_id = _ops_user_id()
    sample_size = int(req.sample_size or 25)
    data_ready_only = bool(req.data_ready_only)
    state = queue.submit(
        job_name="analyst.quality_eval",
        payload={"region": region, "user_id": user_id, "sample_size": sample_size, "data_ready_only": data_ready_only},
        max_attempts=2,
        fn=lambda: run_quality_eval(
            user_id=user_id,
            region=region,
            sample_size=sample_size,
            data_ready_only=data_ready_only,
        ),
    )
    return {
        "ok": True,
        "message": "Analyst quality evaluation started.",
        "region": region or "us",
        "sample_size": sample_size,
        "data_ready_only": data_ready_only,
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
    }


def _analyst_pipeline_task(req: AnalystPipelineReq, region: str | None, user_id: str) -> dict[str, Any]:
    def _pick_step(agent_out: dict[str, Any], tool_name: str) -> dict[str, Any] | None:
        steps = agent_out.get("steps") if isinstance(agent_out, dict) else None
        if not isinstance(steps, list):
            return None
        for s in steps:
            if not isinstance(s, dict):
                continue
            if str(s.get("tool") or "").strip() == tool_name:
                return s
        return None

    effective_limit = req.process_limit if req.process_limit is not None else req.top_n
    data_out = run_shared_data_refresh(
        region=region,
        discovery=True,
        docloader=True,
        market_data_sync=False,
        doc_limit=req.doc_limit,
        target_run_ts=req.target_run_ts,
        doc_mode="missing_only",
    )
    analyst_out = run_shared_analyst_refresh(
        region=region,
        user_id=user_id,
        top_n=req.top_n,
        process_limit=effective_limit,
        ideas_limit=int(req.ideas_limit or 10),
        run_industry_step=True,
        industry_top_n=req.top_n,
        industry_min_symbols=3,
        run_quality_eval_step=False,
    )
    run_step = _pick_step(analyst_out, "shared_core_analyst")
    industry_step = _pick_step(analyst_out, "shared_industry_analyst")
    ideas_step = _pick_step(analyst_out, "shared_ideas")
    run_out = (run_step or {}).get("result") if isinstance(run_step, dict) else None
    industry_out = (industry_step or {}).get("result") if isinstance(industry_step, dict) else None
    ideas_out = (ideas_step or {}).get("result") if isinstance(ideas_step, dict) else None
    doc_step = _pick_step(data_out, "docloader")
    doc_out = (doc_step or {}).get("result") if isinstance(doc_step, dict) else None

    deep_top_n = int(req.deep_dive_top_n or 0)
    deep_out = None
    if deep_top_n > 0:
        deep_out = run_shared_deep_dive_tool(
            user_id=user_id,
            region=region,
            top_n=deep_top_n,
            run_ref=str((run_out or {}).get("run_ts") or ""),
        )
    auto_eval_enabled = os.getenv("ANALYST_AUTO_QUALITY_EVAL", "1").strip().lower() in {"1", "true", "yes", "on"}
    quality_eval = None
    if auto_eval_enabled:
        sample_size = int(os.getenv("ANALYST_AUTO_QUALITY_EVAL_SAMPLE_SIZE", str(int(req.ideas_limit or 25))) or int(req.ideas_limit or 25))
        sample_size = max(5, min(sample_size, 200))
        try:
            quality_eval = run_shared_quality_eval_tool(
                user_id=user_id,
                region=region,
                sample_size=sample_size,
                data_ready_only=True,
            )
            if isinstance(quality_eval, dict):
                quality_eval = quality_eval.get("result")
        except Exception:
            # Keep pipeline success independent from scorecard write failures.
            pass
    return {
        "ok": bool((analyst_out or {}).get("ok")),
        "shared_data_agent": data_out,
        "shared_analyst_agents": analyst_out,
        "doc": doc_out,
        "run": run_out,
        "industry": industry_out,
        "ideas": ideas_out,
        "deep_dive": (deep_out or {}).get("result") if isinstance(deep_out, dict) else deep_out,
        "quality_eval": quality_eval,
        "region": region or "us",
        "doc_limit": req.doc_limit,
        "target_run_ts": req.target_run_ts,
        "user_id": user_id,
    }


def _analyst_run_with_ideas_task(req: AnalystRunIdeasReq, region: str | None, user_id: str) -> dict[str, Any]:
    effective_limit = req.process_limit if req.process_limit is not None else req.top_n
    shared_out = run_shared_analyst_refresh(
        region=region,
        user_id=user_id,
        top_n=req.top_n,
        process_limit=effective_limit,
        ideas_limit=int(req.ideas_limit or 10),
        run_industry_step=True,
        industry_top_n=req.top_n,
        industry_min_symbols=3,
        run_quality_eval_step=False,
    )
    run_out = None
    industry_out = None
    ideas_out = None
    for step in (shared_out.get("steps") if isinstance(shared_out, dict) else []) or []:
        if not isinstance(step, dict):
            continue
        tool = str(step.get("tool") or "").strip()
        if tool == "shared_core_analyst":
            run_out = step.get("result")
        elif tool == "shared_industry_analyst":
            industry_out = step.get("result")
        elif tool == "shared_ideas":
            ideas_out = step.get("result")
    return {
        "ok": bool((shared_out or {}).get("ok")),
        "shared_analyst_agents": shared_out,
        "run": run_out,
        "industry": industry_out,
        "ideas": ideas_out,
        "region": region or "us",
        "disclosure": DISCLOSURE_TEXT,
        "scope": "service" if user_id == _ops_user_id() else "user",
    }


@router.post("/analyst/run-pipeline")
def analyst_run_pipeline(
    background_tasks: BackgroundTasks,
    req: AnalystPipelineReq,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    state = queue.submit(
        job_name="analyst.pipeline",
        payload={
            "top_n": req.top_n,
            "process_limit": req.process_limit,
            "ideas_limit": req.ideas_limit,
            "doc_limit": req.doc_limit,
            "deep_dive_top_n": req.deep_dive_top_n,
            "target_run_ts": req.target_run_ts,
            "region": region,
            "user_id": user_id,
        },
        max_attempts=2,
        fn=lambda: _analyst_pipeline_task(req, region, user_id),
    )
    effective_limit = req.process_limit if req.process_limit is not None else req.top_n
    return {
        "ok": True,
        "message": "Doc loader + analyst pipeline started.",
        "region": region or "us",
        "doc_limit": req.doc_limit,
        "deep_dive_top_n": req.deep_dive_top_n,
        "top_n": req.top_n,
        "process_limit": effective_limit,
        "ideas_limit": req.ideas_limit,
        "run_id": state.run_id,
        "run_status": state.status,
    }


@router.post("/ops/analyst/run-pipeline", dependencies=[Depends(require_api_key)])
def ops_analyst_run_pipeline(
    background_tasks: BackgroundTasks,
    req: AnalystPipelineReq,
    region: str | None = None,
):
    user_id = _ops_user_id()
    state = queue.submit(
        job_name="analyst.pipeline",
        payload={
            "top_n": req.top_n,
            "process_limit": req.process_limit,
            "ideas_limit": req.ideas_limit,
            "doc_limit": req.doc_limit,
            "deep_dive_top_n": req.deep_dive_top_n,
            "target_run_ts": req.target_run_ts,
            "region": region,
            "user_id": user_id,
        },
        max_attempts=2,
        fn=lambda: _analyst_pipeline_task(req, region, user_id),
    )
    effective_limit = req.process_limit if req.process_limit is not None else req.top_n
    return {
        "ok": True,
        "message": "Doc loader + analyst pipeline started.",
        "region": region or "us",
        "doc_limit": req.doc_limit,
        "deep_dive_top_n": req.deep_dive_top_n,
        "top_n": req.top_n,
        "process_limit": effective_limit,
        "ideas_limit": req.ideas_limit,
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
    }


@router.post("/ops/analyst/run-with-ideas", dependencies=[Depends(require_api_key)])
def ops_analyst_run_with_ideas(
    req: AnalystRunIdeasReq,
    region: str | None = None,
):
    user_id = _ops_user_id()
    out = _analyst_run_with_ideas_task(req, region, user_id)
    out["scope"] = "service"
    return out


@router.post("/ops/analyst/run-with-ideas/start", dependencies=[Depends(require_api_key)])
def ops_analyst_run_with_ideas_start(
    req: AnalystRunIdeasReq,
    region: str | None = None,
):
    user_id = _ops_user_id()
    running = _latest_running_run_for("analyst.run_with_ideas")
    if running:
        payload_json = running.get("payload_json") if isinstance(running, dict) else {}
        payload = payload_json if isinstance(payload_json, dict) else {}
        return {
            "ok": True,
            "message": "Analyst run-with-ideas already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "payload": payload,
            "scope": "service",
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
        }

    effective_limit = req.process_limit if req.process_limit is not None else req.top_n
    payload = {
        "top_n": req.top_n,
        "process_limit": effective_limit,
        "ideas_limit": req.ideas_limit,
        "region": region,
        "user_id": user_id,
        "skip_docloader": True,  # Skip SEC filing fetch — use existing company_docs
    }
    state = queue.submit(
        job_name="analyst.run_with_ideas",
        payload=payload,
        max_attempts=2,
        fn=lambda: _analyst_run_with_ideas_task(req, region, user_id),
    )
    return {
        "ok": True,
        "message": "Analyst run-with-ideas started.",
        "region": region or "us",
        "top_n": req.top_n,
        "process_limit": effective_limit,
        "ideas_limit": req.ideas_limit,
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
    }


@router.post("/ops/analyst/deep-dive/run", dependencies=[Depends(require_api_key)])
def ops_analyst_deep_dive_run(
    req: AnalystDeepDiveReq,
    region: str | None = None,
):
    user_id = _ops_user_id()
    symbols = [str(s or "").upper().strip() for s in (req.symbols or []) if str(s or "").strip()]
    symbols = list(dict.fromkeys(symbols))
    state = queue.submit(
        job_name="analyst.deep_dive",
        payload={
            "region": region,
            "user_id": user_id,
            "symbols": symbols if symbols else None,
            "top_n": req.top_n,
            "run_ref": req.run_ref,
            "changed_only": req.changed_only,
            "max_symbols": req.max_symbols,
            "runtime_budget_seconds": req.runtime_budget_seconds,
        },
        max_attempts=2,
        fn=lambda: run_analyst_deep_dive(
            user_id=user_id,
            region=region,
            symbols=symbols if symbols else None,
            top_n=req.top_n,
            run_ref=req.run_ref,
            changed_only=req.changed_only,
            max_symbols=req.max_symbols,
            runtime_budget_seconds=req.runtime_budget_seconds,
        ),
    )
    return {
        "ok": True,
        "message": "Analyst deep-dive started.",
        "region": region or "us",
        "symbols": symbols if symbols else None,
        "top_n": req.top_n,
        "run_ref": req.run_ref,
        "changed_only": req.changed_only,
        "max_symbols": req.max_symbols,
        "runtime_budget_seconds": req.runtime_budget_seconds,
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
    }


@router.get("/analyst/latest")
def analyst_latest(limit: int = 50, region: str | None = None, user_id: str = Depends(get_authenticated_user_id)):
    rows = get_latest_rankings(limit=int(limit), region=region, user_id=user_id)
    # rows are already json-safe dicts; serialize_row handles datetimes/decimals
    shaped = [_shape_analyst_row_dual_channel(serialize_row(r)) for r in rows]

    # Starter users: strip deep research fields, keep basic verdict cards
    if settings.PLAN_GATING_ENABLED:
        try:
            from app.engines.billing import is_plan_at_least
            if not is_plan_at_least(user_id, "pro"):
                shaped = [_strip_deep_fields(r) for r in shaped]
        except Exception:
            pass

    return {"count": len(shaped), "results": shaped, "disclosure": DISCLOSURE_TEXT}


@router.get("/analyst/latest-meta")
def analyst_latest_meta(region: str | None = None, user_id: str = Depends(get_authenticated_user_id)):
    meta = get_analyst_latest_meta(region=region, user_id=user_id)
    return {"meta": serialize_row(meta) if meta else None}


@router.get("/analyst/latest-bundle")
def analyst_latest_bundle(
    limit: int = 20,
    ideas_limit: int = 10,
    region: str | None = None,
    user_id: str = Depends(get_request_user_id),
):
    meta = get_analyst_latest_meta(region=region, user_id=user_id)
    rows = get_latest_rankings(limit=int(limit), region=region, user_id=user_id)
    shaped = [_shape_analyst_row_dual_channel(serialize_row(r)) for r in rows]

    prev_by_symbol = _fetch_previous_rankings_by_symbol(
        (meta or {}).get("run_ts") if isinstance(meta, dict) else None,
        region=region,
        user_id=user_id,
    )
    for row in shaped:
        sym = str(row.get("symbol") or "").upper()
        row["what_changed"] = _build_what_changed(row, prev_by_symbol.get(sym))

    # Starter users: strip deep fields from rankings, omit deep_dive entirely
    _is_pro = True
    if settings.PLAN_GATING_ENABLED:
        try:
            from app.engines.billing import is_plan_at_least
            _is_pro = is_plan_at_least(user_id, "pro")
        except Exception:
            pass

    if _is_pro:
        deep_rows = list_latest_deep_insights(user_id=user_id, region=region, limit=max(int(limit) * 3, 60))
        deep_by_symbol = {
            str(r.get("symbol") or "").upper(): serialize_row(r)
            for r in deep_rows
            if str(r.get("symbol") or "").strip()
        }
        for row in shaped:
            sym = str(row.get("symbol") or "").upper()
            row["deep_dive"] = deep_by_symbol.get(sym)
    else:
        shaped = [_strip_deep_fields(r) for r in shaped]
        for row in shaped:
            row["deep_dive"] = None

    ideas = get_ideas_today(limit=int(ideas_limit), region=region, user_id=user_id)
    return {
        "meta": serialize_row(meta) if meta else None,
        "rankings": {"count": len(shaped), "results": shaped},
        "ideas": ideas,
        "region": region or "us",
        "disclosure": DISCLOSURE_TEXT,
    }


@router.get("/ideas/today")
def ideas_today(limit: int = 10, region: str | None = None, user_id: str = Depends(get_request_user_id)):
    result = get_ideas_today(limit=limit, region=region, user_id=user_id)

    # Path C (2026-05-18) — strip portfolio_fit_score for non-Advisor users.
    is_advisor = False
    if settings.PLAN_GATING_ENABLED:
        try:
            from app.engines.billing import is_plan_at_least
            is_advisor = is_plan_at_least(user_id, "advisor")
        except Exception:
            is_advisor = False

    def _strip_fit(ideas: list) -> list:
        if is_advisor or not isinstance(ideas, list):
            return ideas
        out = []
        for i in ideas:
            if not isinstance(i, dict):
                out.append(i)
                continue
            out.append({k: v for k, v in i.items() if k != "portfolio_fit_score"})
        return out

    # Starter users see first N ideas (STARTER_IDEAS_VISIBLE), rest gated
    if settings.PLAN_GATING_ENABLED:
        try:
            from app.engines.billing import is_plan_at_least
            if not is_plan_at_least(user_id, "pro"):
                ideas = result.get("ideas", []) if isinstance(result, dict) else []
                visible = settings.STARTER_IDEAS_VISIBLE
                return {
                    "ok": True,
                    "ideas": _strip_fit(ideas[:visible]),
                    "count": len(ideas),
                    "gated": len(ideas) > visible,
                    "upgrade_feature": "top_ideas",
                }
        except Exception:
            pass

    if isinstance(result, dict) and "ideas" in result:
        result["ideas"] = _strip_fit(result.get("ideas", []))
    return result


@router.get("/analyst/changes")
def analyst_changes(limit: int = 10, region: str | None = None, user_id: str = Depends(get_request_user_id)):
    return get_analyst_changes(limit=limit, region=region, user_id=user_id)


def _json_obj(value: Any, default: Any) -> Any:
    if isinstance(value, type(default)):
        return value
    if isinstance(value, str):
        try:
            loaded = json.loads(value)
        except Exception:
            return default
        return loaded if isinstance(loaded, type(default)) else default
    return default


def _to_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except Exception:
        return None


def _pct(numerator: int | float, denominator: int | float) -> float | None:
    den = float(denominator or 0.0)
    if den <= 0.0:
        return None
    return round((float(numerator or 0.0) / den) * 100.0, 2)


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    xs = sorted(float(v) for v in values)
    if len(xs) == 1:
        return round(xs[0], 2)
    qv = min(1.0, max(0.0, float(q)))
    pos = (len(xs) - 1) * qv
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    frac = pos - lo
    val = xs[lo] * (1.0 - frac) + xs[hi] * frac
    return round(val, 2)


def _top_counts(counter: dict[str, int], *, limit: int = 8) -> list[dict[str, Any]]:
    ranked = sorted(counter.items(), key=lambda kv: (-int(kv[1] or 0), kv[0]))
    return [{"key": k, "count": int(v)} for k, v in ranked[: max(1, int(limit))]]


def _extract_eval_snapshot(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    summary = _json_obj(row.get("summary_json"), {})
    overall = _json_obj(summary.get("overall"), {})
    exit_criteria = _json_obj(summary.get("exit_criteria"), {})
    metadata = _json_obj(summary.get("metadata"), {})
    stability = _json_obj(summary.get("stability"), {})
    drift = _json_obj(stability.get("drift"), {})
    split = _json_obj(summary.get("time_split"), {})
    thresholds = _json_obj(summary.get("thresholds"), {})
    segments = _json_obj(summary.get("segments"), {})
    rolling_windows = _json_obj(summary.get("rolling_windows"), {})
    outcome_coverage = _json_obj(summary.get("outcome_coverage"), {})
    feedback_signal = _json_obj(summary.get("feedback_signal"), {})
    quality_cohorts = _json_obj(summary.get("quality_cohorts"), {})
    gate_reasons = _json_obj(summary.get("gate_reasons"), [])
    segment_readiness = _json_obj(summary.get("segment_readiness"), {})
    checks = _json_obj(_json_obj(exit_criteria.get("overall_thresholds"), {}).get("checks"), {})
    segment_passed = 0
    segment_rows: list[dict[str, Any]] = []
    segment_real_total = 0
    segment_largest_real_name = None
    segment_largest_real_count = 0
    for seg_payload in segments.values():
        seg_eval = _json_obj(_json_obj(seg_payload, {}).get("threshold_eval"), {})
        if bool(seg_eval.get("passed")):
            segment_passed += 1
    for seg_name, seg_payload in segments.items():
        payload = _json_obj(seg_payload, {})
        real_count = int(payload.get("real_count") or 0)
        segment_real_total += real_count
        if real_count > segment_largest_real_count:
            segment_largest_real_count = real_count
            segment_largest_real_name = str(seg_name or "")
        segment_rows.append(
            {
                "segment": str(seg_name or ""),
                "real_count": real_count,
                "outcome_count_real": int(payload.get("outcome_count_real") or 0),
                "gate_sample_status": str(payload.get("gate_sample_status") or ""),
                "sample_status": str(payload.get("sample_status") or ""),
                "passed": bool(_json_obj(payload.get("threshold_eval"), {}).get("passed")),
            }
        )
    segment_rows = sorted(segment_rows, key=lambda x: (-int(x.get("real_count") or 0), str(x.get("segment") or "")))
    window_passed = 0
    for win_payload in rolling_windows.values():
        win_eval = _json_obj(_json_obj(win_payload, {}).get("threshold_eval"), {})
        if bool(win_eval.get("passed")):
            window_passed += 1
    return {
        "eval_id": row.get("eval_id"),
        "eval_type": row.get("eval_type"),
        "status": row.get("status"),
        "created_at": row.get("created_at"),
        "mode": summary.get("mode"),
        "confidence_model_version": str(
            summary.get("confidence_model_version")
            or metadata.get("confidence_model_version")
            or "legacy_v0"
        ),
        "passed": bool(exit_criteria.get("passed")),
        "base_pass": bool(exit_criteria.get("base_pass")),
        "time_split_ok": bool(exit_criteria.get("time_split_ok")),
        "segment_gate_ok": bool(exit_criteria.get("segment_gate_ok")),
        "consecutive_pass_gate": bool(exit_criteria.get("consecutive_pass_gate")),
        "drift_ok": bool(exit_criteria.get("drift_ok", True)),
        "rolling_stable": bool(exit_criteria.get("rolling_stable", True)),
        "threshold_checks": checks,
        "outcome_count": int(overall.get("outcome_count") or overall.get("count") or 0),
        "hit_rate": _to_float(overall.get("hit_rate")),
        "gate_pass_rate": _to_float(overall.get("gate_pass_rate")),
        "calibration_error": _to_float(overall.get("calibration_error")),
        "calibration_error_raw": _to_float(overall.get("calibration_error_raw")),
        "brier_score": _to_float(overall.get("brier_score")),
        "avg_return": _to_float(overall.get("avg_return")),
        "weighted_realized_return": _to_float(overall.get("weighted_realized_return")),
        "avg_buy_drawdown": _to_float(overall.get("avg_buy_drawdown")),
        "avg_turnover_cost_bps": _to_float(overall.get("avg_turnover_cost_bps")),
        "avg_decision_regret_vs_benchmark": _to_float(overall.get("avg_decision_regret_vs_benchmark")),
        "outcome_coverage_pct": _to_float(outcome_coverage.get("pct")),
        "outcome_coverage_count": int(outcome_coverage.get("count") or 0),
        "feedback_count": int(feedback_signal.get("count") or 0),
        "feedback_agreement_rate": _to_float(feedback_signal.get("agreement_rate")),
        "quality_cohort_count": int(len(quality_cohorts)),
        "gate_reason_count": int(len(gate_reasons)),
        "active_segments": int(segment_readiness.get("active_count") or 0),
        "required_active_segments": int(segment_readiness.get("required_active_segments") or 0),
        "segment_count": int(len(segments)),
        "segment_passed_count": int(segment_passed),
        "failing_active_segments": _json_obj(segment_readiness.get("failing_active_segments"), []),
        "largest_segment_name": segment_largest_real_name,
        "largest_segment_real_count": int(segment_largest_real_count),
        "largest_segment_share_real": _pct(segment_largest_real_count, segment_real_total),
        "segment_rows_top": segment_rows[:8],
        "window_count": int(len(rolling_windows)),
        "window_passed_count": int(window_passed),
        "train_count": int(split.get("train_count") or 0),
        "test_count": int(split.get("test_count") or 0),
        "thresholds": thresholds,
        "drift_payload": drift,
    }


def _build_factory_metrics(
    *,
    region: str | None,
    user_id: str,
    discovery_meta: dict[str, Any] | None,
    screener_meta: dict[str, Any] | None,
    analyst_meta: dict[str, Any] | None,
    runs_rows: list[dict[str, Any]],
    production_validation: dict[str, Any] | None,
) -> dict[str, Any]:
    reg = (region or "us").strip().lower() or "us"
    now = datetime.now(timezone.utc)

    screen_run_ts = (screener_meta or {}).get("run_ts")
    analyst_run_ts = (analyst_meta or {}).get("run_ts")
    universe_size = int((discovery_meta or {}).get("symbols") or 0)
    # Guard against malformed metadata in tests and ops fallbacks.
    if screen_run_ts is not None and _parse_ts(screen_run_ts) is None:
        screen_run_ts = None
    if analyst_run_ts is not None and _parse_ts(analyst_run_ts) is None:
        analyst_run_ts = None

    eligibility_reason_counts: dict[str, int] = {}
    readiness_reason_counts: dict[str, int] = {}
    dq_grade_counts: dict[str, int] = {}
    price_sanity_counts: dict[str, int] = {}

    screened_total = 0
    eligible_total: int | None = None
    ineligible_total: int | None = None
    research_total = 0
    ready_total = 0
    ranked_total = 0
    price_available = 0
    target_available = 0
    revenue_points_rows = 0
    profit_points_rows = 0
    fcf_points_rows = 0
    provider_error_rows = 0
    stale_price_rows_48h = 0
    dq_scores: list[float] = []
    evidence_docs_vals: list[float] = []

    source_latest: list[dict[str, Any]] = []
    findings_by_name: dict[str, dict[str, Any]] = {}
    screening_trend: list[dict[str, Any]] = []
    readiness_trend: list[dict[str, Any]] = []
    eval_pass_trend_recommendation: list[dict[str, Any]] = []
    eval_pass_trend_calibration: list[dict[str, Any]] = []
    latest_eval_rows: list[dict[str, Any]] = []
    detailed_eval_rows: list[dict[str, Any]] = []
    confidence_model_mix_30d: list[dict[str, Any]] = []
    confidence_model_mix_latest_run: list[dict[str, Any]] = []
    latest_recommendation_run_id: str | None = None

    with get_engine().connect() as conn:
        dialect = conn.engine.dialect.name
        table_exists_cache: dict[str, bool] = {}
        col_exists_cache: dict[tuple[str, str], bool] = {}

        def _table_exists(table_name: str) -> bool:
            cached = table_exists_cache.get(table_name)
            if cached is not None:
                return cached
            if dialect == "sqlite":
                try:
                    row = conn.execute(
                        text(
                            """
                            SELECT 1
                            FROM sqlite_master
                            WHERE type='table' AND name=:t
                            LIMIT 1
                            """
                        ),
                        {"t": table_name},
                    ).first()
                except Exception:
                    table_exists_cache[table_name] = False
                    return False
                val = bool(row)
                table_exists_cache[table_name] = val
                return val
            row = conn.execute(
                text(
                    """
                    SELECT 1
                    FROM information_schema.tables
                    WHERE table_schema='public'
                      AND table_name=:t
                    LIMIT 1
                    """
                ),
                {"t": table_name},
            ).first()
            val = bool(row)
            table_exists_cache[table_name] = val
            return val

        def _table_has_column(table_name: str, col_name: str) -> bool:
            key = (table_name, col_name)
            cached = col_exists_cache.get(key)
            if cached is not None:
                return cached
            if not _table_exists(table_name):
                col_exists_cache[key] = False
                return False
            if dialect == "sqlite":
                try:
                    rows = conn.execute(text(f"PRAGMA table_info({table_name})")).mappings().all()
                except Exception:
                    col_exists_cache[key] = False
                    return False
                val = any(str(r.get("name") or "").lower() == col_name.lower() for r in rows)
                col_exists_cache[key] = val
                return val
            row = conn.execute(
                text(
                    """
                    SELECT 1
                    FROM information_schema.columns
                    WHERE table_schema='public'
                      AND table_name=:t
                      AND column_name=:c
                    LIMIT 1
                    """
                ),
                {"t": table_name, "c": col_name},
            ).first()
            val = bool(row)
            col_exists_cache[key] = val
            return val

        if _table_exists("screen_results") and _table_has_column("screen_results", "run_ts"):
            has_screen_region = _table_has_column("screen_results", "region")
            has_screen_user = _table_has_column("screen_results", "user_id")
            has_screen_status = _table_has_column("screen_results", "eligibility_status")
            if not screen_run_ts:
                sql = "SELECT MAX(run_ts) AS run_ts FROM screen_results WHERE 1=1"
                params: dict[str, Any] = {}
                if has_screen_region:
                    sql += " AND region=:region"
                    params["region"] = reg
                if has_screen_user:
                    sql += " AND user_id=:user_id"
                    params["user_id"] = user_id
                row = conn.execute(text(sql), params).mappings().first()
                screen_run_ts = (row or {}).get("run_ts")

            trend_run_sql = "SELECT DISTINCT run_ts FROM screen_results WHERE 1=1"
            trend_run_params: dict[str, Any] = {}
            if has_screen_region:
                trend_run_sql += " AND region=:region"
                trend_run_params["region"] = reg
            if has_screen_user:
                trend_run_sql += " AND user_id=:user_id"
                trend_run_params["user_id"] = user_id
            trend_run_sql += " ORDER BY run_ts DESC LIMIT 14"
            trend_runs = conn.execute(text(trend_run_sql), trend_run_params).mappings().all()
            trend_run_tss = [r.get("run_ts") for r in trend_runs if r.get("run_ts") is not None]
            if trend_run_tss:
                in_binds = ", ".join(f":rt_{i}" for i in range(len(trend_run_tss)))
                trend_sql = f"SELECT run_ts, COUNT(*) AS screened_total FROM screen_results WHERE run_ts IN ({in_binds})"
                trend_params: dict[str, Any] = {f"rt_{i}": rt for i, rt in enumerate(trend_run_tss)}
                if has_screen_region:
                    trend_sql += " AND region=:region"
                    trend_params["region"] = reg
                if has_screen_user:
                    trend_sql += " AND user_id=:user_id"
                    trend_params["user_id"] = user_id
                if has_screen_status:
                    trend_sql = (
                        f"SELECT run_ts, COUNT(*) AS screened_total, "
                        f"SUM(CASE WHEN lower(COALESCE(eligibility_status,''))='eligible' THEN 1 ELSE 0 END) AS eligible_total "
                        f"FROM screen_results WHERE run_ts IN ({in_binds})"
                    )
                    if has_screen_region:
                        trend_sql += " AND region=:region"
                    if has_screen_user:
                        trend_sql += " AND user_id=:user_id"
                trend_sql += " GROUP BY run_ts ORDER BY run_ts ASC"
                trend_rows = conn.execute(text(trend_sql), trend_params).mappings().all()
                for tr in trend_rows:
                    screened = int(tr.get("screened_total") or 0)
                    eligible_val = int(tr.get("eligible_total") or 0) if has_screen_status else None
                    screening_trend.append(
                        {
                            "ts": tr.get("run_ts"),
                            "screened_total": screened,
                            "eligible_total": eligible_val,
                            "eligible_pct": _pct(eligible_val or 0, screened) if eligible_val is not None else None,
                        }
                    )

            if screen_run_ts:
                sql = "SELECT COUNT(*) AS screened_total FROM screen_results WHERE run_ts=:run_ts"
                params = {"run_ts": screen_run_ts}
                if has_screen_region:
                    sql += " AND region=:region"
                    params["region"] = reg
                if has_screen_user:
                    sql += " AND user_id=:user_id"
                    params["user_id"] = user_id
                row = conn.execute(text(sql), params).mappings().first()
                screened_total = int((row or {}).get("screened_total") or 0)
                if universe_size <= 0:
                    universe_size = screened_total

                has_status = has_screen_status
                has_reason = _table_has_column("screen_results", "eligibility_reason")
                if has_status:
                    q = (
                        "SELECT "
                        "SUM(CASE WHEN lower(COALESCE(eligibility_status,''))='eligible' THEN 1 ELSE 0 END) AS eligible_total, "
                        "SUM(CASE WHEN lower(COALESCE(eligibility_status,''))<>'eligible' THEN 1 ELSE 0 END) AS ineligible_total "
                        "FROM screen_results WHERE run_ts=:run_ts"
                    )
                    p = {"run_ts": screen_run_ts}
                    if has_screen_region:
                        q += " AND region=:region"
                        p["region"] = reg
                    if has_screen_user:
                        q += " AND user_id=:user_id"
                        p["user_id"] = user_id
                    qrow = conn.execute(text(q), p).mappings().first()
                    eligible_total = int((qrow or {}).get("eligible_total") or 0)
                    ineligible_total = int((qrow or {}).get("ineligible_total") or 0)
                    if has_reason:
                        rq = (
                            "SELECT COALESCE(NULLIF(btrim(eligibility_reason), ''), 'unknown') AS reason, COUNT(*) AS cnt "
                            "FROM screen_results WHERE run_ts=:run_ts "
                            "AND lower(COALESCE(eligibility_status,''))<>'eligible'"
                        )
                        rp = {"run_ts": screen_run_ts}
                        if has_screen_region:
                            rq += " AND region=:region"
                            rp["region"] = reg
                        if has_screen_user:
                            rq += " AND user_id=:user_id"
                            rp["user_id"] = user_id
                        rq += " GROUP BY 1 ORDER BY cnt DESC"
                        for r in conn.execute(text(rq), rp).mappings().all():
                            eligibility_reason_counts[str(r.get("reason") or "unknown")] = int(r.get("cnt") or 0)
                else:
                    # Legacy schema: screen_results rows represent the screened-eligible shortlist.
                    eligible_total = screened_total
                    ineligible_total = 0

        if _table_exists("analyst_research") and _table_has_column("analyst_research", "run_ts"):
            has_research_region = _table_has_column("analyst_research", "region")
            has_research_user = _table_has_column("analyst_research", "user_id")
            if not analyst_run_ts:
                sql = "SELECT MAX(run_ts) AS run_ts FROM analyst_research WHERE 1=1"
                params = {}
                if has_research_region:
                    sql += " AND region=:region"
                    params["region"] = reg
                if has_research_user:
                    sql += " AND user_id=:user_id"
                    params["user_id"] = user_id
                row = conn.execute(text(sql), params).mappings().first()
                analyst_run_ts = (row or {}).get("run_ts")

            trend_sql = "SELECT DISTINCT run_ts FROM analyst_research WHERE 1=1"
            trend_params: dict[str, Any] = {}
            if has_research_region:
                trend_sql += " AND region=:region"
                trend_params["region"] = reg
            if has_research_user:
                trend_sql += " AND user_id=:user_id"
                trend_params["user_id"] = user_id
            trend_sql += " ORDER BY run_ts DESC LIMIT 14"
            trend_runs = conn.execute(text(trend_sql), trend_params).mappings().all()
            trend_run_tss = [r.get("run_ts") for r in trend_runs if r.get("run_ts") is not None]
            rank_counts: dict[Any, int] = {}
            if trend_run_tss:
                in_binds = ", ".join(f":ar_rt_{i}" for i in range(len(trend_run_tss)))
                rows_sql = f"SELECT run_ts, checklist_json FROM analyst_research WHERE run_ts IN ({in_binds})"
                rows_params = {f"ar_rt_{i}": rt for i, rt in enumerate(trend_run_tss)}
                if has_research_region:
                    rows_sql += " AND region=:region"
                    rows_params["region"] = reg
                if has_research_user:
                    rows_sql += " AND user_id=:user_id"
                    rows_params["user_id"] = user_id
                rows_sql += " ORDER BY run_ts ASC"
                trend_rows = conn.execute(text(rows_sql), rows_params).mappings().all()
                totals_by_run: dict[Any, int] = {}
                ready_by_run: dict[Any, int] = {}
                for tr in trend_rows:
                    rt = tr.get("run_ts")
                    if rt is None:
                        continue
                    totals_by_run[rt] = int(totals_by_run.get(rt) or 0) + 1
                    checklist = _json_obj(tr.get("checklist_json"), {})
                    readiness = _json_obj(checklist.get("readiness_gate"), {})
                    if bool(readiness.get("ready")):
                        ready_by_run[rt] = int(ready_by_run.get(rt) or 0) + 1

                if _table_exists("analyst_rankings"):
                    has_rank_region = _table_has_column("analyst_rankings", "region")
                    has_rank_user = _table_has_column("analyst_rankings", "user_id")
                    rank_sql = f"SELECT run_ts, COUNT(*) AS cnt FROM analyst_rankings WHERE run_ts IN ({in_binds})"
                    rank_params = {f"ar_rt_{i}": rt for i, rt in enumerate(trend_run_tss)}
                    if has_rank_region:
                        rank_sql += " AND region=:region"
                        rank_params["region"] = reg
                    if has_rank_user:
                        rank_sql += " AND user_id=:user_id"
                        rank_params["user_id"] = user_id
                    rank_sql += " GROUP BY run_ts"
                    rank_rows = conn.execute(text(rank_sql), rank_params).mappings().all()
                    rank_counts = {rr.get("run_ts"): int(rr.get("cnt") or 0) for rr in rank_rows}

                for rt in sorted(totals_by_run.keys()):
                    total_v = int(totals_by_run.get(rt) or 0)
                    ready_v = int(ready_by_run.get(rt) or 0)
                    ranked_v = int(rank_counts.get(rt) or 0)
                    readiness_trend.append(
                        {
                            "ts": rt,
                            "research_total": total_v,
                            "ready_total": ready_v,
                            "ranked_total": ranked_v,
                            "ready_pct": _pct(ready_v, total_v),
                            "ranked_pct_of_research": _pct(ranked_v, total_v),
                        }
                    )

            if analyst_run_ts:
                sql = (
                    "SELECT symbol, checklist_json, target_range, price_snapshot "
                    "FROM analyst_research WHERE run_ts=:run_ts"
                )
                params = {"run_ts": analyst_run_ts}
                if has_research_region:
                    sql += " AND region=:region"
                    params["region"] = reg
                if has_research_user:
                    sql += " AND user_id=:user_id"
                    params["user_id"] = user_id
                rows = conn.execute(text(sql), params).mappings().all()
                research_total = len(rows)

                if _table_exists("analyst_rankings"):
                    rq = "SELECT COUNT(*) AS ranked_total FROM analyst_rankings WHERE run_ts=:run_ts"
                    rp = {"run_ts": analyst_run_ts}
                    if _table_has_column("analyst_rankings", "region"):
                        rq += " AND region=:region"
                        rp["region"] = reg
                    if _table_has_column("analyst_rankings", "user_id"):
                        rq += " AND user_id=:user_id"
                        rp["user_id"] = user_id
                    rrow = conn.execute(text(rq), rp).mappings().first()
                    ranked_total = int((rrow or {}).get("ranked_total") or 0)

                for row in rows:
                    checklist = _json_obj(row.get("checklist_json"), {})
                    readiness = _json_obj(checklist.get("readiness_gate"), {})
                    metrics = _json_obj(readiness.get("metrics"), {})
                    reasons = _json_obj(readiness.get("reasons"), [])
                    if bool(readiness.get("ready")):
                        ready_total += 1
                    for reason in reasons:
                        key = str(reason or "").strip() or "unknown"
                        readiness_reason_counts[key] = int(readiness_reason_counts.get(key) or 0) + 1

                    evidence_docs = _to_float(metrics.get("evidence_docs"))
                    if evidence_docs is not None:
                        evidence_docs_vals.append(evidence_docs)

                    facts_av = _json_obj(checklist.get("facts_availability"), {})
                    if int(facts_av.get("revenue_points") or 0) > 0:
                        revenue_points_rows += 1
                    if int(facts_av.get("profit_points") or 0) > 0:
                        profit_points_rows += 1
                    if int(facts_av.get("fcf_points") or 0) > 0:
                        fcf_points_rows += 1

                    dqq = _json_obj(checklist.get("data_quality"), {})
                    dq_score = _to_float(dqq.get("score_0_100"))
                    if dq_score is not None:
                        dq_scores.append(dq_score)
                    dq_grade = str(dqq.get("grade") or "unknown").strip().lower() or "unknown"
                    dq_grade_counts[dq_grade] = int(dq_grade_counts.get(dq_grade) or 0) + 1

                    price_sanity = str(checklist.get("price_sanity") or "unknown").strip().lower() or "unknown"
                    price_sanity_counts[price_sanity] = int(price_sanity_counts.get(price_sanity) or 0) + 1

                    provider_errors = _json_obj(checklist.get("provider_errors"), [])
                    if provider_errors:
                        provider_error_rows += 1

                    target_range = _json_obj(row.get("target_range"), {})
                    if bool(target_range.get("available")):
                        target_available += 1

                    price_snapshot = _json_obj(row.get("price_snapshot"), {})
                    if _to_float(price_snapshot.get("price")) is not None:
                        price_available += 1
                    asof = _parse_ts(price_snapshot.get("asof_ts"))
                    if asof is not None:
                        age_h = (now - asof).total_seconds() / 3600.0
                        if age_h > 48.0:
                            stale_price_rows_48h += 1

        if _table_exists("external_source_snapshots"):
            rows = conn.execute(
                text(
                    """
                    SELECT source_id, status, asof_ts, updated_at, freshness_score, record_count
                    FROM (
                      SELECT source_id, status, asof_ts, updated_at, freshness_score, record_count,
                             ROW_NUMBER() OVER (
                               PARTITION BY source_id
                               ORDER BY COALESCE(asof_ts, updated_at) DESC, updated_at DESC
                             ) AS rn
                      FROM external_source_snapshots
                      WHERE region = :region
                    ) t
                    WHERE rn = 1
                    ORDER BY source_id
                    """
                ),
                {"region": reg},
            ).mappings().all()
            source_latest = [dict(r) for r in rows]

        validation_run_id = (production_validation or {}).get("validation_run_id")
        if validation_run_id and _table_exists("production_validation_findings"):
            rows = conn.execute(
                text(
                    """
                    SELECT check_name, severity, passed, details_json
                    FROM production_validation_findings
                    WHERE validation_run_id=:validation_run_id
                    ORDER BY check_name
                    """
                ),
                {"validation_run_id": validation_run_id},
            ).mappings().all()
            findings_by_name = {str(r.get("check_name") or ""): dict(r) for r in rows}

        if _table_exists("evaluation_runs"):
            latest_eval_rows = [
                dict(r)
                for r in conn.execute(
                    text(
                        """
                        SELECT eval_id, eval_type, status, created_at, summary_json
                        FROM (
                          SELECT eval_id, eval_type, status, created_at, summary_json,
                                 ROW_NUMBER() OVER (PARTITION BY eval_type ORDER BY created_at DESC) AS rn
                          FROM evaluation_runs
                          WHERE region=:region
                            AND eval_type IN (
                              'recommendation_backtest_offline',
                              'recommendation_backtest_shadow',
                              'calibration_offline',
                              'calibration_shadow'
                            )
                        ) t
                        WHERE rn=1
                        """
                    ),
                    {"region": reg},
                ).mappings().all()
            ]
            detailed_eval_rows = [
                dict(r)
                for r in conn.execute(
                    text(
                        """
                        SELECT eval_id, eval_type, status, created_at, summary_json
                        FROM evaluation_runs
                        WHERE region=:region
                          AND (
                            eval_type LIKE 'recommendation_%'
                            OR eval_type LIKE 'calibration_%'
                          )
                        ORDER BY created_at DESC
                        LIMIT 60
                        """
                    ),
                    {"region": reg},
                ).mappings().all()
            ]
            eval_rows = conn.execute(
                text(
                    """
                    SELECT eval_type, created_at, summary_json
                    FROM evaluation_runs
                    WHERE region=:region
                      AND eval_type IN (
                        'recommendation_backtest_offline',
                        'recommendation_backtest_shadow',
                        'calibration_offline',
                        'calibration_shadow',
                        'calibration_proxy'
                      )
                    ORDER BY created_at DESC
                    LIMIT 180
                    """
                ),
                {"region": reg},
            ).mappings().all()
            eval_day_stats: dict[tuple[str, str], dict[str, int]] = {}
            for row in eval_rows:
                created = _parse_ts(row.get("created_at"))
                if created is None:
                    continue
                day_key = created.date().isoformat()
                eval_type = str(row.get("eval_type") or "")
                category = "recommendation" if eval_type.startswith("recommendation_backtest_") else "calibration"
                summary = _json_obj(row.get("summary_json"), {})
                exit_criteria = _json_obj(summary.get("exit_criteria"), {})
                passed = bool(exit_criteria.get("passed"))
                key = (category, day_key)
                stat = eval_day_stats.get(key) or {"passed": 0, "total": 0}
                stat["total"] = int(stat["total"]) + 1
                if passed:
                    stat["passed"] = int(stat["passed"]) + 1
                eval_day_stats[key] = stat

            rec_days = sorted([k[1] for k in eval_day_stats.keys() if k[0] == "recommendation"])
            cal_days = sorted([k[1] for k in eval_day_stats.keys() if k[0] == "calibration"])
            for day_key in rec_days[-14:]:
                stat = eval_day_stats.get(("recommendation", day_key), {"passed": 0, "total": 0})
                total_v = int(stat.get("total") or 0)
                pass_v = int(stat.get("passed") or 0)
                eval_pass_trend_recommendation.append(
                    {
                        "ts": day_key,
                        "passed": pass_v,
                        "total": total_v,
                        "pass_pct": _pct(pass_v, total_v),
                    }
                )
            for day_key in cal_days[-14:]:
                stat = eval_day_stats.get(("calibration", day_key), {"passed": 0, "total": 0})
                total_v = int(stat.get("total") or 0)
                pass_v = int(stat.get("passed") or 0)
                eval_pass_trend_calibration.append(
                    {
                        "ts": day_key,
                        "passed": pass_v,
                        "total": total_v,
                        "pass_pct": _pct(pass_v, total_v),
                    }
                )

        if _table_exists("user_recommendations"):
            has_rec_region = _table_has_column("user_recommendations", "region")
            has_rec_created = _table_has_column("user_recommendations", "created_at")
            has_rec_model = _table_has_column("user_recommendations", "confidence_model_version")
            has_rec_run_id = _table_has_column("user_recommendations", "run_id")
            if has_rec_model:
                mix_sql = (
                    "SELECT COALESCE(NULLIF(TRIM(confidence_model_version), ''), 'legacy_v0') AS model_version, "
                    "COUNT(*) AS rows_count "
                    "FROM user_recommendations WHERE 1=1"
                )
                mix_params: dict[str, Any] = {}
                if has_rec_region:
                    mix_sql += " AND region=:region"
                    mix_params["region"] = reg
                if has_rec_created:
                    mix_sql += " AND created_at >= :since_30d"
                    mix_params["since_30d"] = now - timedelta(days=30)
                mix_sql += " GROUP BY 1 ORDER BY rows_count DESC, model_version ASC"
                mix_rows = conn.execute(text(mix_sql), mix_params).mappings().all()
                mix_total = sum(int(r.get("rows_count") or 0) for r in mix_rows)
                confidence_model_mix_30d = [
                    {
                        "model_version": str(r.get("model_version") or "legacy_v0"),
                        "rows": int(r.get("rows_count") or 0),
                        "pct": _pct(int(r.get("rows_count") or 0), mix_total),
                    }
                    for r in mix_rows
                ]

                if has_rec_run_id and has_rec_created:
                    latest_run_sql = "SELECT run_id FROM user_recommendations WHERE 1=1"
                    latest_run_params: dict[str, Any] = {}
                    if has_rec_region:
                        latest_run_sql += " AND region=:region"
                        latest_run_params["region"] = reg
                    latest_run_sql += " ORDER BY created_at DESC LIMIT 1"
                    latest_row = conn.execute(text(latest_run_sql), latest_run_params).mappings().first()
                    latest_recommendation_run_id = str((latest_row or {}).get("run_id") or "").strip() or None
                    if latest_recommendation_run_id:
                        latest_mix_sql = (
                            "SELECT COALESCE(NULLIF(TRIM(confidence_model_version), ''), 'legacy_v0') AS model_version, "
                            "COUNT(*) AS rows_count "
                            "FROM user_recommendations WHERE run_id=:run_id"
                        )
                        latest_mix_params: dict[str, Any] = {"run_id": latest_recommendation_run_id}
                        if has_rec_region:
                            latest_mix_sql += " AND region=:region"
                            latest_mix_params["region"] = reg
                        latest_mix_sql += " GROUP BY 1 ORDER BY rows_count DESC, model_version ASC"
                        latest_mix_rows = conn.execute(text(latest_mix_sql), latest_mix_params).mappings().all()
                        latest_mix_total = sum(int(r.get("rows_count") or 0) for r in latest_mix_rows)
                        confidence_model_mix_latest_run = [
                            {
                                "model_version": str(r.get("model_version") or "legacy_v0"),
                                "rows": int(r.get("rows_count") or 0),
                                "pct": _pct(int(r.get("rows_count") or 0), latest_mix_total),
                            }
                            for r in latest_mix_rows
                        ]

    dq_scores_sorted = sorted(dq_scores)
    dq_avg = round(sum(dq_scores_sorted) / len(dq_scores_sorted), 2) if dq_scores_sorted else None
    evidence_docs_avg = round(sum(evidence_docs_vals) / len(evidence_docs_vals), 2) if evidence_docs_vals else None

    source_status_counts: dict[str, int] = {}
    source_freshness_scores: list[float] = []
    stale_sources_7d = 0
    for src in source_latest:
        status = str(src.get("status") or "unknown").strip().lower() or "unknown"
        source_status_counts[status] = int(source_status_counts.get(status) or 0) + 1
        fs = _to_float(src.get("freshness_score"))
        if fs is not None:
            source_freshness_scores.append(fs)
        asof = _parse_ts(src.get("asof_ts")) or _parse_ts(src.get("updated_at"))
        if asof is not None and (now - asof).total_seconds() > 7 * 86400:
            stale_sources_7d += 1

    phase1_finding = findings_by_name.get("phase1_source_freshness") or {}
    phase1_details = _json_obj(phase1_finding.get("details_json"), {})
    phase1_missing = len(_json_obj(phase1_details.get("missing_sources"), []))
    phase1_stale = len(_json_obj(phase1_details.get("stale_sources"), []))
    phase1_errored = len(_json_obj(phase1_details.get("errored_sources"), []))

    rec_eval_offline = None
    rec_eval_shadow = None
    cal_eval_offline = None
    cal_eval_shadow = None
    if latest_eval_rows:
        eval_by_type = {str(r.get("eval_type") or ""): dict(r) for r in latest_eval_rows}
        rec_eval_offline = _extract_eval_snapshot(eval_by_type.get("recommendation_backtest_offline"))
        rec_eval_shadow = _extract_eval_snapshot(eval_by_type.get("recommendation_backtest_shadow"))
        cal_eval_offline = _extract_eval_snapshot(eval_by_type.get("calibration_offline"))
        cal_eval_shadow = _extract_eval_snapshot(eval_by_type.get("calibration_shadow"))

    eval_cards = [x for x in [rec_eval_offline, rec_eval_shadow, cal_eval_offline, cal_eval_shadow] if isinstance(x, dict)]
    eval_passed_count = sum(1 for x in eval_cards if bool(x.get("passed")))
    eval_detailed_runs = [snap for snap in (_extract_eval_snapshot(r) for r in detailed_eval_rows) if isinstance(snap, dict)]
    mix_30d_total = sum(int(r.get("rows") or 0) for r in confidence_model_mix_30d)
    mix_latest_total = sum(int(r.get("rows") or 0) for r in confidence_model_mix_latest_run)
    model_mix_30d_top = confidence_model_mix_30d[0] if confidence_model_mix_30d else {}
    model_mix_latest_top = confidence_model_mix_latest_run[0] if confidence_model_mix_latest_run else {}

    def _segment_diag(snapshot: dict[str, Any] | None) -> dict[str, Any] | None:
        if not isinstance(snapshot, dict):
            return None
        return {
            "active_segments": int(snapshot.get("active_segments") or 0),
            "required_active_segments": int(snapshot.get("required_active_segments") or 0),
            "segment_count": int(snapshot.get("segment_count") or 0),
            "segment_passed_count": int(snapshot.get("segment_passed_count") or 0),
            "segment_gate_ok": bool(snapshot.get("segment_gate_ok")),
            "largest_segment_name": snapshot.get("largest_segment_name"),
            "largest_segment_share_real": _to_float(snapshot.get("largest_segment_share_real")),
            "failing_active_segments": _json_obj(snapshot.get("failing_active_segments"), []),
            "segment_rows_top": _json_obj(snapshot.get("segment_rows_top"), []),
            "confidence_model_version": str(snapshot.get("confidence_model_version") or ""),
        }

    prod_summary = _json_obj((production_validation or {}).get("summary_json"), {})
    prod_passed = bool(prod_summary.get("passed"))
    recent_failures = len([r for r in runs_rows if str(r.get("status") or "") == "error"])
    blocker_checks = [
        str((v or {}).get("check_name") or "")
        for v in findings_by_name.values()
        if isinstance(v, dict) and str(v.get("severity") or "").lower() == "blocker" and not bool(v.get("passed"))
    ]
    health_status = "healthy"
    if (not prod_passed) or recent_failures > 0:
        health_status = "degraded"
    if phase1_missing > 0 or phase1_stale > 0 or phase1_errored > 0:
        health_status = "warning" if health_status == "healthy" else health_status

    funnel_rows: list[dict[str, Any]] = []
    funnel_steps: list[tuple[str, str, int | None]] = [
        ("universe_size", "Universe size", universe_size if universe_size > 0 else None),
        ("eligible_stocks", "Eligible stocks", eligible_total if eligible_total is not None else None),
        ("screened_stocks", "Screened stocks", screened_total if screened_total > 0 else None),
        ("analysed_stocks", "Analysed stocks", research_total if research_total > 0 else None),
        ("ready_stocks", "Ready", ready_total if ready_total > 0 else None),
        ("ranked_stocks", "Ranked", ranked_total if ranked_total > 0 else None),
    ]
    for key, label, symbols in funnel_steps:
        symbols_int = int(symbols) if symbols is not None else None
        pct_universe = _pct(symbols_int or 0, universe_size) if symbols_int is not None and universe_size > 0 else None
        if key == "universe_size" and universe_size > 0:
            pct_universe = 100.0
        funnel_rows.append(
            {
                "stage": key,
                "label": label,
                "symbols": symbols_int,
                "pct_universe": pct_universe,
            }
        )

    return {
        "health": {
            "status": health_status,
            "production_validation_passed": prod_passed,
            "validation_blockers": int(prod_summary.get("blockers") or 0),
            "validation_warnings": int(prod_summary.get("warnings") or 0),
            "recent_failed_runs": recent_failures,
            "blocker_checks": blocker_checks,
            "phase1_source_freshness": {
                "passed": bool(phase1_finding.get("passed", True)),
                "missing_sources": phase1_missing,
                "stale_sources": phase1_stale,
                "errored_sources": phase1_errored,
            },
            "sources_latest_count": len(source_latest),
            "source_status_counts": source_status_counts,
            "source_freshness_score_avg": round(sum(source_freshness_scores) / len(source_freshness_scores), 2)
            if source_freshness_scores
            else None,
            "sources_older_than_7d": stale_sources_7d,
        },
        "coverage": {
            "scope": {
                "mode": "service_backend",
                "user_id": user_id,
                "region": reg,
                "description": "Shared service-scope run used for ops monitoring.",
            },
            "funnel": {
                "universe_size": universe_size if universe_size > 0 else None,
                "rows": funnel_rows,
            },
            "screening": {
                "run_ts": screen_run_ts,
                "screened_total": screened_total,
                "eligible_total": eligible_total,
                "ineligible_total": ineligible_total,
                "eligible_pct": _pct(eligible_total or 0, screened_total) if eligible_total is not None else None,
                "ineligible_reasons_top": _top_counts(eligibility_reason_counts, limit=8),
            },
            "analysis": {
                "run_ts": analyst_run_ts,
                "research_total": research_total,
                "ready_total": ready_total,
                "not_ready_total": max(0, research_total - ready_total),
                "ranked_total": ranked_total,
                "ready_pct": _pct(ready_total, research_total),
                "ranked_pct_of_research": _pct(ranked_total, research_total),
                "ranked_pct_of_ready": _pct(ranked_total, ready_total),
                "not_ready_reasons_top": _top_counts(readiness_reason_counts, limit=10),
            },
        },
        "quality": {
            "availability": {
                "price_available_pct": _pct(price_available, research_total),
                "target_range_available_pct": _pct(target_available, research_total),
                "revenue_points_pct": _pct(revenue_points_rows, research_total),
                "profit_points_pct": _pct(profit_points_rows, research_total),
                "fcf_points_pct": _pct(fcf_points_rows, research_total),
                "provider_error_rows_pct": _pct(provider_error_rows, research_total),
                "stale_price_rows_48h_pct": _pct(stale_price_rows_48h, research_total),
                "evidence_docs_avg": evidence_docs_avg,
            },
            "data_quality": {
                "score_count": len(dq_scores_sorted),
                "score_avg": dq_avg,
                "score_p25": _quantile(dq_scores_sorted, 0.25),
                "score_p50": _quantile(dq_scores_sorted, 0.50),
                "score_p75": _quantile(dq_scores_sorted, 0.75),
                "grade_distribution": dq_grade_counts,
                "price_sanity_distribution": price_sanity_counts,
            },
        },
        "evals": {
            "cards_total": len(eval_cards),
            "cards_passed": eval_passed_count,
            "overall_pass_pct": _pct(eval_passed_count, len(eval_cards)) if eval_cards else None,
            "recommendation_offline": rec_eval_offline,
            "recommendation_shadow": rec_eval_shadow,
            "calibration_offline": cal_eval_offline,
            "calibration_shadow": cal_eval_shadow,
            "detailed_runs": eval_detailed_runs,
            "diagnostics": {
                "confidence_model_mix_30d": confidence_model_mix_30d,
                "confidence_model_mix_30d_rows_total": mix_30d_total,
                "confidence_model_mix_latest_run": confidence_model_mix_latest_run,
                "confidence_model_mix_latest_run_rows_total": mix_latest_total,
                "latest_recommendation_run_id": latest_recommendation_run_id,
                "dominant_model_30d": model_mix_30d_top.get("model_version"),
                "dominant_model_30d_pct": _to_float(model_mix_30d_top.get("pct")),
                "legacy_model_30d_pct": next(
                    (
                        _to_float(r.get("pct"))
                        for r in confidence_model_mix_30d
                        if str(r.get("model_version") or "") == "legacy_v0"
                    ),
                    None,
                ),
                "dominant_model_latest_run": model_mix_latest_top.get("model_version"),
                "dominant_model_latest_run_pct": _to_float(model_mix_latest_top.get("pct")),
                "segment_balance": {
                    "recommendation_shadow": _segment_diag(rec_eval_shadow),
                    "calibration_shadow": _segment_diag(cal_eval_shadow),
                },
            },
        },
        "trends": {
            "window_points": 14,
            "screening_eligible_pct": screening_trend,
            "analysis_readiness_pct": readiness_trend,
            "eval_pass_rate": {
                "recommendation": eval_pass_trend_recommendation,
                "calibration": eval_pass_trend_calibration,
            },
        },
    }


@router.get("/ops/summary", dependencies=[Depends(require_api_key)])
def ops_summary(region: str | None = None):
    user_id = _ops_user_id()
    ops_cfg = _ops_control_config_fast()
    runs_rows = _list_recent_runs_fast(limit=50)
    if not runs_rows:
        runs_rows = [_run_state_row(s) for s in queue.list_recent(limit=50)]
    screener_meta = _latest_screener_meta_fast(region=region, user_id=user_id)
    if not screener_meta:
        screener_meta = screener_latest_meta(region=region, user_id=user_id).get("meta")
    # Universe size for ops should come from discovery coverage, not screener batch size.
    discovery_meta = _latest_discovery_meta(region=region)
    if (not isinstance(discovery_meta, dict) or not discovery_meta.get("run_ts")) and isinstance(screener_meta, dict):
        if screener_meta.get("universe_run_ts") or screener_meta.get("run_ts"):
            discovery_meta = {
                "run_ts": screener_meta.get("universe_run_ts") or screener_meta.get("run_ts"),
                "status": "complete",
                "symbols": int(screener_meta.get("symbols_total") or screener_meta.get("symbols_processed") or 0),
                "region": region or "us",
            }
    doc_meta = _latest_docloader_meta_fast() or {}
    if not doc_meta:
        doc_meta = get_docloader_latest_meta() or {}
    analyst_meta = get_analyst_latest_meta(region=region, user_id=user_id)
    include_heavy = os.getenv("OPS_SUMMARY_INCLUDE_HEAVY", "0").strip().lower() in {"1", "true", "yes", "on"}
    industry_meta = get_latest_industry_analyst_meta(region=region, user_id=user_id) if include_heavy else None
    analyst_changes = {"changes": []}
    if include_heavy:
        try:
            analyst_changes = get_analyst_changes(limit=5, region=region, user_id=user_id)
        except Exception:
            analyst_changes = {"changes": []}
    quality_eval = get_latest_quality_eval(user_id=user_id, region=region) if include_heavy else None

    latest_rows = get_latest_rankings(limit=1, region=region, user_id=user_id)
    latest_shaped = _shape_analyst_row_dual_channel(serialize_row(latest_rows[0])) if latest_rows else None
    dq = (latest_shaped or {}).get("data_quality_v1") if isinstance(latest_shaped, dict) else None
    market_source_cfg = market_data.active_source_config(region=region)
    market_price_sources = list(market_source_cfg.get("market_price") or [])
    consensus_sources = list(market_source_cfg.get("consensus") or [])
    region_norm = (region or "us").strip().lower()
    if region_norm == "us":
        discovery_source_list = ["universe tables", "SEC ticker map", "market-data history", "SEC company facts"]
        discovery_source_policy: dict[str, Any] = {
            "universe_seed": ["universe_us"],
            "identity_mapping": ["SEC ticker map"],
            "market_history": market_price_sources,
            "fundamentals_enrichment": ["SEC company facts"],
            "metadata_fallbacks": ["existing screen_universe rows"],
        }
        docloader_sources = ["SEC EDGAR", "SEC XBRL companyfacts"]
    else:
        discovery_source_list = ["universe tables", "market-data history"]
        discovery_source_policy = {
            "universe_seed": ["universe_india"],
            "market_history": market_price_sources,
            "fundamentals_enrichment": [],
            "metadata_fallbacks": ["existing screen_universe rows"],
        }
        docloader_sources = ["NSE (India)"]

    failed_runs = [r for r in runs_rows if r.get("status") == "error"]
    discovery_ts = discovery_meta.get("run_ts") if isinstance(discovery_meta, dict) else None
    if isinstance(doc_meta, dict) and "ingestion_enabled" in doc_meta:
        doc_enabled = bool(doc_meta.get("ingestion_enabled"))
    else:
        doc_enabled = bool(get_doc_ingestion_enabled())
    stale_screener_minutes = int(ops_cfg.get("stale_screener_minutes") or 90)
    stale_docloader_minutes = int(ops_cfg.get("stale_docloader_minutes") or 180)
    screener_stage_status = _derive_stage_status(screener_meta, stale_after_minutes=stale_screener_minutes)
    filings_stage_status = _derive_stage_status(doc_meta, stale_after_minutes=stale_docloader_minutes)
    latest_docloader_run = next((r for r in runs_rows if str(r.get("job_name") or "") == "docloader.run_latest"), None)
    latest_deep_dive_run = next((r for r in runs_rows if str(r.get("job_name") or "") == "analyst.deep_dive"), None)
    latest_industry_run = next((r for r in runs_rows if str(r.get("job_name") or "") == "analyst.industry"), None)
    latest_quality_eval_run = next((r for r in runs_rows if str(r.get("job_name") or "") == "analyst.quality_eval"), None)
    if latest_docloader_run:
        doc_meta_ts = _parse_ts((doc_meta or {}).get("run_ts"))
        latest_docloader_ts = _parse_ts(latest_docloader_run.get("updated_at")) or _parse_ts(latest_docloader_run.get("created_at"))
        # Prefer durable run-state when it is at least as recent as docloader metadata.
        if not doc_meta_ts or (latest_docloader_ts and latest_docloader_ts >= doc_meta_ts):
            run_stage_status = _derive_stage_status_from_run_row(
                latest_docloader_run,
                stale_after_minutes=stale_docloader_minutes,
            )
            if run_stage_status != "missing":
                filings_stage_status = run_stage_status
    deep_dive_stage_status = (
        _derive_stage_status_from_run_row(latest_deep_dive_run, stale_after_minutes=stale_screener_minutes)
        if latest_deep_dive_run
        else "missing"
    )
    quality_eval_stage_status = (
        _derive_stage_status_from_run_row(latest_quality_eval_run, stale_after_minutes=stale_screener_minutes)
        if latest_quality_eval_run
        else ("complete" if quality_eval else "missing")
    )
    industry_stage_status = (
        _derive_stage_status_from_run_row(latest_industry_run, stale_after_minutes=stale_screener_minutes)
        if latest_industry_run
        else ("complete" if industry_meta and industry_meta.get("run_ts") else "missing")
    )
    analyst_stage_status = "complete" if analyst_meta and analyst_meta.get("run_ts") else "missing"
    external_sources = {"map": {"sources": [], "by_domain": {}}, "registry_rows": []}
    if include_heavy:
        try:
            external_sources = get_external_data_sources_report(region=region, sync_registry=False)
        except Exception:
            external_sources = {"map": {"sources": [], "by_domain": {}}, "registry_rows": []}
    phase1_snapshots = list_latest_phase1_snapshots(region=region)
    production_validation = get_latest_production_validation(region=region)
    prod_summary = production_validation.get("summary_json") if isinstance(production_validation, dict) else {}
    prod_passed = bool((prod_summary or {}).get("passed")) if isinstance(prod_summary, dict) else False
    prod_status = "missing"
    if production_validation:
        prod_status = "complete" if prod_passed else "failed"
    factory_metrics = _build_factory_metrics(
        region=region,
        user_id=user_id,
        discovery_meta=discovery_meta if isinstance(discovery_meta, dict) else None,
        screener_meta=screener_meta if isinstance(screener_meta, dict) else None,
        analyst_meta=analyst_meta if isinstance(analyst_meta, dict) else None,
        runs_rows=runs_rows,
        production_validation=production_validation if isinstance(production_validation, dict) else None,
    )

    return {
        "region": region or "us",
        "screener_meta": screener_meta,
        "discovery_meta": serialize_row(discovery_meta),
        "docloader_meta": doc_meta,
        "analyst_meta": analyst_meta,
        "industry_analyst_meta": serialize_row(industry_meta) if industry_meta else None,
        "analyst_changes": analyst_changes,
        "runs": {"count": len(runs_rows), "results": runs_rows},
        "data_sources": {
            "discovery_screener": discovery_source_list,
            "discovery_screener_policy": discovery_source_policy,
            "docloader": docloader_sources,
            "market_price": market_price_sources,
            "consensus": consensus_sources,
            "news": ["marketaux"],
            "market_data_policy": market_source_cfg,
            "external_map": external_sources.get("map"),
            "source_registry_rows": len(external_sources.get("registry_rows") or []),
            "phase1_latest_snapshots": len(phase1_snapshots),
        },
        "pipeline": {
            "discovery": "ready" if discovery_ts else "missing",
            "screener": screener_stage_status,
            "docloader": filings_stage_status,
            "filings_ingestion": "enabled" if doc_enabled else "disabled",
            "filings_status": filings_stage_status,
            "analyst": analyst_stage_status,
            "industry_analyst": industry_stage_status,
            "deep_dive": deep_dive_stage_status,
            "quality_eval": quality_eval_stage_status,
            "production_validation": prod_status,
        },
        "quality_checks": {
            "analyst_data_quality": dq,
            "analyst_changes_count": len((analyst_changes or {}).get("changes") or []),
            "latest_quality_eval": serialize_row(quality_eval) if quality_eval else None,
            "latest_production_validation": serialize_row(production_validation) if production_validation else None,
            "failed_runs_recent": len(failed_runs),
            "latest_failure": failed_runs[0] if failed_runs else None,
        },
        "factory_metrics": factory_metrics,
        "ops_config": serialize_row(ops_cfg),
    }


@router.get("/ops/data-sources/map", dependencies=[Depends(require_api_key)])
def ops_data_sources_map(region: str | None = None, sync_registry: bool = False):
    return get_external_data_sources_report(region=region, sync_registry=bool(sync_registry))


@router.post("/ops/data-sources/sync", dependencies=[Depends(require_api_key)])
def ops_data_sources_sync(req: SourceRegistrySyncReq):
    return sync_source_quality_registry(region=req.region)


@router.post("/ops/phase1/sources/refresh", dependencies=[Depends(require_api_key)])
def ops_phase1_sources_refresh(req: Phase1SourcesRefreshReq):
    reg = (req.region or "us").strip().lower() or "us"
    running = _latest_running_run_for("phase1.sources.refresh")
    if running:
        return {
            "ok": False,
            "message": "Phase-1 source refresh already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "scope": "service",
            "region": reg,
        }
    payload = {
        "region": reg,
        "source_ids": req.source_ids,
        "allow_external": bool(req.allow_external),
        "strict": bool(req.strict),
    }
    state = queue.submit(
        job_name="phase1.sources.refresh",
        payload=payload,
        max_attempts=1,
        fn=lambda: run_phase1_sources_refresh(
            region=reg,
            source_ids=req.source_ids,
            allow_external=bool(req.allow_external),
            strict=bool(req.strict),
        ),
    )
    return {
        "ok": True,
        "message": "Phase-1 source refresh started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
        **payload,
    }


@router.get("/ops/phase1/sources/latest", dependencies=[Depends(require_api_key)])
def ops_phase1_sources_latest(region: str | None = None):
    reg = (region or "us").strip().lower() or "us"
    rows = list_latest_phase1_snapshots(region=reg)
    return {
        "region": reg,
        "count": len(rows),
        "snapshots": [serialize_row(r) for r in rows],
        "scope": "service",
    }


@router.post("/ops/validation/production/run", dependencies=[Depends(require_api_key)])
def ops_validation_production_run(req: ProductionValidationRunReq):
    reg = (req.region or "us").strip().lower() or "us"
    running = _latest_running_run_for("validation.production.run")
    if running:
        return {
            "ok": False,
            "message": "Production validation already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "scope": "service",
            "region": reg,
        }
    payload = {
        "region": reg,
        "strict": bool(req.strict),
        "run_scope": "ops",
    }
    state = queue.submit(
        job_name="validation.production.run",
        payload=payload,
        max_attempts=1,
        fn=lambda: run_production_validation(
            region=reg,
            strict=bool(req.strict),
            run_scope="ops",
        ),
    )
    return {
        "ok": True,
        "message": "Production validation started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
        **payload,
    }


@router.get("/ops/validation/production/latest", dependencies=[Depends(require_api_key)])
def ops_validation_production_latest(region: str | None = None):
    row = get_latest_production_validation(region=region)
    return {"validation": serialize_row(row) if row else None, "scope": "service"}


@router.get("/ops/config", dependencies=[Depends(require_api_key)])
def ops_config_get():
    return {"config": serialize_row(get_ops_control_config())}


@router.post("/ops/config", dependencies=[Depends(require_api_key)])
def ops_config_set(req: OpsControlConfigReq):
    patch = req.model_dump(exclude_unset=True)
    cfg = set_ops_control_config(patch)
    return {"ok": True, "item": serialize_row(cfg)}


@router.get("/ops/llm-config", dependencies=[Depends(require_api_key)])
def ops_llm_config_get():
    return list_llm_configs()


@router.patch("/ops/llm-config/{use_case}", dependencies=[Depends(require_api_key)])
def ops_llm_config_set(use_case: str, req: LLMConfigPatchReq):
    try:
        cfg = set_llm_config(use_case, req.model_dump(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e
    return {"ok": True, "item": serialize_row(cfg)}


def _retry_run_by_state(state: Any) -> dict[str, Any]:
    payload = state.payload_json or {}
    job_name = str(state.job_name or "")
    if job_name == "docloader.bulk_facts_baseline":
        running = _latest_running_run_for("docloader.bulk_facts_baseline")
        if running:
            return {
                "run_id": running.get("run_id"),
                "run_status": running.get("status"),
                "job_name": "docloader.bulk_facts_baseline",
                "message": "Doc loader bulk-facts baseline already running.",
            }
        region = payload.get("region")
        limit_symbols = payload.get("limit_symbols")
        target_run_ts = payload.get("target_run_ts")
        next_state = queue.submit(
            job_name="docloader.bulk_facts_baseline",
            payload={"region": region, "limit_symbols": limit_symbols, "target_run_ts": target_run_ts},
            max_attempts=2,
            fn=lambda: run_doc_loader_bulk_facts_baseline(
                region=region,
                limit_symbols=limit_symbols,
                target_run_ts=target_run_ts,
            ),
        )
        return {
            "run_id": next_state.run_id,
            "run_status": next_state.status,
            "job_name": "docloader.bulk_facts_baseline",
        }

    if job_name == "docloader.run_latest":
        running = _latest_running_run_for("docloader.run_latest")
        if running:
            return {
                "run_id": running.get("run_id"),
                "run_status": running.get("status"),
                "job_name": "docloader.run_latest",
                "message": "Doc loader already running.",
            }
        region = payload.get("region")
        limit = payload.get("limit")
        target_run_ts = payload.get("target_run_ts")
        mode = payload.get("mode")
        next_state = queue.submit(
            job_name="docloader.run_latest",
            payload={"limit": limit, "target_run_ts": target_run_ts, "mode": mode, "region": region},
            max_attempts=2,
            fn=lambda: run_doc_loader_latest(limit, target_run_ts, region, mode),
        )
        return {"run_id": next_state.run_id, "run_status": next_state.status, "job_name": "docloader.run_latest"}

    if job_name == "analyst.pipeline":
        region = payload.get("region")
        req = AnalystPipelineReq(
            top_n=payload.get("top_n"),
            process_limit=payload.get("process_limit"),
            ideas_limit=payload.get("ideas_limit"),
            doc_limit=payload.get("doc_limit"),
            deep_dive_top_n=payload.get("deep_dive_top_n"),
            target_run_ts=payload.get("target_run_ts"),
        )
        user_id = str(payload.get("user_id") or _ops_user_id())
        next_state = queue.submit(
            job_name="analyst.pipeline",
            payload={
                "top_n": req.top_n,
                "process_limit": req.process_limit,
                "ideas_limit": req.ideas_limit,
                "doc_limit": req.doc_limit,
                "deep_dive_top_n": req.deep_dive_top_n,
                "target_run_ts": req.target_run_ts,
                "region": region,
                "user_id": user_id,
            },
            max_attempts=2,
            fn=lambda: _analyst_pipeline_task(req, region, user_id),
        )
        return {"run_id": next_state.run_id, "run_status": next_state.status, "job_name": "analyst.pipeline"}

    if job_name == "analyst.deep_dive":
        region = payload.get("region")
        user_id = str(payload.get("user_id") or _ops_user_id())
        symbols_raw = payload.get("symbols")
        symbols = symbols_raw if isinstance(symbols_raw, list) else None
        top_n = payload.get("top_n")
        run_ref = payload.get("run_ref")
        changed_only = payload.get("changed_only")
        max_symbols = payload.get("max_symbols")
        runtime_budget_seconds = payload.get("runtime_budget_seconds")
        next_state = queue.submit(
            job_name="analyst.deep_dive",
            payload={
                "region": region,
                "user_id": user_id,
                "symbols": symbols,
                "top_n": top_n,
                "run_ref": run_ref,
                "changed_only": changed_only,
                "max_symbols": max_symbols,
                "runtime_budget_seconds": runtime_budget_seconds,
            },
            max_attempts=2,
            fn=lambda: run_analyst_deep_dive(
                user_id=user_id,
                region=region,
                symbols=symbols,
                top_n=top_n,
                run_ref=run_ref,
                changed_only=changed_only,
                max_symbols=max_symbols,
                runtime_budget_seconds=runtime_budget_seconds,
            ),
        )
        return {"run_id": next_state.run_id, "run_status": next_state.status, "job_name": "analyst.deep_dive"}

    if job_name == "analyst.quality_eval":
        region = payload.get("region")
        user_id = str(payload.get("user_id") or _ops_user_id())
        sample_size = int(payload.get("sample_size") or 25)
        data_ready_only = bool(payload.get("data_ready_only"))
        next_state = queue.submit(
            job_name="analyst.quality_eval",
            payload={"region": region, "user_id": user_id, "sample_size": sample_size, "data_ready_only": data_ready_only},
            max_attempts=2,
            fn=lambda: run_quality_eval(
                user_id=user_id,
                region=region,
                sample_size=sample_size,
                data_ready_only=data_ready_only,
            ),
        )
        return {"run_id": next_state.run_id, "run_status": next_state.status, "job_name": "analyst.quality_eval"}

    if job_name == "docloader.object_store_backfill":
        running = _latest_running_run_for("docloader.object_store_backfill")
        if running:
            return {
                "run_id": running.get("run_id"),
                "run_status": running.get("status"),
                "job_name": "docloader.object_store_backfill",
                "message": "Doc object-store backfill already running.",
            }
        limit = payload.get("limit")
        batch_size = payload.get("batch_size")
        trim_db_content = payload.get("trim_db_content")
        next_state = queue.submit(
            job_name="docloader.object_store_backfill",
            payload={
                "limit": limit,
                "batch_size": batch_size,
                "trim_db_content": trim_db_content,
            },
            max_attempts=2,
            fn=lambda: run_doc_object_store_backfill(
                limit=limit,
                batch_size=batch_size,
                trim_db_content=trim_db_content,
            ),
        )
        return {
            "run_id": next_state.run_id,
            "run_status": next_state.status,
            "job_name": "docloader.object_store_backfill",
        }

    if job_name == "analyst.packets_backfill":
        running = _latest_running_run_for("analyst.packets_backfill")
        if running:
            return {
                "run_id": running.get("run_id"),
                "run_status": running.get("status"),
                "job_name": "analyst.packets_backfill",
                "message": "Analyst packets backfill already running.",
            }
        limit = payload.get("limit")
        batch_size = payload.get("batch_size")
        filter_user_id = payload.get("filter_user_id")
        filter_region = payload.get("filter_region")
        next_state = queue.submit(
            job_name="analyst.packets_backfill",
            payload={
                "limit": limit,
                "batch_size": batch_size,
                "filter_user_id": filter_user_id,
                "filter_region": filter_region,
            },
            max_attempts=2,
            fn=lambda: run_analysis_packets_backfill(
                limit=limit,
                batch_size=batch_size,
                filter_user_id=filter_user_id,
                filter_region=filter_region,
            ),
        )
        return {
            "run_id": next_state.run_id,
            "run_status": next_state.status,
            "job_name": "analyst.packets_backfill",
        }

    if job_name == "user.recommendations.backfill":
        running = _latest_running_run_for("user.recommendations.backfill")
        if running:
            return {
                "run_id": running.get("run_id"),
                "run_status": running.get("status"),
                "job_name": "user.recommendations.backfill",
                "message": "User recommendations history backfill already running.",
            }
        region = payload.get("region")
        user_ids = payload.get("user_ids") if isinstance(payload.get("user_ids"), list) else None
        days = int(payload.get("days") or 240)
        day_step = int(payload.get("day_step") or 2)
        candidate_limit = int(payload.get("candidate_limit") or 120)
        recommendation_limit = int(payload.get("recommendation_limit") or 12)
        run_gate = bool(payload.get("run_gate", True))
        confidence_model_version = payload.get("confidence_model_version")
        next_state = queue.submit(
            job_name="user.recommendations.backfill",
            payload={
                "region": region,
                "user_ids": user_ids,
                "days": days,
                "day_step": day_step,
                "candidate_limit": candidate_limit,
                "recommendation_limit": recommendation_limit,
                "run_gate": run_gate,
                "confidence_model_version": confidence_model_version,
            },
            max_attempts=1,
            fn=lambda: run_user_recommendations_history_backfill(
                region=region,
                user_ids=user_ids,
                days=days,
                day_step=day_step,
                candidate_limit=candidate_limit,
                recommendation_limit=recommendation_limit,
                run_gate=run_gate,
                confidence_model_version=confidence_model_version,
            ),
        )
        return {
            "run_id": next_state.run_id,
            "run_status": next_state.status,
            "job_name": "user.recommendations.backfill",
        }

    if job_name == "market_data.sync_prices":
        running = _latest_running_run_for("market_data.sync_prices")
        if running:
            return {
                "run_id": running.get("run_id"),
                "run_status": running.get("status"),
                "job_name": "market_data.sync_prices",
                "message": "Market-data sync already running.",
            }
        region = payload.get("region")
        limit_symbols = payload.get("limit_symbols")
        batch_size = payload.get("batch_size")
        lookback_days = payload.get("lookback_days")
        force_refresh = payload.get("force_refresh")
        next_state = queue.submit(
            job_name="market_data.sync_prices",
            payload={
                "region": region,
                "limit_symbols": limit_symbols,
                "batch_size": batch_size,
                "lookback_days": lookback_days,
                "force_refresh": force_refresh,
            },
            max_attempts=2,
            fn=lambda: run_market_price_sync(
                region=region,
                limit_symbols=limit_symbols,
                batch_size=batch_size,
                lookback_days=lookback_days,
                force_refresh=bool(force_refresh),
            ),
        )
        return {
            "run_id": next_state.run_id,
            "run_status": next_state.status,
            "job_name": "market_data.sync_prices",
        }

    if job_name == "shared_data.refresh":
        running = _latest_running_run_for("shared_data.refresh")
        if running:
            return {
                "run_id": running.get("run_id"),
                "run_status": running.get("status"),
                "job_name": "shared_data.refresh",
                "message": "Shared-data refresh already running.",
            }
        next_state = queue.submit(
            job_name="shared_data.refresh",
            payload=payload,
            max_attempts=2,
            fn=lambda: run_shared_data_refresh(
                region=payload.get("region"),
                discovery=bool(payload.get("discovery", True)),
                docloader_bulk_facts=bool(payload.get("docloader_bulk_facts", False)),
                docloader=bool(payload.get("docloader", True)),
                market_data_sync=bool(payload.get("market_data_sync", False)),
                doc_limit=payload.get("doc_limit"),
                target_run_ts=payload.get("target_run_ts"),
                doc_mode=payload.get("doc_mode"),
                bulk_limit_symbols=payload.get("bulk_limit_symbols"),
                market_limit_symbols=payload.get("market_limit_symbols"),
                market_batch_size=int(payload.get("market_batch_size") or 100),
                market_lookback_days=int(payload.get("market_lookback_days") or 400),
                market_force_refresh=bool(payload.get("market_force_refresh", False)),
            ),
        )
        return {
            "run_id": next_state.run_id,
            "run_status": next_state.status,
            "job_name": "shared_data.refresh",
        }

    if job_name == "shared_analyst.refresh":
        running = _latest_running_run_for("shared_analyst.refresh")
        if running:
            return {
                "run_id": running.get("run_id"),
                "run_status": running.get("status"),
                "job_name": "shared_analyst.refresh",
                "message": "Shared-analyst refresh already running.",
            }
        next_state = queue.submit(
            job_name="shared_analyst.refresh",
            payload=payload,
            max_attempts=2,
            fn=lambda: run_shared_analyst_refresh(
                region=payload.get("region"),
                user_id=str(payload.get("user_id") or _ops_user_id()),
                top_n=payload.get("top_n"),
                process_limit=payload.get("process_limit"),
                ideas_limit=int(payload.get("ideas_limit") or 10),
                valuation_methodology=payload.get("valuation_methodology"),
                run_industry_step=bool(payload.get("run_industry_step", True)),
                industry_top_n=payload.get("industry_top_n"),
                industry_min_symbols=int(payload.get("industry_min_symbols") or 3),
                run_quality_eval_step=bool(payload.get("run_quality_eval_step", False)),
                quality_eval_sample_size=int(payload.get("quality_eval_sample_size") or 25),
                quality_eval_data_ready_only=bool(payload.get("quality_eval_data_ready_only", True)),
            ),
        )
        return {
            "run_id": next_state.run_id,
            "run_status": next_state.status,
            "job_name": "shared_analyst.refresh",
        }

    if job_name == "analyst.industry":
        running = _latest_running_run_for("analyst.industry")
        if running:
            return {
                "run_id": running.get("run_id"),
                "run_status": running.get("status"),
                "job_name": "analyst.industry",
                "message": "Industry analyst already running.",
            }
        region = payload.get("region")
        user_id = str(payload.get("user_id") or _ops_user_id())
        top_n = payload.get("top_n")
        min_symbols_per_industry = int(payload.get("min_symbols_per_industry") or 3)
        next_state = queue.submit(
            job_name="analyst.industry",
            payload={
                "region": region,
                "user_id": user_id,
                "top_n": top_n,
                "min_symbols_per_industry": min_symbols_per_industry,
            },
            max_attempts=2,
            fn=lambda: run_industry_analyst_latest(
                region=region,
                user_id=user_id,
                top_n=top_n,
                min_symbols_per_industry=min_symbols_per_industry,
            ),
        )
        return {
            "run_id": next_state.run_id,
            "run_status": next_state.status,
            "job_name": "analyst.industry",
        }

    if job_name == "analyst.agent.pipeline":
        session_id = str(payload.get("session_id") or "")
        if not session_id:
            raise HTTPException(status_code=400, detail="Missing session_id in payload for analyst.agent.pipeline")
        artifact_id = payload.get("artifact_id")
        region = payload.get("region")
        user_id = str(payload.get("user_id") or _ops_user_id())
        next_state = queue.submit(
            job_name="analyst.agent.pipeline",
            payload={
                "session_id": session_id,
                "artifact_id": artifact_id,
                "region": region,
                "user_id": user_id,
            },
            max_attempts=1,
            fn=lambda: run_agent_artifact(
                session_id=session_id,
                artifact_id=artifact_id,
                region_override=region,
                user_id=user_id,
            ),
        )
        return {
            "run_id": next_state.run_id,
            "run_status": next_state.status,
            "job_name": "analyst.agent.pipeline",
        }

    if job_name == "eval.outcomes.materialize":
        region = payload.get("region")
        max_rows = int(payload.get("max_rows") or 50000)
        lookback_days = int(payload.get("lookback_days") or 730)
        mature_only = bool(payload.get("mature_only", False))
        next_state = queue.submit(
            job_name="eval.outcomes.materialize",
            payload={
                "region": region,
                "max_rows": max_rows,
                "lookback_days": lookback_days,
                "mature_only": mature_only,
            },
            max_attempts=1,
            fn=lambda: run_outcomes_pit_materialization(
                region=region,
                max_rows=max_rows,
                lookback_days=lookback_days,
                mature_only=mature_only,
            ),
        )
        return {
            "run_id": next_state.run_id,
            "run_status": next_state.status,
            "job_name": "eval.outcomes.materialize",
        }

    raise HTTPException(status_code=400, detail=f"Retry not supported for job: {job_name}")


@router.post("/ops/runs/{run_id}/retry", dependencies=[Depends(require_api_key)])
def ops_retry_run(run_id: str):
    state = queue.get(run_id)
    if not state:
        raise HTTPException(status_code=404, detail="run_id not found")
    out = _retry_run_by_state(state)
    return {"ok": True, "message": "Retry submitted.", "retry_of": run_id, **out}


@router.get("/analyst/config")
def analyst_config(user_id: str = Depends(get_authenticated_user_id)):
    config = get_analyst_config_db(user_id=user_id)
    return {"config": config}


@router.post("/analyst/config")
def analyst_config_update(config: AnalystConfig, user_id: str = Depends(get_authenticated_user_id)):
    row = set_analyst_config_db(config.model_dump(), user_id=user_id)
    return {"ok": True, "config": row}


@router.get("/analyst/profile")
def analyst_profile(region: str | None = None, user_id: str = Depends(get_authenticated_user_id)):
    row = analyst_profile_store.get_profile(user_id=user_id, region=region)
    return {"profile": serialize_row(row)}


@router.post("/analyst/profile")
def analyst_profile_update(
    req: AnalystProfileReq,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    row = analyst_profile_store.upsert_profile(
        user_id=user_id,
        region=region,
        screener_methodology=req.screener_methodology,
        valuation_methodology=req.valuation_methodology,
        methodology_visibility=req.methodology_visibility,
        risk_profile=req.risk_profile,
        source="manual",
    )
    return {"ok": True, "profile": serialize_row(row)}


def _ipo_research_symbol_payload(ipo_row: dict, deep) -> dict:
    """Shape an ipo_research row for the standard symbol hero.

    SymbolHero/DawoCallCard read target_range.{expected,target_base,target_low,
    target_high} to render the headline target + bear/base/bull rail, but the
    IPO analyst persists target_range.{low,base,high}. Map the IPO keys onto the
    hero's keys so a freshly-listed IPO shows its real target (e.g. SPCX $195
    base, $140/$250 rail) instead of a blank one.
    """
    r = dict(ipo_row)
    tr = r.get("target_range")
    if isinstance(tr, dict) and tr.get("base") is not None:
        r["target_range"] = {
            **tr,
            "expected": tr.get("base"),
            "target_base": tr.get("base"),
            "target_low": tr.get("low"),
            "target_high": tr.get("high"),
        }
    return {
        "research": r,
        "facts": None,
        "narrative": None,
        "signals": None,
        "deep_dive": serialize_row(deep) if deep else None,
        "disclosure": DISCLOSURE_TEXT,
        "is_ipo": True,
    }


@router.get("/analyst/research", dependencies=[Depends(rate_limit("20/minute"))])
def analyst_research(
    symbol: str,
    run_ts: str | None = None,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Lead Analyst output for a single symbol.

    Policy (2026-04-17):
      - Cache hit: return immediately. Starter gets shaped (limited) view;
        Pro gets full view. Viewing cached data never counts against quota.
      - Cache miss: ensure_analysis_for_click() decides whether to enqueue.
        - Pro: enqueue unconditionally, return 202 pending.
        - Starter: if daily quota remains, increment + enqueue + 202.
          If quota exhausted, 429 upgrade_required.
    """
    # Demand-driven raw-data refresh (non-blocking).
    try:
        from app.engines.pipeline_orchestrator import ensure_fresh
        ensure_fresh(symbol.upper(), sources=["consensus", "price"], region=region or "us")
    except Exception:
        pass

    row = get_analyst_research(symbol=symbol, run_ts=run_ts, region=region, user_id=user_id)
    deep = get_latest_deep_insight(symbol=symbol, user_id=user_id, region=region)

    # ── IPO symbols take PRECEDENCE over any standard row ──
    # The IPO analyst is purpose-built for a freshly-listed name with no earnings
    # history, consensus, or peer comps. The standard Lead Analyst mis-reads a
    # just-listed IPO as a momentum "spike" and mean-reverts it to a nonsensical
    # floor (e.g. SPCX → ~$11 for a $1.77T company), so whenever the symbol is an
    # active IPO and IPO research exists, prefer it even if a stale standard row
    # is present. Once the IPO graduates (status leaves upcoming/priced/trading)
    # _is_ipo_symbol returns False and the standard pipeline takes back over.
    try:
        from app.engines.analysis_eligibility import _is_ipo_symbol
        if _is_ipo_symbol(symbol.upper(), region or "us"):
            from app.engines.ipo_analyst import get_latest_ipo_research
            ipo_row = get_latest_ipo_research(symbol.upper(), region or "us")
            if ipo_row:
                return _ipo_research_symbol_payload(ipo_row, deep)
    except Exception:
        pass

    # ── IPO fallback: if no analyst_research, check ipo_research ──
    if not row:
        try:
            from app.engines.ipo_analyst import get_latest_ipo_research
            ipo_row = get_latest_ipo_research(symbol.upper(), region or "us")
            if ipo_row:
                return _ipo_research_symbol_payload(ipo_row, deep)
        except Exception:
            pass

    # ── Cache miss: delegate to analysis_eligibility for trigger policy ──
    if not row:
        try:
            from app.engines.analysis_eligibility import ensure_analysis_for_click
            trigger = ensure_analysis_for_click(user_id, symbol, region or "us")
        except Exception:
            trigger = {"status": "blocked", "reason": "trigger_failed"}

        # If IPO analysis just completed synchronously, read and return it
        if trigger.get("is_ipo") and trigger.get("status") == "ready":
            try:
                from app.engines.ipo_analyst import get_latest_ipo_research
                ipo_row = get_latest_ipo_research(symbol.upper(), region or "us")
                if ipo_row:
                    return _ipo_research_symbol_payload(ipo_row, deep)
            except Exception:
                pass

        if trigger.get("status") == "blocked" and trigger.get("reason") == "starter_quota":
            raise HTTPException(
                status_code=429,
                detail={
                    "detail": "upgrade_required",
                    "feature": "research_limit",
                    "used": trigger.get("used"),
                    "limit": trigger.get("limit"),
                    "upgrade_url": "/pricing",
                },
            )

        # Pending (enqueued) or any other soft-blocked reason — return a
        # placeholder payload the UI can render as a loading state.
        # 2026-05-20 Phase B — include run_id so the frontend can poll
        # /analyst/progress/{run_id} for the stage-by-stage checklist.
        return {
            "research": None,
            "facts": None,
            "narrative": None,
            "signals": None,
            "deep_dive": serialize_row(deep) if deep else None,
            "disclosure": DISCLOSURE_TEXT,
            "status": "pending" if trigger.get("status") == "pending" else "unavailable",
            "run_id": trigger.get("run_id") if trigger.get("status") == "pending" else None,
            "message": (
                "Building the model for this name — usually under a minute. "
                "Refresh this page shortly."
                if trigger.get("status") == "pending"
                else "Analysis is not available for this symbol right now."
            ),
        }

    # ── Cache hit: shape per tier, never consumes quota ──
    shaped = _shape_research_dual_channel(serialize_row(row))

    # Step 4 — the layer-owned fields come from their layers, not from this
    # row. Read-only and per-field: a layer that refuses leaves the row's
    # value alone and says so in `field_sources`. Every reader moves at once.
    try:
        from ..engines.brief_layers import overlay as _overlay_layers
        shaped = _overlay_layers(shaped, symbol.upper(), region or "us")
    except Exception as _ol_e:
        log.warning("analyst_research(%s): layer overlay skipped: %s", symbol, _ol_e)

    shaped["deep_dive"] = serialize_row(deep) if deep else None
    shaped["disclosure"] = DISCLOSURE_TEXT

    if settings.PLAN_GATING_ENABLED:
        try:
            from app.engines.billing import is_plan_at_least
            if not is_plan_at_least(user_id, "pro"):
                # Starter sees a limited view of cached analysis — no quota
                # consumption. Fresh-run gating already happened at trigger.
                signals_all = shaped.get("signals") or {}
                top_3_signals = dict(list(signals_all.items())[:3]) if signals_all else {}
                research = shaped.get("research") or {}
                return {
                    "research": {
                        "symbol": research.get("symbol"),
                        # `analyst_research` stores the verdict as `view`;
                        # `analyst_rankings` calls it `analyst_view`. Reading
                        # only the latter here blanked the verdict for every
                        # Starter user. Accept both (see reasoning_artifact.py,
                        # which fixes this class of bug at the contract level).
                        "analyst_view": research.get("view") or research.get("analyst_view"),
                        "conviction": research.get("conviction"),
                        "thesis": research.get("thesis"),
                        "run_ts": research.get("run_ts"),
                    },
                    "facts": None,
                    "narrative": {
                        "summary": (shaped.get("narrative") or {}).get("summary"),
                        "thesis": (shaped.get("narrative") or {}).get("thesis"),
                        "risks": None,
                        "quotes": None,
                        "catalysts": None,
                        "red_flags": None,
                        "bull_cases": None,
                        "bear_cases": None,
                    },
                    "signals": top_3_signals,
                    "price_snapshot": shaped.get("price_snapshot"),
                    "target_range": None,
                    "upside_pct": None,
                    "why_now": None,
                    "scenarios": None,
                    "monitoring": None,
                    "scorecard": None,
                    "forensic": None,
                    "valuation": None,
                    "deep_dive": None,
                    "disclosure": DISCLOSURE_TEXT,
                    "consensus_dispersion": {
                        "dispersion_signal": (shaped.get("consensus_dispersion") or {}).get("dispersion_signal"),
                        "consensus_conviction": (shaped.get("consensus_dispersion") or {}).get("consensus_conviction"),
                    } if shaped.get("consensus_dispersion") else None,
                    "superinvestor": {
                        "has_known_holders": (shaped.get("superinvestor") or {}).get("has_known_holders"),
                        "investor_count": (shaped.get("superinvestor") or {}).get("investor_count"),
                        "recent_change": (shaped.get("superinvestor") or {}).get("recent_change"),
                    } if shaped.get("superinvestor") else None,
                    "advanced_technicals": {
                        "interpretations": (shaped.get("advanced_technicals") or {}).get("interpretations"),
                    } if shaped.get("advanced_technicals") else None,
                    "supply_chain": {
                        "concentration_risk": (shaped.get("supply_chain") or {}).get("concentration_risk"),
                        "customer_count": (shaped.get("supply_chain") or {}).get("customer_count"),
                        "supplier_count": (shaped.get("supply_chain") or {}).get("supplier_count"),
                        "single_source_count": (shaped.get("supply_chain") or {}).get("single_source_count"),
                    } if shaped.get("supply_chain") else None,
                    "gated": True,
                    "upgrade_feature": "research_deep",
                }
        except HTTPException:
            raise
        except Exception:
            pass  # On error, show full research

    return shaped


# ── Single-stock price history ────────────────────────────────────────────────

@router.get("/stock/price-history")
def stock_price_history(
    symbol: str,
    window: str = "year",
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    reg = (region or "us").strip().lower()
    lookback = {"month": 35, "year": 380, "3y": 1100, "5y": 1850, "all": 5000}.get(window, 380)
    rows = market_data.fetch_daily_history(symbol, lookback_days=lookback, region=reg)
    spy_rows = market_data.fetch_daily_history("SPY", lookback_days=lookback, region="us")

    if not rows:
        return {
            "ok": True, "symbol": symbol, "window": window,
            "dates": [], "price_series": [], "return_series": [], "spy_return_series": [],
            "volume_series": [],
            "current_price": None, "price_change_1d_pct": None, "total_return_pct": None,
        }

    spy_map = {r["ts"][:10]: r["close"] for r in spy_rows}
    dates, prices, returns_, spy_returns, volumes = [], [], [], [], []
    base_price = rows[0]["close"]
    spy_base: float | None = None

    for r in rows:
        d = str(r["ts"])[:10]
        p = float(r["close"])
        spy_p = spy_map.get(d)
        if spy_base is None and spy_p is not None:
            spy_base = float(spy_p)
        dates.append(d)
        prices.append(round(p, 4))
        returns_.append(round((p / base_price - 1) * 100, 3))
        if spy_p is not None and spy_base is not None:
            spy_returns.append(round((float(spy_p) / spy_base - 1) * 100, 3))
        else:
            spy_returns.append(None)
        # 2026-05-17 — surface volume so the chart can render a Vol toggle.
        # `fetch_daily_history` already loads it from market_price_daily; row
        # may legitimately omit it for thin/stale data (e.g. some intl tickers).
        raw_vol = r.get("volume")
        volumes.append(int(raw_vol) if isinstance(raw_vol, (int, float)) and raw_vol > 0 else None)

    price_change_1d = (
        round((rows[-1]["close"] / rows[-2]["close"] - 1) * 100, 3) if len(rows) >= 2 else None
    )
    total_return = round((rows[-1]["close"] / rows[0]["close"] - 1) * 100, 2) if rows else None

    return {
        "ok": True, "symbol": symbol, "window": window,
        "dates": dates, "price_series": prices,
        "return_series": returns_, "spy_return_series": spy_returns,
        "volume_series": volumes,
        "current_price": round(float(rows[-1]["close"]), 2) if rows else None,
        "price_change_1d_pct": price_change_1d,
        "total_return_pct": total_return,
    }


# ── Single-stock timeline events (chart annotations) ────────────────────────────

@router.get("/stock/events")
def stock_events(
    symbol: str,
    window: str = "year",
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """
    Dated events for `symbol` over the same windows as /stock/price-history,
    for overlaying annotation markers on the chart. Read-only over existing
    tables; never raises. Returns an empty list (graceful) when nothing is
    found so the chart renders unchanged. Window mirrors price-history so the
    event dates line up with the (client-filtered) price series.
    """
    from ..engines.symbol_events import fetch_symbol_events
    reg = (region or "us").strip().lower()
    lookback = {"month": 35, "year": 380, "3y": 1100, "5y": 1850, "all": 5000}.get(window, 1850)
    return fetch_symbol_events(symbol.strip().upper(), region=reg, lookback_days=lookback, window=window)


@router.get("/stock/chart-narrative")
def stock_chart_narrative(
    symbol: str,
    background_tasks: BackgroundTasks,
    window: str = "year",
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """
    Market-adjusted move attribution for the price chart: which event drove each
    significant move, how each event's price reacted (or didn't), and which moves
    just tracked the market. Same window mapping as /stock/events and
    /stock/price-history so dates line up. Read-only; never raises.
    """
    from ..engines.chart_narrative import build_chart_narrative
    sym = symbol.strip().upper()
    reg = (region or "us").strip().lower()
    # A3 — lazily backfill this symbol's historical news in the background (once;
    # idempotent + freshness-gated). Persist-only here; the classifier cron turns
    # raw articles into markers. Markers populate on a later load.
    if os.getenv("NEWS_BACKFILL_ON_DEMAND", "0").lower() in ("1", "true", "yes"):
        try:
            from ..engines.news_backfill import ensure_symbol_news
            background_tasks.add_task(ensure_symbol_news, sym, region=reg, classify=False)
        except Exception:
            pass
    return build_chart_narrative(sym, region=reg, window=window)


# ── Single-stock chat ─────────────────────────────────────────────────────────

class StockChatReq(BaseModel):
    symbol: str
    query: str
    window: str = "year"
    region: str | None = None


@router.post("/stock/chat", dependencies=[Depends(require_api_key)])
def stock_chat_endpoint(req: StockChatReq, user_id: str = Depends(get_authenticated_user_id)):
    reg = (req.region or "us").strip().lower()
    row = get_analyst_research(symbol=req.symbol, region=reg, user_id=user_id)
    base: dict = {}
    if row:
        shaped = _shape_research_dual_channel(serialize_row(row))
        base = shaped.get("research") or {}
    checklist = base.get("checklist_json") or {}
    view = base.get("view") or base.get("analyst_view") or "unknown"
    conviction = base.get("conviction")
    thesis = str(base.get("thesis") or "")[:800]
    risks = str(base.get("risks") or "")[:500]
    price_snap = base.get("price_snapshot") or {}
    price = price_snap.get("price")
    target = base.get("target_range") or {}
    upside = base.get("upside_pct")

    context = (
        f"Stock: {req.symbol}. Analyst view: {view}. Conviction: {conviction}/100. "
        f"Current price: {price}. "
        f"Target range: {target.get('target_low')}–{target.get('target_high')}. "
        f"Upside: {upside}%. "
        f"Thesis: {thesis or 'N/A'}. "
        f"Key risks: {risks or 'N/A'}. "
        f"Chart window: {req.window}."
    )

    try:
        result = call_openai_json(
            system=(
                "You are a stock analysis assistant. Answer questions about this specific stock "
                "based on the research context provided. Be concise (2-3 sentences). "
                "If the question implies a time window change for the chart, include it in actions. "
                "Do not give investment advice — explain data and analysis only."
            ),
            user=(
                f"Stock context: {context}\n"
                f"User question: {req.query}\n"
                "Respond with explanation and optional actions."
            ),
            schema_hint={
                "explanation": "string (2-3 sentences plain English)",
                "actions": {
                    "window": "optional string — one of: month, year, 3y, 5y, all — only if user asks to change the chart time period",
                },
            },
            use_case="advisor_chat",
        )
        return {
            "ok": True,
            "explanation": result.get("explanation", ""),
            "actions": result.get("actions") or {},
        }
    except (LLMError, Exception) as e:
        return {
            "ok": True,
            "explanation": "I couldn't generate a response right now. Try asking about the analyst thesis, risks, or valuation.",
            "actions": {},
        }


# ── Comparable company analysis ───────────────────────────────────────────────

@router.get("/stock/comps")
def stock_comps_endpoint(
    symbol: str,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    reg = (region or "us").strip().lower()
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "symbol": symbol, "comps": None}
    engine = get_engine()
    try:
        with engine.connect() as conn:
            # Get the target stock's sector and market cap — screen_results is primary
            # (analyst_rankings does NOT have a sector column)
            meta_row = conn.execute(text("""
                SELECT sector, market_cap FROM screen_results
                WHERE symbol = :sym AND region = :reg
                ORDER BY run_ts DESC LIMIT 1
            """), {"sym": sym, "reg": reg}).mappings().first()
            if not meta_row:
                return {"ok": True, "symbol": sym, "comps": None}
            sector = meta_row.get("sector") or "Unknown"
            target_cap = meta_row.get("market_cap")

            # Fetch peers from same sector in latest screener run
            peer_rows = conn.execute(text("""
                SELECT symbol, pe_fwd, ps_fwd, ev_ebitda, ebitda_margin, rev_cagr_3y, market_cap
                FROM screen_results
                WHERE sector = :sector AND region = :reg AND symbol != :sym
                  AND run_ts = (SELECT MAX(run_ts) FROM screen_results WHERE region = :reg AND score_total IS NOT NULL)
                ORDER BY market_cap DESC NULLS LAST LIMIT 60
            """), {"sector": sector, "reg": reg, "sym": sym}).mappings().all()

        # Filter to size peers: 0.2x–5x market cap of target
        if target_cap and target_cap > 0:
            peers = [r for r in peer_rows
                     if r.get("market_cap") and 0.2 * target_cap <= r["market_cap"] <= 5 * target_cap]
            # Sort by proximity to target cap, take top 8
            peers = sorted(peers, key=lambda r: abs((r.get("market_cap") or 0) - target_cap))[:8]
        else:
            peers = list(peer_rows)[:8]

        if not peers:
            return {"ok": True, "symbol": sym, "comps": {"peers": [], "percentiles": {}, "medians": {}, "peer_count": 0}}

        def _safe_float(v):
            try:
                return float(v) if v is not None else None
            except (TypeError, ValueError):
                return None

        def _pctile(target_val, peer_vals):
            """Percentile rank of target_val among peer_vals (0–100)."""
            valid = [v for v in peer_vals if v is not None]
            if not valid or target_val is None:
                return None
            below = sum(1 for v in valid if v < target_val)
            return round(below / len(valid) * 100)

        def _median(vals):
            valid = sorted(v for v in vals if v is not None)
            if not valid:
                return None
            mid = len(valid) // 2
            return round(valid[mid] if len(valid) % 2 else (valid[mid - 1] + valid[mid]) / 2, 2)

        metrics = ["pe_fwd", "ps_fwd", "ev_ebitda", "ebitda_margin"]
        peer_vals = {m: [_safe_float(r.get(m)) for r in peers] for m in metrics}
        medians = {m: _median(peer_vals[m]) for m in metrics}

        # Get target's own values from latest screen_results (or analyst_rankings fallback)
        with engine.connect() as conn:
            tgt_row = conn.execute(text("""
                SELECT pe_fwd, ps_fwd, ev_ebitda, ebitda_margin, rev_cagr_3y
                FROM screen_results
                WHERE symbol = :sym AND region = :reg
                ORDER BY run_ts DESC LIMIT 1
            """), {"sym": sym, "reg": reg}).mappings().first()
            if not tgt_row:
                tgt_row = conn.execute(text("""
                    SELECT market_cap, NULL AS pe_fwd, NULL AS ps_fwd,
                           NULL AS ev_ebitda, NULL AS ebitda_margin, NULL AS rev_cagr_3y
                    FROM analyst_rankings
                    WHERE symbol = :sym AND region = :reg
                    ORDER BY run_ts DESC LIMIT 1
                """), {"sym": sym, "reg": reg}).mappings().first()
        tgt = dict(tgt_row) if tgt_row else {}
        percentiles = {m: _pctile(_safe_float(tgt.get(m)), peer_vals[m]) for m in metrics}

        peer_list = [
            {
                "symbol": r["symbol"],
                "pe_fwd": _safe_float(r.get("pe_fwd")),
                "ps_fwd": _safe_float(r.get("ps_fwd")),
                "ev_ebitda": _safe_float(r.get("ev_ebitda")),
                "ebitda_margin": _safe_float(r.get("ebitda_margin")),
                "market_cap": _safe_float(r.get("market_cap")),
            }
            for r in peers
        ]
        return {
            "ok": True,
            "symbol": sym,
            "comps": {
                "target": {
                    "symbol": sym,
                    "pe_fwd": _safe_float(tgt.get("pe_fwd")),
                    "ps_fwd": _safe_float(tgt.get("ps_fwd")),
                    "ev_ebitda": _safe_float(tgt.get("ev_ebitda")),
                    "ebitda_margin": _safe_float(tgt.get("ebitda_margin")),
                },
                "peers": peer_list,
                "percentiles": percentiles,
                "medians": medians,
                "peer_count": len(peer_list),
            },
        }
    except Exception as exc:
        return {"ok": False, "symbol": sym, "comps": None, "error": str(exc)}


# ── Price snapshot (standalone, no full analyst run) ──────────────────────────

# NOTE: the router already has `prefix="/engines"` — the decorator path must
# NOT start with another `/engines/` or FastAPI registers the route at
# `/engines/engines/price-snapshot/...` (which is what happened pre-Phase-7.24;
# the frontend silently 404'd and the hero fell through to the stale research-
# row price). Always single-segment the subpath here.
@router.get("/price-snapshot/{symbol}")
def price_snapshot_endpoint(
    symbol: str,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Return a LIVE price snapshot (intraday quote + 52w rail + market_cap)
    without triggering a full analyst run.

    Phase 7.24/Bug 2 follow-up — this endpoint powers the research-hero price
    cascade, so it MUST return an intraday-fresh quote. Previously it called
    `_compute_price_bundle`, which in turn called `fetch_price_snapshot` with
    the default `stale_hours=96` store fallback — so if there was a row in
    `market_price_daily` from up to 4 days ago, it was served as the "live"
    price. User-visible: NVDA showed $182 here while Google showed $200.

    Now we call `fetch_price_snapshot(max_stored_age_hours=2)` so the store
    short-circuit only fires inside a 2-hour freshness window; outside that
    we fall through to live providers (Finnhub / Polygon / AlphaVantage /
    Stooq). The 30s process-level quote cache still absorbs duplicate hits.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "error": "symbol required"}
    try:
        from app.data import market_data
        ps: dict | None = None
        # IPO ticker-collision guard — a just-listed IPO frequently shares its
        # ticker with a delisted company that the generic providers
        # (Finnhub/Polygon) still price, so the hero showed the OLD company's
        # quote (e.g. SPCX → ~$22 instead of SpaceX ~$170). FMP maps the ticker
        # to the newly-listed company, so take its quote for active IPOs.
        try:
            from app.engines.analysis_eligibility import _is_ipo_symbol
            if _is_ipo_symbol(sym, region or "us"):
                from app.integrations.fmp import get_quote as _fmp_quote
                fq = _fmp_quote(sym) or {}
                _fp = fq.get("price")
                _fp = float(_fp) if _fp not in (None, "") else None
                if _fp and _fp > 0:
                    ps = {
                        "price": _fp,
                        "currency": "USD",
                        "asof_ts": None,
                        "source": "fmp_ipo",
                    }
                    _mc = fq.get("marketCap")
                    if _mc not in (None, ""):
                        try:
                            ps["market_cap"] = float(_mc)
                        except Exception:
                            pass
        except Exception:
            pass

        if ps is None:
            snap = market_data.fetch_price_snapshot(
                sym, currency=None, region=region or "us", max_stored_age_hours=2,
            )
            if snap is None:
                raise RuntimeError("no_live_quote")
            ps = {
                "price": snap.price,
                "currency": snap.currency,
                "asof_ts": snap.asof_ts,
                "source": snap.source,
            }
        # Enrich with 52w / beta / market_cap from FMP profile (primary) +
        # Finnhub (fallback). Phase 7.24/Bug (split-related): FMP's profile
        # JSON uses the key `marketCap` (lowercase c) — the prior reader
        # used `mktCap` which never matched, so the endpoint returned no
        # market_cap and the hero fell back to the STALE market_cap stored
        # on the analyst_research row (written pre-split, drift-prone).
        # Finnhub's basic_financials returns `marketCapitalization` in
        # MILLIONS; convert to raw dollars.
        def _sf(v):
            try:
                return float(v) if v is not None else None
            except Exception:
                return None
        try:
            from app.integrations.fmp import get_company_profile as _get_fmp_profile
            prof = _get_fmp_profile(sym) or {}
            ps["beta"] = _sf(prof.get("beta"))
            rng = prof.get("range", "")
            if rng and "-" in rng:
                lo, hi = rng.split("-", 1)
                ps["52w_low"] = _sf(lo.strip())
                ps["52w_high"] = _sf(hi.strip())
            ps["div_yield"] = _sf(prof.get("lastDiv"))
            # FMP uses `marketCap` (not `mktCap`); older callers read the
            # wrong key. Accept both for defense.
            mktcap = _sf(prof.get("marketCap")) or _sf(prof.get("mktCap"))
            if mktcap:
                ps["market_cap"] = mktcap
        except Exception:
            pass
        # Finnhub fallback for fields FMP didn't supply (market_cap in
        # particular — FMP free tier stopped returning it for many symbols).
        try:
            if ps.get("market_cap") is None or ps.get("beta") is None:
                from app.integrations.finnhub import get_basic_financials as _get_bf
                bf = _get_bf(sym) or {}
                if ps.get("market_cap") is None:
                    mc_mil = _sf(bf.get("marketCapitalization"))
                    if mc_mil and mc_mil > 0:
                        ps["market_cap"] = mc_mil * 1_000_000.0
                if ps.get("beta") is None:
                    ps["beta"] = _sf(bf.get("beta"))
                if ps.get("52w_high") is None:
                    ps["52w_high"] = _sf(bf.get("52WeekHigh"))
                if ps.get("52w_low") is None:
                    ps["52w_low"] = _sf(bf.get("52WeekLow"))
                if ps.get("div_yield") is None:
                    ps["div_yield"] = _sf(bf.get("dividendYieldIndicatedAnnual"))
        except Exception:
            pass
        return {"ok": True, "symbol": sym, "price_snapshot": ps}
    except Exception as exc:
        # Fallback: try reading from existing analyst_research
        try:
            from app.engines.analyst import get_analyst_research
            row = get_analyst_research(symbol=sym, region=region or "us", user_id=user_id)
            if row:
                import json as _json
                raw_ps = row.get("price_snapshot")
                if isinstance(raw_ps, str):
                    raw_ps = _json.loads(raw_ps)
                if raw_ps:
                    return {"ok": True, "symbol": sym, "price_snapshot": raw_ps}
        except Exception:
            pass
        return {"ok": False, "symbol": sym, "error": str(exc)}


# ── Monitoring summary ─────────────────────────────────────────────────────────

@router.get("/monitoring/summary", dependencies=[Depends(require_api_key)])
def monitoring_summary_endpoint(
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    reg = (region or "us").strip().lower()
    engine = get_engine()
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT ar.symbol, ar.analyst_view, ar.conviction, ar.upside_pct,
                       ares.checklist_json
                FROM analyst_rankings ar
                LEFT JOIN analyst_research ares
                  ON ares.symbol = ar.symbol AND ares.region = ar.region
                  AND ares.run_ts = (
                    SELECT MAX(run_ts) FROM analyst_research
                    WHERE symbol = ar.symbol AND region = ar.region
                  )
                WHERE ar.region = :reg
                  AND ar.run_ts = (SELECT MAX(run_ts) FROM analyst_rankings WHERE region = :reg)
                  AND ar.analyst_view IN ('buy', 'strong_buy')
                ORDER BY ar.conviction DESC NULLS LAST
                LIMIT 50
            """), {"reg": reg}).mappings().all()

        items = []
        for row in rows:
            checklist = row.get("checklist_json") or {}
            if isinstance(checklist, str):
                try:
                    import json as _json
                    checklist = _json.loads(checklist)
                except Exception:
                    checklist = {}
            monitoring_triggers = checklist.get("monitoring_triggers") or []
            if isinstance(monitoring_triggers, str):
                monitoring_triggers = [monitoring_triggers] if monitoring_triggers else []
            falsifier = checklist.get("falsifier")
            items.append({
                "symbol": row.get("symbol"),
                "analyst_view": row.get("analyst_view"),
                "conviction": row.get("conviction"),
                "upside_pct": row.get("upside_pct"),
                "monitoring_triggers": monitoring_triggers,
                "falsifier": falsifier,
            })
        return {"ok": True, "items": items}
    except Exception as exc:
        return {"ok": True, "items": [], "error": str(exc)}


@router.get("/conviction/calibration", dependencies=[Depends(require_api_key)])
def conviction_calibration_endpoint(
    region: str | None = None,
    lookback_days: int = 90,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Return conviction calibration metrics from historical analyst_rankings.

    Shows hit rate, median return, and accuracy per conviction bracket (0-30, 30-50, etc.)
    to measure how predictive conviction scores are of actual returns.
    """
    from ..evals.backtest_conviction import run_conviction_calibration
    result = run_conviction_calibration(region=region, lookback_days=lookback_days)
    return {"ok": True, **result}


@router.post("/analyst-agent/session")
def analyst_agent_create(
    req: AnalystAgentSessionReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    session = create_agent_session(
        objective=req.objective,
        strategy_note=req.strategy_note,
        risk_profile=req.risk_profile,
        region=req.region,
        user_id=user_id,
    )
    artifact = generate_agent_artifact(
        session_id=str(session.get("session_id")),
        user_id=user_id,
        force_new_version=True,
        use_llm=True,
    )
    return {
        "ok": True,
        "session": serialize_row(session),
        "artifact": serialize_row(artifact),
    }


@router.get("/analyst-agent/session/{session_id}")
def analyst_agent_session_get(
    session_id: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    row = get_agent_session(session_id, user_id)
    if not row:
        raise HTTPException(status_code=404, detail="session not found")
    return {"session": serialize_row(row)}


@router.post("/analyst-agent/session/{session_id}/message")
def analyst_agent_message(
    session_id: str,
    req: AnalystAgentMessageReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    try:
        row = append_agent_message(session_id, message=req.message, user_id=user_id, role="user")
    except ValueError as e:
        if str(e) == "session_not_found":
            raise HTTPException(status_code=404, detail="session not found") from e
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "session": serialize_row(row)}


@router.post("/analyst-agent/session/{session_id}/artifact")
def analyst_agent_artifact_generate(
    session_id: str,
    req: AnalystAgentArtifactReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    try:
        artifact = generate_agent_artifact(
            session_id=session_id,
            user_id=user_id,
            force_new_version=req.force_new_version,
            use_llm=req.use_llm,
        )
    except ValueError as e:
        if str(e) == "session_not_found":
            raise HTTPException(status_code=404, detail="session not found") from e
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "artifact": serialize_row(artifact)}


@router.get("/analyst-agent/session/{session_id}/artifacts")
def analyst_agent_artifacts(
    session_id: str,
    limit: int = 20,
    user_id: str = Depends(get_authenticated_user_id),
):
    rows = list_agent_artifacts(session_id, user_id, limit=limit)
    shaped = [serialize_row(r) for r in rows]
    return {"count": len(shaped), "results": shaped}


@router.get("/analyst-agent/artifacts/{artifact_id}")
def analyst_agent_artifact_get(
    artifact_id: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    row = get_agent_artifact(artifact_id, user_id)
    if not row:
        raise HTTPException(status_code=404, detail="artifact not found")
    return {"artifact": serialize_row(row)}


@router.post("/analyst-agent/session/{session_id}/run")
def analyst_agent_run(
    session_id: str,
    req: AnalystAgentRunReq,
    user_id: str = Depends(get_authenticated_user_id),
):
    state = queue.submit(
        job_name="analyst.agent.pipeline",
        payload={
            "session_id": session_id,
            "artifact_id": req.artifact_id,
            "region": req.region,
            "user_id": user_id,
        },
        max_attempts=1,
        fn=lambda: run_agent_artifact(
            session_id=session_id,
            artifact_id=req.artifact_id,
            region_override=req.region,
            user_id=user_id,
        ),
    )
    return {
        "ok": True,
        "message": "Analyst agent pipeline started.",
        "session_id": session_id,
        "artifact_id": req.artifact_id,
        "region": req.region or "us",
        "run_id": state.run_id,
        "run_status": state.status,
    }


@router.post("/ops/analyst-agent/session", dependencies=[Depends(require_api_key)])
def ops_analyst_agent_create(req: AnalystAgentSessionReq):
    user_id = _ops_user_id()
    session = create_agent_session(
        objective=req.objective,
        strategy_note=req.strategy_note,
        risk_profile=req.risk_profile,
        region=req.region,
        user_id=user_id,
    )
    artifact = generate_agent_artifact(
        session_id=str(session.get("session_id")),
        user_id=user_id,
        force_new_version=True,
        use_llm=True,
    )
    return {
        "ok": True,
        "session": serialize_row(session),
        "artifact": serialize_row(artifact),
        "scope": "service",
    }


@router.get("/ops/analyst-agent/session/{session_id}", dependencies=[Depends(require_api_key)])
def ops_analyst_agent_session_get(session_id: str):
    row = get_agent_session(session_id, _ops_user_id())
    if not row:
        raise HTTPException(status_code=404, detail="session not found")
    return {"session": serialize_row(row), "scope": "service"}


@router.post("/ops/analyst-agent/session/{session_id}/message", dependencies=[Depends(require_api_key)])
def ops_analyst_agent_message(
    session_id: str,
    req: AnalystAgentMessageReq,
):
    try:
        row = append_agent_message(session_id, message=req.message, user_id=_ops_user_id(), role="user")
    except ValueError as e:
        if str(e) == "session_not_found":
            raise HTTPException(status_code=404, detail="session not found") from e
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "session": serialize_row(row), "scope": "service"}


@router.post("/ops/analyst-agent/session/{session_id}/artifact", dependencies=[Depends(require_api_key)])
def ops_analyst_agent_artifact_generate(
    session_id: str,
    req: AnalystAgentArtifactReq,
):
    try:
        artifact = generate_agent_artifact(
            session_id=session_id,
            user_id=_ops_user_id(),
            force_new_version=req.force_new_version,
            use_llm=req.use_llm,
        )
    except ValueError as e:
        if str(e) == "session_not_found":
            raise HTTPException(status_code=404, detail="session not found") from e
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "artifact": serialize_row(artifact), "scope": "service"}


@router.get("/ops/analyst-agent/session/{session_id}/artifacts", dependencies=[Depends(require_api_key)])
def ops_analyst_agent_artifacts(session_id: str, limit: int = 20):
    rows = list_agent_artifacts(session_id, _ops_user_id(), limit=limit)
    shaped = [serialize_row(r) for r in rows]
    return {"count": len(shaped), "results": shaped, "scope": "service"}


@router.get("/ops/analyst-agent/artifacts/{artifact_id}", dependencies=[Depends(require_api_key)])
def ops_analyst_agent_artifact_get(artifact_id: str):
    row = get_agent_artifact(artifact_id, _ops_user_id())
    if not row:
        raise HTTPException(status_code=404, detail="artifact not found")
    return {"artifact": serialize_row(row), "scope": "service"}


@router.post("/ops/analyst-agent/session/{session_id}/run", dependencies=[Depends(require_api_key)])
def ops_analyst_agent_run(
    session_id: str,
    req: AnalystAgentRunReq,
):
    user_id = _ops_user_id()
    state = queue.submit(
        job_name="analyst.agent.pipeline",
        payload={
            "session_id": session_id,
            "artifact_id": req.artifact_id,
            "region": req.region,
            "user_id": user_id,
        },
        max_attempts=1,
        fn=lambda: run_agent_artifact(
            session_id=session_id,
            artifact_id=req.artifact_id,
            region_override=req.region,
            user_id=user_id,
        ),
    )
    return {
        "ok": True,
        "message": "Analyst agent pipeline started.",
        "session_id": session_id,
        "artifact_id": req.artifact_id,
        "region": req.region or "us",
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
    }


@router.post("/ops/shared-research/refresh", dependencies=[Depends(require_api_key)])
def ops_shared_research_refresh(
    req: SharedResearchRefreshReq,
    region: str | None = None,
):
    running = _latest_running_run_for("shared.research.refresh")
    if running:
        return {
            "ok": False,
            "message": "Shared research refresh already running.",
            "run_id": running.get("run_id"),
            "run_status": running.get("status"),
            "started_at": running.get("started_at"),
            "updated_at": running.get("updated_at"),
            "scope": "service",
        }

    reg = (region or "us").strip().lower() or "us"
    payload = {
        "region": reg,
        "top_n": int(req.top_n or 250),
        "symbols": req.symbols,
    }
    state = queue.submit(
        job_name="shared.research.refresh",
        payload=payload,
        max_attempts=2,
        fn=lambda: run_shared_research_refresh(
            region=reg,
            symbols=req.symbols,
            top_n=int(req.top_n or 250),
        ),
    )
    return {
        "ok": True,
        "message": "Shared research refresh started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
        **payload,
    }


@router.get("/ops/shared-research/latest-meta", dependencies=[Depends(require_api_key)])
def ops_shared_research_latest_meta(region: str | None = None):
    meta = get_latest_shared_research_meta(region=region)
    return {"meta": serialize_row(meta) if meta else None}


@router.post("/user/strategy/plan")
def user_strategy_plan(
    req: UserStrategyPlanReq,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    reg = (region or "us").strip().lower() or "us"
    payload = {
        "region": reg,
        "user_id": normalize_user_id(user_id),
        "goals_text": req.goals_text,
        "goals_json": req.goals_json,
        "constraints_json": req.constraints_json,
        "risk_profile": req.risk_profile,
        "horizon_years": req.horizon_years,
        "liquidity_need": req.liquidity_need,
        "tax_profile": req.tax_profile,
        "use_llm": bool(req.use_llm),
        "source": "user_strategy_endpoint",
    }
    state = queue.submit(
        job_name="user.strategy.plan",
        payload=payload,
        max_attempts=1,
        fn=lambda: plan_user_strategy(
            user_id=user_id,
            region=reg,
            goals_text=req.goals_text,
            goals_json=req.goals_json,
            constraints_json=req.constraints_json,
            risk_profile=req.risk_profile,
            horizon_years=req.horizon_years,
            liquidity_need=req.liquidity_need,
            tax_profile=req.tax_profile,
            use_llm=bool(req.use_llm),
            source="user_strategy_endpoint",
        ),
    )
    return {
        "ok": True,
        "message": "User strategy planning started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "region": reg,
        "user_id": normalize_user_id(user_id),
    }


@router.post("/ops/user/strategy/plan", dependencies=[Depends(require_api_key)])
def ops_user_strategy_plan(
    req: OpsUserStrategyPlanReq,
    region: str | None = None,
):
    reg = (region or "us").strip().lower() or "us"
    ops_user_id = normalize_user_id(req.user_id)
    payload = {
        "region": reg,
        "user_id": ops_user_id,
        "goals_text": req.goals_text,
        "goals_json": req.goals_json,
        "constraints_json": req.constraints_json,
        "risk_profile": req.risk_profile,
        "horizon_years": req.horizon_years,
        "liquidity_need": req.liquidity_need,
        "tax_profile": req.tax_profile,
        "use_llm": bool(req.use_llm),
        "source": "ops_user_strategy_endpoint",
    }
    state = queue.submit(
        job_name="user.strategy.plan",
        payload=payload,
        max_attempts=1,
        fn=lambda: plan_user_strategy(
            user_id=ops_user_id,
            region=reg,
            goals_text=req.goals_text,
            goals_json=req.goals_json,
            constraints_json=req.constraints_json,
            risk_profile=req.risk_profile,
            horizon_years=req.horizon_years,
            liquidity_need=req.liquidity_need,
            tax_profile=req.tax_profile,
            use_llm=bool(req.use_llm),
            source="ops_user_strategy_endpoint",
        ),
    )
    return {
        "ok": True,
        "message": "Ops user strategy planning started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "region": reg,
        "user_id": ops_user_id,
    }


@router.get("/user/strategy/latest")
def user_strategy_latest(
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    row = get_user_strategy(user_id=user_id, region=region)
    return {"strategy": serialize_row(row) if row else None}


@router.post("/user/analyst/run")
def user_analyst_run(
    req: UserAnalystRunReq,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    reg = (region or "us").strip().lower() or "us"
    payload = {
        "region": reg,
        "user_id": normalize_user_id(user_id),
        "candidate_limit": int(req.candidate_limit or 120),
        "recommendation_limit": int(req.recommendation_limit or 12),
        "run_gate": bool(req.run_gate),
    }
    state = queue.submit(
        job_name="user.analyst.run",
        payload=payload,
        max_attempts=2,
        fn=lambda: run_user_analyst(
            user_id=user_id,
            region=reg,
            candidate_limit=int(req.candidate_limit or 120),
            recommendation_limit=int(req.recommendation_limit or 12),
            run_gate=bool(req.run_gate),
        ),
    )
    return {
        "ok": True,
        "message": "User analyst pipeline started.",
        "run_id": state.run_id,
        "run_status": state.status,
        **payload,
    }


@router.get("/user/analyst/latest-meta")
def user_analyst_latest_meta(
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    meta = get_latest_user_analyst_meta(user_id=user_id, region=region)
    return {"meta": serialize_row(meta) if meta else None}


@router.get("/user/recommendations/latest")
def user_recommendations_latest(
    region: str | None = None,
    limit: int = 20,
    status: str | None = None,
    run_id: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    out = get_latest_user_recommendations(
        user_id=user_id,
        region=region,
        limit=limit,
        status=status,
        run_id=run_id,
    )
    return out


@router.get("/user/candidates/latest")
def user_candidates_latest(
    region: str | None = None,
    run_id: str | None = None,
    limit: int = 60,
    user_id: str = Depends(get_authenticated_user_id),
):
    return get_latest_user_candidates(
        user_id=user_id,
        region=region,
        run_id=run_id,
        limit=limit,
    )


@router.post("/user/recommendations/feedback")
def user_recommendation_feedback(
    req: UserRecommendationFeedbackReq,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    reg = (region or "us").strip().lower() or "us"
    return record_user_recommendation_feedback(
        user_id=user_id,
        region=reg,
        verdict=req.verdict,
        reason_tags=req.reason_tags,
        note=req.note,
        recommendation_id=req.recommendation_id,
        run_id=req.run_id,
        symbol=req.symbol,
        context_json=req.context_json,
    )


@router.get("/user/recommendations/feedback/latest")
def user_recommendation_feedback_latest(
    region: str | None = None,
    run_id: str | None = None,
    limit: int = 100,
    user_id: str = Depends(get_authenticated_user_id),
):
    return list_user_recommendation_feedback(
        user_id=user_id,
        region=region,
        run_id=run_id,
        limit=limit,
    )


@router.post("/user/recommendation/gate")
def user_recommendation_gate(
    req: UserRecommendationGateReq,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    reg = (region or "us").strip().lower() or "us"
    state = queue.submit(
        job_name="user.recommendation.gate",
        payload={
            "run_id": req.run_id,
            "region": reg,
            "user_id": normalize_user_id(user_id),
            "min_confidence": req.min_confidence,
            "min_freshness_score": req.min_freshness_score,
            "min_data_quality_score": req.min_data_quality_score,
            "min_evidence_refs": req.min_evidence_refs,
        },
        max_attempts=1,
        fn=lambda: run_recommendation_gate(
            run_id=req.run_id,
            user_id=user_id,
            region=reg,
            min_confidence=req.min_confidence,
            min_freshness_score=req.min_freshness_score,
            min_data_quality_score=req.min_data_quality_score,
            min_evidence_refs=req.min_evidence_refs,
        ),
    )
    return {
        "ok": True,
        "message": "Recommendation gate run started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "region": reg,
        "user_id": normalize_user_id(user_id),
    }


@router.get("/user/recommendation/gate/latest")
def user_recommendation_gate_latest(
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    row = get_latest_gate_audit(user_id=user_id, region=region)
    return {"audit": serialize_row(row) if row else None}


@router.post("/user/portfolio/construct")
def user_portfolio_construct(
    req: UserPortfolioConstructReq,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    reg = (region or "us").strip().lower() or "us"
    state = queue.submit(
        job_name="user.portfolio.construct",
        payload={
            "run_id": req.run_id,
            "region": reg,
            "user_id": normalize_user_id(user_id),
            "max_positions": req.max_positions,
        },
        max_attempts=1,
        fn=lambda: construct_portfolio(
            user_id=user_id,
            region=reg,
            run_id=req.run_id,
            max_positions=req.max_positions,
        ),
    )
    return {
        "ok": True,
        "message": "Portfolio constructor started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "region": reg,
        "user_id": normalize_user_id(user_id),
    }


@router.get("/user/portfolio/latest-proposal")
def user_portfolio_latest_proposal(
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    row = get_latest_portfolio_proposal(user_id=user_id, region=region)
    return {"proposal": serialize_row(row) if row else None}


@router.post("/user/rebalance/plan")
def user_rebalance_plan(
    req: UserRebalancePlanReq,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    reg = (region or "us").strip().lower() or "us"
    state = queue.submit(
        job_name="user.rebalance.plan",
        payload={
            "region": reg,
            "user_id": normalize_user_id(user_id),
            "trigger_type": req.trigger_type,
            "drift_threshold": req.drift_threshold,
        },
        max_attempts=1,
        fn=lambda: plan_rebalance(
            user_id=user_id,
            region=reg,
            trigger_type=req.trigger_type,
            drift_threshold=float(req.drift_threshold),
        ),
    )
    return {
        "ok": True,
        "message": "Rebalance planning started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "region": reg,
        "user_id": normalize_user_id(user_id),
    }


@router.get("/user/rebalance/latest")
def user_rebalance_latest(
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    row = get_latest_rebalance_plan(user_id=user_id, region=region)
    return {"rebalance": serialize_row(row) if row else None}


@router.post("/ops/eval/cohort/provision", dependencies=[Depends(require_api_key)])
def ops_eval_cohort_provision(region: str = "us"):
    """
    Upsert the 9 canonical eval cohort user policies into user_investment_policy.
    Safe to call repeatedly. Run this once before the first backfill.
    """
    from ..engines.eval_cohort_provision import provision_eval_cohort
    return provision_eval_cohort(region=region)


@router.post("/ops/eval/recommendation/run", dependencies=[Depends(require_api_key)])
def ops_eval_recommendation_run(
    req: EvalRecommendationReq,
    region: str | None = None,
):
    reg = (region or "us").strip().lower() or "us"
    state = queue.submit(
        job_name="eval.recommendation.backtest",
        payload={
            "region": reg,
            "max_rows": int(req.max_rows or 2000),
            "mode": str(req.mode or "offline"),
            "rolling_windows_days": req.rolling_windows_days,
            "min_hit_rate": float(req.min_hit_rate),
            "max_calibration_error": float(req.max_calibration_error),
            "max_avg_buy_drawdown": float(req.max_avg_buy_drawdown),
            "max_turnover_cost_bps": float(req.max_turnover_cost_bps),
            "min_gate_pass_rate": float(req.min_gate_pass_rate),
            "min_outcomes": int(req.min_outcomes),
            "min_segment_outcomes": int(req.min_segment_outcomes),
            "min_active_segments": int(req.min_active_segments),
            "hold_band": float(req.hold_band),
            "turnover_cost_bps": float(req.turnover_cost_bps),
            "train_window_days": int(req.train_window_days),
            "test_window_days": int(req.test_window_days),
            "enforce_time_split": bool(req.enforce_time_split),
            "max_avg_decision_regret": float(req.max_avg_decision_regret),
            "synthesize_shadow_segments": bool(req.synthesize_shadow_segments),
            "calibration_bins": int(req.calibration_bins),
            "min_segment_calibration_samples": int(req.min_segment_calibration_samples),
            "required_consecutive_passes": int(req.required_consecutive_passes),
            "drift_hit_rate_drop_limit": float(req.drift_hit_rate_drop_limit),
            "drift_calibration_increase_limit": float(req.drift_calibration_increase_limit),
            "symbol_embargo_days": int(req.symbol_embargo_days),
            "require_symbol_disjoint_split": bool(req.require_symbol_disjoint_split),
            "min_alpha_vs_hold": float(req.min_alpha_vs_hold),
            "min_alpha_vs_benchmark": float(req.min_alpha_vs_benchmark),
            "confidence_model_version": req.confidence_model_version,
            "strict_offline_active_segment_requirement": bool(req.strict_offline_active_segment_requirement),
            "allow_proxy_offline": bool(req.allow_proxy_offline),
        },
        max_attempts=1,
        fn=lambda: run_recommendation_eval(
            region=reg,
            max_rows=int(req.max_rows or 2000),
            mode=str(req.mode or "offline"),
            rolling_windows_days=req.rolling_windows_days,
            min_hit_rate=float(req.min_hit_rate),
            max_calibration_error=float(req.max_calibration_error),
            max_avg_buy_drawdown=float(req.max_avg_buy_drawdown),
            max_turnover_cost_bps=float(req.max_turnover_cost_bps),
            min_gate_pass_rate=float(req.min_gate_pass_rate),
            min_outcomes=int(req.min_outcomes),
            min_segment_outcomes=int(req.min_segment_outcomes),
            min_active_segments=int(req.min_active_segments),
            hold_band=float(req.hold_band),
            turnover_cost_bps=float(req.turnover_cost_bps),
            train_window_days=int(req.train_window_days),
            test_window_days=int(req.test_window_days),
            enforce_time_split=bool(req.enforce_time_split),
            max_avg_decision_regret=float(req.max_avg_decision_regret),
            synthesize_shadow_segments=bool(req.synthesize_shadow_segments),
            calibration_bins=int(req.calibration_bins),
            min_segment_calibration_samples=int(req.min_segment_calibration_samples),
            required_consecutive_passes=int(req.required_consecutive_passes),
            drift_hit_rate_drop_limit=float(req.drift_hit_rate_drop_limit),
            drift_calibration_increase_limit=float(req.drift_calibration_increase_limit),
            symbol_embargo_days=int(req.symbol_embargo_days),
            require_symbol_disjoint_split=bool(req.require_symbol_disjoint_split),
            min_alpha_vs_hold=float(req.min_alpha_vs_hold),
            min_alpha_vs_benchmark=float(req.min_alpha_vs_benchmark),
            confidence_model_version=req.confidence_model_version,
            strict_offline_active_segment_requirement=bool(req.strict_offline_active_segment_requirement),
            allow_proxy_offline=bool(req.allow_proxy_offline),
        ),
    )
    return {
        "ok": True,
        "message": "Recommendation evaluation started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
        "region": reg,
    }


@router.get("/ops/eval/recommendation/latest", dependencies=[Depends(require_api_key)])
def ops_eval_recommendation_latest(region: str | None = None, mode: str | None = None):
    row = get_latest_recommendation_eval(region=region, mode=mode)
    return {"eval": serialize_row(row) if row else None, "scope": "service"}


@router.post("/ops/eval/calibration/run", dependencies=[Depends(require_api_key)])
def ops_eval_calibration_run(
    req: EvalCalibrationReq,
    region: str | None = None,
):
    reg = (region or "us").strip().lower() or "us"
    state = queue.submit(
        job_name="eval.calibration.run",
        payload={
            "region": reg,
            "max_rows": int(req.max_rows or 3000),
            "mode": str(req.mode or "offline"),
            "rolling_windows_days": req.rolling_windows_days,
            "max_calibration_error": float(req.max_calibration_error),
            "min_outcomes": int(req.min_outcomes),
            "min_segment_outcomes": int(req.min_segment_outcomes),
            "min_active_segments": int(req.min_active_segments),
            "hold_band": float(req.hold_band),
            "train_window_days": int(req.train_window_days),
            "test_window_days": int(req.test_window_days),
            "enforce_time_split": bool(req.enforce_time_split),
            "synthesize_shadow_segments": bool(req.synthesize_shadow_segments),
            "calibration_bins": int(req.calibration_bins),
            "min_segment_calibration_samples": int(req.min_segment_calibration_samples),
            "required_consecutive_passes": int(req.required_consecutive_passes),
            "drift_calibration_increase_limit": float(req.drift_calibration_increase_limit),
            "symbol_embargo_days": int(req.symbol_embargo_days),
            "require_symbol_disjoint_split": bool(req.require_symbol_disjoint_split),
            "confidence_model_version": req.confidence_model_version,
            "strict_offline_active_segment_requirement": bool(req.strict_offline_active_segment_requirement),
            "allow_proxy_offline": bool(req.allow_proxy_offline),
        },
        max_attempts=1,
        fn=lambda: run_calibration_eval(
            region=reg,
            max_rows=int(req.max_rows or 3000),
            mode=str(req.mode or "offline"),
            rolling_windows_days=req.rolling_windows_days,
            max_calibration_error=float(req.max_calibration_error),
            min_outcomes=int(req.min_outcomes),
            min_segment_outcomes=int(req.min_segment_outcomes),
            min_active_segments=int(req.min_active_segments),
            hold_band=float(req.hold_band),
            train_window_days=int(req.train_window_days),
            test_window_days=int(req.test_window_days),
            enforce_time_split=bool(req.enforce_time_split),
            synthesize_shadow_segments=bool(req.synthesize_shadow_segments),
            calibration_bins=int(req.calibration_bins),
            min_segment_calibration_samples=int(req.min_segment_calibration_samples),
            required_consecutive_passes=int(req.required_consecutive_passes),
            drift_calibration_increase_limit=float(req.drift_calibration_increase_limit),
            symbol_embargo_days=int(req.symbol_embargo_days),
            require_symbol_disjoint_split=bool(req.require_symbol_disjoint_split),
            confidence_model_version=req.confidence_model_version,
            strict_offline_active_segment_requirement=bool(req.strict_offline_active_segment_requirement),
            allow_proxy_offline=bool(req.allow_proxy_offline),
        ),
    )
    return {
        "ok": True,
        "message": "Calibration evaluation started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
        "region": reg,
    }


@router.get("/ops/eval/calibration/latest", dependencies=[Depends(require_api_key)])
def ops_eval_calibration_latest(region: str | None = None, mode: str | None = None):
    row = get_latest_calibration_eval(region=region, mode=mode)
    return {"eval": serialize_row(row) if row else None, "scope": "service"}


@router.post("/ops/eval/outcomes/materialize", dependencies=[Depends(require_api_key)])
def ops_eval_outcomes_materialize(
    req: EvalOutcomesPitReq,
    region: str | None = None,
):
    reg = (region or "us").strip().lower() or "us"
    state = queue.submit(
        job_name="eval.outcomes.materialize",
        payload={
            "region": reg,
            "max_rows": int(req.max_rows),
            "lookback_days": int(req.lookback_days),
            "mature_only": bool(req.mature_only),
        },
        max_attempts=1,
        fn=lambda: run_outcomes_pit_materialization(
            region=reg,
            max_rows=int(req.max_rows),
            lookback_days=int(req.lookback_days),
            mature_only=bool(req.mature_only),
        ),
    )
    return {
        "ok": True,
        "message": "Evaluation outcomes PIT materialization started.",
        "run_id": state.run_id,
        "run_status": state.status,
        "scope": "service",
        "region": reg,
    }


@router.get("/ops/eval/outcomes/latest", dependencies=[Depends(require_api_key)])
def ops_eval_outcomes_latest(region: str | None = None):
    row = get_latest_outcomes_pit_run(region=region)
    return {"run": serialize_row(row) if row else None, "scope": "service"}


@router.get("/ops/eval/holistic", dependencies=[Depends(require_api_key)])
def ops_eval_holistic(quick: bool = True):
    """Run the holistic evaluation suite and return a structured launch-readiness report.

    quick=True  (default, ~10s): system health + coverage checks only.
    quick=False (~60-120s): full suite including signal backtests and LLM quality checks.

    Returns a HolisticReport with:
      - overall_score (0-100)
      - launch_ready (bool)
      - gates (G1..G5 individual pass/fail)
      - blockers (human-readable gate failure descriptions)
      - dimensions (5 scored dimensions)
      - top_improvements (prioritised action list for failing evals)
    """
    import dataclasses
    from ..evals.eval_runner import run_all_evals
    report = run_all_evals(quick=quick)
    return dataclasses.asdict(report)


@router.get("/ops/eval/benchmarks", dependencies=[Depends(require_api_key)])
def ops_eval_benchmarks():
    """Return benchmark test results: external-reference validated financial metrics.

    Runs the test_metric_benchmarks suite and returns structured results with
    test descriptions, external sources, and pass/fail status per metric category.
    """
    from ..evals.benchmark_report import run_benchmark_report
    return run_benchmark_report()


@router.get("/symbols/{symbol}/recent-split")
def symbols_recent_split(
    symbol: str,
    since: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Return whether `symbol` had a confirmed corporate-action split since
    `since` (ISO timestamp). Reads from `stock_splits` (populated by
    splits_engine from FMP).

    Used by the symbol page's stale-verdict banner: when the price drift
    between `analysis_price` and `live_price` exceeds the SCRUB threshold
    (40%), the frontend asks this endpoint whether a real split happened.
    If yes → confident "split detected" wording with the actual ratio.
    If no → neutral "large price move" wording (no false split assertion).

    Response shape:
      { "has_split": bool, "split_date": "YYYY-MM-DD" | null,
        "ratio_label": "10:1" | "1:2" | null,
        "factor": 10.0 | 0.1 | null }

    factor = numerator / denominator (>1 forward, <1 reverse).
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"has_split": False, "split_date": None, "ratio_label": None, "factor": None}
    try:
        cutoff_iso = since.strip() if isinstance(since, str) and since.strip() else None
        eng = get_engine()
        with eng.connect() as conn:
            params: dict[str, Any] = {"sym": sym}
            sql = (
                "SELECT ex_date, numerator, denominator FROM stock_splits "
                "WHERE symbol = :sym"
            )
            if cutoff_iso:
                # Accept either bare YYYY-MM-DD or full ISO timestamp.
                # `ex_date` is a DATE column — compare against the date part.
                sql += " AND ex_date >= CAST(:cutoff AS DATE)"
                params["cutoff"] = cutoff_iso[:10]
            sql += " ORDER BY ex_date DESC LIMIT 1"
            row = conn.execute(text(sql), params).fetchone()
        if not row:
            return {"has_split": False, "split_date": None, "ratio_label": None, "factor": None}
        ex_date, num, den = row
        try:
            num_i = int(num) if num is not None else None
            den_i = int(den) if den is not None else None
        except (TypeError, ValueError):
            num_i = den_i = None
        factor = (num_i / den_i) if (num_i and den_i) else None
        # Label: forward (factor > 1) → "10:1"; reverse (factor < 1) → "1:N"
        if factor is None:
            label = None
        elif factor >= 1:
            label = f"{num_i}:{den_i}"
        else:
            label = f"{num_i}:{den_i}"
        return {
            "has_split": True,
            "split_date": ex_date.isoformat() if hasattr(ex_date, "isoformat") else str(ex_date),
            "ratio_label": label,
            "factor": factor,
        }
    except Exception as e:
        log.debug("symbols_recent_split(%s) failed: %s", sym, e)
        return {"has_split": False, "split_date": None, "ratio_label": None, "factor": None}


@router.get("/ops/eval/latest-pipeline-cohort", dependencies=[Depends(require_api_key)])
def ops_eval_latest_pipeline_cohort(
    region: str = "us",
    lookback_days: int = 7,
):
    """Section A — list every symbol with a fresh `lead_analyst:v1` row in
    the last `lookback_days` and report:
      - per-symbol prereq matrix (the 8 columns from bundle_precheck:
        screen_results, symbol_beta, filing_risk_factors, filing_opportunities,
        earnings_transcript_signals, company_segments, symbol_assumptions,
        market_price_daily)
      - per-symbol verdict (view, conviction, run_ts)
      - narrative source (`llm_post_reconcile` = rich, `canonical_template` = fallback)
      - F8 contract: per_scenario_assumptions has either `forward_pe.multiple`
        (custom mode) or `mode='auto_approved'` for all three scenarios

    Used by /dashboard's "Latest pipeline cohort" panel — single source of
    truth for which symbols are CURRENTLY on the post-F8 pipeline with
    full data, and which have soft prereq gaps or fell back to the
    canonical_template.
    """
    import json as _json
    from datetime import datetime, timedelta, timezone

    cutoff = datetime.now(timezone.utc) - timedelta(days=int(lookback_days))
    eng = get_engine()

    # Pull latest LA-v2 row per symbol within the window. DISTINCT ON for
    # Postgres; a SELECT MAX subquery for SQLite (test fixtures).
    is_pg = eng.dialect.name != "sqlite"
    if is_pg:
        sql = f"""
            SELECT DISTINCT ON (symbol)
                symbol, run_ts, view, conviction, thesis_json
            FROM analyst_research
            WHERE {read_pref.mv_filter()}
              AND run_ts >= :cutoff
            ORDER BY symbol, {read_pref.mv_prefer_order()}run_ts DESC
        """
    else:
        # ROW_NUMBER (SQLite >= 3.25) picks exactly one row per symbol — matching
        # the old MAX(run_ts) pick when the flag is OFF, but (a) preferring the
        # engine row per symbol under the cutover flag via mv_prefer_order() and
        # (b) guaranteeing one row/symbol even on a tied run_ts (the old JOIN
        # USING (symbol, run_ts) could return both an LA and an engine row on a tie).
        sql = f"""
            SELECT symbol, run_ts, view, conviction, thesis_json
            FROM (
                SELECT symbol, run_ts, view, conviction, thesis_json,
                    ROW_NUMBER() OVER (
                        PARTITION BY symbol
                        ORDER BY {read_pref.mv_prefer_order()}run_ts DESC
                    ) AS rn
                FROM analyst_research
                WHERE {read_pref.mv_filter()}
                  AND run_ts >= :cutoff
            ) t
            WHERE rn = 1
            ORDER BY run_ts DESC
        """

    with eng.connect() as conn:
        rows = conn.execute(text(sql), {"cutoff": cutoff}).fetchall()

    # Per-prereq counts via a single query each — runs scale linearly with
    # cohort size but each prereq is a cheap COUNT.
    def _prereqs_for(symbol: str) -> dict[str, bool]:
        out: dict[str, bool] = {}
        sym = symbol.upper()
        checks = (
            ("screen", "screen_results", {"symbol": sym}),
            ("beta", "symbol_beta", {"symbol": sym, "region": region}),
            ("risks", "filing_risk_factors", {"symbol": sym}),
            ("opps", "filing_opportunities", {"symbol": sym}),
            ("transc", "earnings_transcript_signals", {"symbol": sym}),
            ("segm", "company_segments", {"symbol": sym}),
            ("assump", "symbol_assumptions", {"symbol": sym, "region": region}),
        )
        for label, table, params in checks:
            try:
                # Each in a fresh connection — Postgres aborts the txn
                # on any UndefinedTable / UndefinedColumn error.
                with eng.connect() as c2:
                    where = " AND ".join(f"{k}=:{k}" for k in params.keys())
                    n = c2.execute(
                        text(f"SELECT count(*) FROM {table} WHERE {where}"),
                        params,
                    ).scalar()
                out[label] = bool(n and int(n) > 0)
            except Exception:
                out[label] = False
        # market_price_daily — needs ≥250 rows for a clean beta regression
        try:
            with eng.connect() as c2:
                n = c2.execute(
                    text(
                        "SELECT count(*) FROM market_price_daily "
                        "WHERE symbol=:s AND region=:r"
                    ),
                    {"s": sym, "r": region},
                ).scalar()
            out["prices"] = bool(n and int(n) >= 250)
        except Exception:
            out["prices"] = False
        return out

    cohort: list[dict[str, Any]] = []
    for r in rows:
        sym, run_ts, view, conviction, tj = r
        try:
            ck = _json.loads(tj) if isinstance(tj, str) else (tj or {})
        except Exception:
            ck = {}
        # thesis_json carries a nested "checklist" wrapper for some writes
        if isinstance(ck, dict) and "checklist" in ck and isinstance(ck["checklist"], dict):
            ck = ck["checklist"]
        narrative_source = (ck or {}).get("_narrative_source")
        narrative_fallback_reason = (ck or {}).get("_narrative_fallback_reason")
        psa = (ck or {}).get("per_scenario_assumptions") or {}

        # F8 contract — every scenario must have a valid forward_pe block
        # (custom + multiple, OR auto_approved with sector default)
        f8_forward_pe_ok = True
        for scen in ("bear", "base", "bull"):
            blob = psa.get(scen) or {}
            fpe = blob.get("forward_pe")
            if not isinstance(fpe, dict):
                f8_forward_pe_ok = False
                break
            mode = fpe.get("mode")
            mult = fpe.get("multiple")
            if mode == "custom" and (mult is None or mult <= 0):
                f8_forward_pe_ok = False
                break
            if mode not in ("custom", "auto_approved"):
                f8_forward_pe_ok = False
                break

        # F8b — every scenario must also have a valid peer_multiples block
        # (added at the same time as forward_pe but never gated separately).
        f8_peer_multiples_ok = True
        for scen in ("bear", "base", "bull"):
            blob = psa.get(scen) or {}
            pm = blob.get("peer_multiples")
            if not isinstance(pm, dict):
                f8_peer_multiples_ok = False
                break
            mode = pm.get("mode")
            mult = pm.get("ev_ebitda_multiple")
            if mode == "custom" and (mult is None or mult <= 0):
                f8_peer_multiples_ok = False
                break
            if mode not in ("custom", "auto_approved"):
                f8_peer_multiples_ok = False
                break

        # narrative_sensitivity drivers (Phase L1/L2 — business-specific
        # tornado on Valuation tab). 4-8 expected; reconciler-required.
        ns = (ck or {}).get("narrative_sensitivity")
        ns_count = len(ns) if isinstance(ns, list) else 0
        narrative_sensitivity_ok = ns_count >= 4

        # caveats >= 2 (always-required floor for "Risks to watch" panel)
        caveats = (ck or {}).get("caveats") or []
        caveats_ok = isinstance(caveats, list) and len(caveats) >= 2

        # Bull / bear evidence persistence (bull_champion + adversarial_challenge).
        # Persisted from _tool_derived since cfad729c. Accept either:
        #   - filing-cited `items[]` (preferred — populated when the
        #     risk_factors_engine / opportunities_engine has Haiku-extracted
        #     HIGH/MEDIUM rows for the symbol)
        #   - LLM-authored `rebuttals[]` (bear) / `reinforcements[]` (bull) —
        #     fallback when filing data is sparse but the agent still
        #     produced quality narrative arguments (e.g. MSFT: filing_risk_factors
        #     was empty across all 6 categories so items=[], but the agent
        #     authored 3 detailed rebuttals).
        bc = (ck or {}).get("bull_champion") or {}
        adv = (ck or {}).get("adversarial_challenge") or {}
        bull_has_evidence = (
            (isinstance(bc.get("items"), list) and len(bc.get("items") or []) > 0)
            or (isinstance(bc.get("reinforcements"), list) and len(bc.get("reinforcements") or []) > 0)
        )
        bear_has_evidence = (
            (isinstance(adv.get("items"), list) and len(adv.get("items") or []) > 0)
            or (isinstance(adv.get("rebuttals"), list) and len(adv.get("rebuttals") or []) > 0)
        )
        bull_bear_evidence_ok = bull_has_evidence and bear_has_evidence

        # primary_risk in checklist (was 0% before b2496d0d; now persisted).
        primary_risk_ok = bool(((ck or {}).get("primary_risk") or "").strip())

        # modeling_frame populated (Phase 7.5 Stage 1).
        modeling_frame = (ck or {}).get("modeling_frame") or {}
        modeling_frame_ok = bool(modeling_frame and modeling_frame.get("business_model"))

        # key_opportunities_to_model >= 2 (Stage 1 detail; reconciler-required
        # since ba706837).
        key_opps = modeling_frame.get("key_opportunities_to_model") or []
        key_opps_ok = isinstance(key_opps, list) and len(key_opps) >= 2

        # stress_summary populated (Stage 3.5; reconciler-required since
        # c082005a). Was 0/168 before; should now be near-100% on new rows.
        stress_summary_ok = bool((ck or {}).get("stress_summary"))

        # narrative_source = llm_post_reconcile (preferred) or canonical_template
        # (acceptable safety fallback). agent_draft_fallback indicates the
        # composer's validator rejected the LLM draft AND no canonical exists
        # — last-resort path; flag separately.
        narrative_ok = narrative_source in ("llm_post_reconcile", "canonical_template")

        # Composite — full Phase GG3 / current pipeline contract.
        compliance_breakdown = {
            "f8_forward_pe": f8_forward_pe_ok,
            "f8_peer_multiples": f8_peer_multiples_ok,
            "modeling_frame": modeling_frame_ok,
            "key_opportunities_2plus": key_opps_ok,
            "stress_summary": stress_summary_ok,
            "narrative_sensitivity_4plus": narrative_sensitivity_ok,
            "caveats_2plus": caveats_ok,
            "bull_bear_evidence": bull_bear_evidence_ok,
            "primary_risk": primary_risk_ok,
            "narrative_llm_or_canonical": narrative_ok,
        }
        pipeline_compliant_ok = all(compliance_breakdown.values())

        prereqs = _prereqs_for(sym)
        prereqs_complete = all(prereqs.get(k) for k in
                               ("screen", "beta", "risks", "opps",
                                "transc", "segm", "assump", "prices"))

        cohort.append({
            "symbol": sym,
            "run_ts": run_ts.isoformat() if hasattr(run_ts, "isoformat") else str(run_ts),
            "view": view,
            "conviction": int(conviction) if conviction is not None else None,
            "narrative_source": narrative_source,
            "narrative_fallback_reason": narrative_fallback_reason,
            # Legacy field retained for backwards-compat (older clients).
            "f8_contract_ok": f8_forward_pe_ok,
            # Phase GG3 — composite + per-gate breakdown.
            "pipeline_compliant_ok": pipeline_compliant_ok,
            "compliance_breakdown": compliance_breakdown,
            "narrative_sensitivity_count": ns_count,
            "prereqs": prereqs,
            "prereqs_complete": prereqs_complete,
        })

    # Aggregate counts for the panel header
    total = len(cohort)
    full_data = sum(1 for r in cohort if r["prereqs_complete"])
    rich_thesis = sum(1 for r in cohort if r["narrative_source"] == "llm_post_reconcile")
    canonical_fallback = sum(1 for r in cohort if r["narrative_source"] == "canonical_template")
    f8_compliant = sum(1 for r in cohort if r["f8_contract_ok"])
    pipeline_compliant = sum(1 for r in cohort if r["pipeline_compliant_ok"])

    # Per-gate counts for diagnostic drilldown (which gates fail most often?).
    gate_counts: dict[str, int] = {}
    if cohort:
        gate_keys = list(cohort[0]["compliance_breakdown"].keys())
        for k in gate_keys:
            gate_counts[k] = sum(
                1 for r in cohort if r["compliance_breakdown"].get(k)
            )

    return {
        "ok": True,
        "lookback_days": lookback_days,
        "region": region,
        "summary": {
            "total_symbols": total,
            "full_data": full_data,            # all 8 prereqs ✓
            "rich_thesis": rich_thesis,         # llm_post_reconcile
            "canonical_fallback": canonical_fallback,
            # Legacy field — F8 forward_pe block check only. Retained for
            # backwards-compat with any external dashboard or eval that
            # reads this name.
            "f8_compliant": f8_compliant,
            # Phase GG3 — composite of all current pipeline gates.
            "pipeline_compliant": pipeline_compliant,
            "gate_counts": gate_counts,
        },
        "cohort": cohort,
    }


@router.get("/ops/eval/forward-prediction-accuracy", dependencies=[Depends(require_api_key)])
def ops_eval_forward_prediction_accuracy(
    region: str = "us",
    benchmark: str = "SPY",
    min_samples: int = 5,
):
    """Section C — multi-horizon directional accuracy of LA-v2 POSITIVE / NEGATIVE
    calls vs benchmark.

    Wraps `eval_view_direction_accuracy` from product_eval at four standard
    horizons (30 / 60 / 90 / 180 days) so the dashboard can show how the
    LA's directional calls play out as predictions mature. Each horizon
    independently filters analyst_research rows where (run_ts <= now -
    horizon_days), so 30d covers the most-recent batch while 180d is
    diluted by older rows still maturing.

    Returns:
      {
        "ok": True,
        "benchmark": "SPY",
        "horizons": {
          "30d": {hit_rate, positive_hit_rate, negative_hit_rate, total_evaluated,
                   positive_total, negative_total, skipped_no_price, ...},
          "60d": {...}, "90d": {...}, "180d": {...}
        },
        "summary": {
          "ready_horizons": int,    # how many produced ≥min_samples evaluable rows
          "best_horizon": "30d",    # highest hit rate among ready horizons
          "best_hit_rate": float,
        }
      }

    Used by /dashboard's "Forward prediction tracker" panel — surfaces
    how the LA's directional calls actually played out vs benchmark.
    """
    from ..evals.product_eval import eval_view_direction_accuracy

    horizons_days = [30, 60, 90, 180]
    horizons: dict[str, Any] = {}
    ready_horizons = 0
    best_horizon: str | None = None
    best_hit_rate: float = -1.0

    for h in horizons_days:
        try:
            res = eval_view_direction_accuracy(
                horizon_days=h, min_samples=min_samples, benchmark=benchmark,
            )
            metrics = res.get("metrics") or {}
            skipped = bool(res.get("skipped"))
            label = f"{h}d"
            horizons[label] = {
                "horizon_days": h,
                "ready": not skipped,
                "skipped_reason": metrics.get("reason") if skipped else None,
                "total_evaluated": metrics.get("total_evaluated"),
                "correct": metrics.get("correct"),
                "hit_rate": metrics.get("hit_rate"),
                "positive_total": metrics.get("positive_total"),
                "positive_correct": metrics.get("positive_correct"),
                "positive_hit_rate": metrics.get("positive_hit_rate"),
                "negative_total": metrics.get("negative_total"),
                "negative_correct": metrics.get("negative_correct"),
                "negative_hit_rate": metrics.get("negative_hit_rate"),
                "rows_scanned": metrics.get("rows_scanned"),
                "skipped_no_price": metrics.get("skipped_no_price"),
                "threshold": metrics.get("threshold", 0.55),
            }
            if not skipped:
                ready_horizons += 1
                hr = metrics.get("hit_rate")
                if isinstance(hr, (int, float)) and hr > best_hit_rate:
                    best_hit_rate = float(hr)
                    best_horizon = label
        except Exception as e:
            log.warning("forward_prediction_accuracy(%dd) failed: %s", h, e)
            horizons[f"{h}d"] = {
                "horizon_days": h,
                "ready": False,
                "skipped_reason": f"error: {e}",
            }

    return {
        "ok": True,
        "benchmark": benchmark,
        "min_samples": min_samples,
        "horizons": horizons,
        "summary": {
            "ready_horizons": ready_horizons,
            "best_horizon": best_horizon,
            "best_hit_rate": best_hit_rate if best_hit_rate >= 0 else None,
        },
    }


@router.get("/ops/eval/suite/categories", dependencies=[Depends(require_api_key)])
def ops_eval_suite_categories():
    """List all test suite categories with metadata (no test execution)."""
    from ..evals.suite_report import list_categories
    return list_categories()


@router.get("/ops/eval/suite/run/{category_id}", dependencies=[Depends(require_api_key)])
def ops_eval_suite_run_category(category_id: str, timeout: int = 180):
    """Run tests for a single category and return structured results."""
    from ..evals.suite_report import run_category
    return run_category(category_id, timeout=min(timeout, 300))


@router.get("/ops/eval/suite/run-all", dependencies=[Depends(require_api_key)])
def ops_eval_suite_run_all():
    """Run all test categories (excluding LLM). Takes 3-5 minutes."""
    from ..evals.suite_report import run_all_categories
    return run_all_categories()


@router.post("/ops/eval/suite/upload", dependencies=[Depends(require_api_key)])
async def ops_eval_suite_upload(request: Request):
    """Upload test suite results (from CI or local run) for caching."""
    body = await request.json()
    from ..evals.suite_report import cache_suite_results
    cache_suite_results(body)
    return {"ok": True, "message": "Suite results cached"}


@router.post("/ops/eval/fill-gaps", dependencies=[Depends(require_api_key)])
def ops_eval_fill_gaps():
    """Trigger pipelines to fill empty data readiness tables (sell_side_ratings, earnings, strategy)."""
    from ..evals.data_readiness import (
        fill_sell_side_ratings,
        fill_earnings_events,
        fill_strategy_snapshots,
    )
    return {
        "ok": True,
        "sell_side_ratings": fill_sell_side_ratings(),
        "earnings_events": fill_earnings_events(),
        "strategy_eval_snapshots": fill_strategy_snapshots(),
    }


@router.get("/ops/eval/valuation-backtest", dependencies=[Depends(require_api_key)])
def ops_eval_valuation_backtest():
    """Run valuation quality backtest: IC, quintile spread, hit rate, MAE, calibration, bias."""
    from ..evals.valuation_backtest import eval_valuation_backtest
    return eval_valuation_backtest()


@router.get("/ops/eval/predictive-accuracy", dependencies=[Depends(require_api_key)])
def ops_eval_predictive_accuracy(region: str = "us"):
    """Latest predictive accuracy metrics for external publishing."""
    from ..evals.predictive_accuracy import get_latest_predictive_accuracy
    return get_latest_predictive_accuracy(region=region)


@router.get("/ops/eval/data-readiness", dependencies=[Depends(require_api_key)])
def ops_eval_data_readiness(region: str = "us"):
    """Data gap analysis for internal eval dashboard."""
    from ..evals.data_readiness import compute_data_readiness
    return compute_data_readiness(region=region)


@router.get("/ops/eval/external-validation", dependencies=[Depends(require_api_key)])
def ops_eval_external_validation():
    """External validation: consensus agreement, price target alignment, signal consistency."""
    from ..evals.eval_external_validation import eval_external_validation
    return eval_external_validation()


@router.get("/ops/conviction-accuracy", dependencies=[Depends(require_api_key)])
def ops_conviction_accuracy(
    region: str = "us",
    days: int = 90,
):
    """Return conviction accuracy: % of BUY calls that beat SPY over `days` holding period.

    North Star metric for research quality. Only evaluates calls where the full
    holding period has elapsed (run_ts + days <= now).

    Returns:
      period_days, total_calls, evaluated, buy_beat_sp500, hit_rate, avg_alpha,
      spy_available, by_conviction_bucket
    """
    from ..evals.conviction_accuracy import compute_conviction_accuracy
    return compute_conviction_accuracy(region=region, days=days)


@router.get("/accuracy/track-record")
async def get_public_track_record(region: str = "us"):
    """Public endpoint for publishable accuracy metrics.

    No auth required. Only returns metrics with sufficient sample sizes
    (N>=30 for hit rate, N>=20 for calibration). Returns null for metrics
    that don't meet thresholds.
    """
    from ..evals.predictive_accuracy import get_publishable_metrics
    return get_publishable_metrics(region=region)


@router.get("/ops/data-freshness", dependencies=[Depends(require_api_key)])
def ops_data_freshness():
    """Return freshness status of key data tables.

    Thresholds: analyst_rankings < 25h, screener < 8 days, earnings_events < 6h.
    """
    from ..evals.conviction_accuracy import compute_ops_data_freshness
    return compute_ops_data_freshness()


# ---------------------------------------------------------------------------
# Phase 1A: Consensus engine
# ---------------------------------------------------------------------------

@router.get("/consensus/{symbol}")
def get_consensus(symbol: str, region: str = "us"):
    from ..engines.consensus_engine import fetch_consensus_signals
    result = fetch_consensus_signals(symbol.upper())
    if result is None:
        raise HTTPException(status_code=404, detail=f"No consensus data for {symbol}")
    return result


# ---------------------------------------------------------------------------
# Phase 2A: Coverage Universe CRUD
# ---------------------------------------------------------------------------

@router.get("/coverage")
def get_coverage_list(
    region: str = "us",
    tier: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.coverage_manager import get_coverage
    return get_coverage(user_id=user_id, region=region, tier=tier)


@router.get("/coverage/summary")
def coverage_summary(
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.coverage_manager import get_coverage_summary
    return get_coverage_summary(user_id=user_id, region=region)


@router.post("/coverage")
def add_coverage(
    payload: dict,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.coverage_manager import add_to_coverage
    symbol = str(payload.get("symbol", "")).upper().strip()
    if not symbol:
        raise HTTPException(status_code=422, detail="symbol is required")
    return add_to_coverage(
        user_id=user_id,
        symbol=symbol,
        region=region,
        tier=payload.get("tier", "discovery"),
        notes=payload.get("notes"),
    )


@router.patch("/coverage/{symbol}")
def update_coverage_tier(
    symbol: str,
    payload: dict,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.coverage_manager import set_tier
    new_tier = payload.get("tier")
    if not new_tier:
        raise HTTPException(status_code=422, detail="tier is required")
    return set_tier(
        user_id=user_id,
        symbol=symbol.upper(),
        region=region,
        new_tier=new_tier,
    )


@router.delete("/coverage/{symbol}")
def remove_coverage(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.coverage_manager import remove_from_coverage
    return remove_from_coverage(user_id=user_id, symbol=symbol.upper(), region=region)


@router.post("/coverage/auto-promote")
def auto_promote_coverage(
    region: str = "us",
    top_n: int = 20,
    user_id: str = Depends(get_authenticated_user_id),
):
    from ..engines.coverage_manager import auto_promote_from_screener
    return auto_promote_from_screener(user_id=user_id, region=region, top_n=top_n)


@router.get("/forensic/{symbol}")
def get_forensic(symbol: str, user_id: str = Depends(require_plan("pro", v2_free=True))):
    from app.engines.forensic_signals import fetch_forensic_signals
    result = fetch_forensic_signals(symbol.upper())
    if result is None:
        raise HTTPException(status_code=404, detail=f"No forensic data for {symbol}")
    return result


@router.get("/insider/{symbol}")
def get_insider(symbol: str, region: str = "us", user_id: str = Depends(require_plan("pro", v2_free=True))):
    from app.engines.insider_engine import fetch_insider_signals, run_insider_refresh
    sym = symbol.upper()
    result = fetch_insider_signals(sym)
    if result is None:
        # On-demand computation — try to generate data if not cached
        try:
            run_result = run_insider_refresh([sym], region=region)
            if run_result.get("ok"):
                result = fetch_insider_signals(sym)
        except Exception:
            pass
    if result is None:
        raise HTTPException(status_code=404, detail=f"No insider data for {symbol}")
    return result


@router.get("/comps/{symbol}")
def get_comps(symbol: str, region: str = "us", user_id: str = Depends(require_plan("pro", v2_free=True))):
    from app.engines.comps_engine import fetch_comps, run_comps_engine
    sym = symbol.upper()
    result = fetch_comps(sym)
    if result is None:
        # On-demand computation — try to generate data if not cached
        try:
            run_result = run_comps_engine([sym], region=region)
            if run_result.get("ok"):
                result = fetch_comps(sym)
        except Exception:
            pass
    if result is None:
        raise HTTPException(status_code=404, detail=f"No comps data for {symbol}")
    return result


@router.get("/forward-model/{symbol}")
def get_forward_model(symbol: str, region: str = "us", user_id: str = Depends(require_plan("pro", v2_free=True))):
    from app.engines.forward_model import fetch_forward_model, run_forward_model
    sym = symbol.upper()
    result = fetch_forward_model(sym)
    if result is None:
        # On-demand computation — try to generate data if not cached
        try:
            run_result = run_forward_model([sym], region=region)
            if run_result.get("ok"):
                result = fetch_forward_model(sym)
        except Exception:
            pass
    if result is None:
        raise HTTPException(status_code=404, detail=f"No forward model for {symbol}")
    return result


# ---------------------------------------------------------------------------
# Phase 3B: Thesis Manager
# ---------------------------------------------------------------------------

# NOTE: the static "/thesis/<word>" GET routes (acc, open-questions) MUST be
# declared BEFORE the "/thesis/{symbol}" catch-all below. FastAPI matches in
# declaration order, so the catch-all would otherwise swallow them as
# symbol="acc"/"open-questions" and 404. (ACC Phase 0 / MVP M1.)
@router.get("/thesis/acc")
def get_acc_route(region: str = "us", user_id: str = Depends(get_authenticated_user_id)):
    """The user's current ACC + brake reads (for a self-view; company rollup is the nightly job)."""
    from app.engines.examined_conviction import compute_acc
    return compute_acc(user_id, region=region)


@router.get("/thesis/open-questions")
def get_open_questions_route(
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),   # authed, NOT Pro-gated (user's own data)
):
    """The user's held positions not yet examined — the open questions (inverse of ACC numerator)."""
    from app.engines.examined_conviction import open_questions
    return open_questions(user_id, region=region)


@router.get("/thesis/{symbol}")
def get_thesis(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    from app.engines.thesis_manager import fetch_thesis
    result = fetch_thesis(symbol.upper(), user_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No thesis for {symbol}")
    return result


@router.get("/thesis/{symbol}/history")
def get_thesis_history_route(
    symbol: str,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    from app.engines.thesis_manager import get_thesis_history
    return get_thesis_history(symbol.upper(), user_id)


@router.get("/analyst/short-ideas")
def get_short_ideas(
    region: str = "us",
    top_n: int = 10,
    user_id: str = Depends(get_request_user_id),
):
    """Return top short candidates with analysis (Phase 7C short book)."""
    from app.engines.short_book import generate_short_ideas
    from app.db import get_engine

    account_id = f"{user_id}_{region}"
    eng = get_engine()
    with eng.connect() as conn:
        result = generate_short_ideas(
            user_id=user_id,
            account_id=account_id,
            region=region,
            conn=conn,
        )
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "short ideas generation failed"))
    return result


# ---------------------------------------------------------------------------
# Phase 4A: Earnings Engine
# ---------------------------------------------------------------------------

@router.get("/earnings/calendar")
def get_earnings_calendar(
    days: int = 14,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    from app.engines.earnings_engine import get_upcoming_for_coverage
    return get_upcoming_for_coverage(user_id, region=region, days=days)


@router.get("/earnings/{symbol}/preview")
def get_earnings_preview(
    symbol: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    from app.engines.earnings_engine import fetch_latest_earnings_event
    event = fetch_latest_earnings_event(symbol.upper())
    if event is None or event.get("preview_json") is None:
        raise HTTPException(status_code=404, detail=f"No earnings preview for {symbol}")
    return event


@router.get("/earnings/{symbol}/history")
def get_earnings_history(
    symbol: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    from app.db import get_engine
    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT * FROM earnings_events WHERE symbol = :s ORDER BY report_date DESC LIMIT 20"
        ), {"s": symbol.upper()}).fetchall()
    return [dict(r._mapping) for r in rows]


# ---------------------------------------------------------------------------
# Phase 5A: Catalyst Engine
# ---------------------------------------------------------------------------

@router.get("/catalysts/calendar")
async def get_catalyst_calendar(
    region: str = "us",
    days: int = 90,
    user_id: str = Depends(get_request_user_id),
):
    from app.engines.catalyst_engine import get_upcoming_catalysts
    return get_upcoming_catalysts(days=days, region=region)


@router.get("/catalysts/{symbol}")
async def get_catalysts(
    symbol: str,
    region: str = "us",
    days: int = 180,
    user_id: str = Depends(get_request_user_id),
):
    from app.engines.catalyst_engine import get_upcoming_catalysts
    return get_upcoming_catalysts(symbol=symbol.upper(), days=days, region=region)


# ---------------------------------------------------------------------------
# Phase 5B: Event Monitor
# ---------------------------------------------------------------------------

@router.get("/events/recent")
async def get_recent_events(
    limit: int = 20,
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    from app.db import get_engine
    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT * FROM market_events ORDER BY created_at DESC LIMIT :n"
        ), {"n": limit}).fetchall()
    return [dict(r._mapping) for r in rows]


# ---------------------------------------------------------------------------
# Phase 6C: Performance Attribution
# ---------------------------------------------------------------------------

def _days_since_year_start() -> int:
    today = datetime.now(timezone.utc)
    year_start = datetime(today.year, 1, 1, tzinfo=timezone.utc)
    return max((today - year_start).days, 1)


@router.get("/portfolio/moves")
async def portfolio_moves_route(
    window: str = "ytd",
    account_id: str | None = None,
    region: str = "us",
    limit: int = 8,
    user_id: str = Depends(get_authenticated_user_id),
):
    """What moved the portfolio, and which holdings did it.

    The whole-book answer to the question the per-symbol chart already
    answers. Exact arithmetic on closing prices — a day's return split into
    weight-yesterday times return-today, per holding. Significant days are
    returned newest first for the selected chart period.
    """
    from app.engines.portfolio_moves import portfolio_moves
    result = portfolio_moves(user_id, account_id=account_id, region=region,
                             window=window, limit=limit)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result)
    return result


@router.get("/portfolio/attribution")
async def get_portfolio_attribution(
    period: str = "1y",
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    from app.engines.attribution import run_attribution, fetch_attribution
    from app.core.config import settings

    account_id = settings.DEFAULT_ACCOUNT_ID
    period_days = {"1y": 365, "6m": 180, "3m": 90, "ytd": _days_since_year_start()}.get(period, 365)

    # Try cached result first (less than 24h old)
    cached = fetch_attribution(account_id, period_days)
    if cached:
        return cached

    # Compute fresh
    from app.db import get_engine
    eng = get_engine()
    with eng.connect() as conn:
        result = run_attribution(
            account_id=account_id,
            user_id=user_id,
            period_days=period_days,
            conn=conn,
        )
    return result


# ---------------------------------------------------------------------------
# Phase 7B: Company Knowledge Base
# ---------------------------------------------------------------------------

@router.get("/knowledge/{symbol}")
async def get_company_knowledge(
    symbol: str,
    knowledge_type: str | None = None,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    from app.engines.knowledge_base import get_knowledge, get_knowledge_summary
    knowledge_types = [knowledge_type] if knowledge_type else None
    rows = get_knowledge(symbol.upper(), knowledge_types=knowledge_types)
    summary = get_knowledge_summary(symbol.upper())
    return {"symbol": symbol.upper(), "knowledge": rows, "summary": summary}


# ---------------------------------------------------------------------------
# User screener rankings (personalized symbol shortlist)
# ---------------------------------------------------------------------------

@router.get("/screener/my-rankings")
async def get_my_screener_rankings(
    region: str = "us",
    top_n: int = 100,
    user_id: str = Depends(get_authenticated_user_id),
):
    from app.engines.user_rankings import get_user_ranked_list
    rows = get_user_ranked_list(user_id, region, top_n=top_n)
    return {"rankings": rows, "count": len(rows)}


@router.post("/screener/my-rankings/refresh")
async def refresh_my_screener_rankings(
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    from app.engines.user_rankings import compute_user_rankings
    return compute_user_rankings(user_id, region)


# ---------------------------------------------------------------------------
# Sprint 1 — Public demo endpoint (no auth, rate-limited)
# GET /stock/demo/{symbol}
# ---------------------------------------------------------------------------
import logging as _logging
from fastapi import Request as _Request  # noqa: used below
# NOTE: function signatures must use `Request` (not `_Request`) because
# `from __future__ import annotations` stringifies annotations and FastAPI
# special-cases the literal string "Request" to recognise it as the ASGI request.
from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

_demo_log = _logging.getLogger(__name__ + ".demo")
_demo_limiter = Limiter(key_func=get_remote_address)

# Public router — no require_api_key at router level
public_router = APIRouter(tags=["public"])

DEMO_ALLOWED_SYMBOLS = {"AAPL"}
DEMO_DISCLOSURE = (
    "This analysis is generated by an AI system using publicly available data. "
    "It is for informational purposes only and does not constitute financial advice. "
    "Past performance is not indicative of future results."
)


@public_router.get("/stock/demo/{symbol}", response_class=JSONResponse)
@_demo_limiter.limit("20/minute")
def stock_demo(symbol: str, request: Request):
    """
    Public demo endpoint — returns full analyst output for AAPL without auth.
    Only AAPL is permitted. Rate-limited to 20 req/min per IP.
    """
    sym = symbol.upper().strip()
    if sym not in DEMO_ALLOWED_SYMBOLS:
        raise HTTPException(
            status_code=403,
            detail=f"Demo only available for AAPL. Got: {symbol}",
        )

    row = get_analyst_research(symbol=sym, run_ts=None, region="us", user_id=None)
    deep = get_latest_deep_insight(symbol=sym, user_id=None, region="us")

    if not row:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Analysis for {sym} is not yet available. "
                "The analyst runs daily — please check back in a few hours."
            ),
        )

    shaped = _shape_research_dual_channel(serialize_row(row))
    shaped["deep_dive"] = serialize_row(deep) if deep else None
    shaped["disclosure"] = DEMO_DISCLOSURE
    shaped["demo"] = True

    # Inject forensic signals into checklist_json so the demo frontend can display them
    try:
        from app.engines.forensic_signals import fetch_forensic_signals
        forensic = fetch_forensic_signals(sym)
        if forensic:
            research = shaped.get("research") or {}
            cl = research.get("checklist_json") or {}
            cl["beneish_m"] = forensic.get("beneish_m")
            cl["beneish_flag"] = bool(forensic.get("beneish_flag")) if forensic.get("beneish_flag") is not None else None
            cl["piotroski_f"] = forensic.get("piotroski_f")
            research["checklist_json"] = cl
            shaped["research"] = research
    except Exception as _fe:
        _demo_log.warning("stock_demo: forensic inject failed for %s: %s", sym, _fe)

    return shaped


# ---------------------------------------------------------------------------
# ETF Reference lookup
# ---------------------------------------------------------------------------

@router.get("/etf-reference/{symbol}")
async def get_etf_reference(symbol: str):
    """Return ETF metadata from etf_reference table, or 404 if not an ETF."""
    sym = (symbol or "").upper().strip()
    if not sym:
        raise HTTPException(status_code=400, detail="symbol required")
    try:
        from app.db import get_engine as _get_engine
        eng = _get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("""
                    SELECT symbol, name, asset_class, sector, country, industry,
                           expense_ratio, dividend_yield, aum, risk_level
                    FROM etf_reference
                    WHERE symbol = :sym
                    LIMIT 1
                """),
                {"sym": sym},
            ).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail=f"{sym} not found in ETF reference")
        return dict(row)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── Price history batch sync ─────────────────────────────────────────────────


@router.post("/ops/filing-sentiment/run", dependencies=[Depends(require_api_key)])
async def ops_filing_sentiment_run(
    background_tasks: BackgroundTasks,
    top_n: int = 50,
    _api_key=Depends(require_api_key),
):
    from app.workers.scheduler import job_filing_sentiment
    import os
    os.environ["FILING_SENTIMENT_TOP_N"] = str(top_n)
    background_tasks.add_task(job_filing_sentiment)
    return {"ok": True, "message": f"Filing sentiment analysis started (top_n={top_n})"}


@router.get("/filing-sentiment/{symbol}")
async def get_filing_sentiment(
    symbol: str,
):
    from app.engines.filing_sentiment import fetch_filing_sentiment
    result = fetch_filing_sentiment(symbol.upper())
    if result is None:
        raise HTTPException(status_code=404, detail=f"No sentiment data for {symbol}")
    return result


@router.get("/company-profile/{symbol}")
async def get_company_profile(symbol: str, region: str = "us"):
    """Plain-English company introduction (business description + sector/industry/
    market cap), cached from FMP. Powers the Opportunity-card hover explainer.
    Public — available to anonymous + Starter + Pro users."""
    from app.engines.company_profile import fetch_company_profile
    result = fetch_company_profile(symbol.upper(), region)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No profile for {symbol}")
    return result


@router.post("/ops/price-history/refresh", dependencies=[Depends(require_api_key)])
async def ops_price_history_refresh(
    background_tasks: BackgroundTasks,
    top_n: int = 100,
    lookback_days: int = 400,
    _api_key=Depends(require_api_key),
):
    from app.workers.scheduler import job_price_history_refresh
    import os
    os.environ["PRICE_HISTORY_TOP_N"] = str(top_n)
    os.environ["PRICE_HISTORY_LOOKBACK_DAYS"] = str(lookback_days)
    background_tasks.add_task(job_price_history_refresh)
    return {"ok": True, "message": f"Price history refresh started (top_n={top_n}, lookback={lookback_days}d)"}


# ─── Universe Scores ──────────────────────────────────────────────────────────


@router.get("/universe/top")
def universe_top(
    view: str = "POSITIVE",
    sector: str | None = None,
    industry: str | None = None,
    limit: int = 20,
    user_id: str = Depends(get_request_user_id),
):
    """Top-scored stocks from the quantitative universe scoring engine."""
    from ..db import get_engine
    eng = get_engine()
    with eng.connect() as conn:
        filters = ["view = :view"]
        params: dict = {"view": view.upper(), "limit": min(limit, 100)}
        if sector:
            filters.append("sector = :sector")
            params["sector"] = sector
        if industry:
            filters.append("industry = :industry")
            params["industry"] = industry
        where = " AND ".join(filters)
        rows = conn.execute(text(f"""
            SELECT DISTINCT ON (symbol)
                symbol, view, conviction, upside_pct, score_composite,
                target_base, confidence, sector, industry, market_cap,
                pe_fwd, growth_rate, vol_1y
            FROM universe_scores
            WHERE {where}
            ORDER BY symbol, run_ts DESC
        """), params).fetchall()

    # Sort by composite and limit
    results = sorted(
        [dict(r._mapping) for r in rows],
        key=lambda x: x.get("score_composite") or 0,
        reverse=True,
    )[:params["limit"]]

    return {"ok": True, "count": len(results), "results": results}


@router.post("/ops/universe/score", dependencies=[Depends(require_api_key)])
def trigger_universe_scoring(
    background_tasks: BackgroundTasks,
    region: str = "us",
    _api_key=Depends(require_api_key),
):
    """Trigger batch quantitative scoring of the full stock universe."""
    from ..engines.universe_scorer import run_universe_scoring
    background_tasks.add_task(run_universe_scoring, region)
    return {"ok": True, "message": "Universe scoring started"}


@router.get("/factor-scores/{symbol}")
def get_factor_scores(symbol: str):
    """Per-symbol factor scores (beta, value, growth, momentum, quality, risk, style_box)."""
    from ..engines.factor_exposure import fetch_symbol_factor_scores
    result = fetch_symbol_factor_scores(symbol.upper())
    if result is None:
        raise HTTPException(status_code=404, detail=f"No factor scores for {symbol}")
    return result


@router.get("/etf-analysis/{symbol}")
def get_etf_analysis(
    symbol: str,
    region: str = "us",
):
    """ETF-native analysis: holdings, allocation, expense, performance, quality, score.

    If no pre-computed analysis exists, generates on-demand for known ETFs.
    First request may take 10-20s; subsequent requests are instant.
    """
    from ..engines.etf_analysis_engine import fetch_etf_analysis, run_etf_analysis
    from ..engines.etf_constituents_engine import is_etf
    sym = symbol.upper()
    result = fetch_etf_analysis(sym, region)
    if result is not None:
        return result
    # On-demand: generate analysis if symbol is a known ETF
    if is_etf(sym):
        try:
            run_result = run_etf_analysis(sym, region)
            if run_result.get("ok"):
                # Also generate verdict
                try:
                    from ..engines.etf_verdict_engine import run_etf_verdict
                    run_etf_verdict(sym, region=region)
                except Exception:
                    pass  # verdict is nice-to-have, analysis is required
                result = fetch_etf_analysis(sym, region)
                if result is not None:
                    return result
        except Exception as e:
            _logging.getLogger(__name__).warning("on-demand etf analysis failed for %s: %s", sym, e)
    raise HTTPException(status_code=404, detail=f"No ETF analysis for {sym}")


@router.post("/ops/etf-analysis/run", dependencies=[Depends(require_api_key)])
async def ops_etf_analysis_run(
    background_tasks: BackgroundTasks,
    symbols: str | None = None,
    _api_key=Depends(require_api_key),
):
    """Run ETF analysis for specified symbols or all ETFs held by users.

    Pass ?symbols=VOO,SCHD,BND or omit to auto-detect ETFs from portfolio positions.
    """
    def _run(syms: list[str]):
        from app.engines.etf_analysis_engine import run_etf_analysis
        results = {}
        for s in syms:
            results[s] = run_etf_analysis(s.upper())
        _logging.getLogger(__name__).info("ops/etf-analysis/run complete: %s", {s: r.get("ok") for s, r in results.items()})

    if symbols:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    else:
        # Auto-detect ETFs from all portfolio positions
        from ..db import get_engine as get_db_engine
        eng = get_db_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT p.symbol FROM portfolio_positions p "
                "JOIN etf_reference e ON e.symbol = p.symbol"
            )).fetchall()
        sym_list = [r[0] for r in rows]

    if not sym_list:
        return {"ok": True, "message": "No ETFs found to analyze"}

    background_tasks.add_task(_run, sym_list)
    return {"ok": True, "message": f"ETF analysis started for {len(sym_list)} symbols: {sym_list}"}


# ── Treasury Yield Curve ──


@router.get("/treasury/yield-curve")
def get_treasury_yield_curve():
    from app.engines.treasury_yield import get_current_yield_curve
    return get_current_yield_curve()


@router.get("/treasury/rate-sensitivity")
def get_rate_sensitivity(duration: float):
    from app.engines.treasury_yield import compute_rate_sensitivity
    scenarios = compute_rate_sensitivity(duration)
    return {"ok": True, "duration": duration, "scenarios": scenarios}


@router.post("/ops/treasury/refresh", dependencies=[Depends(require_api_key)])
async def ops_treasury_refresh(background_tasks: BackgroundTasks):
    from app.engines.treasury_yield import refresh_yield_curve

    def _run():
        result = refresh_yield_curve()
        _logging.getLogger(__name__).info("treasury/refresh done: %s", result)

    background_tasks.add_task(_run)
    return {"ok": True, "message": "Treasury yield curve refresh started"}


# ── ETF Verdicts ──


@router.get("/etf-verdict/{symbol}")
def get_etf_verdict(
    symbol: str,
    region: str = "us",
):
    """Get the latest ETF verdict (analysis + thesis/conviction).

    Generates on-demand if missing for known ETFs (same as /etf-analysis).
    """
    from ..engines.etf_analysis_engine import fetch_etf_analysis, run_etf_analysis
    from ..engines.etf_constituents_engine import is_etf

    sym = symbol.upper()
    result = fetch_etf_analysis(sym, region)
    if result is None and is_etf(sym):
        try:
            run_result = run_etf_analysis(sym, region)
            if run_result.get("ok"):
                try:
                    from ..engines.etf_verdict_engine import run_etf_verdict
                    run_etf_verdict(sym, region=region)
                except Exception:
                    pass
                result = fetch_etf_analysis(sym, region)
        except Exception as e:
            _logging.getLogger(__name__).warning("on-demand etf verdict failed for %s: %s", sym, e)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No ETF analysis for {sym}")
    return {
        "symbol": result.get("symbol"),
        "asset_class": result.get("asset_class"),
        "verdict": result.get("verdict"),
        "verdict_thesis": result.get("verdict_thesis"),
        "verdict_conviction": result.get("verdict_conviction"),
        "etf_score": result.get("etf_score"),
        "etf_rating": result.get("etf_rating"),
        "expense_ratio": result.get("expense_ratio"),
        "return_1y": result.get("return_1y"),
        "sharpe_ratio": result.get("sharpe_ratio"),
        "holdings_count": result.get("holdings_count"),
        "aum": result.get("aum"),
    }


@router.post("/ops/etf-verdict/run", dependencies=[Depends(require_api_key)])
async def ops_etf_verdict_run(
    background_tasks: BackgroundTasks,
    symbols: str | None = None,
    _api_key=Depends(require_api_key),
):
    """Run ETF verdict engine for specified symbols or all portfolio ETFs.

    Pass ?symbols=VOO,SCHD,BND or omit to auto-detect ETFs from portfolio positions.
    """
    def _run(syms: list[str]):
        from app.engines.etf_verdict_engine import run_etf_verdict
        results = {}
        for s in syms:
            results[s] = run_etf_verdict(s.upper())
        _logging.getLogger(__name__).info(
            "ops/etf-verdict/run complete: %s",
            {s: r.get("ok") for s, r in results.items()},
        )

    if symbols:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    else:
        from ..db import get_engine as get_db_engine
        eng = get_db_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT DISTINCT p.symbol FROM portfolio_positions p "
                "JOIN etf_reference e ON e.symbol = p.symbol"
            )).fetchall()
        sym_list = [r[0] for r in rows]

    if not sym_list:
        return {"ok": True, "message": "No ETFs found for verdict generation"}

    background_tasks.add_task(_run, sym_list)
    return {"ok": True, "message": f"ETF verdict started for {len(sym_list)} symbols: {sym_list}"}



# ---------------------------------------------------------------------------
#  Public research endpoint (no auth) — SEO pages
# ---------------------------------------------------------------------------
_PUBLIC_RESEARCH_ENABLED = os.getenv("PUBLIC_RESEARCH_ENABLED", "1").lower() in ("1", "true", "yes")

# Only SUCCESSES are cached. The previous @lru_cache pinned failures too, so a
# single transient DB error 404'd a symbol for the lifetime of the process.
_PUBLIC_RESEARCH_CACHE: dict[str, dict] = {}
_PUBLIC_RESEARCH_CACHE_MAX = 256


def _fetch_public_research(symbol: str) -> dict | None:
    """Basic public research for a symbol, for the SEO pages.

    Each lookup is guarded on its own. This function used to run all three
    inside one try block, so when `user_screener_rankings` turned out to have
    no `sector` column in production the UndefinedColumn aborted the
    transaction, the whole payload came back None, the route 404'd, and every
    one of the 50 pre-rendered /research/<sym> pages shipped `noindex` — while
    the verdicts, sectors and prices were all sitting in the database. An
    optional field must never be able to suppress the required ones.
    """
    view = conviction = upside = sector = price = None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            def _one(label: str, sql: str):
                try:
                    return conn.execute(text(sql), {"sym": symbol}).fetchone()
                except Exception as e:
                    import logging as _logging
                    _logging.getLogger(__name__).warning(
                        "public_research(%s) %s failed: %s", symbol, label, e)
                    # A failed statement poisons the transaction in Postgres;
                    # roll back so the remaining lookups can still run.
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    return None

            ar = _one("analyst_rankings", """
                SELECT analyst_view, conviction, upside_pct
                FROM analyst_rankings
                WHERE symbol = :sym
                ORDER BY run_ts DESC
                LIMIT 1
            """)
            if ar is not None:
                m = ar._mapping
                view = m["analyst_view"]
                conviction = m["conviction"]
                upside = float(m["upside_pct"]) if m["upside_pct"] is not None else None

            # sector lives on company_profiles. It is NOT on
            # user_screener_rankings, which this read previously targeted.
            sr = _one("company_profiles", """
                SELECT sector
                FROM company_profiles
                WHERE symbol = :sym AND sector IS NOT NULL
                LIMIT 1
            """)
            if sr is not None:
                sector = sr._mapping["sector"]

            pr = _one("market_price_daily", """
                SELECT close
                FROM market_price_daily
                WHERE symbol = :sym
                ORDER BY ts DESC
                LIMIT 1
            """)
            if pr is not None and pr._mapping["close"] is not None:
                price = float(pr._mapping["close"])
    except Exception as e:
        import logging as _logging
        _logging.getLogger(__name__).warning("public_research(%s) failed: %s", symbol, e)
        return None

    # Nothing resolved at all → let the route 404 so the page stays noindex
    # rather than publishing an empty shell.
    if view is None and sector is None and price is None:
        return None

    return {
        "symbol": symbol,
        "analyst_view": view,
        "conviction": conviction,
        "upside_pct": upside,
        "sector": sector,
        "latest_price": price,
    }


def _cached_public_research(symbol: str) -> dict | None:
    hit = _PUBLIC_RESEARCH_CACHE.get(symbol)
    if hit is not None:
        return hit
    result = _fetch_public_research(symbol)
    if result is not None:
        if len(_PUBLIC_RESEARCH_CACHE) >= _PUBLIC_RESEARCH_CACHE_MAX:
            _PUBLIC_RESEARCH_CACHE.clear()
        _PUBLIC_RESEARCH_CACHE[symbol] = result
    return result


@router.get("/research/public/{symbol}")
async def get_public_research(symbol: str):
    """Public (no auth) endpoint returning basic research data for SEO pages."""
    if not _PUBLIC_RESEARCH_ENABLED:
        raise HTTPException(status_code=404, detail="Public research disabled")
    result = _cached_public_research(symbol.upper())
    if result is None:
        raise HTTPException(status_code=404, detail=f"No data for {symbol}")
    return result


# ── Unified Opportunities ──────────────────────────────────────────────────

@router.get("/ideas/discover")
def discover_ideas_v2(
    limit: int = Query(default=24, ge=1, le=50),
    region: str | None = None,
    channel: str | None = None,
    refresh: bool = False,
    user_id: str = Depends(get_request_user_id),
):
    """Cheap deterministic idea candidates for investigation.

    This is the scalable discovery layer upstream of the full Lead Analyst
    pipeline: no per-symbol LLM calls, cached candidate rows, explicit
    integrity/usefulness gates, and promotion only after user intent.
    """
    from ..engines.ideas_engine_v2 import discover_ideas

    return discover_ideas(
        user_id=user_id,
        region=region or "us",
        limit=limit,
        channel=channel,
        refresh=refresh,
    )


@router.get("/ideas/{symbol}/explain")
def explain_idea_v2(
    symbol: str,
    region: str | None = None,
    user_id: str = Depends(get_request_user_id),
):
    from ..engines.ideas_engine_v2 import explain_idea

    return explain_idea(symbol=symbol, user_id=user_id, region=region or "us")


@router.post("/ideas/feedback")
def feedback_idea_v2(
    payload: dict[str, Any] = Body(default={}),
    user_id: str = Depends(get_request_user_id),
):
    from ..engines.ideas_engine_v2 import record_idea_feedback

    return record_idea_feedback(
        user_id=user_id,
        symbol=str(payload.get("symbol") or ""),
        action=str(payload.get("action") or ""),
        region=str(payload.get("region") or "us"),
        channel=payload.get("channel"),
        run_id=payload.get("run_id"),
        context=payload.get("context") if isinstance(payload.get("context"), dict) else None,
    )


@router.post("/ideas/{symbol}/promote")
def promote_idea_v2(
    symbol: str,
    payload: dict[str, Any] = Body(default={}),
    region: str | None = None,
    user_id: str = Depends(get_request_user_id),
):
    from ..engines.ideas_engine_v2 import promote_idea

    return promote_idea(
        symbol=symbol,
        user_id=user_id,
        region=region or str(payload.get("region") or "us"),
        run_id=payload.get("run_id"),
    )


@router.get("/opportunities")
def opportunities(
    limit: int = 20,
    region: str | None = None,
    user_id: str = Depends(get_request_user_id),
):
    """Unified opportunities: deep-analyzed + quant-scored.

    Path C (2026-05-18) — `portfolio_fit_score` is the personalization
    carrier (per-user fit weighting). It's only emitted to Advisor-tier
    users so the cards read as research output for everyone else.
    """
    from ..engines.opportunities import get_unified_opportunities

    result = get_unified_opportunities(
        user_id=user_id,
        region=region or "us",
        limit=limit,
    )

    is_advisor = False
    if settings.PLAN_GATING_ENABLED:
        try:
            from app.engines.billing import is_plan_at_least
            is_advisor = is_plan_at_least(user_id, "advisor")
        except Exception:
            is_advisor = False

    def _strip_fit(opps: list) -> list:
        if is_advisor or not isinstance(opps, list):
            return opps
        out = []
        for o in opps:
            if not isinstance(o, dict):
                out.append(o)
                continue
            clean = {k: v for k, v in o.items() if k != "portfolio_fit_score"}
            out.append(clean)
        return out

    # Starter gating: same pattern as ideas_today
    if settings.PLAN_GATING_ENABLED:
        try:
            from app.engines.billing import is_plan_at_least
            if not is_plan_at_least(user_id, "pro"):
                opps = result.get("opportunities", []) if isinstance(result, dict) else []
                visible = settings.STARTER_IDEAS_VISIBLE
                return {
                    "ok": True,
                    "opportunities": _strip_fit(opps[:visible]),
                    "channels": result.get("channels", {}),
                    "meta": result.get("meta", {}),
                    "count": len(opps),
                    "gated": len(opps) > visible,
                    "upgrade_feature": "opportunities",
                    "disclosure": result.get("disclosure"),
                }
        except Exception:
            pass

    if isinstance(result, dict) and "opportunities" in result:
        result["opportunities"] = _strip_fit(result.get("opportunities", []))
    return result


@router.get("/consensus-trend/{symbol}")
def get_consensus_trend_endpoint(
    symbol: str,
    region: str | None = None,
    user_id: str = Depends(get_authenticated_user_id),
):
    """WSJ-style consensus trend: ratings migration, estimate drift,
    quarterly beat/miss vs analyst range, and price-target dispersion.
    Available to all logged-in users (Starter + Pro)."""
    from app.engines.consensus_engine import get_consensus_trend
    return get_consensus_trend(symbol.upper(), region=region)


@router.get("/sector-research")
async def get_sector_research(
    authorization: str | None = Header(default=None, alias="Authorization"),
):
    """Institutional-grade sector research scorecard.

    Combines sector_strategy (scores + narratives), macro_regime (cycle
    position), market_breadth (rotation ranking), industry_outlook
    (demand/regulatory/catalysts), and portfolio_xray (user sector
    weights vs S&P 500 benchmark) into a single payload.
    """
    from app.engines.sector_research import build_sector_research
    from app.security.supabase_auth import user_id_from_authorization
    user_id = None
    try:
        user_id = user_id_from_authorization(authorization, required=False)
    except Exception:
        pass
    return build_sector_research(user_id=user_id)


@router.get("/sector-research/{sector}")
async def get_sector_detail_endpoint(
    sector: str,
    authorization: str | None = Header(default=None, alias="Authorization"),
):
    """Deep sector research for one sector — thesis, companies, charts."""
    from app.engines.sector_research import get_sector_detail
    from app.security.supabase_auth import user_id_from_authorization
    user_id = None
    try:
        user_id = user_id_from_authorization(authorization, required=False)
    except Exception:
        pass
    return get_sector_detail(sector, user_id=user_id)


# ── Live DCF Recalc ─────────────────────────────────────────────────

@router.get("/analyst/history/{symbol}")
async def get_analyst_history(
    symbol: str,
    limit: int = Query(default=5, le=20),
    user_id: str = Depends(get_authenticated_user_id),
):
    """Return last N analysis runs for a symbol — for 'what changed since last time'."""
    from ..db import get_engine
    import json as _json

    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT run_ts, model_version,
                   thesis_json->>'view' AS view,
                   thesis_json->>'conviction_score' AS conviction,
                   thesis_json->>'target_base' AS target_base,
                   thesis_json->>'target_low' AS target_low,
                   thesis_json->>'target_high' AS target_high
            FROM analyst_research
            WHERE symbol = :sym AND user_id = :uid
            ORDER BY run_ts DESC
            LIMIT :lim
        """), {"sym": symbol.upper(), "uid": user_id, "lim": limit}).fetchall()

    if not rows:
        # Try without user_id filter (shared analyses)
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT run_ts, model_version,
                       thesis_json->>'view' AS view,
                       thesis_json->>'conviction_score' AS conviction,
                       thesis_json->>'target_base' AS target_base
                FROM analyst_research
                WHERE symbol = :sym
                ORDER BY run_ts DESC
                LIMIT :lim
            """), {"sym": symbol.upper(), "lim": limit}).fetchall()

    return [dict(r._mapping) for r in rows]


@router.get("/options-signal/{symbol}")
async def get_options_signal(
    symbol: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Combined options market signal: IV surface + dealer gamma + flow + credit."""
    from app.engines.copilot_tools import run_tool
    result = run_tool("options_deep_dive", {"symbol": symbol.upper()}, user_id=user_id)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("error", "No data"))
    return result.get("result", result)


class DCFRecalcRequest(BaseModel):
    symbol: str
    scenario: str = "base"
    overrides: dict | None = None


@router.post("/valuation/dcf-recalc")
async def dcf_recalc(
    req: DCFRecalcRequest,
    user_id: str = Depends(get_authenticated_user_id),
):
    """Instant DCF repricing with custom assumptions. <50ms."""
    from app.engines.forward_model import (
        _extract_historical,
        _compute_wacc,
        _project_scenario,
    )
    from app.engines.consensus_engine import fetch_consensus_signals
    from ..db import get_engine
    from sqlalchemy import text
    import logging

    log = logging.getLogger(__name__)
    symbol = req.symbol.upper()
    overrides = req.overrides or {}
    scenario = req.scenario

    try:
        eng = get_engine()
        with eng.connect() as conn:
            historical = _extract_historical(symbol, conn)
            if not historical:
                raise HTTPException(status_code=404, detail=f"No historical data for {symbol}")

            # Market cap for WACC
            row = conn.execute(text(
                "SELECT market_cap AS mc FROM screen_results WHERE symbol = :s AND market_cap IS NOT NULL ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol}).fetchone()
            market_cap = float(row._mapping["mc"]) if row else 1e10

            wacc_result = _compute_wacc(symbol, conn, market_cap)
            base_wacc = wacc_result.get("wacc", 0.09)

            consensus = fetch_consensus_signals(symbol)

            # Build assumptions dict from overrides
            assumptions = {}
            if "revenue_growth_cagr" in overrides:
                key = f"growth_{scenario}"
                assumptions[key] = overrides["revenue_growth_cagr"]
            if "margin_y5" in overrides:
                assumptions["margin_y5"] = overrides["margin_y5"]
            if "exit_multiple" in overrides:
                assumptions["exit_multiple"] = overrides["exit_multiple"]
            if "terminal_growth" in overrides:
                assumptions["terminal_growth"] = overrides["terminal_growth"]
            # Full-numeric DCF inputs (kernel reads these straight from the dict).
            for _k in ("tax_rate", "capex_pct", "nwc_pct", "net_debt", "diluted_shares"):
                if overrides.get(_k) is not None:
                    assumptions[_k] = overrides[_k]
            # Per-year arrays are kernel kwargs.
            _growth_path = overrides.get("growth_path") if isinstance(overrides.get("growth_path"), list) else None
            _margin_path = overrides.get("margin_path") if isinstance(overrides.get("margin_path"), list) else None

            wacc = overrides.get("wacc_override", base_wacc)

            result = _project_scenario(
                historical=historical,
                scenario=scenario,
                consensus_anchor=consensus,
                wacc=wacc,
                assumptions=assumptions if assumptions else None,
                growth_path=_growth_path,
                margin_path=_margin_path,
            )

            # Get current price
            price_row = conn.execute(text(
                "SELECT close FROM market_price_daily WHERE symbol = :s ORDER BY ts DESC LIMIT 1"
            ), {"s": symbol}).fetchone()
            current_price = float(price_row._mapping["close"]) if price_row else None

            implied = result.get("implied_price") or result.get("implied_price_per_share")
            effective_assumptions = {
                "revenue_growth_cagr": result.get("revenue_cagr"),
                "margin_y5": result.get("ebitda_margin_y5"),
                "wacc_override": round(wacc, 4),
                "terminal_growth": result.get("terminal_growth"),
                "exit_multiple": result.get("exit_multiple_used"),
            }
            # Dawo's current values for the full-numeric inputs, so the frontend
            # can seed the "Advanced inputs" controls + show them as the baseline.
            _net_debt = (float(historical.get("total_debt") or 0)
                         - float(historical.get("cash_and_equivalents") or historical.get("cash") or 0))
            baseline = {
                "tax_rate": historical.get("effective_tax_rate"),
                "capex_pct": historical.get("capex_pct_rev_avg"),
                "nwc_pct": historical.get("nwc_delta_approx"),
                "net_debt": _net_debt,
                "diluted_shares": historical.get("shares_outstanding"),
            }
            return {
                "ok": True,
                "symbol": symbol,
                "scenario": scenario,
                "implied_price": round(implied, 2) if implied else None,
                "current_price": current_price,
                "upside_pct": round((implied / current_price - 1) * 100, 1) if implied and current_price else None,
                "revenue_cagr": result.get("rev_cagr"),
                "ebitda_margin_y5": result.get("ebitda_margin_y5"),
                "wacc_used": round(wacc, 4),
                "terminal_value": result.get("terminal_value"),
                "fcf_projections": result.get("fcf_projections"),
                "baseline": baseline,
                "overrides_applied": overrides,
                "effective_assumptions": effective_assumptions,
            }
    except HTTPException:
        raise
    except Exception as e:
        log.exception("dcf_recalc failed for %s: %s", symbol, e)
        return {"ok": False, "error": str(e)}


class DCFSensitivityRequest(BaseModel):
    symbol: str
    scenario: str = "base"


@router.post("/valuation/dcf-sensitivity")
async def dcf_sensitivity(
    req: DCFSensitivityRequest,
    user_id: str = Depends(get_authenticated_user_id),
):
    """5×5 WACC × terminal growth sensitivity grid. ~250ms."""
    from app.engines.forward_model import (
        _extract_historical,
        _compute_wacc,
        _project_scenario,
    )
    from app.engines.consensus_engine import fetch_consensus_signals
    from ..db import get_engine
    from sqlalchemy import text
    import logging

    log = logging.getLogger(__name__)
    symbol = req.symbol.upper()

    try:
        eng = get_engine()
        with eng.connect() as conn:
            historical = _extract_historical(symbol, conn)
            if not historical:
                raise HTTPException(status_code=404, detail=f"No historical data for {symbol}")

            row = conn.execute(text(
                "SELECT market_cap AS mc FROM screen_results WHERE symbol = :s AND market_cap IS NOT NULL ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol}).fetchone()
            market_cap = float(row._mapping["mc"]) if row else 1e10

            wacc_result = _compute_wacc(symbol, conn, market_cap)
            base_wacc = wacc_result.get("wacc", 0.09)
            consensus = fetch_consensus_signals(symbol)

            price_row = conn.execute(text(
                "SELECT close FROM market_price_daily WHERE symbol = :s ORDER BY ts DESC LIMIT 1"
            ), {"s": symbol}).fetchone()
            current_price = float(price_row._mapping["close"]) if price_row else None

            # 5 WACC values centered on base, 5 terminal growth values
            wacc_values = [round(base_wacc + delta, 4) for delta in [-0.02, -0.01, 0, 0.01, 0.02]]
            tg_values = [0.015, 0.02, 0.025, 0.03, 0.035]

            grid = []
            for w in wacc_values:
                row_data = []
                for tg in tg_values:
                    try:
                        r = _project_scenario(
                            historical=historical,
                            scenario=req.scenario,
                            consensus_anchor=consensus,
                            wacc=w,
                            assumptions={"terminal_growth": tg},
                        )
                        implied = r.get("implied_price") or r.get("implied_price_per_share")
                        row_data.append(round(implied, 2) if implied else None)
                    except Exception:
                        row_data.append(None)
                grid.append(row_data)

            return {
                "ok": True,
                "symbol": symbol,
                "current_price": current_price,
                "wacc_values": [round(w * 100, 1) for w in wacc_values],
                "tg_values": [round(t * 100, 1) for t in tg_values],
                "grid": grid,
                "base_wacc_pct": round(base_wacc * 100, 1),
            }
    except HTTPException:
        raise
    except Exception as e:
        log.exception("dcf_sensitivity failed for %s: %s", symbol, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Interactive Valuation — Phase 1: live blended-fair-value reweight.
#
# The Lead Analyst already blends DCF + Forward P/E + peer multiples +
# sell-side PT + PEG per scenario and PERSISTS the per-method prices into
# checklist_json. Reweighting (or re-probability-weighting) the blend needs
# NO model run — read the stored per-method prices and re-blend via the same
# analyze-time helper (`_blend_scenario_valuations`), so live == analyze.
#
# Anchoring discipline (reuses the AssumptionSliders DCF-slider fix): the live
# blend can drift from the analyst's absolute level, so we return
# `display_price = persisted_blended × (live_blend / analyst_blend_at_stored_weights)`
# per scenario — at unchanged weights the ratio is 1.0 and the user reads
# EXACTLY the analyst base. Pure arithmetic, <50ms. Pro-gated + rate-limited.
# ---------------------------------------------------------------------------
class BlendRequest(BaseModel):
    symbol: str
    # Modes: 'reweight' (method weights) + 'reprobability' (scenario odds) are
    # zero-model-run pure arithmetic. 'reassume' (Phase 3) re-runs the DCF
    # method per scenario from the user's assumption overrides, anchored at the
    # method level, then re-blends. 'full' (Phase 4) will re-run every method.
    mode: str = "reweight"
    method_weights: dict | None = None
    probabilities: dict | None = None
    # reassume: {scenario: {assumption_overrides: {revenue_growth_cagr,
    # margin_y5, wacc_override, terminal_growth, exit_multiple}}}.
    scenarios: dict | None = None
    # Catalyst layer (additive) — {driver_name: probability 0-1}. Applies the
    # driver-EV overlay on top of the composed expected price (Idea Lab unifies
    # all four edit layers into one reprice). Null/empty → output unchanged.
    driver_overrides: dict | None = None


@router.post("/valuation/blend", dependencies=[Depends(rate_limit("30/minute"))])
async def valuation_blend(
    req: BlendRequest,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """Live re-blend of persisted per-method scenario prices. ZERO model runs
    for reweight/reprobability; one DCF per edited scenario for reassume.

    The blend math is the reusable `valuation_blend.compute_blend` service so
    the copilot `whatif_valuation` tool reprices through the SAME anchored
    arithmetic. This route only adds the Pro gate + rate limit + 404 mapping.
    """
    import logging
    from app.engines.valuation_blend import compute_blend, BlendNotFound

    log = logging.getLogger(__name__)
    try:
        return compute_blend(
            symbol=req.symbol,
            mode=req.mode,
            method_weights=req.method_weights,
            probabilities=req.probabilities,
            scenarios=req.scenarios,
            driver_overrides=req.driver_overrides,
        )
    except BlendNotFound as e:
        raise HTTPException(
            status_code=404,
            detail=f"{e} Open its page to run one first.",
        )
    except HTTPException:
        raise
    except Exception as e:
        log.exception("valuation_blend failed for %s: %s", req.symbol, e)
        return {"ok": False, "error": str(e)}


class XeRepriceRequest(BaseModel):
    """Expectations-Engine driver-override re-price ("form your own view").
    `driver_overrides`: {driver: target_mean} OR {driver: {mean, sd}}, keyed by
    growth_y1 | growth_2_5 | margin | terminal | wacc. `units`: 'absolute' (a
    target level) or 'sigma' (a z-delta off the prior)."""
    symbol: str
    driver_overrides: dict = {}
    units: str = "absolute"


@router.post("/valuation/xe-reprice", dependencies=[Depends(rate_limit("30/minute"))])
async def valuation_xe_reprice(
    req: XeRepriceRequest,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """Re-price the Expectations Engine's DETERMINISTIC MC-DCF with the user's
    driver overrides → the user's fair-value distribution + Dawo's published
    posterior (the "You vs Dawo vs Street" overlay). Zero LLM, read-only, reuses
    the same aggregator mutation + calibration+winsor tail the published pipeline
    uses. Ship-dark: returns {invertible:False, reason:'ship_dark'} until
    XE_REPRICE_ENABLED (Phase-6 cutover)."""
    import logging
    from app.engines.expectations.driver_reprice import reprice_with_driver_adjustments

    log = logging.getLogger(__name__)
    try:
        return reprice_with_driver_adjustments(
            req.symbol, req.driver_overrides or {}, units=req.units or "absolute")
    except Exception as e:
        log.exception("valuation_xe_reprice failed for %s: %s", req.symbol, e)
        return {"ok": False, "error": str(e)}


class MonteCarloRequest(BaseModel):
    """Same edit body as BlendRequest — the user's full editsRef. The route
    reprices the per-scenario anchors via `compute_blend` (authoritative — the
    SAME display_prices the cards show) then re-runs the real scenario Monte
    Carlo over them."""
    symbol: str
    mode: str = "reassume"
    method_weights: dict | None = None
    probabilities: dict | None = None
    scenarios: dict | None = None
    driver_overrides: dict | None = None


@router.post("/valuation/monte-carlo", dependencies=[Depends(rate_limit("20/minute"))])
async def valuation_monte_carlo(
    req: MonteCarloRequest,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """Real Monte-Carlo price distribution over the USER's edited assumptions —
    the on-demand "Run simulation" the Idea Lab fires when the user finishes
    moving sliders (the live chart shows a client-side *estimate*; this is the
    real thing). Reprices the per-scenario anchors via the same anchored
    re-blend the cards use (`compute_blend`), then re-runs the deterministic
    scenario Monte Carlo (`price_distribution.build_user_distribution`) with
    Dawo's per-scenario assumptions + sensitivity for the within-scenario noise
    structure. Pure compute — NO model/LLM run. Pro-gated + rate-limited."""
    import json
    import logging
    from app.engines.valuation_blend import compute_blend, BlendNotFound
    from app.engines.price_distribution import build_user_distribution
    from ..db import get_engine
    from sqlalchemy import text

    log = logging.getLogger(__name__)
    sym = (req.symbol or "").strip().upper()

    # 1) Repriced per-scenario anchors (authoritative — == the cards' numbers).
    try:
        blend = compute_blend(
            symbol=sym,
            mode=req.mode or "reassume",
            method_weights=req.method_weights,
            probabilities=req.probabilities,
            scenarios=req.scenarios,
            driver_overrides=req.driver_overrides,
        )
    except BlendNotFound as e:
        raise HTTPException(status_code=404, detail=f"{e} Open its page to run one first.")
    except HTTPException:
        raise
    except Exception as e:
        log.exception("valuation_monte_carlo blend failed for %s: %s", sym, e)
        return {"ok": False, "error": str(e)}

    per_scenario = (blend or {}).get("per_scenario") or {}
    anchors = {
        s: (per_scenario.get(s) or {}).get("display_price")
        for s in ("bull", "base", "bear")
        if isinstance(per_scenario.get(s), dict)
    }

    # 2) Dawo's persisted checklist + current price (the within-scenario noise
    #    structure: per_scenario_assumptions + sensitivity slopes).
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT checklist_json, price_snapshot FROM analyst_research "
                    f"WHERE symbol = :s AND {read_pref.mv_filter()} "
                    f"ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1"
                ),
                {"s": sym},
            ).fetchone()
    except Exception as e:
        log.exception("valuation_monte_carlo load failed for %s: %s", sym, e)
        return {"ok": False, "error": str(e)}
    if not row:
        raise HTTPException(status_code=404, detail=f"No analysis on file for {sym}.")

    ckraw = row._mapping["checklist_json"]
    ck = json.loads(ckraw) if isinstance(ckraw, str) else (ckraw or {})
    psraw = row._mapping["price_snapshot"]
    ps = json.loads(psraw) if isinstance(psraw, str) else (psraw or {})
    current_price = None
    if isinstance(ps, dict):
        for key in ("price", "close"):
            v = ps.get(key)
            if v is not None:
                try:
                    current_price = float(v)
                    break
                except (TypeError, ValueError):
                    pass

    # 3) Real Monte Carlo over the user's anchors + odds.
    dist = build_user_distribution(
        ck if isinstance(ck, dict) else {},
        current_price,
        per_scenario_prices=anchors,
        probabilities=req.probabilities,
    )
    if not dist:
        return {"ok": False, "reason": "insufficient_inputs"}
    return {
        "ok": True,
        "distribution": dist,
        "expected_price": (blend or {}).get("display_expected_price"),
    }


# ---------------------------------------------------------------------------
# Investment-memo export (Pro) — the "save to your world" file bridge.
# Turns the canonical Lead Analyst verdict into a portable Markdown file or
# a print-ready HTML doc (browser "Save as PDF"). Pro-gated; Starter gets 403
# and the frontend surfaces an upgrade nudge (show-don't-hide).
# ---------------------------------------------------------------------------
@router.get("/export/memo/{symbol}")
def export_memo(
    symbol: str,
    format: str = Query("md", pattern="^(md|html|xlsx)$"),
    print: bool = Query(False, description="When html, auto-open the print dialog"),
    user_id: str = Depends(require_plan("pro")),
):
    """Export an investment memo for a symbol as Markdown, print-ready HTML, or
    an editable .xlsx model (export→edit→re-import round-trip)."""
    from fastapi.responses import HTMLResponse, Response
    from ..engines.memo_export import (build_memo, memo_to_markdown, memo_to_html, memo_to_xlsx,
                                       has_driver_structure, build_consultation_memo,
                                       consultation_memo_to_markdown, consultation_memo_to_html)

    sym = (symbol or "").strip().upper()
    # The symbol page serves the consultation where a driver structure exists;
    # the memo is then the read, not the retired verdict (register item 33).
    if format in ("md", "html") and has_driver_structure(sym):
        cmemo = build_consultation_memo(sym, "us", user_id)
        if cmemo:
            if format == "html":
                return HTMLResponse(content=consultation_memo_to_html(cmemo, auto_print=bool(print)))
            return Response(
                content=consultation_memo_to_markdown(cmemo),
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{sym}-read.md"'},
            )
    memo = build_memo(sym, user_id)
    if not memo:
        raise HTTPException(
            status_code=404,
            detail=f"No analysis on file for {sym}. Open its page to run one first.",
        )

    if format == "xlsx":
        xb = memo_to_xlsx(memo)
        if not xb:
            raise HTTPException(status_code=500, detail="Excel export is unavailable right now.")
        return Response(
            content=xb,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{sym}-model.xlsx"'},
        )

    if format == "html":
        return HTMLResponse(content=memo_to_html(memo, auto_print=bool(print)))

    md = memo_to_markdown(memo)
    return Response(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{sym}-memo.md"'},
    )


@router.get("/export/model/{symbol}")
def export_full_model(
    symbol: str,
    formulas: int = Query(0, description="1 = live Excel formulas (Tier 2); 0 = static values"),
    user_id: str = Depends(require_plan("pro")),
):
    """Export the FULL Damodaran-style valuation model for a symbol as a
    multi-sheet .xlsx (year-by-year DCF, WACC build-up, terminal value,
    bear/base/bull scenarios, sensitivity, and the DCF→blended-headline
    reconciliation). Gated by MODEL_XLSX_EXPORT_ENABLED (ships dark until
    the workbook is verified against prod data)."""
    import os
    from fastapi.responses import Response
    if os.getenv("MODEL_XLSX_EXPORT_ENABLED", "0").lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=404, detail="Full-model export is not available.")
    from ..engines.model_export import build_full_model
    from ..engines.model_xlsx import model_to_xlsx

    sym = (symbol or "").strip().upper()
    fm = build_full_model(sym, user_id)
    if not fm:
        raise HTTPException(
            status_code=404,
            detail=f"No analysis on file for {sym}. Open its page to run one first.",
        )
    xb = model_to_xlsx(fm, formulas=bool(formulas))
    if not xb:
        raise HTTPException(status_code=500, detail="The model export is unavailable right now.")
    return Response(
        content=xb,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{sym}-model-full.xlsx"'},
    )


@router.post("/import/model/{symbol}")
async def import_full_model(
    symbol: str,
    file: UploadFile = File(...),
    user_id: str = Depends(require_plan("pro")),
):
    """Round-trip: the user edits the model's Inputs sheet in Excel and uploads
    it back. We parse their assumptions, reprice via Dawo's anchored re-blend
    (the same `compare_my_assumptions` the chat uses), persist them as the user's
    saved model, and return the diff. Gated by MODEL_XLSX_EXPORT_ENABLED."""
    import os
    if os.getenv("MODEL_XLSX_EXPORT_ENABLED", "0").lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=404, detail="Full-model round-trip is not available.")
    from ..engines.model_export import parse_inputs_sheet
    from ..engines.copilot_tools import _compare_my_assumptions
    from ..engines.valuation_edits import save_valuation_edits

    sym = (symbol or "").strip().upper()
    try:
        content = await file.read()
    except Exception:
        raise HTTPException(status_code=400, detail="Could not read the uploaded file.")
    drivers = parse_inputs_sheet(content)
    if not drivers:
        raise HTTPException(
            status_code=400,
            detail="Couldn't read an Inputs sheet from that workbook. Export the "
                   "model from Dawo, edit the Inputs sheet, and re-upload it.",
        )
    result = _compare_my_assumptions({"symbol": sym, "user_assumptions": drivers}, user_id)
    if isinstance(result, dict) and result.get("ok"):
        try:
            save_valuation_edits(user_id, sym, assumptions=drivers)
        except Exception:
            pass
    return result


class CompareAssumptionsRequest(BaseModel):
    symbol: str
    assumptions: dict           # {canonical_key: value} — only-changed keys is fine
    save: bool = False          # Compare is informational; persist only on request
    region: str = "us"


@router.post("/valuation/compare")
def compare_assumptions_route(
    req: CompareAssumptionsRequest,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """In-app 'Compare to Dawo': diff the user's edited base-case assumptions
    (dialed in on the valuation editor) against Dawo's analyst base and reprice
    via the same anchored re-blend the chat/import paths use. Returns the
    `compare_my_assumptions` shape (the ModelDiffCard contract) — the
    no-download path to the same diff the Excel round-trip produces.

    Pro-gated; deliberately NOT gated by MODEL_XLSX_EXPORT_ENABLED (no spreadsheet
    is involved). `_compare_my_assumptions` skips keys it isn't given, so sending
    only the changed assumptions is the intended usage."""
    from ..engines.copilot_tools import _compare_my_assumptions
    from ..engines.valuation_edits import save_valuation_edits, get_valuation_edits

    sym = (req.symbol or "").strip().upper()
    result = _compare_my_assumptions(
        {"symbol": sym, "user_assumptions": req.assumptions or {}}, user_id
    )
    # Optional persist (off by default). save_valuation_edits replaces the whole
    # row, so re-pass any existing method weights / probabilities to avoid
    # clobbering them; store assumptions per-scenario ({"base": ...}) to match the
    # frontend's savedOverrides rehydration shape.
    if req.save and isinstance(result, dict) and result.get("ok"):
        try:
            prior = get_valuation_edits(user_id, sym, region=req.region) or {}
            save_valuation_edits(
                user_id=user_id,
                symbol=sym,
                assumptions={"base": req.assumptions},
                method_weights=prior.get("method_weights"),
                probabilities=prior.get("probabilities"),
                region=req.region,
            )
        except Exception:
            pass
    return result


class DriverCompareRequest(BaseModel):
    symbol: str
    driver_overrides: dict      # {driver_name: probability 0-1}
    region: str = "us"


@router.post("/valuation/driver-compare")
def driver_compare_route(
    req: DriverCompareRequest,
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """In-app 'Compare to Dawo' for catalyst odds: re-set named drivers'
    likelihoods and reprice the expected value via the EV overlay
    (your_view = published + Σ (your_prob − Dawo_prob) × magnitude). Returns the
    ModelDiffCard contract (with an extra per-row `contribution`). Pro-gated; not
    MODEL_XLSX-gated (no spreadsheet)."""
    import json as _json
    from sqlalchemy import text as _text
    from ..db import get_engine
    from ..engines.driver_ev import compute_driver_ev_view

    sym = (req.symbol or "").strip().upper()

    def _ld(v):
        if isinstance(v, dict):
            return v
        try:
            return _json.loads(v) if isinstance(v, str) else {}
        except Exception:
            return {}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(_text(
                "SELECT checklist_json FROM analyst_research "
                f"WHERE symbol = :s AND {read_pref.mv_filter()} "
                f"ORDER BY {read_pref.mv_prefer_order()}run_ts DESC LIMIT 1"
            ), {"s": sym}).fetchone()
    except Exception as e:
        return {"type": "driver_compare", "ok": False, "symbol": sym, "error": str(e)}

    if not row:
        return {
            "type": "driver_compare", "ok": False, "symbol": sym,
            "reason": "no_recent_verdict",
            "answer": (
                f"I don't have a Dawo Research valuation on file for {sym} yet, so I "
                "can't reprice its catalysts. Open its page to analyze it first."
            ),
        }

    ck = _ld(row._mapping["checklist_json"])
    drivers = ck.get("narrative_sensitivity") or []
    # Published expected price: top-level (test/simple rows) → stress_summary
    # (the canonical persisted location) → verdict fallback.
    published = ck.get("expected_price")
    if published is None:
        published = (ck.get("stress_summary") or {}).get("expected_price")
    if published is None:
        try:
            from ..engines.copilot_tools import _get_la_verdict
            v = _get_la_verdict({"symbol": sym, "depth": "summary"}, user_id=user_id)
            if isinstance(v, dict):
                published = v.get("expected_price")
        except Exception:
            pass

    ev = compute_driver_ev_view(published, drivers, req.driver_overrides or {})
    if not ev.get("ok"):
        return {**ev, "symbol": sym}

    pub, yv = ev.get("published"), ev.get("your_view")
    if ev.get("matches"):
        answer = f"Your catalyst odds for {sym} line up with ours — fair value unchanged."
    else:
        def _m(x):
            return f"${x:,.0f}" if isinstance(x, (int, float)) else "—"
        pct = ((yv / pub - 1) * 100) if (isinstance(pub, (int, float)) and pub) else None
        tail = f" ({pct:+.0f}%)" if pct is not None else ""
        answer = f"Your catalyst odds move {sym} {_m(pub)}→{_m(yv)}{tail}."

    return {
        "type": "driver_compare",
        "ok": True,
        "symbol": sym,
        "matches": ev.get("matches"),
        "analyst_expected": pub,
        "new_expected": yv,
        "diffs": ev.get("diffs"),
        "contributions": ev.get("contributions"),
        "answer": answer,
    }


@router.post("/export/comparison")
def export_comparison(
    body: dict = Body(...),
    user_id: str = Depends(require_plan("pro")),
):
    """Download a 'your model vs Dawo' comparison as a Markdown memo — the file
    back from the compare-my-model round-trip. Accepts the compare-tool result."""
    from fastapi.responses import Response
    from ..engines.memo_export import comparison_to_markdown
    sym = str(body.get("symbol") or "model").upper()
    md = comparison_to_markdown(body)
    return Response(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{sym}-model-comparison.md"'},
    )


@router.post("/export/research-plan")
def export_research_plan(
    body: dict = Body(...),
    user_id: str = Depends(require_plan("pro")),
):
    """Download an agentic research plan (screen → allocation → phased entry) as a
    Markdown memo so it doesn't vanish with the chat. Accepts the plan result."""
    from fastapi.responses import Response
    from ..engines.memo_export import research_plan_to_markdown
    md = research_plan_to_markdown(body)
    return Response(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="research-plan.md"'},
    )


@router.get("/export/portfolio-memo")
def export_portfolio_memo(
    account_id: str | None = Query(None),
    user_id: str = Depends(require_plan("pro")),
):
    """Download a portfolio-level review as a Markdown memo — the multi-symbol
    document (holdings, concentration, attention items, suggested actions)."""
    from fastapi.responses import Response
    from ..engines.memo_export import build_portfolio_memo, portfolio_memo_to_markdown
    review = build_portfolio_memo(user_id, account_id)
    if not review:
        raise HTTPException(status_code=404, detail="No portfolio on file to export.")
    md = portfolio_memo_to_markdown(review)
    return Response(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="portfolio-review.md"'},
    )


# ---------------------------------------------------------------------------
# Research workspaces (M2.2) — named, persistent research projects. Additive;
# all routes user-scoped via get_authenticated_user_id.
# ---------------------------------------------------------------------------
class WorkspaceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    thesis_symbol: str | None = None
    chat_session_id: str | None = None
    investigation_id: str | None = None
    pinned_artifacts: list | None = None


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(None, max_length=120)
    thesis_symbol: str | None = None
    chat_session_id: str | None = None
    pinned_artifacts: list | None = None
    research_plan: dict | None = None


@router.get("/workspaces")
def list_workspaces_route(user_id: str = Depends(get_authenticated_user_id)):
    from ..engines.workspace_engine import list_workspaces
    return {"ok": True, "workspaces": list_workspaces(user_id)}


@router.post("/workspaces")
def create_workspace_route(body: WorkspaceCreate, user_id: str = Depends(get_authenticated_user_id)):
    from ..engines.workspace_engine import create_workspace
    return create_workspace(
        user_id, body.name,
        investigation_id=body.investigation_id,
        thesis_symbol=body.thesis_symbol,
        chat_session_id=body.chat_session_id,
        pinned_artifacts=body.pinned_artifacts,
    )


@router.get("/workspaces/{workspace_id}")
def get_workspace_route(workspace_id: str, user_id: str = Depends(get_authenticated_user_id)):
    from ..engines.workspace_engine import get_workspace
    ws = get_workspace(workspace_id, user_id=user_id)
    if ws is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return ws


@router.put("/workspaces/{workspace_id}")
def update_workspace_route(workspace_id: str, body: WorkspaceUpdate, user_id: str = Depends(get_authenticated_user_id)):
    from ..engines.workspace_engine import update_workspace
    return update_workspace(
        workspace_id, user_id=user_id,
        name=body.name, pinned_artifacts=body.pinned_artifacts,
        chat_session_id=body.chat_session_id, thesis_symbol=body.thesis_symbol,
        research_plan=body.research_plan,
    )


@router.delete("/workspaces/{workspace_id}")
def delete_workspace_route(workspace_id: str, user_id: str = Depends(get_authenticated_user_id)):
    from ..engines.workspace_engine import delete_workspace
    return delete_workspace(workspace_id, user_id=user_id)


# ---------------------------------------------------------------------------
# Valuation edits — persist a user's reworked valuation ("Save my model").
# User-scoped (logged-in); the user's own data, not Pro-gated.
# ---------------------------------------------------------------------------
@router.post("/valuation-edits/{symbol}")
def save_valuation_edits_route(
    symbol: str,
    body: dict = Body(...),
    user_id: str = Depends(get_authenticated_user_id),
):
    """Save the user's edited valuation (assumptions / method weights / scenario
    probabilities) for a symbol. Empty body clears any saved edits."""
    from ..engines.valuation_edits import save_valuation_edits
    r = save_valuation_edits(
        user_id=user_id, symbol=symbol,
        assumptions=body.get("assumptions"),
        method_weights=body.get("method_weights"),
        probabilities=body.get("probabilities"),
        region=body.get("region", "us"),
    )
    if not r.get("ok"):
        raise HTTPException(status_code=400, detail=r.get("error", "save failed"))
    return r


@router.get("/valuation-edits/{symbol}")
def get_valuation_edits_route(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),
):
    """Fetch the user's saved valuation edits for a symbol (for rehydrate)."""
    from ..engines.valuation_edits import get_valuation_edits
    r = get_valuation_edits(user_id=user_id, symbol=symbol, region=region)
    return {**r, "found": True} if r else {"found": False, "symbol": symbol.upper()}


# ---------------------------------------------------------------------------
# Programmatic tool access (MCP / CLI foundation). A thin, authenticated,
# Pro-gated wrapper over the copilot run_tool dispatch — the substrate the MCP
# server + CLI build on (so neither re-implements tool logic). Flag-gated.
# Exposing tools requires the caller's OWN Pro auth, so it's a Pro entitlement,
# not free commoditization. Per-user API keys + the MCP server shim are the
# next step (see ROADMAP — gated on the Developer-tier pricing decision).
# ---------------------------------------------------------------------------
TOOLS_API_ENABLED = os.getenv("TOOLS_API_ENABLED", "1").lower() in ("1", "true", "yes")


class ToolExecuteRequest(BaseModel):
    tool: str = Field(..., min_length=1, max_length=64)
    params: dict = Field(default_factory=dict)


@router.get("/tools/list", dependencies=[Depends(rate_limit("60/minute"))])
def list_executable_tools(caller: dict = Depends(require_tools_access)):
    """List the copilot tools callable via POST /engines/tools/execute (Pro)."""
    if not TOOLS_API_ENABLED:
        raise HTTPException(status_code=503, detail="Tools API disabled")
    from ..engines.copilot_tools import get_anthropic_tool_definitions
    return {
        "ok": True,
        "tier": "pro" if caller.get("is_pro") else "dev",
        "tools": [
            {"name": d.get("name"), "description": d.get("description"),
             "input_schema": d.get("input_schema")}
            for d in get_anthropic_tool_definitions()
        ],
    }


@router.post("/tools/execute", dependencies=[Depends(rate_limit("30/minute"))])
def execute_tool(req: ToolExecuteRequest, caller: dict = Depends(require_tools_access)):
    """Execute a copilot tool by name (Pro). The MCP/CLI substrate — reuses the
    same run_tool dispatch as the in-app advisor, so behavior is identical.

    Metered + instrumented: a metered dev tier gets a daily call cap, and every
    call is rolled up per (user, day, tool) so external adoption is measurable.
    Both are no-ops until their env flags are on."""
    if not TOOLS_API_ENABLED:
        raise HTTPException(status_code=503, detail="Tools API disabled")
    from ..engines.copilot_tools import run_tool, TOOLS
    from ..engines import tool_api_usage

    user_id = caller["user_id"]
    name = (req.tool or "").strip()
    if name not in {t["name"] for t in TOOLS}:
        raise HTTPException(status_code=404, detail=f"Unknown tool: {name}")

    quota = tool_api_usage.check_quota(user_id, is_pro=bool(caller.get("is_pro")))
    if not quota["allowed"]:
        raise HTTPException(status_code=429, detail={
            "detail": "daily_tool_quota_exceeded", "tier": quota["tier"],
            "limit": quota["limit"], "used": quota["count"],
        })

    started = time.monotonic()
    ok = True
    try:
        result = run_tool(name, req.params or {}, user_id=user_id)
        ok = not (isinstance(result, dict) and result.get("error"))
        return result
    except Exception:
        ok = False
        raise
    finally:
        tool_api_usage.record_call(
            user_id, name, ok=ok,
            duration_ms=int((time.monotonic() - started) * 1000),
            auth_mode=str(caller.get("auth_mode") or "unknown"),
        )


@router.get("/reasoning-artifact/{symbol}", dependencies=[Depends(rate_limit("60/minute"))])
def get_reasoning_artifact(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    """The canonical per-symbol reasoning artifact (S2 contract).

    ONE shape for every surface — prosumer feed, tools/MCP, advisor reports —
    so a field means the same thing everywhere. Below Pro the response is the
    SAME shape with deep fields removed and `truncated: true`; it is never a
    differently-named payload."""
    from ..engines.reasoning_artifact import build

    full = True
    if settings.PLAN_GATING_ENABLED:
        try:
            from ..engines.billing import is_plan_at_least
            full = bool(is_plan_at_least(user_id, "pro"))
        except Exception:
            full = False
    artifact = build(symbol, region=region, full=full)
    if artifact is None:
        raise HTTPException(status_code=404, detail=f"No current verdict for {symbol.upper()}")
    return artifact


@router.get("/tools/usage", dependencies=[Depends(rate_limit("30/minute"))])
def tool_api_usage_route(days: int = 30, caller: dict = Depends(require_tools_access)):
    """This caller's own programmatic tool usage — the developer-facing meter."""
    from ..engines import tool_api_usage
    summary = tool_api_usage.usage_summary(caller["user_id"], days=days)
    quota = tool_api_usage.check_quota(caller["user_id"], is_pro=bool(caller.get("is_pro")))
    return {**summary, "quota": quota}


@router.get("/options-flow-sentiment/{symbol}")
def get_options_flow_sentiment(symbol: str, region: str = "us"):
    """Graded options-flow sentiment for a symbol (bullish↔bearish positioning)."""
    from ..engines.options_flow_sentiment import fetch_options_flow_sentiment_signal
    result = fetch_options_flow_sentiment_signal(symbol.upper(), region=region)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No options-flow sentiment for {symbol}")
    return result


# ── IPO Research ────────────────────────────────────────────────────────────


@router.get("/ipo/calendar")
def ipo_calendar_list(
    days_ahead: int = 90,
    days_back: int = 90,
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    """IPO calendar — upcoming + recently priced. Visible to all users."""
    from ..engines.ipo_calendar_engine import get_upcoming_ipos, get_recent_ipos
    upcoming = get_upcoming_ipos(days_ahead=days_ahead, region=region)
    recent = get_recent_ipos(days_back=days_back, region=region)
    return {
        "ok": True,
        "upcoming": upcoming,
        "recent": recent,
        "total": len(upcoming) + len(recent),
    }


@router.get("/ipo/research/{symbol}")
def ipo_research_detail(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """Full IPO research card — Pro only."""
    from ..engines.ipo_analyst import get_latest_ipo_research
    result = get_latest_ipo_research(symbol.upper(), region=region)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No IPO research for {symbol}")
    return result


@router.get("/ipo/peers/{symbol}")
def ipo_peer_comps(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    """Peer IPO comparisons in the same sector."""
    from ..engines.ipo_calendar_engine import get_peer_ipo_comps
    peers = get_peer_ipo_comps(symbol.upper(), region=region)
    return {"ok": True, "symbol": symbol.upper(), "peers": peers}


@router.get("/ipo/info/{symbol}")
def ipo_info(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    """Single IPO calendar entry."""
    from ..engines.ipo_calendar_engine import get_ipo_info
    result = get_ipo_info(symbol.upper(), region=region)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No IPO entry for {symbol}")
    return result


@router.post("/ipo/analyze/{symbol}")
def trigger_ipo_analysis(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """Trigger on-demand IPO analysis — Pro only."""
    from ..engines.ipo_analyst import run_ipo_analyst
    result = run_ipo_analyst(symbol.upper(), region=region)
    return result


@router.get("/ipo/prospectus/{symbol}")
def ipo_prospectus_detail(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(require_plan("pro", v2_free=True)),
):
    """S-1 prospectus extracted data — Pro only."""
    from ..engines.ipo_prospectus_engine import get_latest_prospectus
    result = get_latest_prospectus(symbol.upper(), region=region)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No prospectus data for {symbol}")
    return result


@router.get("/ipo/s1-filings")
def ipo_s1_filings(
    region: str = "us",
):
    """S-1 filed IPOs discovered from SEC EDGAR — not yet on FMP calendar."""
    from ..engines.s1_scanner_engine import get_s1_filed_ipos
    return {"ok": True, "filings": get_s1_filed_ipos(region=region)}


@router.get("/ipo/watchlist")
def ipo_watchlist(
    region: str = "us",
):
    """Pre-IPO watchlist — curated rumored and pre-filing names."""
    from ..engines.ipo_watchlist_engine import get_active_watchlist
    return {"ok": True, "entries": get_active_watchlist(region=region)}


@router.post("/ipo/watchlist")
def ipo_watchlist_add(
    body: dict,
    user=Depends(get_authenticated_user_id),
):
    """Add or update a watchlist entry. Requires authentication."""
    from ..engines.ipo_watchlist_engine import add_watchlist_entry
    company_name = body.get("company_name", "").strip()
    if not company_name:
        raise HTTPException(status_code=400, detail="company_name required")
    result = add_watchlist_entry(
        company_name=company_name,
        region=body.get("region", "us"),
        symbol=body.get("symbol"),
        sector=body.get("sector"),
        stage=body.get("stage", "rumored"),
        last_private_valuation=body.get("last_private_valuation"),
        estimated_timeline=body.get("estimated_timeline"),
        source_url=body.get("source_url"),
        notes=body.get("notes"),
        added_by=user or "admin",
    )
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error", "unknown"))
    return result


@router.post("/ipo/watchlist/seed")
def ipo_watchlist_seed(
    user=Depends(get_authenticated_user_id),
):
    """Seed the watchlist with well-known pre-IPO names. Idempotent."""
    from ..engines.ipo_watchlist_engine import seed_initial_watchlist
    return seed_initial_watchlist()


@router.post("/ipo/scan-s1")
def ipo_scan_s1(
    user=Depends(get_authenticated_user_id),
):
    """Manually trigger SEC EDGAR S-1 filing scan."""
    from ..engines.s1_scanner_engine import scan_s1_filings
    return scan_s1_filings(region="us")


# ---------------------------------------------------------------------------
# Examined conviction (ACC Phase 0) — the user-authored "confident hold,
# because ->" artifact + the per-user ACC read. Authed, NOT Pro-gated (it is
# the user's own data — the write-path that fills the north-star numerator).
# ---------------------------------------------------------------------------

@router.get("/entitlements")
def get_entitlements(request: Request):
    """What this caller may do, in one call.

    Deliberately readable without an account: an anonymous visitor gets the
    honest answer that the lab is open and what an account would add. The
    frontend needs that to describe the limit before someone hits it, rather
    than after.
    """
    from app.engines.entitlements import summary
    user_id = None
    try:
        from app.core.user_scope import get_authenticated_user_id
        user_id = get_authenticated_user_id(
            request,
            request.headers.get("X-User-Id"),
            request.headers.get("Authorization"),
        )
    except Exception:
        user_id = None  # anonymous is a valid answer here, not a failure
    return summary(user_id)



def _measured_provenance(symbol: str, declared) -> str:
    """What this decision actually is, from the price series.

    Falls back to whatever the caller said only when the move cannot be
    measured at all — an unknown price history is not evidence that nothing
    happened, and refusing to guess is better than asserting calm.
    """
    try:
        from ..engines.transition.trigger import provenance_for, recent_move
        if recent_move(symbol) is None:
            return str(declared or "pull")
        return provenance_for(symbol)
    except Exception:
        return str(declared or "pull")


@router.post("/thesis/examined-conviction")
def record_examined_conviction_route(
    body: dict = Body(...),
    user_id: str = Depends(get_authenticated_user_id),   # authed, NOT Pro-gated (user's own data)
):
    """Record a user-authored conviction artifact (the 'confident hold, because ->' act)."""
    from app.engines.examined_conviction import record_examined_conviction
    sym = (body.get("symbol") or "").strip()
    if not sym:
        raise HTTPException(status_code=400, detail="symbol required")

    # No cap during beta — `can_author_conviction` always allows. Kept as a
    # call rather than deleted so the seam exists in one place if a limit is
    # ever wanted, and so nothing has to be re-derived to add one.
    from app.engines.entitlements import can_author_conviction
    verdict = can_author_conviction(user_id, sym)
    if not verdict.get("allowed"):
        raise HTTPException(status_code=403, detail=verdict)

    res = record_examined_conviction(
        user_id, sym,
        stance_action=body.get("stance_action"),
        reason=body.get("reason"),
        # What was on screen when they wrote it, so the payback block has a
        # THEN to compare the now against.
        context=body.get("context"),
        # driver-model plan, Phase 4: the user's column and the watched driver
        user_driver_values=body.get("user_driver_values") if isinstance(body.get("user_driver_values"), dict) else None,
        repriced_value=body.get("repriced_value"),
        revisit_driver_id=body.get("revisit_driver_id"),
        # What the Price Needs: the revisit measured against the bar on the
        # day of the print rather than a number that will have moved.
        revisit_relative_to_bar=bool(body.get("revisit_relative_to_bar")),
        stance=body.get("stance"),
        conviction=body.get("conviction"),
        revisit_condition=body.get("revisit_condition"),
        revisit_by=body.get("revisit_by"),
        # Provenance is MEASURED, not accepted from the client.
        #
        # The gate that makes a price-driven decision count only as a reasoned
        # hold reads this field, and so does the eval's ceiling brake. Both had
        # never fired, because nothing ever wrote 'price' — every conviction on
        # file carries the default. Letting the caller declare its own
        # provenance would restore that: a client deciding whether its own
        # decision counts will decide the flattering way.
        trigger_provenance=_measured_provenance(sym, body.get("trigger_provenance")),
        source_artifact=body.get("source_artifact", "stance"),
        grounded_signals=body.get("grounded_signals", 0),
        region=body.get("region", "us"),
        # XE UX Phase C3 — structured (machine-resolvable) revisit fields. When
        # supplied (the frontend pre-fills them from the engine's bear trigger via
        # suggest_revisit_from_scenarios), the conviction ADOPTS the falsifier so a
        # matching scenario trigger firing resolves it (condition_fired). All
        # OPTIONAL — a bare stance capture omits them and behaves exactly as before.
        revisit_metric=(f"driver:{body.get('revisit_driver_id')}" if body.get("revisit_driver_id") else body.get("revisit_metric")),
        revisit_comparator=body.get("revisit_comparator"),
        revisit_threshold=body.get("revisit_threshold"),
        revisit_unit=body.get("revisit_unit"),
        revisit_source_run_ts=body.get("revisit_source_run_ts"),
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "failed"))
    return res


@router.get("/thesis/suggested-revisit/{symbol}")
def suggested_revisit_route(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(get_authenticated_user_id),   # authed, NOT Pro-gated
):
    """XE UX Phase C3 — the engine's BEAR scenario trigger as a ready-to-adopt,
    machine-resolvable revisit condition, so the capture UI can pre-fill 'watch
    for X'. Returns {ok, suggestion:{metric,comparator,threshold,unit,deadline,
    prose,kind:'falsifier',source_run_ts}} or {ok:True, suggestion:None} when the
    engine hasn't published scenario triggers for this name (e.g. legacy row /
    burn-in throttle). Read-only; never 404s (absence is a valid state)."""
    import logging
    from app.db import get_engine
    from app.engines.expectations.examined_conviction_bridge import suggest_revisit_from_scenarios
    try:
        with get_engine().connect() as conn:
            sug = suggest_revisit_from_scenarios(conn, symbol.upper(), region=region)
        return {"ok": True, "symbol": symbol.upper(), "suggestion": sug}
    except Exception as e:
        logging.getLogger(__name__).warning("suggested_revisit_route(%s) failed: %s", symbol, e)
        return {"ok": True, "symbol": symbol.upper(), "suggestion": None}


@router.get("/thesis/examined-conviction/{symbol}")
def list_examined_convictions_route(
    symbol: str,
    region: str = "us",
    limit: int = 20,
    user_id: str = Depends(get_authenticated_user_id),   # authed, NOT Pro-gated (user's own data)
):
    """The user's authored convictions for one symbol, newest first ('your calls')."""
    from app.engines.examined_conviction import list_examined_convictions
    return list_examined_convictions(user_id, symbol.upper(), region=region, limit=limit)


# ---------------------------------------------------------------------------
# Macro Research Desk — Track A3: per-symbol "macro fit" regime read.
#
# A one-line, RESEARCH-FRAMED read of how the current regime sits against a
# given stock (regime + sector-in-regime 0c outcome + 0d house view). The
# user-facing, informational sibling of A1's scenario tilt. Non-user-specific
# (regime + sector level), so it's auth-OPTIONAL — no user dependency. Returns
# 404 when there's no sector / no substrate so the frontend renders nothing.
# ---------------------------------------------------------------------------

@router.get("/macro-fit/{symbol}")
def get_macro_fit_route(
    symbol: str,
    region: str = "us",
):
    """How the current macro regime fits this stock — a research-framed one-liner.

    Deterministic (no LLM), non-user-specific. 404 when there's no resolvable
    sector or no macro substrate yet (frontend then renders nothing).
    """
    from app.engines.macro_fit import compute_macro_fit
    result = compute_macro_fit(symbol.upper(), region=region)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No macro fit for {symbol}")
    return result


# ---------------------------------------------------------------------------
# Macro Research Desk — Track B: the top-down "deploy new capital" flow.
#
# (1) The house Macro View — the desk's HOUSE macro thesis + variant view. ONE
#     shared view per region (region-level, NOT per-user), so it's
#     auth-OPTIONAL. 404 when no view has been persisted yet.
# (2) Allocation-conviction capture — the user commits a top-down allocation
#     (deploy new capital across N names) as ONE authoring act -> N
#     examined_conviction rows sharing a batch_id, each counting toward ACC.
#     Writes the user's own data, so auth is REQUIRED (mirrors the
#     examined-conviction route's dependency exactly).
# ---------------------------------------------------------------------------

@router.get("/macro-view")
def get_macro_view_route(
    region: str = "us",
):
    """The desk's HOUSE macro view (headline / thesis / variant view / favored
    exposures / confidence / catalysts / risks / positioning). Non-user-specific
    (one shared view per region), so auth-optional. 404 when none persisted."""
    from app.engines.macro_view import get_macro_view
    view = get_macro_view(region)
    if view is None:
        raise HTTPException(status_code=404, detail=f"No macro view for {region}")

    # Read-time enrichment: surface the desk's froth/bubble score + the
    # regime-conditional tail/crash-risk read alongside the view, so the Deploy
    # Macro View read can render them as dedicated legible elements (one fetch
    # for the consumer). Both blocks are best-effort — a missing engine just
    # comes back null and never breaks the view. The existing view fields are
    # left untouched.
    import logging as _logging
    _log = _logging.getLogger(__name__)

    try:
        from app.engines.macro_froth import get_froth_score
        view["froth"] = get_froth_score(region)
    except Exception as e:
        _log.debug("macro-view: froth enrichment failed: %s", e)
        view["froth"] = None

    try:
        from app.engines.macro_tail_risk import get_tail_risk
        regime = view.get("regime")
        current = get_tail_risk(regime, region=region) if regime else None
        all_history = get_tail_risk("all_history", region=region)
        view["tail_risk"] = {
            "regime": regime,
            "current": current,
            "all_history": all_history,
        }
    except Exception as e:
        _log.debug("macro-view: tail_risk enrichment failed: %s", e)
        view["tail_risk"] = None

    return view


@router.get("/market/read")
def get_market_read_route(region: str = "us"):
    """The Top-Down Orchestrator's persisted market read (regime → favored/avoided
    sectors → name shortlist + thesis + variant + bear case). Region-level
    (not user-specific), so auth-optional. {ok:false, reason:'no_read_yet'} when
    the agent hasn't produced one (weekly job / on-demand trigger populates it)."""
    from app.engines.top_down_orchestrator import fetch_latest_market_read
    read = fetch_latest_market_read(region)
    if read is None:
        return {"ok": False, "reason": "no_read_yet"}
    return {"ok": True, "read": read}


class DeployVerifyReq(BaseModel):
    plan: dict  # a run_research_plan result (must carry an `allocation`)
    allocation_batch_id: str | None = None


@router.post("/deploy/verify")
def post_deploy_verify_route(
    req: DeployVerifyReq,
    user_id: str = Depends(require_plan("pro")),
):
    """B3 — adversarially pressure-test a proposed allocation BEFORE the user
    captures conviction. Runs the Deploy Verification agent synchronously on the
    plan the Deploy screen is showing (≈10-30s) and returns a PROCEED/ADJUST/
    RECONSIDER verdict + plan risks. Pro-gated. {ok:false, reason} when the
    feature is off or the plan has no allocation."""
    from app.engines.deploy_verification import run_deploy_verification
    res = run_deploy_verification(user_id, req.plan or {}, allocation_batch_id=req.allocation_batch_id)
    if not res.get("ok"):
        return {"ok": False, "reason": res.get("reason") or res.get("error") or "unavailable"}
    return {"ok": True, "verdict": res.get("verdict")}


@router.post("/deploy/verify-stream")
async def post_deploy_verify_stream(
    req: DeployVerifyReq,
    user_id: str = Depends(require_plan("pro")),
):
    """A1 bridge — the streaming sibling of /deploy/verify. Runs the Deploy
    Verification agent in a worker thread and streams its agent_run_progress
    stages live (so the user watches "applying the plan → stress-testing →
    challenging it → writing the verdict" instead of a spinner), then emits the
    verdict. SSE events: {type:run_id} · {type:stage,...} · {type:verdict|error} ·
    {type:done}."""
    import asyncio as _asyncio
    import json as _json
    import uuid as _uuid
    from starlette.responses import StreamingResponse
    from app.engines.deploy_verification import run_deploy_verification, DEPLOY_VERIFY_AGENT_ENABLED
    from app.engines.agent_progress import get_progress

    run_id = f"dpv-{_uuid.uuid4().hex[:12]}"
    plan = req.plan or {}
    batch = req.allocation_batch_id

    def _sse(obj: dict) -> str:
        return f"data: {_json.dumps(obj)}\n\n"

    async def _gen():
        if not DEPLOY_VERIFY_AGENT_ENABLED:
            yield _sse({"type": "error", "reason": "feature_disabled"})
            yield _sse({"type": "done"})
            return
        yield _sse({"type": "run_id", "id": run_id})
        loop = _asyncio.get_event_loop()
        fut = loop.run_in_executor(
            None,
            lambda: run_deploy_verification(user_id, plan, allocation_batch_id=batch, run_id=run_id),
        )
        last_idx = -1
        # Poll the shared agent_run_progress table while the thread works.
        # State is in Postgres, so this is robust across machines.
        for _ in range(180):  # bound the stage-polling phase
            if fut.done():
                break
            await _asyncio.sleep(1.0)
            try:
                prog = get_progress(run_id)
            except Exception:
                prog = None
            if not prog:
                continue
            idx = prog.get("current_stage_index")
            if idx is not None and idx != last_idx:
                last_idx = idx
                label = None
                for s in (prog.get("stages") or []):
                    if s.get("index") == idx:
                        label = s.get("label")
                        break
                yield _sse({"type": "stage", "index": idx, "label": label,
                            "name": prog.get("current_stage_name"),
                            "total": prog.get("total_stages")})
        try:
            # Real ceiling: end the SSE with a timeout if the worker overruns the
            # poll phase (the thread can't be cancelled, but its work is harmless).
            res = await _asyncio.wait_for(fut, timeout=20)
        except _asyncio.TimeoutError:
            yield _sse({"type": "error", "reason": "timeout"})
            yield _sse({"type": "done"})
            return
        except Exception as e:
            yield _sse({"type": "error", "reason": str(e)})
            yield _sse({"type": "done"})
            return
        if res.get("ok"):
            yield _sse({"type": "verdict", "verdict": res.get("verdict")})
        else:
            yield _sse({"type": "error", "reason": res.get("reason") or res.get("error") or "unavailable"})
        yield _sse({"type": "done"})

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/forward-demand/{symbol}")
def get_forward_demand_route(symbol: str):
    """The symbol's industry forward-demand read: the headline demand DECOMPOSED
    into named end-markets (`industry_demand_supply.demand_composition`), plus the
    demand/supply balance, pricing power, margin direction, the live real-economy
    drivers, and the variant-vs-consensus claim — all derived from real economic
    activity, NOT sell-side consensus (real-economy depth program Phase 6).
    Resolves the symbol's industry (company_profiles → analyst_research) then
    reads Dawo's `industry_outlook` + `real_economy_map`. Industry-level (not
    user-specific), so auth-optional. 404 when the symbol has no mapped industry
    or no forward-demand data persisted for it yet."""
    from app.engines.analyst_tools import _handle_get_forward_demand
    from app.db import get_engine
    with get_engine().connect() as conn:
        res = _handle_get_forward_demand({}, symbol=symbol.upper(), conn=conn)
    if not res or not res.get("industry"):
        raise HTTPException(status_code=404, detail=f"No forward-demand data for {symbol}")
    return res


@router.get("/macro-regime-outcomes")
def get_macro_regime_outcomes_route(
    regime: str,
    dimension: str = "sector",
    region: str = "us",
):
    """Regime-conditional forward outcomes (the base-rate layer): for the given
    regime, what did each bucket (sector / region / factor) historically return
    over the next N months, with realized vol + sample_n. Region-level (NOT
    per-user), so auth-optional. 404 when no outcomes are persisted for that
    (regime, dimension, region)."""
    from app.engines.macro_regime_outcomes import get_regime_outcomes
    outcomes = get_regime_outcomes(regime, dimension, region)
    if not outcomes:
        raise HTTPException(
            status_code=404,
            detail=f"No regime outcomes for {regime}/{dimension}/{region}",
        )
    return {
        "regime": regime,
        "region": region.lower(),
        "dimension": dimension,
        "outcomes": outcomes,
    }


@router.post("/examined-conviction/allocation")
def record_allocation_conviction_route(
    body: dict = Body(...),
    user_id: str = Depends(get_authenticated_user_id),   # authed, NOT Pro-gated (user's own data)
):
    """Capture a top-down allocation (deploy new capital across N names) as one
    authoring act -> N examined_conviction rows sharing a batch_id. The
    "because ->" reason is required (the wedge)."""
    from app.engines.examined_conviction import record_allocation_conviction
    items = body.get("items")
    if not items:
        raise HTTPException(status_code=400, detail="items required")
    reason = (body.get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="reason required")
    res = record_allocation_conviction(
        user_id, items, reason,
        region=body.get("region", "us"),
        conviction=body.get("conviction"),
        revisit_condition=body.get("revisit_condition"),
        revisit_by=body.get("revisit_by"),
        amount_usd=body.get("amount_usd"),
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "failed"))
    return res


# ── Themes: comprehension discovery surface (research-not-advice) ───────────
# Maps durable secular themes -> value chain -> exposed + NON-OBVIOUS second-order
# "picks & shovels" names, sized, with the crowded/priced-in DOWN-rank + falsifiers,
# behind a mandatory verification gate (symbol-resolution + mechanism fact-check).
# The surface presents a LIST TO EXAMINE, never a recommendation. Baskets, not single
# names. See docs/forecasting/multibagger-llm-analyst-and-theme-pod.md.

@router.get("/themes")
def get_themes(user_id: str = Depends(get_request_user_id)):
    """Curated catalog of durable themes + per-theme freshness. Research, not advice."""
    from app.engines.theme_engine import list_themes
    return list_themes()


def _theme_is_pro(user_id: str) -> bool:
    if not settings.PLAN_GATING_ENABLED:
        return True
    try:
        from app.engines.billing import is_plan_at_least
        return is_plan_at_least(user_id, "pro")
    except Exception:
        return False


@router.get("/themes/{slug}")
def get_theme_detail(slug: str, user_id: str = Depends(get_request_user_id)):
    """Full verified analysis for one CATALOG theme (value-chain map + exposed +
    second-order + crowded down-rank + mechanism + falsifiers).

    Catalog-only (bounds LLM cost — cheap Haiku, cached by month). Serves the persisted
    analysis; generates once on a cache miss. Show-don't-hide: Starter gets pure-play +
    a preview of the second-order names with `gated: true`; Pro gets the full basket.
    """
    from app.engines.theme_engine import curated_themes, run_theme_analysis, _slug

    match = next(((t, d) for (t, d) in curated_themes() if _slug(t) == slug), None)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Unknown theme '{slug}'")
    theme, desc = match
    result = run_theme_analysis(theme, desc)
    if not result.get("ok"):
        raise HTTPException(status_code=503, detail=result.get("error") or "theme analysis unavailable")

    result["slug"] = slug
    result["description"] = desc
    result["disclaimer"] = (
        "Research, not advice. Companies to EXAMINE — not recommendations to buy. Crowded/priced-in "
        "names are down-ranked; exposure %s are estimates; verify before acting. A human forms the conviction."
    )

    is_pro = _theme_is_pro(user_id)
    if not is_pro:
        # Show-don't-hide: surface pure-plays + a 2-name preview of the non-obvious
        # second-order picks (the Pro value-add), flagged gated for the upgrade CTA.
        full_second = [x for x in (result.get("second_order") or []) if x.get("surfaced")]
        result["second_order_total"] = len(full_second)
        result["second_order"] = full_second[:2]
        result["gated"] = True
        result["upgrade_feature"] = "theme_second_order"
    else:
        result["gated"] = False
    return result


# ---------------------------------------------------------------------------
#  Per-method valuation (no blended headline)
# ---------------------------------------------------------------------------

@router.get("/research/valuation-methods/{symbol}")
async def get_valuation_by_method(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    """Each valuation method's own number, assumptions, horizon and track record.

    Deliberately returns no blended headline. A weighted average of these
    measured roughly three times the error of its own components
    (methodology_accuracy: blend MAPE 1.260 vs 0.464-0.544), and it hid the
    spread between methods, which is the part a reader cannot get elsewhere.
    The street's price target is in `comparison`, beside our work rather than
    summed into it.

    Falls back to rebuilding from the stored checklist when a row predates the
    matrix, so older verdicts still answer.
    """
    import json as _json
    from ..engines.valuation_matrix import build_valuation_matrix

    sym = symbol.upper()
    eng = get_engine()
    with eng.connect() as conn:
        row = conn.execute(text("""
            SELECT checklist_json, price_snapshot, run_ts, model_version
            FROM analyst_research
            WHERE symbol = :s AND region = :r
            ORDER BY run_ts DESC
            LIMIT 1
        """), {"s": sym, "r": region}).fetchone()

        if row is None:
            raise HTTPException(status_code=404, detail=f"No research for {sym}")

        checklist = row[0] if isinstance(row[0], dict) else _json.loads(row[0] or "{}")
        snap = row[1] if isinstance(row[1], dict) else _json.loads(row[1] or "{}")
        spot = snap.get("price")

        matrix = checklist.get("valuation_by_method")
        if not matrix:
            matrix = build_valuation_matrix(checklist, spot, conn=conn)

    if not matrix:
        raise HTTPException(
            status_code=404,
            detail=f"No per-method valuation available for {sym}",
        )
    matrix["symbol"] = sym
    matrix["as_of"] = str(row[2])
    matrix["model_version"] = row[3]

    # Cases from the same L2 call the new endpoint serves. Computing them here
    # separately is how the old surface and the new one drift into publishing
    # two different bull cases for one company.
    try:
        from ..engines.valuation_layer import price_symbol
        l2 = price_symbol(sym, region=region)
        if l2.get("ok"):
            matrix["cases"] = l2.get("cases")
            matrix["cases_unavailable_reason"] = l2.get("cases_unavailable_reason")
            matrix["anchor"] = l2.get("anchor")
    except Exception as e:
        log.warning("valuation-methods(%s): case attach failed: %s", sym, e)
    return matrix


@router.get("/occasions")
async def get_occasions(
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    """The two or three things on this user's money that changed.

    BOTH altitudes, one ranked and capped list: policy-band drift on the shape
    of the book alongside earnings and price moves on individual holdings.
    Two engines were answering this question separately, unaware of each other.

    The response carries `checked`. An all-clear that examined nothing is not
    an all-clear, and without the audit the quietest possible answer and the
    most broken one are the same string.
    """
    from ..engines.triage import surface

    with get_engine().connect() as conn:
        out = surface(conn, user_id, region=region)
    return {
        "ok": out.get("ok", False),
        # `occasions` is kept as the key so existing readers do not break; the
        # cards now carry an `altitude`.
        "occasions": out.get("cards") or [],
        "cap": out.get("cap"),
        "checked": out.get("checked") or [],
        "all_clear": out.get("all_clear", False),
        "nothing_examined": out.get("nothing_examined", True),
        "held_over": out.get("held_over", 0),
        "nothing_needs_you": bool(out.get("all_clear")),
    }


@router.get("/occasions/{card_id}/contributors")
async def get_occasion_contributors(
    card_id: str,
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    """The holdings behind a portfolio-altitude card.

    "78% of your money is one sector" is true and unactionable on its own; the
    names carrying it are what a person can decide about. Contribution is share
    of the breached exposure rather than of the whole portfolio, because within
    a sector breach the question is which names carry the sector.
    """
    from ..engines.triage import contributors

    with get_engine().connect() as conn:
        out = contributors(conn, user_id, card_id, region=region)
    if not out.get("ok"):
        raise HTTPException(status_code=404,
                            detail=out.get("reason") or "no_contributors")
    return out


@router.post("/occasions/{occasion_id}/opened")
async def post_occasion_opened(
    occasion_id: int,
    user_id: str = Depends(get_request_user_id),
):
    """Records the FIRST open only. Opening is not resolving, and it is not
    consultation either — it is the numerator of return-on-trigger and nothing
    more."""
    from ..engines.occasions import mark_opened

    with get_engine().connect() as conn:
        ok = mark_opened(conn, occasion_id, user_id)
        conn.commit()
    return {"ok": ok}


@router.post("/occasions/{occasion_id}/resolve")
async def post_occasion_resolve(
    occasion_id: int,
    how: str,
    user_id: str = Depends(get_request_user_id),
):
    """Close an occasion. `how` carries the evidence: unchanged | recorded |
    asked | adjusted | traded | exported."""
    from ..engines.occasions import resolve, mark_opened

    # Portfolio-altitude cards are computed per request from policy drift and
    # have no row to resolve — they clear when the drift clears. Accepting the
    # call and doing nothing would silently drop the signal, so it is refused
    # with a reason a surface can read.
    if occasion_id <= 0:
        raise HTTPException(status_code=409,
                            detail="policy_card_resolves_when_the_drift_does")
    if how not in ("unchanged", "recorded", "asked", "adjusted", "traded", "exported"):
        raise HTTPException(status_code=400, detail=f"unknown resolution: {how}")
    with get_engine().connect() as conn:
        # Resolving implies having opened it. Without this a one-tap dismissal
        # from the card would resolve an occasion that never counts as
        # consulted, because consultation requires both.
        mark_opened(conn, occasion_id, user_id)
        ok = resolve(conn, occasion_id, user_id, how)
        conn.commit()
    return {"ok": ok}


@router.get("/metrics/consulted-decisions")
async def get_consulted_decisions(
    user_id: str = Depends(get_request_user_id),
):
    """The north star, with the diagnostics that say why it moved."""
    from ..engines.consulted_decisions import compute, diagnostics

    with get_engine().connect() as conn:
        score = compute(conn, user_id)
        diag = diagnostics(conn, user_id)
    return {**score, "diagnostics": diag}


@router.get("/research/valuation/{symbol}")
async def get_valuation(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    """L2 — every price on the page, from one call.

    Methods at their own assumptions, the three cases composed from named
    drivers, the street beside them, and the spread between them. A surface
    should never need a second request to draw the valuation section, and
    should never have to decide for itself which of three producers to believe.

    The cases are anchored on the DETERMINISTIC DCF — history plus a computed
    WACC — and both that baseline and the driver spans are re-measured on this
    request, so the percentages are applied at the operating point they were
    measured at. `anchor` states how far that sits from the DCF the methods
    table publishes, and why they differ.

    When cases cannot be produced the reason is specific: the run zeroed the
    DCF, the symbol has no history to build one from, or no drivers were named.
    """
    from ..engines.valuation_layer import price_symbol

    out = price_symbol(symbol, region=region)
    if not out.get("ok"):
        raise HTTPException(
            status_code=404,
            detail=f"No valuation for {symbol.upper()}: {out.get('reason')}")
    return out


class RepriceAssumptions(BaseModel):
    """What a handle may move: growth, margin, cost of capital. Nothing else,
    because these are the inputs the tornado measures against."""
    base_growth: float | None = None
    margin_y5: float | None = None
    wacc: float | None = None


@router.post("/research/valuation/{symbol}/reprice")
async def post_valuation_reprice(
    symbol: str,
    body: RepriceAssumptions,
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    """The cases, re-anchored on the user's own assumptions.

    The one place in the product where a number does not originate with us —
    and the contract still holds: the user supplies the ASSUMPTION, the engine
    supplies every price that follows. The measured spans stay ours, because a
    handle that moved them would let a user author a magnitude by the back door.

    Returns both anchors, always. A surface must be able to show "ours" beside
    "yours" and never silently replace one with the other.
    """
    from ..engines.valuation_layer import reprice_with

    out = reprice_with(symbol, body.model_dump(exclude_none=True), region=region)
    if not out.get("ok"):
        raise HTTPException(status_code=422,
                            detail=out.get("reason") or "reprice_failed")
    return out


@router.get("/conviction/{symbol}/payback")
async def get_conviction_payback(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    """What you said about this name, and what has changed since.

    The answer to "what do I do with this journal". It returns the prior call,
    how far the required path has moved since it was written, and which of the
    user's OWN stated reasons is now on the adverse side.

    It does not say whether they were right. That needs an outcome, and
    asserting it early is how a record stops being trusted.
    """
    from ..engines.conviction_payback import build

    with get_engine().connect() as conn:
        out = build(conn, user_id, symbol, region=region)
    if not out.get("ok"):
        raise HTTPException(status_code=404, detail=out.get("reason") or "no_payback")
    return out


@router.get("/research/case/{symbol}")
async def get_symbol_case(
    symbol: str,
    region: str = "us",
    user_id: str = Depends(get_request_user_id),
):
    """L4 — the story, the three mechanisms, the street contrast, the drivers.

    READ ONLY. `allow_generate` is not exposed and defaults False, so no page
    load can trigger a paid call: a card with no case yet returns an honest
    absence and the batch script fills it. The case is keyed by `card_id`, so
    it expires exactly when the price, the kernel or the cohort moves.

    Every field here is prose the model wrote under the digit guard; not one
    number on the page comes from this endpoint.
    """
    from ..engines.expectations.case_layer import case_for_symbol

    out = case_for_symbol(symbol, region=region)
    if not out.get("ok"):
        raise HTTPException(
            status_code=404,
            detail=f"No case for {symbol.upper()}: {out.get('reason')}")
    # Questions worth tapping, from the drivers this case already named.
    from ..engines.expectations.case_layer import suggested_questions
    out["suggested_questions"] = suggested_questions(out)
    return out


@router.get("/expectations/{symbol}/disagreement")
async def get_expectations_disagreement(
    symbol: str,
    cagr: float,
    region: str = "us",
):
    """What the price becomes if the business does what the USER thinks.

    Architecture v1.3: the off-frontier number is the user's, not ours. With
    the 2.9 gate failed and Track A shipping alone the LLM may not emit a
    growth rate and the seat that would have displaced the prior did not earn
    its seat -- so there is no sanctioned source for an "our view" figure at
    all. Sourcing it from the Lead Analyst's authored scenarios is how the
    retired pipeline leaked back in: on AVGO that number fed a DCF the same run
    discarded as unreliable.

    So the gap is computed against a figure the user authored, and the price is
    published strictly as its arithmetic consequence -- same kernel, same WACC,
    only the disputed driver moved. Never a target.
    """
    sym = symbol.strip().upper()
    if not (-0.99 < cagr < 5.0):
        raise HTTPException(status_code=400, detail="cagr out of range")

    from app.engines.expectations.expectations_card import build_card
    from app.engines.expectations.resolve_expectations import (
        disagreement_price_for_cagr)

    with get_engine().connect() as conn:
        card = build_card(sym, region=region, conn=conn)
        if not card.get("ok") or not card.get("invertible"):
            raise HTTPException(status_code=404,
                                detail=f"No expectations read for {sym}")
        rng = ((card.get("frontier") or {}).get("cagr_range")) or []
        lo, hi = (rng + [None, None])[:2]

    inside = lo is not None and hi is not None and lo <= cagr <= hi
    gap_pp = None
    if not inside and lo is not None and hi is not None:
        gap_pp = round(((lo - cagr) if cagr < lo else (cagr - hi)) * 100.0, 2)

    out = {
        "symbol": sym, "region": region,
        "your_cagr": cagr,
        "frontier_cagr_lo": lo, "frontier_cagr_hi": hi,
        "position": "on_frontier" if inside else "off_frontier",
        "gap_pp": gap_pp,
        "direction": None if inside else ("below" if cagr < (lo or 0) else "above"),
    }
    # A price only where there is a disagreement to price. An on-frontier view
    # emits none BY CONSTRUCTION, and that absence is informative.
    if not inside:
        d = disagreement_price_for_cagr(sym, cagr, region=region)
        out["disagreement"] = d if d.get("ok") else None
    else:
        out["disagreement"] = None
    return out


@router.get("/expectations/{symbol}")
async def get_implied_expectations(
    symbol: str,
    region: str = "us",
):
    """What today's price requires of the business, and how unusual that is.

    This is the deterministic expectations read — the whole of it, with no
    model-authored number anywhere. The LLM judgement layer that would have
    picked a point inside the range failed its gate (see
    `gate29-result-layer-does-not-earn-its-seat-2026-08-29.md`), which is why
    this endpoint publishes the RANGE and the base-rate percentile rather than a
    view: the user forms the belief, we supply what has to be true for it.

    Returns an honest absence rather than a fallback number when the name is not
    FCF-invertible (banks, REITs, insurers are routed out by design) or has no
    frontier at the anchor.
    """
    from app.engines.expectations.expectations_card import build_card
    from app.engines.expectations.scenario_cluster import _path_falsifier
    from datetime import datetime, timezone

    sym = symbol.strip().upper()
    with get_engine().connect() as conn:
        card = build_card(sym, region=region, conn=conn)
        if not card.get("ok"):
            raise HTTPException(status_code=404,
                                detail=f"No expectations read for {sym}")
        if not card.get("invertible"):
            return {
                "symbol": sym, "region": region, "invertible": False,
                "reason": card.get("not_invertible_reason"),
                "use_instead": card.get("sector_methods"),
                "as_of": card.get("as_of"), "kernel_id": card.get("kernel_id"),
            }
        frag = _path_falsifier(conn, sym, region,
                               datetime.now(timezone.utc), "base")
        from app.engines.expectations.expectations_narrator import fetch_cached
        narration = fetch_cached(sym, card.get("card_id") or "", region, conn=conn)

        # Where the analyst's authored base case sits relative to the range the
        # price allows. This is the product: an off-frontier case is a stated
        # disagreement with the price, not an authoring error, and it is the
        # single most decision-relevant thing on this page.
        from app.engines.assumption_ledger import fetch_authored_position
        position = fetch_authored_position(sym, region, conn=conn)

        # Is what the price requires actually reachable -- scored on BOTH legs
        # against their own cohorts. Growth alone blurs the two cases that
        # matter: AVGO needs p95 growth on a p50 margin assumption, so the
        # stretch is entirely in one leg and saying which is the useful part.
        from app.engines.expectations.feasibility import (
            assess as _assess, own_history as _own_history)
        feasibility = _assess(card, conn=conn, cohort=card.get("cohort"))
        if not feasibility.get("ok"):
            feasibility = None

        # The SECOND reference frame. The cohort says how unusual the required
        # path is among comparable firms; this says how unusual it is for this
        # company. Measured across the See-it-live eight they disagree sharply —
        # NVDA needs 0.32x its own five-year pace at cohort p92, AAPL needs
        # 4.47x at p91 — so a page carrying only the percentile would present
        # those two as the same stock.
        _pp = card.get("prior_point") or {}
        own = _own_history(sym, conn, _pp.get("implied_5y_cagr"), _pp.get("mstar"))

        # A price re-enters ONLY as the arithmetic consequence of a stated
        # disagreement. An on-frontier case gets no number by construction --
        # it does not disagree with the price -- and that absence is meaningful,
        # so it is never backfilled with a fallback.
        disagreement = None
        if position and position.get("frontier_position") == "off_frontier":
            g = position.get("authored_growth_cagr")
            if g is not None:
                from app.engines.expectations.resolve_expectations import (
                    disagreement_price_for_cagr)
                d = disagreement_price_for_cagr(sym, g, region=region, conn=conn)
                disagreement = d if d.get("ok") else None

    pp = card.get("prior_point") or {}
    fr = card.get("frontier") or {}
    rng = fr.get("cagr_range") or []
    prior = card.get("prior") or {}
    g5 = prior.get("growth_5y") or {}

    return {
        "symbol": sym, "region": region, "invertible": True,
        "as_of": card.get("as_of"),
        "kernel_id": card.get("kernel_id"),
        "cohort_snapshot_id": card.get("cohort_snapshot_id"),
        "spot": card.get("spot"),
        # The headline: the required path, in business units.
        "required_path": (card.get("required_path") or [])[:5],
        # WHERE THE BUSINESS IS TODAY. Without it the requirement is a rate with
        # nothing to stand on: "22.1% for five years" is abstract, "$216bn has to
        # become $586bn" is a claim a reader can argue with. `margin_start` is
        # today's margin; year-1's path margin is already one step along.
        "revenue_now": (
            (path0.get("revenue") / (1.0 + path0["revenue_growth"]))
            if (path0 := ((card.get("required_path") or [{}])[0]))
            and path0.get("revenue") and path0.get("revenue_growth") is not None
            and path0["revenue_growth"] > -1.0
            else None
        ),
        "margin_now": pp.get("margin_start"),
        "implied_5y_cagr": pp.get("implied_5y_cagr"),
        # `prior_point` holds the solved driver vector: the terminal margin is
        # `mstar`. This field published None for every symbol since it was
        # added, because it read a key that has never existed on that dict.
        "terminal_margin": pp.get("mstar", pp.get("terminal_margin")),
        # How unusual it is against the cohort's REALISED forward outcomes.
        "growth_percentile": pp.get("growth_durability_pct"),
        "percentiles": pp.get("percentiles"),
        "cohort": {
            "key": card.get("cohort_key"),
            "n": g5.get("n"),
            "level": g5.get("cohort_level"),
            # Surfaced, not buried: a cohort that fell back to a coarser level
            # is a materially weaker reference class than the percentile alone
            # suggests, and MSFT's falls back to size-only at n=52.
            "low_confidence": g5.get("low_confidence"),
            "fell_back": g5.get("fell_back"),
        },
        # The substitution curve. The point is ONE member of this, chosen as the
        # least unusual against base rates — not identified by the price.
        "range": {
            "cagr_min": rng[0] if len(rng) == 2 else None,
            "cagr_max": rng[1] if len(rng) == 2 else None,
            "at_flat_margin_cagr": fr.get("at_flat_margin_cagr"),
            "is_slice_not_manifold": fr.get("is_slice_not_manifold"),
            "frozen": fr.get("frozen"),
        },
        # How much of a year-one shortfall the path absorbs before the remaining
        # years need more than the cohort has produced.
        "fragility": ({
            "headroom_pp": frag.get("headroom_pp"),
            "required_growth_y1": frag.get("required_growth_y1"),
            "cohort_growth_cap": frag.get("cohort_growth_cap"),
            "reading": frag.get("rationale"),
        } if frag else None),
        "segment_requirement": card.get("decomposition"),
        # None until the symbol is re-analysed after position recording landed.
        # A null here means "not recorded yet", NOT "on frontier" -- the caller
        # must not collapse the two.
        "position": position,
        "disagreement": disagreement,
        # None when no cohort prior resolves. An unscored leg is absent, never
        # passing -- the caller must not read a missing feasibility as "fine".
        "feasibility": feasibility,
        # None when the history is too thin to compare — absent, not assumed.
        "own_history": own,
        # Prose explaining the path, if one has already been generated for THIS
        # card. Never generated on the read path: it costs an LLM call, and a
        # page load is the wrong place to spend one. A background pass fills the
        # cache; until then the deterministic read stands alone, which it is
        # designed to do.
        "narration": narration,
    }


# ===========================================================================
# Driver model (driver-model plan, Phase 1, 2026-09-06): structures
# ===========================================================================
class DriverReviewReq(BaseModel):
    version: int
    action: str  # activate | reject


@router.get("/drivers/structures")
def driver_structures_list(status: str | None = "draft", limit: int = 100,
                           user_id: str = Depends(get_authenticated_user_id)):
    """Structures awaiting review (default), or any status."""
    from app.engines.drivers.store import list_structures
    from app.db import get_engine
    with get_engine().connect() as conn:
        rows = list_structures(conn, status=status or None, limit=max(1, min(int(limit), 500)))
    return {"ok": True, "items": [{k: v for k, v in r.items() if k != "id"} for r in rows]}


@router.get("/drivers/{symbol}/structure")
def driver_structure_get(symbol: str, region: str = "us",
                         user_id: str = Depends(get_authenticated_user_id)):
    """The structure that serves for a name: active > draft > fallback. Creates
    the fallback when the name has nothing, so this never 404s for a real symbol."""
    from app.engines.drivers.structure_author import ensure_structure
    row = ensure_structure(symbol.upper(), region)
    if not row:
        raise HTTPException(status_code=404, detail=f"No structure for {symbol}")
    return {"ok": True, **{k: v for k, v in row.items() if k != "id"}}


@router.post("/drivers/{symbol}/author", dependencies=[Depends(require_plan("pro"))])
def driver_structure_author(symbol: str, region: str = "us", force: bool = False,
                            user_id: str = Depends(get_authenticated_user_id)):
    """Seam A on demand (one model call). The result is a draft or a rejection
    with reasons; the fallback keeps serving either way."""
    from app.engines.drivers.structure_author import author_structure
    return author_structure(symbol.upper(), region, force=force)


@router.post("/drivers/{symbol}/review", dependencies=[Depends(require_plan("pro"))])
def driver_structure_review(symbol: str, req: DriverReviewReq, region: str = "us",
                            user_id: str = Depends(get_authenticated_user_id)):
    from app.engines.drivers.store import set_status
    from app.db import get_engine
    status = {"activate": "active", "reject": "rejected"}.get(req.action)
    if not status:
        raise HTTPException(status_code=400, detail="action must be activate or reject")
    with get_engine().connect() as conn:
        ok = set_status(conn, symbol.upper(), region, req.version, status, reviewed_by=user_id)
    if not ok:
        raise HTTPException(status_code=404, detail="no such structure version")
    return {"ok": True, "symbol": symbol.upper(), "version": req.version, "status": status}


@router.get("/drivers/{symbol}")
def driver_consultation(symbol: str, region: str = "us", persist: bool = True,
                        user_id: str = Depends(get_authenticated_user_id)):
    """The consultation read (driver-model plan, Phase 3): structure, the
    driver table with six sources, sensitivities, variant perception,
    coverage. Deterministic."""
    from app.engines.drivers.consultation import consult
    return consult(symbol.upper(), region, persist=persist, user_id=user_id)


class DriverRepriceReq(BaseModel):
    values: dict[str, float]


@router.post("/drivers/{symbol}/tag", dependencies=[Depends(require_plan("pro"))])
def driver_claims_tag(symbol: str, region: str = "us", model: str | None = None,
                      user_id: str = Depends(get_authenticated_user_id)):
    """Seam B on demand: tag every typed claim for the name against its driver
    vocabulary. Rules first, the cache second, one model call per claim for
    the rest. Returns the tags and the counts; the consultation read picks
    the cache up on its next call."""
    from app.engines.drivers.tagging import tag_claims
    r = tag_claims(symbol.upper(), region, model=model, run_model=True)
    return {k: v for k, v in r.items() if k != "tags"} | {"tags": r.get("tags") or {}}


@router.get("/drivers/{symbol}/claims")
def driver_claims(symbol: str, region: str = "us", user_id: str = Depends(get_authenticated_user_id)):
    """The typed claims for a name with the driver each one is tagged to
    (rules and cache only; nothing here calls a model)."""
    from app.engines.expectations.claim_typer import type_claims
    return type_claims(symbol.upper(), region, with_driver_tags=True)


@router.post("/drivers/{symbol}/case", dependencies=[Depends(require_plan("pro"))])
def driver_case_generate(symbol: str, region: str = "us", force: bool = False, model: str | None = None,
                         user_id: str = Depends(get_authenticated_user_id)):
    """Seam C v2 on demand: one Opus call over the driver table, guarded and
    cached by what the read says. The consultation read never spends; this does."""
    from app.engines.drivers.case import generate_for_symbol
    return generate_for_symbol(symbol.upper(), region, model=model, force=force)


class DriverTagOverrideReq(BaseModel):
    driver_id: str | None = None
    polarity: str = "unclear"
    claim_text: str | None = None


@router.post("/drivers/{symbol}/tag/{claim_id}", dependencies=[Depends(require_plan("pro"))])
def driver_tag_override(symbol: str, claim_id: str, req: DriverTagOverrideReq, region: str = "us",
                        user_id: str = Depends(get_authenticated_user_id)):
    """A person's tag for one claim, replacing the model's for the current structure version."""
    from app.db import get_engine
    from app.engines.drivers.tagging import override_tag
    with get_engine().connect() as conn:
        return override_tag(conn, symbol.upper(), region, claim_id, req.driver_id, req.polarity, user_id, req.claim_text)


@router.post("/drivers/{symbol}/collapse-unobserved", dependencies=[Depends(require_plan("pro"))])
def driver_collapse_unobserved(symbol: str, region: str = "us", user_id: str = Depends(get_authenticated_user_id)):
    """The observability constraint: collapse decompositions no observation supports. No model call."""
    from app.engines.drivers.structure_author import collapse_unobserved
    return collapse_unobserved(symbol.upper(), region)


@router.post("/drivers/{symbol}/reprice")
def driver_reprice(symbol: str, req: DriverRepriceReq, region: str = "us",
                   user_id: str = Depends(get_authenticated_user_id)):
    """The user's values, every other driver at trend, the same kernel. Returns
    the price, the spot, and a stance derived by a stated rule."""
    from app.engines.drivers.reprice import reprice
    return reprice(symbol.upper(), req.values, region)


# ── Authored-conviction coverage for the Portfolio tab (2026-09-07) ──────
# Its own path: `/drivers/{symbol}` above would capture "coverage" as a symbol.
@router.get("/drivers-coverage")
def driver_conviction_coverage(region: str = "us", user_id: str = Depends(get_authenticated_user_id)):
    """Every holding with its weight, the read's headline figures and the
    person's recorded view, plus the coverage readout. Read-only."""
    from ..engines.drivers.coverage import conviction_coverage
    return conviction_coverage(user_id, region)


# ── Watch series (non-filing inputs, tiers 2 and 3; 2026-09-08) ──────────
@router.get("/watch-series")
def watch_series_registry(user_id: str = Depends(get_authenticated_user_id)):
    """The registry with each series' last print."""
    from ..db import get_engine
    from ..engines.drivers.watches import SERIES, prints
    with get_engine().connect() as conn:
        out = []
        for s in SERIES:
            ps = prints(conn, s["series_id"], limit=1)
            out.append({**s, "last_print": ps[0] if ps else None})
    return {"ok": True, "series": out}


class WatchPrintReq(BaseModel):
    period: str
    value: float
    source_ref: str


@router.post("/watch-series/{series_id}/prints")
def watch_series_record_print(series_id: str, req: WatchPrintReq, user_id: str = Depends(require_plan("pro"))):
    """A person records a dated print with its source (a manual series, or a
    correction). Refused without a source reference."""
    from ..db import get_engine
    from ..engines.drivers.watches import SERIES, record_print
    if not any(s["series_id"] == series_id for s in SERIES):
        raise HTTPException(status_code=404, detail=f"unknown series {series_id}")
    with get_engine().connect() as conn:
        ok = record_print(conn, series_id, req.period[:7], req.value, source_ref=req.source_ref.strip(), recorded_by=user_id)
    if not ok:
        raise HTTPException(status_code=400, detail="a print needs a source reference")
    return {"ok": True, "series_id": series_id, "period": req.period[:7], "value": req.value}


class VendorClaimReq(BaseModel):
    vendor: str
    kind: str
    title: str
    body: str | None = None
    source_url: str
    dated: str | None = None


@router.post("/drivers/{symbol}/vendor-claims")
def driver_vendor_claim(symbol: str, req: VendorClaimReq, region: str = "us", user_id: str = Depends(require_plan("pro"))):
    """A vendor or sell-side statement recorded with its source (tier 4):
    a tier-C claim labelled as an estimate, tagged like any other."""
    from ..db import get_engine
    from ..engines.drivers.vendor_claims import record
    with get_engine().connect() as conn:
        r = record(conn, symbol.upper(), vendor=req.vendor, kind=req.kind, title=req.title, body=req.body, source_url=req.source_url,
                   dated=req.dated, recorded_by=user_id, region=region)
    if not r.get("ok"):
        raise HTTPException(status_code=400, detail=r.get("reason") or "refused")
    return r


@router.get("/ledger/reads")
def get_read_ledger(region: str = "us", limit: int = 500, all_drivers: bool = False):
    """The read ledger: the claim per name (the driver the price rests on; every
    driver with all_drivers=true) for names with an active structure, sealed
    on the day, scored by the company's next print. No auth."""
    from ..engines.drivers.read_ledger import public_reads
    return public_reads(region=region, limit=max(1, min(int(limit), 2000)), all_drivers=bool(all_drivers))


@router.get("/public/reads")
def public_reads_index(region: str = "us"):
    """The names Dawo covers publicly, for the read index and the sitemap. No auth."""
    from ..engines.drivers.public_read import covered_names
    return {"ok": True, "region": region, "names": covered_names(region)}


@router.get("/drivers/{symbol}/frontier")
def driver_frontier_route(symbol: str, region: str = "us", authorization: str | None = Header(default=None, alias="Authorization")):
    """What the Price Needs, release 2: the frontier (the two most sensitive
    drivers on a priced grid) and the bar in dollars. No user data, so no
    auth is required; without a bearer only names with an active structure
    are served, as the public read does. Cached an hour per name."""
    from ..engines.drivers.frontier import compute
    out = compute(symbol.upper(), region, require_active=not bool(authorization))
    if not out.get("ok"):
        raise HTTPException(status_code=404, detail=out)
    return out


@router.get("/drivers/{symbol}/history")
def driver_history_route(symbol: str, driver_id: str, region: str = "us", authorization: str | None = Header(default=None, alias="Authorization")):
    """What the Price Needs, release 3: the bar over time for one driver, from the
    read ledger, beside the prints. No user data; without a bearer only names
    with an active structure are served."""
    from ..engines.drivers.book import history
    from ..engines.drivers.store import latest_structure
    from ..db import get_engine
    with get_engine().connect() as conn:
        if not authorization:
            row = latest_structure(conn, symbol.upper(), region)
            if not row or row.get("status") != "active":
                raise HTTPException(status_code=404, detail={"ok": False, "symbol": symbol.upper(), "reason": "no active structure"})
        out = history(symbol.upper(), driver_id, conn, region)
    if not out.get("ok"):
        raise HTTPException(status_code=404, detail=out)
    return out


@router.get("/public/read/{symbol}")
def public_read_route(symbol: str, region: str = "us"):
    """The public read for one covered name: no user context, cached an hour. No auth."""
    from ..engines.drivers.public_read import public_read
    out = public_read(symbol, region)
    if not out.get("ok"):
        raise HTTPException(status_code=404, detail=out)
    return out
