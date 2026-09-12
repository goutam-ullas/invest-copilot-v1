from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from typing import Any, Callable

from ..core.config import settings
from .durable_jobs import queue

log = logging.getLogger(__name__)
_worker_thread: threading.Thread | None = None
_stop_event: threading.Event | None = None


def _to_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except Exception:
        return int(default)


def _payload_handlers() -> dict[str, Callable[[dict[str, Any]], Any]]:
    # Lazy imports keep startup lightweight and avoid unnecessary import cycles.
    from ..engines.docloader import run_doc_loader_latest, run_doc_loader_bulk_facts_baseline
    from ..engines.backfill import (
        run_doc_object_store_backfill,
        run_analysis_packets_backfill,
        run_shared_symbol_packets_history_backfill,
        run_targeted_symbol_price_backfill,
    )
    from ..engines.analyst_deep_dive import run_analyst_deep_dive
    from ..engines.industry_analyst import run_industry_analyst_latest
    from ..engines.shared_data_agent import run_shared_data_refresh
    from ..engines.shared_analyst_agents import run_shared_analyst_refresh, run_shared_deep_dive_tool
    from ..engines.analyst_agent import run_agent_artifact
    from ..engines.quality_eval import run_quality_eval
    from ..engines.shared_research_orchestrator import run_shared_research_refresh
    from ..engines.shared_fundamentals_analyst import run_shared_fundamentals_analyst
    from ..engines.shared_valuation_analyst import run_shared_valuation_analyst
    from ..engines.shared_industry_analyst import run_shared_industry_context
    from ..engines.shared_management_analyst import run_shared_management_analyst
    from ..engines.shared_news_event_analyst import run_shared_news_event_analyst
    from ..engines.shared_risk_analyst import run_shared_risk_analyst
    from ..engines.user_strategy_agent import plan_user_strategy
    from ..engines.user_analyst_orchestrator import run_user_analyst, run_user_recommendations_history_backfill
    from ..engines.portfolio_constructor import construct_portfolio
    from ..engines.recommendation_gate import run_recommendation_gate
    from ..engines.rebalance_worker import plan_rebalance
    from ..engines.eval_recommendation import run_recommendation_eval
    from ..engines.eval_calibration import run_calibration_eval
    from ..engines.eval_outcomes_pit import run_outcomes_pit_materialization
    from ..engines.phase1_sources import run_phase1_sources_refresh
    from ..engines.production_validation import run_production_validation
    # Phase 7.17a: handlers for scheduler jobs migrated to durable queue.
    from ..engines.screener import run_hybrid_screener_configurable
    from ..engines.universe_scorer import run_universe_scoring
    from ..engines.pipeline_orchestrator import run_orchestrated_refresh

    def _docloader(payload: dict[str, Any]) -> Any:
        return run_doc_loader_latest(
            payload.get("limit"),
            payload.get("target_run_ts"),
            payload.get("region"),
            payload.get("mode"),
        )

    def _docloader_bulk_facts(payload: dict[str, Any]) -> Any:
        return run_doc_loader_bulk_facts_baseline(
            region=payload.get("region"),
            limit_symbols=payload.get("limit_symbols"),
            target_run_ts=payload.get("target_run_ts"),
        )

    def _analyst_batched(payload: dict[str, Any]) -> Any:
        """Run the full analyst universe in sequential chunks.

        Registered under the `analyst.batched` job_name that
        scheduler._job_analyst_batched enqueues. This handler was
        missing for ~17 days — every nightly enqueue silently sat in
        the queue because claim_next filters on job_names in the
        registry. `_run_all_batches` takes no arguments; the payload
        dict is accepted for registry-signature compatibility.
        """
        from .scheduler import _run_all_batches
        return _run_all_batches()

    def _analyst_click(payload: dict[str, Any]) -> Any:
        """User-triggered single-symbol Lead Analyst run.

        Registered for the `analyst.click` static job_name that
        analysis_eligibility.ensure_analysis_for_click enqueues when a
        user clicks "research <SYMBOL>" on the UI. Before this handler
        existed the route enqueued with the dynamic name
        `analyst.click.{SYM}` which the worker's job_name whitelist
        never matched — every click piled up an orphaned queued row
        (see 2026-05-22 NCLH incident). The payload carries the
        symbol + user + region; we delegate to run_analyst_latest with
        symbols_override.
        """
        from ..engines.analyst import run_analyst_latest as _run_latest
        sym = str(payload.get("symbol") or "").strip().upper()
        if not sym:
            return {"ok": False, "error": "missing_symbol"}
        return _run_latest(
            symbols_override=[sym],
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
            region=str(payload.get("region") or "us"),
        )

    def _analyst_hybrid(payload: dict[str, Any]) -> Any:
        """Hybrid depth run for a symbol surfaced in depth (2026-07-24).

        Enqueued by ensure_analysis_for_click when HYBRID_RESEARCH_ENABLED and the
        winning row is a THIN engine row lacking narrative depth. Delegates to
        run_hybrid_analyst, which re-roots the LA narrative on the engine's
        valuation and persists a rich `hybrid:v1` row."""
        from ..engines.analyst import run_hybrid_analyst as _run_hybrid
        sym = str(payload.get("symbol") or "").strip().upper()
        if not sym:
            return {"ok": False, "error": "missing_symbol"}
        return _run_hybrid(
            symbol=sym,
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
            region=str(payload.get("region") or "us"),
        )

    def _xe_symbol(payload: dict[str, Any]) -> Any:
        """On-demand engine run for one symbol (driver-model plan Phase 0,
        2026-09-05). Enqueued by ensure_analysis_for_click on a symbol-page
        cache miss, replacing the Lead Analyst click run. Deterministic, zero
        LLM spend (run_llm=False), persisted through the same batch path the
        nightly job uses, so the row it writes is the row the page reads."""
        from ..engines.expectations.expectations_pipeline import run_symbol_batch
        sym = str(payload.get("symbol") or "").strip().upper()
        if not sym:
            return {"ok": False, "error": "missing_symbol"}
        return run_symbol_batch([sym], str(payload.get("region") or "us"), run_llm=False)

    def _driver_refresh(payload: dict[str, Any]) -> Any:
        """A material event on a name refreshes the driver model's inputs, not
        the Lead Analyst (gap round after Phase 6). See drivers/refresh.py."""
        from ..engines.drivers.refresh import refresh_for_event
        sym = str(payload.get("symbol") or "").strip().upper()
        if not sym:
            return {"ok": False, "error": "missing_symbol"}
        return refresh_for_event(sym, str(payload.get("region") or "us"))

    def _analyst_pipeline(payload: dict[str, Any]) -> Any:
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

        region = payload.get("region")
        user_id = str(payload.get("user_id") or settings.DEFAULT_USER_ID)
        top_n = payload.get("top_n")
        process_limit = payload.get("process_limit")
        ideas_limit = payload.get("ideas_limit")
        run_industry_step = payload.get("run_industry_step")
        industry_top_n = payload.get("industry_top_n")
        industry_min_symbols = payload.get("industry_min_symbols")
        deep_dive_top_n = payload.get("deep_dive_top_n")
        doc_limit = payload.get("doc_limit")
        target_run_ts = payload.get("target_run_ts")

        skip_docloader = payload.get("skip_docloader", False)
        data_out = None
        if not skip_docloader:
            data_out = run_shared_data_refresh(
                region=region,
                discovery=True,
                docloader=True,
                market_data_sync=False,
                doc_limit=doc_limit,
                target_run_ts=target_run_ts,
                doc_mode="missing_only",
            )

        shared_out = run_shared_analyst_refresh(
            region=region,
            user_id=user_id,
            top_n=top_n,
            process_limit=process_limit,
            ideas_limit=_to_int(ideas_limit, 10),
            run_industry_step=bool(True if run_industry_step is None else run_industry_step),
            industry_top_n=_to_int(industry_top_n, _to_int(top_n, 500)) if industry_top_n is not None else _to_int(top_n, 500),
            industry_min_symbols=_to_int(industry_min_symbols, 3),
            run_quality_eval_step=False,
        )
        run_step = _pick_step(shared_out, "shared_core_analyst")
        industry_step = _pick_step(shared_out, "shared_industry_analyst")
        ideas_step = _pick_step(shared_out, "shared_ideas")
        doc_step = _pick_step(data_out, "docloader")
        run_out = (run_step or {}).get("result") if isinstance(run_step, dict) else None
        industry_out = (industry_step or {}).get("result") if isinstance(industry_step, dict) else None
        ideas_out = (ideas_step or {}).get("result") if isinstance(ideas_step, dict) else None
        doc_out = (doc_step or {}).get("result") if isinstance(doc_step, dict) else None

        deep_out = None
        deep_n = _to_int(deep_dive_top_n, 0)
        if deep_n > 0:
            deep_out = run_shared_deep_dive_tool(
                user_id=user_id,
                region=region,
                top_n=deep_n,
                run_ref=str((run_out or {}).get("run_ts") or "") or None,
            )

        auto_eval_enabled = os.getenv("ANALYST_AUTO_QUALITY_EVAL", "1").strip().lower() in {"1", "true", "yes", "on"}
        quality_eval = None
        if auto_eval_enabled:
            default_sample = _to_int(ideas_limit, 25)
            sample_size = _to_int(os.getenv("ANALYST_AUTO_QUALITY_EVAL_SAMPLE_SIZE", str(default_sample)), default_sample)
            sample_size = max(5, min(sample_size, 200))
            try:
                quality_eval = run_quality_eval(user_id=user_id, region=region, sample_size=sample_size)
            except Exception:
                quality_eval = None
        return {
            "ok": bool((shared_out or {}).get("ok")),
            "shared_data_agent": data_out,
            "shared_analyst_agents": shared_out,
            "doc": doc_out,
            "run": run_out,
            "industry": industry_out,
            "ideas": ideas_out,
            "deep_dive": (deep_out or {}).get("result") if isinstance(deep_out, dict) else deep_out,
            "quality_eval": quality_eval,
            "region": region or "us",
            "doc_limit": doc_limit,
            "target_run_ts": target_run_ts,
            "user_id": user_id,
        }

    def _shared_data_refresh(payload: dict[str, Any]) -> Any:
        return run_shared_data_refresh(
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
            market_batch_size=_to_int(payload.get("market_batch_size"), 100),
            market_lookback_days=_to_int(payload.get("market_lookback_days"), 400),
            market_force_refresh=bool(payload.get("market_force_refresh", False)),
        )

    def _shared_analyst_refresh(payload: dict[str, Any]) -> Any:
        return run_shared_analyst_refresh(
            region=payload.get("region"),
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
            top_n=payload.get("top_n"),
            process_limit=payload.get("process_limit"),
            ideas_limit=_to_int(payload.get("ideas_limit"), 10),
            valuation_methodology=payload.get("valuation_methodology"),
            run_industry_step=bool(payload.get("run_industry_step", True)),
            industry_top_n=payload.get("industry_top_n"),
            industry_min_symbols=_to_int(payload.get("industry_min_symbols"), 3),
            run_quality_eval_step=bool(payload.get("run_quality_eval_step", False)),
            quality_eval_sample_size=_to_int(payload.get("quality_eval_sample_size"), 25),
            quality_eval_data_ready_only=bool(payload.get("quality_eval_data_ready_only", True)),
        )

    def _industry_analyst(payload: dict[str, Any]) -> Any:
        return run_industry_analyst_latest(
            region=payload.get("region"),
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
            top_n=payload.get("top_n"),
            min_symbols_per_industry=_to_int(payload.get("min_symbols_per_industry"), 3),
        )

    def _deep_dive(payload: dict[str, Any]) -> Any:
        return run_analyst_deep_dive(
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
            region=payload.get("region"),
            symbols=payload.get("symbols") if isinstance(payload.get("symbols"), list) else None,
            top_n=payload.get("top_n"),
            run_ref=payload.get("run_ref"),
            changed_only=payload.get("changed_only"),
            max_symbols=payload.get("max_symbols"),
            runtime_budget_seconds=payload.get("runtime_budget_seconds"),
        )

    def _agent_pipeline(payload: dict[str, Any]) -> Any:
        session_id = str(payload.get("session_id") or "").strip()
        if not session_id:
            raise ValueError("missing_session_id")
        return run_agent_artifact(
            session_id=session_id,
            artifact_id=payload.get("artifact_id"),
            region_override=payload.get("region"),
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
        )

    def _quality_eval(payload: dict[str, Any]) -> Any:
        return run_quality_eval(
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
            region=payload.get("region"),
            sample_size=_to_int(payload.get("sample_size"), 25),
            data_ready_only=bool(payload.get("data_ready_only")),
        )

    def _doc_object_store_backfill(payload: dict[str, Any]) -> Any:
        return run_doc_object_store_backfill(
            limit=payload.get("limit"),
            batch_size=_to_int(payload.get("batch_size"), 200),
            trim_db_content=payload.get("trim_db_content"),
        )

    def _analyst_packets_backfill(payload: dict[str, Any]) -> Any:
        return run_analysis_packets_backfill(
            limit=payload.get("limit"),
            batch_size=_to_int(payload.get("batch_size"), 500),
            filter_user_id=payload.get("filter_user_id"),
            filter_region=payload.get("filter_region"),
        )

    def _shared_packets_history_backfill(payload: dict[str, Any]) -> Any:
        return run_shared_symbol_packets_history_backfill(
            limit=payload.get("limit"),
            batch_size=_to_int(payload.get("batch_size"), 500),
            filter_region=payload.get("filter_region"),
            start_run_ts=payload.get("start_run_ts"),
            end_run_ts=payload.get("end_run_ts"),
            include_user_recommendations=bool(payload.get("include_user_recommendations", True)),
        )

    def _shared_research_refresh(payload: dict[str, Any]) -> Any:
        return run_shared_research_refresh(
            region=payload.get("region"),
            symbols=payload.get("symbols") if isinstance(payload.get("symbols"), list) else None,
            top_n=_to_int(payload.get("top_n"), 250),
        )

    def _shared_fundamentals(payload: dict[str, Any]) -> Any:
        symbol = str(payload.get("symbol") or "").strip()
        if not symbol:
            raise ValueError("missing_symbol")
        return run_shared_fundamentals_analyst(symbol=symbol, region=payload.get("region"))

    def _shared_valuation(payload: dict[str, Any]) -> Any:
        symbol = str(payload.get("symbol") or "").strip()
        if not symbol:
            raise ValueError("missing_symbol")
        return run_shared_valuation_analyst(symbol=symbol, region=payload.get("region"))

    def _shared_industry(payload: dict[str, Any]) -> Any:
        symbol = str(payload.get("symbol") or "").strip()
        if not symbol:
            raise ValueError("missing_symbol")
        return run_shared_industry_context(symbol=symbol, region=payload.get("region"))

    def _shared_management(payload: dict[str, Any]) -> Any:
        symbol = str(payload.get("symbol") or "").strip()
        if not symbol:
            raise ValueError("missing_symbol")
        return run_shared_management_analyst(symbol=symbol, region=payload.get("region"))

    def _shared_news(payload: dict[str, Any]) -> Any:
        symbol = str(payload.get("symbol") or "").strip()
        if not symbol:
            raise ValueError("missing_symbol")
        return run_shared_news_event_analyst(symbol=symbol, region=payload.get("region"))

    def _shared_risk(payload: dict[str, Any]) -> Any:
        symbol = str(payload.get("symbol") or "").strip()
        if not symbol:
            raise ValueError("missing_symbol")
        return run_shared_risk_analyst(symbol=symbol, region=payload.get("region"))

    def _user_strategy_plan(payload: dict[str, Any]) -> Any:
        return plan_user_strategy(
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
            region=payload.get("region"),
            goals_text=payload.get("goals_text"),
            goals_json=payload.get("goals_json") if isinstance(payload.get("goals_json"), dict) else None,
            constraints_json=payload.get("constraints_json") if isinstance(payload.get("constraints_json"), dict) else None,
            risk_profile=payload.get("risk_profile"),
            horizon_years=payload.get("horizon_years"),
            liquidity_need=payload.get("liquidity_need"),
            tax_profile=payload.get("tax_profile"),
            use_llm=bool(payload.get("use_llm", True)),
            source=payload.get("source"),
        )

    def _user_analyst_run(payload: dict[str, Any]) -> Any:
        return run_user_analyst(
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
            region=payload.get("region"),
            candidate_limit=_to_int(payload.get("candidate_limit"), 120),
            recommendation_limit=_to_int(payload.get("recommendation_limit"), 12),
            run_gate=bool(payload.get("run_gate", True)),
        )

    def _user_recommendations_backfill(payload: dict[str, Any]) -> Any:
        return run_user_recommendations_history_backfill(
            region=payload.get("region"),
            user_ids=payload.get("user_ids") if isinstance(payload.get("user_ids"), list) else None,
            days=_to_int(payload.get("days"), 240),
            day_step=_to_int(payload.get("day_step"), 2),
            candidate_limit=_to_int(payload.get("candidate_limit"), 120),
            recommendation_limit=_to_int(payload.get("recommendation_limit"), 12),
            run_gate=bool(payload.get("run_gate", True)),
            confidence_model_version=payload.get("confidence_model_version"),
        )

    def _user_portfolio_construct(payload: dict[str, Any]) -> Any:
        return construct_portfolio(
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
            region=payload.get("region"),
            run_id=payload.get("run_id"),
            max_positions=payload.get("max_positions"),
        )

    def _user_recommendation_gate(payload: dict[str, Any]) -> Any:
        run_id = str(payload.get("run_id") or "").strip()
        if not run_id:
            raise ValueError("missing_run_id")
        return run_recommendation_gate(
            run_id=run_id,
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
            region=payload.get("region"),
            min_confidence=float(payload.get("min_confidence") or 0.55),
            min_freshness_score=float(payload.get("min_freshness_score") or 45.0),
            min_data_quality_score=float(payload.get("min_data_quality_score") or 50.0),
            min_evidence_refs=_to_int(payload.get("min_evidence_refs"), 2),
        )

    def _user_rebalance_plan(payload: dict[str, Any]) -> Any:
        return plan_rebalance(
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID),
            region=payload.get("region"),
            trigger_type=str(payload.get("trigger_type") or "scheduled"),
            drift_threshold=float(payload.get("drift_threshold") or 0.03),
        )

    def _eval_recommendation(payload: dict[str, Any]) -> Any:
        return run_recommendation_eval(
            region=payload.get("region"),
            max_rows=_to_int(payload.get("max_rows"), 2000),
            mode=str(payload.get("mode") or "offline"),
            rolling_windows_days=payload.get("rolling_windows_days") if isinstance(payload.get("rolling_windows_days"), list) else None,
            min_hit_rate=float(payload.get("min_hit_rate") or 0.52),
            max_calibration_error=float(payload.get("max_calibration_error") or 0.12),
            max_avg_buy_drawdown=float(payload.get("max_avg_buy_drawdown") or 0.18),
            max_turnover_cost_bps=float(payload.get("max_turnover_cost_bps") or 35.0),
            min_gate_pass_rate=float(payload.get("min_gate_pass_rate") or 0.35),
            min_outcomes=_to_int(payload.get("min_outcomes"), 30),
            min_segment_outcomes=_to_int(payload.get("min_segment_outcomes"), 20),
            min_active_segments=_to_int(payload.get("min_active_segments"), 2),
            hold_band=float(payload.get("hold_band") or 0.03),
            turnover_cost_bps=float(payload.get("turnover_cost_bps") or 10.0),
            train_window_days=_to_int(payload.get("train_window_days"), 365),
            test_window_days=_to_int(payload.get("test_window_days"), 90),
            enforce_time_split=bool(payload.get("enforce_time_split", True)),
            max_avg_decision_regret=float(payload.get("max_avg_decision_regret") or 0.08),
            synthesize_shadow_segments=bool(payload.get("synthesize_shadow_segments", True)),
            calibration_bins=_to_int(payload.get("calibration_bins"), 10),
            min_segment_calibration_samples=_to_int(payload.get("min_segment_calibration_samples"), 40),
            required_consecutive_passes=_to_int(payload.get("required_consecutive_passes"), 5),
            drift_hit_rate_drop_limit=float(payload.get("drift_hit_rate_drop_limit") or 0.05),
            drift_calibration_increase_limit=float(payload.get("drift_calibration_increase_limit") or 0.03),
            symbol_embargo_days=_to_int(payload.get("symbol_embargo_days"), 14),
            require_symbol_disjoint_split=bool(payload.get("require_symbol_disjoint_split", False)),
            min_alpha_vs_hold=float(payload.get("min_alpha_vs_hold") or 0.0),
            min_alpha_vs_benchmark=float(payload.get("min_alpha_vs_benchmark") or 0.0),
            confidence_model_version=payload.get("confidence_model_version"),
            strict_offline_active_segment_requirement=bool(payload.get("strict_offline_active_segment_requirement", True)),
            allow_proxy_offline=bool(payload.get("allow_proxy_offline", False)),
        )

    def _eval_calibration(payload: dict[str, Any]) -> Any:
        return run_calibration_eval(
            region=payload.get("region"),
            max_rows=_to_int(payload.get("max_rows"), 3000),
            mode=str(payload.get("mode") or "offline"),
            rolling_windows_days=payload.get("rolling_windows_days") if isinstance(payload.get("rolling_windows_days"), list) else None,
            max_calibration_error=float(payload.get("max_calibration_error") or 0.12),
            min_outcomes=_to_int(payload.get("min_outcomes"), 30),
            min_segment_outcomes=_to_int(payload.get("min_segment_outcomes"), 20),
            min_active_segments=_to_int(payload.get("min_active_segments"), 2),
            hold_band=float(payload.get("hold_band") or 0.03),
            train_window_days=_to_int(payload.get("train_window_days"), 365),
            test_window_days=_to_int(payload.get("test_window_days"), 90),
            enforce_time_split=bool(payload.get("enforce_time_split", True)),
            synthesize_shadow_segments=bool(payload.get("synthesize_shadow_segments", True)),
            calibration_bins=_to_int(payload.get("calibration_bins"), 10),
            min_segment_calibration_samples=_to_int(payload.get("min_segment_calibration_samples"), 40),
            required_consecutive_passes=_to_int(payload.get("required_consecutive_passes"), 5),
            drift_calibration_increase_limit=float(payload.get("drift_calibration_increase_limit") or 0.03),
            symbol_embargo_days=_to_int(payload.get("symbol_embargo_days"), 14),
            require_symbol_disjoint_split=bool(payload.get("require_symbol_disjoint_split", False)),
            confidence_model_version=payload.get("confidence_model_version"),
            strict_offline_active_segment_requirement=bool(payload.get("strict_offline_active_segment_requirement", True)),
            allow_proxy_offline=bool(payload.get("allow_proxy_offline", False)),
        )

    def _eval_outcomes_materialize(payload: dict[str, Any]) -> Any:
        return run_outcomes_pit_materialization(
            region=payload.get("region"),
            max_rows=_to_int(payload.get("max_rows"), 50000),
            lookback_days=_to_int(payload.get("lookback_days"), 730),
            mature_only=bool(payload.get("mature_only", False)),
        )

    def _phase1_sources(payload: dict[str, Any]) -> Any:
        source_ids = payload.get("source_ids")
        return run_phase1_sources_refresh(
            region=payload.get("region"),
            source_ids=source_ids if isinstance(source_ids, list) else None,
            allow_external=bool(payload.get("allow_external", False)),
            strict=bool(payload.get("strict", False)),
        )

    def _production_validation(payload: dict[str, Any]) -> Any:
        return run_production_validation(
            region=payload.get("region"),
            strict=bool(payload.get("strict", True)),
            run_scope=str(payload.get("run_scope") or "ops"),
        )

    def _screener_scheduled(payload: dict[str, Any]) -> Any:
        # Phase 7.17a: daily hybrid-screener run via the durable queue.
        return run_hybrid_screener_configurable(
            user_id=str(payload.get("user_id") or settings.DEFAULT_USER_ID)
        )

    def _universe_scoring_scheduled(payload: dict[str, Any]) -> Any:
        # Phase 7.17a: daily deterministic universe scorer via the durable queue.
        return run_universe_scoring(region=str(payload.get("region") or "us"))

    def _orchestrated_refresh_scheduled(payload: dict[str, Any]) -> Any:
        # Phase 7.17a: 15-min covered-universe refresh via the durable queue.
        return run_orchestrated_refresh(region=str(payload.get("region") or "us"))

    def _symbol_price_backfill(payload: dict[str, Any]) -> Any:
        user_ids = payload.get("user_ids")
        symbols = payload.get("symbols")
        return run_targeted_symbol_price_backfill(
            user_ids=user_ids if isinstance(user_ids, list) else None,
            symbols=symbols if isinstance(symbols, list) else None,
            region=str(payload.get("region") or "us"),
            lookback_days=_to_int(payload.get("lookback_days"), 400),
            force_refresh=bool(payload.get("force_refresh", True)),
        )

    return {
        "docloader.run_latest": _docloader,
        "docloader.bulk_facts_baseline": _docloader_bulk_facts,
        "docloader.scheduled": _docloader,
        "docloader.object_store_backfill": _doc_object_store_backfill,
        "analyst.batched": _analyst_batched,
        "analyst.click": _analyst_click,
        "analyst.hybrid": _analyst_hybrid,
        "xe.symbol": _xe_symbol,
        "driver.refresh": _driver_refresh,
        "analyst.pipeline": _analyst_pipeline,
        "analyst.run_with_ideas": _analyst_pipeline,
        "analyst.scheduled": _analyst_pipeline,
        "analyst.deep_dive": _deep_dive,
        "analyst.industry": _industry_analyst,
        "analyst.packets_backfill": _analyst_packets_backfill,
        "shared.symbol_packets.history_backfill": _shared_packets_history_backfill,
        "analyst.agent.pipeline": _agent_pipeline,
        "analyst.quality_eval": _quality_eval,
        "shared_data.refresh": _shared_data_refresh,
        "shared_analyst.refresh": _shared_analyst_refresh,
        "shared.research.refresh": _shared_research_refresh,
        "shared.fundamentals.run": _shared_fundamentals,
        "shared.valuation.run": _shared_valuation,
        "shared.industry.run": _shared_industry,
        "shared.management.run": _shared_management,
        "shared.news.run": _shared_news,
        "shared.risk.run": _shared_risk,
        "shared.symbol_packet.materialize": _shared_research_refresh,
        "user.strategy.plan": _user_strategy_plan,
        "user.analyst.run": _user_analyst_run,
        "user.recommendations.backfill": _user_recommendations_backfill,
        "user.portfolio.construct": _user_portfolio_construct,
        "user.recommendation.gate": _user_recommendation_gate,
        "user.rebalance.plan": _user_rebalance_plan,
        "eval.recommendation.backtest": _eval_recommendation,
        "eval.recommendation.offline": _eval_recommendation,
        "eval.calibration.run": _eval_calibration,
        "eval.calibration.offline": _eval_calibration,
        "eval.outcomes.materialize": _eval_outcomes_materialize,
        "phase1.sources.refresh": _phase1_sources,
        "validation.production.run": _production_validation,
        "market_data.symbols_backfill": _symbol_price_backfill,
        # Phase 7.17a
        "screener.scheduled": _screener_scheduled,
        "universe_scoring.scheduled": _universe_scoring_scheduled,
        "orchestrated_refresh.scheduled": _orchestrated_refresh_scheduled,
    }


def run_loop(*, poll_seconds: float = 2.0, worker_id: str | None = None, stop_event: threading.Event | None = None) -> None:
    wid = worker_id or f"embedded-{uuid.uuid4().hex[:10]}"
    handlers = _payload_handlers()
    poll = max(0.2, float(poll_seconds))
    stop = stop_event or threading.Event()

    log.info("Durable worker loop started worker_id=%s poll_seconds=%.1f", wid, poll)
    while not stop.is_set():
        try:
            state = queue.run_once(job_handlers=handlers, worker_id=wid)
            if state is None:
                time.sleep(poll)
        except Exception as e:
            log.exception("Durable worker loop error worker_id=%s err=%s", wid, e)
            time.sleep(poll)

    log.info("Durable worker loop stopped worker_id=%s", wid)


def start_embedded_worker_if_enabled() -> bool:
    global _worker_thread, _stop_event
    enabled = os.getenv("DURABLE_EMBEDDED_WORKER_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}
    if not enabled:
        return False
    inline_enabled = os.getenv("DURABLE_QUEUE_INLINE_EXECUTION", "1").strip().lower() in {"1", "true", "yes", "on"}
    if inline_enabled:
        # Prevent double execution races (inline thread + embedded worker both claiming queued rows).
        return False

    if _worker_thread is not None and _worker_thread.is_alive():
        return True

    _stop_event = threading.Event()
    poll_seconds = float(os.getenv("DURABLE_EMBEDDED_WORKER_POLL_SECONDS", "2.0") or "2.0")
    _worker_thread = threading.Thread(
        target=run_loop,
        kwargs={"poll_seconds": poll_seconds, "stop_event": _stop_event},
        daemon=True,
        name="durable-embedded-worker",
    )
    _worker_thread.start()
    return True


def stop_embedded_worker(timeout_seconds: float = 2.0) -> None:
    global _worker_thread, _stop_event
    if _stop_event is not None:
        _stop_event.set()
    if _worker_thread is not None:
        try:
            _worker_thread.join(timeout=max(0.1, float(timeout_seconds)))
        except Exception:
            pass
    _worker_thread = None
    _stop_event = None


if __name__ == "__main__":
    # The daily driver refresh rides inside the worker process (register item 1,
    # option A): its own timer, the rest of the scheduler still off. Off unless
    # DRIVER_DAILY_REFRESH_ENABLED=1.
    try:
        from ..engines.drivers.daily import start_daily_thread
        start_daily_thread()
    except Exception as _e:
        logging.getLogger(__name__).warning("daily driver refresh not started: %s", _e)
    run_loop()
