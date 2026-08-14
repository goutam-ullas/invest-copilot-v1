from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import strategic_tournament_v4_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_review_validates_and_rejects_complete_synthetic_calibration() -> None:
    assert review.load_and_validate_strategic_tournament_v4_review() == {
        "valid": True,
        "verdict": "strategic_tournament_v4_rejected_for_complete_synthetic_calibration_and_power",
        "P1_findings": 6,
        "P2_findings": 2,
        "family_count": 7,
        "configuration_count": 45,
        "five_fold_date_only_feasibility_preserved": True,
        "complete_tournament_power_simulation_authorized": False,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def test_review_binds_exact_tournament_package_and_fold_acceptance() -> None:
    payload = _payload()
    assert set(payload["bindings"]) == set(review.EXPECTED_BINDINGS)
    for binding in payload["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_verified_counts_comparator_separation_and_cost_symmetry_are_preserved() -> None:
    structure = _payload()["verified_tournament_structure"]
    assert structure["deployable_family_count"] == 7
    assert structure["configuration_count_by_family"] == [2, 1, 2, 4, 4, 16, 16]
    assert structure["total_configuration_count"] == 45
    assert structure["reporting_comparators_enter_selection"] is False
    assert structure["reporting_comparators_may_win"] is False
    assert structure["reporting_comparators_may_be_deployed"] is False
    assert structure["first_transition_cost_included"] is True
    assert structure["symmetric_cost_application_declared"] is True


def test_fold_v4_acceptance_is_preserved_only_for_date_arithmetic() -> None:
    fold = _payload()["accepted_fold_v4_scope"]
    assert fold["outer_validation_return_intervals"] == review.EXPECTED_OUTER_INTERVALS
    assert fold["champion_freeze_boundary"] == 146
    assert fold["holdout_return_interval"] == [146, 182]
    assert fold["authoritative_date_only_fold_generation"] is True
    assert fold["actual_date_eligibility_proven"] is False
    assert fold["accepted_as_empirical_preregistration"] is False
    assert fold["accepted_as_outcome_access_authority"] is False


def test_all_eight_findings_and_severity_counts_are_exact() -> None:
    payload = _payload()
    assert [finding["severity"] for finding in payload["findings"].values()] == ["P1"] * 6 + ["P2"] * 2
    assert payload["severity_counts"] == {"P0": 0, "P1": 6, "P2": 2, "P3": 0}


def test_review_boundary_and_all_operational_authorities_remain_closed() -> None:
    payload = _payload()
    boundary = payload["review_boundary"]
    for key in (
        "outcome_values_accessed", "market_observations_accessed", "database_rows_accessed",
        "provider_endpoints_accessed", "quarantined_results_accessed", "calibration_or_backtest_run",
        "development_tournament_run", "holdout_opened",
    ):
        assert boundary[key] is False
    assert payload["preserved_authority"] == review.EXPECTED_AUTHORITY
    assert all(value is False for value in review.EXPECTED_AUTHORITY.values())


@pytest.mark.parametrize("section", list(review.EXPECTED_SECTION_SHA256))
def test_each_section_is_protected_after_top_level_canonical_rebind(
    monkeypatch: pytest.MonkeyPatch, section: str,
) -> None:
    payload = copy.deepcopy(_payload())
    if isinstance(payload[section], dict):
        payload[section]["unauthorized_extra"] = True
    else:
        payload[section].append("unauthorized_extra")
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=f"{section} differs"):
        review.validate_strategic_tournament_v4_review(payload, verify_bound_files=False)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="accepted"), "identity differs"),
        (lambda p: p.update(owner_profile_id="different_owner"), "identity differs"),
        (
            lambda p: p["bindings"]["strategic_tournament_v4_preregistration"].update(role="mutable"),
            "bindings differs",
        ),
        (lambda p: p["severity_counts"].update(P1=0), "severity_counts differs"),
        (
            lambda p: p["verdict"].update(
                strategic_tournament_v4_accepted_as_executable_preregistration_for_complete_synthetic_calibration_and_power=True
            ),
            "verdict differs",
        ),
        (lambda p: p["preserved_authority"].update(complete_tournament_power_simulation_authorized=True), "preserved_authority differs"),
        (lambda p: p["preserved_authority"].update(outcome_access_authorized=True), "preserved_authority differs"),
        (lambda p: p["preserved_authority"].update(trades_authorized=0), "preserved_authority differs"),
    ],
)
def test_review_cannot_be_weakened_after_canonical_rebind(
    monkeypatch: pytest.MonkeyPatch, mutate, message: str,
) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_strategic_tournament_v4_review(payload, verify_bound_files=False)


def test_unrebound_mutation_fails_at_canonical_boundary() -> None:
    payload = _payload()
    payload["preserved_authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content differs"):
        review.validate_strategic_tournament_v4_review(payload)


def test_review_has_exact_requested_path_and_ascii_content() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v4-independent-review-2026-08-08.json"
    )
