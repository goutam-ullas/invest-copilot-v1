import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
ARTIFACT_PATH = REPO_ROOT / "docs" / "fund" / "master-plan-rebaseline-v3-2026-08-09.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _artifact() -> dict:
    return json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))


def test_every_v3_binding_matches_exact_bytes() -> None:
    artifact = _artifact()

    for binding in artifact["bindings"].values():
        path = REPO_ROOT / binding["path"]
        assert path.is_file()
        assert _sha256(path) == binding["sha256"]


def test_static_critical_path_is_independent_of_optional_ALFRED_lane() -> None:
    artifact = _artifact()
    invariants = artifact["dependency_invariants"]

    assert all(value is False for value in invariants.values())
    assert not any("ALFRED" in step for step in artifact["critical_path_order"])
    assert artifact["optional_active_lane_order"][0].startswith(
        "construct_exact_value_blind_ALFRED"
    )
    assert artifact["optional_active_lane_order"][-1] == (
        "retain_zero_active_timing_weight_until_strategy_admission_and_forward_evidence"
    )


def test_SP4_is_design_only_and_has_no_silent_outcome_authority() -> None:
    artifact = _artifact()
    SP4 = next(
        package
        for package in artifact["work_package_authority_classification"]
        if package["id"] == "SP4_optimizer_failure_and_model_uncertainty"
    )

    assert SP4["classification"] == "design_only"
    assert SP4["economic_return_values_may_be_read"] is False
    assert SP4["output"].endswith("protocol_only")
    assert SP4["policy_grade_claims_from_prior_exploratory_result"] is False
    assert artifact["authority"]["empirical_SP2_through_SP5_execution"] is False


def test_current_volatility_mandate_requires_separate_above_ceiling_amendment() -> None:
    mandate = _artifact()["mandate_semantics"]

    assert mandate["target_annualized_volatility"] == 0.08
    assert mandate["hard_annualized_volatility_ceiling"] == 0.10
    assert mandate["above_ceiling_challenger_may_be_selected_under_current_mandate"] is False
    assert mandate[
        "separate_mandate_amendment_required_before_above_ceiling_policy_adoption"
    ] is True


def test_v3_opens_no_downstream_authority() -> None:
    assert all(value is False for value in _artifact()["authority"].values())
