from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import governance_baseline_prereg_v1_review as review


ALWAYS_FALSE = (
    "outcome_access_authorized",
    "policy_weights_approved",
    "instrument_selection_authorized",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
)


def _copy_reviewed_package(destination) -> None:
    review_relative = review.DEFAULT_PATH.relative_to(review.REPO_ROOT)
    paths = [review_relative, *(relative for relative, _ in review.REVIEWED_PACKAGE.values())]
    for relative in paths:
        source = review.REPO_ROOT / relative
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())


def test_exact_review_is_owner_consideration_only_with_zero_authority() -> None:
    result = review.load_and_validate()
    assert result == {
        "valid": True,
        "verdict": "owner_consideration_only",
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 2,
        "candidate_count": 7,
        "primary_worst_stress_loss": pytest.approx(-0.17),
        "managed_futures_weight": 0.0,
        **review.EXPECTED_AUTHORITY,
    }
    assert all(result[key] is False for key in ALWAYS_FALSE)


def test_review_binds_exactly_the_three_requested_files() -> None:
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    assert set(payload["reviewed_package"]) == {"preregistration", "validator", "tests"}
    for key, (relative, expected_sha256) in review.REVIEWED_PACKAGE.items():
        path = review.REPO_ROOT / relative
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected_sha256
        assert payload["reviewed_package"][key] == {"path": relative, "sha256": expected_sha256}


def test_review_records_all_sums_caps_primary_stresses_and_omitted_assets() -> None:
    review_payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    prereg_path = review.REPO_ROOT / review.REVIEWED_PACKAGE["preregistration"][0]
    prereg = json.loads(prereg_path.read_text(encoding="ascii"))
    verified = review_payload["verified_components"]
    assert verified["all_candidate_weight_sums_equal_one"] is True
    assert verified["all_candidate_weights_nonnegative_and_within_declared_caps"] is True
    assert verified["primary_stress_losses"] == review.EXPECTED_PRIMARY_LOSSES
    for weights in prereg["fixed_candidate_grid"].values():
        assert sum(weights.values()) == pytest.approx(1.0)
        assert all(0 <= value <= prereg["sleeves"][sleeve]["research_cap"] for sleeve, value in weights.items())
        assert "managed_futures" not in weights
        assert "reits" not in weights
        assert "credit" not in weights
        assert "crypto_private_assets_leverage_derivatives_and_shorts" not in weights
    assert prereg["sleeves"]["managed_futures"] == {
        "role": "prospective_paper_challenger",
        "research_cap": 0.0,
        "implementation_status": "paper_only_zero_weight",
    }


def test_owner_tax_cost_execution_and_rebalancing_checks_are_closed() -> None:
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    verified = payload["verified_components"]
    for key in (
        "owner_constraints_present_and_internally_consistent",
        "owner_objective_is_after_cost_after_tax_real_geometric_return",
        "hard_volatility_drawdown_issuer_leverage_short_and_reserve_constraints_declared",
        "after_product_cost_trading_cost_and_provisional_NL_tax_measurement_required",
        "tax_measurement_and_confirmed_tax_reserve_retention_required",
        "instrument_level_execution_measurement_required_before_admission",
        "quarterly_review_annual_rebalance_and_dual_drift_rule_declared",
        "cash_flows_prioritized_before_sales",
    ):
        assert verified[key] is True
    assert verified["ordinary_annual_turnover_ceiling"] == 0.25


@pytest.mark.parametrize("package_key", ["preregistration", "validator", "tests"])
def test_gate_rejects_drift_in_each_reviewed_file(tmp_path, package_key: str) -> None:
    _copy_reviewed_package(tmp_path)
    relative = review.REVIEWED_PACKAGE[package_key][0]
    target = tmp_path / relative
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(review.GovernanceBaselineReviewError, match=f"reviewed {package_key} bytes differ"):
        review.load_and_validate(repo_root=tmp_path)


@pytest.mark.parametrize("authority_key", ALWAYS_FALSE)
def test_review_semantics_reject_every_always_false_authority_expansion(authority_key: str) -> None:
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    attacked = copy.deepcopy(payload)
    attacked["preserved_authority"][authority_key] = True
    with pytest.raises(review.GovernanceBaselineReviewError, match="review authority differs"):
        review.validate_review_payload(attacked, verify_bound_files=False)


def test_review_semantics_reject_owner_consideration_becoming_approval() -> None:
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    attacked = copy.deepcopy(payload)
    attacked["verdict"]["owner_acceptance_granted"] = True
    with pytest.raises(review.GovernanceBaselineReviewError, match="review verdict differs"):
        review.validate_review_payload(attacked, verify_bound_files=False)
