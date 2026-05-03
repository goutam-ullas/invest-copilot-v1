"""Bug 6 — narrative_sensitivity_seed candidate generation.

The seed pre-extracts candidate drivers from risk_factors / opportunities
/ optionality.evidence so the Lead Analyst's Stage 6b job is selection +
refinement, not construction-from-scratch. Tests cover:
  - balanced upside/downside output
  - magnitude_band → $ conversion using LARGE/HIGH × current_price
  - business-specific name preservation
  - graceful empty-input handling (ETFs, backfill in progress)
  - rendered briefing block shape
"""
from __future__ import annotations

import pytest

from app.engines.narrative_sensitivity_seed import (
    _convert_to_dollar_impact,
    compute_candidate_drivers,
    render_candidates_block,
)


# ---------------------------------------------------------------------------
# Fixtures — synthetic risk / opportunity payloads
# ---------------------------------------------------------------------------


def _sample_risks() -> dict:
    return {
        "technology_risk": [
            {
                "title": "Datacenter ASIC competition risk",
                "description": (
                    "Hyperscaler custom-silicon programs (Google TPU, "
                    "Amazon Trainium) compress GPU ASPs in FY27"
                ),
                "severity": "HIGH",
                "probability_band": "HIGH",
                "magnitude_band": "LARGE",
                "segment_affected": "Datacenter",
                "peer_analog": "Cisco vs whitebox switching 2010-2015",
                "consensus_priced_in": False,
                "time_horizon": "medium",
            }
        ],
        "competitive_risk": [
            {
                "title": "AMD MI300 share gain",
                "description": "AMD captures 15% datacenter GPU share by FY27",
                "severity": "MEDIUM",
                "probability_band": "MEDIUM",
                "magnitude_band": "MEDIUM",
                "segment_affected": "Datacenter",
                "peer_analog": "",
                "consensus_priced_in": True,
                "time_horizon": "medium",
            }
        ],
        "regulatory_risk": [],
        "supply_chain_risk": [],
        "macro_risk": [],
        "operational_risk": [],
        "disruption_flag": False,
        "summary": "",
    }


def _sample_opportunities() -> dict:
    return {
        "technology_opportunity": [
            {
                "title": "Software attach rate expansion",
                "description": (
                    "CUDA + DGX Cloud paid attach climbs 8pp; recurring "
                    "software adds 200bps to terminal margin"
                ),
                "severity": "HIGH",
                "probability_band": "HIGH",
                "magnitude_band": "LARGE",
                "segment_affected": "Software",
                "peer_analog": "Microsoft Azure ARR rerating",
                "consensus_priced_in": False,
                "time_horizon": "long",
            }
        ],
        "market_expansion": [
            {
                "title": "Sovereign AI buildout",
                "description": "EU + Middle East sovereign AI clusters add $30B TAM",
                "severity": "MEDIUM",
                "probability_band": "MEDIUM",
                "magnitude_band": "MEDIUM",
                "segment_affected": "Datacenter",
                "peer_analog": "",
                "consensus_priced_in": False,
                "time_horizon": "medium",
            }
        ],
        "regulatory_tailwind": [],
        "demand_tailwind": [],
        "competitive_advantage": [],
        "disruption_winner": True,
        "summary": "",
    }


# ---------------------------------------------------------------------------
# Conversion math
# ---------------------------------------------------------------------------


def test_convert_to_dollar_impact_large_high_on_100_stock():
    """LARGE × HIGH × $100 = 0.10 × 0.7 × 100 = $7.00 → -7.0 for risk."""
    impact = _convert_to_dollar_impact("LARGE", "HIGH", 100.0, is_negative=True)
    assert impact == -7.0


def test_convert_to_dollar_impact_medium_low():
    """MEDIUM × LOW × $200 = 0.05 × 0.15 × 200 = $1.50."""
    impact = _convert_to_dollar_impact("MEDIUM", "LOW", 200.0, is_negative=False)
    assert impact == 1.5


def test_convert_to_dollar_impact_handles_unknown_band():
    """Unknown bands return None — don't ship fabricated magnitudes."""
    assert _convert_to_dollar_impact("HUGE", "HIGH", 100.0, is_negative=True) is None
    assert _convert_to_dollar_impact("LARGE", "FOOBAR", 100.0, is_negative=True) is None


# ---------------------------------------------------------------------------
# compute_candidate_drivers — main happy path + edge cases
# ---------------------------------------------------------------------------


def test_compute_candidates_balances_upside_downside():
    """With both risks AND opportunities present, the result must include
    at least 1 of each direction so the validator's mix-check passes."""
    cands = compute_candidate_drivers(
        "NVDA",
        current_price=100.0,
        risks=_sample_risks(),
        opportunities=_sample_opportunities(),
    )
    assert len(cands) >= 2
    ups = [c for c in cands if c["direction"] == "up"]
    downs = [c for c in cands if c["direction"] == "down"]
    assert len(ups) >= 1
    assert len(downs) >= 1


def test_compute_candidates_uses_magnitude_band_conversion():
    """LARGE × HIGH risk on $100 stock → driver with magnitude_dollar = -7.0."""
    cands = compute_candidate_drivers(
        "NVDA",
        current_price=100.0,
        risks=_sample_risks(),
        opportunities={},
    )
    # The Datacenter ASIC risk is LARGE × HIGH → -7.0.
    asic = next(
        c for c in cands
        if "ASIC" in c["name"] or "Datacenter ASIC" in c["name"]
    )
    assert asic["magnitude_dollar"] == -7.0
    assert asic["direction"] == "down"
    assert asic["source"] == "risk_factor"


def test_compute_candidates_naming_preserves_specificity():
    """Candidates must carry >=2-word business-specific names that the
    NSD validator will accept (no generic single words like 'Growth')."""
    cands = compute_candidate_drivers(
        "NVDA",
        current_price=100.0,
        risks=_sample_risks(),
        opportunities=_sample_opportunities(),
    )
    assert cands, "expected at least one candidate"
    for c in cands:
        words = c["name"].strip().split()
        assert len(words) >= 2, f"name '{c['name']}' is single-word"
        # Mechanism must be long enough to satisfy the validator (>=20 chars).
        assert len(c["mechanism"]) >= 20


def test_compute_candidates_returns_empty_when_no_signals():
    """Older symbols / ETFs / backfill-in-progress: no risks AND no
    opportunities → empty list. Caller (LA briefing) skips rendering."""
    cands = compute_candidate_drivers(
        "ETF",
        current_price=100.0,
        risks=None,
        opportunities=None,
    )
    assert cands == []


def test_compute_candidates_skips_band_conversion_without_price():
    """Without `current_price` the band → $ conversion can't run.
    Risk/opportunity candidates are skipped (we don't fabricate $).
    Only optionality candidates (which carry $ directly) survive."""
    cands = compute_candidate_drivers(
        "NVDA",
        current_price=None,
        risks=_sample_risks(),
        opportunities=_sample_opportunities(),
    )
    # No optionality scenarios passed → result is empty.
    assert cands == []


def test_compute_candidates_extracts_optionality_evidence():
    """Per-scenario optionality.evidence carries `value_per_share` directly.
    Pull as upside candidates without re-running the band conversion."""
    scenarios = {
        "bull": {
            "optionality": {
                "value_per_share": 25.0,
                "evidence": [
                    {
                        "name": "Robotaxi network launch",
                        "mechanism": (
                            "FSD unsupervised approval enables paid robotaxi "
                            "network in 5 metros by FY27; net incremental margin"
                        ),
                        "value_per_share": 18.0,
                        "probability_band": "MEDIUM",
                    }
                ],
            }
        }
    }
    cands = compute_candidate_drivers(
        "TSLA",
        current_price=200.0,
        scenarios=scenarios,
        risks={},
        opportunities={},
    )
    assert len(cands) == 1
    assert cands[0]["source"] == "optionality"
    assert cands[0]["direction"] == "up"
    assert cands[0]["magnitude_dollar"] == 18.0


def test_compute_candidates_caps_at_max():
    """When the source signals exceed 8 candidates, output capped at 8."""
    big_risks = {"technology_risk": [], "competitive_risk": []}
    for i in range(15):
        big_risks["technology_risk"].append({
            "title": f"Risk number {i} component",
            "description": (
                f"Item {i}: a sufficiently long mechanism description "
                f"that satisfies the validator threshold."
            ),
            "severity": "HIGH",
            "probability_band": "HIGH",
            "magnitude_band": "LARGE",
            "segment_affected": "X",
            "consensus_priced_in": False,
            "time_horizon": "medium",
        })
    big_opps = {"technology_opportunity": []}
    for i in range(5):
        big_opps["technology_opportunity"].append({
            "title": f"Opportunity number {i} angle",
            "description": (
                f"Item {i}: a sufficiently long mechanism description "
                f"that satisfies the validator threshold."
            ),
            "severity": "HIGH",
            "probability_band": "HIGH",
            "magnitude_band": "LARGE",
            "segment_affected": "X",
            "consensus_priced_in": False,
            "time_horizon": "medium",
        })
    cands = compute_candidate_drivers(
        "TEST", current_price=100.0,
        risks=big_risks, opportunities=big_opps,
    )
    assert len(cands) <= 8
    # Mix preserved.
    assert any(c["direction"] == "up" for c in cands)
    assert any(c["direction"] == "down" for c in cands)


def test_compute_candidates_sorted_by_abs_magnitude_desc():
    """UI consumes the order — top driver should be the largest impact."""
    cands = compute_candidate_drivers(
        "NVDA", current_price=100.0,
        risks=_sample_risks(), opportunities=_sample_opportunities(),
    )
    mags = [abs(c["magnitude_dollar"]) for c in cands]
    # Allow the balance-step's first up + first down ordering, then strict
    # desc afterward — verify the global order is monotonically descending.
    assert mags == sorted(mags, reverse=True)


def test_compute_candidates_dedupes_names():
    """If risk + opportunity buckets produce the same name, dedup keeps one."""
    risks = {
        "technology_risk": [{
            "title": "Datacenter ASIC competition",
            "description": "x" * 25,
            "severity": "HIGH", "probability_band": "HIGH",
            "magnitude_band": "LARGE",
        }]
    }
    opps = {
        "technology_opportunity": [{
            "title": "Datacenter ASIC competition",  # dup name
            "description": "y" * 25,
            "severity": "HIGH", "probability_band": "HIGH",
            "magnitude_band": "LARGE",
        }]
    }
    cands = compute_candidate_drivers(
        "X", current_price=100.0, risks=risks, opportunities=opps,
    )
    names = [c["name"] for c in cands]
    assert len(names) == len(set(names))


def test_compute_candidates_handles_missing_engine_gracefully(monkeypatch):
    """Engines raise / return None: must not propagate. Empty list is safe."""
    monkeypatch.setattr(
        "app.engines.risk_factors_engine.get_latest_risks",
        lambda sym: (_ for _ in ()).throw(RuntimeError("db down")),
    )
    monkeypatch.setattr(
        "app.engines.opportunities_engine.get_latest_opportunities",
        lambda sym: None,
    )
    # No explicit risks/opportunities passed → falls through to engine
    # lookups, which raise / return None. Must not propagate.
    cands = compute_candidate_drivers("NVDA", current_price=100.0)
    assert cands == []


# ---------------------------------------------------------------------------
# render_candidates_block — markdown shape
# ---------------------------------------------------------------------------


def test_render_block_empty_returns_empty_string():
    assert render_candidates_block([]) == ""


def test_render_block_includes_header_and_each_candidate():
    cands = compute_candidate_drivers(
        "NVDA", current_price=100.0,
        risks=_sample_risks(), opportunities=_sample_opportunities(),
    )
    rendered = render_candidates_block(cands)
    assert "NARRATIVE DRIVER CANDIDATES" in rendered
    # Each candidate appears with its name + mechanism.
    for c in cands:
        assert c["name"] in rendered
    # Sign convention — at least one up candidate has a "+$" prefix.
    if any(c["direction"] == "up" for c in cands):
        assert "+$" in rendered
