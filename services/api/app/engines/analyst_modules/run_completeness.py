"""Whether a Lead Analyst run actually ran, and whether it may supersede one that did.

A run that skips the mandatory tool sequence still finalises: it persists a
`view` and a conviction and looks like an analysis. Because every read path
takes the newest row for a symbol, that degraded row then SHADOWS a complete
one, and nothing anywhere says so.

Measured on 2026-08-30. MSFT's 08-28 run persisted `view=NEUTRAL conviction=40`
at 21,878 bytes, missing `variant_perception` (a REQUIRED finalize field),
`adversarial_challenge`, `bull_champion` and `stress_summary`. It superseded the
08-27 run — 73,665 bytes, all four present — and the product served the smaller
one. The visible symptom was an empty valuation-methods section; the actual loss
was most of the analysis.

The completeness test is the mandatory sequence itself, not richness. Some
symbols legitimately carry fewer methods: AVGO excluded its DCF as unreliable,
TSM has only ever produced one method. Those are complete runs with thin inputs,
and they must keep publishing. What must not publish over them is a run that
never did the work.

Every field below is REQUIRED by the Lead Analyst contract:

  variant_perception     finalize_report cannot be called without it
  adversarial_challenge  step 4, required before finalize
  bull_champion          step 4, required before finalize
  stress_summary         step 3's output

Verified as a discriminator before adoption: present on all three complete runs
sampled (MSFT 08-27, AAPL, AVGO), absent on all of both truncated ones (MSFT
08-28, NVDA 08-28). Candidates that did NOT discriminate were rejected —
`time_to_catalyst_days` is absent from a complete MSFT run, `canonical_targets`
from a complete AVGO one, and `scorecard` is stored under another key entirely.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

# Off would mean a degraded run can shadow a complete one again, which is the
# defect. On by default; the flag exists to disable a guard that misfires, not
# because the guard is optional.
SUPERSEDE_GUARD_ENABLED = os.getenv(
    "LA_SUPERSEDE_GUARD_ENABLED", "1").lower() in ("1", "true", "yes")

# Step 3 of the mandatory sequence is "run_scenario_stress OR deep_comps", so
# it cannot be pinned to one key. `stress_summary` comes from the stress branch;
# `valuation_band` / `peer_premium_pct` are what `deep_comps` contributes
# (openai_llm._summarize_tool_results). Requiring stress alone would mark a
# legitimate comps run incomplete — and because this guard DISCARDS, that would
# silently drop good analysis, which is the failure it exists to prevent
# wearing the other sign.
#
# No sampled run has taken the comps branch (0 of 4), so this is untested
# against a real example. It is written from the contract rather than from a
# measurement, and labelled as such.
_STEP3_ANY = ("stress_summary", "valuation_band", "peer_premium_pct")

MANDATORY_FIELDS = (
    "variant_perception",
    "adversarial_challenge",
    "bull_champion",
)

# The loop's own admission that it did not finish. `_fallback_verdict_from_tools`
# manufactures a NEUTRAL/40 verdict from whatever tools happened to run and
# stamps the methodology, and `analyst.py` + `routes/engines.py` already key off
# these exact values.
#
# It also sets `_analysis_degraded: True`, with a comment saying the row "has to
# say that it is not one — otherwise a failed run silently replaces a good
# analysis on every read path". That is precisely what happened, because the
# flag never reaches the persisted checklist: measured 0 of 95 lead_analyst:v1
# rows carry it, including the two known-degraded ones. `methodology_used`
# survives, so that is what this reads.
_FALLBACK_METHODOLOGIES = (["timeout_fallback"], ["error_fallback"])

_EMPTY = (None, "", [], {})


def assess(checklist: Any) -> dict:
    """Which mandatory outputs a run produced, and whether it admitted failing.

    Two independent signals. The explicit one is the loop's own fallback stamp;
    the structural one is the mandatory sequence. Either alone marks the run
    incomplete — a degraded run that somehow stamps a normal methodology is
    still caught by the missing gates, and a run whose fields survive but which
    declared itself a fallback is still a fallback.

    Never raises.
    """
    if not isinstance(checklist, dict):
        return {"complete": False, "missing": list(MANDATORY_FIELDS), "degraded": True}

    degraded = bool(checklist.get("_analysis_degraded")) or (
        checklist.get("methodology_used") in _FALLBACK_METHODOLOGIES
    )
    missing = [f for f in MANDATORY_FIELDS if checklist.get(f) in _EMPTY]
    if all(checklist.get(f) in _EMPTY for f in _STEP3_ANY):
        missing.append("step3(stress_or_comps)")
    return {
        "complete": not missing and not degraded,
        "missing": missing,
        "degraded": degraded,
    }


def may_supersede(conn, symbol: str, region: str, model_version: str,
                  checklist: Any, *, lookback_days: int = 30) -> dict:
    """May this run be written as the newest row for the symbol?

    Yes when it is complete, when no complete run exists to shadow, or when the
    guard is disabled. No when an incomplete run would displace a complete one.

    A refusal keeps the older, complete analysis serving. It does lose the failed
    run's record — deliberate, because the alternative is a flag that every read
    path must remember to honour, and the ones that forgot are how this defect
    reached production. The refusal is logged at WARNING with the missing
    fields, so a run that keeps failing is visible rather than silent.

    Never raises: a guard that errors must not fail a persist that has already
    been paid for.
    """
    verdict = assess(checklist)
    if verdict["complete"] or not SUPERSEDE_GUARD_ENABLED:
        return {"allowed": True, **verdict}
    try:
        row = conn.execute(text(f"""
            SELECT id, run_ts FROM analyst_research
            WHERE symbol = :s AND region = :r AND model_version = :mv
              AND run_ts > now() - interval '{int(lookback_days)} days'
              AND checklist_json ?& array[{','.join(f"'{f}'" for f in MANDATORY_FIELDS)}]
            ORDER BY run_ts DESC LIMIT 1
        """), {"s": symbol.upper(), "r": region, "mv": model_version}).fetchone()
    except Exception as e:
        # Cannot tell -> allow. Refusing on an unrelated failure would drop a
        # good run for a reason that has nothing to do with its quality.
        log.debug("may_supersede(%s) check failed, allowing: %s", symbol, e)
        return {"allowed": True, **verdict}

    if row is None:
        return {"allowed": True, "no_complete_predecessor": True, **verdict}

    log.warning(
        "lead_analyst(%s): REFUSED to persist an incomplete run over a complete "
        "one (id=%s, %s). Missing mandatory outputs: %s. The earlier run keeps "
        "serving.", symbol, row[0], str(row[1])[:19], ", ".join(verdict["missing"]),
    )
    return {"allowed": False, "shadowed_id": row[0], **verdict}


# The families a priced method can land in. Derived from what actually reached
# `per_scenario_method_prices`, never from what the model said it did.
_PRICED_FAMILY_LABELS = {
    "dcf": "DCF",
    "forward_pe": "Forward P/E",
    "segment_sotp": "Sum of the parts",
    "peg": "PEG",
    "ev_ebitda": "EV/EBITDA",
    "consensus_pt": "Street price target",
}

# Tool outputs that evidence a method having RUN even though it prices nothing.
_EVIDENCED_BY_KEY = {
    "stress_summary": "Scenario stress",
    "sensitivity_analysis": "Tornado sensitivity",
    "reverse_dcf": "Reverse DCF",
    "valuation_band": "Peer comparables",
    "peer_premium_pct": "Peer comparables",
}


def verified_methodology(checklist: Any) -> list[str]:
    """The methods a run can be shown to have performed.

    `methodology_used` is authored by the model in `finalize_report` and is not
    a record of anything. Measured on TSM: it declared five methods
    (segment_sum_of_parts_dcf, ev_ebitda_peer_multiple,
    scenario_weighted_expected_value, peg_cross_check,
    industry_demand_supply_decomposition) while exactly ONE reached
    `per_scenario_method_prices` — `{"base": {"segment_sotp": 447.53}}`.

    That field reads like a methodology audit trail, and `memo_export` puts it
    in the exported investment memo, so the overstatement reaches users. This
    is what should be shown instead: families that produced a price, plus tool
    outputs that evidence work which prices nothing.

    Returns [] when nothing can be verified — an empty list is the honest
    answer, and the caller must not fall back to the declaration.
    """
    if not isinstance(checklist, dict):
        return []
    out: list[str] = []
    psmp = checklist.get("per_scenario_method_prices")
    if isinstance(psmp, dict):
        fams: set[str] = set()
        for scenario in psmp.values():
            if isinstance(scenario, dict):
                fams |= {k for k, v in scenario.items() if v is not None}
        for fam in sorted(fams):
            label = _PRICED_FAMILY_LABELS.get(fam, fam.replace("_", " "))
            if label not in out:
                out.append(label)
    for key, label in _EVIDENCED_BY_KEY.items():
        if checklist.get(key) not in _EMPTY and label not in out:
            out.append(label)
    return out
