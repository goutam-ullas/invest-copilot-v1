# app/evals/book_registry.py
"""Pre-registration for the DETERMINISTIC book (F7) — one primary, declared before the outcome.

`arm_registry.PRE_REGISTRATION` does this properly for the LLM arms: one primary comparison,
Bonferroni over a stated secondary family, validity conditions that void the run rather than the
result. Its scope is the LLM arms only. The deterministic book had no equivalent, and instead sealed
FIVE allocator tracks in parallel — `multistrat`, `multistrat_rp`, `multistrat_mv`, `multistrat_mvf`,
`multistrat_mvf_vt` — each documented as "the forward ledger arbitrates all five head-to-head".

Committing to five predictions and reporting the winner is a 5-way max-statistic. It is the same
selection the ledger was built to prevent, arriving one layer up. This file fixes that by naming one
primary IN ADVANCE and demoting the rest to a corrected secondary family.

    from .book_registry import PRE_REGISTRATION, PRIMARY_ALLOCATOR, registration_sha
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

REGISTRATION_ID = "book:v1"
COMMITTED = "2026-07-31"

# ---------------------------------------------------------------------------
# The primary allocator — chosen on PRINCIPLE, and deliberately not the best backtest
# ---------------------------------------------------------------------------
# In-sample Sharpe by scheme: equal_capital 0.684, risk_parity 1.231, meanvar 1.199,
# meanvar_floored 1.661. The floored mean-variance track is the best of these and is NOT the primary,
# because "backtests best" is exactly the criterion pre-registration exists to neutralise.
#
# The argument for risk-parity, stated so it can be attacked:
#
#   1. F6 found that NO pod's standalone Sharpe clears a multiplicity-corrected bar (best,
#      merger_arb, at 0.870). Edge-weighted schemes — meanvar and both floored variants — allocate in
#      proportion to per-pod edge ESTIMATES. Weighting by a quantity the evidence cannot establish is
#      an unsupported claim compounded across ten pods.
#   2. Risk-parity needs only each pod's volatility, which is far better identified than its mean and
#      is estimable PIT from trailing data (`combined_book._pit_vol`, walk-forward).
#   3. Equal-capital is not the conservative default it appears to be. Pod vols span 5.0%
#      (qv_factor) to 30.9% (merger_arb); equal CAPITAL is therefore wildly unequal RISK, and it
#      hands ~1/N of the book's variance to the pods with the worst-documented crisis behaviour.
#      It is unfitted because it is not thinking, which is not the same as being unbiased.
#
# So the primary makes the fewest claims the evidence does not support. If the forward record later
# shows edge-weighting winning, that is a finding — but it must be reported against THIS primary, at
# the corrected alpha, not swapped in silently.
PRIMARY_ALLOCATOR = "multistrat_rp"          # PIT risk-parity (combined_book.persist_multistrat_riskparity)
CONTROL_ALLOCATOR = "multistrat"             # equal-capital 1/N — the naive baseline to beat

SECONDARY_ALLOCATORS = ("multistrat_mv", "multistrat_mvf", "multistrat_mvf_vt")

# ---------------------------------------------------------------------------
# EQUITY_FLOOR, re-derived from an argument rather than a sweep
# ---------------------------------------------------------------------------
# `combined_book.EQUITY_FLOOR = 0.60` was selected after observing OOS Sharpes of 1.52 / 1.54 / 1.55
# at floors 0.55 / 0.60 / 0.65, in a function whose docstring then certified it Goodhart-clean because
# "the floor is a fixed constant". The numeric damage is trivial — the plateau is 3bps wide — but the
# reasoning pattern (diagnose an unwelcome result, engineer a constant that removes it, certify the
# fix as clean) is the thing to kill.
#
# The argued replacement uses ONE governance parameter instead of two fitted ones:
#   * MV_MAX_WEIGHT = 0.60 is a concentration CAP: no single pod may exceed 60% of capital.
#   * The equity leg is the only sleeve whose edge is MEASURED (long-only active form: FF5+MOM
#     alpha +1.51%, t = 2.90 — independently reproduced 2026-08-20 at +1.57%, t 2.74, via a
#     simpler equal-weight top-tercile construction, so it does not depend on book_construction's
#     caps/capacity/turnover machinery).
#
#     ⚠ "ESTABLISHED" WAS TOO STRONG, AND THE DEFLATED SHARPE IS WHY. This line previously cited
#     "deflated-Sharpe probability 0.9915". That figure holds only at n_trials = 1 — i.e. as if
#     `qv` had been specified in advance. `deflated_sharpe.py`'s own docstring says the opposite:
#     "factor_blend.BLENDS holds NINE candidate specifications ... and `qv` was selected. A Sharpe
#     chosen as the best of nine is not the same evidence as a Sharpe specified in advance."
#     Measured across the ladder on the active series (259 months):
#
#         n_trials = 1  -> 0.9968   (the figure previously quoted)
#         n_trials = 9  -> 0.887    FAILS the 0.95 bar  <-- the family the module itself names
#         n_trials = 22 -> 0.786    FAILS
#
#     So the edge is real and its MULTIPLICITY claim is not. Read this floor as resting on a
#     measured-but-not-search-survivable edge; that is a weaker justification than the original
#     wording implied, and it is stated here rather than quietly carried.
#   * An established edge should therefore sit AT the concentration limit — neither diluted below it
#     by adding unestablished pods, nor allowed above it.
# Floor == cap == the single governance constant. It lands on the same 0.60 the sweep chose; that is
# stated plainly rather than presented as independent confirmation.
EQUITY_FLOOR_RATIONALE = "floor == concentration cap (MV_MAX_WEIGHT); the one established edge sits at the limit"

# ---------------------------------------------------------------------------
# Role-routed admission (F10) — the gate erred in BOTH directions
# ---------------------------------------------------------------------------
# A single standalone-Sharpe bar penalised hedges that work (long_vol_tail_mt: Sharpe -0.03, deflated
# probability 0.132 — and +84% in COVID, +22.1% mean across crises) while passing alpha pods that
# break in crises (merger_arb GFC -43.2%, credit_carry -18.1%, fx_carry -17.1%, all clearing
# corr < 0.30). A pod must now declare its ROLE and be judged on the test that matches it.
POD_ADMISSION_POLICY_VERSION = "pod-admission:v2"
POD_ADMISSION_POLICY_COMMITTED = "2026-08-03"
POD_ADMISSION_EVIDENCE_SCHEMA_VERSION = "pod-admission-evidence:v2"
POD_ADMISSION_BARS = {
    "alpha_min_deflated_probability": 0.95,
    "alpha_max_crisis_loss": -0.25,
    "fair_weather_corr_delta": 0.20,
    "minimum_stress_windows": 2,
    "diversifier_min_relative_risk_reduction": 0.05,
}

ROLE_TESTS = {
    "alpha": ["versioned evidence with source, run id, date and methodology",
              "positive net-of-cost return and Sharpe under a validated turnover/financing cost model",
              "frozen walk-forward selection and completed positive net holdout",
              "implementation feasible; borrow evidence mandatory when the sleeve shorts",
              "deflated_sharpe > 0.95 at the family n_trials",
              "leave-one-out corr to book < 0.30",
              "tail-conditional corr does not exceed unconditional by > 0.20 (not fair-weather)",
              "stress panel: no single named crisis worse than -25%"],
    "hedge": ["versioned evidence with source, run id, date and methodology",
              "stress panel: positive in a majority of covered crisis windows",
              "at least 2 covered windows — otherwise hedging is unverified",
              "tail-conditional corr to book <= unconditional",
              "measured positive convexity",
              "sufficient capacity and feasible stress exits",
              "annual bleed <= predeclared premium budget",
              "measured implementation cost within budget",
              "implementation feasible independently of its estimated cost",
              "active pre-registered forward monitor tracks both bleed and crisis payoff",
              "NO standalone-Sharpe bar — insurance is expected to bleed in calm markets"],
    "diversifier": ["versioned evidence with source, run id, date and methodology",
                    "leave-one-out corr to book < 0.30",
                    "tail-conditional corr does not exceed unconditional by > 0.20",
                    "at least 2 covered crisis-stress windows",
                    "leave-one-out portfolio risk reduction >= 5% on the predeclared metric",
                    "turnover is measured and within its predeclared limit",
                    "validated turnover-aware costs leave positive net contribution",
                    "sufficient capacity and feasible stress exits",
                    "implementation feasible",
                    "NO standalone-Sharpe bar — the job is portfolio risk reduction"],
}

# ---------------------------------------------------------------------------
# DE-ADMITTED pods that keep accruing — deliberately, as controls
# ---------------------------------------------------------------------------
# A de-admitted pod should keep sealing. Accrual is free and deterministic, and the forward track
# TESTS THE DE-ADMISSION DECISION, which otherwise never gets checked. `options_flow` is the sharpest
# case: it was killed because its backtested edge was a LOOK-AHEAD artifact (month-aggregated
# put/call volume overlapped the forward-return window; PIT IC 0.013, t 0.61). A forward track cannot
# contain look-ahead, so it is a clean out-of-sample test of whether anything was ever there. Killing
# the track would make that unfalsifiable.
#
# But a descriptive label is not enough. Without a pre-commitment, a de-admitted pod that looks good
# in 2027 is a candidate for quiet promotion, and the effective search space has grown without the
# statistics noticing. So the label carries a USE RULE, registered now:
#
#   * its forward result is reported as a CONTROL / falsification test, never as a book candidate;
#   * re-admission requires a NEW registration id with family_size incremented — never a promotion
#     in place;
#   * it is excluded from any combined-book figure regardless of how it performs.
DE_ADMITTED: dict[str, dict[str, Any]] = {
    "options_flow": {
        "de_admitted_on": "2026-07-27",
        "reason": "edge was a look-ahead artifact — month-aggregated put/call overlapped the "
                  "forward-return window; PIT IC 0.013 (t 0.61), ~zero",
        "keeps_accruing": True,
        "why_keep": "a forward track cannot contain look-ahead, so it independently tests the "
                    "de-admission; ~zero forward IC CONFIRMS the kill, non-zero would be a finding",
    },
    "trend_tsmom": {
        "de_admitted_on": "2026-07-27",
        "reason": "superseded by futures_tsmom — same trend family on real contracts, ~16x the "
                  "sleeve Sharpe at the same corr_to_SPY",
        "keeps_accruing": True,
        "why_keep": "runs as the ETF-proxy control for the futures pod; divergence between them "
                    "measures what the instrument switch was actually worth",
    },
}

DE_ADMITTED_USE_RULE = (
    "reported as a CONTROL only; re-admission requires a new registration id with family_size "
    "incremented; excluded from any combined-book figure regardless of performance"
)


PRE_REGISTRATION: dict[str, Any] = {
    "registration_id": REGISTRATION_ID,
    "committed": COMMITTED,
    "scope": "deterministic multistrat book (combined_book.deterministic_multistrat_specs)",

    "primary": {
        "comparison": f"{PRIMARY_ALLOCATOR} vs {CONTROL_ALLOCATOR}",
        "metric": "net Sharpe of the sealed monthly book",
        "threshold": "paired mean excess > 0 AND anchor-block bootstrap frac>0 >= 0.95",
        "rationale": "risk-parity claims only vols, which are identified; edge-weighting claims "
                     "per-pod means, which F6 shows are not established",
        "note": "deliberately NOT the best-backtesting scheme — see the argument in this module",
    },
    "secondary": [{"comparison": f"{a} vs {CONTROL_ALLOCATOR}", "metric": "net Sharpe"}
                  for a in SECONDARY_ALLOCATORS],
    "multiplicity": {
        "method": "bonferroni",
        "family_size": len(SECONDARY_ALLOCATORS),
        "nominal_alpha": 0.05,
        "adjusted_alpha": round(0.05 / len(SECONDARY_ALLOCATORS), 5),
        "note": "applies to SECONDARY allocators only; the primary is a single pre-declared test. "
                "Adding an allocator raises family_size and requires a NEW registration id.",
    },
    "pod_admission": {
        "policy_version": POD_ADMISSION_POLICY_VERSION,
        "evidence_schema_version": POD_ADMISSION_EVIDENCE_SCHEMA_VERSION,
        "committed": POD_ADMISSION_POLICY_COMMITTED,
        "supersedes": "role-routed-admission:v1",
        "routed_by": "declared role",
        "bars": POD_ADMISSION_BARS,
        "roles": ROLE_TESTS,
        "n_trials_for_deflation": 22,
        "n_trials_note": "22 pod modules; a LOWER BOUND — the memos document a repair loop "
                         "(credit HYG->LQD, COT v1->v2, carry v1->v2->per-market) that the "
                         "statistics never saw",
    },
    "equity_floor": {"value": 0.60, "rationale": EQUITY_FLOOR_RATIONALE},
    "de_admitted_controls": {"pods": sorted(DE_ADMITTED), "use_rule": DE_ADMITTED_USE_RULE},
    "validity_conditions": [
        "outcome winsorization OFF (realized.WINSOR_REALIZED_ENABLED is False)",
        "exit-side terminal marks ON (deep_backbone._forward_mark with the window guard)",
        "tradeable-universe entry filter applied (price + ADV, PIT)",
        "CIs from the circular block bootstrap with block = horizon / anchor spacing",
        "corr-to-book computed LEAVE-ONE-OUT, never against a book containing the pod",
    ],
    "known_open": [
        "F9: costs are still one global constant, entry-side only in the equity leg",
        "F12: the value factor uses SF1 report-date ratios, so it blends value with 1q reversal",
        "F3b: book_public_record credits unsettled names 0 return at full weight",
        "no PIT borrow data exists; borrow remains an assumption with a mandatory sweep",
    ],
}


# ---------------------------------------------------------------------------
# book:v2 — the quality/value weight question, registered BEFORE the sweep runs
# ---------------------------------------------------------------------------
# F12 rebuilt the value factor's denominators from the anchor price. Re-running the nine-spec
# landscape afterwards, ONLY the factor the fix targeted moved:
#
#     value     0.478 -> 0.769   (price denominator — F12 targets it)
#     quality   0.418 -> 0.416   (no price denominator)
#     momentum  0.308 -> 0.307   (price-only, no fundamental denominator)
#     lowvol    0.262 -> 0.266   (no price denominator)
#
# Three placebos that should not move, and did not. So the mechanism is established, and the live
# question is NOT "value beats qv" — that is a post-hoc read on the searched sample. It is: the
# 50/50 blend was calibrated when the value input was contaminated with ~1 quarter of price
# reversal, so is 50/50 still right now that the input is repaired?
#
# Asking costs a larger family. That is priced here, in advance, rather than after seeing the sweep.
V2_REGISTRATION_ID = "book:v2"
V2_COMMITTED = "2026-07-31"
V2_WEIGHT_SWEEP = (0.4, 0.5, 0.6, 0.7, 0.8, 1.0)      # w_value; w_quality = 1 - w_value
V2_N_TRIALS = 15                                       # 9 existing specs + 6 sweep points

V2_PRE_REGISTRATION: dict[str, Any] = {
    "registration_id": V2_REGISTRATION_ID,
    "committed": V2_COMMITTED,
    "supersedes_family_of": REGISTRATION_ID,
    "question": ("is w_value = 0.5 still optimal once the value factor's denominators are repaired "
                 "(F12)? NOT 'is value better than qv'"),
    "primary": {
        "test": "argmax-by-alpha over V2_WEIGHT_SWEEP differs from 0.5 AND that blend clears "
                "deflated Sharpe > 0.95 at n_trials = 15",
        "metric": "FF5+MOM alpha t-stat on the ACTIVE (long-only vs sector-matched universe) return",
        "why_active": "the deployable form; the long/short book is retired (alpha 0.08%, t 0.09)",
        "deflation": "realised dispersion of all 15 trial Sharpes — NOT the analytic fallback, "
                     "which produced a spurious 0.9382 earlier in this workstream",
    },
    "secondary": [
        {"test": "walk-forward selection over the enlarged spec set", "note": "qv currently wins 201/223"},
        {"test": "horizon robustness at 90d and 180d", "note": "the search used 30d"},
        {"test": "size-slice robustness, large-cap vs mid-cap"},
    ],
    "multiplicity": {"method": "bonferroni", "family_size": 3, "nominal_alpha": 0.05,
                     "adjusted_alpha": round(0.05 / 3, 5)},
    "validity_conditions": [
        "full post-remediation pipeline (no outcome winsorization, exit-side marks, tradeable "
        "universe, per-instrument costs on sum|dw|)",
        "PLACEBO RE-CHECK: quality/momentum/lowvol must stay ~unchanged across the sweep, since the "
        "sweep does not touch them — if they move, the harness is wrong, not the finding",
        "deflation uses realised trial dispersion",
    ],
    "decision_rule": {
        "switch_requires_all": [
            "primary clears (argmax != 0.5 AND deflated Sharpe > 0.95 at n_trials=15)",
            "walk-forward prefers the new weight in a clear majority of months",
            "direction consistent across BOTH horizons and BOTH size slices",
            "this registration committed BEFORE any reseal",
        ],
        "otherwise": "keep 50/50 and PUBLISH THE NEGATIVE with equal prominence — '50/50 is robust "
                     "to repairing value' is a real finding",
        "not_permitted": ["reseal without a new registration", "a finer sweep after seeing the "
                          "coarse one", "changing the metric", "dropping a slice that disagrees"],
    },
}


# ---------------------------------------------------------------------------
# book:v1-mo — the macro-aware allocator track (Phase 6-A, prereg-macro-overlay-v1.md)
# ---------------------------------------------------------------------------
# Adding an allocator raises family_size and requires a NEW registration id (the rule
# PRE_REGISTRATION itself states). This registration EXTENDS the secondary family to include
# `multistrat_mvf_mo` without editing the sealed book:v1 dict above.
MO_REGISTRATION_ID = "book:v1-mo"
MO_COMMITTED = "2026-08-06"
MO_SECONDARY_ALLOCATORS = SECONDARY_ALLOCATORS + ("multistrat_mvf_mo",)

MO_PRE_REGISTRATION: dict[str, Any] = {
    "registration_id": MO_REGISTRATION_ID,
    "committed": MO_COMMITTED,
    "supersedes_family_of": REGISTRATION_ID,
    "declaration": "docs/forecasting/prereg-macro-overlay-v1.md",
    "track": "multistrat_mvf_mo",
    "mechanisms": {
        "m1_drawdown_crisis_derisk": "_derisk_factor(crisis, dd); crisis = US stdc_phase in "
                                     "{recession_tight, recession_easing}, staleness <= 45d",
        "m2_fragile_trio_scalar": "fx_carry/merger_arb/credit_carry weight x [1.0 .. 0.6] linear on "
                                  "LTDC pressure in [0, +1.5] (ewi_hedge_pressure construction)",
        "m3_inflation_cov_uplift": "trailing 12 published US CPI-yoy ALL > 3.0% -> trailing vol x 1.2 "
                                   "before the vol-target division",
    },
    "constants_frozen": {"fragile_floor": 0.6, "pressure_ramp": [0.0, 1.5],
                         "cpi_threshold_pct": 3.0, "cpi_months": 12,
                         "vol_uplift": 1.2, "state_staleness_days": 45},
    "secondary": [{"comparison": f"{a} vs {CONTROL_ALLOCATOR}", "metric": "net Sharpe"}
                  for a in MO_SECONDARY_ALLOCATORS],
    "multiplicity": {
        "method": "bonferroni",
        "family_size": len(MO_SECONDARY_ALLOCATORS),
        "nominal_alpha": 0.05,
        "adjusted_alpha": round(0.05 / len(MO_SECONDARY_ALLOCATORS), 5),
        "note": "F7 restated: six parallel sealed tracks are a selection surface; any 'mvf_mo wins' "
                "claim must clear the corrected alpha against the control.",
    },
    "kill_criteria": "forward maxDD or vol worse than multistrat_mvf_vt over the first 24 matured "
                     "anchors with no offsetting crisis-window protection -> retire the label",
    "no_sharpe_claim": "risk-model/sizing track; the paired backtest reads risk metrics only",
}


def mo_registration_sha() -> str:
    return hashlib.sha256(
        json.dumps(MO_PRE_REGISTRATION, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def registration_sha() -> str:
    """SHA-256 over the registration, so a later edit is detectable the way mu:v1's hash makes a
    quiet universe change detectable. A changed registration means a NEW id, not a quiet edit."""
    return hashlib.sha256(
        json.dumps(PRE_REGISTRATION, sort_keys=True, default=str).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# POWER DECLARATION — a bar may not be set without knowing whether it can be cleared
# ---------------------------------------------------------------------------
# TWO registrations in this repo set bars that no true effect of the observed size could clear on
# the data available, and both are on the books as KILLs:
#
#   N3 exclusion book   bar 0.90, observed 0.824 -> power 0.363; 80% power needs 112 years
#   arm C calibration   bar 0.90, observed 0.772 -> power 0.296; 80% power needs 175 years
#
# Neither is evidence of absence. Both had confirmed mechanisms. The lesson was written down at the
# time — "compute achievable power BEFORE choosing a threshold" — with no instrument to enforce it,
# so the next registration could repeat it for free. This is that instrument.
#
# NOTE THE TRAP IT ENCODES. The bars are written as "bootstrap fraction > 0 must be >= 0.90", and
# that fraction is itself a random variable. Where it lands ON AVERAGE (N3: 0.90 at ~41 years) is
# NOT the probability of CLEARING the bar (N3: 0.90 needs ~112 years). The recorded "~43 years" was
# the flattering quantity. `design_power` reports both and gates on the second.
POWER_DECLARATION_REQUIRED_FROM = "2026-08-20"

# Registrations committed BEFORE the requirement. Grandfathered rather than retro-invalidated —
# the same principle that keeps a sealed book's identity when its analysis series moves. Adding an
# id here is NOT a way to skip the gate: the date above is what makes the list closed.
GRANDFATHERED_NO_POWER_DECLARATION = frozenset({
    REGISTRATION_ID, V2_REGISTRATION_ID, MO_REGISTRATION_ID,
})


def validate_power_declaration(reg: dict) -> dict:
    """Refuse a registration whose bar cannot be cleared at the effect it claims to look for.

    A registration must carry a `power` block:

        "power": {"bar": 0.90, "n_periods": 259, "target_power": 0.80,
                  "observed_fraction": 0.82}      # OR "delta_ir": 0.16
                  # optional: "periods_per_year", "block" (>1 for overlapping observations)

    Returns {"ok": bool, ...}. Never raises — the caller decides whether to refuse the run.
    """
    from . import design_power as dp

    rid = str(reg.get("registration_id") or "")
    if rid in GRANDFATHERED_NO_POWER_DECLARATION:
        return {"ok": True, "registration_id": rid, "grandfathered": True,
                "note": f"committed before {POWER_DECLARATION_REQUIRED_FROM}; "
                        "not retro-invalidated. New registrations must declare power."}

    block = reg.get("power")
    if not isinstance(block, dict):
        return {"ok": False, "registration_id": rid, "reason": "no_power_declaration",
                "detail": ("a registration must declare the bar, the sample size and the effect it "
                           "is looking for, so achievable power is known BEFORE the run")}

    missing = [k for k in ("bar", "n_periods", "target_power") if block.get(k) is None]
    if not any(block.get(k) is not None for k in ("observed_fraction", "delta_ir")):
        missing.append("observed_fraction|delta_ir")
    if missing:
        return {"ok": False, "registration_id": rid, "reason": "incomplete_power_declaration",
                "missing": missing}

    try:
        a = dp.assess_bar(
            bar=float(block["bar"]), n_periods=float(block["n_periods"]),
            observed_fraction=block.get("observed_fraction"), delta_ir=block.get("delta_ir"),
            periods_per_year=float(block.get("periods_per_year", 12.0)),
            block=float(block.get("block", 1.0)), target_power=float(block["target_power"]),
            label=rid)
    except Exception as e:  # noqa: BLE001 — a malformed declaration is a refusal, not a crash
        return {"ok": False, "registration_id": rid, "reason": "malformed_power_declaration",
                "detail": str(e)[:200]}
    if not a.get("ok"):
        return {"ok": False, "registration_id": rid, "reason": "power_assessment_failed",
                "detail": a.get("reason")}
    return {"ok": bool(a["achievable"]), "registration_id": rid, "assessment": a,
            "reason": None if a["achievable"] else "bar_not_achievable",
            "detail": a["verdict"]}


def describe() -> dict:
    return {"registration_id": REGISTRATION_ID, "committed": COMMITTED,
            "registration_sha": registration_sha(),
            "primary_allocator": PRIMARY_ALLOCATOR, "control": CONTROL_ALLOCATOR,
            "secondary": list(SECONDARY_ALLOCATORS),
            "adjusted_alpha": PRE_REGISTRATION["multiplicity"]["adjusted_alpha"]}
