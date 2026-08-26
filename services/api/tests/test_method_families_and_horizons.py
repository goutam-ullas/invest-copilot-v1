"""Method accuracy must group on a closed vocabulary and score at the claimed horizon.

Two defects this pins:

1. `methodology` was free text, so ~45 labels described about 7 real methods
   and every cell fragmented to n=5-9. Nothing in the table was significant.

2. Every row was scored at 63 days regardless of what the method claims. A DCF
   returns a present value and claims no price on a date; marking it against a
   two-month price move is a category error, not a poor score. It is most of
   why the DCF read worst (MAPE 0.544) and the sell-side PT read best (0.261) —
   the PT being the only method whose output IS the quantity measured.
"""
from __future__ import annotations

import pytest

from app.engines.analyst_calibration import (
    FAMILY_PRICE_HORIZON_MONTHS, METHOD_FAMILIES, normalize_method, scoring_basis,
)


@pytest.mark.parametrize("label,family", [
    ("dcf", "dcf"), ("DCF", "dcf"), ("revenue_dcf", "dcf"),
    ("scenario_dcf", "dcf"), ("run_custom_dcf", "dcf"), ("segment_dcf", "dcf"),
    ("forward_pe", "forward_pe"), ("forward_pe_valuation", "forward_pe"),
    ("sector_pe", "forward_pe"), ("self_relative_pe", "forward_pe"),
    ("peer_comparison", "peer"), ("peer_multiples", "peer"), ("peer_regression", "peer"),
    ("peg_ratio", "peg"), ("peg_analysis", "peg"),
    ("sell_side_consensus", "consensus_pt"), ("consensus_pt_anchor", "consensus_pt"),
    ("blended_multi_method", "blend"),
])
def test_labels_fold_into_families(label, family):
    assert normalize_method(label) == family


def test_the_real_production_sprawl_collapses():
    """These are actual labels observed in methodology_accuracy. Five of them
    are one method; before this they were five cells."""
    dcf_labels = ["dcf", "DCF", "revenue_dcf", "scenario_dcf", "run_custom_dcf"]
    assert len({normalize_method(x) for x in dcf_labels}) == 1


def test_unknown_labels_return_none_rather_than_a_new_cell():
    assert normalize_method("astrology") is None
    assert normalize_method("") is None
    assert normalize_method(None) is None


def test_every_family_declares_a_horizon_claim():
    """A family with no entry would silently fall through to 'no price claim'."""
    for fam in set(METHOD_FAMILIES.values()):
        assert fam in FAMILY_PRICE_HORIZON_MONTHS, f"{fam} has no declared horizon claim"


def test_a_dcf_is_never_scored_against_price():
    """The category error. A present value makes no dated price prediction, at
    ANY horizon — so no horizon may score it."""
    for horizon in ("3m", "6m", "12m"):
        basis, claimed = scoring_basis("dcf", horizon)
        assert basis == "not_a_price_forecast", f"DCF scored at {horizon}"
        assert claimed is None


def test_a_price_target_is_scored_at_twelve_months_only():
    assert scoring_basis("consensus_pt", "12m") == ("price_at_claimed_horizon", 12)
    assert scoring_basis("consensus_pt", "3m")[0] == "horizon_mismatch"
    assert scoring_basis("consensus_pt", "6m")[0] == "horizon_mismatch"


def test_forward_pe_and_peg_are_twelve_month_claims():
    for fam in ("forward_pe", "peg"):
        assert scoring_basis(fam, "12m") == ("price_at_claimed_horizon", 12)
        assert scoring_basis(fam, "3m")[0] == "horizon_mismatch"


def test_unknown_family_is_labelled_not_scored():
    assert scoring_basis(None, "12m") == ("unknown_method", None)


def test_the_63_day_default_scores_nothing():
    """The regression itself: EVERY row in production sat at 63 days (3m), and
    no method claims a 3-month price horizon. Under the fix that horizon
    produces no scored cells at all, which is the correct answer."""
    families = set(METHOD_FAMILIES.values())
    scored = [f for f in families if scoring_basis(f, "3m")[0] == "price_at_claimed_horizon"]
    assert scored == [], f"{scored} still scored at the 3-month horizon"


def test_claims_match_the_analyst_tools_horizon_map():
    """analyst_tools.METHOD_HORIZON_MONTHS is what the artifact shows the user.
    If the two drift, we score against a horizon we did not publish."""
    from app.engines.analyst_tools import METHOD_HORIZON_MONTHS
    for method, months in METHOD_HORIZON_MONTHS.items():
        fam = normalize_method(method)
        if fam is None:
            continue
        claimed = FAMILY_PRICE_HORIZON_MONTHS[fam]
        if months == 0:
            assert claimed is None, f"{method}: present value must claim no price horizon"
        else:
            assert claimed == months, f"{method}: {claimed} != published {months}"
