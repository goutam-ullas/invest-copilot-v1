"""Step 4 — the Brief's fields, repointed onto the layers that own them.

The Brief is assembled from one Lead Analyst row. Several of its fields are
now owned by a layer that computes them differently and, where they disagree,
better: the case prices come from measured driver spans rather than authored
scenario assumptions, and the prose comes from a call that ran under the digit
guard.

This overlays those fields onto the shaped payload rather than rewriting the
readers. Every reader — the web Brief, the mobile app, the memo export — moves
at once, and each field records where it came from in `field_sources`, so the
question "is anything still reading the old row?" has an answer that can be
queried instead of argued about. Step 5 deletes what nothing reads.

WHAT MOVES, and why only these:

  target_range          L2   the authored bull/base/bear were gate 2.9's
                             unstable numbers; these are composed from
                             measured spans
  upside_pct            L2   derived from the above, so it moves with it
  per_scenario_*prices  L2   same numbers, same reason
  narrative_sensitivity L4   names and directions that passed the digit guard
  narrative.thesis      L4   the story, ditto
  bull/bear/base cases  L4   each case's mechanism

WHAT STAYS, deliberately:

  view / conviction     v1.3 demotes these as HEADLINE claims but keeps them
                        in the record, because the measurement depends on them
  valuation multiples   already deterministic market data (L0)
  why_now, signals      already L0 / L3
  citations, evidence   the LA's, and nothing else produces them yet

A layer that refuses leaves the field alone. AVGO's DCF is zeroed and TSM has
no history, so both keep the row's numbers and say so in `field_sources` —
falling back silently is how a page ends up showing two different bull cases
depending on which symbol you opened.

Engine pattern: returns the payload, never raises. A failure here must not
blank a Brief that was about to render.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

# Default ON: the repoint IS the intended behaviour, and the safety is the
# per-field fallback below rather than the flag. Set to 0 to serve the pure
# Lead Analyst payload again.
BRIEF_LAYERS_ENABLED = os.getenv(
    "XE_BRIEF_LAYERS_ENABLED", "1").lower() in ("1", "true", "yes")


def overlay(shaped: dict, symbol: str, region: str = "us", *,
            conn: Any = None) -> dict:
    """Repoint the layer-owned fields on an already-shaped Brief payload."""
    if not BRIEF_LAYERS_ENABLED or not isinstance(shaped, dict):
        return shaped
    sources: dict[str, str] = {}
    try:
        from .valuation_layer import price_symbol
        from .expectations.case_layer import case_for_symbol

        sym = symbol.strip().upper()
        # ONE card for the whole overlay. Each of these built its own, and the
        # card is the expensive part — three builds was about four seconds on
        # the page's primary request.
        card_id = None
        try:
            from .expectations.expectations_card import build_card
            card_id = (build_card(sym, region=region, conn=conn) or {}).get("card_id")
        except Exception as _ce:
            log.debug("brief_layers(%s): no card (%s)", sym, _ce)

        val = price_symbol(sym, region=region, conn=conn) or {}
        # Read-only: `allow_generate` stays False, so rendering a Brief can
        # never trigger a paid call.
        case = case_for_symbol(sym, region=region, conn=conn,
                               card_id=card_id) or {}

        cases = (val.get("cases") or {}).get("scenarios") if val.get("ok") else None
        by_kind = {c["kind"]: c for c in (cases or [])}

        if by_kind.get("bull") and by_kind.get("bear") and by_kind.get("base"):
            spot = val.get("spot")
            base = by_kind["base"]["price"]
            prev = dict(shaped.get("target_range") or {})
            shaped["target_range"] = {
                **prev,
                "target_low": by_kind["bear"]["price"],
                "target_base": base,
                "target_high": by_kind["bull"]["price"],
                "expected": base,
                "basis": "driver_composed",
            }
            sources["target_range"] = "L2"
            if spot:
                shaped["upside_pct"] = round(base / spot - 1.0, 4)
                sources["upside_pct"] = "L2"

            sd = dict(shaped.get("scenario_detail") or {})
            sd["per_scenario_blended_prices"] = {
                k: v["price"] for k, v in by_kind.items()}
            sd["scenario_price_basis"] = (val.get("cases") or {}).get("basis")
            sd["scenario_price_anchor"] = val.get("anchor")
            shaped["scenario_detail"] = sd
            sources["scenario_detail.per_scenario_blended_prices"] = "L2"
        else:
            sources["target_range"] = (
                f"lead_analyst_row ({val.get('cases_unavailable_reason') or 'no_l2'})")

        if val.get("ok") and val.get("methods"):
            sd = dict(shaped.get("scenario_detail") or {})
            sd["methods"] = val["methods"]
            shaped["scenario_detail"] = sd
            shaped["valuation_by_method"] = {
                "methods": val["methods"],
                "comparison": val.get("comparison"),
                "disagreement": val.get("disagreement"),
                "methods_vs_price": val.get("methods_vs_price"),
                "cases": val.get("cases"),
                "anchor": val.get("anchor"),
            }
            sources["valuation_by_method"] = "L2"

        if case.get("ok"):
            narr = dict(shaped.get("narrative") or {})
            if case.get("story"):
                narr["thesis"] = case["story"]
                narr["summary"] = case["story"]
                sources["narrative.thesis"] = (
                    "L4 (written for an earlier price)" if case.get("card_moved") else "L4")
            for kind, key in (("bull", "bull_cases"), ("bear", "bear_cases"),
                              ("base", "base_cases")):
                mech = case.get(f"{kind}_mechanism")
                if mech:
                    narr[key] = [{"title": f"{kind.title()} case", "body": mech,
                                  "source": "case_layer"}]
                    sources[f"narrative.{key}"] = "L4"
            if case.get("street_where_we_differ"):
                narr["street_where_we_differ"] = case["street_where_we_differ"]
                narr["street_driving_assumption"] = case.get("street_driving_assumption")
                sources["narrative.street"] = "L4"
            shaped["narrative"] = narr

            if case.get("drivers"):
                sd = dict(shaped.get("scenario_detail") or {})
                sd["narrative_sensitivity"] = case["drivers"]
                shaped["scenario_detail"] = sd
                sources["scenario_detail.narrative_sensitivity"] = "L4"
        else:
            sources["narrative.thesis"] = f"lead_analyst_row ({case.get('reason')})"

        shaped["field_sources"] = sources
        shaped["layers"] = {
            "valuation": {k: val.get(k) for k in
                          ("ok", "baseline", "anchor", "drivers_source",
                           "cases_unavailable_reason")},
            "case": {"ok": case.get("ok"), "card_id": case.get("card_id"),
                     "model": case.get("model"), "cached": case.get("cached"),
                     # The prose may predate the current price. Said plainly,
                     # because prose presented as current when it is not is
                     # exactly what the card key exists to prevent.
                     "card_moved": case.get("card_moved"),
                     "written_at": case.get("created_at")},
        }
        return shaped
    except Exception as e:
        log.warning("brief_layers.overlay(%s) failed: %s", symbol, e)
        shaped["field_sources"] = {**sources, "_error": str(e)}
        return shaped
