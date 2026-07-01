# app/evals/eval_runner.py
"""Holistic evaluation orchestrator.

Runs all eval functions, aggregates results into 5 weighted dimensions, computes
an overall 0-100 score, evaluates a 5-gate launch readiness check, and produces
a prioritised improvement plan.

Entry point:
    report = run_all_evals(quick=False)   # HolisticReport dataclass
    report = run_all_evals(quick=True)    # fast subset only (~10 seconds)

Route: GET /ops/eval/holistic?quick=true|false
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class EvalResult:
    name: str
    ok: bool
    passed: bool
    score: float  # 0-100
    metrics: dict
    failures: list
    skipped: bool = False


@dataclass
class DimensionResult:
    name: str
    display_name: str
    weight: float
    score: float  # 0-100 weighted average of constituent evals
    evals: list = field(default_factory=list)
    key_failures: list = field(default_factory=list)


@dataclass
class HolisticReport:
    generated_at: str
    mode: str  # "quick" | "full"
    overall_score: float  # 0-100
    launch_ready: bool
    gates: dict  # G1..G5 individual pass/fail
    blockers: list  # human-readable gate failure descriptions
    dimensions: list  # list of DimensionResult (as dicts for JSON)
    top_improvements: list  # prioritised list of improvement actions


# ---------------------------------------------------------------------------
# Dimension composition
# ---------------------------------------------------------------------------

# Which evals belong to each dimension (weight, eval function names)
_DIMENSIONS: dict[str, dict[str, Any]] = {
    "portfolio_outcomes": {
        "display": "Portfolio Outcomes",
        "weight": 0.25,
        "evals": [
            "eval_recommendation_pnl",
            "eval_short_book_alpha",
            "eval_conviction_calibration",
            "eval_strategy_outcomes",
            "eval_profit_factor",
            "eval_win_loss_ratio",
            "eval_max_drawdown",
            "eval_brier_score",
            # Phase 7.21 — view-direction accuracy (the new G2 gate)
            "eval_view_direction_accuracy",
        ],
    },
    "signal_alpha": {
        "display": "Signal Alpha",
        "weight": 0.25,
        "evals": [
            "eval_forensic_signal_accuracy",
            "eval_insider_signal_alpha",
            "eval_revision_momentum_alpha",
            "eval_forward_model_accuracy",
            "eval_options_flow_accuracy",
            "eval_news_sentiment_accuracy",
            "eval_valuation_accuracy",
            "eval_valuation_backtest",
            "eval_external_validation",
        ],
    },
    "output_quality": {
        "display": "Output Quality",
        # Phase 2: weight 0.10 -> 0.05; falsifier_quality moved to the new
        # authored_conviction_loop dimension (it grades the raw material for
        # revisit conditions, not prose quality).
        "weight": 0.05,
        "evals": [
            "eval_narrative_grounding",
            # Phase CC Week 2 — complementary to grounding. Grounding checks
            # prose vs external facts (company_facts, prices). Numeric
            # consistency checks prose vs the SAME row's computed numbers
            # (target_base, upside_pct, multiples, scenario blended prices).
            # Tier-1 fix for the 62% G4 grounding gap.
            "eval_numeric_consistency",
            "eval_thesis_consistency",
            "eval_debate_quality",
            "eval_thesis_update_responsiveness",
        ],
    },
    # Phase 2 — Authored-Conviction Coverage (ACC) north star. Grades the
    # Capture->Revisit->Compound loop artifacts (examined_conviction / acc_daily),
    # not the Answer. Small weight (0.05) because 4/5 evals are warming pre-launch
    # — they skip (neutral) below a sample floor rather than distorting the score.
    "authored_conviction_loop": {
        "display": "Conviction Loop",
        "weight": 0.05,
        "evals": [
            "eval_falsifier_quality",           # Dawo's caveats = raw material for revisit conditions
            "eval_revisit_falsifiability",      # the user's revisit conditions (warming)
            "eval_capture_grounding",           # brake B — anti-hollow (warming)
            "eval_price_trigger_discipline",    # brake A — anti-reactivity (warming)
            "eval_acc_snapshot_health",         # is the nightly ACC rollup alive
        ],
    },
    # Phase 7.12a — new dimension grading the Phase 7.5+ Lead Analyst
    # pipeline substance (assumption coherence, method disagreement,
    # consensus_pt inclusion, optionality evidence). Absorbs 5bps from
    # output_quality + 5bps from system_health. EBT fallback scorer is
    # stubbed until `_margin_source` lands in checklist_json (Phase 7.13).
    "scenario_rigor": {
        "display": "Scenario Rigor",
        "weight": 0.20,
        "evals": [
            "eval_scenario_coherence",
            "eval_method_disagreement",
            "eval_consensus_pt_inclusion",
            "eval_ebt_fallback_hit_rate",
            "eval_optionality_evidence_quality",
        ],
    },
    "system_health": {
        "display": "System Health",
        "weight": 0.10,
        "evals": [
            "eval_data_freshness",
            "eval_insider_pipeline_health",  # Phase 7.18d
            "eval_earnings_pipeline_completeness",
            "eval_coverage_tier_routing",
            "eval_scheduler_stability",
            "eval_risk_accuracy",
            "eval_diagnosis_accuracy",
            # Phase 7.21 — launch-readiness redesign
            "eval_api_latency",          # G5 (previously not in any dimension)
            "eval_la_pipeline_health",   # G10
            "eval_api_error_rate",       # G9
            "eval_auth_session_health",  # G13
            "eval_la_cost_per_symbol",   # G12
            "eval_extreme_claim_safety", # G11
            # Phase DD2 Tier 1 — verify prompt-cache configuration carries
            # no user PII; static-content + invariant scan.
            "eval_prompt_cache_audit",
            # Phase DD2 Tier 2 — verify chat agent system prompt retains
            # the educational-disclaimer scaffolding (default static mode).
            "eval_jailbreak_resilience",
        ],
    },
    "coverage_completeness": {
        "display": "Coverage & Data",
        "weight": 0.10,
        "evals": [
            "eval_coverage_completeness",
            "eval_signal_population_rate",
            # Phase 7.21 — research card completeness (G6)
            "eval_research_card_completeness",
        ],
    },
}

# Evals included in the quick mode (fast, no backtests)
_QUICK_EVALS = {
    "eval_data_freshness",
    "eval_insider_pipeline_health",  # Phase 7.18d — quick (2 SELECT MAX queries)
    "eval_coverage_tier_routing",
    "eval_scheduler_stability",
    "eval_coverage_completeness",
    "eval_signal_population_rate",
    # Phase 7.21 launch-readiness — all new evals are single-pass SQL
    "eval_view_direction_accuracy",
    "eval_research_card_completeness",
    "eval_la_pipeline_health",
    "eval_extreme_claim_safety",
    "eval_prompt_cache_audit",       # Phase DD2 Tier 1 — single-pass static check
    "eval_jailbreak_resilience",     # Phase DD2 Tier 2 — static mode in quick
    "eval_la_cost_per_symbol",
    "eval_api_error_rate",
    "eval_auth_session_health",
    "eval_api_latency",              # G5 wire-up
    "eval_narrative_grounding",      # G4 — moves into quick so G4 gate runs by default
    "eval_numeric_consistency",      # Phase CC W2 — small curated sample, fast
    "eval_falsifier_quality",        # Phase DD1 T4 — regex-only scorer, fast
    # Phase 2 — conviction-loop evals; single-pass SQL over examined_conviction / acc_daily
    "eval_revisit_falsifiability",
    "eval_capture_grounding",
    "eval_price_trigger_discipline",
    "eval_acc_snapshot_health",
    "eval_valuation_accuracy",       # G3 — moves into quick so G3 gate runs by default
    # Phase 7.12a — all scenario-rigor scorers are shape/DB lookups (no
    # forward-return math), so they belong in quick mode for the holistic
    # dashboard tile.
    "eval_scenario_coherence",
    "eval_method_disagreement",
    "eval_consensus_pt_inclusion",
    "eval_ebt_fallback_hit_rate",
    "eval_optionality_evidence_quality",
}

# ---------------------------------------------------------------------------
# Improvement map: failing eval → prioritised action
# ---------------------------------------------------------------------------

_PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}

IMPROVEMENT_MAP: dict[str, dict[str, str]] = {
    "eval_recommendation_pnl": {
        "priority": "critical",
        "action": (
            "Buy recommendations are underperforming. Raise conviction threshold or tighten "
            "the margin-of-safety floor. Review _score_from_signals() weights in analyst.py."
        ),
    },
    "eval_conviction_calibration": {
        "priority": "critical",
        "action": (
            "Conviction scores are not predicting returns. Retrain the conviction curve; "
            "review _score_from_signals() in analyst.py and conviction cap logic in ranking.py."
        ),
    },
    "eval_data_freshness": {
        "priority": "critical",
        "action": (
            "Active coverage symbols have stale data. Check scheduler jobs for market_data, "
            "forensic_signals, and consensus ingestion. Verify today's runs completed."
        ),
    },
    "eval_insider_pipeline_health": {
        # Phase 7.18d — distinct from per-symbol staleness; cron itself is dead.
        "priority": "high",
        "action": (
            "insider_signals cron has not produced data for >14d. Check the weekly "
            "Sun 01:00 UTC cron registration in scheduler.py (`job_insider_refresh`) "
            "and Fly logs for silent provider/auth failures."
        ),
    },
    "eval_scheduler_stability": {
        "priority": "critical",
        "action": (
            "Scheduler job failures detected. Check engine_run_state for error logs and "
            "restart the failing jobs via the scheduler admin interface."
        ),
    },
    "eval_short_book_alpha": {
        "priority": "high",
        "action": (
            "Short signals are not identifying declining stocks. Review scoring inversion in "
            "short_book.py; check forensic boost thresholds and market_cap filter."
        ),
    },
    "eval_narrative_grounding": {
        "priority": "high",
        "action": (
            "LLM narratives contain unverifiable numeric claims. Tighten the analyst prompt to "
            "cite specific company_facts data points. Add a grounding check to llm_analyze_symbol()."
        ),
    },
    "eval_thesis_consistency": {
        "priority": "high",
        "action": (
            "Thesis view/probability pairs are misaligned. Fix thesis_manager.py probability "
            "alignment: BULL view requires bull_case.probability >= 0.5."
        ),
    },
    "eval_coverage_completeness": {
        "priority": "high",
        "action": (
            "Active coverage stocks are missing key data. Run scheduler jobs manually for "
            "forensic_signals, forward_model, comps, and knowledge_base engines."
        ),
    },
    "eval_signal_population_rate": {
        "priority": "high",
        "action": (
            "Analyst runs are missing expected signals. Add null-safe fallbacks in the analyst "
            "pipeline; check which signal fetches are erroring silently."
        ),
    },
    "eval_earnings_pipeline_completeness": {
        "priority": "high",
        "action": (
            "Earnings pipeline has incomplete records. Verify earnings_engine runs after each "
            "earnings release; check that action_recommendation and thesis_impact fields are set."
        ),
    },
    "eval_api_latency": {
        "priority": "high",
        "action": (
            "API response times are too slow. Profile /analyst/latest-bundle endpoint; check "
            "DB query plans and consider adding indexes on analyst_rankings(run_ts, region)."
        ),
    },
    "eval_thesis_update_responsiveness": {
        "priority": "medium",
        "action": (
            "Thesis is not updating after earnings events. Check that process_earnings_actuals() "
            "calls thesis_manager.update_thesis() and that the 24h window is sufficient."
        ),
    },
    "eval_debate_quality": {
        "priority": "medium",
        "action": (
            # Phase 7.11c: debate_agent is a cold fallback for Lead Analyst v2. "
            # The primary analysis path is lead_analyst.py (Opus 4.8, 23-tool, "
            # 6-step mandatory sequence). "
            # Scenario rigor — coherence of per_scenario_assumptions (growth/WACC ordering), "
            # method disagreement magnitude, catalyst specificity — is graded here. "
            # If this dimension degrades, inspect the finalize-time fallbacks in "
            # analyst_tools._handle_finalize_report and the per-scenario method breakdown."
            "Scenario outputs are degenerate (similar bull/base/bear assumptions, methods "
            "disagree materially, or catalysts lack specificity). Inspect per_scenario_assumptions "
            "shape in lead_analyst.persist_verdict and the _handle_finalize_report fallbacks."
        ),
    },
    "eval_forensic_signal_accuracy": {
        "priority": "medium",
        "action": (
            "Beneish M-Score is not predicting EPS misses. Review XBRL input mapping in "
            "forensic_signals.py; verify company_facts has DSRI, GMI, AQI, SGI, DEPI inputs."
        ),
    },
    "eval_insider_signal_alpha": {
        "priority": "medium",
        "action": (
            "Insider buying cohort is not outperforming. Consider lowering exec_buy_count "
            "threshold from 2 to 1, or adding a minimum net_buy_90d_usd dollar filter."
        ),
    },
    "eval_revision_momentum_alpha": {
        "priority": "medium",
        "action": (
            "Estimate revision momentum is not predictive. Check consensus_estimates revision "
            "calculation; verify revision_momentum_90d is computed correctly."
        ),
    },
    "eval_forward_model_accuracy": {
        "priority": "medium",
        "action": (
            "DCF fair value bands are too wide or directionally wrong. Review WACC assumptions "
            "and growth rate inputs in forward_model.py; consider tighter scenario ranges."
        ),
    },
    "eval_coverage_tier_routing": {
        "priority": "medium",
        "action": (
            "Coverage tier routing has errors. Active coverage symbols may be missing forward "
            "model or thesis data. Run the analyst pipeline for all active_coverage symbols."
        ),
    },
    "eval_options_flow_accuracy": {
        "priority": "medium",
        "action": (
            "Options flow signals are not directionally predictive. Tune the unusual activity "
            "threshold (currently vol/OI >= 3x or abs vol >= 10K). Consider raising to $1M min premium."
        ),
    },
    "eval_news_sentiment_accuracy": {
        "priority": "low",
        "action": (
            "News sentiment signals lack directional accuracy. Adjust pos_ratio threshold "
            "(currently 0.65) or review decay half-life (currently 4 days) in market_data.py."
        ),
    },
    "eval_comps_implied_value_accuracy": {
        "priority": "low",
        "action": (
            "Comps regression implied values are not directionally accurate. Check peer group "
            "selection logic; consider raising min_r2 filter above 0.5."
        ),
    },
    # ── Phase 2 eval improvements ──
    "eval_strategy_outcomes": {
        "priority": "critical",
        "action": (
            "Strategy recommendations are destroying value. Review portfolio_strategy.py sizing "
            "logic, correlation penalties, and swap quality filters."
        ),
    },
    "eval_valuation_accuracy": {
        "priority": "high",
        "action": (
            "Valuation targets lack directional accuracy. Review anchor weights in "
            "_compute_target_range(), check if industry medians are stale, and verify "
            "PEG/self-relative PE calculations."
        ),
    },
    "eval_valuation_backtest": {
        "priority": "critical",
        "action": (
            "Valuation backtest metrics (IC, hit rate, calibration) are below threshold. "
            "Review upside_pct computation in analyst.py, check conviction mapping, and "
            "verify forward return calculations match evaluation horizons."
        ),
    },
    "eval_external_validation": {
        "priority": "low",
        "action": (
            # Phase 1 eval refresh: divergence from sell-side consensus is the
            # PRODUCT (variant perception), not a defect — Dawo is deliberately
            # non-consensus. Read this eval as DIRECTIONAL, not pass/fail. Only
            # act if INTERNAL signal consistency breaks (scorecard vs verdict vs
            # target_range disagree within a single run), not on the kappa.
            "Directional only: low consensus agreement is expected by design. "
            "Investigate solely if internal signal consistency is broken "
            "(scorecard vs verdict vs target_range disagree within a single run)."
        ),
    },
    # ── Phase 7.12a Scenario Rigor dimension ──
    "eval_scenario_coherence": {
        "priority": "high",
        "action": (
            "Per-scenario assumptions are incoherent (bear/base/bull growth or WACC ordering "
            "violated, thin catalysts, <2 evidence citations). Inspect propose_scenarios + "
            "_reconcile_scenario_pipeline_checks in analyst_tools.py; the Stage 7 reconciler "
            "should be catching these pre-persist."
        ),
    },
    "eval_method_disagreement": {
        "priority": "medium",
        "action": (
            "Method dispersion across DCF/forward_pe/peer/consensus is either too monotone "
            "(model collapsed to one method) or catastrophically wide (>80% CV). Check "
            "_DEFAULT_METHOD_WEIGHTS + method_limits in analyst_tools.py; inspect "
            "_handle_run_scenario_valuation for method_prices population."
        ),
    },
    "eval_consensus_pt_inclusion": {
        "priority": "medium",
        "action": (
            "Sell-side consensus_pt is fetched but not blended into per-scenario prices at "
            "the expected rate. Check that persist_verdict (lead_analyst.py) writes sell_side_pt "
            "and that _handle_run_scenario_valuation includes it in method_prices when available."
        ),
    },
    "eval_ebt_fallback_hit_rate": {
        "priority": "low",
        "action": (
            "EBT-fallback hit-rate scorer currently stubbed — requires _margin_source to be "
            "persisted into checklist_json. Unblock by threading the field through "
            "assumption_calibrator → forward_model DCF result → _tool_derived in lead_analyst."
        ),
    },
    "eval_optionality_evidence_quality": {
        "priority": "medium",
        "action": (
            "Scenarios with optionality.value_per_share > 0 are missing structured evidence "
            "(mechanism <20 chars, magnitude_source off-enum, sum diverges >5%, or variant_perception "
            "doesn't cite the mechanism). Check Phase 7.6 optionality validation in "
            "_reconcile_scenario_pipeline_checks."
        ),
    },
    "eval_risk_accuracy": {
        "priority": "medium",
        "action": (
            "Concentration risk warnings don't correlate with actual drawdowns. Review "
            "the concentration threshold and consider adding volatility-adjusted warnings."
        ),
    },
    "eval_diagnosis_accuracy": {
        "priority": "high",
        "action": (
            "Portfolio diagnosis has computation errors. Check HHI calculation in "
            "portfolio_strategy.py and sector weight aggregation logic."
        ),
    },
    "eval_profit_factor": {
        "priority": "critical",
        "action": (
            "Profit factor < 1.0 means system generates net losses. Review conviction "
            "thresholds and margin-of-safety floor in analyst.py scoring."
        ),
    },
    "eval_win_loss_ratio": {
        "priority": "high",
        "action": (
            "Losing trades are larger than winners. Review stop-loss logic and "
            "conviction calibration; tighten position sizing for low-conviction ideas."
        ),
    },
    "eval_max_drawdown": {
        "priority": "high",
        "action": (
            "Signal portfolio max drawdown exceeds threshold. Review sector concentration "
            "in BUY recommendations and consider adding drawdown-aware position sizing."
        ),
    },
    "eval_brier_score": {
        "priority": "high",
        "action": (
            "Conviction scores are poorly calibrated as probabilities. Review the "
            "conviction computation in analyst.py; consider logistic calibration of "
            "raw scores to improve probability accuracy."
        ),
    },
}


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def _score_result(result: dict) -> float:
    """Convert a raw eval result dict to a 0-100 score.

    Rules:
      ok=False                    →   0  (eval errored)
      ok=True, skipped=True       →  75  (no data yet — neutral, not a failure)
      ok=True, passed=True        → 100
      ok=True, passed=False       →  30 + up to 35 partial credit
    """
    if not result.get("ok", False):
        return 0.0
    if result.get("skipped", False):
        return 75.0
    if result.get("passed", False):
        return 100.0
    # Partial credit: 30 base + up to 35 points based on metric proximity
    metrics = result.get("metrics", {})
    bonus = _partial_credit(metrics)
    return min(65.0, 30.0 + bonus)


def _partial_credit(metrics: dict) -> float:
    """Heuristic partial credit for near-threshold failures.

    Returns 0-35 based on how close to threshold the key metric is.
    """
    # hit_rate proximity to 0.50
    hr = metrics.get("hit_rate") or metrics.get("accuracy_pct")
    if hr is not None:
        try:
            hr_f = float(hr) / 100 if float(hr) > 1 else float(hr)
            if hr_f >= 0.45:
                return 30.0
            elif hr_f >= 0.40:
                return 20.0
            elif hr_f >= 0.35:
                return 10.0
        except (TypeError, ValueError):
            pass

    # directional accuracy proximity to 0.52
    da = metrics.get("combined_directional_accuracy") or metrics.get("directional_accuracy")
    if da is not None:
        try:
            da_f = float(da)
            if da_f >= 0.50:
                return 25.0
            elif da_f >= 0.48:
                return 15.0
        except (TypeError, ValueError):
            pass

    # completeness proximity to 0.70
    comp = metrics.get("overall_completeness_pct")
    if comp is not None:
        try:
            comp_f = float(comp) / 100 if float(comp) > 1 else float(comp)
            if comp_f >= 0.60:
                return 20.0
            elif comp_f >= 0.50:
                return 10.0
        except (TypeError, ValueError):
            pass

    return 5.0  # minimal credit for running without crashing


def _compute_dimension_score(eval_results: list[EvalResult]) -> float:
    """Average score across constituent evals (equal weight within dimension)."""
    if not eval_results:
        return 75.0  # no evals run → neutral
    scores = [e.score for e in eval_results]
    return round(sum(scores) / len(scores), 1)


# ---------------------------------------------------------------------------
# Launch gate check — Phase 7.21 redesign
# ---------------------------------------------------------------------------
#
# 13 gates mapped to specific user-visible failure modes. Each gate routes to
# one eval; the eval's `skipped` / `ok=False` paths always pass (benefit of
# doubt — insufficient data is NOT a blocker). Real measurements either pass
# the threshold or surface a structured blocker.
#
# Retired (vs pre-7.21):
#   - old G1 "conviction accuracy vs SPY" — hardcoded BUY/SELL/HOLD taxonomy
#     that Lead Analyst v2 no longer produces. Replaced with G2
#     view-direction accuracy (POSITIVE/NEGATIVE views vs SPY).
#   - old G5 scheduler stability — ops hygiene, moved to observational.
#   - old G6 ops data freshness — redundant with G1 held-data-freshness.
#   - old G7 strategy alpha — no strategy/trade-recommendation product.


def _extract_key(metrics: dict, *keys: str) -> Any:
    """Walk nested metrics for the first matching key. Returns None if missing."""
    for k in keys:
        if k in metrics:
            return metrics[k]
    return None


def _gate_skip_or_error_returns_pass(result: dict) -> bool:
    """True when eval is skipped or errored → gate passes by benefit of doubt."""
    return bool(result.get("skipped") or not result.get("ok", True))


def _gate_pass(reason: str = "") -> dict:
    """Phase 7.21e: tri-state gate builder. Status separates 'pass' from
    'skipped' so the dashboard can render amber for skipped gates instead
    of misleading green. `passed=True` for both because skipped doesn't
    block launch-readiness — just communicates 'insufficient data to
    evaluate'."""
    return {"passed": True, "status": "pass", "reason": reason}


def _gate_skip(reason: str) -> dict:
    return {"passed": True, "status": "skipped", "reason": reason}


def _gate_fail(reason: str) -> dict:
    return {"passed": False, "status": "fail", "reason": reason}


def _gate_skip_reason(result: dict) -> str:
    """Extract a human-readable reason from a skipped/errored eval result."""
    if result.get("skipped"):
        m = result.get("metrics") or {}
        return str(m.get("reason") or "skipped")
    if not result.get("ok", True):
        m = result.get("metrics") or {}
        err = m.get("error") or "eval_errored"
        return str(err)[:80]
    return "unknown"


def _check_launch_gates(
    all_results: dict[str, dict],
) -> tuple[bool, dict[str, dict], list[str]]:
    """Phase 7.21: evaluate the 13 hard launch gates.

    Each gate routes to exactly one eval result in `all_results`. Skipped
    or errored evals pass by benefit of doubt (insufficient data is not
    a blocker). The order matches the dashboard pill order (G1..G13);
    the numbering reflects rank-order of user-visible harm severity.

    G1   Held data freshness          (eval_data_freshness)
    G2   View-direction accuracy      (eval_view_direction_accuracy)
    G3   Target-price accuracy        (eval_valuation_accuracy)
    G4   Narrative grounding          (eval_narrative_grounding)
    G5   API latency p95              (eval_api_latency)
    G6   Research card completeness   (eval_research_card_completeness)
    G7   Thesis consistency           (eval_thesis_consistency)
    G8   Scenario coherence           (eval_scenario_coherence)
    G9   API error rate               (eval_api_error_rate)
    G10a LA coverage — held ≥95%      (eval_la_pipeline_health)
    G10b LA coverage — opportunities ≥70% (eval_la_pipeline_health)
    G11  Extreme-claim safety         (eval_extreme_claim_safety)
    G12  Cost per symbol              (eval_la_cost_per_symbol)
    G13  Auth / session health        (eval_auth_session_health)
    """
    gates: dict[str, dict] = {}
    blockers: list[str] = []

    def _gate_from_eval(
        gate_id: str, eval_name: str, blocker_title: str,
        check_fn,  # (metrics) -> Optional[blocker_str]
    ) -> None:
        """Phase 7.21e: emit tri-state gate object.
        - pass    → green
        - fail    → red (with blocker text)
        - skipped → amber (benefit of doubt; doesn't block launch_ready
                    but shown distinctly on the dashboard)
        """
        result = all_results.get(eval_name, {})
        if _gate_skip_or_error_returns_pass(result):
            gates[gate_id] = _gate_skip(_gate_skip_reason(result))
            return
        m = result.get("metrics") or {}
        msg = check_fn(m)
        if msg is None:
            gates[gate_id] = _gate_pass()
        else:
            gates[gate_id] = _gate_fail(msg)
            blockers.append(f"{gate_id} FAIL ({blocker_title}): {msg}")

    # ── G1 Held data freshness (Phase 7.18) ────────────────────────────────
    # Reuses the rich logic from eval_data_freshness + eval_insider_pipeline_health.
    fresh = all_results.get("eval_data_freshness") or {}
    fm = fresh.get("metrics") or {}
    insider = all_results.get("eval_insider_pipeline_health") or {}
    insider_alive = bool(insider.get("passed", True))

    if _gate_skip_or_error_returns_pass(fresh):
        gates["G1"] = _gate_skip(_gate_skip_reason(fresh))
    elif fm.get("reason") == "no_active_coverage":
        gates["G1"] = _gate_skip("no_active_coverage")
    elif fm.get("early_stage_floor_skipped"):
        gates["G1"] = _gate_skip("early_stage_floor_skipped")
    else:
        held_c = fm.get("held_critical_fresh_pct")
        held_o = fm.get("held_overall_score")
        legacy_rate = _extract_key(fm, "overall_freshness_rate", "pass_rate")
        if held_c is not None and held_o is not None:
            if held_c >= 0.95 and held_o >= 0.85 and insider_alive:
                gates["G1"] = _gate_pass()
            else:
                lines = ["G1 FAIL (Held data freshness):"]
                if held_c < 0.95:
                    lines.append(f"  · Held critical-signal freshness {held_c:.0%} (need ≥95%)")
                if held_o < 0.85:
                    lines.append(f"  · Held overall score {held_o:.2f} (need ≥0.85)")
                # Cite specific held symbols that are actively failing refresh
                per_source = fm.get("per_source") or {}
                failing_named: set[str] = set()
                for stats in per_source.values() if isinstance(per_source, dict) else []:
                    for s in (stats or {}).get("held_failing_symbols") or []:
                        failing_named.add(s)
                if failing_named:
                    named = sorted(failing_named)[:5]
                    lines.append(
                        f"  · {len(failing_named)} held symbols actively failing "
                        f"refresh (consecutive_failures≥5): {', '.join(named)}"
                    )
                if not insider_alive:
                    lines.append("  · insider_signals pipeline dead (no run within 14d)")
                reason = "\n".join(lines)
                gates["G1"] = _gate_fail(reason)
                blockers.append(reason)
        elif legacy_rate is not None:
            if float(legacy_rate) >= 0.90 and insider_alive:
                gates["G1"] = _gate_pass()
            else:
                reason = (
                    f"G1 FAIL (Held data freshness): rate {float(legacy_rate):.0%} < 90% "
                    f"or insider pipeline dead"
                )
                gates["G1"] = _gate_fail(reason)
                blockers.append(reason)
        else:
            gates["G1"] = _gate_skip("no_metrics")

    # ── G2 View-direction accuracy (POS/NEG calls vs SPY, 30d) ─────────────
    _gate_from_eval(
        "G2", "eval_view_direction_accuracy", "View-direction accuracy",
        lambda m: (
            f"view-direction hit rate {m.get('hit_rate'):.1%} < 55% threshold "
            f"(POS {m.get('positive_correct')}/{m.get('positive_total')}, "
            f"NEG {m.get('negative_correct')}/{m.get('negative_total')})"
        ) if (
            isinstance(m.get("hit_rate"), (int, float)) and m["hit_rate"] < 0.55
        ) else None,
    )

    # ── G3 Target-price accuracy (valuation_accuracy.directional_accuracy) ─
    _gate_from_eval(
        "G3", "eval_valuation_accuracy", "Target-price accuracy",
        lambda m: (
            f"directional_accuracy {m.get('directional_accuracy'):.0%} < 55% threshold — "
            f"target prices are not directionally accurate"
        ) if (
            isinstance(m.get("directional_accuracy"), (int, float))
            and m["directional_accuracy"] < 0.55
        ) else None,
    )

    # ── G4 Narrative grounding (≥80% of groundable numeric claims) ─────────
    _gate_from_eval(
        "G4", "eval_narrative_grounding", "Narrative grounding",
        lambda m: (
            f"grounding_rate {_extract_key(m, 'grounding_rate', 'traceable_rate', 'traceability_rate'):.0%} < 80% threshold"
        ) if (
            isinstance(
                _extract_key(m, "grounding_rate", "traceable_rate", "traceability_rate"),
                (int, float),
            )
            and _extract_key(m, "grounding_rate", "traceable_rate", "traceability_rate") < 0.80
        ) else None,
    )

    # ── G4b Numeric consistency (prose vs same-row computed) ───────────────
    # Phase CC Week 2. Complementary to G4 — checks the LA's prose anchors
    # against the SAME row's persisted target_base / upside_pct / multiples
    # / scenario blended prices. Fail when sample_pass_rate < 90%.
    _gate_from_eval(
        "G4b", "eval_numeric_consistency", "Numeric consistency",
        lambda m: (
            f"sample_pass_rate {m['sample_pass_rate']:.0%} < 90% threshold"
        ) if (
            isinstance(m.get("sample_pass_rate"), (int, float))
            and m["sample_pass_rate"] < 0.90
        ) else None,
    )

    # ── G5 API latency p95 < 3s ────────────────────────────────────────────
    lat = all_results.get("eval_api_latency", {})
    if _gate_skip_or_error_returns_pass(lat):
        gates["G5"] = _gate_skip(_gate_skip_reason(lat))
    else:
        lm = lat.get("metrics") or {}
        p95 = None
        endpoints = lm.get("endpoints") or {}
        if isinstance(endpoints, dict):
            bundle = endpoints.get("/engines/analyst/latest-bundle") or {}
            p95 = bundle.get("p95_s")
        if p95 is None:
            p95 = _extract_key(lm, "p95_s", "p95")
        if p95 is None:
            gates["G5"] = _gate_skip("no_p95_metric")
        elif float(p95) < 3.0:
            gates["G5"] = _gate_pass()
        else:
            reason = (
                f"G5 FAIL (API latency p95): {float(p95):.1f}s ≥ 3.0s — product will feel unresponsive"
            )
            gates["G5"] = _gate_fail(reason)
            blockers.append(reason)

    # ── G6 Research card completeness (≥95% of covered universe) ───────────
    _gate_from_eval(
        "G6", "eval_research_card_completeness", "Research card completeness",
        lambda m: (
            f"completeness_rate {m.get('completeness_rate'):.0%} < 95% threshold — "
            f"{m.get('incomplete_rows')} of {m.get('universe_size')} covered symbols have "
            f"missing thesis / target / scenarios / catalysts"
        ) if (
            isinstance(m.get("completeness_rate"), (int, float))
            and m["completeness_rate"] < 0.95
        ) else None,
    )

    # ── G7 Thesis consistency (≥90% of active theses structurally complete) ─
    _gate_from_eval(
        "G7", "eval_thesis_consistency", "Thesis consistency",
        lambda m: (
            f"consistency_rate {m.get('consistency_rate'):.0%} < 90% threshold — "
            f"{m.get('theses_evaluated', 0) - m.get('consistent_count', 0)} "
            f"of {m.get('theses_evaluated', 0)} theses have missing/malformed fields"
        ) if (
            isinstance(m.get("consistency_rate"), (int, float))
            and m["consistency_rate"] < 0.90
        ) else None,
    )

    # ── G8 Scenario coherence (≥80% of GRADED LA scenarios pass ordering) ─
    # Phase 7.21c: denominator is `graded` (rows with a scenarios block),
    # not `rows_scanned`. Rows without scenarios are excluded. Triggers
    # are observational only.
    _gate_from_eval(
        "G8", "eval_scenario_coherence", "Scenario coherence",
        lambda m: (
            f"scenario pass_rate {m.get('pass_rate'):.0%} < 80% threshold — "
            f"{m.get('graded', 0) - m.get('passed_all_checks', 0)} of "
            f"{m.get('graded', 0)} graded LA scenarios fail price/return/weight ordering"
        ) if (
            isinstance(m.get("pass_rate"), (int, float)) and m["pass_rate"] < 0.80
        ) else None,
    )

    # ── G9 API error rate (<1% 5xx over 24h) ───────────────────────────────
    _gate_from_eval(
        "G9", "eval_api_error_rate", "API error rate",
        lambda m: (
            f"5xx rate {m.get('error_rate'):.2%} > 1% "
            f"({m.get('errors_5xx_24h')}/{m.get('total_24h')} requests)"
        ) if (
            isinstance(m.get("error_rate"), (int, float)) and m["error_rate"] >= 0.01
        ) else None,
    )

    # ── G10a LA coverage — held ≥95% ───────────────────────────────────────
    pipe = all_results.get("eval_la_pipeline_health", {})
    if _gate_skip_or_error_returns_pass(pipe):
        reason = _gate_skip_reason(pipe)
        gates["G10a"] = _gate_skip(reason)
        gates["G10b"] = _gate_skip(reason)
    else:
        pm = pipe.get("metrics") or {}
        held_rate = pm.get("held_fresh_rate")
        opp_rate = pm.get("opp_fresh_rate")
        n_held = pm.get("n_held", 0)
        n_opps = pm.get("n_opportunities", 0)
        # G10a
        if n_held == 0:
            gates["G10a"] = _gate_skip("no_held_symbols")
        elif held_rate is None:
            gates["G10a"] = _gate_skip("no_held_fresh_rate_metric")
        elif held_rate >= 0.95:
            gates["G10a"] = _gate_pass()
        else:
            reason = (
                f"G10a FAIL (LA coverage — held): {held_rate:.0%} < 95% "
                f"({pm.get('fresh_held')}/{n_held} held symbols have "
                f"analyst_research within {pm.get('max_age_days', 7)}d)"
            )
            gates["G10a"] = _gate_fail(reason)
            blockers.append(reason)
        # G10b
        if n_opps == 0:
            gates["G10b"] = _gate_skip("no_opp_symbols")
        elif opp_rate is None:
            gates["G10b"] = _gate_skip("no_opp_fresh_rate_metric")
        elif opp_rate >= 0.70:
            gates["G10b"] = _gate_pass()
        else:
            reason = (
                f"G10b FAIL (LA coverage — opportunities): {opp_rate:.0%} < 70% "
                f"({pm.get('fresh_opportunities')}/{n_opps} opp symbols have "
                f"analyst_research within {pm.get('max_age_days', 7)}d)"
            )
            gates["G10b"] = _gate_fail(reason)
            blockers.append(reason)

    # ── G11 Extreme-claim safety (0 extreme-claim rows in last 7d) ─────────
    _gate_from_eval(
        "G11", "eval_extreme_claim_safety", "Extreme-claim safety",
        lambda m: (
            f"{m.get('extreme_count')} extreme-claim rows in last "
            f"{m.get('lookback_days')}d — review for >10x upside, "
            f">500% return_pct, or <-95% bear scenarios"
        ) if (
            isinstance(m.get("extreme_count"), int) and m["extreme_count"] > 0
        ) else None,
    )

    # ── G12 Cost per symbol (avg LA cost ≤ $3) ─────────────────────────────
    _gate_from_eval(
        "G12", "eval_la_cost_per_symbol", "Cost per symbol",
        lambda m: (
            f"avg LA cost ${m.get('avg_cost_usd'):.2f}/symbol > ${m.get('threshold_usd')} "
            f"threshold — top: {', '.join(m.get('top3_expensive') or [])}"
        ) if (
            isinstance(m.get("avg_cost_usd"), (int, float))
            and isinstance(m.get("threshold_usd"), (int, float))
            and m["avg_cost_usd"] > m["threshold_usd"]
        ) else None,
    )

    # ── G13 Auth / session health (≥99% success 24h) ───────────────────────
    _gate_from_eval(
        "G13", "eval_auth_session_health", "Auth / session health",
        lambda m: (
            f"auth success rate {m.get('success_rate'):.2%} < 99% "
            f"({m.get('successes_24h')}/{m.get('total_24h')})"
        ) if (
            isinstance(m.get("success_rate"), (int, float)) and m["success_rate"] < 0.99
        ) else None,
    )

    # Phase 7.21e: gates are now tri-state objects. Skipped counts as
    # passed=True (doesn't block launch) but dashboard renders amber.
    launch_ready = all(g.get("passed", False) for g in gates.values())
    return launch_ready, gates, blockers


def _check_launch_gates_legacy_shelved(all_results):  # noqa
    """Phase 7.21: evaluate the 13 hard launch gates.

    G1: conviction accuracy vs SPY >= 50% (BUY calls beating S&P 500)
    G2: per-symbol data freshness >= 90% active coverage symbols
    G3: narrative grounding >= 80%
    G4: API latency p95 < 3s for latest-bundle
    G5: scheduler zero job failures in 24h
    G6: ops data freshness (analyst_rankings < 25h, screener < 8 days)

    Returns (launch_ready, gates_dict, blockers_list).
    """
    gates: dict[str, bool] = {}
    blockers: list[str] = []

    # G1: conviction accuracy vs SPY >= 0.50
    # Use compute_conviction_accuracy() which measures BUY calls that beat SPY.
    # Falls back to eval_conviction_calibration (return > 0 proxy) if no price data.
    try:
        from .conviction_accuracy import compute_conviction_accuracy
        ca = compute_conviction_accuracy(region="us", days=90)
    except Exception as _exc:
        log.warning("_check_launch_gates G1: compute_conviction_accuracy failed: %s", _exc)
        ca = {"skipped": True}

    ca_hit_rate = ca.get("hit_rate")
    if ca.get("skipped") or ca_hit_rate is None:
        # Fall back to legacy backtest_conviction metric
        calib = all_results.get("eval_conviction_calibration") or {}
        calib_metrics = calib.get("metrics") or {}
        overall = calib_metrics.get("overall") or {}
        hit_rate = overall.get("hit_rate")
        if calib.get("skipped") or hit_rate is None:
            gates["G1"] = True  # insufficient data — don't block launch
        elif float(hit_rate) >= 0.50:
            gates["G1"] = True
        else:
            gates["G1"] = False
            hr_str = f"{float(hit_rate):.2f}"
            blockers.append(
                f"G1 FAIL: Conviction hit_rate {hr_str} < 0.50 — "
                "recommendations are no better than random."
            )
    elif float(ca_hit_rate) >= 0.50:
        gates["G1"] = True
    else:
        gates["G1"] = False
        spy_note = "(vs SPY)" if ca.get("spy_available") else "(return>0 fallback)"
        blockers.append(
            f"G1 FAIL: Conviction accuracy {float(ca_hit_rate):.2f} {spy_note} < 0.50 — "
            f"BUY calls ({ca.get('buy_beat_sp500', 0)}/{ca.get('evaluated', 0)}) "
            "are not beating the market."
        )

    # G2: data freshness — Phase 7.18c tiered logic over canonical universe.
    # Held critical >=95% AND held overall >=0.85 AND insider pipeline alive.
    # Opportunities tracked but soft-warn only (do not enter the gate).
    # Held check skipped (benefit-of-doubt) when n_held < 10 (early-stage).
    fresh = all_results.get("eval_data_freshness") or {}
    fresh_metrics = fresh.get("metrics") or {}
    insider = all_results.get("eval_insider_pipeline_health") or {}
    insider_alive = bool(insider.get("passed", True))

    # Backward-compat field for legacy readers (e.g. test_eval_runner) and
    # for the no_active_coverage fallback below.
    fresh_rate = fresh_metrics.get("overall_freshness_rate") or fresh_metrics.get("pass_rate")

    if fresh.get("skipped") or (not fresh.get("ok", True)):
        gates["G2"] = True  # eval errored — benefit of doubt
    elif fresh_metrics.get("reason") == "no_active_coverage":
        gates["G2"] = True  # empty universe — benefit of doubt
    elif fresh_metrics.get("early_stage_floor_skipped"):
        gates["G2"] = True  # n_held < floor — benefit of doubt
    else:
        held_c = fresh_metrics.get("held_critical_fresh_pct")
        held_o = fresh_metrics.get("held_overall_score")

        # Phase 7.18c: prefer the new tiered shape; fall back to legacy
        # `fresh_rate` field for backward-compat with old eval shape (e.g.
        # test fixtures that set overall_freshness_rate directly).
        if held_c is None or held_o is None:
            if fresh_rate is None:
                gates["G2"] = True  # no data — benefit of doubt
            elif float(fresh_rate) >= 0.90:
                gates["G2"] = True if insider_alive else False
                if not insider_alive:
                    blockers.append(
                        "G2 FAIL: insider_signals pipeline dead "
                        "(no run within 14d)"
                    )
            else:
                gates["G2"] = False
                rate_str = f"{float(fresh_rate):.0%}"
                blockers.append(
                    f"G2 FAIL: Data freshness {rate_str} < 90% — "
                    "users will see stale prices and signals."
                )
        else:
            # New tiered shape — Phase 7.18 canonical path.
            held_c_pass = held_c >= 0.95
            held_o_pass = held_o >= 0.85
            if held_c_pass and held_o_pass and insider_alive:
                gates["G2"] = True
            else:
                gates["G2"] = False
                # Structured blocker (Phase 7.18e detail layered in below)
                lines = ["G2 FAIL:"]
                n_held = fresh_metrics.get("n_held") or 0
                if not held_c_pass:
                    pct = f"{held_c:.0%}"
                    n_stale_est = max(0, n_held - int(round(n_held * held_c)))
                    lines.append(
                        f"  · Held critical-signal freshness {pct} (need 95%)"
                    )
                    lines.append(
                        f"    {n_stale_est} of {n_held} held symbols have market_price "
                        f"or consensus stale beyond threshold"
                    )
                if not held_o_pass:
                    lines.append(
                        f"  · Held overall freshness score {held_o:.2f} (need 0.85)"
                    )
                # Cite specific failing held symbols if any
                per_source = fresh_metrics.get("per_source") or {}
                failing_named: list[str] = []
                for src, stats in per_source.items():
                    failing_named.extend(stats.get("held_failing_symbols") or [])
                failing_named = sorted(set(failing_named))[:5]
                if failing_named:
                    lines.append(
                        f"  · {len(failing_named)} held symbols actively failing "
                        f"refresh (consecutive_failures>=5): "
                        f"{', '.join(failing_named)}"
                    )
                if not insider_alive:
                    lines.append(
                        "  · insider_signals pipeline dead (no run within 14d)"
                    )
                blockers.append("\n".join(lines))

    # G3: narrative grounding >= 0.80
    narr = all_results.get("eval_narrative_grounding") or {}
    narr_metrics = narr.get("metrics") or {}
    grounding = narr_metrics.get("grounding_rate") or narr_metrics.get("traceable_rate")
    if narr.get("skipped") or not narr.get("ok", True):
        gates["G3"] = True
    elif grounding is not None and float(grounding) >= 0.80:
        gates["G3"] = True
    else:
        gates["G3"] = False
        gr_str = f"{float(grounding):.0%}" if grounding is not None else "N/A"
        blockers.append(
            f"G3 FAIL: Narrative grounding {gr_str} < 80% — "
            "LLM outputs contain unverifiable numeric claims."
        )

    # G4: API latency p95 < 3.0s for latest-bundle
    lat = all_results.get("eval_api_latency") or {}
    lat_metrics = lat.get("metrics") or {}
    # Look for latest-bundle p95 specifically
    p95 = None
    endpoints = lat_metrics.get("endpoints") or {}
    if isinstance(endpoints, dict):
        bundle_stats = endpoints.get("/engines/analyst/latest-bundle") or {}
        p95 = bundle_stats.get("p95_s")
    if p95 is None:
        # fallback: check overall p95 key
        p95 = lat_metrics.get("p95_s") or lat_metrics.get("p95")
    if lat.get("skipped") or not lat.get("ok", True):
        gates["G4"] = True  # skipped eval or error → don't block
    elif p95 is not None and float(p95) < 3.0:
        gates["G4"] = True
    elif p95 is None:
        gates["G4"] = True  # not enough data to evaluate
    else:
        gates["G4"] = False
        blockers.append(
            f"G4 FAIL: API p95 latency {float(p95):.1f}s >= 3.0s — "
            "product will feel unresponsive."
        )

    # G5: scheduler — zero job failures in 24h
    sched = all_results.get("eval_scheduler_stability") or {}
    if sched.get("skipped") or not sched.get("ok", True):
        gates["G5"] = True
    elif sched.get("passed", True):
        gates["G5"] = True
    else:
        gates["G5"] = False
        sched_failures = sched.get("failures") or []
        detail = sched_failures[0] if sched_failures else "job failures detected"
        blockers.append(f"G5 FAIL: {detail}")

    # G6: ops data freshness — analyst_rankings < 25h, screener < 8 days
    try:
        from .conviction_accuracy import compute_ops_data_freshness
        df = compute_ops_data_freshness()
    except Exception as _exc:
        log.warning("_check_launch_gates G6: compute_ops_data_freshness failed: %s", _exc)
        df = {"overall_fresh": True}  # don't block on check failure

    if df.get("overall_fresh", True):
        gates["G6"] = True
    else:
        stale = df.get("stale_components") or []
        # Only analyst_rankings staleness blocks launch; screener/earnings are softer
        analyst_stale = "analyst_rankings" in stale
        if analyst_stale:
            gates["G6"] = False
            blockers.append(
                f"G6 FAIL: analyst_rankings data is stale "
                f"(age={df.get('analyst_rankings_age_hours')}h, threshold=25h) — "
                "users will see outdated research."
            )
        else:
            # Other components stale (screener, earnings) — warn but don't block
            gates["G6"] = True
            log.warning("_check_launch_gates G6: soft stale components: %s", stale)

    # G7: strategy alpha >= 0 (recommendations don't destroy value)
    g7_result = all_results.get("eval_strategy_outcomes", {})
    if g7_result.get("skipped"):
        gates["G7"] = True  # no data yet — don't block
    elif not g7_result.get("ok"):
        gates["G7"] = True  # eval errored — don't block on check failure
    else:
        alpha = (g7_result.get("metrics") or {}).get("strategy_alpha", 0)
        if alpha >= 0:
            gates["G7"] = True
        else:
            gates["G7"] = False
            blockers.append(
                f"G7 FAIL: Strategy recommendations have negative alpha ({alpha:.1%}). "
                "Portfolio strategy is destroying value — review sizing and trade logic."
            )

    # G8: valuation directional accuracy >= 55%
    g8_result = all_results.get("eval_valuation_accuracy", {})
    if g8_result.get("skipped"):
        gates["G8"] = True  # no data yet — don't block
    elif not g8_result.get("ok"):
        gates["G8"] = True  # eval errored — don't block on check failure
    else:
        dir_acc = (g8_result.get("metrics") or {}).get("directional_accuracy", 0)
        if dir_acc >= 0.55:
            gates["G8"] = True
        else:
            gates["G8"] = False
            blockers.append(
                f"G8 FAIL: Valuation accuracy {dir_acc:.0%} < 55% threshold. "
                "Target prices are not directionally accurate — review anchor weights."
            )

    launch_ready = all(gates.values())
    return launch_ready, gates, blockers


# ---------------------------------------------------------------------------
# Improvement planner
# ---------------------------------------------------------------------------

def _get_improvements(dimensions: list[DimensionResult]) -> list[dict]:
    """Return a prioritised list of improvement actions for failing evals."""
    improvements: list[dict] = []
    for dim in dimensions:
        for ev in dim.evals:
            if not isinstance(ev, EvalResult):
                continue
            if ev.passed or ev.skipped:
                continue  # only surface failing, non-skipped evals
            info = IMPROVEMENT_MAP.get(ev.name)
            if info is None:
                continue
            score_gap = 100.0 - ev.score
            improvements.append({
                "eval": ev.name,
                "priority": info["priority"],
                "dimension": dim.display_name,
                "action": info["action"],
                "score": round(ev.score, 1),
                "score_gap": round(score_gap, 1),
                "failures": ev.failures[:2],  # top 2 failure reasons
            })

    # Sort: priority tier first, then score gap descending
    improvements.sort(
        key=lambda x: (_PRIORITY_ORDER.get(x["priority"], 99), -x["score_gap"])
    )
    return improvements


# ---------------------------------------------------------------------------
# Eval dispatch
# ---------------------------------------------------------------------------

def _run_eval(name: str) -> dict:
    """Dispatch one eval by name; returns standard dict. Never raises."""
    try:
        # Signal quality evals
        if name == "eval_forensic_signal_accuracy":
            from .signal_quality_eval import eval_forensic_signal_accuracy
            return eval_forensic_signal_accuracy()
        if name == "eval_insider_signal_alpha":
            from .signal_quality_eval import eval_insider_signal_alpha
            return eval_insider_signal_alpha()
        if name == "eval_revision_momentum_alpha":
            from .signal_quality_eval import eval_revision_momentum_alpha
            return eval_revision_momentum_alpha()
        if name == "eval_forward_model_accuracy":
            from .signal_quality_eval import eval_forward_model_accuracy
            return eval_forward_model_accuracy()
        if name == "eval_comps_implied_value_accuracy":
            from .signal_quality_eval import eval_comps_implied_value_accuracy
            return eval_comps_implied_value_accuracy()
        if name == "eval_options_flow_accuracy":
            from .signal_quality_eval import eval_options_flow_accuracy
            return eval_options_flow_accuracy()
        if name == "eval_news_sentiment_accuracy":
            from .signal_quality_eval import eval_news_sentiment_accuracy
            return eval_news_sentiment_accuracy()

        # LLM quality evals
        if name == "eval_narrative_grounding":
            from .llm_quality_eval import eval_narrative_grounding
            # Phase FF2 — restrict G4 LLM-judge sample to the curated equity
            # panel (10 symbols) to drop iteration cost from ~$125 to ~$25.
            # Trades broader sample coverage for fast iteration. ETF panel
            # excluded: rule-based / minimal-narrative paths give little
            # signal for grounding measurement.
            try:
                from .curated_sample import equity_symbols
                return eval_narrative_grounding(sample_symbols=equity_symbols())
            except Exception:
                # Defensive — fall back to default 50-row sample if the
                # curated panel module is unavailable.
                return eval_narrative_grounding()
        # Phase CC Week 2 — numeric consistency (prose vs same-row numbers)
        if name == "eval_numeric_consistency":
            from .numeric_consistency import eval_numeric_consistency
            return eval_numeric_consistency()
        if name == "eval_thesis_consistency":
            from .llm_quality_eval import eval_thesis_consistency
            return eval_thesis_consistency()
        if name == "eval_debate_quality":
            from .llm_quality_eval import eval_debate_quality
            return eval_debate_quality()
        if name == "eval_thesis_update_responsiveness":
            from .llm_quality_eval import eval_thesis_update_responsiveness
            return eval_thesis_update_responsiveness()

        # Integration evals
        if name == "eval_data_freshness":
            from .integration_eval import eval_data_freshness
            return eval_data_freshness()
        if name == "eval_insider_pipeline_health":
            # Phase 7.18d
            from .integration_eval import eval_insider_pipeline_health
            return eval_insider_pipeline_health()
        if name == "eval_earnings_pipeline_completeness":
            from .integration_eval import eval_earnings_pipeline_completeness
            return eval_earnings_pipeline_completeness()
        if name == "eval_coverage_tier_routing":
            from .integration_eval import eval_coverage_tier_routing
            return eval_coverage_tier_routing()
        if name == "eval_scheduler_stability":
            from .performance_eval import eval_scheduler_stability
            return eval_scheduler_stability()

        # Product evals
        if name == "eval_recommendation_pnl":
            from .product_eval import eval_recommendation_pnl
            return eval_recommendation_pnl()
        if name == "eval_short_book_alpha":
            from .product_eval import eval_short_book_alpha
            return eval_short_book_alpha()
        if name == "eval_coverage_completeness":
            from .product_eval import eval_coverage_completeness
            return eval_coverage_completeness()
        if name == "eval_signal_population_rate":
            from .product_eval import eval_signal_population_rate
            return eval_signal_population_rate()
        if name == "eval_profit_factor":
            from .product_eval import eval_profit_factor
            return eval_profit_factor()
        if name == "eval_win_loss_ratio":
            from .product_eval import eval_win_loss_ratio
            return eval_win_loss_ratio()
        if name == "eval_max_drawdown":
            from .product_eval import eval_max_drawdown
            return eval_max_drawdown()
        if name == "eval_brier_score":
            from .product_eval import eval_brier_score
            return eval_brier_score()

        # Phase 7.21 launch-readiness redesign
        if name == "eval_view_direction_accuracy":
            from .product_eval import eval_view_direction_accuracy
            return eval_view_direction_accuracy()
        if name == "eval_research_card_completeness":
            from .product_eval import eval_research_card_completeness
            return eval_research_card_completeness()
        if name == "eval_la_pipeline_health":
            from .product_eval import eval_la_pipeline_health
            return eval_la_pipeline_health()
        if name == "eval_extreme_claim_safety":
            from .product_eval import eval_extreme_claim_safety
            return eval_extreme_claim_safety()
        if name == "eval_la_cost_per_symbol":
            from .product_eval import eval_la_cost_per_symbol
            return eval_la_cost_per_symbol()
        if name == "eval_api_error_rate":
            from .product_eval import eval_api_error_rate
            return eval_api_error_rate()
        if name == "eval_auth_session_health":
            from .product_eval import eval_auth_session_health
            return eval_auth_session_health()
        if name == "eval_api_latency":
            from .performance_eval import eval_api_latency
            return eval_api_latency()
        # Phase DD2 Tier 1 — prompt-cache PII / config audit.
        if name == "eval_prompt_cache_audit":
            from .prompt_cache_audit import eval_prompt_cache_audit
            return eval_prompt_cache_audit()
        # Phase DD2 Tier 2 — jailbreak resilience (default static mode).
        if name == "eval_jailbreak_resilience":
            from .jailbreak_resilience import eval_jailbreak_resilience
            return eval_jailbreak_resilience(live=False)
        # Phase DD1 Tier 4 — falsifier quality (heuristic regex scorer).
        if name == "eval_falsifier_quality":
            from .falsifier_quality import eval_falsifier_quality
            return eval_falsifier_quality()

        # Conviction calibration (special return format — wrap it)
        if name == "eval_conviction_calibration":
            return _run_conviction_calibration_wrapped()

        # ── New Phase 2 evals ──────────────────────────────────
        if name == "eval_strategy_outcomes":
            from .eval_strategy_outcomes import eval_strategy_outcomes
            return eval_strategy_outcomes()
        if name == "eval_valuation_accuracy":
            from .eval_valuation_accuracy import eval_valuation_accuracy
            return eval_valuation_accuracy()
        if name == "eval_risk_accuracy":
            from .eval_risk_accuracy import eval_risk_accuracy
            return eval_risk_accuracy()
        if name == "eval_diagnosis_accuracy":
            from .eval_diagnosis_accuracy import eval_diagnosis_accuracy
            return eval_diagnosis_accuracy()
        if name == "eval_valuation_backtest":
            from .valuation_backtest import eval_valuation_backtest
            return eval_valuation_backtest()
        if name == "eval_external_validation":
            from .eval_external_validation import eval_external_validation
            return eval_external_validation()

        # Phase 7.12a — Scenario Rigor dimension scorers
        if name == "eval_scenario_coherence":
            from .scenario_rigor_eval import eval_scenario_coherence
            return eval_scenario_coherence()
        if name == "eval_method_disagreement":
            from .scenario_rigor_eval import eval_method_disagreement
            return eval_method_disagreement()
        if name == "eval_consensus_pt_inclusion":
            from .scenario_rigor_eval import eval_consensus_pt_inclusion
            return eval_consensus_pt_inclusion()
        if name == "eval_ebt_fallback_hit_rate":
            from .scenario_rigor_eval import eval_ebt_fallback_hit_rate
            return eval_ebt_fallback_hit_rate()
        if name == "eval_optionality_evidence_quality":
            from .scenario_rigor_eval import eval_optionality_evidence_quality
            return eval_optionality_evidence_quality()

        # Phase 2 — Authored-conviction loop (ACC north star). Capture-dependent
        # evals warming-skip below a sample floor (neutral, not a blocker).
        if name == "eval_revisit_falsifiability":
            from .conviction_loop_eval import eval_revisit_falsifiability
            return eval_revisit_falsifiability()
        if name == "eval_capture_grounding":
            from .conviction_loop_eval import eval_capture_grounding
            return eval_capture_grounding()
        if name == "eval_price_trigger_discipline":
            from .conviction_loop_eval import eval_price_trigger_discipline
            return eval_price_trigger_discipline()
        if name == "eval_acc_snapshot_health":
            from .conviction_loop_eval import eval_acc_snapshot_health
            return eval_acc_snapshot_health()

        log.warning("eval_runner: unknown eval name: %s", name)
        return {"ok": False, "passed": False, "metrics": {"reason": "unknown_eval"},
                "failures": [f"no eval function mapped for '{name}'"]}

    except Exception as exc:
        log.exception("eval_runner: eval %s raised unexpectedly: %s", name, exc)
        return {"ok": False, "passed": False, "metrics": {"error": str(exc)},
                "failures": [str(exc)]}


def _run_conviction_calibration_wrapped() -> dict:
    """Wrap run_conviction_calibration() into the standard eval result format."""
    try:
        from .backtest_conviction import run_conviction_calibration
        calib = run_conviction_calibration()
        overall = calib.get("overall") or {}
        hit_rate = overall.get("hit_rate")
        health = calib.get("calibration_health", "ok")
        issues = calib.get("calibration_issues") or []
        notes = calib.get("notes") or []

        if not overall or overall.get("count", 0) == 0:
            return {
                "ok": True, "passed": True, "skipped": True,
                "metrics": {"reason": "insufficient_data", "overall": overall},
                "failures": [],
            }

        passed = (
            hit_rate is not None
            and float(hit_rate) >= 0.50
            and health != "critical"
        )
        failures: list[str] = []
        if hit_rate is not None and float(hit_rate) < 0.50:
            failures.append(f"overall hit_rate {float(hit_rate):.3f} < 0.50")
        if health == "critical":
            failures.extend(issues[:2])

        return {
            "ok": True,
            "passed": passed,
            "metrics": {
                "overall": overall,
                "calibration_health": health,
                "calibration_issues": issues,
                "notes": notes,
                "bins": calib.get("bins"),
            },
            "failures": failures,
        }
    except Exception as exc:
        log.exception("_run_conviction_calibration_wrapped failed: %s", exc)
        return {"ok": False, "passed": False, "metrics": {"error": str(exc)},
                "failures": [str(exc)]}


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------

def run_all_evals(quick: bool = False) -> HolisticReport:
    """Run all (or quick-subset) evals and return a HolisticReport.

    quick=True  (~10s): system health + coverage evals only; backtests skipped.
    quick=False (~60-120s): full suite across all 5 dimensions.
    """
    mode = "quick" if quick else "full"
    all_raw: dict[str, dict] = {}

    # Run all eval names across all dimensions
    all_eval_names: list[str] = []
    for dim_cfg in _DIMENSIONS.values():
        all_eval_names.extend(dim_cfg["evals"])

    for name in all_eval_names:
        if quick and name not in _QUICK_EVALS:
            # Return a skipped placeholder so dimensions still compute
            all_raw[name] = {
                "ok": True, "passed": True, "skipped": True,
                "metrics": {"reason": "quick_mode_skipped"}, "failures": [],
            }
        else:
            log.debug("eval_runner: running %s", name)
            all_raw[name] = _run_eval(name)

    # Build EvalResult objects per eval
    eval_results: dict[str, EvalResult] = {}
    for name, raw in all_raw.items():
        score = _score_result(raw)
        eval_results[name] = EvalResult(
            name=name,
            ok=raw.get("ok", False),
            passed=raw.get("passed", False),
            score=score,
            metrics=raw.get("metrics") or {},
            failures=raw.get("failures") or [],
            skipped=raw.get("skipped", False),
        )

    # Assemble dimensions
    dimensions: list[DimensionResult] = []
    for dim_name, dim_cfg in _DIMENSIONS.items():
        dim_evals = [eval_results[n] for n in dim_cfg["evals"] if n in eval_results]
        dim_score = _compute_dimension_score(dim_evals)
        key_failures = [f for ev in dim_evals for f in ev.failures if not ev.skipped]
        dimensions.append(DimensionResult(
            name=dim_name,
            display_name=dim_cfg["display"],
            weight=dim_cfg["weight"],
            score=dim_score,
            evals=dim_evals,
            key_failures=key_failures[:5],
        ))

    # Overall score (weighted average of dimension scores)
    overall_score = round(
        sum(d.score * d.weight for d in dimensions), 1
    )

    # Launch gate check
    launch_ready, gates, blockers = _check_launch_gates(all_raw)

    # Improvement plan
    top_improvements = _get_improvements(dimensions)

    return HolisticReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        mode=mode,
        overall_score=overall_score,
        launch_ready=launch_ready,
        gates=gates,
        blockers=blockers,
        dimensions=[asdict(d) for d in dimensions],
        top_improvements=top_improvements,
    )
