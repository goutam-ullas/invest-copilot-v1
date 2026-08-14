import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
FUND_DOCS = REPO_ROOT / "docs" / "fund"


def _load(name: str) -> dict:
    return json.loads((FUND_DOCS / name).read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_rebaseline_bindings_and_authority_are_fail_closed() -> None:
    artifact = _load("master-plan-rebaseline-v2-2026-08-09.json")

    for binding in artifact["bindings"].values():
        path = REPO_ROOT / binding["path"]
        assert path.is_file()
        assert _sha256(path) == binding["sha256"]

    assert [entry["stage"] for entry in artifact["stage_ledger"]] == list(range(11))
    assert artifact["stage_ledger"][0]["state"] == "passed"
    assert artifact["stage_ledger"][1]["state"] == "passed"
    assert artifact["stage_ledger"][5]["state"] == (
        "exploratory_evidence_accepted_policy_gate_closed"
    )
    assert all(value is False for value in artifact["authority"].values())


def test_strategic_preflight_does_not_make_active_PIT_a_static_dependency() -> None:
    artifact = _load("strategic-policy-evidence-expansion-preflight-v1-2026-08-09.json")

    for binding in artifact["bindings"].values():
        path = REPO_ROOT / binding["path"]
        assert _sha256(path) == binding["sha256"]

    stress_package = next(
        package
        for package in artifact["work_packages"]
        if package["id"] == "SP3_structural_regime_and_named_stress_matrix"
    )
    assert stress_package["regime_timing_feature_required"] is False
    assert artifact["admission_standard"]["single_backtest_winner_sufficient"] is False
    assert artifact["authority"]["owner_option_generation"] is False
    assert all(value is False for value in artifact["authority"].values())


def test_foundation_closure_preserves_zero_weight_active_sleeves() -> None:
    artifact = _load("stage2-stage3-foundation-closure-plan-v1-2026-08-09.json")

    for binding in artifact["bindings"].values():
        path = REPO_ROOT / binding["path"]
        assert _sha256(path) == binding["sha256"]

    assert artifact["fail_closed_rules"]["regime_timing_weight_until_admission"] == 0
    assert artifact["fail_closed_rules"]["managed_futures_weight_until_admission"] == 0
    assert "deployable_regime_timing_model" in artifact[
        "not_required_for_static_policy_convergence"
    ]
    assert all(value is False for value in artifact["authority"].values())


def test_alfred_preflight_cannot_consume_the_accepted_bundle() -> None:
    artifact = _load("stage4-alfred-bundle-consumer-preflight-v1-2026-08-09.json")
    owner_acceptance = artifact["binding"]["terminal_owner_acceptance"]

    assert _sha256(REPO_ROOT / owner_acceptance["path"]) == owner_acceptance["sha256"]
    assert artifact["current_fact_pattern"]["output1_predecessor_provenance_completed"] is True
    assert artifact["current_fact_pattern"]["bundle_consumer_authority"] is False
    assert artifact["decision"]["owner_decision_needed_now"] is False
    assert artifact["decision"]["outputs2_through_4_reacquisition_now"] == "not_justified"
    assert all(value is False for value in artifact["authority"].values())
