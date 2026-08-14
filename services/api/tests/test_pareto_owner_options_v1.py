from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import pareto_owner_options_v1 as policy


def _candidate(candidate_id: str, *, volatility: tuple[float, float], **scores):
    defaults = {
        "after_cost_after_tax_real_return_range": (0.02, 0.04),
        "maximum_drawdown": (0.10, 0.15),
        "expected_shortfall": (0.03, 0.05),
        "recovery_time": (6.0, 12.0),
        "failure_probability": (0.01, 0.03),
        "tax": (0.002, 0.004),
        "cost": (0.001, 0.003),
        "turnover": (0.10, 0.20),
        "model_uncertainty": (0.01, 0.02),
    }
    defaults.update(scores)
    defaults["volatility"] = volatility
    return {
        "candidate_id": candidate_id,
        "metrics": {
            metric: {"lower": defaults[metric][0], "upper": defaults[metric][1]}
            for metric in policy.METRIC_ORDER
        },
    }


def test_preregistration_freezes_the_builder_constants_and_all_authority_false():
    path = policy.__file__.replace(
        "services/api/app/fund_policy/pareto_owner_options_v1.py",
        "docs/fund/stage4-pareto-owner-options-prereg-v1-2026-08-08.json",
    )
    prereg = json.loads(open(path, encoding="ascii").read())
    assert tuple(prereg["metric_order"]) == policy.METRIC_ORDER
    assert {
        metric: (
            rule["direction"],
            rule["uncertainty_bound_used"],
            rule["comparison_tolerance"],
            rule["strict_improvement_tolerance"],
        )
        for metric, rule in prereg["metrics"].items()
    } == policy.METRIC_RULES
    assert prereg["authority"] == policy.AUTHORITY
    assert all(value is False for value in policy.AUTHORITY.values())


def test_conservative_bounds_and_material_strict_improvement_define_dominance():
    dominated = _candidate("dominated", volatility=(0.06, 0.081))
    dominant = _candidate(
        "dominant",
        volatility=(0.06, 0.0809),
        after_cost_after_tax_real_return_range=(0.0201, 0.10),
    )
    result = policy.build_pareto_owner_options([dominated, dominant])
    assert result["pareto_candidate_count"] == 1
    assert result["dominated_candidate_ids"] == ["dominated"]
    assert result["options"][0]["candidate_id"] == "dominant"
    assert result["options"][0]["conservative_metric_values"][
        "after_cost_after_tax_real_return_range"
    ] == 0.0201
    assert result["options"][0]["conservative_metric_values"]["volatility"] == 0.0809


def test_comparison_tolerance_without_material_strict_gain_does_not_dominate():
    left = _candidate("left", volatility=(0.06, 0.08))
    right = _candidate(
        "right",
        volatility=(0.06, 0.0800005),
        after_cost_after_tax_real_return_range=(0.0200005, 0.04),
    )
    result = policy.build_pareto_owner_options([left, right])
    assert result["pareto_candidate_count"] == 2
    assert result["dominated_candidate_ids"] == []


def test_option_roles_order_ties_ceiling_label_and_no_forced_growth():
    low = _candidate("low", volatility=(0.04, 0.06))
    target_b = _candidate(
        "target_b", volatility=(0.07, 0.08), maximum_drawdown=(0.08, 0.12)
    )
    target_a = _candidate(
        "target_a", volatility=(0.07, 0.08), expected_shortfall=(0.02, 0.04)
    )
    high = _candidate(
        "high_not_growth", volatility=(0.10, 0.100002), turnover=(0.05, 0.10)
    )
    result = policy.build_pareto_owner_options([target_b, high, low, target_a])
    assert [(option["role"], option["candidate_id"]) for option in result["options"]] == [
        ("lowest_risk", "low"),
        ("closest_current_target", "target_a"),
        ("highest_supported_risk", "high_not_growth"),
    ]
    assert [option["option_order"] for option in result["options"]] == [1, 2, 3]
    assert result["options"][-1]["mandate_eligibility"] == policy.AMENDMENT_REQUIRED


def test_exact_ceiling_plus_tolerance_is_within_current_mandate():
    result = policy.build_pareto_owner_options(
        [_candidate("boundary", volatility=(0.09, 0.100001))]
    )
    assert len(result["options"]) == 1
    assert result["options"][0]["mandate_eligibility"] == policy.WITHIN_CEILING


def test_fewer_than_three_returns_distinct_options_without_padding():
    one = policy.build_pareto_owner_options(
        [_candidate("only", volatility=(0.07, 0.08))]
    )
    assert [(option["role"], option["candidate_id"]) for option in one["options"]] == [
        ("lowest_risk", "only")
    ]
    assert policy.build_pareto_owner_options([])["options"] == []


def test_input_order_does_not_change_output_and_authority_remains_descriptive_only():
    candidates = [
        _candidate("z", volatility=(0.04, 0.06)),
        _candidate("a", volatility=(0.07, 0.08), maximum_drawdown=(0.08, 0.12)),
        _candidate("m", volatility=(0.10, 0.12), turnover=(0.05, 0.10)),
    ]
    forward = policy.build_pareto_owner_options(candidates)
    reverse = policy.build_pareto_owner_options(reversed(candidates))
    assert forward == reverse
    assert forward["output_authority"] == policy.AUTHORITY
    assert all(value is False for value in forward["output_authority"].values())
    assert "recommendation" not in forward and "allocation" not in forward


@pytest.mark.parametrize(
    "mutation",
    [
        lambda candidate: candidate["metrics"].pop("tax"),
        lambda candidate: candidate["metrics"]["tax"].update(upper=float("nan")),
        lambda candidate: candidate["metrics"]["tax"].update(lower=0.2, upper=0.1),
        lambda candidate: candidate["metrics"]["tax"].update(lower=True),
        lambda candidate: candidate.update(extra="not_allowed"),
    ],
)
def test_invalid_or_missing_metrics_fail_closed(mutation):
    candidate = _candidate("candidate", volatility=(0.07, 0.08))
    mutation(candidate)
    with pytest.raises(ValueError):
        policy.build_pareto_owner_options([candidate])


def test_duplicate_candidate_ids_fail_closed():
    candidate = _candidate("same", volatility=(0.07, 0.08))
    with pytest.raises(ValueError, match="candidate_id"):
        policy.build_pareto_owner_options([candidate, copy.deepcopy(candidate)])
