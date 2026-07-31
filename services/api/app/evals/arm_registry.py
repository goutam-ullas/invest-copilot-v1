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
        "role": "primary",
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
        "role": "secondary",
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
        "role": "secondary",
    },
    # Absolute anchor. Zero LLM, so it can accrue immediately and its cells are
    # always available for pairing.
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

PRIMARY_ARM = "holistic:v1"
CONTROL_ARM = "control_deterministic:v1"
NULL_ARM = "control_null:v1"


# ---------------------------------------------------------------------------
# pre-registration — the machine-readable twin that travels inside every seal
# ---------------------------------------------------------------------------

PRE_REGISTRATION: dict[str, Any] = {
    "registration_id": "arms:v1",
    "committed": "2026-07-30",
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
        {"comparison": f"structured:v1 vs {CONTROL_ARM}", "metric": "benchmark_relative_excess_return"},
        {"comparison": f"structured:v1 vs {PRIMARY_ARM}", "metric": "orth_ic", "paired": True},
        {"comparison": f"blend(structured:v1,{PRIMARY_ARM}) vs {CONTROL_ARM}",
         "metric": "benchmark_relative_excess_return",
         "note": "EXPLORATORY — blend weights are a free parameter; reported, never primary"},
        # R7. Declared as its own comparison BEFORE any data, which is what makes
        # the multiplicity correction widen honestly rather than after the fact.
        # Against structured:v1 specifically, because that is the same elicitation
        # with the anchor PRESENT — so the difference isolates the evidence order,
        # not the schema. Rank metric: a level offset cancels in orth_ic, which is
        # why the XE level bias does not block this arm.
        {"comparison": f"blind_reconcile:v1 vs structured:v1", "metric": "orth_ic",
         "paired": True,
         "note": ("isolates WITHHOLDING the anchor from the elicitation schema; "
                  "companion process readout is consensus-independence rho, which "
                  "must FALL for the architecture to have done anything")},
    ],
    # Bonferroni over the secondary family. Stated as a number so it cannot be
    # quietly relaxed when a secondary result looks promising.
    "multiplicity": {
        "method": "bonferroni",
        # DERIVED from the declared secondary list, never hand-typed: a number
        # typed separately can drift from the comparisons actually made, and each
        # undeclared comparison is a free extra chance to find something.
        "family_size": 4,
        "nominal_alpha": 0.05,
        "adjusted_alpha": 0.05 / 4,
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

    "honest_expectations": (
        "The recorded prior evidence argues for a null: the assumption arm's orth-IC "
        "advantage failed a 95% bootstrap bar (frac>0 0.857), verbalised probabilities "
        "contributed -0.0003, and the ensemble's IC lift did not survive into a book "
        "(L/S Sharpe 0.57 either way). A negative result here is the expected outcome "
        "and is cheap to publish, which is the design working."
    ),
}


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
            {"pre_registration": PRE_REGISTRATION,
             "arms": {k: {kk: vv for kk, vv in v.items() if kk != "role"}
                      for k, v in sorted(ARMS.items())}},
            sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def arm(arm_id: str) -> dict | None:
    a = ARMS.get(arm_id)
    return {**a, "arm_id": arm_id} if a else None


def llm_arms() -> list[str]:
    # FAMILY_BLIND included from R7: an arm the sampler cannot see is an arm that
    # never runs, and it would silently drop out of cost estimates too.
    return [k for k, v in ARMS.items()
            if v["family"] in (FAMILY_STRUCTURED, FAMILY_HOLISTIC, FAMILY_BLIND)]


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
