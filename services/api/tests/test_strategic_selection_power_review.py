from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import strategic_selection_power_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def test_review_validates_and_rejects_calibration_and_power_conclusions() -> None:
    assert review.load_and_validate_strategic_selection_power_review() == {
        "valid": True,
        "verdict": "rejected_for_calibration_and_power_conclusions",
        "high_findings": 7,
        "medium_findings": 1,
        "accepted_utility_count": 3,
        "synthetic_calibration_authorized": False,
        "power_conclusion_authorized": False,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def test_review_binds_exact_framework_and_tournament_v4_packages() -> None:
    payload = _payload()
    assert set(payload["bindings"]) == set(review.EXPECTED_BINDINGS)
    for binding in payload["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_only_three_narrow_utilities_are_accepted() -> None:
    acceptance = _payload()["narrow_utility_acceptance"]
    assert acceptance == review.EXPECTED_UTILITY_ACCEPTANCE
    assert acceptance["accepted_scope_only"] == [
        "deterministic_PCG64DXSM_random_number_generation",
        "circular_stationary_bootstrap_index_generation",
        "Wilson_95_percent_binomial_interval_calculation",
    ]
    assert all(
        acceptance[key] is False
        for key in (
            "accepted_as_integrated_calibration_methodology",
            "accepted_as_power_methodology",
            "accepted_as_empirical_research_authority",
        )
    )


def test_all_operational_and_methodology_gates_remain_closed() -> None:
    authority = _payload()["authority"]
    assert authority == review.EXPECTED_AUTHORITY
    assert authority["narrow_synthetic_utility_execution_authorized"] is True
    assert all(
        value is False
        for key, value in authority.items()
        if key != "narrow_synthetic_utility_execution_authorized"
    )


@pytest.mark.parametrize("finding_id", list(review.EXPECTED_FINDINGS))
def test_each_finding_is_immutable_after_canonical_rebind(
    monkeypatch: pytest.MonkeyPatch, finding_id: str
) -> None:
    payload = copy.deepcopy(_payload())
    payload["findings"][finding_id]["required_correction"] = "weakened"
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match="findings differs"):
        review.validate_strategic_selection_power_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="accepted"), "identity differs"),
        (lambda p: p.update(owner_profile_id="different_owner"), "identity differs"),
        (
            lambda p: p["bindings"]["power_framework_contract"].update(role="mutable"),
            "binding power_framework_contract differs",
        ),
        (lambda p: p["review_boundary"].update(real_outcomes_accessed=True), "review boundary differs"),
        (lambda p: p["severity_counts"].update(high=0), "severity counts differs"),
        (lambda p: p["narrow_utility_acceptance"]["accepted_scope_only"].append("RC"), "utility acceptance differs"),
        (lambda p: p["rejected_methodology_scope"].pop(), "rejected scope differs"),
        (lambda p: p["verdict"].update(framework_accepted_for_calibration=True), "verdict differs"),
        (lambda p: p["required_successor_sequence"].pop(), "successor sequence differs"),
        (lambda p: p["authority"].update(synthetic_calibration_authorized=True), "authority differs"),
        (lambda p: p["authority"].update(trades_authorized=0), "authority differs"),
    ],
)
def test_review_cannot_be_weakened_after_canonical_rebind(
    monkeypatch: pytest.MonkeyPatch, mutate, message: str
) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_strategic_selection_power_review(payload)


def test_unrebound_mutation_fails_at_canonical_boundary() -> None:
    payload = _payload()
    payload["authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content differs"):
        review.validate_strategic_selection_power_review(payload)


def test_review_has_exact_requested_path_and_ascii_content() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / (
        "docs/fund/stage4-strategic-selection-power-framework-independent-review-2026-08-08.json"
    )
