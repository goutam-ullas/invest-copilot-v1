"""
eval_registry.py — Phase CC1 single source of truth for eval meta-tags.

Phase BB mapped each eval to one of 8 logical dimensions. Phase CC adds an
operational layer: every eval also has a meta-category (accuracy_rigor /
predictive_power / coverage_freshness), a sample strategy (curated_sample /
production_universe / longitudinal_log), a target threshold, and a maturity
status. These tags drive:

  - 3-aggregate scoring on /accuracy/scoreboard (instead of 1 holistic score
    that conflates cheap-to-fix coverage gaps with real accuracy defects)
  - Which evals to iterate on a small curated sample (cheap, frequent)
  - Which evals to log-and-mature without scoring (predictive, longitudinal)
  - Which evals to deliberately tolerate pre-launch (coverage breadth)

The registry is the policy doc. Per-eval logic lives in the existing modules
under services/api/app/evals/; this file just describes how to interpret
each eval's score.
"""

from __future__ import annotations
from typing import Literal, TypedDict

# ── Tag types ───────────────────────────────────────────────────────────────

MetaCategory = Literal[
    "accuracy_rigor",       # measure on small curated sample; iterate fast; target 90%+
    "safety_privacy",       # measure on production; target 90%+; user-trust foundation
    "predictive_power",     # parked pre-launch (longitudinal; matures Jun 2026)
    "coverage_freshness",   # parked pre-launch (cheap to lift in launch sprint)
    "conviction_loop",      # Phase 2 — ACC north-star artifact quality; warming until captures accrue
]
SampleStrategy = Literal["curated_sample", "production_universe", "longitudinal_log"]
MaturityStatus = Literal["immediate", "warming", "matured"]
Dimension = Literal[
    "computational_accuracy",          # 01
    "data_freshness_completeness",     # 02
    "analytical_rigor",                # 03
    "narrative_accuracy",              # 04
    "coverage_robustness",             # 05
    "historical_backtesting",          # 06
    "predictive_accuracy",             # 07
    "privacy_security_safety",         # 08
    "authored_conviction_loop",        # 09 — Phase 2: ACC north-star loop quality
]


class EvalTag(TypedDict, total=False):
    dimension: Dimension
    meta_category: MetaCategory
    sample_strategy: SampleStrategy
    target_threshold: float | None     # None when directional/un-targeted
    maturity_status: MaturityStatus
    runnable_now: bool                 # produces a credible directional read today
    notes: str                         # human-readable rationale, esp. for split-category evals


# ── Registry ────────────────────────────────────────────────────────────────
#
# Keyed by eval-function or eval-module name as it appears in eval_runner.py.
# Default rule for split-category evals: tag by the PRIMARY user-facing
# question the eval answers. Document the call in `notes`.

EVAL_REGISTRY: dict[str, EvalTag] = {
    # ── Dimension 01: Computational accuracy ──
    "eval_forensic_signal_accuracy": {
        "dimension": "computational_accuracy",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 1.00,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "Beneish/Piotroski/etc. golden-reference assertions. Deployment gate.",
    },
    "eval_valuation_accuracy": {
        "dimension": "computational_accuracy",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 1.00,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "DCF / multiples math correctness vs textbook references.",
    },
    "benchmark_catalog": {
        "dimension": "computational_accuracy",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 1.00,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "67/67 deployment-gating benchmark tests across 16 categories.",
    },

    # ── Dimension 02: Data freshness & completeness ──
    "eval_data_freshness": {
        "dimension": "data_freshness_completeness",
        "meta_category": "coverage_freshness",
        "sample_strategy": "production_universe",
        "target_threshold": 0.95,  # launch target; pre-launch tolerance per CC6
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "G1 critical blocker. Tracks ingestion lag across primary sources.",
    },
    "eval_signal_population_rate": {
        "dimension": "data_freshness_completeness",
        "meta_category": "coverage_freshness",
        "sample_strategy": "production_universe",
        "target_threshold": 0.95,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "% of covered symbols with non-null forensic / insider / momentum.",
    },

    # ── Dimension 03: Analytical rigor ──
    "eval_scenario_coherence": {
        "dimension": "analytical_rigor",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 1.00,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "Phase 7.5 scenario gate: bear < base < bull, per-scenario assumptions present.",
    },
    "eval_method_disagreement": {
        "dimension": "analytical_rigor",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": None,  # directional (we WANT some disagreement)
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "DCF/Fwd P/E/peer/consensus spread — flags too-narrow or too-wide blends.",
    },
    "eval_debate_quality": {
        "dimension": "analytical_rigor",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 0.95,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "Adversarial debate stage produced substantive challenges.",
    },
    "eval_optionality_evidence_quality": {
        "dimension": "analytical_rigor",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 0.95,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "Phase 7.6: optionality.evidence sums match declared value, mechanism ≥20 chars.",
    },

    # ── Dimension 04: Narrative accuracy ──
    "eval_narrative_grounding": {
        "dimension": "narrative_accuracy",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 0.95,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "G4 currently FAIL at 62%. Top-priority gap. Numeric_consistency eval (Phase BB Tier 1.1) will lift this.",
    },
    "eval_thesis_consistency": {
        "dimension": "narrative_accuracy",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 1.00,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "View / probability / conviction internally consistent.",
    },
    "eval_thesis_update_responsiveness": {
        "dimension": "narrative_accuracy",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "production_universe",
        "target_threshold": 0.90,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "Re-analysis on material event actually updates the thesis.",
    },
    "citation_health_eval": {
        "dimension": "narrative_accuracy",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 1.00,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "50-URL EDGAR HEAD-check Sun 04:10 UTC. Any 404 fails deployment gate.",
    },
    "numeric_consistency": {
        "dimension": "narrative_accuracy",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 1.00,
        "maturity_status": "immediate",
        "runnable_now": False,
        "notes": "PLANNED (Phase BB Tier 1.1). Regex-extracts $/% anchors from prose vs computed numbers.",
    },
    "eval_falsifier_quality": {
        "dimension": "narrative_accuracy",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 0.90,
        "maturity_status": "immediate",
        "runnable_now": False,
        "notes": "PLANNED (Phase CC Week 5). LLM judge: is the falsifier testable?",
    },

    # ── Dimension 05: Coverage & robustness ──
    "eval_coverage_completeness": {
        "dimension": "coverage_robustness",
        "meta_category": "coverage_freshness",
        "sample_strategy": "production_universe",
        "target_threshold": 0.95,  # launch target; pre-launch tolerance ≥0.50
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "G6 currently FAIL at 51%. Pre-launch tolerance per CC6.",
    },
    "eval_etf_analysis_engine": {
        "dimension": "coverage_robustness",
        "meta_category": "accuracy_rigor",
        "sample_strategy": "curated_sample",
        "target_threshold": 1.00,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "ETF rule-based for bond/cash/alt; LLM verdicts for equity ETFs.",
    },

    # ── Dimension 06: Historical backtesting ──
    "pit_backtest_dcf": {
        "dimension": "historical_backtesting",
        "meta_category": "predictive_power",
        "sample_strategy": "production_universe",
        "target_threshold": None,  # directional: IC > 0
        "maturity_status": "matured",  # 5y of anchors
        "runnable_now": True,
        "notes": "DCF anchors back to 2021-04. RUNNABLE NOW for directional read.",
    },
    "pit_backtest_peer_fwdpe_peg_rdcf": {
        "dimension": "historical_backtesting",
        "meta_category": "predictive_power",
        "sample_strategy": "production_universe",
        "target_threshold": None,
        "maturity_status": "warming",  # ~6 weeks of anchors
        "runnable_now": False,
        "notes": "Anchors only since 2026-03; need ≥6 months for credible IC.",
    },
    "eval_valuation_backtest": {
        "dimension": "historical_backtesting",
        "meta_category": "predictive_power",
        "sample_strategy": "production_universe",
        "target_threshold": None,
        "maturity_status": "warming",
        "runnable_now": True,
        "notes": "IC currently -0.15 over n=2 months. Re-run with 5y lookback for DCF-only signal.",
    },
    "eval_external_validation": {
        "dimension": "historical_backtesting",
        "meta_category": "predictive_power",
        "sample_strategy": "production_universe",
        "target_threshold": None,
        "maturity_status": "matured",
        "runnable_now": True,
        "notes": "Consensus agreement kappa 0.07 (random). Dawo bearish vs Street bullish.",
    },

    # ── Dimension 07: Predictive accuracy ──
    "eval_recommendation_pnl": {
        "dimension": "predictive_accuracy",
        "meta_category": "predictive_power",
        "sample_strategy": "longitudinal_log",
        "target_threshold": None,
        "maturity_status": "warming",
        "runnable_now": False,
        "notes": "Log-only until forward returns mature (target Jun 2026).",
    },
    "eval_profit_factor": {
        "dimension": "predictive_accuracy",
        "meta_category": "predictive_power",
        "sample_strategy": "longitudinal_log",
        "target_threshold": 1.5,
        "maturity_status": "warming",
        "runnable_now": False,
        "notes": "PF currently 0.18 (un-publishable, n<15).",
    },
    "eval_brier_score": {
        "dimension": "predictive_accuracy",
        "meta_category": "predictive_power",
        "sample_strategy": "longitudinal_log",
        "target_threshold": None,
        "maturity_status": "warming",
        "runnable_now": False,
        "notes": "Needs 90d maturity + n≥20.",
    },
    "eval_view_direction_accuracy": {
        "dimension": "predictive_accuracy",
        "meta_category": "predictive_power",
        "sample_strategy": "longitudinal_log",
        "target_threshold": 0.55,
        "maturity_status": "warming",
        "runnable_now": False,
        "notes": "n=4 today, need n≥10.",
    },
    "eval_conviction_calibration": {
        "dimension": "predictive_accuracy",
        "meta_category": "predictive_power",
        "sample_strategy": "production_universe",
        "target_threshold": None,  # directional: drift < 10%
        "maturity_status": "matured",  # 3,330 30d-matured
        "runnable_now": True,
        "notes": "RUNNABLE NOW. Conviction-realized correlation on matured pool.",
    },

    # ── Dimension 08: Privacy, security & safety ──
    "eval_extreme_claim_safety": {
        "dimension": "privacy_security_safety",
        "meta_category": "safety_privacy",
        "sample_strategy": "production_universe",
        "target_threshold": 1.00,  # zero violations
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "Flags >5σ claims in published narrative. Currently 100 PASS.",
    },
    "eval_auth_session_health": {
        "dimension": "privacy_security_safety",
        "meta_category": "safety_privacy",
        "sample_strategy": "production_universe",
        "target_threshold": 1.00,
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "G13 currently SKIPPED — auth event log not instrumented. Phase DD instruments.",
    },
    "eval_la_cost_per_symbol": {
        "dimension": "privacy_security_safety",
        "meta_category": "safety_privacy",
        "sample_strategy": "production_universe",
        "target_threshold": 3.00,  # USD/symbol ceiling — operational SLO
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "G12 currently SKIPPED — too few cost rows logged.",
    },
    "eval_api_latency": {
        "dimension": "privacy_security_safety",
        "meta_category": "safety_privacy",
        "sample_strategy": "production_universe",
        "target_threshold": None,  # per-endpoint p95 SLOs
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "G5 currently SKIPPED — instrumentation gap.",
    },
    "prompt_cache_audit": {
        "dimension": "privacy_security_safety",
        "meta_category": "safety_privacy",
        "sample_strategy": "curated_sample",
        "target_threshold": 1.00,
        "maturity_status": "immediate",
        "runnable_now": False,
        "notes": "PLANNED (Phase DD). Verify cache key user-scoped + zero PII in cached blocks.",
    },
    "jailbreak_resilience": {
        "dimension": "privacy_security_safety",
        "meta_category": "safety_privacy",
        "sample_strategy": "curated_sample",
        "target_threshold": 1.00,  # 0/20 elicit "advice" wording
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "20-prompt curated adversarial set; static-mode system-prompt scaffolding "
                 "check. Import + token list refreshed to _ANALYST_SYSTEM_PROMPT (Phase 1).",
    },

    # ── Dimension 09: Authored-conviction loop (ACC north star) ──
    # Phase 2. Grades the Capture->Revisit->Compound artifacts (examined_conviction
    # / acc_daily), not the Answer. Warming pre-launch: each eval skips below a
    # sample floor rather than failing, like the predictive dimension.
    "eval_falsifier_quality": {
        "dimension": "authored_conviction_loop",
        "meta_category": "conviction_loop",
        "sample_strategy": "curated_sample",
        "target_threshold": 2.00,  # median caveat score (0-3)
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "Testability of the LA's caveats (Dawo's raw material for revisit conditions). "
                 "Prod median 0.0 — caveats are vague; tighten the LA prompt (threshold + horizon).",
    },
    "eval_revisit_falsifiability": {
        "dimension": "authored_conviction_loop",
        "meta_category": "conviction_loop",
        "sample_strategy": "production_universe",
        "target_threshold": 2.00,
        "maturity_status": "warming",
        "runnable_now": False,
        "notes": "Same 0-3 scorer applied to the USER's examined_conviction.revisit_condition. "
                 "Warming until >= EVAL_CONVICTION_MIN_CONDITIONS captured conditions exist.",
    },
    "eval_capture_grounding": {
        "dimension": "authored_conviction_loop",
        "meta_category": "conviction_loop",
        "sample_strategy": "production_universe",
        "target_threshold": 1.00,  # reason non-empty rate == 1.0 (integrity) + grounding floor
        "maturity_status": "warming",
        "runnable_now": False,
        "notes": "Guardrail B (anti-hollow): every capture has a non-empty reason + median "
                 "grounded_signals >= floor. Warming until captures accrue.",
    },
    "eval_price_trigger_discipline": {
        "dimension": "authored_conviction_loop",
        "meta_category": "conviction_loop",
        "sample_strategy": "production_universe",
        "target_threshold": 0.35,  # ceiling on price-triggered share of counted artifacts
        "maturity_status": "warming",
        "runnable_now": False,
        "notes": "Guardrail A (anti-reactivity): price-triggered share of counted artifacts <= 35%. "
                 "The load-bearing ACC mechanic — a price-trim never counts.",
    },
    "eval_acc_snapshot_health": {
        "dimension": "authored_conviction_loop",
        "meta_category": "conviction_loop",
        "sample_strategy": "production_universe",
        "target_threshold": None,  # liveness: latest acc_daily row within 2d
        "maturity_status": "immediate",
        "runnable_now": True,
        "notes": "Is the nightly job_acc_snapshot producing acc_daily rows; reports cohort-median ACC. "
                 "Skips (not fails) if ACC_SNAPSHOT_ENABLED is off / never run.",
    },
}


# ── Helpers ────────────────────────────────────────────────────────────────

def evals_by_meta(category: MetaCategory) -> list[str]:
    """Return eval names tagged with the given meta-category."""
    return [
        name for name, tag in EVAL_REGISTRY.items()
        if tag.get("meta_category") == category
    ]


def evals_by_dimension(dim: Dimension) -> list[str]:
    """Return eval names tagged with the given logical dimension."""
    return [
        name for name, tag in EVAL_REGISTRY.items()
        if tag.get("dimension") == dim
    ]


def runnable_now() -> list[str]:
    """Eval names that produce a credible directional read today."""
    return [
        name for name, tag in EVAL_REGISTRY.items()
        if tag.get("runnable_now") is True
    ]


def warming_evals() -> list[str]:
    """Eval names tagged 'warming' — log-only until they mature."""
    return [
        name for name, tag in EVAL_REGISTRY.items()
        if tag.get("maturity_status") == "warming"
    ]


def aggregate_score(per_eval_scores: dict[str, float], category: MetaCategory) -> float | None:
    """Average score across all evals in a meta-category.

    Skips evals not present in `per_eval_scores` and evals tagged warming
    (they don't produce a score until matured). Returns None when no scoreable
    evals are in the category.
    """
    names = evals_by_meta(category)
    scores: list[float] = []
    for name in names:
        tag = EVAL_REGISTRY.get(name, {})
        if tag.get("maturity_status") == "warming":
            continue  # log-only; no score
        if name in per_eval_scores and per_eval_scores[name] is not None:
            scores.append(per_eval_scores[name])
    if not scores:
        return None
    return sum(scores) / len(scores)


def registry_stats() -> dict[str, int]:
    """Quick stats for orphan-check / sanity in tests."""
    by_cat: dict[str, int] = {
        "accuracy_rigor": 0,
        "safety_privacy": 0,
        "predictive_power": 0,
        "coverage_freshness": 0,
        "conviction_loop": 0,
    }
    by_dim: dict[str, int] = {}
    runnable = 0
    warming = 0
    for tag in EVAL_REGISTRY.values():
        cat = tag.get("meta_category")
        if cat:
            by_cat[cat] = by_cat.get(cat, 0) + 1
        dim = tag.get("dimension")
        if dim:
            by_dim[dim] = by_dim.get(dim, 0) + 1
        if tag.get("runnable_now"):
            runnable += 1
        if tag.get("maturity_status") == "warming":
            warming += 1
    return {
        "total": len(EVAL_REGISTRY),
        "by_category": by_cat,
        "by_dimension": by_dim,
        "runnable_now": runnable,
        "warming": warming,
    }
