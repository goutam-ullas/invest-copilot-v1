from __future__ import annotations

import copy

import pytest

from app.fund_policy import frontier_track_catalog as subject


pytestmark = pytest.mark.unit


def test_current_catalog_is_valid_and_has_no_capital_authority():
    payload = subject.load_catalog()
    summary = subject.summarize_catalog(payload)

    assert summary == {
        "valid": True,
        "issues": [],
        "track_count": 14,
        "capability_count": 6,
        "active_or_held_tracks": 9,
        "capital_authority_present": False,
    }


def test_new_asset_class_fits_without_changing_risk_axis():
    payload = copy.deepcopy(subject.load_catalog())
    candidate = copy.deepcopy(payload["tracks"][5])
    candidate.update({
        "track_id": "T-FUTURE-INFRASTRUCTURE",
        "name": "Future infrastructure candidate",
        "asset_classes": ["listed_infrastructure"],
        "evidence_state": "OBSERVATION",
        "v22_idea_id": None,
    })
    payload["tracks"].append(candidate)

    assert subject.validate_catalog(payload) == ()
    assert payload["risk_axis"]["canonical_points"] == list(subject.RISK_POINTS)


def test_unknown_risk_point_and_capital_authority_fail_closed():
    payload = copy.deepcopy(subject.load_catalog())
    payload["tracks"][0]["risk_point_scope"].append("R99")
    payload["tracks"][1]["capital_authority"] = True

    issues = subject.validate_catalog(payload)

    assert "track_0_risk_scope" in issues
    assert "track_1_capital_authority" in issues


def test_capability_cannot_receive_portfolio_weight_or_target_unknown_track():
    payload = copy.deepcopy(subject.load_catalog())
    payload["capability_tracks"][0]["portfolio_weight_permitted"] = True
    payload["capability_tracks"][0]["outputs_to"] = ["T-NOT-REAL"]

    issues = subject.validate_catalog(payload)

    assert "capability_0_portfolio_weight" in issues
    assert "capability_0_unknown_output" in issues
