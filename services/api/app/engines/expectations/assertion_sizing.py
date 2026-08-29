# app/engines/expectations/assertion_sizing.py
"""Turn asserted DIRECTIONS into prior shifts. The engine sizes; the model does not.

The 2.7 gate measured that asking a model for a calibrated magnitude does not
work here: it has no feedback on what a notch does, a large part of the range is
inert (g0 notches of -2, -3, -4 and -6 resolve identically on MSFT), and across
replicates of identical evidence AVGO reversed sign on all four drivers. So the
contract changed (§2.2a) -- the layer says WHICH DRIVER, WHICH WAY, THROUGH WHAT
MECHANISM, CITING WHAT, and this module decides how far.

Sizing has three ingredients, in order of authority:

  1. A PUBLISHED CONSTANT step in the asserted direction. Reproducible, bounded,
     and it puts the calibration burden on the engine.
  2. BANDS THE EXTRACTION PIPELINE ALREADY ASSIGNED -- magnitude_band,
     probability_band, consensus_priced_in -- which came from
     risk_factors_engine / opportunities_engine reading the filing, NOT from the
     model doing the judging. Using them is not the model sizing its own move,
     and they are the same inputs the Lead Analyst's expected-value framework
     already runs on.
  3. Nothing else. In particular, never a magnitude the judging model asserted,
     because there is nowhere for one to come from.

TWO SUPPRESSIONS, both of which exist to stop the layer manufacturing movement:

  * ASSERTIONS DO NOT COMPOUND. One driver gets one step however many times a
    mechanism is restated. Without this the layer could produce arbitrary
    displacement by saying the same thing four ways, and a prior probe showed it
    will restate.
  * A CLAIM ALREADY PRICED IN MOVES NOTHING. `consensus_priced_in=True` means the
    cohort/consensus has it, so shifting the prior on it double-counts -- the
    same deterministic suppression the assumptions pipeline applies upstream.
"""
from __future__ import annotations

import ast
import logging
import os
from typing import Any

log = logging.getLogger(__name__)

# The published constant. One assertion moves one driver this far, in sigma.
STEP_SIGMA = float(os.getenv("XE_ASSERTION_STEP_SIGMA", "0.5"))

# Notch unit, mirroring forecast_aggregator / expectations_inversion.
_NOTCH_SIGMA = 0.25

# Scales from bands the FILING EXTRACTION assigned. Deliberately narrow: the
# whole point is that the size is not a judgement call, so the band moves the
# step by a factor near 1 rather than spanning an order of magnitude.
_MAGNITUDE_SCALE = {"SMALL": 0.5, "MEDIUM": 1.0, "LARGE": 1.5}
_PROBABILITY_SCALE = {"LOW": 0.5, "MEDIUM": 1.0, "HIGH": 1.25}

_DIRECTION_SIGN = {"higher": 1.0, "up": 1.0, "lower": -1.0, "down": -1.0}
_DRIVERS = ("g0", "lam", "mstar", "T")


def _claim_json(claim: dict) -> dict:
    cj = claim.get("claim_json")
    if isinstance(cj, str):
        try:
            cj = ast.literal_eval(cj)
        except Exception:
            return {}
    return cj if isinstance(cj, dict) else {}


def is_relevant(claim: dict) -> bool:
    """Whether a claim may license an assertion at all.

    `claim_typer` tiers by PROVENANCE, so "Segment Gaming is 4.2% of revenue"
    arrives tier A with the maximum cap -- true, audited, and carrying nothing
    about whether the company compounds at 19.3% for five years. Measured, only
    15-24% of a pack said anything forward-looking, and at that ratio whichever
    informative claim happens to be salient dominates the answer.

    The gate keeps a claim that is DIRECTIONAL and DATED. Measured across the
    four gate symbols it keeps 109/173 and drops the segment-share descriptors,
    which are neutral and horizon-less by construction.

    A floor, not the finished article: 63% is still generous and relevance to
    THIS question is narrower than "directional and dated".
    """
    pol = str(claim.get("polarity") or "").strip().lower()
    hor = str(claim.get("horizon") or "").strip().lower()
    return pol not in ("", "none", "neutral") and hor not in ("", "none")


def relevant_claims(claims: list[dict]) -> list[dict]:
    return [c for c in (claims or []) if is_relevant(c)]


def size(assertions: list[dict], claims_by_id: dict[str, dict]) -> dict:
    """Directions in, notches out.

    Returns {"notches": {driver: notch_units}, "detail": [...], "dropped": [...]}
    where notch_units are the 0.25σ integers `invert_expectations` consumes.
    Never raises.
    """
    per: dict[str, dict] = {}
    detail: list[dict] = []
    dropped: list[dict] = []

    for a in assertions or []:
        if not isinstance(a, dict):
            continue
        drv = str(a.get("driver") or "").strip()
        sign = _DIRECTION_SIGN.get(str(a.get("direction") or "").strip().lower())
        if drv not in _DRIVERS or sign is None:
            dropped.append({"assertion": a, "why": "unknown_driver_or_direction"})
            continue

        cited = [c for c in (a.get("cited_claim_ids") or []) if c in claims_by_id]
        cited = [c for c in cited if is_relevant(claims_by_id[c])]
        if not cited:
            # Uncited, or cited only to claims that carry no information about
            # the question. Either way it licenses nothing.
            dropped.append({"assertion": a, "why": "no_relevant_cited_claim"})
            continue

        # Strongest supporting claim decides the scale; a claim the consensus
        # already holds decides nothing.
        scale, used, priced_in = 0.0, None, 0
        for cid in cited:
            cj = _claim_json(claims_by_id[cid])
            if cj.get("consensus_priced_in") is True:
                priced_in += 1
                continue
            s = (_MAGNITUDE_SCALE.get(str(cj.get("magnitude_band") or "").upper(), 1.0)
                 * _PROBABILITY_SCALE.get(str(cj.get("probability_band") or "").upper(), 1.0))
            if s > scale:
                scale, used = s, cid
        if used is None:
            dropped.append({"assertion": a, "why": "all_cited_claims_priced_in",
                            "n_priced_in": priced_in})
            continue

        cand = sign * STEP_SIGMA * scale
        prev = per.get(drv)
        # CONTESTED: the model asserted this driver in BOTH directions. Observed
        # on the first working call -- AVGO came back with `g0 higher` (the AI
        # ramp) and `g0 lower` ("real countervailing forces exist") in the same
        # response. Picking the louder one silently discards the counter-argument
        # and manufactures a directional view the model did not hold; netting
        # them is compounding under another name. Two-sided evidence means the
        # base rate stands, and the contest is recorded rather than resolved.
        #
        # This is the same instability the 2.7 gate saw ACROSS replicates,
        # surfacing WITHIN one call, where it is cheap to catch.
        if prev is not None and (prev["sigma"] * cand) < 0:
            prev["contested"] = True
            continue
        # NO COMPOUNDING: one driver, one step. Keep the larger-magnitude
        # assertion rather than adding them.
        if prev is None or abs(cand) > abs(prev["sigma"]):
            per[drv] = {"sigma": cand, "scale": scale, "claim_id": used,
                        "contested": (prev or {}).get("contested", False),
                        "mechanism": str(a.get("mechanism") or "")[:300]}

    notches, contested = {}, []
    for drv, d in per.items():
        if d.get("contested"):
            contested.append(drv)
            dropped.append({"driver": drv, "why": "contested_both_directions"})
            continue
        n = int(round(d["sigma"] / _NOTCH_SIGMA))
        if n == 0:
            continue
        notches[drv] = n
        # `notches` here is what sizing PROPOSES. The seat's tier validator may
        # still clip it (a B-tier claim caps at ±2), so this figure and the
        # seat's final notch list can differ -- observed on the first working
        # call, where g0 was sized to 4 and clipped to 2. Labelled rather than
        # reconciled, because the two numbers answer different questions.
        detail.append({"driver": drv, "sigma": round(d["sigma"], 4),
                       "notches_proposed": n, "band_scale": d["scale"],
                       "sized_by_claim": d["claim_id"],
                       "mechanism": d["mechanism"]})
    return {"notches": notches, "detail": detail, "dropped": dropped,
            "contested_drivers": contested, "step_sigma": STEP_SIGMA}
