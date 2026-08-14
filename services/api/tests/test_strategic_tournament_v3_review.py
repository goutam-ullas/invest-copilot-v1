from __future__ import annotations

import copy
import hashlib
import json
import math

import pytest

from app.fund_policy import strategic_tournament_v3 as candidate
from app.fund_policy import strategic_tournament_v3_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_review_validates_and_rejects_v3_for_power_work_and_outcome_access() -> None:
    assert review.load_and_validate_strategic_tournament_v3_review() == {
        "valid": True,
        "verdict": "strategic_tournament_v3_rejected_for_power_work_and_outcome_access",
        "high_findings": 6,
        "medium_findings": 4,
        "five_fold_date_only_feasibility_preserved": True,
        "actual_date_eligibility_proven": False,
        "power_simulation_authorized": False,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def test_review_binds_exact_v3_package_and_fold_v4_acceptance() -> None:
    payload = _payload()
    assert set(payload["bindings"]) == set(review.EXPECTED_BINDINGS)
    for binding in payload["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_five_fold_date_only_schedule_is_preserved_but_not_empirical_authority() -> None:
    scope = _payload()["accepted_fold_v4_scope"]
    assert scope == review.EXPECTED_FOLD_SCOPE
    assert scope["outer_fold_count"] == 5
    assert scope["outer_validation_return_intervals"] == [
        [76, 88], [88, 100], [100, 112], [112, 124], [124, 136]
    ]
    assert scope["holdout_return_interval"] == [146, 182]
    assert scope["actual_date_eligibility_proven"] is False
    assert scope["accepted_as_empirical_preregistration"] is False


def test_static_benchmark_conflict_is_executable() -> None:
    document = candidate.load_canonical_preregistration(repo_root=review.REPO_ROOT)
    bounds = document["portfolio_and_path_contract"]["sleeve_bounds"]
    ordered = document["universe"]["ordered_sleeves"]
    weights = document["competition_contract"]["static_policy_member_weights_in_sleeve_order"]

    def within_bounds(member: list[float]) -> bool:
        return all(bounds[sleeve][0] <= weight <= bounds[sleeve][1] for sleeve, weight in zip(ordered, member))

    assert within_bounds(weights["cash_100"]) is False
    assert within_bounds(weights["global_equity_100"]) is False
    assert sum(value * value for value in weights["equity_nominal_60_40"]) > 0.35


def test_within_family_configuration_count_is_291() -> None:
    document = candidate.load_canonical_preregistration(repo_root=review.REPO_ROOT)
    counts = []
    for family in document["competition_contract"]["family_specifications"]:
        grid = family["inner_grid"]
        counts.append(math.prod(len(values) for values in grid.values()) if grid else 1)
    assert counts == [6, 1, 2, 6, 6, 6, 54, 108, 108]
    assert sum(counts) == 297
    assert sum(counts) - 6 == 291


def test_review_boundary_and_every_operational_authority_remain_closed() -> None:
    payload = _payload()
    assert payload["review_boundary"] == review.EXPECTED_REVIEW_BOUNDARY
    assert payload["preserved_authority"] == review.EXPECTED_AUTHORITY
    assert all(value is False for value in review.EXPECTED_AUTHORITY.values())


@pytest.mark.parametrize("finding_id", list(review.EXPECTED_FINDINGS))
def test_each_finding_is_exact_after_intentional_canonical_rebind(
    monkeypatch: pytest.MonkeyPatch, finding_id: str
) -> None:
    payload = copy.deepcopy(_payload())
    payload["findings"][finding_id]["required_correction"] = "weakened"
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match="findings differs"):
        review.validate_strategic_tournament_v3_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="accepted"), "identity differs"),
        (lambda p: p.update(owner_profile_id="different_owner"), "identity differs"),
        (
            lambda p: p["bindings"]["strategic_tournament_v3_preregistration"].update(role="mutable"),
            "binding strategic_tournament_v3_preregistration differs",
        ),
        (lambda p: p["review_boundary"].update(outcome_values_accessed=True), "review boundary differs"),
        (lambda p: p["accepted_fold_v4_scope"].update(outer_fold_count=4), "fold scope differs"),
        (lambda p: p["severity_counts"].update(high=0), "severity counts differs"),
        (
            lambda p: p["verdict"].update(
                strategic_tournament_v3_accepted_as_results_blind_preregistration_candidate_for_power_work=True
            ),
            "verdict differs",
        ),
        (lambda p: p["required_successor_sequence"].pop(), "successor sequence differs"),
        (lambda p: p["preserved_authority"].update(outcome_access_authorized=True), "authority differs"),
        (lambda p: p["preserved_authority"].update(trades_authorized=0), "authority differs"),
    ],
)
def test_review_semantics_cannot_be_weakened_after_canonical_rebind(
    monkeypatch: pytest.MonkeyPatch, mutate, message: str
) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_strategic_tournament_v3_review(payload)


def test_unrebound_mutation_fails_at_canonical_boundary() -> None:
    payload = _payload()
    payload["preserved_authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content differs"):
        review.validate_strategic_tournament_v3_review(payload)


def test_review_has_exact_requested_path_and_ascii_content() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v3-independent-review-2026-08-07.json"
    )
