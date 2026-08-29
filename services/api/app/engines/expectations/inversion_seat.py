# app/engines/expectations/inversion_seat.py
"""A judgement seat that grades the INVERSION's drivers, not the MC prior's.

`forecast_seats` grades `(growth_y1, growth_2_5, margin, terminal)` — the prior
`run_dcf_distribution` reads to build the Monte-Carlo fair-value distribution.
The expectations inversion solves a different four: `(g0, lam, mstar, T)`. The
architecture assumed the seats' notches could feed the inversion re-solve; they
cannot, and a K=2 probe caught it returning displacement 0.0 on every replicate
with a spurious PASS, because every notch was discarded as an unknown driver.

A mapping between the two would be worse than the gap. `growth_y1 → g0` and
`margin → mstar` are direct, but `growth_2_5 → lam` INVERTS SIGN — more
years-2-5 growth means a *slower* fade, hence a *lower* lambda — and `terminal`
has no counterpart, because `g_term` is fixed in the projection context rather
than solved. Written without noticing that, every durability judgement would
apply backwards and would look like it was working.

So this is an inversion-native seat. It reads the price-blind
`expectations_card.judgment_pack` — the trajectory and the reference class, no
spot, no WACC — and answers the only question being asked: is this growth and
margin path reachable for this business? It returns notches on the inversion's
own drivers, which `resolve_expectations` applies to the prior before re-solving
against the same spot. Everything it emits is therefore an INPUT to a
recomputation.

All validation is reused from `forecast_seats`: the price firewall, the tiered
claim-citation cap, the deterministic clip-and-drop validator, and the declared
position with its burden of proof. Nothing here re-implements a guard.

Engine contract: returns a seat-output dict; never raises.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

log = logging.getLogger(__name__)

INVERSION_SEAT_ENABLED = os.getenv(
    "XE_INVERSION_SEAT_ENABLED", "0").lower() in ("1", "true", "yes")

SEAT_ID = "seat_inversion_reachability"


def _model() -> str:
    return os.getenv("XE_INVERSION_SEAT_MODEL", "claude-sonnet-4-6")


_CONTRACT = """You judge whether a REQUIRED BUSINESS TRAJECTORY is reachable.

You will be shown the revenue and margin path a company must deliver, and how
that path compares with what its reference class has historically produced. You
will NOT be shown a share price, a market capitalisation, a discount rate or any
valuation figure, and you must not ask for one or infer one. The question is
about the business, not about the price.

You answer ONLY by:
  1. ASSERTING, for any of the four drivers below, that the base rate is
     mis-centred for THIS business and WHICH WAY — higher or lower — with the
     business mechanism that makes it so, citing the claim_ids you rely on.
     You do NOT say how far. How far is measured from the evidence's own
     magnitude and probability bands, not judged by you, and an assertion
     without a relevant citation moves nothing.
  2. Optionally DECLARING a position:
       on_frontier  — this trajectory is reachable; your notches say where
                      within the plausible range you think it lands.
       off_frontier — you do NOT believe this business runs this trajectory at
                      all. This is the stronger claim and carries a burden:
                      name the driver, state the value you DO believe, and say
                      why, citing the base rate rather than an opinion.

THE DRIVERS
  g0     — year-one revenue growth (the starting rate of the path)
  lam    — the fade rate: how fast growth decays toward terminal. HIGHER lam
           means growth fades FASTER. A durable franchise takes a LOWER lam.
  mstar  — the terminal EBITDA margin the business settles at
  T      — years taken to glide from today's margin to mstar

Emit no price, target, valuation or per-share figure anywhere, including inside
free text. Do not restate the trajectory back; grade it."""

_PERSONA = """You are the reachability grader. You have seen many companies
promise a path like this one. Your value is knowing how often it actually
happens, and saying so plainly when the answer is "almost never" — the reference
class is your instrument, not your decoration. Be equally willing to say a
demanding path IS reachable when this business has the specific mechanism to
deliver it. Cite what you rely on."""

# A SCHEMA HINT, not a JSON Schema. `_call_claude` passes this through
# `_schema_hint_to_tool`, which reads a flat {field: description} mapping. The
# first version here was a full JSON Schema object, so the tool that got built
# asked the model for fields literally named "name" and "schema" -- it returned
# no notches, did not abstain, and dropped nothing, which reads exactly like a
# model with no view. One smoke call to find; it would have made every replicate
# of the gate return zero.
# A SCHEMA HINT, not a JSON Schema. `_call_claude` passes this through
# `_schema_hint_to_tool`, which reads a flat {field: description} mapping. The
# first version here was a full JSON Schema object, so the tool that got built
# asked the model for fields literally named "name" and "schema" -- it returned
# no notches, did not abstain, and dropped nothing, which reads exactly like a
# model with no view.
#
# NOTE WHAT IS NOT ASKED FOR: a magnitude. The 2.7 gate measured that this model
# cannot supply one here -- no feedback on what a move does, a partly-inert
# range, and sign reversals on all four drivers for AVGO across replicates of
# identical evidence. It is asked for direction and mechanism; the engine sizes
# it (assertion_sizing).
_SCHEMA = {
    "assertions": ("list of {driver, direction, mechanism, cited_claim_ids} — "
                   "driver ∈ (g0|lam|mstar|T); direction ∈ (higher|lower) and is "
                   "the ONLY strength you give: do NOT state how far, that is "
                   "measured, not judged; mechanism says in business terms what "
                   "makes THIS company differ from its reference class; "
                   "cited_claim_ids lists the claim_ids that license it. An "
                   "assertion citing nothing relevant is dropped. Restating one "
                   "mechanism twice does not move the driver twice."),
    "position": ("optional; 'on_frontier' if this trajectory is reachable, or "
                 "'off_frontier' if you do not believe this business runs it."),
    "disagreement": ("REQUIRED when position is 'off_frontier': {driver ∈ "
                     "(g0|mstar), our_value (the rate or margin you DO believe, "
                     "as a decimal fraction), why_unreachable (cite the base "
                     "rate, not an opinion), cited_claim_ids}."),
    "abstained": "true if the evidence does not support any view",
    "abstain_reason": "short reason when abstained is true. No prices.",
}


def _pack_text(pack: dict, claims: list[dict]) -> str:
    """Render the price-blind pack. Only the trajectory and the reference
    class — this is the last point at which a price could leak in, so the
    renderer names the fields it emits rather than dumping the dict."""
    L = [f"SYMBOL: {pack.get('symbol')}  SECTOR: {pack.get('sector')}"]
    pp = pack.get("prior_point") or {}
    if pp.get("implied_5y_cagr") is not None:
        L.append(f"\nREQUIRED 5Y REVENUE CAGR: {pp['implied_5y_cagr']*100:.2f}%")
    pcts = pp.get("percentiles") or {}
    if pcts:
        L.append("AGAINST THE REFERENCE CLASS (percentile of realised forward outcomes):")
        for k, v in pcts.items():
            if v is not None:
                L.append(f"  {k}: p{int(round(v*100))}")
    prior = pack.get("prior") or {}
    for name, b in prior.items():
        if not isinstance(b, dict):
            continue
        L.append(f"  {name}: cohort mean {b.get('mean')}, sd {b.get('sd')}, "
                 f"n={b.get('n')}, level={b.get('cohort_level')}"
                 + (" [LOW CONFIDENCE]" if b.get("low_confidence") else "")
                 + (" [FELL BACK]" if b.get("fell_back") else ""))
    path = pack.get("required_path") or []
    if path:
        L.append("\nTHE TRAJECTORY THIS REQUIRES:")
        for r in path[:5]:
            L.append(f"  FY+{r.get('year')}: revenue {r.get('revenue')}, "
                     f"growth {r.get('revenue_growth')}, "
                     f"ebitda margin {r.get('ebitda_margin')}")
    dec = pack.get("decomposition") or {}
    if dec.get("ok"):
        L.append(f"\nPER-SEGMENT REQUIREMENT: {json.dumps(dec.get('segments'))[:900]}")
    if claims:
        L.append("\nCITABLE EVIDENCE (cite claim_id):")
        # Relevance-gated at the point of rendering. Showing a claim that cannot
        # license an assertion invites the model to cite it and have the
        # assertion silently dropped -- and it is 55% of the raw pack.
        for c in claims[:40]:
            # `claim_text` is the field claim_typer emits. Reading `text` here
            # silently rendered every claim as an empty string -- an id with no
            # content, which the model can cite while learning nothing. Cheap
            # to write, invisible in output, and it would have made the whole
            # gate inert.
            body = str(c.get("claim_text") or c.get("text") or "")[:200]
            if not body:
                continue
            L.append(f"  [{c.get('claim_id')}] (tier {c.get('tier')}) {body}")
    return "\n".join(L)


def run(pack: dict, claims: list[dict], claims_by_id: dict[str, dict],
        *, model: str | None = None) -> dict:
    """One structured completion over the price-blind pack. Never raises."""
    from . import forecast_seats as fs

    from .assertion_sizing import relevant_claims

    mdl = model or _model()
    out = fs._empty_seat_output(SEAT_ID, "llm", model_id=mdl)
    out["vocab"] = "inversion"
    if not pack:
        return {**out, "abstained": True, "abstain_reason": "no_pack"}
    # Only claims that can license an assertion are shown at all.
    claims = relevant_claims(claims)
    out["n_relevant_claims"] = len(claims)
    try:
        from ...integrations.openai_llm import _call_claude
        raw = _call_claude(_CONTRACT + "\n" + _PERSONA,
                           _pack_text(pack, claims)
                           + "\n\nGrade this trajectory. Return ONLY the "
                             "structured fields.", _SCHEMA, mdl)
    except Exception as e:
        log.warning("inversion_seat LLM call failed: %s", e)
        return {**out, "abstained": True, "abstain_reason": "llm_unavailable"}
    if not isinstance(raw, dict):
        return {**out, "abstained": True, "abstain_reason": "no_structured_output"}

    clean, _ = fs._reject_price_fields(raw)
    # The model asserts; the engine sizes. `notches` is the ENGINE's output here,
    # derived from directions + the extraction pipeline's own bands -- never a
    # number the model chose.
    from .assertion_sizing import size as _size
    sized = _size(clean.get("assertions") or [], claims_by_id)
    out["assertions"] = clean.get("assertions") or []
    out["sizing"] = sized
    out["notches"] = [
        {"driver": d["driver"], "delta_sigma": d["notches_proposed"],
         "direction": "up" if d["notches_proposed"] > 0 else "down",
         "cited_claim_ids": [d["sized_by_claim"]]}
        for d in sized["detail"]
    ]
    pos, dis = fs.normalize_position(clean, claims_by_id)
    out["position"], out["disagreement"] = pos, dis
    if clean.get("abstained"):
        # A seat that emits notches has a view, whatever it ticked. Observed on
        # the first working smoke call: abstained=true alongside four notches
        # that resolved to a 0.50x-span displacement. Counting that replicate as
        # an abstention AND as a judgement would corrupt the dispersion figure
        # in both directions, so the notches decide and the contradiction is
        # logged rather than silently reconciled.
        if out["notches"]:
            log.info("inversion_seat: abstained=true with %d sized assertions — "
                     "treating as a view, not an abstention", len(out["notches"]))
        else:
            out["abstained"] = True
            out["abstain_reason"] = fs._sanitize_free_text(
                str(clean.get("abstain_reason") or "seat_abstained")[:120],
                field="abstain_reason")
    return fs._finalize_seat_output(out, claims_by_id)
