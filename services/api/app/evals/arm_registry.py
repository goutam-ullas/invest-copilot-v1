# app/evals/arm_registry.py
"""The arm registry and its PRE-REGISTRATION — fixed before any outcome exists.

Why a registry at all. An "arm" is a specific combination of (family, model, prompt
version, pack tier, elicitation version). Once several arms accrue in parallel,
reporting whichever one looks best afterwards is p-hacking with extra steps: with
nine seat ICs already published and no correction, a false winner is expected by
construction. So the primary comparison, its threshold, the multiplicity plan and
the kill criterion are written HERE, in code, before a single forward return exists
— git history is the registration, and a table row can be edited quietly.

Why these particular arms. The repo already ran this experiment once, and the result
argues against the obvious design: on n=734, the assumption-derived signal had the
better orth-IC (0.108 vs 0.068) but a far worse realised long/short (t 0.54 vs 2.24)
and half the top-decile skew (1.52 vs 3.72), the paired bootstrap put
frac>0 at 0.857 — failing a 95% bar — and the BLEND beat both. So the structured arm
does not get to be the default; it runs beside a holistic arm and the ledger decides.

Two controls, doing different jobs:
  * a DETERMINISTIC control gives an absolute anchor, so arm-vs-arm cannot become a
    treadmill of mutually-bad arms;
  * a NULL control (deterministic hash) measures the floor the pipeline produces from
    pure noise — which is -0.067, not zero, so a threshold quoted against zero
    overstates every result.

Nothing in this module calls a model. The sampler is gated separately and refuses
without explicit authorisation.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any

from . import measurement_universe as mu

MODEL_VERSION = "arm_registry:v1"

# Hard spend gate. Distinct from PROCESS_GATES_LLM_ENABLED: that one permits
# *scoring* tiers to run, this one permits *sampling* to spend money.
ARMS_LLM_SPEND_AUTHORIZED = os.getenv("ARMS_LLM_SPEND_AUTHORIZED", "0").lower() in ("1", "true", "yes")

# Recorded per-call costs, so a run can be priced before it is authorised.
# From scripts/monthly_forward_book_run.sh: ~$40/run at ~150 names across both arms
# (~$8 gpt-4o + ~$32 Opus), five LLM calls per name.
COST_PER_NAME_ANCHOR_USD = {
    "gpt-4o": 0.053,
    "claude-opus-4-8": 0.21,
    # MEASURED for opus-4-8; reused as the opus-5 proxy because the published
    # 5-series per-token prices are not confirmed here (llm_usage deliberately
    # carries no exact price row for them either, and routes through the family
    # tier for the same reason). Estimates involving opus-5 are APPROXIMATE.
    # The number matters: an unpriced model estimates a real run at $0.00, and a
    # spend gate that reports zero is not gating anything.
    "claude-opus-5": 0.21,
    "deterministic": 0.0,
    "null": 0.0,
}


# ---------------------------------------------------------------------------
# arms
# ---------------------------------------------------------------------------

FAMILY_STRUCTURED = "structured"
FAMILY_HOLISTIC = "holistic"
FAMILY_DETERMINISTIC = "deterministic"
FAMILY_NULL = "null"
# R7 — blind-then-reconcile. A distinct FAMILY, not a variant of `structured`,
# because what changes is the EVIDENCE ORDER, not the elicitation schema.
FAMILY_BLIND = "blind_reconcile"

ARMS: dict[str, dict[str, Any]] = {
    # The user's actual bet: a narrative-rich model reading a pack and emitting a
    # judgement, with NO driver schema imposed. Primary arm because the recorded
    # head-to-head favours it on the convexity-aware metric the eval author declared
    # correct, and because it is the hypothesis under test.
    "holistic:v1": {
        "family": FAMILY_HOLISTIC,
        "model": "claude-opus-4-8",
        "prompt_ver": "holistic_v1",
        "pack_tier": "standard",
        "elicitation_ver": "ordinal+convexity+claims",
        "emits": ["ordinal_score", "ev_asymmetry", "narrative", "claims", "citations"],
        "role": "retired",
        "superseded_by": "holistic:v2",
    },
    # R7 — the architectural answer to F1 (consensus anchoring), which is confirmed
    # on fresh data: the LA sits at 9.7% median divergence from the Street with 9.5%
    # direction disagreement, i.e. it agrees on direction ~90% of the time.
    #
    # Prompt-level "ignore the anchor" is PROVEN COSMETIC (the cutoff-leakage work:
    # PIT∩Oracle Jaccard 0.43-0.54, the model self-reports compliance while reciting
    # what it already knows). So the fix has to be structural — withhold the anchor
    # rather than ask for it to be ignored:
    #
    #   pass 1  form assumptions with consensus AND spot price REMOVED from the pack
    #   pass 2  reprice deterministically through the frozen kernel
    #   pass 3  REVEAL consensus, require a falsifiable reconciliation of the delta
    #
    # This is the same shape as the one architecture here with measured LLM alpha
    # (independent assumptions repriced through a deterministic kernel, orth-IC 0.106
    # vs QV). A NEW arm id, never an edit to an accruing one: arms are keyed by
    # (family, model, prompt_ver, pack_tier, elicitation_ver), so editing forks the
    # arm and orphans the evidence already gathered under it.
    #
    # Why it is NOT blocked by the XE level bias: the readout is RANK-based
    # (rho / orth-IC) and a level offset cancels in a rank statistic. What would
    # block it is a corrupted ORDERING, and that was tested — rank independence is
    # real (pooled rho 0.180 vs weighted within-sector 0.150).
    "blind_reconcile:v1": {
        "family": FAMILY_BLIND,
        "model": "claude-opus-4-8",   # matches the accruing arms so the comparison is paired
        "prompt_ver": "blind_reconcile_v1",
        "pack_tier": "standard_blind",   # consensus + spot REMOVED
        "elicitation_ver": "assumptions+reconciliation+claims",
        "emits": ["g_base", "terminal_margin", "reconciliation", "claims", "citations"],
        "role": "retired",
        "superseded_by": "blind_reconcile:v2",
    },
    # Typed assumptions fed to the frozen kernel. Retained because it is attributable
    # per driver, not because it is expected to win.
    "structured:v1": {
        "family": FAMILY_STRUCTURED,
        "model": "claude-opus-4-8",
        "prompt_ver": "structured_v1",
        "pack_tier": "standard",
        "elicitation_ver": "g_triple+terminal_margin+y1+variant_deltas+claims",
        "emits": ["g_bear", "g_base", "g_bull", "terminal_margin", "y1_growth",
                  "p_bear", "p_base", "p_bull", "variant_deltas", "claims", "citations"],
        "role": "retired",
        "superseded_by": "structured:v2",
    },
    # Absolute anchor. Zero LLM, so it can accrue immediately and its cells are
    # always available for pairing.
    # ---- v2: the same three arms on claude-opus-5 -------------------------
    # Repointed 2026-07-31, BEFORE any forward cell accrued, which is the only
    # cheap moment to do it. Arms are keyed by
    # (family, model, prompt_ver, pack_tier, elicitation_ver), so a model change
    # IS a new arm whether or not the id changes; editing the v1 entries in place
    # would have silently re-labelled opus-4-8 process evidence as opus-5.
    #
    # The v1 arms stay REGISTERED and retired rather than deleted: they hold the
    # P2/P3 probe evidence (reproducibility, asymmetric persuadability, the flat
    # 0.25/0.50/0.25 prior) and that evidence is only interpretable if the arm it
    # was gathered under is still describable.
    #
    # Prompt/pack/elicitation are IDENTICAL to v1 by construction, so the v1->v2
    # difference is the model and nothing else.
    "holistic:v2": {
        "family": FAMILY_HOLISTIC,
        "model": "claude-opus-5",
        "prompt_ver": "holistic_v1",
        "pack_tier": "standard",
        "elicitation_ver": "ordinal+convexity+claims",
        "emits": ["ordinal_score", "ev_asymmetry", "narrative", "claims", "citations"],
        "role": "primary",
        "supersedes": "holistic:v1",
    },
    "blind_reconcile:v2": {
        "family": FAMILY_BLIND,
        "model": "claude-opus-5",
        "prompt_ver": "blind_reconcile_v1",
        "pack_tier": "standard_blind",
        "elicitation_ver": "assumptions+reconciliation+claims",
        # CORRECTED at v2, then corrected AGAIN the same day. The v1 entry declared
        # only five fields, but the blind prompt IS the structured prompt with the
        # {bar} block deleted, so it elicits the full driver set including the
        # probability triple — the stale list made `emits_probability_triple` report
        # False for an arm where P3 is perfectly measurable.
        #
        # My first correction then OVERSHOT: it added reconciliation /
        # revised_g_base / delta_drivers, which come from PASS 3. Accrual runs
        # `sample_arm`, i.e. PASS 1 ONLY, so those were never elicited and the
        # registration was describing an arm nobody was running. `emits` must
        # describe what the ACCRUAL path produces, or the arm key is fiction.
        #
        # Pass 1 is the right SIGNAL source and that is deliberate: the blind
        # estimate is the anchor-independent view, which is exactly what the R7
        # comparison isolates. The pass-3 reconciliation readout (`anchor_pull`)
        # is a PROCESS probe run separately via sample_blind_reconcile(), not a
        # per-cell field. Recorded here so the gap is a decision, not an omission.
        "emits": ["g_bear", "g_base", "g_bull", "terminal_margin", "y1_growth",
                  "p_bear", "p_base", "p_bull", "claims", "citations"],
        "accrual_pass": "blind_forecast_only",
        "process_probe": "anchor_pull via sample_blind_reconcile (separate run)",
        "role": "secondary",
        "supersedes": "blind_reconcile:v1",
    },
    "structured:v2": {
        "family": FAMILY_STRUCTURED,
        "model": "claude-opus-5",
        "prompt_ver": "structured_v1",
        "pack_tier": "standard",
        "elicitation_ver": "g_triple+terminal_margin+y1+variant_deltas+claims",
        "emits": ["g_bear", "g_base", "g_bull", "terminal_margin", "y1_growth",
                  "p_bear", "p_base", "p_bull", "variant_deltas", "claims", "citations"],
        "role": "secondary",
        "supersedes": "structured:v1",
    },
    "control_deterministic:v1": {
        "family": FAMILY_DETERMINISTIC,
        "model": "deterministic",
        "prompt_ver": None,
        "pack_tier": "minimal",
        "elicitation_ver": "qv+momentum_spine",
        "emits": ["value", "quality", "momentum"],
        "role": "control",
    },
    # Measures the floor, computed at readout time and never stored.
    "control_null:v1": {
        "family": FAMILY_NULL,
        "model": "null",
        "prompt_ver": None,
        "pack_tier": None,
        "elicitation_ver": "deterministic_hash",
        "emits": [],
        "role": "null_floor",
    },
}

PRIMARY_ARM = "holistic:v2"
CONTROL_ARM = "control_deterministic:v1"
NULL_ARM = "control_null:v1"


# ---------------------------------------------------------------------------
# pre-registration — the machine-readable twin that travels inside every seal
# ---------------------------------------------------------------------------

PRE_REGISTRATION: dict[str, Any] = {
    "registration_id": "arms:v2",
    "committed": "2026-07-31",
    # v1 -> v2 is a MODEL repoint (claude-opus-4-8 -> claude-opus-5) and nothing
    # else: prompt_ver, pack_tier and elicitation_ver are identical across the
    # pair. Done deliberately BEFORE the first forward cell accrued, because
    # after accrual a repoint orphans every cell gathered under the old id.
    # The v1 arms stay registered as `retired` so the P2/P3 probe evidence
    # already gathered under opus-4-8 remains interpretable.
    "supersedes_registration": "arms:v1",
    "universe_id": mu.MEASUREMENT_UNIVERSE_ID,
    "readout_rule": mu.READOUT_RULE,

    # ONE primary comparison. Everything else is secondary and pays a multiplicity
    # penalty. This is the whole point: a single pre-declared number cannot be
    # swapped for a better-looking one after the fact.
    "primary": {
        "comparison": f"{PRIMARY_ARM} vs {CONTROL_ARM}",
        "metric": "benchmark_relative_excess_return",
        "horizon_days": 365,
        "estimator": mu.READOUT_RULE,
        "threshold": "paired mean excess > 0 AND anchor-block bootstrap frac>0 >= 0.95",
        "paired": True,
        "note": ("paired on the intersection of arm cells; a difference computed on "
                 "non-identical cells absorbs whichever arm dropped the harder names"),
    },
    # Dual primary per the design decision: price is the long-run arbiter but is
    # noisy, so claim realisation is registered alongside it with its own threshold
    # rather than being folded into one composite that could be tuned.
    "primary_secondary_metric": {
        "metric": "claim_realisation_rate",
        "horizon": "per-claim due_by (typically quarterly)",
        "threshold": "realisation rate > control AND > 0.5",
        "note": "faster and far less noisy than price; NOT a substitute for it",
    },

    "secondary": [
        {"comparison": f"structured:v2 vs {CONTROL_ARM}", "metric": "benchmark_relative_excess_return"},
        {"comparison": f"structured:v2 vs {PRIMARY_ARM}", "metric": "orth_ic", "paired": True},
        {"comparison": f"blend(structured:v2,{PRIMARY_ARM}) vs {CONTROL_ARM}",
         "metric": "benchmark_relative_excess_return",
         "note": "EXPLORATORY — blend weights are a free parameter; reported, never primary"},
        # R7. Declared as its own comparison BEFORE any data, which is what makes
        # the multiplicity correction widen honestly rather than after the fact.
        # Against structured:v1 specifically, because that is the same elicitation
        # with the anchor PRESENT — so the difference isolates the evidence order,
        # not the schema. Rank metric: a level offset cancels in orth_ic, which is
        # why the XE level bias does not block this arm.
        {"comparison": f"blind_reconcile:v2 vs structured:v2", "metric": "orth_ic",
         "paired": True,
         "note": ("isolates WITHHOLDING the anchor from the elicitation schema; "
                  "companion process readout is consensus-independence rho, which "
                  "must FALL for the architecture to have done anything")},
        # Declared 2026-08-01, BEFORE the first full accrual. The bar handed to the
        # anchored arms is over-attributed for a minority of names: measured on
        # n=86, 41 sit within 5pp of sell-side consensus revenue growth while ~20
        # imply >20% CAGR and over-attribute by a median +14.5pp. SIX candidate
        # causes were measured and none explain it (margin_start, operating NWC,
        # the reinvestment identity, the fade parameter, the prior widths, TTM
        # margins), so it is being carried rather than fixed.
        #
        # A saturation probe showed the primary arm SPREADS on well-behaved names
        # (0/4 at the floor, one +1) and pins to -2 only where the bar is extreme —
        # a true signal about the bar, not noise. So the tail is a COVARIATE, not a
        # contaminant, and the honest treatment is to declare the split in advance
        # rather than discover it in the results. `implied_minus_consensus` is
        # recorded on every cell so this is computable without re-deriving anything.
        {"comparison": f"{PRIMARY_ARM} vs {CONTROL_ARM} | STRATUM: bar_well_behaved "
                       f"(|implied - consensus| < 5pp at the anchor)",
         "metric": "benchmark_relative_excess_return", "paired": True,
         "note": ("pre-declared stratification on BAR QUALITY, fixed before any "
                  "cell accrued. Splitting after seeing outcomes would be two "
                  "chances at a result; splitting on a covariate measured at the "
                  "anchor is not.")},
    ],
    # Bonferroni over the secondary family. Stated as a number so it cannot be
    # quietly relaxed when a secondary result looks promising.
    "multiplicity": {
        "method": "bonferroni",
        # Filled in below from the declared secondary list — see the assignment
        # after PRE_REGISTRATION. This comment used to claim the value was
        # "DERIVED ... never hand-typed" while the value was the literal 4; it
        # matched only by luck, and would have drifted the moment a secondary was
        # added or removed. A multiplicity correction that silently understates
        # the family is the one bug that makes every other guard here cosmetic.
        "family_size": None,
        "nominal_alpha": 0.05,
        "adjusted_alpha": None,
        "note": ("applies to SECONDARY comparisons only; the primary is a single "
                 "pre-declared test. Adding an arm increases family_size and "
                 "requires a new registration id."),
    },

    # Validity conditions. If these fail the run is not evidence, whatever it says.
    "validity_conditions": [
        "process gates P0 and P1 pass for the anchor (see process_gates.run_gates)",
        "P2 self-consistency passes for every LLM arm — an arm whose re-runs disagree "
        "cannot be compared, since within-arm noise swamps the between-arm difference",
        "the null control's orth-IC is reported beside every result; a result inside "
        "the null band is not a result",
        "every arm at an anchor shares one pack_sha per symbol (pack once, judge many)",
        "anchors are FORWARD-sealed (committed within 7 days of the anchor)",
    ],

    # Pre-declared stopping rule, in both directions.
    "kill_criteria": {
        "at_months": 18,
        "stop_if": ("primary paired excess <= 0 AND claim_realisation_rate <= control "
                    "— the arm adds neither price edge nor forecast accuracy"),
        "also_stop_if": ("any LLM arm fails P2 self-consistency at two consecutive "
                         "anchors — it is not a stable enough object to measure"),
        "continue_only_if": "primary threshold met OR claim realisation beats control",
    },

    # HOW each arm's reply becomes the ONE number the ledger scores. Declared here,
    # inside the sealed registration, because the choice is a free parameter: with
    # the outcomes in hand, "ordinal_score" versus "ordinal_score + w*ev_asymmetry"
    # is two chances at a result, and picking the better one afterwards is the whole
    # failure mode this registry exists to prevent.
    #
    # holistic -> `ordinal_score` PLAIN (int -2..2). It is the arm's direct answer to
    #   the pre-registered question (beat or miss the implied bar). Any blend with
    #   ev_asymmetry introduces a weight nothing has fixed in advance; ev_asymmetry is
    #   still STORED, so a future registration may declare a blend as its own arm.
    # structured / blind -> `ev_div` from assumption_formation.assumption_signals:
    #   the EV-weighted fair-value divergence, repriced through the PIT DCF kernel.
    #   Named PRIMARY in that function and the conversion carrying the one measured
    #   LLM alpha in this repo (orth-IC 0.106 vs QV); the raw cagr_gap without the
    #   DCF conversion does NOT carry it.
    "signal_derivation": {
        FAMILY_HOLISTIC: {"source": "ordinal_score", "column": "llm_holistic_read",
                          "transform": "identity"},
        FAMILY_STRUCTURED: {"source": "ev_div", "column": "assumption_value_gap",
                            "transform": "assumption_signals(reprice through PIT kernel)"},
        FAMILY_BLIND: {"source": "ev_div", "column": "assumption_value_gap",
                       "transform": "assumption_signals(reprice through PIT kernel)"},
        "kernel_apply_fix": True,
        # The KERNEL IDENTITY, not just the opt-in flag. Recording only
        # `apply_fix: True` was not enough: the inversion's behaviour is set by
        # four independently-gated channels, so two runs can both say
        # "apply_fix=True" and reprice differently. Without this, fixing the
        # reverse-DCF would silently make post-fix cells incomparable to pre-fix
        # ones while BOTH claim registration arms:v2 / sha 89f379c4 — the same
        # class of hole as a universe_id that never entered the digest.
        #
        # Measured 2026-07-31 under this exact configuration (n=86): implied 5y
        # CAGR median 11.1%, and vs sell-side consensus median +3.8pp with 41/86
        # inside 5pp. The over-attribution is TAIL-concentrated — the 20 names
        # implying >20% over-attribute by +14.5pp median. Recorded here because a
        # cell's interpretation depends on it.
        "kernel_channels": {
            "buyback": "XE_INVERSION_BUYBACK_ENABLED",
            "exit_multiple": "XE_INVERSION_EXIT_MULTIPLE_ENABLED",
            "quality_exit_premium": "XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED",
            "quality_wacc": "XE_INVERSION_QUALITY_WACC_ENABLED",
            # Phase 0 repairs, added 2026-08-01 when they were enabled in prod.
            # Omitting them would have left every cell unable to say whether it
            # was priced before or after the repair -- exactly the hole this
            # fingerprint exists to close.
            # Fix D, added 2026-08-21 with the channel itself, not when enabled.
            # Adding it at enable-time would leave every cell accrued in between
            # unable to say which kernel priced it.
            "margin_headroom": "XE_INVERSION_MARGIN_HEADROOM_ENABLED",
            "margin_start_latest": "XE_INVERSION_MARGIN_START_LATEST",
            "nwc_operating_only": "XE_NWC_OPERATING_ONLY",
            "growth_reinvestment": "XE_INVERSION_GROWTH_REINVESTMENT",
        },
        "kernel_note": ("apply_fix=True to MATCH the bar the sampler shows the model "
                        "(expectations_inversion is called with apply_fix=True). A "
                        "kernel that differs from the anchor the model saw would "
                        "measure the gap against a different model than the one the "
                        "arm was anchored to."),
    },

    "honest_expectations": (
        "The recorded prior evidence argues for a null: the assumption arm's orth-IC "
        "advantage failed a 95% bootstrap bar (frac>0 0.857), verbalised probabilities "
        "contributed -0.0003, and the ensemble's IC lift did not survive into a book "
        "(L/S Sharpe 0.57 either way). A negative result here is the expected outcome "
        "and is cheap to publish, which is the design working."
    ),
}


# Derived, not typed. Placed here because a dict cannot reference itself while it
# is being defined — which is exactly how the literal crept in.
PRE_REGISTRATION["multiplicity"]["family_size"] = len(PRE_REGISTRATION["secondary"])
PRE_REGISTRATION["multiplicity"]["adjusted_alpha"] = (
    PRE_REGISTRATION["multiplicity"]["nominal_alpha"]
    / max(1, PRE_REGISTRATION["multiplicity"]["family_size"])
)


def registration_sha() -> str:
    """Hash of the pre-registration, sealed with each arm's rows.

    Lets a reader confirm the rules were not edited after the outcome: the id can
    stay "arms:v1" while the hash moves, and the mismatch is the tell.
    """
    return hashlib.sha256(
        json.dumps(
            # ARMS is included deliberately. Hashing the prose alone meant adding an
            # arm left the sha UNCHANGED — so a sealed commitment claiming this id
            # could correspond to a 4-arm or a 5-arm registry, and the block's own
            # note ("adding an arm ... requires a new registration id") was not
            # enforced by anything. Same defect class as a universe_id that never
            # entered the digest.
            # `role` is included from v2 on. It used to be stripped as a mere
            # label, but it now carries "retired" — i.e. WHICH ARMS ACCRUE — and
            # a digest that cannot see an arm being retired has the same hole
            # that stripping ARMS entirely had.
            {"pre_registration": PRE_REGISTRATION,
             "arms": {k: dict(v) for k, v in sorted(ARMS.items())}},
            sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def kernel_fingerprint() -> str:
    """Which inversion channels are LIVE, read at call time.

    Written into every accrued cell so a reader can tell which kernel produced it.
    The four channels are independent env gates, so `apply_fix=True` alone does not
    identify the pricing behaviour — and a cell whose kernel cannot be identified
    cannot be compared to one from a different day.
    """
    import os
    chans = (PRE_REGISTRATION.get("signal_derivation") or {}).get("kernel_channels") or {}
    on = [name for name, env in sorted(chans.items())
          if os.getenv(env, "0").lower() in ("1", "true", "yes")]
    return "xe_inversion:" + ("+".join(on) if on else "base")


def arm(arm_id: str) -> dict | None:
    a = ARMS.get(arm_id)
    return {**a, "arm_id": arm_id} if a else None


_LLM_FAMILIES = (FAMILY_STRUCTURED, FAMILY_HOLISTIC, FAMILY_BLIND)


def llm_arms(*, include_retired: bool = False) -> list[str]:
    """The LLM arms that SAMPLING should run.

    FAMILY_BLIND included from R7: an arm the sampler cannot see is an arm that
    never runs, and it would silently drop out of cost estimates too.

    Retired arms excluded by DEFAULT, which is the load-bearing part after the v2
    repoint. Every sampling entry point defaults `arm_ids` to this function, so a
    registry holding both generations would have quietly sampled six arms instead
    of three — doubling the spend, and doing it inside the very gate that exists
    to price a run before it is authorised.
    """
    return [k for k, v in ARMS.items()
            if v["family"] in _LLM_FAMILIES
            and (include_retired or v.get("role") != "retired")]


def retired_arms() -> list[str]:
    """Registered but no longer sampled. Kept describable so the evidence already
    gathered under them stays interpretable."""
    return [k for k, v in ARMS.items() if v.get("role") == "retired"]


# --- registry-derived behaviour ------------------------------------------------
# These exist so the sampler branches on what an arm EMITS rather than on its id.
# Three call sites used `aid == "structured:v1"`, and two of them failed SILENTLY
# for any new arm: the P3 gate would skip (reading "unmeasured" rather than
# "failed") and the sensitivity probe would fall through to `ordinal_score`,
# scoring zero comparisons. That is the vacuous-check shape already found once in
# judgment_checks — a check that cannot fail is indistinguishable from one that
# passes. Deriving from the registry means adding an arm cannot reintroduce it.

def consistency_key_for(arm_id: str) -> tuple[str, str] | None:
    """(key, kind) the self-consistency / sensitivity probes should score on.

    Returns None — never a silent default — when an arm emits neither, so the
    caller must handle it rather than scoring nothing and reporting a pass.
    """
    a = ARMS.get(arm_id)
    if not a:
        return None
    emits = a.get("emits") or []
    if "g_base" in emits:
        return ("g_base", "ratio")
    if "ordinal_score" in emits:
        return ("ordinal_score", "ordinal")
    return None


def emits_probability_triple(arm_id: str) -> bool:
    """Whether P3's probability + anchoring checks are MEASURABLE for this arm."""
    emits = (ARMS.get(arm_id) or {}).get("emits") or []
    return all(k in emits for k in ("p_bear", "p_base", "p_bull"))


def estimate_cost_usd(arm_ids: list[str], *, n_symbols: int | None = None,
                      calls_per_name: int = 1) -> dict:
    """Price a run BEFORE authorising it.

    A spend gate that cannot say what it is gating is not much of a gate.
    """
    n = n_symbols if n_symbols is not None else len(mu.members())
    per_arm = {}
    total = 0.0
    for aid in arm_ids:
        a = ARMS.get(aid)
        if not a:
            continue
        unit = COST_PER_NAME_ANCHOR_USD.get(a["model"], 0.0) * calls_per_name
        cost = unit * n
        per_arm[aid] = {"model": a["model"], "per_name": round(unit, 4),
                        "n_symbols": n, "usd": round(cost, 2)}
        total += cost
    return {"per_arm": per_arm, "total_usd": round(total, 2),
            "n_symbols": n, "calls_per_name": calls_per_name}


def describe() -> dict:
    return {
        "model_version": MODEL_VERSION,
        "arms": {k: {**v, "arm_id": k} for k, v in ARMS.items()},
        "primary_arm": PRIMARY_ARM, "control_arm": CONTROL_ARM, "null_arm": NULL_ARM,
        "pre_registration": PRE_REGISTRATION,
        "registration_sha": registration_sha(),
        "llm_spend_authorized": ARMS_LLM_SPEND_AUTHORIZED,
    }


# ---------------------------------------------------------------------------
# the sampler gate
# ---------------------------------------------------------------------------

class SpendNotAuthorized(RuntimeError):
    """Raised rather than returned, so a caller cannot mistake a refusal for a run."""


def require_spend_authorization(arm_ids: list[str], *, n_symbols: int | None = None,
                               calls_per_name: int = 1) -> dict:
    """Gate every sampling entry point.

    Raises rather than returning a status dict: a sampler that silently produced zero
    rows would look like "the arm found nothing", which is a false negative dressed
    as a result. The estimate is included in the error so the decision is informed.
    """
    est = estimate_cost_usd(arm_ids, n_symbols=n_symbols, calls_per_name=calls_per_name)
    if not ARMS_LLM_SPEND_AUTHORIZED and any(
            ARMS.get(a, {}).get("model") not in ("deterministic", "null") for a in arm_ids):
        raise SpendNotAuthorized(
            f"LLM sampling is not authorised. Estimated {est['total_usd']} USD for "
            f"{arm_ids} over {est['n_symbols']} symbols. "
            "Set ARMS_LLM_SPEND_AUTHORIZED=1 to permit."
        )
    return est
