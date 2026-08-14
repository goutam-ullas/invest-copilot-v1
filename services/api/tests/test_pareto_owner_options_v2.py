from __future__ import annotations

import copy
import hashlib
import json
import shutil

import pytest

from app.fund_policy import pareto_owner_options_v1 as v1
from app.fund_policy import pareto_owner_options_v2 as policy


def _metrics(*, volatility=(0.07, 0.08), **scores):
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
        metric: {"lower": defaults[metric][0], "upper": defaults[metric][1]}
        for metric in policy.METRIC_ORDER
    }


def _seal(candidate):
    candidate["metric_lineage_sha256"] = policy.seal_metric_lineage(
        candidate_id=candidate["candidate_id"],
        candidate_kind=candidate["candidate_kind"],
        anchor_id=candidate["anchor_id"],
        metrics=candidate["metrics"],
    )
    return candidate


def _ledger(*, all_ineligible=False):
    candidates = []
    for identity in policy.CANDIDATE_LEDGER:
        candidate = {
            **identity,
            "metric_lineage_sha256": "",
            "feasibility_disposition": "infeasible" if all_ineligible else "feasible",
            "joint_admission_disposition": (
                "not_admitted"
                if identity["candidate_kind"] == "trend_active" and all_ineligible
                else "admitted"
                if identity["candidate_kind"] == "trend_active"
                else "not_applicable"
            ),
            "metrics": _metrics(),
        }
        candidates.append(_seal(candidate))
    return candidates


def _by_id(candidates, candidate_id):
    return next(item for item in candidates if item["candidate_id"] == candidate_id)


def _set_metrics(candidate, **values):
    candidate["metrics"] = _metrics(**values)
    _seal(candidate)


def test_preregistration_freezes_foundation_ledger_rules_and_authority():
    path = policy.REPO_ROOT / "docs/fund/stage4-pareto-owner-options-prereg-v2-2026-08-08.json"
    prereg = json.loads(path.read_text(encoding="ascii"))

    assert prereg["owner_profile_id"] == policy.OWNER_PROFILE_ID
    assert prereg["bindings"] == policy.BINDINGS
    assert prereg["candidate_universe"]["candidate_count"] == 15
    assert prereg["candidate_universe"]["ordered_ledger"] == list(policy.CANDIDATE_LEDGER)
    assert tuple(prereg["metric_order"]) == policy.METRIC_ORDER == v1.METRIC_ORDER
    assert {
        metric: (
            rule["direction"],
            rule["uncertainty_bound_used"],
            rule["comparison_tolerance"],
            rule["strict_improvement_tolerance"],
        )
        for metric, rule in prereg["metrics"].items()
    } == policy.METRIC_RULES == v1.METRIC_RULES
    assert tuple(prereg["owner_option_selection"]["role_order"]) == policy.ROLE_ORDER
    assert prereg["authority"] == policy.AUTHORITY == v1.AUTHORITY
    assert all(value is False for value in policy.AUTHORITY.values())


def test_exact_bound_files_are_required(tmp_path):
    for binding in policy.BINDINGS.values():
        source = policy.REPO_ROOT / binding["path"]
        target = tmp_path / binding["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    policy.validate_bound_foundation(repo_root=tmp_path)

    changed = tmp_path / policy.BINDINGS["rejected_v3_review"]["path"]
    changed.write_bytes(changed.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="rejected_v3_review binding differs"):
        policy.validate_bound_foundation(repo_root=tmp_path)


def test_binding_hashes_and_rejected_review_identity_are_exact():
    for binding in policy.BINDINGS.values():
        actual_hash = hashlib.sha256(
            (policy.REPO_ROOT / binding["path"]).read_bytes()
        ).hexdigest()
        assert actual_hash == binding["sha256"]
    review = json.loads(
        (policy.REPO_ROOT / policy.BINDINGS["rejected_v3_review"]["path"]).read_text(
            encoding="ascii"
        )
    )
    assert review["status"] == "independent_review_complete_v3_rejected_pending_remediation"
    assert any(
        finding["finding_id"]
        == "P1_Pareto_construction_has_no_frozen_candidate_universe_or_foundation_identity"
        for finding in review["findings"]["P1"]
    )


def test_complete_ledger_preserved_while_ineligible_candidates_are_excluded():
    candidates = _ledger(all_ineligible=True)
    eligible_ids = (
        "F1_defensive_25_equity",
        "robust_optimizer__F2_balanced_45_equity",
        "trend_active__F3_growth_65_equity",
    )
    for candidate_id in eligible_ids:
        candidate = _by_id(candidates, candidate_id)
        candidate["feasibility_disposition"] = "feasible"
        if candidate["candidate_kind"] == "trend_active":
            candidate["joint_admission_disposition"] = "admitted"

    result = policy.build_pareto_owner_options(reversed(candidates))

    assert result["owner_profile_id"] == policy.OWNER_PROFILE_ID
    assert result["foundation_bindings"] == policy.BINDINGS
    assert len(result["candidate_ledger"]) == 15
    assert [row["candidate_id"] for row in result["candidate_ledger"]] == [
        row["candidate_id"] for row in policy.CANDIDATE_LEDGER
    ]
    assert result["eligible_candidate_count"] == 3
    assert set(result["excluded_candidate_ids"]) == {
        row["candidate_id"] for row in policy.CANDIDATE_LEDGER
    } - set(eligible_ids)
    assert all(
        row["pareto_eligible"] == (row["candidate_id"] in eligible_ids)
        for row in result["candidate_ledger"]
    )


def test_conservative_interval_dominance_and_roles_are_preserved_exactly():
    candidates = _ledger(all_ineligible=True)
    low = _by_id(candidates, "F1_defensive_25_equity")
    target = _by_id(candidates, "robust_optimizer__F2_balanced_45_equity")
    dominated = _by_id(candidates, "F3_growth_65_equity")
    high = _by_id(candidates, "trend_active__F4_aggressive_80_equity")
    for candidate in (low, target, dominated, high):
        candidate["feasibility_disposition"] = "feasible"
        if candidate["candidate_kind"] == "trend_active":
            candidate["joint_admission_disposition"] = "admitted"

    _set_metrics(low, volatility=(0.04, 0.06), model_uncertainty=(0.005, 0.01))
    _set_metrics(
        target,
        volatility=(0.07, 0.08),
        maximum_drawdown=(0.08, 0.12),
    )
    _set_metrics(dominated, volatility=(0.07, 0.0801))
    _set_metrics(
        high,
        volatility=(0.10, 0.100002),
        turnover=(0.05, 0.10),
    )

    result = policy.build_pareto_owner_options(candidates)

    assert result["dominated_candidate_ids"] == ["F3_growth_65_equity"]
    assert [(option["role"], option["candidate_id"]) for option in result["options"]] == [
        ("lowest_risk", "F1_defensive_25_equity"),
        ("closest_current_target", "robust_optimizer__F2_balanced_45_equity"),
        ("highest_supported_risk", "trend_active__F4_aggressive_80_equity"),
    ]
    assert result["options"][-1]["mandate_eligibility"] == policy.AMENDMENT_REQUIRED


def test_comparison_tolerance_without_strict_gain_does_not_dominate():
    candidates = _ledger(all_ineligible=True)
    left = _by_id(candidates, "F1_defensive_25_equity")
    right = _by_id(candidates, "F2_balanced_45_equity")
    for candidate in (left, right):
        candidate["feasibility_disposition"] = "feasible"
    _set_metrics(left, volatility=(0.06, 0.08))
    _set_metrics(
        right,
        volatility=(0.06, 0.0800005),
        after_cost_after_tax_real_return_range=(0.0200005, 0.04),
    )

    result = policy.build_pareto_owner_options(candidates)
    assert result["pareto_candidate_count"] == 2
    assert result["dominated_candidate_ids"] == []


def test_exact_ceiling_tolerance_and_fewer_than_three_behavior_are_preserved():
    candidates = _ledger(all_ineligible=True)
    only = _by_id(candidates, "F1_defensive_25_equity")
    only["feasibility_disposition"] = "feasible"
    _set_metrics(only, volatility=(0.09, 0.100001))

    one = policy.build_pareto_owner_options(candidates)
    assert [(option["role"], option["candidate_id"]) for option in one["options"]] == [
        ("lowest_risk", "F1_defensive_25_equity")
    ]
    assert one["options"][0]["mandate_eligibility"] == policy.WITHIN_CEILING

    none = policy.build_pareto_owner_options(_ledger(all_ineligible=True))
    assert none["options"] == []
    assert none["pareto_candidate_count"] == 0
    assert len(none["candidate_ledger"]) == 15


@pytest.mark.parametrize("case", ["missing", "extra", "duplicate", "renamed"])
def test_missing_extra_duplicate_or_renamed_candidate_rejects_entire_build(case):
    candidates = _ledger()
    if case == "missing":
        candidates.pop()
    elif case == "extra":
        candidates.append(copy.deepcopy(candidates[-1]))
        candidates[-1]["candidate_id"] = "extra_candidate"
    elif case == "duplicate":
        candidates[-1] = copy.deepcopy(candidates[0])
    else:
        candidates[0]["candidate_id"] = "renamed_anchor"

    with pytest.raises(ValueError):
        policy.build_pareto_owner_options(candidates)


@pytest.mark.parametrize("field", ["candidate_kind", "anchor_id"])
def test_kind_or_anchor_substitution_rejects_entire_build(field):
    candidates = _ledger()
    candidates[0][field] = candidates[1][field] if field == "anchor_id" else "robust_optimizer"
    with pytest.raises(ValueError, match=field):
        policy.build_pareto_owner_options(candidates)


def test_metric_tampering_without_matching_lineage_seal_rejects_entire_build():
    candidates = _ledger()
    candidates[0]["metrics"]["cost"]["upper"] += 0.001
    with pytest.raises(ValueError, match="metric lineage seal differs"):
        policy.build_pareto_owner_options(candidates)


@pytest.mark.parametrize(
    ("candidate_id", "field", "value"),
    [
        ("F1_defensive_25_equity", "feasibility_disposition", "unknown"),
        ("F1_defensive_25_equity", "joint_admission_disposition", "admitted"),
        (
            "robust_optimizer__F1_defensive_25_equity",
            "joint_admission_disposition",
            "not_admitted",
        ),
        ("trend_active__F1_defensive_25_equity", "joint_admission_disposition", "not_applicable"),
    ],
)
def test_invalid_or_kind_substituted_dispositions_fail_closed(candidate_id, field, value):
    candidates = _ledger()
    _by_id(candidates, candidate_id)[field] = value
    with pytest.raises(ValueError, match="disposition"):
        policy.build_pareto_owner_options(candidates)


def test_owner_identity_and_descriptive_only_authority_are_preserved():
    candidates = _ledger()
    with pytest.raises(ValueError, match="owner_profile_id"):
        policy.build_pareto_owner_options(candidates, owner_profile_id="substituted_owner")

    result = policy.build_pareto_owner_options(candidates)
    assert result["owner_profile_id"] == policy.OWNER_PROFILE_ID
    assert result["output_authority"] == policy.AUTHORITY
    assert all(value is False for value in result["output_authority"].values())
    assert "recommendation" not in result
    assert "allocation" not in result
    assert "trade" not in result
