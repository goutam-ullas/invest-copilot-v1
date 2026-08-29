"""The engine sizes the move; the model only says which way.

The 2.7 gate measured that asking this model for a calibrated magnitude does not
work: no feedback on what a move does, a partly-inert range, and sign reversals
on all four drivers for AVGO across replicates of IDENTICAL evidence. So the
contract asks for direction and mechanism, and these tests pin the three things
that keep the engine's sizing honest -- relevance, no compounding, and no
double-counting what the consensus already holds.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import assertion_sizing as az


def _claim(cid, *, polarity="positive", horizon="medium",
           magnitude="MEDIUM", probability="MEDIUM", priced_in=False):
    return {"claim_id": cid, "polarity": polarity, "horizon": horizon,
            "claim_json": {"magnitude_band": magnitude,
                           "probability_band": probability,
                           "consensus_priced_in": priced_in}}


def _a(driver="g0", direction="lower", cites=("c1",)):
    return {"driver": driver, "direction": direction,
            "mechanism": "customer concentration in the AI ASIC ramp",
            "cited_claim_ids": list(cites)}


# --- relevance ------------------------------------------------------------

def test_a_descriptive_fact_licenses_nothing():
    """"Segment Gaming is 4.2% of revenue" is tier A, true, audited, and says
    nothing about whether the company compounds at 19.3% for five years. It
    arrives neutral and horizon-less, which is exactly what the gate keys on."""
    seg = {"claim_id": "seg", "polarity": "neutral", "horizon": None,
           "claim_json": {}}
    assert az.is_relevant(seg) is False
    r = az.size([_a(cites=("seg",))], {"seg": seg})
    assert r["notches"] == {}
    assert r["dropped"][0]["why"] == "no_relevant_cited_claim"


def test_a_directional_dated_claim_licenses_a_move():
    by = {"c1": _claim("c1")}
    r = az.size([_a()], by)
    assert r["notches"] == {"g0": -2}          # -0.5σ at 0.25σ per notch


def test_relevance_needs_BOTH_direction_and_horizon():
    assert az.is_relevant(_claim("c", polarity="neutral")) is False
    assert az.is_relevant(_claim("c", horizon=None)) is False
    assert az.is_relevant(_claim("c")) is True


# --- no compounding -------------------------------------------------------

def test_restating_one_mechanism_does_not_move_the_driver_twice():
    """Otherwise the layer manufactures displacement by saying the same thing
    four ways — and a prior probe showed it will restate."""
    by = {"c1": _claim("c1"), "c2": _claim("c2")}
    one = az.size([_a(cites=("c1",))], by)["notches"]["g0"]
    four = az.size([_a(cites=("c1",)), _a(cites=("c2",)),
                    _a(cites=("c1",)), _a(cites=("c2",))], by)["notches"]["g0"]
    assert four == one


def test_the_stronger_band_wins_rather_than_the_sum():
    by = {"small": _claim("small", magnitude="SMALL"),
          "large": _claim("large", magnitude="LARGE")}
    r = az.size([_a(cites=("small",)), _a(cites=("large",))], by)
    # LARGE alone: 0.5σ × 1.5 = 0.75σ = 3 notches. Not 0.5×(0.5+1.5).
    assert r["notches"]["g0"] == -3


# --- the extraction pipeline's bands, not the model's ---------------------

def test_band_scales_come_from_the_filing_extraction():
    by = {"s": _claim("s", magnitude="SMALL", probability="LOW"),
          "l": _claim("l", magnitude="LARGE", probability="HIGH")}
    small = abs(az.size([_a(cites=("s",))], by)["notches"].get("g0", 0))
    large = abs(az.size([_a(cites=("l",))], by)["notches"]["g0"])
    assert large > small


def test_a_claim_the_consensus_already_holds_moves_nothing():
    """Shifting the prior on something already in the base rate double-counts —
    the same deterministic suppression the assumptions pipeline applies."""
    by = {"c1": _claim("c1", priced_in=True)}
    r = az.size([_a()], by)
    assert r["notches"] == {}
    assert r["dropped"][0]["why"] == "all_cited_claims_priced_in"


# --- shape ----------------------------------------------------------------

def test_direction_sets_the_sign():
    by = {"c1": _claim("c1")}
    assert az.size([_a(direction="lower")], by)["notches"]["g0"] < 0
    assert az.size([_a(direction="higher")], by)["notches"]["g0"] > 0


def test_an_unknown_driver_or_direction_is_dropped():
    by = {"c1": _claim("c1")}
    assert az.size([_a(driver="wacc")], by)["notches"] == {}
    assert az.size([_a(direction="sideways")], by)["notches"] == {}


def test_an_uncited_assertion_is_dropped():
    assert az.size([_a(cites=())], {})["notches"] == {}


def test_the_model_cannot_smuggle_a_magnitude():
    """Any size field the model adds is ignored — the sizing reads driver,
    direction and citations only."""
    by = {"c1": _claim("c1")}
    plain = az.size([_a()], by)["notches"]["g0"]
    smuggled = dict(_a()); smuggled.update(delta_sigma=99, magnitude=99, our_value=99)
    assert az.size([smuggled], by)["notches"]["g0"] == plain


def test_a_driver_asserted_both_ways_moves_nothing():
    """AVGO's first working call returned `g0 higher` (the AI ramp) and
    `g0 lower` ("real countervailing forces exist") in ONE response. Picking the
    louder manufactures a view the model did not hold; netting is compounding
    under another name. Two-sided evidence means the base rate stands."""
    by = {"c1": _claim("c1"), "c2": _claim("c2", magnitude="LARGE")}
    r = az.size([_a(direction="higher", cites=("c1",)),
                 _a(direction="lower", cites=("c2",))], by)
    assert r["notches"] == {}
    assert r["contested_drivers"] == ["g0"]
    assert any(d.get("why") == "contested_both_directions" for d in r["dropped"])


def test_contesting_one_driver_does_not_silence_another():
    by = {"c1": _claim("c1"), "c2": _claim("c2")}
    r = az.size([_a("g0", "higher", ("c1",)), _a("g0", "lower", ("c2",)),
                 _a("mstar", "higher", ("c1",))], by)
    assert "g0" not in r["notches"]
    assert r["notches"]["mstar"] > 0


def test_detail_records_what_sized_the_move():
    by = {"c1": _claim("c1")}
    d = az.size([_a()], by)["detail"][0]
    assert d["sized_by_claim"] == "c1"
    assert d["notches_proposed"] == -2
    assert d["band_scale"] == 1.0
    assert "customer concentration" in d["mechanism"]
