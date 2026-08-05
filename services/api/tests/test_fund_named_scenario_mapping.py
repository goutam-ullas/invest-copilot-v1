from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.fund_policy.named_scenario_mapping import build_named_scenario_mapping


CONFIG_PATH = Path(__file__).resolve().parents[1] / "config/fund_scenarios/pilot_project_owner_personal_fund.json"


def _config():
    return json.loads(CONFIG_PATH.read_text())


def test_checked_in_contract_is_complete_but_empirical_mapping_fails_closed():
    result = build_named_scenario_mapping(
        calibrations_by_horizon={},
        mapping_contract=_config(),
    )

    assert len(result["scenario_candidates"]) == 8
    assert result["required_horizons_months"] == [3, 6, 12]
    assert result["candidate_constructed"] is False
    assert result["complete"] is False
    assert result["mapping_accepted"] is False
    assert result["controls"]["calibration_consumption_enabled"] is False
    assert "signed_calibration_acceptance_protocol_required" in result["remaining_blockers"]
    assert "historical_point_in_time_availability_manifests_required" in result["remaining_blockers"]


def test_any_calibration_is_rejected_before_signed_pit_protocol_exists():
    with pytest.raises(ValueError, match="calibration consumption is disabled"):
        build_named_scenario_mapping(
            calibrations_by_horizon={12: {"content_hash": "self_asserted"}},
            mapping_contract=_config(),
        )


@pytest.mark.parametrize(
    "mutate",
    [
        lambda config: config["scenarios"][0].update(minimum_distinct_episodes=5),
        lambda config: config["scenarios"][4]["criteria"][0].update(operator="positive"),
        lambda config: config["scenarios"][6]["criteria"][0].update(probability=0.7),
        lambda config: config["scenarios"][7].update(horizon_periods=1),
    ],
)
def test_exact_scenario_governance_cannot_be_weakened(mutate):
    config = copy.deepcopy(_config())
    mutate(config)
    with pytest.raises(ValueError, match="governed exact contract"):
        build_named_scenario_mapping(calibrations_by_horizon={}, mapping_contract=config)


def test_factor_contract_cannot_be_relabelled():
    config = copy.deepcopy(_config())
    config["factor_contract"]["growth"]["unit"] = "decimal_return"
    with pytest.raises(ValueError, match="factor contract"):
        build_named_scenario_mapping(calibrations_by_horizon={}, mapping_contract=config)
