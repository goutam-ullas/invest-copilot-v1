from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy import strategic_foundation_disposition as disposition
from app.fund_policy.strategic_foundation_disposition_review import (
    CANONICAL_REVIEW_SHA256,
    EXPECTED_BINDINGS,
    REVIEW_PATH,
    StrategicFoundationDispositionReviewError,
    load_and_validate_strategic_foundation_disposition_review,
    validate_strategic_foundation_disposition_review,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _disposition() -> dict:
    return json.loads(disposition.DEFAULT_PATH.read_text(encoding="ascii"))


def _review() -> dict:
    return json.loads((REPO_ROOT / REVIEW_PATH).read_text(encoding="ascii"))


def test_exact_review_rejects_package_and_preserves_zero_authority():
    result = load_and_validate_strategic_foundation_disposition_review(
        repo_root=REPO_ROOT
    )
    assert result == {
        "valid": True,
        "verdict": "rejected",
        "P0_findings": 0,
        "P1_findings": 6,
        "baseline_preregistration_development_authorized": False,
        "power_or_capacity_authorized": False,
        "empirical_authority": False,
        "weights_or_deployment_authorized": False,
        "trades_authorized": False,
    }
    assert hashlib.sha256((REPO_ROOT / REVIEW_PATH).read_bytes()).hexdigest() == CANONICAL_REVIEW_SHA256
    for relative, digest, _role in EXPECTED_BINDINGS.values():
        assert hashlib.sha256((REPO_ROOT / relative).read_bytes()).hexdigest() == digest


@pytest.mark.parametrize(
    "mutation",
    [
        lambda payload: payload["verdict"].update(
            baseline_preregistration_development_authorized=True
        ),
        lambda payload: payload["verdict"].update(baseline_weights_authorized=True),
        lambda payload: payload["verdict"].update(
            allocation_or_capital_deployment_authorized=True
        ),
        lambda payload: payload["verdict"].update(orders_or_trades_authorized=True),
        lambda payload: payload["confirmed_predecessor_semantics"]["v11"].update(
            replacement_for_v10=True
        ),
        lambda payload: payload["findings"].pop(
            "F05_zero_authority_is_not_closed_as_an_exact_schema"
        ),
    ],
)
def test_review_semantic_rebinding_is_rejected(mutation):
    payload = copy.deepcopy(_review())
    mutation(payload)
    with pytest.raises(StrategicFoundationDispositionReviewError):
        validate_strategic_foundation_disposition_review(
            payload, repo_root=REPO_ROOT
        )


@pytest.mark.parametrize(
    "mutation",
    [
        lambda payload: payload.update(status="baseline_weights_approved"),
        lambda payload: payload["accepted_foundations"][
            "five_fold_synthetic_executor"
        ].update(status="capital_policy_executor"),
        lambda payload: payload["next_program"].update(
            method="backtest_selected_empirical_winner"
        ),
        lambda payload: payload["next_program"].update(
            required_components=[f"replacement_{index}" for index in range(9)]
        ),
        lambda payload: payload["next_program"].update(forbidden_claims=[]),
        lambda payload: payload["authority"].pop("baseline_weights_authorized"),
        lambda payload: payload["next_program"].update(
            approved_weights={"equity": 1.0}
        ),
    ],
)
def test_reviewed_validator_accepts_material_governance_rebinding(mutation):
    payload = copy.deepcopy(_disposition())
    mutation(payload)
    assert disposition.validate(payload, repo_root=REPO_ROOT)["valid"] is True


def test_reviewed_validator_accepts_fabricated_predecessor_chain(tmp_path):
    payload = _disposition()
    accepted = {
        "v10.json": {
            "verdict": {
                "v10_exact_package_accepted_as_synthetic_executor_foundation": True
            }
        },
        "v11.json": {
            "verdict": {
                "v11_exact_package_accepted_as_lower_data_synthetic_research_executor": True
            }
        },
    }
    for name, body in accepted.items():
        (tmp_path / name).write_text(json.dumps(body), encoding="ascii")
    payload["accepted_foundations"]["five_fold_synthetic_executor"]["review"] = "v10.json"
    payload["accepted_foundations"]["N148_three_fold_synthetic_executor"]["review"] = "v11.json"

    rejected_paths = []
    for version in range(1, 4):
        name = f"power-v{version}.json"
        (tmp_path / name).write_text(
            json.dumps(
                {"verdict": {"capacity_pilot_execution_authorized": False}}
            ),
            encoding="ascii",
        )
        rejected_paths.append(name)
    payload["rejected_power_chain"] = rejected_paths

    assert disposition.validate(payload, repo_root=tmp_path)["valid"] is True


def test_review_records_exact_required_baseline_and_forbidden_claim_weaknesses():
    payload = _disposition()
    assert payload["next_program"]["required_components"] == [
        "fixed_candidate_weight_grid_declared_before_portfolio_outcomes",
        "owner_risk_loss_and_liquidity_constraints",
        "asset_class_and_instrument_caps",
        "tax_and_execution_measurement",
        "named_stress_survival_gates",
        "turnover_and_rebalancing_policy",
        "forward_monitoring_and_review_calendar",
        "independent_review",
        "owner_acceptance",
    ]
    assert payload["next_program"]["forbidden_claims"] == [
        "statistically_optimal_allocation",
        "backtest_selected_winner",
        "expected_outperformance",
        "regime_timing_edge",
        "equivalence_to_an_institutional_multi_strategy_fund",
    ]
    findings = _review()["findings"]
    assert findings[
        "F04_governance_baseline_definition_is_semantically_rebindable"
    ]["severity"] == "P1"
    assert findings["F05_zero_authority_is_not_closed_as_an_exact_schema"]["severity"] == "P1"
