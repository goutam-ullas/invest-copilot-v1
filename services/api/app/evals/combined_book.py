# app/evals/combined_book.py
"""The multi-strat CAPSTONE — treat the funds as PODS and aggregate them into one combined book.

Elite multi-strat performance is IR = IC·√breadth: many DECORRELATED books + leverage + risk allocation, not a
better single sleeve. This module is the smallest honest version of that structure: allocate risk across the fund
pods (inverse-vol / risk-parity), report the DECORRELATION benefit, and (optionally) lever the combined stream to
a target vol (Sharpe-invariant — it scales return, it does not create alpha).

HONEST CEILING (stated, not hidden): on ONE universe/horizon the funds share the SAME underlying signals, so the
long-only pods are ~redundant with each other (corr ~0.97 in-sample). The real diversifier is the MARKET-NEUTRAL
pod (low/negative market correlation). Genuine breadth needs orthogonal STRATEGY TYPES (options-flow, event,
macro) — each a separate build + forward ledger. This module makes the structure real now and measures its (small)
current benefit honestly.

NEVER trades or moves money — target weights + analysis only.

    python -m app.evals.combined_book            # analysis (runs fund_backtest, reports decorrelation)
    python -m app.evals.combined_book --no-db     # degraded pipeline smoke
"""
from __future__ import annotations

import json
import hashlib
import logging
import math
from datetime import date

from .book_registry import (
    POD_ADMISSION_BARS,
    POD_ADMISSION_EVIDENCE_SCHEMA_VERSION,
    POD_ADMISSION_POLICY_VERSION,
)

log = logging.getLogger(__name__)

DEFAULT_PODS = ("neutral_ls", "balanced_lo")  # the honest low-correlation combo: MN diversifier + long core
VOL_TARGET = 0.10


def _std(xs):
    n = len(xs)
    if n < 2:
        return 0.0
    m = sum(xs) / n
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))


def _pearson(a, b):
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    da = math.sqrt(sum((x - ma) ** 2 for x in a)); db = math.sqrt(sum((x - mb) ** 2 for x in b))
    return (num / (da * db)) if (da > 0 and db > 0) else None


def analyze(fund_return_series: dict, pods=None, *, vol_target: float = VOL_TARGET) -> dict:
    """Pure. `fund_return_series` = {fund_label: {anchor: return}} (from fund_backtest.run). Inverse-vol combine
    the chosen pods over their common anchors; report pod vols, the full pod correlation matrix, the combined
    Sharpe/vol/maxDD, the DECORRELATION ratio (combined vol / weighted-avg standalone vol; < 1 = diversification
    working), and the vol-target leverage factor. Never raises."""
    from . import portfolio_metrics as pm
    pods = [p for p in (pods or list(fund_return_series)) if p in fund_return_series]
    if len(pods) < 2:
        return {"ok": False, "error": "need_>=2_pods", "pods": pods}
    common = sorted(set.intersection(*[set(fund_return_series[p]) for p in pods]))
    if len(common) < 3:
        return {"ok": False, "error": "too_few_common_anchors", "n": len(common)}
    series = {p: [fund_return_series[p][a] for a in common] for p in pods}
    vols = {p: _std(series[p]) for p in pods}
    n = len(pods)
    inv = {p: (1.0 / vols[p] if vols[p] > 0 else 0.0) for p in pods}
    tot = sum(inv.values()) or 1.0
    weight_schemes = {
        # The sealed PAPER book uses EQUAL-CAPITAL (1/N) — no fitted/backtest-derived weights.
        "equal_capital": {p: 1.0 / n for p in pods},
        # inverse-vol (risk-parity) is an ILLUSTRATIVE analysis only — it uses in-sample vols, so it is NOT
        # sealed or forward-tracked (that would bake fitted weighting into the paper book).
        "inverse_vol": {p: inv[p] / tot for p in pods},
    }
    corr = {}
    for i, a in enumerate(pods):
        for b in pods[i + 1:]:
            corr[f"{a}~{b}"] = (round(_pearson(series[a], series[b]), 3)
                                if _pearson(series[a], series[b]) is not None else None)

    def _combine(w):
        combined = [sum(w[p] * series[p][i] for p in pods) for i in range(len(common))]
        cvol = _std(combined)
        wavg = sum(w[p] * vols[p] for p in pods)                   # vol if pods were perfectly correlated
        perf = pm._perf(combined, 1.0)
        return {"capital_weights": {p: round(w[p], 3) for p in pods},
                "sharpe": round((perf or {}).get("sharpe") or 0, 3),
                "ann_vol": round(cvol, 4),
                "max_drawdown": round((perf or {}).get("max_drawdown") or 0, 3),
                "ann_return": round((perf or {}).get("ann_return") or 0, 4),
                "decorrelation_ratio": (round(cvol / wavg, 3) if wavg > 0 else None),
                "vol_target_leverage": (round(vol_target / cvol, 2) if cvol > 0 else None)}

    schemes = {name: _combine(w) for name, w in weight_schemes.items()}
    sealed_ratio = schemes["equal_capital"]["decorrelation_ratio"]
    return {
        "ok": True, "pods": pods, "n_anchors": len(common),
        "pod_vol": {p: round(vols[p], 4) for p in pods},
        "pod_corr_matrix": corr,
        "sealed_scheme": "equal_capital",
        "schemes": schemes,
        "vol_target": vol_target,
        "decorrelation_note": ("combined vol < weighted-avg pod vol => diversification is adding value"
                               if (sealed_ratio is not None and sealed_ratio < 1.0)
                               else "pods too correlated on this universe/horizon — need orthogonal strategy TYPES"),
        "note": "The SEALED PAPER combined book uses EQUAL-CAPITAL (1/N; no fitted weights). "
                "'inverse_vol' is an illustrative risk-parity analysis only, NOT what is sealed/forward-tracked. "
                "Leverage-to-vol is Sharpe-invariant (scales return to the target vol, adds no alpha).",
    }


def pod_admission(*, corr_to_book: float | None, standalone_sharpe: float | None,
                  crisis_hedge: bool = False, corr_max: float = 0.30, min_sharpe: float = 0.20) -> dict:
    """Principled gate for admitting a pod into the combined book (the review flagged that this was decided by
    eyeball). Diversification only pays with LOW correlation to the book AND (positive standalone alpha OR a
    crisis hedge). A zero-alpha, zero-correlation pod is REJECTED — it just dilutes the combined Sharpe. Returns
    {admit, reason}.

    Examples: sector-rotation pod (corr ~-0.16, crisis-hedge) -> ADMIT; event/PEAD pod (corr ~0.04 but ~zero
    alpha, not a hedge) -> REJECT.

    DIRECTIONAL corr gate: only a HIGH POSITIVE correlation is disqualifying (the pod just re-bets the book, so
    it can't diversify). A NEGATIVE correlation is diversifying by definition — it passes the corr gate and is
    judged on edge (a negatively-correlated pod with no alpha and no hedge value still dilutes; e.g. an accruals
    book that is -0.6 to the ensemble but loses money standalone -> REJECT on edge, not on corr)."""
    if corr_to_book is not None and corr_to_book > corr_max:
        return {"admit": False,
                "reason": f"corr {corr_to_book} to the book > {corr_max} — re-bets the book, not a diversifier"}
    has_edge = (standalone_sharpe is not None and standalone_sharpe > min_sharpe) or crisis_hedge
    if not has_edge:
        return {"admit": False,
                "reason": "low correlation but ~zero standalone alpha and not a crisis hedge -> dilutes, no lift"}
    return {"admit": True,
            "reason": "crisis-hedge diversifier" if crisis_hedge else "additive low-correlation alpha"}


# --- TIER 1: the gate the registry actually declares ---------------------------------------------
# `book_registry.ROLE_TESTS` has declared role-routed admission since 2026-07-31, and NOTHING
# implemented it — `pod_admission` above still runs the two-factor corr/Sharpe rule. Worse, the guard
# written to protect it (`test_f7_hedges_are_not_judged_on_standalone_sharpe`) asserted on the
# REGISTRY STRINGS, so it passed regardless of what the code did: a test that verifies intent rather
# than behaviour, inside the suite built to prevent exactly that.
#
# Why the routing matters, in one line each:
#   * the old rule PENALISED HEDGES THAT WORK — long_vol_tail_mt has Sharpe −0.039 and deflated
#     probability 0.120, dead last, and returned +84% in COVID with a +22.1% mean across crises;
#   * and it PASSED ALPHA PODS THAT BREAK — merger_arb (GFC −43%), credit_carry (−18%), fx_carry
#     (−17%) all clear corr < 0.30 comfortably.
#
# ABSENCE OF EVIDENCE DOES NOT ADMIT. If a caller cannot supply the tests a role requires, the
# verdict is "incomplete" and admit is False. The previous rule's failure mode was the opposite —
# it admitted on two numbers because those were the two numbers it happened to have.

ALPHA_MAX_CRISIS_LOSS = POD_ADMISSION_BARS["alpha_max_crisis_loss"]
ALPHA_MIN_DSR = POD_ADMISSION_BARS["alpha_min_deflated_probability"]
FAIR_WEATHER_DELTA = POD_ADMISSION_BARS["fair_weather_corr_delta"]
HEDGE_MIN_WINDOWS = POD_ADMISSION_BARS["minimum_stress_windows"]
DIVERSIFIER_MIN_RISK_REDUCTION = POD_ADMISSION_BARS["diversifier_min_relative_risk_reduction"]
REQUIRED_PROVENANCE_FIELDS = (
    "source_artifact", "measurement_run_id", "measured_at", "methodology_version",
)


def pod_admission_routed(*, role: str, corr_to_book=None, deflated_prob=None,
                         tail_corr=None, uncond_corr=None, stress=None,
                         leave_one_out_risk_reduction=None,
                         evidence_version=None, provenance=None,
                         net_performance=None, cost_model=None,
                         walk_forward=None, implementation=None,
                         turnover=None, liquidity=None, risk_reduction_metric=None,
                         convexity=None, annual_bleed=None, premium_budget=None,
                         implementation_cost=None, forward_monitoring=None,
                         corr_max: float = 0.30) -> dict:
    """Role-routed admission — the executing implementation of `book_registry.ROLE_TESTS`.

    role='alpha' — must clear deflated evidence and crisis limits on net-of-cost results, have a
    frozen walk-forward/holdout result, and be implementable (including borrow where applicable).

    role='diversifier' — judged on portfolio contribution, not standalone Sharpe. It must have a
    complete tail/stress record, material predeclared leave-one-out risk reduction, and measured
    turnover, cost, liquidity and implementation feasibility.

    role='hedge' — must pay in crises and demonstrate convexity, liquidity, bounded annual bleed and
    implementation cost, plus an active pre-registered forward monitor. There is no standalone-
    Sharpe bar: insurance is expected to bleed in calm markets.

    `stress` is the {window: {covered, cum_return}} map from `tail_risk.stress_pnl`. Never raises."""
    checks: list[dict] = []

    def _c(name, passed, detail=None):
        checks.append({"check": name, "passed": passed, "detail": detail})
        return passed

    def _mapping_flag(value, key):
        if not isinstance(value, dict) or key not in value:
            return None
        return value[key] is True

    def _number(value, key):
        if not isinstance(value, dict):
            return None
        found = value.get(key)
        return found if isinstance(found, (int, float)) and not isinstance(found, bool) else None

    def _within(value, observed_key, limit_key):
        observed = _number(value, observed_key)
        limit = _number(value, limit_key)
        if observed is None or limit is None:
            return None
        return observed >= 0 and limit >= 0 and observed <= limit

    def _liquidity_complete(value):
        capacity = _number(value, "capacity_usd")
        allocation = _number(value, "target_allocation_usd")
        exit_days = _number(value, "stress_exit_days")
        max_exit_days = _number(value, "max_exit_days")
        if None in (capacity, allocation, exit_days, max_exit_days):
            return None
        return capacity >= allocation > 0 and 0 <= exit_days <= max_exit_days

    if role not in ("alpha", "diversifier", "hedge"):
        return {"admit": False, "role": role, "reason": f"unknown role {role!r}", "checks": []}

    _c("evidence_version", None if evidence_version is None
       else evidence_version == POD_ADMISSION_EVIDENCE_SCHEMA_VERSION,
       {"value": evidence_version, "required": POD_ADMISSION_EVIDENCE_SCHEMA_VERSION})
    missing_provenance = [field for field in REQUIRED_PROVENANCE_FIELDS
                          if not isinstance(provenance, dict) or not provenance.get(field)]
    methodology_version = provenance.get("methodology_version") \
        if isinstance(provenance, dict) else None
    _c("evidence_provenance", None if provenance is None
       else not missing_provenance and methodology_version == POD_ADMISSION_POLICY_VERSION,
       {"missing": missing_provenance, "methodology_version": methodology_version,
        "required_methodology_version": POD_ADMISSION_POLICY_VERSION})

    # A hedge must improve in the tail; alpha/diversifiers get the registered
    # fair-weather tolerance before their correlation benefit is rejected.
    if tail_corr is not None and uncond_corr is not None:
        tail_limit = uncond_corr if role == "hedge" else uncond_corr + FAIR_WEATHER_DELTA
        _c("not_fair_weather", tail_corr <= tail_limit,
           {"uncond": round(uncond_corr, 3), "in_tail": round(tail_corr, 3),
            "maximum": round(tail_limit, 3)})
    else:
        _c("not_fair_weather", None, "tail-conditional correlation not supplied")

    stress_items = stress.items() if isinstance(stress, dict) else ()
    cov = [(k, v.get("cum_return")) for k, v in stress_items
           if isinstance(v, dict) and v.get("covered")
           and isinstance(v.get("cum_return"), (int, float))]

    if role == "alpha":
        _c("corr_to_book", None if corr_to_book is None else corr_to_book <= corr_max,
           {"corr": corr_to_book, "max": corr_max})
        _c("deflated_sharpe", (deflated_prob is not None) and deflated_prob > ALPHA_MIN_DSR,
           {"prob": deflated_prob, "bar": ALPHA_MIN_DSR})
        net_return = _number(net_performance, "annual_return")
        net_sharpe = _number(net_performance, "sharpe")
        _c("positive_net_performance",
           None if net_return is None or net_sharpe is None
           else bool(net_performance.get("net_of_costs")) and net_return > 0 and net_sharpe > 0,
           {"annual_return": net_return, "sharpe": net_sharpe,
            "net_of_costs": (net_performance or {}).get("net_of_costs")
            if isinstance(net_performance, dict) else None})
        cost_flags = all(_mapping_flag(cost_model, key) is True for key in
                         ("validated", "includes_turnover", "includes_financing"))
        cost_within_budget = _within(cost_model, "estimated_annual_cost_bps", "budget_bps")
        _c("cost_evidence", None if cost_model is None or cost_within_budget is None
           else cost_flags and cost_within_budget,
           cost_model)
        walk_forward_complete = all(_mapping_flag(walk_forward, key) is True for key in
                                    ("selection_frozen", "holdout_complete", "holdout_net_positive"))
        _c("walk_forward_holdout", None if walk_forward is None else walk_forward_complete,
           walk_forward)
        feasible = _mapping_flag(implementation, "feasible")
        borrow_required = (implementation or {}).get("borrow_required") \
            if isinstance(implementation, dict) else None
        borrow_ok = borrow_required is False or (
            borrow_required is True and _mapping_flag(implementation, "borrow_evidence") is True
        )
        _c("implementation_and_borrow",
           None if feasible is None or borrow_required is None else feasible and borrow_ok,
           implementation)
        if cov:
            worst = min(v for _, v in cov)
            _c("no_crisis_worse_than_limit", worst > ALPHA_MAX_CRISIS_LOSS,
               {"worst": round(worst, 4), "limit": ALPHA_MAX_CRISIS_LOSS})
        else:
            _c("no_crisis_worse_than_limit", None, "no covered crisis windows supplied")
    elif role == "diversifier":
        _c("corr_to_book", (corr_to_book is not None) and corr_to_book <= corr_max,
           {"corr": corr_to_book, "max": corr_max})
        if cov:
            _c("crisis_stress_coverage", len(cov) >= HEDGE_MIN_WINDOWS,
               {"covered": len(cov), "minimum": HEDGE_MIN_WINDOWS})
        else:
            _c("crisis_stress_coverage", None, "no covered crisis windows supplied")
        _c("leave_one_out_risk_reduction",
           None if leave_one_out_risk_reduction is None
           else leave_one_out_risk_reduction >= DIVERSIFIER_MIN_RISK_REDUCTION,
           {"value": leave_one_out_risk_reduction,
            "minimum": DIVERSIFIER_MIN_RISK_REDUCTION,
            "unit": "relative reduction in predeclared portfolio risk metric"})
        _c("predeclared_risk_metric",
           None if risk_reduction_metric is None
           else isinstance(risk_reduction_metric, str) and bool(risk_reduction_metric.strip()),
           {"metric": risk_reduction_metric})
        _c("turnover_evidence", _within(turnover, "annual_turnover", "annual_turnover_limit"),
           turnover)
        diversifier_flags = all(_mapping_flag(cost_model, key) is True for key in
                                ("validated", "includes_turnover", "net_contribution_positive"))
        diversifier_cost = _within(cost_model, "estimated_annual_cost_bps", "budget_bps")
        _c("cost_evidence", None if cost_model is None or diversifier_cost is None
           else diversifier_flags and diversifier_cost, cost_model)
        _c("liquidity_evidence", _liquidity_complete(liquidity), liquidity)
        _c("implementation_feasible", _mapping_flag(implementation, "feasible"), implementation)
    else:
        if len(cov) >= HEDGE_MIN_WINDOWS:
            pos = [k for k, v in cov if v > 0]
            _c("pays_in_a_majority_of_crises", len(pos) > len(cov) / 2.0,
               {"positive": len(pos), "covered": len(cov),
                "mean_crisis": round(sum(v for _, v in cov) / len(cov), 4)})
        else:
            _c("pays_in_a_majority_of_crises", None,
               f"only {len(cov)} covered windows — hedging is UNVERIFIED, not merely unproven")
        convexity_measured = _mapping_flag(convexity, "measured")
        payoff_slope = _number(convexity, "payoff_slope")
        _c("positive_convexity",
           None if convexity_measured is None or payoff_slope is None
           else convexity_measured and payoff_slope > 0, convexity)
        _c("liquidity_evidence", _liquidity_complete(liquidity), liquidity)
        _c("annual_bleed_within_premium_budget",
           None if annual_bleed is None or premium_budget is None
           else 0 <= annual_bleed <= premium_budget and premium_budget >= 0,
           {"annual_bleed": annual_bleed, "premium_budget": premium_budget,
            "unit": "fraction of NAV per year"})
        implementation_cost_ok = _within(
            implementation_cost, "estimated_annual_cost_bps", "budget_bps")
        _c("implementation_cost_within_budget",
           None if implementation_cost is None or implementation_cost_ok is None
           else _mapping_flag(implementation_cost, "measured") is True and implementation_cost_ok,
           implementation_cost)
        _c("implementation_feasible", _mapping_flag(implementation, "feasible"), implementation)
        monitor_complete = all(_mapping_flag(forward_monitoring, key) is True for key in
                               ("pre_registered", "active", "bleed_and_payoff_tracked"))
        _c("forward_monitoring", None if forward_monitoring is None else monitor_complete,
           forward_monitoring)

    unresolved = [c["check"] for c in checks if c["passed"] is None]
    failed = [c["check"] for c in checks if c["passed"] is False]
    admit = not failed and not unresolved
    if failed:
        reason = f"failed: {', '.join(failed)}"
    elif unresolved:
        reason = f"INCOMPLETE — could not evaluate {', '.join(unresolved)}; absence of evidence does not admit"
    else:
        reason = ("operationally verified crisis hedge" if role == "hedge"
                  else "portfolio diversifier survives contribution, tail and implementation tests"
                  if role == "diversifier"
                  else "alpha survives net, deflated, holdout, crisis and implementation tests")
    return {"admit": admit, "role": role, "reason": reason, "checks": checks}


def persist_combined_book(anchor: str | None = None, *, model_version=None, pods=DEFAULT_PODS,
                          region: str = "us", label: str = "combined") -> dict:
    """FREE. Build the sealed PAPER book = equal-CAPITAL sum of pod name weights (read from
    paper_book_positions; persist the pods first). Equal capital (no fitted/backtest weights) keeps it
    fixed for the forward paper track. Persisted under book_type=`label`; settle_book/book_public_record handle
    it generically. Merging a dollar-neutral pod with a long-only pod yields a 'core + market-neutral overlay'
    book (net between 0 and 1). Never raises."""
    from . import forward_ledger as fl
    from sqlalchemy import text
    from ..db import get_engine
    model_version = model_version or fl.LEDGER_MODEL_VERSION
    try:
        eng = get_engine()
        with eng.connect() as conn:
            fl._ensure_book_table(conn)
            if anchor is None:
                anchor = conn.execute(text(
                    "SELECT MAX(anchor_date) FROM paper_book_positions WHERE model_version=:mv AND book_type=:bt"),
                    {"mv": model_version, "bt": pods[0]}).scalar()
            if not anchor:
                return {"ok": False, "error": "no_pod_books_yet", "hint": "persist the fund pods first"}
            a_cap = 1.0 / len(pods)
            merged: dict = {}
            sectors: dict = {}
            for p in pods:
                rows = conn.execute(text(
                    "SELECT symbol, weight, sector FROM paper_book_positions "
                    "WHERE model_version=:mv AND book_type=:bt AND anchor_date=:a"),
                    {"mv": model_version, "bt": p, "a": anchor}).fetchall()
                if not rows:
                    return {"ok": False, "error": f"pod_{p}_missing_at_anchor", "anchor": anchor}
                for sym, wt, sec in rows:
                    merged[sym] = merged.get(sym, 0.0) + a_cap * float(wt)
                    sectors[sym] = sec
            merged = {s: w for s, w in merged.items() if abs(w) > 1e-9}
            if not merged:
                return {"ok": False, "error": "empty_allocated_book", "anchor": anchor}
            # Shared persist+seal tail (WRITE-ONCE commitment) — the same code path as the funds/pods.
            diag, commit = fl._persist_book(conn, anchor, model_version, label, merged, sectors, region)
    except Exception as e:
        log.warning("persist_combined_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "label": label,
            "pods": list(pods), "capital_each": round(1.0 / len(pods), 3), "alloc": "equal_capital",
            "n_positions": len(merged), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "commitment_verified": (commit or {}).get("verified"),
            "first_seal": (commit or {}).get("first_seal")}


# The multi-strat pod set: (model_version, book_type) pairs spanning DIFFERENT arms — the equity market-neutral
# fund (an LLM arm) + the sector-rotation crisis hedge (its own deterministic arm). This is the real diversifier
# pairing (a ~market-neutral equity book + a negatively-correlated stress hedge).
def drop_de_admitted(specs, *, who: str = "combined_book"):
    """Strip DE-ADMITTED pods from a spec list, loudly. The one place the use rule is ENFORCED.

    `book_registry.DE_ADMITTED_USE_RULE` says a de-admitted pod is "excluded from any combined-book
    figure regardless of performance". Until now that was enforced by HAND — both spec builders
    simply omitted `options_flow`, with a comment. Nothing stopped it being re-added, and nothing
    caught the window in which it had not yet been removed.

    That window is not hypothetical. options_flow was de-admitted 2026-07-27 for LOOKAHEAD
    (month-aggregated put/call overlapping the forward-return window; PIT IC 0.013, t 0.61). The
    multistrat books sealed at 12:43 and 17:52-17:55 that day carry ~5% of gross in options_flow-only
    legs; `multistrat_mvf`, sealed the following morning, is clean. Those seals are WRITE-ONCE and
    stay as they are — see CONTAMINATED_MULTISTRAT_ANCHORS below — but no future seal should be able
    to repeat it, and a hand-maintained omission is not a mechanism.
    """
    from .book_registry import DE_ADMITTED

    def _bt(spec):
        return spec[1] if isinstance(spec, (tuple, list)) and len(spec) > 1 else spec

    # ONE predicate, used for both the return and the log. The first version of this computed the
    # kept/dropped split for LOGGING and then returned via a separate comprehension — two
    # implementations of the same rule, free to drift, and a sabotage that broke the logging split
    # left the filtering (and the guard) untouched.
    keep = [sp for sp in specs if _bt(sp) not in DE_ADMITTED]
    dropped = [_bt(sp) for sp in specs if _bt(sp) in DE_ADMITTED]
    if dropped:
        log.warning("%s: DROPPED de-admitted pods from the combined book: %s "
                    "(book_registry.DE_ADMITTED_USE_RULE)", who, dropped)
    return keep


def admit_registered_pod_specs(specs, *, who: str = "combined_book"):
    """Apply the frozen admission policy to a combined paper-research roster.

    Candidates that fail or have unresolved evidence remain available through
    their own forward tracks, but cannot silently enter a combined paper-book seal.
    The call is deliberately kept at the roster boundary: the monthly runner
    can still accrue every pod. This roster does not authorize real capital.
    """
    from .pod_admission_policy import filter_registered_pod_specs

    return filter_registered_pod_specs(specs, gate=pod_admission_routed, who=who)


# Sealed anchors that predate the enforcement above and DO contain a de-admitted sleeve. Write-once,
# so they are disclosed rather than rewritten. Any read of these must say so.
#
# THIS SET WAS INCOMPLETE AND THAT IS THE POINT OF THE AUDIT BELOW. It named only the options_flow
# window and missed that the 2026-07-22 seals carry `trend_tsmom`, de-admitted the same day. A
# hand-maintained list of the bad rows fails silently, because nothing forces a NEW seal to be
# considered at all -- the omission is invisible until someone re-derives it by hand, which is how
# `multistrat`/`multistrat_ec`/`multistrat_rp` sat undeclared.
#
# The fix is not a longer list. It is SEAL_SLEEVE_AUDIT below, which must classify EVERY seal, and
# a completeness test that fails when one is unclassified. Kept for backwards compatibility.
CONTAMINATED_MULTISTRAT_ANCHORS = {
    ("multistrat_det_ec", "2026-07-27"), ("multistrat_mv", "2026-07-27"),
    ("multistrat_det_ec", "2026-07-28"), ("multistrat_mv", "2026-07-28"),
    ("multistrat_det_ec_ds", "2026-07-28"),
}

# Every sealed multistrat book -> the de-admitted sleeves it contained AT SEAL TIME.
# An empty set means AUDITED CLEAN. Absence means UNCLASSIFIED, which is NOT the same as clean and
# is treated as contaminated by `is_clean_seal` (fail closed).
#
# Why this cannot be derived from commit timestamps, though that was the first design: the seal at
# 2026-07-27 12:43 UTC carries options_flow even though the commit ADMITTING options_flow landed at
# 17:00 UTC. Code runs from the working tree before it is committed, so commit time is a lower bound
# on when a sleeve was live, never a bound on when it was in use. The classification is therefore
# empirical -- from inspecting what each seal actually contains -- and the mechanism that keeps it
# honest is the completeness test, not the derivation.
#
#   trend_tsmom  -- in the spec until the trend->futures swap (3f209e25, 2026-07-27 09:25 UTC)
#   options_flow -- in the spec for a ~4.5h window on 2026-07-27 (b71e3dcc admit -> 62fd2e89 kill)
SEAL_SLEEVE_AUDIT: dict[tuple[str, str], set[str]] = {
    ("multistrat", "2026-07-22"): {"trend_tsmom"},
    ("multistrat_ec", "2026-07-22"): {"trend_tsmom"},
    ("multistrat_rp", "2026-07-22"): {"trend_tsmom"},
    ("multistrat_det_ec", "2026-07-27"): {"options_flow"},
    ("multistrat_mv", "2026-07-27"): {"options_flow"},
    ("multistrat_det_ec", "2026-07-28"): {"options_flow"},
    ("multistrat_mv", "2026-07-28"): {"options_flow"},
    ("multistrat_det_ec_ds", "2026-07-28"): {"options_flow"},
    # Sealed after BOTH de-admissions took effect -- audited clean.
    ("multistrat_mvf", "2026-07-28"): set(),
    ("multistrat_mvf_vt", "2026-07-28"): set(),
}


def seal_sleeves(book_type: str, anchor: str) -> set[str] | None:
    """De-admitted sleeves in this seal. `None` means UNCLASSIFIED — never treat as clean."""
    return SEAL_SLEEVE_AUDIT.get((str(book_type), str(anchor)[:10]))


def is_clean_seal(book_type: str, anchor: str) -> bool:
    """True only for a seal AUDITED to contain no de-admitted sleeve.

    FAILS CLOSED. An unclassified seal is not clean: a new book sealed tomorrow would otherwise
    default to publishable, which is exactly the silent-omission failure this replaces.
    """
    return seal_sleeves(book_type, anchor) == set()


def default_multistrat_specs():
    """Build the default combined paper roster after role-aware admission."""
    from . import forward_ledger as fl
    from . import rotation_pod as rp
    from . import futures_pod as fp
    from . import carry_pod as cp
    from . import tailhedge_pod as th
    from . import country_rotation_pod as crp
    from . import cot_pod as ctp
    # NOTE: options-flow was admitted 2026-07-27 then DE-ADMITTED same day — its edge was a LOOKAHEAD artifact
    # (month-aggregated put/call overlapped the forward-return window; PIT IC 0.013 t=0.61 ~zero). See options_pod.
    return admit_registered_pod_specs(drop_de_admitted([(fl.LEDGER_MODEL_VERSION, "neutral_ls"),
            (rp.ROTATION_MODEL_VERSION, "macro_rotation"),
            # E7/10x-plan 2A: futures TSMOM (Sharpe 0.332) REPLACES the ETF trend_tsmom (~0.02) — same trend family,
            # real contracts, 16x the sleeve Sharpe, same corr_to_SPY -0.02. Swapped at a FRESH anchor (write-once).
            (fp.FUTURES_MODEL_VERSION, "futures_trend"),
            (cp.CARRY_MODEL_VERSION, "carry_curve"),
            # Long-vol previously cleared the narrower overlay test. Under role-routed v2 it remains
            # paper-only until convexity, liquidity, bleed, cost and monitoring evidence is complete.
            (th.TAIL_MT_MODEL_VERSION, "long_vol_tail_mt"),
            # 1G: country/regional-equity rotation — crisis-hedge diversifier (corr +0.065 to the US-sector pod →
            # not redundant; positive dotcom/GFC/COVID). See deterministic_multistrat_specs.
            (crp.COUNTRY_MODEL_VERSION, "country_rotation"),
            (ctp.COT_MODEL_VERSION, "cot_positioning")],  # breadth Tier-1 #1
        who="default_multistrat_specs"), who="default_multistrat_specs")


def deterministic_multistrat_specs():
    """Build the deterministic combined paper roster after role-aware admission.

    Candidates continue accruing through their own forward tracks; only
    admitted legs are eligible for a combined paper-book seal. This does not
    authorize real capital.
    """
    from . import qv_pod as qp
    from . import rotation_pod as rp
    from . import futures_pod as fp
    from . import carry_pod as cp
    from . import tailhedge_pod as th
    from . import country_rotation_pod as crp
    from . import cot_pod as ctp
    from . import credit_pod as cdp
    from . import fx_carry_pod as fxp
    from . import merger_pod as mgp
    # NOTE: options-flow (1B) was DE-ADMITTED 2026-07-27 — lookahead artifact, PIT edge ~zero (see options_pod).
    return admit_registered_pod_specs(drop_de_admitted([(qp.QV_MODEL_VERSION, "qv_factor"),
            (rp.ROTATION_MODEL_VERSION, "macro_rotation"),
            (fp.FUTURES_MODEL_VERSION, "futures_trend"),
            (cp.CARRY_MODEL_VERSION, "carry_curve"),
            (th.TAIL_MT_MODEL_VERSION, "long_vol_tail_mt"),
            # Historical status: admitted 2026-07-27 under the superseded gate (net Sharpe
            # 0.19, corr +0.09 to SPY, -0.07 to the book, and only +0.065 to the US-SECTOR rotation pod → NOT
            # redundant; positive in dotcom/GFC/COVID). Deep 1997+ international ETF panel.
            (crp.COUNTRY_MODEL_VERSION, "country_rotation"),
            # Historical status: COT positioning was admitted 2026-07-28 under the superseded gate
            # (net Sharpe 0.29, H1 0.28/H2 0.35 robust OOS, corr -0.166 to the book, -0.14 to the trend pod).
            (ctp.COT_MODEL_VERSION, "cot_positioning"),
            # Breadth Tier-1 #2 (SALVAGED): IG credit carry (LQD-vs-IEF duration-hedged, Baa spread level-z) —
            # Historically admitted 2026-07-28 under the superseded gate. Matching the Baa (IG)
            # signal to LQD (IG) + a deep 1990+ z-window flips it: net 0.24, H1 0.11/H2 0.52 (both +), corr_book
            # 0.195 (<0.30), corr_carry_curve -0.13 (a distinct credit axis, not the duration pod). Low-weight.
            (cdp.CREDIT_MODEL_VERSION, "credit_carry"),
            # Historical status: G10 FX carry was admitted 2026-07-28 under the superseded gate. A new asset class
            # (currencies): net Sharpe 0.389, H1 0.53/H2 0.25 both +, corr_book -0.161 (<0.30, admits on the Sharpe
            # arm). Risk-ON / crisis-fragile (GFC -0.18) → NOT a hedge; DD-guard/low-weight contains the tail.
            # Analysis via net_return_series; paper seal settles through forward_ledger._fx_fwd_return.
            (fxp.FX_MODEL_VERSION, "fx_carry"),
            # Historical status: merger-arb was admitted under the superseded gate (net Sharpe 0.42, corr
            # -0.13 to the hedge sleeve). It remains available on its individual paper track.
            # CRISIS-FRAGILE (GFC -1.09, maxDD -57%) — a decorrelated return stream, NOT drawdown insurance; the
            # drawdown-stop / risk-parity tracks contain its tail.
            (mgp.MERGER_MODEL_VERSION, "merger_arb")],
        who="deterministic_multistrat_specs"), who="deterministic_multistrat_specs")


# ---------------------------------------------------------------------------
# D5 — MATURE RISK-ALLOCATION layer: PIT-trailing risk-parity + vol-target + crisis/drawdown de-risk.
# Sealed as a PARALLEL track (book_type 'multistrat_rp'), never replacing the equal-capital 'multistrat' book —
# the forward ledger picks the winner. The Goodhart line: risk-ALLOCATION from PIT-trailing vols is legitimate
# (it is not fitting SIGNAL weights, and uses only data available before the anchor).
# ---------------------------------------------------------------------------

MAX_LEVERAGE = 3.0
DD_FLOOR = -0.10        # trailing drawdown at/below which the de-risk scaler hits its floor
MIN_DERISK = 0.5        # never cut gross below 50%
RP_TRAILING_M = 36      # trailing window (months) for PIT vol / combined-vol / drawdown estimation
RP_MIN_OBS = 12


def _pod_net_series(book_type: str):
    """Deterministic pods expose a deep monthly net-return string for PIT vol estimation; equity funds do not
    (their return series is the thin in-sample fund-backtest grid). Returns {ym: net} or None."""
    if book_type == "macro_rotation":
        from . import rotation_pod as rp
        return rp.net_return_series()
    if book_type == "trend_tsmom":
        from . import trend_pod as tp
        return tp.net_return_series()
    if book_type == "futures_trend":
        from . import futures_pod as fp
        return fp.net_return_series()
    if book_type == "carry_curve":
        from . import carry_pod as cp
        return cp.net_return_series()
    if book_type == "long_vol_tail_mt":
        from . import tailhedge_pod as th
        return th.net_return_series()      # defaults to mid-term VIXM
    if book_type == "qv_factor":
        from . import qv_pod as qp
        return qp.net_return_series()      # cached deterministic QV monthly series (factor_pod_series table)
    if book_type == "options_flow":
        from . import options_pod as op
        return op.net_return_series()      # thin (~2yr) options positioning-flow monthly L/S
    if book_type == "country_rotation":
        from . import country_rotation_pod as crp
        return crp.net_return_series()     # 1G — cross-country ETF rotation (deep 1997+), crisis-hedge
    if book_type == "cot_positioning":
        from . import cot_pod as ctp
        return ctp.net_return_series()     # breadth Tier-1 #1 — COT positioning fade-extreme (14 futures)
    if book_type == "credit_carry":
        from . import credit_pod as cdp
        return cdp.net_return_series()     # salvaged — IG credit carry (LQD-vs-IEF, Baa spread)
    if book_type == "fx_carry":
        from . import fx_carry_pod as fxp
        return fxp.net_return_series()     # breadth — G10 FX carry (new asset class; DEX+rate panel)
    if book_type == "merger_arb":
        from . import merger_pod as mgp
        return mgp.net_return_series()     # 2C — deal-completion premium (EDGAR cash deals 2001+)
    return None


_DECLARED_NET_SERIES_BOOKS = {
    "macro_rotation", "trend_tsmom", "futures_trend", "carry_curve", "long_vol_tail_mt",
    "qv_factor", "options_flow", "country_rotation", "cot_positioning", "credit_carry",
    "fx_carry", "merger_arb",
}


def _validated_pod_net_series(book_type: str):
    """Return a numeric monthly series or raise when a declared series is malformed."""
    s = _pod_net_series(book_type)
    if s is None:
        if book_type in _DECLARED_NET_SERIES_BOOKS:
            raise ValueError(f"declared series unavailable for {book_type}")
        return None
    if not isinstance(s, dict):
        raise ValueError(f"invalid series mapping for {book_type}")
    out = {}
    for month, value in s.items():
        invalid = (
            not isinstance(month, str)
            or len(month) not in (7, 10)
            or month[4:5] != "-"
            or not month[:4].isdigit()
            or not month[5:7].isdigit()
            or not 1 <= int(month[5:7]) <= 12
            or (len(month) == 10 and (month[7:8] != "-" or not month[8:10].isdigit()))
            or isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        )
        if not invalid:
            try:
                date.fromisoformat(month if len(month) == 10 else f"{month}-01")
            except ValueError:
                invalid = True
        if invalid:
            raise ValueError(f"invalid series observation for {book_type}")
        out[month] = float(value)
    return out


def _pit_vol(book_type: str, anchor: str, *, window_m: int = RP_TRAILING_M, min_obs: int = RP_MIN_OBS):
    """Annualized PIT trailing vol of a deterministic pod using ONLY months strictly before the anchor (walk-
    forward — no look-ahead, so it is sealable, unlike analyze()'s in-sample vols). None if not estimable."""
    s = _validated_pod_net_series(book_type)
    if not s:
        return None
    ym = str(anchor)[:7]
    months = sorted(m for m in s if m < ym)
    window = months[-window_m:] if window_m else months
    if len(window) < min_obs:
        return None
    v = _std([s[m] for m in window])
    return (v * math.sqrt(12.0)) if v > 0 else None      # monthly -> annualized


# --- MV (edge-aware) capital weighting — the walk-forward-validated alternative to equal-capital ---------------
# Walk-forward OOS (2026-07-27, [[powered-monthly-book-validation]]) showed equal-capital is the WORST scheme
# (it over-allocates to weak pods; catastrophic once the 22.7%-vol tail is 1/N), inverse-vol rewards LOW VOL not
# EDGE, and mean-variance (proportional to trailing mean/variance, capped) held ~the strong pod's Sharpe with
# ~20% less vol / shallower maxDD — and the concentration did NOT overfit (it survived walk-forward). This is that
# scheme, PIT (trailing data only), capped for robustness, so it is Goodhart-defensible and sealable.
MV_MAX_WEIGHT = 0.60     # cap any single pod's capital (robustness — avoid all-in the top pod)
# F7: the PRIMARY allocator is pre-registered in book_registry (multistrat_rp, risk-parity). The
# tracks below still seal in parallel, but they are now a CORRECTED SECONDARY FAMILY, not five
# co-equal candidates to be arbitrated after the fact. See book_registry.PRE_REGISTRATION.
MV_TRAILING_M = 36
MV_MIN_OBS = 18
# Concentration floor for the dominant EQUITY leg (the meanvar_floored track). Plain score-proportional mean-var
# DILUTES the efficient equity leg as pods are added (its share falls 60%->38% going 3->9 pods, and the blend
# Sharpe tracks it down 1.39->1.01 — the "adding proven pods degraded OOS" artifact). Pinning the equity leg at a
# floor and edge-weighting the REST fixes it: the 9-pod OOS recovers to ~1.54 and the added diversifiers help
# (validated 2013-26, floor 0.55/0.60/0.65 -> 1.52/1.54/1.55). Floored at MV_MAX_WEIGHT for symmetry with the cap.
EQUITY_LEG_BOOK = "qv_factor"
# F7: 0.60 is no longer the sweep's answer (0.55/0.60/0.65 -> 1.52/1.54/1.55, chosen after seeing
# them). It is now ONE governance constant: floor == MV_MAX_WEIGHT, i.e. the only sleeve whose edge
# is established sits exactly AT the concentration cap — not diluted below it by adding
# unestablished pods, not allowed above it. It lands on the same number the sweep chose; that is
# stated rather than presented as independent confirmation. See book_registry.EQUITY_FLOOR_RATIONALE.
EQUITY_FLOOR = MV_MAX_WEIGHT


def _pit_meanvar(book_type: str, anchor: str, *, window_m: int = MV_TRAILING_M, min_obs: int = MV_MIN_OBS):
    """PIT trailing edge-per-risk (mean / variance) of a deterministic pod using ONLY months strictly before the
    anchor (walk-forward). Clipped at 0 (a pod with negative trailing mean gets no capital). None if not
    estimable."""
    s = _validated_pod_net_series(book_type)
    if not s:
        return None
    ym = str(anchor)[:7]
    months = sorted(m for m in s if m < ym)
    window = months[-window_m:] if window_m else months
    if len(window) < min_obs:
        return None
    xs = [s[m] for m in window]
    mu = sum(xs) / len(xs)
    var = _std(xs) ** 2
    if var <= 0:
        return None
    return max(0.0, mu / var)


def meanvar_weights(pod_specs, anchor: str, *, max_weight: float = MV_MAX_WEIGHT) -> tuple[dict, dict]:
    """PIT mean-variance capital weights across pods: proportional to max(0, trailing mean/variance), capped at
    max_weight and renormalized (iterative water-fill). Walk-forward — no look-ahead, so it is sealable. Pods
    without a net series (the LLM fund) get the MEDIAN of the estimable raw scores as a neutral stand-in; if NO
    pod is estimable, falls back to equal-capital. Returns (weights, diag). Never raises."""
    if not pod_specs:
        return {}, {"scheme": "meanvar", "fallback": "no_pods", "unallocated_cash": 1.0,
                    "raw_edge": {}, "weights": {}}
    if (
        isinstance(max_weight, bool)
        or not isinstance(max_weight, (int, float))
        or not math.isfinite(max_weight)
        or not 0.0 <= float(max_weight) <= 1.0
    ):
        return ({spec: 0.0 for spec in pod_specs}, {
            "scheme": "meanvar", "fallback": "invalid_max_weight_fail_closed",
            "unallocated_cash": 1.0, "raw_edge": {},
            "weights": {f"{m}/{b}": 0.0 for m, b in pod_specs},
        })
    observed = {}
    source_errors = []
    for spec in pod_specs:
        try:
            observed[spec] = _pit_meanvar(spec[1], anchor)
        except Exception:
            observed[spec] = None
            source_errors.append(spec)
    if source_errors:
        return ({spec: 0.0 for spec in pod_specs}, {
            "scheme": "meanvar", "fallback": "invalid_edge_source_fail_closed",
            "unallocated_cash": 1.0,
            "invalid_edge": [f"{m}/{b}" for m, b in source_errors],
            "raw_edge": {f"{m}/{b}": None for m, b in pod_specs},
            "weights": {f"{m}/{b}": 0.0 for m, b in pod_specs},
        })
    invalid = {
        spec: value for spec, value in observed.items()
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
        )
    }
    if invalid:
        return ({spec: 0.0 for spec in pod_specs}, {
            "scheme": "meanvar", "fallback": "invalid_edge_fail_closed", "unallocated_cash": 1.0,
            "invalid_edge": [f"{m}/{b}" for m, b in invalid],
            "raw_edge": {f"{m}/{b}": None for m, b in pod_specs},
            "weights": {f"{m}/{b}": 0.0 for m, b in pod_specs},
        })
    raw = {
        spec: (max(0.0, float(value)) if value is not None else None)
        for spec, value in observed.items()
    }
    present = [v for v in raw.values() if v is not None]
    n = len(pod_specs)
    unestimable_fallback = not present
    med = _median(present) if present else 1.0
    score = {
        spec: (raw[spec] if raw[spec] is not None else med)
        for spec in pod_specs
    }
    tot = sum(score.values())
    nonpositive_fallback = tot <= 0
    w = (
        {spec: 1.0 / n for spec in pod_specs}
        if nonpositive_fallback
        else {spec: score[spec] / tot for spec in pod_specs}
    )
    if max_weight == 0:
        w = {spec: 0.0 for spec in pod_specs}
    elif max_weight < 1.0:
        for _ in range(8):
            over = {s: v for s, v in w.items() if v > max_weight + 1e-12}
            if not over:
                break
            for s in over:
                w[s] = max_weight
            rem = max(0.0, 1.0 - max_weight * len(over))
            under = {s: w[s] for s in w if s not in over}
            utot = sum(under.values()) or 1.0
            for s in under:
                w[s] = rem * under[s] / utot
    diag = {"scheme": "meanvar", "max_weight": max_weight,
            "fallback": (
                "equal_capital" if unestimable_fallback
                else "equal_capital_nonpositive_edge" if nonpositive_fallback
                else None
            ),
            "unallocated_cash": round(max(0.0, 1.0 - sum(w.values())), 3),
            "raw_edge": {f"{m}/{b}": (round(raw[(m, b)], 4) if raw[(m, b)] is not None else None)
                         for (m, b) in pod_specs},
            "weights": {f"{m}/{b}": round(w[(m, b)], 3) for (m, b) in pod_specs}}
    return w, diag


def meanvar_floored_weights(pod_specs, anchor: str, *, equity_leg: str = EQUITY_LEG_BOOK,
                            floor: float = EQUITY_FLOOR, max_weight: float = MV_MAX_WEIGHT) -> tuple[dict, dict]:
    """CONCENTRATION-FLOORED mean-variance: pin the dominant EQUITY leg at `floor` capital, distribute the
    remaining (1-floor) across the OTHER pods by their PIT mean-variance score. A robust stand-in for
    covariance-aware Markowitz (which would keep the efficient leg dominant on its own) that avoids PIT
    covariance-inversion blow-ups. Fixes the score-proportional failure where adding more positive-edge pods
    enlarges the denominator and cannibalizes the equity leg's share (60%->38% going 3->9 pods) — which made the
    blend Sharpe fall as proven pods were added. With the floor, the diversifier pods improve the non-equity
    sleeve instead of stealing equity weight. PIT/walk-forward (floor is a fixed constant; the rest uses trailing
    mean/var) -> sealable. Falls back to plain mean-var if the equity leg or the others are absent. Returns
    (weights, diag). Never raises."""
    invalid_control = any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not 0.0 <= float(value) <= 1.0
        for value in (floor, max_weight)
    )
    if invalid_control:
        return ({spec: 0.0 for spec in pod_specs}, {
            "scheme": "meanvar_floored", "fallback": "invalid_control_fail_closed",
            "unallocated_cash": 1.0,
            "weights": {f"{m}/{b}": 0.0 for m, b in pod_specs},
        })
    if max_weight == 0:
        return ({spec: 0.0 for spec in pod_specs}, {
            "scheme": "meanvar_floored", "fallback": "zero_max_weight",
            "unallocated_cash": 1.0,
            "weights": {f"{m}/{b}": 0.0 for m, b in pod_specs},
        })
    try:
        for _model_version, book_type in pod_specs:
            _validated_pod_net_series(book_type)
    except Exception:
        return ({spec: 0.0 for spec in pod_specs}, {
            "scheme": "meanvar_floored", "fallback": "invalid_edge_source_fail_closed",
            "unallocated_cash": 1.0,
            "weights": {f"{m}/{b}": 0.0 for m, b in pod_specs},
        })
    others = [sp for sp in pod_specs if sp[1] != equity_leg]
    eq = [sp for sp in pod_specs if sp[1] == equity_leg]
    if not eq or not others:
        return meanvar_weights(pod_specs, anchor, max_weight=max_weight)
    ow, odiag = meanvar_weights(others, anchor, max_weight=1.0)
    if str(odiag.get("fallback", "")).startswith("invalid_"):
        return ({spec: 0.0 for spec in pod_specs}, {
            "scheme": "meanvar_floored", "fallback": odiag["fallback"],
            "unallocated_cash": 1.0,
            "weights": {f"{m}/{b}": 0.0 for m, b in pod_specs},
        })
    otot = sum(ow.values()) or 1.0
    w = {eq[0]: floor}
    for sp in others:
        w[sp] = min(max_weight, (1.0 - floor) * ow[sp] / otot)
    diag = {"scheme": "meanvar_floored", "equity_leg": equity_leg, "equity_floor": floor,
            "max_weight": max_weight,
            "unallocated_cash": round(max(0.0, 1.0 - sum(w.values())), 3),
            "weights": {f"{m}/{b}": round(w[(m, b)], 3) for (m, b) in pod_specs}}
    return w, diag


# --- 1A-b: mechanical per-pod DRAWDOWN STOPS -----------------------------------------------------------------
# The plan's "single most portable piece of the desks' edge, zero infra": pre-committed, non-discretionary
# stops that de-risk a pod as its OWN trailing drawdown deepens. PIT (trailing data only) → sealable. Applied as
# an overlay ON TOP of any base weighting; freed capital redistributes to healthy pods. Sealed as a parallel
# track so the ledger tests whether mechanical stops rescue equal-capital (the worst OOS scheme). NOTE:
# mean-variance already self-de-risks (a drawdown pod has negative trailing edge → ~0 weight), so stops add most
# to EQUAL-CAPITAL, which does not.
DD_STOP_SOFT = -0.08     # begin de-risking a pod at -8% trailing drawdown
DD_STOP_HARD = -0.20     # fully cut to the floor at -20%
DD_STOP_FLOOR = 0.30     # never cut a pod below 30% of its base weight (avoid whipsaw-to-zero)


def _pit_drawdown(book_type: str, anchor: str, *, window_m: int = MV_TRAILING_M, min_obs: int = MV_MIN_OBS):
    """PIT trailing max drawdown (<=0) of a pod's cumulative net return over months strictly before the anchor.
    None if not estimable. Walk-forward → no look-ahead."""
    s = _validated_pod_net_series(book_type)
    if not s:
        return None
    ym = str(anchor)[:7]
    months = sorted(m for m in s if m < ym)
    window = months[-window_m:] if window_m else months
    if len(window) < min_obs:
        return None
    eq = 1.0
    pk = 1.0
    dd = 0.0
    for m in window:
        eq *= (1.0 + s[m])
        pk = max(pk, eq)
        dd = min(dd, eq / pk - 1.0)
    return dd


def _dd_scaler(dd, *, soft: float = DD_STOP_SOFT, hard: float = DD_STOP_HARD, floor: float = DD_STOP_FLOOR) -> float:
    """Mechanical stop: 1.0 above `soft`, linear down to `floor` between soft and hard, `floor` below hard."""
    if dd is None or dd >= soft:
        return 1.0
    if dd <= hard:
        return floor
    frac = (soft - dd) / (soft - hard)     # 0..1 as dd goes soft..hard
    return round(1.0 - frac * (1.0 - floor), 3)


def drawdown_stop_weights(base_weights: dict, pod_specs, anchor: str, **kw) -> tuple[dict, dict]:
    """Apply mechanical per-pod drawdown stops to a base capital-weight dict, renormalized to preserve gross
    (freed capital → healthy pods). PIT → sealable. Returns (weights, diag). Never raises."""
    try:
        scal = {sp: _dd_scaler(_pit_drawdown(sp[1], anchor), **kw) for sp in pod_specs}
    except Exception:
        return ({spec: 0.0 for spec in pod_specs}, {
            "scheme": "drawdown_stops", "fallback": "invalid_source_fail_closed",
            "unallocated_cash": 1.0,
            "weights": {f"{m}/{b}": 0.0 for m, b in pod_specs},
        })
    w = {sp: base_weights.get(sp, 0.0) * scal[sp] for sp in pod_specs}
    tot = sum(w.values()) or 1.0
    w = {sp: v / tot for sp, v in w.items()}
    diag = {"scheme": "drawdown_stops", "soft": DD_STOP_SOFT, "hard": DD_STOP_HARD, "floor": DD_STOP_FLOOR,
            "scalers": {f"{m}/{b}": scal[(m, b)] for (m, b) in pod_specs},
            "weights": {f"{m}/{b}": round(w[(m, b)], 3) for (m, b) in pod_specs}}
    return w, diag


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        return None
    return xs[n // 2] if n % 2 else 0.5 * (xs[n // 2 - 1] + xs[n // 2])


def riskparity_weights(pod_specs, anchor: str) -> tuple[dict, dict]:
    """PIT risk-parity capital weights across pods: inverse of each pod's PIT-trailing vol, normalized. Pods
    without a deterministic vol estimate (the equity fund) get the MEDIAN of the available vols (a neutral
    stand-in). If NO pod is estimable, fall back to equal-capital (logged). Returns (weights, diag). Never
    raises."""
    try:
        vols = {spec: _pit_vol(spec[1], anchor) for spec in pod_specs}
    except Exception:
        return ({spec: 0.0 for spec in pod_specs}, {
            "scheme": "risk_parity_pit", "fallback": "invalid_source_fail_closed",
            "unallocated_cash": 1.0,
        })
    present = [v for v in vols.values() if v and v > 0]
    if not present:
        n = len(pod_specs)
        return ({spec: 1.0 / n for spec in pod_specs},
                {"scheme": "equal_capital_fallback", "reason": "no PIT vol estimable at anchor"})
    med = _median(present)
    filled = {spec: (v if (v and v > 0) else med) for spec, v in vols.items()}
    inv = {spec: 1.0 / filled[spec] for spec in pod_specs}
    tot = sum(inv.values()) or 1.0
    w = {spec: inv[spec] / tot for spec in pod_specs}
    return (w, {"scheme": "risk_parity_pit",
                "pod_vol_pit": {f"{mv}/{bt}": round(filled[(mv, bt)], 4) for mv, bt in pod_specs},
                "vol_estimated": {f"{mv}/{bt}": (vols[(mv, bt)] is not None) for mv, bt in pod_specs}})


def _combined_trailing_stats(pod_specs, w: dict, anchor: str, *, window_m: int = RP_TRAILING_M):
    """(annualized combined trailing vol, trailing drawdown) of the risk-parity-weighted DETERMINISTIC pods over
    the common trailing window strictly before the anchor. Used for the vol-target leverage + drawdown guard.
    (None, None) if too little history. Never raises."""
    series = {}
    for spec in pod_specs:
        try:
            s = _validated_pod_net_series(spec[1])
        except Exception:
            return None, None
        if s:
            series[spec] = s
    if not series:
        return None, None
    ym = str(anchor)[:7]
    month_sets = [set(m for m in s if m < ym) for s in series.values()]
    months = sorted(set.intersection(*month_sets)) if month_sets else []
    window = months[-window_m:]
    if len(window) < 6:
        return None, None
    wsub = {spec: abs(w.get(spec, 0.0)) for spec in series}
    tot = sum(wsub.values()) or 1.0
    wsub = {spec: v / tot for spec, v in wsub.items()}
    combined = [sum(wsub[spec] * series[spec][m] for spec in series) for m in window]
    cvol = _std(combined) * math.sqrt(12.0)
    eq, peak, dd = 1.0, 1.0, 0.0
    for r in combined:
        eq *= (1.0 + r); peak = max(peak, eq); dd = min(dd, eq / peak - 1.0)
    return (cvol if cvol > 0 else None), dd


def _derisk_factor(crisis: bool, drawdown, *, dd_floor: float = DD_FLOOR, min_g: float = MIN_DERISK) -> float:
    """Gross-exposure scaler in [min_g, 1.0]: cut to 0.6 in a credit crisis, and scale linearly toward min_g as
    the trailing drawdown approaches dd_floor. Take the more conservative (lower) of the two."""
    g = 1.0
    if crisis:
        g = min(g, 0.6)
    if drawdown is not None and drawdown < 0:
        frac = min(1.0, abs(drawdown) / abs(dd_floor))
        g = min(g, 1.0 - frac * (1.0 - min_g))
    return round(max(min_g, g), 3)


def _anchor_crisis(conn, anchor: str) -> bool:
    try:
        from .regime_qv_engine import _regime_state
        ym = str(anchor)[:7]
        st = _regime_state(conn, [f"{ym}-28"])
        return bool(st.get(f"{ym}-28", {}).get("crisis"))
    except Exception:
        return False


def persist_multistrat_riskparity(anchor: str, *, pod_specs=None, target_vol: float = VOL_TARGET,
                                  max_leverage: float = MAX_LEVERAGE,
                                  out_model_version: str = "combined_multistrat:v1",
                                  label: str = "multistrat_rp", region: str = "us") -> dict:
    """The MATURE risk-allocation book, sealed as a PARALLEL track to the equal-capital multistrat book: PIT
    risk-parity capital weights x vol-target leverage (from PIT-trailing combined vol) x crisis/drawdown de-risk,
    applied to the pods' name weights, then unioned and sealed write-once. NEVER trades or moves money. Never
    raises."""
    from . import forward_ledger as fl
    from sqlalchemy import text
    pod_specs = pod_specs or default_multistrat_specs()
    w, wdiag = riskparity_weights(pod_specs, anchor)
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            cvol, ddown = _combined_trailing_stats(pod_specs, w, anchor)
            lev = min(max_leverage, target_vol / cvol) if (cvol and cvol > 0) else 1.0
            crisis = _anchor_crisis(conn, anchor)
            g = _derisk_factor(crisis, ddown)
            scale = {spec: w[spec] * lev * g for spec in pod_specs}
            merged, sectors = {}, {}
            for (mv, bt) in pod_specs:
                rows = conn.execute(text(
                    "SELECT symbol, weight, sector FROM paper_book_positions "
                    "WHERE model_version=:mv AND book_type=:bt AND anchor_date=:a"),
                    {"mv": mv, "bt": bt, "a": anchor}).fetchall()
                if not rows:
                    return {"ok": False, "error": f"pod {mv}/{bt} missing at {anchor}", "anchor": anchor}
                for sym, wt, sec in rows:
                    merged[sym] = merged.get(sym, 0.0) + scale[(mv, bt)] * float(wt)
                    sectors[sym] = sec
            merged = {s: v for s, v in merged.items() if abs(v) > 1e-9}
            if not merged:
                return {"ok": False, "error": "empty_allocated_book", "anchor": anchor,
                        "meanvar_floored": wdiag}
            diag, commit = fl._persist_book(conn, anchor, out_model_version, label, merged, sectors, region)
    except Exception as e:
        log.warning("persist_multistrat_riskparity failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": out_model_version, "book_type": label,
            "pods": [f"{mv}/{bt}" for mv, bt in pod_specs], "n_positions": len(merged),
            "risk_parity": wdiag, "leverage": round(lev, 2), "derisk_factor": g,
            "crisis": crisis, "trailing_vol_ann": (round(cvol, 4) if cvol else None),
            "trailing_drawdown": (round(ddown, 4) if ddown is not None else None),
            "diagnostics": diag, "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def persist_multistrat_book(anchor: str, *, pod_specs=None, out_model_version: str = "combined_multistrat:v1",
                            label: str = "multistrat", drawdown_stops: bool = False, region: str = "us") -> dict:
    """CROSS-model-version combined book: equal-capital merge of pods that live under DIFFERENT model_versions
    (unlike persist_combined_book, which merges book_types within ONE arm). pod_specs = [(model_version,
    book_type), ...]; reads each pod's sealed weights at `anchor`, equal-capital sums (Goodhart-clean), and
    persists+seals the merged book under (out_model_version, label). The symbols are disjoint (stocks vs sector
    ETFs), so the merge is a clean union — a market-neutral equity book + a sector-rotation hedge overlay. Never
    raises."""
    from . import forward_ledger as fl
    from ..db import get_engine
    from sqlalchemy import text
    pod_specs = pod_specs or default_multistrat_specs()
    # base = equal-capital (1/N, Goodhart-clean). Optional 1A-b overlay: mechanical per-pod drawdown stops.
    w = {spec: 1.0 / len(pod_specs) for spec in pod_specs}
    ddiag = None
    if drawdown_stops:
        w, ddiag = drawdown_stop_weights(w, pod_specs, anchor)
    try:
        with get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            merged, sectors = {}, {}
            for mv, bt in pod_specs:
                rows = conn.execute(text(
                    "SELECT symbol, weight, sector FROM paper_book_positions "
                    "WHERE model_version=:mv AND book_type=:bt AND anchor_date=:a"),
                    {"mv": mv, "bt": bt, "a": anchor}).fetchall()
                if not rows:
                    return {"ok": False, "error": f"pod {mv}/{bt} missing at {anchor}", "anchor": anchor}
                for sym, wt, sec in rows:
                    merged[sym] = merged.get(sym, 0.0) + w[(mv, bt)] * float(wt)
                    sectors[sym] = sec
            merged = {s: v for s, v in merged.items() if abs(v) > 1e-9}
            if not merged:
                return {"ok": False, "error": "empty_allocated_book", "anchor": anchor}
            diag, commit = fl._persist_book(conn, anchor, out_model_version, label, merged, sectors, region)
    except Exception as e:
        log.warning("persist_multistrat_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": out_model_version, "label": label,
            "pods": [f"{mv}/{bt}" for mv, bt in pod_specs], "n_positions": len(merged), "diagnostics": diag,
            "drawdown_stops": ddiag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def persist_multistrat_mv(anchor: str, *, pod_specs=None, max_weight: float = MV_MAX_WEIGHT,
                          out_model_version: str = "combined_multistrat:v1",
                          label: str = "multistrat_mv", region: str = "us") -> dict:
    """MEAN-VARIANCE (edge-aware) combined book, sealed as a PARALLEL track to equal-capital + risk-parity — the
    forward ledger arbitrates all three. PIT-trailing mean/variance capital weights (capped, walk-forward — the
    scheme that won the OOS horse-race, [[powered-monthly-book-validation]]) applied to each pod's sealed name
    weights, unioned and sealed write-once. Requires every leg to expose a net series (use
    deterministic_multistrat_specs). NEVER trades or moves money. Never raises."""
    from . import forward_ledger as fl
    from sqlalchemy import text
    pod_specs = pod_specs or deterministic_multistrat_specs()
    w, wdiag = meanvar_weights(pod_specs, anchor, max_weight=max_weight)
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            merged, sectors = {}, {}
            for (mv, bt) in pod_specs:
                rows = conn.execute(text(
                    "SELECT symbol, weight, sector FROM paper_book_positions "
                    "WHERE model_version=:mv AND book_type=:bt AND anchor_date=:a"),
                    {"mv": mv, "bt": bt, "a": anchor}).fetchall()
                if not rows:
                    return {"ok": False, "error": f"pod {mv}/{bt} missing at {anchor}", "anchor": anchor}
                for sym, wt, sec in rows:
                    merged[sym] = merged.get(sym, 0.0) + w[(mv, bt)] * float(wt)
                    sectors[sym] = sec
            merged = {s: v for s, v in merged.items() if abs(v) > 1e-9}
            if not merged:
                return {"ok": False, "error": "empty_allocated_book", "anchor": anchor,
                        "meanvar": wdiag}
            diag, commit = fl._persist_book(conn, anchor, out_model_version, label, merged, sectors, region)
    except Exception as e:
        log.warning("persist_multistrat_mv failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": out_model_version, "book_type": label,
            "pods": [f"{mv}/{bt}" for mv, bt in pod_specs], "n_positions": len(merged),
            "meanvar": wdiag, "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def persist_multistrat_mvf(anchor: str, *, pod_specs=None, floor: float = EQUITY_FLOOR,
                           equity_leg: str = EQUITY_LEG_BOOK, out_model_version: str = "combined_multistrat:v1",
                           label: str = "multistrat_mvf", region: str = "us") -> dict:
    """CONCENTRATION-FLOORED mean-variance combined book — a FOURTH parallel track alongside equal-capital (label
    'multistrat'), score-proportional mean-var ('multistrat_mv'), and risk-parity ('multistrat_riskparity'). Pins
    the equity leg at `floor` and edge-weights the rest, fixing the score-proportional dilution that made adding
    proven pods LOOK like it degraded OOS Sharpe (9-pod score-prop ~1.01 vs floored ~1.54). The forward ledger
    arbitrates all four allocators head-to-head. Requires every leg to expose a net series (use
    deterministic_multistrat_specs). NEVER trades or moves money. Never raises."""
    from . import forward_ledger as fl
    from sqlalchemy import text
    pod_specs = pod_specs or deterministic_multistrat_specs()
    w, wdiag = meanvar_floored_weights(pod_specs, anchor, equity_leg=equity_leg, floor=floor)
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            merged, sectors = {}, {}
            for (mv, bt) in pod_specs:
                rows = conn.execute(text(
                    "SELECT symbol, weight, sector FROM paper_book_positions "
                    "WHERE model_version=:mv AND book_type=:bt AND anchor_date=:a"),
                    {"mv": mv, "bt": bt, "a": anchor}).fetchall()
                if not rows:
                    return {"ok": False, "error": f"pod {mv}/{bt} missing at {anchor}", "anchor": anchor}
                for sym, wt, sec in rows:
                    merged[sym] = merged.get(sym, 0.0) + w[(mv, bt)] * float(wt)
                    sectors[sym] = sec
            merged = {s: v for s, v in merged.items() if abs(v) > 1e-9}
            if not merged:
                return {"ok": False, "error": "empty_allocated_book", "anchor": anchor,
                        "meanvar_floored": wdiag}
            diag, commit = fl._persist_book(conn, anchor, out_model_version, label, merged, sectors, region)
    except Exception as e:
        log.warning("persist_multistrat_mvf failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": out_model_version, "book_type": label,
            "pods": [f"{mv}/{bt}" for mv, bt in pod_specs], "n_positions": len(merged),
            "meanvar_floored": wdiag, "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


# Vol-targeting for the INVESTABLE-PRODUCT track. The floored-MV book is the best Sharpe allocator (~1.54) but
# runs only ~3% annual vol -> ~5% return, because it's a market-neutral equity leg + futures/FX pods. Investors
# buy RETURN, not Sharpe. Scaling the book to a vol target (notional/gross leverage at ~rf — NOT retail cash
# margin, which carry would destroy) is Sharpe-NEUTRAL but ~doubles the absolute return at the retail-realistic 2x
# cap. This is the single most product-relevant lever the structural-innovations research surfaced.
MVF_VT_TARGET_VOL = 0.10        # 10% annual vol target
MVF_VT_MAX_LEVERAGE = 2.0      # retail-realistic cap (the book wants ~3.3x; the cap binds)
MVF_VT_MIN_LEVERAGE = 0.5


def persist_multistrat_mvf_vt(anchor: str, *, pod_specs=None, floor: float = EQUITY_FLOOR,
                              target_vol: float = MVF_VT_TARGET_VOL, max_leverage: float = MVF_VT_MAX_LEVERAGE,
                              out_model_version: str = "combined_multistrat:v1",
                              label: str = "multistrat_mvf_vt", region: str = "us") -> dict:
    """VOL-TARGETED floored-mean-var book — the investable-PRODUCT track. Takes the floored-MV allocation (best
    Sharpe) and scales it by a PIT vol-target leverage (target_vol / trailing book vol, clamped to
    [MIN,MAX]_LEVERAGE) so the ~3%-vol book delivers a competitive absolute RETURN. Leverage is notional/gross
    (the equity leg is L/S gross; futures/carry/FX embed financing at ~rf) — NOT cash margin. Sharpe-neutral vs
    the mvf track; the forward ledger records the levered return. A 5th parallel allocator track. NEVER trades."""
    from . import forward_ledger as fl
    from sqlalchemy import text
    pod_specs = pod_specs or deterministic_multistrat_specs()
    w, wdiag = meanvar_floored_weights(pod_specs, anchor, floor=floor)
    cvol, dd = _combined_trailing_stats(pod_specs, w, anchor)
    lev = min(max_leverage, max(MVF_VT_MIN_LEVERAGE, target_vol / cvol)) if (cvol and cvol > 0) else 1.0
    lev = round(lev, 3)
    ws = {spec: w[spec] * lev for spec in w}
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            merged, sectors = {}, {}
            for (mv, bt) in pod_specs:
                rows = conn.execute(text(
                    "SELECT symbol, weight, sector FROM paper_book_positions "
                    "WHERE model_version=:mv AND book_type=:bt AND anchor_date=:a"),
                    {"mv": mv, "bt": bt, "a": anchor}).fetchall()
                if not rows:
                    return {"ok": False, "error": f"pod {mv}/{bt} missing at {anchor}", "anchor": anchor}
                for sym, wt, sec in rows:
                    merged[sym] = merged.get(sym, 0.0) + ws[(mv, bt)] * float(wt)
                    sectors[sym] = sec
            merged = {s: v for s, v in merged.items() if abs(v) > 1e-9}
            if not merged:
                return {"ok": False, "error": "empty_allocated_book", "anchor": anchor,
                        "meanvar_floored": wdiag}
            diag, commit = fl._persist_book(conn, anchor, out_model_version, label, merged, sectors, region)
    except Exception as e:
        log.warning("persist_multistrat_mvf_vt failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": out_model_version, "book_type": label,
            "pods": [f"{mv}/{bt}" for mv, bt in pod_specs], "n_positions": len(merged),
            "leverage": lev, "trailing_vol": round(cvol, 4) if cvol else None, "target_vol": target_vol,
            "meanvar_floored": wdiag, "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


# --------------------------------------------------------------------------- #
# Phase 6-A — the macro-aware allocator track (prereg-macro-overlay-v1.md,     #
# book_registry.MO_PRE_REGISTRATION). Sizing only, never directional.          #
# --------------------------------------------------------------------------- #
MO_FRAGILE_TRIO = ("fx_carry", "merger_arb", "credit_carry")
MO_FRAGILE_FLOOR = 0.6
MO_PRESSURE_RAMP = (0.0, 1.5)
MO_CPI_THRESHOLD = 3.0
MO_CPI_MONTHS = 12
MO_VOL_UPLIFT = 1.2
MO_STATE_STALENESS_DAYS = 45


def _mo_fragility_scalar(pressure) -> float:
    """1.0 at pressure <= 0, linear to MO_FRAGILE_FLOOR at >= +1.5. Missing -> 1.0."""
    if pressure is None:
        return 1.0
    lo, hi = MO_PRESSURE_RAMP
    if pressure <= lo:
        return 1.0
    if pressure >= hi:
        return MO_FRAGILE_FLOOR
    return 1.0 - (1.0 - MO_FRAGILE_FLOOR) * (pressure - lo) / (hi - lo)


_MACRO_ALLOCATOR_PAYLOAD_KEYS = {
    "schema_version", "owner_profile_id", "region", "state_content_hash",
    "model_content_hash", "input_manifest_hash", "asof_date", "generated_at",
    "accepted_at", "acceptance_created_at", "effective_from_anchor",
    "stdc_phase", "ewi_hedge_pressure_monitor", "sustained_inflation",
}


def _canonical_macro_allocator_payload_hash(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _canonical_timestamp(value) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value).replace(" ", "T")


def _utc_timestamp(value):
    from datetime import datetime as _datetime, timezone as _timezone

    parsed = _datetime.fromisoformat(_canonical_timestamp(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timezone-aware timestamp required")
    return parsed.astimezone(_timezone.utc)


def _mo_overlay_state(conn, anchor: str, owner_profile_id: str | None = None) -> dict:
    """Declared overlay inputs from the governed cycle-state row + archival CPI.

    Reads accepted macro_cycle_state rows with its own declared staleness bound
    (45d — the monthly cadence gap; fetch_cycle_state's 7d product bound is
    deliberately not reused). Missing/stale state -> neutral defaults. Never raises.
    """
    from sqlalchemy import text as _text
    import os as _os
    import math as _math
    from datetime import date as _date, datetime as _datetime, time as _time, timezone as _timezone
    from ..fund_policy.macro_state_acceptance import (
        is_sha256 as _is_sha256,
        loads_strict_json as _loads_strict_json,
        validate_allocator_acceptance_artifacts as _validate_acceptance_artifacts,
    )

    owner_profile_id = owner_profile_id or _os.getenv(
        "FUND_OWNER_PROFILE_ID", "pilot_project_owner_personal_fund"
    )
    out = {
        "crisis": False,
        "pressure": None,
        "sustained_inflation": False,
        "state_asof": None,
        "state_governance": "no_accepted_state",
        "owner_profile_id": owner_profile_id,
        "effective_from_anchor": None,
    }
    try:
        anchor_date = _date.fromisoformat(str(anchor)[:10])
        anchor_end = _datetime.combine(anchor_date, _time.max, tzinfo=_timezone.utc)
        row = conn.execute(_text(
            "SELECT s.asof_date, s.generated_at, s.content_hash, s.model_content_hash, "
            "s.input_manifest_hash, a.allocator_payload_json, a.allocator_payload_hash, "
            "a.independent_review_sha256, a.owner_acceptance_sha256, "
            "a.accepted_at, a.created_at "
            "FROM macro_cycle_state s JOIN macro_cycle_state_acceptance a "
            "ON a.state_content_hash=s.content_hash "
            "AND a.model_content_hash=s.model_content_hash "
            "AND a.input_manifest_hash=s.input_manifest_hash "
            "WHERE s.region='us' AND s.governance_status='accepted' "
            "AND a.owner_profile_id=:owner AND a.region=s.region "
            "AND a.status='accepted_for_paper_allocator' "
            "AND s.asof_date<=:a "
            "ORDER BY s.asof_date DESC, s.generated_at DESC LIMIT 1"),
            {"a": anchor, "owner": owner_profile_id}).fetchone()
        if row:
            if not all(_is_sha256(value) for value in (row[2], row[3], row[4], row[6], row[7], row[8])):
                return out
            payload_raw = row[5]
            try:
                serialized_payload = payload_raw if isinstance(payload_raw, (str, bytes)) else json.dumps(payload_raw)
                payload = _loads_strict_json(serialized_payload)
            except Exception:
                return out
            if not isinstance(payload, dict) or set(payload) != _MACRO_ALLOCATOR_PAYLOAD_KEYS:
                return out
            expected = {
                "schema_version": "1.0",
                "owner_profile_id": owner_profile_id,
                "region": "us",
                "state_content_hash": str(row[2]),
                "model_content_hash": str(row[3]),
                "input_manifest_hash": str(row[4]),
                "asof_date": str(row[0])[:10],
            }
            if any(payload.get(key) != value for key, value in expected.items()):
                return out
            if _canonical_macro_allocator_payload_hash(payload) != str(row[6]):
                return out
            phase = payload.get("stdc_phase")
            allowed_phases = {
                "early_cycle", "mid_cycle", "late_cycle", "tightening",
                "recession_tight", "recession_easing",
            }
            pressure = payload.get("ewi_hedge_pressure_monitor")
            if (
                phase not in allowed_phases
                or not isinstance(payload.get("sustained_inflation"), bool)
                or (
                    pressure is not None
                    and (
                        isinstance(pressure, bool)
                        or not isinstance(pressure, (int, float))
                        or not _math.isfinite(float(pressure))
                    )
                )
            ):
                return out
            try:
                generated_at = _utc_timestamp(row[1])
                payload_generated_at = _utc_timestamp(payload.get("generated_at"))
                accepted_at = _utc_timestamp(row[9])
                created_at = _utc_timestamp(row[10])
                payload_accepted_at = _utc_timestamp(payload.get("accepted_at"))
                payload_created_at = _utc_timestamp(payload.get("acceptance_created_at"))
                effective_from_anchor = _date.fromisoformat(payload.get("effective_from_anchor"))
            except Exception:
                return out
            if (
                payload_generated_at != generated_at
                or payload_accepted_at != accepted_at
                or payload_created_at != created_at
                or not generated_at <= accepted_at <= created_at <= anchor_end
                or effective_from_anchor < accepted_at.date()
                or anchor_date < effective_from_anchor
            ):
                return out
            if not _validate_acceptance_artifacts(
                owner_profile_id=owner_profile_id,
                allocator_payload_hash=str(row[6]),
                independent_review_sha256=str(row[7]),
                owner_acceptance_sha256=str(row[8]),
                accepted_at=str(payload["accepted_at"]),
                acceptance_created_at=str(payload["acceptance_created_at"]),
                effective_from_anchor=str(payload["effective_from_anchor"]),
            ):
                return out
            asof = str(row[0])[:10]
            age = (anchor_date - _date.fromisoformat(asof)).days
            if 0 <= age <= MO_STATE_STALENESS_DAYS:
                out["state_asof"] = asof
                out["state_governance"] = "accepted"
                out["effective_from_anchor"] = str(effective_from_anchor)
                out["crisis"] = phase in ("recession_tight", "recession_easing")
                out["pressure"] = float(pressure) if pressure is not None else None
                out["sustained_inflation"] = payload["sustained_inflation"] is True
    except Exception as e:
        log.warning("_mo_overlay_state failed (neutral defaults): %s", e)
    return out


def persist_multistrat_mvf_mo(anchor: str, *, pod_specs=None, floor: float = EQUITY_FLOOR,
                              target_vol: float = MVF_VT_TARGET_VOL, max_leverage: float = MVF_VT_MAX_LEVERAGE,
                              out_model_version: str = "combined_multistrat:v1",
                              label: str = "multistrat_mvf_mo", region: str = "us",
                              owner_profile_id: str | None = None) -> dict:
    """MACRO-AWARE floored-mean-var vol-target book (Phase 6-A; book:v1-mo).

    persist_multistrat_mvf_vt plus the three pre-registered SIZING mechanisms
    (prereg-macro-overlay-v1.md): M1 crisis/drawdown de-risk via the existing
    _derisk_factor (the state mvf_vt computes and discards), M2 fragile-trio
    scalar (fx_carry/merger_arb/credit_carry x [1.0..0.6] on LTDC pressure),
    M3 inflation-state vol uplift (sustained CPI>3% -> trailing vol x1.2 before
    the vol-target division). All monotone, always-on, never directional.
    A 6th parallel allocator track — zero mutation of the sealed five. NEVER trades."""
    from datetime import date as _date, datetime as _datetime, timezone as _timezone
    from . import forward_ledger as fl
    from sqlalchemy import text
    try:
        anchor_date = _date.fromisoformat(str(anchor)[:10])
    except ValueError:
        return {"ok": False, "error": "invalid_anchor_date", "anchor": anchor}
    if anchor_date < _datetime.now(_timezone.utc).date():
        return {"ok": False, "error": "retrospective_macro_seal_prohibited", "anchor": anchor}
    pod_specs = pod_specs or deterministic_multistrat_specs()
    w, wdiag = meanvar_floored_weights(pod_specs, anchor, floor=floor)
    cvol, dd = _combined_trailing_stats(pod_specs, w, anchor)
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            mo = _mo_overlay_state(conn, anchor, owner_profile_id=owner_profile_id)
            scalars = {spec: (_mo_fragility_scalar(mo["pressure"]) if spec[1] in MO_FRAGILE_TRIO else 1.0)
                       for spec in pod_specs}
            cvol_adj = cvol * (MO_VOL_UPLIFT if mo["sustained_inflation"] else 1.0) if cvol else cvol
            lev = min(max_leverage, max(MVF_VT_MIN_LEVERAGE, target_vol / cvol_adj)) if (cvol_adj and cvol_adj > 0) else 1.0
            g = _derisk_factor(mo["crisis"], dd)
            lev = round(lev * g, 3)
            ws = {spec: w[spec] * scalars[spec] * lev for spec in w}
            merged, sectors = {}, {}
            for (mv, bt) in pod_specs:
                rows = conn.execute(text(
                    "SELECT symbol, weight, sector FROM paper_book_positions "
                    "WHERE model_version=:mv AND book_type=:bt AND anchor_date=:a"),
                    {"mv": mv, "bt": bt, "a": anchor}).fetchall()
                if not rows:
                    return {"ok": False, "error": f"pod {mv}/{bt} missing at {anchor}", "anchor": anchor}
                for sym, wt, sec in rows:
                    merged[sym] = merged.get(sym, 0.0) + ws[(mv, bt)] * float(wt)
                    sectors[sym] = sec
            merged = {s: v for s, v in merged.items() if abs(v) > 1e-9}
            if not merged:
                return {"ok": False, "error": "empty_allocated_book", "anchor": anchor,
                        "meanvar_floored": wdiag}
            diag, commit = fl._persist_book(conn, anchor, out_model_version, label, merged, sectors, region)
    except Exception as e:
        log.warning("persist_multistrat_mvf_mo failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": out_model_version, "book_type": label,
            "paper_track_only": True, "capital_deployment_authorized": False,
            "pods": [f"{mv}/{bt}" for mv, bt in pod_specs], "n_positions": len(merged),
            "leverage": lev, "trailing_vol": round(cvol, 4) if cvol else None,
            "macro_overlay": {**mo, "fragile_scalar": round(_mo_fragility_scalar(mo["pressure"]), 3),
                              "derisk_g": round(_derisk_factor(mo["crisis"], dd), 3),
                              "vol_uplift_applied": mo["sustained_inflation"]},
            "meanvar_floored": wdiag, "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def multistrat_analysis(*, use_db: bool = True) -> dict:
    """THE PAYOFF: does adding each ORTHOGONAL hedge pod to the equity market-neutral book reduce risk further?
    Puts the equity book (neutral_ls) and the deterministic hedge pods (sector-rotation + cross-asset trend) on
    the SAME grid (the easy_games anchors) and reports equity-only vs equity+rotation vs equity+rotation+trend —
    the decorrelation_ratio should DROP as each decorrelated pod is added. IN-SAMPLE (2024-25, ~19 anchors ->
    underpowered; the powered argument is each pod's DEEP standalone backtest + its low cross-correlation:
    corr(trend,rotation)=0.10 (n=285), corr_to_SPY -0.16/-0.17). Never raises."""
    from . import fund_backtest as fbt
    from . import rotation_pod as rp
    from . import trend_pod as tp
    bt = fbt.run(use_db=use_db)
    frs = bt.get("fund_return_series", {})
    if "neutral_ls" not in frs:
        return {"ok": False, "error": "no_equity_book"}
    anchors = sorted(frs["neutral_ls"])
    eq = frs["neutral_ls"]
    rot = rp.rotation_return_series(anchors, horizon_months=12) if use_db else {a: 0.0 for a in anchors}
    trd = tp.trend_return_series(anchors, horizon_months=12) if use_db else {a: 0.0 for a in anchors}
    two = analyze({"neutral_ls": eq, "macro_rotation": rot}, pods=["neutral_ls", "macro_rotation"])
    three = analyze({"neutral_ls": eq, "macro_rotation": rot, "trend_tsmom": trd},
                    pods=["neutral_ls", "macro_rotation", "trend_tsmom"])
    eq_only = analyze({"neutral_ls": eq, "_dup": dict(eq)},
                      pods=["neutral_ls", "_dup"])  # equity-only reference (dup pod -> its own vol, no diversification)
    return {"ok": True, "n_anchors": len(anchors),
            "equity_book_vol": (eq_only.get("pod_vol") or {}).get("neutral_ls"),
            "equity_plus_rotation": two,
            "equity_plus_rotation_plus_trend": three,
            "note": "IN-SAMPLE ~19 anchors (underpowered). The powered argument is each pod's DEEP standalone "
                    "backtest + LOW cross-correlation: corr(trend,rotation)=0.10 (n=285), corr_to_SPY -0.16/-0.17. "
                    "Admission via pod_admission (both hedges pass the crisis-hedge branch)."}


def run(*, use_db: bool = True, pods=None) -> dict:
    """Run fund_backtest, then analyze the pod aggregation. Never raises."""
    from . import fund_backtest as fbt
    bt = fbt.run(use_db=use_db)
    frs = bt.get("fund_return_series", {})
    all_pods = analyze(frs, pods=list(frs))                    # all funds (shows the redundancy)
    diversified = analyze(frs, pods=list(pods or DEFAULT_PODS))  # the honest MN + core combo
    return {"test": "combined_book", "use_db": use_db, "n_anchors": bt.get("n_anchors"),
            "all_pods": all_pods, "diversified_pair": diversified,
            "caveats": bt.get("caveats", [])}


def _summary(o) -> str:
    L = [f"COMBINED BOOK / POD AGGREGATION (use_db={o['use_db']}): anchors={o['n_anchors']}"]
    for key in ("all_pods", "diversified_pair"):
        d = o.get(key) or {}
        if not d.get("ok"):
            L.append(f"  [{key}] {d.get('error')}"); continue
        L.append(f"  [{key}] pods={d['pods']} pod_vol={d['pod_vol']}")
        L.append(f"      corr={d['pod_corr_matrix']}")
        for name, s in d["schemes"].items():
            tag = "  [SEALED PAPER]" if name == d["sealed_scheme"] else "  [illustrative]"
            L.append(f"      {name:14s}{tag} Sharpe={s['sharpe']} vol={s['ann_vol']} maxDD={s['max_drawdown']} "
                     f"decorr={s['decorrelation_ratio']} lev@{d['vol_target']}=x{s['vol_target_leverage']}")
        L.append(f"      -> {d['decorrelation_note']}")
    L.append("  NOTE: the sealed/forward-tracked combined book is EQUAL-CAPITAL (Goodhart-clean); inverse-vol is "
             "analysis only.")
    for c in o.get("caveats", []):
        L.append(f"    - {c}")
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    res = run(use_db="--no-db" not in sys.argv)
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
