"""Named drivers get the impact the MODEL measured, not one the model's author typed.

The prior design asked the agent for both the business name and the dollar
impact. It did the second by formula: five of eight drivers on both audited MSFT
runs carried the identical magnitude because all came from one LARGE x HIGH
bucket — price x 0.10 x 0.7, giving $34.75 at a price of 496.37 and $34.42 at
491.71. The figures tracked the share price, not the business.

Now the agent names and maps; the tornado prices.
"""
from __future__ import annotations

import json

import pytest

from app.engines.narrative_sensitivity import attach_measured_impact, rank_by_measured_impact

# The audited run's real tornado output.
CHECKLIST = {"sensitivity_analysis": {"ranked": [
    {"assumption": "margin_y5", "span_pct": 22.24, "delta_up_pct": 10.38,
     "delta_down_pct": -11.85, "price_up": 545.0, "price_down": 430.0, "shock_pct": 0.1},
    {"assumption": "exit_multiple", "span_pct": 10.40, "delta_up_pct": 5.2,
     "delta_down_pct": -5.2, "price_up": 520.0, "price_down": 468.0, "shock_pct": 0.1},
    {"assumption": "base_growth", "span_pct": 9.43, "delta_up_pct": 6.27,
     "delta_down_pct": -3.16, "price_up": 512.0, "price_down": 470.0, "shock_pct": 0.1},
    # WACC inverts: shocking the rate UP moves price DOWN.
    {"assumption": "wacc", "span_pct": 23.43, "delta_up_pct": -10.64,
     "delta_down_pct": 12.79, "price_up": 442.45, "price_down": 558.47, "shock_pct": 0.1},
], "baseline_price": 495.12}}

DRIVERS = [
    {"name": "Azure AI capacity constraints", "mechanism": "Capacity limits cap seat growth",
     "maps_to": "base_growth", "direction": "down", "evidence": "E012"},
    {"name": "Copilot mix shift", "mechanism": "Higher-margin seats lift blended margin",
     "maps_to": "margin_y5", "direction": "up"},
]


def test_impact_comes_from_the_tornado_not_the_driver():
    out = attach_measured_impact(CHECKLIST, DRIVERS, spot=496.37)
    by = {d["name"]: d for d in out}
    assert by["Copilot mix shift"]["impact"]["span_pct"] == 22.24
    assert by["Copilot mix shift"]["impact"]["source"] == "tornado_measured"


def test_a_typed_magnitude_never_becomes_the_published_one():
    """The exact failure mode: a driver arriving with its own dollar figure.

    The field still exists — the chart, driver_ev and price_distribution all
    read it — but it is now filled from the measured move, so a figure the
    agent typed cannot reach a reader as if the model had produced it.
    """
    d = [{**DRIVERS[0], "magnitude_dollar_asserted": -34.75, "probability": 0.8}]
    out = attach_measured_impact(CHECKLIST, d, spot=496.37)
    assert out[0]["magnitude_dollar"] != -34.75
    assert out[0]["magnitude_source"] == "tornado_measured"
    # kept for comparison, clearly labelled, never authoritative
    assert out[0]["magnitude_dollar_asserted"] == -34.75
    assert "probability" not in out[0]
    assert out[0]["impact"]["source"] == "tornado_measured"


def test_the_measured_magnitude_is_a_share_of_the_valuation_not_of_spot():
    """The move is a percentage of the price the tornado shocked around.
    Applying it to spot would misstate it exactly when model and market
    disagree — the case worth reading."""
    out = attach_measured_impact(CHECKLIST, [DRIVERS[0]], spot=1000.0)
    base = CHECKLIST["sensitivity_analysis"]["baseline_price"]
    move = out[0]["impact"]["move_pct"]
    assert out[0]["magnitude_dollar"] == round(base * move / 100.0, 2)


def test_a_wacc_driver_reads_the_favourable_leg_not_the_shocked_leg():
    """`direction` means favourable or adverse to VALUE. For WACC those are
    opposite: shocking the rate up takes the price down, so reading the leg
    that matches the shock would report a rate rise as upside."""
    out = attach_measured_impact(
        CHECKLIST,
        [{"name": "Discount rate relief", "mechanism": "Cost of capital falls as rates ease",
          "maps_to": "wacc", "direction": "up"}],
        spot=496.37,
    )
    assert out[0]["impact"]["move_pct"] > 0
    assert out[0]["magnitude_dollar"] > 0


def test_two_drivers_on_different_inputs_get_different_numbers():
    """The tell that the old figures were a formula: five drivers, one number."""
    out = attach_measured_impact(CHECKLIST, DRIVERS, spot=496.37)
    spans = {d["impact"]["span_pct"] for d in out}
    assert len(spans) == len(out), "distinct inputs produced identical magnitudes"


def test_direction_selects_the_matching_leg():
    out = attach_measured_impact(CHECKLIST, DRIVERS, spot=496.37)
    by = {d["name"]: d for d in out}
    assert by["Azure AI capacity constraints"]["impact"]["move_pct"] == -3.16   # down leg
    assert by["Copilot mix shift"]["impact"]["move_pct"] == 10.38               # up leg


def test_an_unmeasured_driver_says_so_instead_of_guessing():
    d = [{"name": "FTC remedy on bundling", "mechanism": "Forced unbundling",
          "maps_to": "", "direction": "down"}]
    out = attach_measured_impact(CHECKLIST, d, spot=496.37)
    imp = out[0]["impact"]
    assert imp["source"] == "unmeasured"
    assert "span_pct" not in imp and "dollar_span" not in imp
    assert "on-demand" in imp["note"], "should point at the pass that CAN price it"


def test_an_input_the_tornado_never_scored_is_not_invented():
    d = [{"name": "Long-run steady state", "mechanism": "Terminal growth assumption",
          "maps_to": "terminal_growth", "direction": "down"}]
    out = attach_measured_impact(CHECKLIST, d, spot=496.37)   # not in the fixture's rows
    assert out[0]["impact"]["source"] == "unmeasured"
    assert "magnitude_dollar" not in out[0], "an unmeasured driver gets no figure"


def test_ranking_is_by_measured_impact():
    out = rank_by_measured_impact(attach_measured_impact(CHECKLIST, DRIVERS, spot=496.37))
    assert out[0]["maps_to"] == "margin_y5", "should lead with what the model says matters"


def test_no_drivers_yields_nothing_rather_than_an_empty_chart():
    assert attach_measured_impact(CHECKLIST, [], spot=1.0) is None
    assert attach_measured_impact(CHECKLIST, None, spot=1.0) is None


# --- schema + wiring -------------------------------------------------------

def test_the_schema_no_longer_asks_for_a_dollar_figure():
    from app.engines.analyst_tools import get_analyst_tool_definitions
    sch = next(t for t in get_analyst_tool_definitions()
               if t["name"] == "finalize_report")["input_schema"]
    nsd = sch["properties"]["narrative_sensitivity_drivers"]
    assert "magnitude_dollar" not in nsd["items"]["properties"]
    assert "maps_to" in nsd["items"]["properties"]
    assert "narrative_sensitivity_drivers" not in sch["required"], \
        "a chart input must not be able to fail a whole verdict"


def test_persist_prices_the_drivers():
    import inspect
    from app.engines import lead_analyst
    src = inspect.getsource(lead_analyst)
    assert "attach_measured_impact" in src
    assert 'checklist["narrative_sensitivity_priced"]' in src


def test_the_system_prompt_now_instructs_on_the_outside_view():
    """The diagnosis: 17,272 chars of system prompt with zero mentions of
    cohort, base rate or reference class, while the data sat in the user
    message. Context without instruction was ignored."""
    from app.engines.lead_analyst import _build_system_prompt
    p = _build_system_prompt(sector="Technology", price=491.71, market_cap=3.6e12,
                             calibration_context=None, max_iterations=24,
                             framework_hint=None)
    for kw in ("outside view", "cohort", "reference class", "mechanism"):
        assert kw.lower() in p.lower(), f"system prompt never mentions {kw!r}"


def test_the_summariser_carries_the_consensus_check_through():
    """It copies a FIXED key list, so a tool can return a field and have it
    vanish — which is what happened to the consensus cross-check."""
    import inspect
    from app.integrations import openai_llm
    src = inspect.getsource(openai_llm)
    i = src.find('summary["reverse_dcf"]')
    assert 'consensus_check' in src[i:i + 700]


# --- filing-seeded drivers: the agent never authored any -------------------

def test_inference_weights_the_name_over_filing_prose():
    """First-match-wins over an ordered keyword list collapsed 5 of 6 real
    MSFT drivers onto margin_y5: their mechanisms are long filing extracts
    where "costs" and "productivity" appear incidentally. The name carries the
    driver's identity, so it outweighs the mechanism."""
    from app.engines.narrative_sensitivity import infer_maps_to
    # The name is unambiguously about demand; the mechanism mentions just as
    # many margin terms in passing. Only the name weighting breaks the tie.
    assert infer_maps_to(
        "Enterprise AI adoption drives demand expansion",
        "Serving it carries opex and pricing consequences that touch margin.",
    ) == "base_growth"


def test_an_ambiguous_driver_stays_unmapped_rather_than_guessing():
    """Below the margin threshold the honest answer is no mapping: an
    unmeasured driver is better than one priced against an input it does not
    move."""
    from app.engines.narrative_sensitivity import infer_maps_to
    # one growth keyword, one margin keyword, both only in the mechanism
    assert infer_maps_to("Mixed effects", "revenue and margin both shift") is None


def test_drivers_sharing_an_input_are_not_presented_as_independent():
    """A tornado span belongs to the INPUT. Eight distinct-sounding names all
    resolving to base_growth would otherwise render eight identical magnitudes
    and read as eight independent findings."""
    seeds = [
        {"name": "Enterprise AI adoption", "mechanism": "adoption broadens demand",
         "direction": "up"},
        {"name": "Open-source model displacement",
         "mechanism": "free models displace paid revenue", "direction": "down"},
        {"name": "Pricing pressure on core",
         "mechanism": "discounting compresses gross margin", "direction": "down"},
    ]
    out = attach_measured_impact(CHECKLIST, seeds, spot=496.37)
    shared = [e for e in out if e["maps_to"] == "base_growth"]
    assert len(shared) == 2
    for e in shared:
        assert e["independent"] is False
        assert len(e["shared_input_with"]) == 1
        assert "not additive" in e["impact"]["note"]
    solo = [e for e in out if e["maps_to"] == "margin_y5"][0]
    assert solo.get("independent") is not False
    assert "shared_input_with" not in solo


def test_seeded_drivers_get_an_inferred_mapping():
    """On all four audited MSFT runs the agent submitted no valid driver list
    and the engine substituted filing seed candidates —
    `authorship.narrative_drivers` reads 'machine:filing_seed', which is why the
    same four names recur verbatim. Those names are real filing-derived business
    drivers; they simply carried no model mapping, so nothing could price them."""
    from app.engines.narrative_sensitivity import infer_maps_to
    assert infer_maps_to("Microsoft 365 Copilot and Agentic AI Monetization",
                         "seat monetization scales") == "base_growth"
    assert infer_maps_to("AI competitive intensity and execution risk",
                         "rivals displace workloads") == "base_growth"


def test_an_inferred_mapping_is_labelled_as_inferred():
    """A heuristic must be legible as one — a reader has to be able to tell a
    mapping the analyst declared from one a keyword table guessed."""
    seeded = [{"name": "Gross margin mix shift", "mechanism": "pricing and cost mix",
               "direction": "up"}]                      # no maps_to, as seeds arrive
    out = attach_measured_impact(CHECKLIST, seeded, spot=496.37)
    assert out[0]["maps_to"] == "margin_y5"
    assert out[0]["maps_to_source"] == "inferred"
    # the span is the one the tornado measured for that input, not invented
    assert out[0]["impact"]["span_pct"] == 22.24
    assert out[0]["impact"]["source"] == "tornado_measured"


def test_an_agent_declared_mapping_is_not_overwritten():
    out = attach_measured_impact(CHECKLIST, DRIVERS, spot=496.37)
    assert all(d["maps_to_source"] == "agent" for d in out)


def test_an_unmappable_driver_still_refuses_to_invent():
    out = attach_measured_impact(
        CHECKLIST, [{"name": "Board composition change", "mechanism": "governance",
                     "direction": "down"}], spot=496.37)
    assert out[0]["maps_to"] is None
    assert out[0]["impact"]["source"] == "unmeasured"


# --- the narrative validator was rejecting business facts ------------------

def test_business_percentages_are_not_validated_as_returns():
    """Four consecutive narratives fell back to the canonical template. The
    upside classifier treated any percentage within 40 chars of 'implying' /
    'reaching' as a price-return claim, so 'guidance implying 15% revenue
    growth' was checked against price anchors and rejected."""
    from app.engines.narrative_composer import _extract_upside_percent_figures as f
    assert f("guidance implying 15% revenue growth") == []
    assert f("management implying 12.5% margin expansion") == []
    assert f("Azure reaching 40% of revenue") == []


def test_real_return_claims_are_still_caught():
    """Narrowing the classifier must not blind it to actual drift."""
    from app.engines.narrative_composer import _extract_upside_percent_figures as f
    assert f("implies a bull case of 28% upside") == [28.0]
    assert f("-10.9% downside to the bear case") == [-10.9]
    assert f("implying 24.6% to target") == [24.6]


# --- the narrative headlines the methods, not a blend --------------------

def _msft_verdict() -> dict:
    """The MSFT staged run: DCF $378.62, forward P/E $486.46, spot $496.37."""
    return {
        "per_scenario_method_prices": {
            "bear": {"dcf": 332.41, "forward_pe": 356.56},
            "base": {"dcf": 378.62, "forward_pe": 486.46},
            "bull": {"dcf": 526.31, "forward_pe": 609.70},
        },
        "expected_price": 458.84,
        "target_base": 452.23,
    }


def test_the_payload_shows_each_method_and_the_gap_between_them():
    """The narrative could only ever headline the blend because the blend was
    the only valuation in front of it."""
    from app.engines.narrative_composer import _method_block
    block = _method_block(_msft_verdict(), 496.37)
    assert "Discounted cash flow" in block and "$378.62" in block
    assert "Forward P/E" in block and "$486.46" in block
    assert "-23.7%" in block                      # DCF base vs spot
    assert "DISAGREEMENT" in block and "28.5% apart" in block
    assert "NOT averaged" in block


def _narrative(first_line: str) -> dict:
    """A narrative that passes every other rule, so only the opener varies.

    Both length floors are 80 chars; a short fixture dies before the headline
    rule runs and the test then passes for the wrong reason.
    """
    return {
        "thesis": first_line + " Cloud growth remains the swing factor into "
                  "next year, and the capex line is what separates the two "
                  "readings. The primary risk is that spending outruns "
                  "realised demand.",
        "explanation_short": "Our methods disagree on this name.",
        "why_now": "Earnings land in three weeks and capex guidance moves both readings.",
        "primary_risk": "Capex outruns cloud demand and the payback period stretches.",
        "variant_perception": "Consensus underweights the capex drag on near-term "
                              "free cash flow and treats the buildout as fully funded.",
    }


def test_a_method_anchored_opener_is_accepted():
    """An opener citing the DCF's own -23.7% used to be rejected for not
    matching the probability-weighted -7.6% — the one number we no longer
    publish as THE valuation."""
    from app.engines.narrative_composer import _validate_narrative, NarrativeValidationError
    # Phrased so BOTH guards actually fire: "$378.62" hits the dollar-anchor
    # check and "implying -23.7%" is upside-language the percent check reads.
    nar = _narrative(
        "Our DCF puts Microsoft at $378.62, implying -23.7% against the "
        "$496.37 price, while a normal forward multiple on next year's "
        "earnings puts it at $486.46.")
    try:
        _validate_narrative(nar, _msft_verdict(), "MSFT", current_price=496.37,
                            source_pool=None)
    except NarrativeValidationError as e:
        raise AssertionError(f"method-anchored opener rejected: {e}")


def test_an_upside_matching_no_computed_number_is_still_rejected():
    """The guard's real job survives: a figure that traces to nothing."""
    from app.engines.narrative_composer import _validate_narrative, NarrativeValidationError
    nar = _narrative("We see Microsoft implying +64.0% upside from here.")
    try:
        _validate_narrative(nar, _msft_verdict(), "MSFT", current_price=496.37,
                            source_pool=None)
        raise AssertionError("an untraceable upside should be rejected")
    except NarrativeValidationError as e:
        assert "+64.0%" in str(e), e


def test_a_negative_upside_keeps_its_sign():
    """"implying -8.9% to target" used to extract as +8.9: between a space and
    a minus there is no word boundary, so the match started at the digit and
    dropped the sign. A correctly stated downside then read as an upside of the
    same size, and the sign-sensitive headline check rejected it."""
    from app.engines.narrative_composer import _extract_upside_percent_figures as f
    assert f("implying -8.9% to target") == [-8.9]
    assert f("implying -23.7% against the price") == [-23.7]
    assert f("implying +23.7% upside") == [23.7]
    # and the narrowing that keeps business facts out still holds
    assert f("guidance implying 15% revenue growth") == []
