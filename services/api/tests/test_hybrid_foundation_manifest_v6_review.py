from __future__ import annotations

import copy
import hashlib
import inspect
import json
import os
from pathlib import Path
import shutil

import pytest

from app.fund_policy import active_evidence_consumption_v2 as evidence
from app.fund_policy import active_joint_inference_v3 as joint
from app.fund_policy import hybrid_foundation_manifest_v6 as manifest
from app.fund_policy import hybrid_foundation_manifest_v6_review as review
from app.fund_policy import pareto_owner_options_v3 as pareto


def _payload():
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def test_exact_review_accepts_only_owner_consideration_and_preserves_authority():
    assert review.load_and_validate() == {
        "valid": True,
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 3,
        "v5_transitive_runtime_P1_closed": True,
        "both_v4_trust_boundary_P1_findings_closed": True,
        "exact_foundation_accepted_for_owner_consideration": True,
        **review.PRESERVED_AUTHORITY,
    }
    payload = _payload()
    assert all(value is False for value in payload["preserved_authority"].values())
    assert payload["verdict"]["owner_acceptance_granted"] is False
    assert payload["verdict"]["orders_or_trades_authorized"] is False


def test_review_rechecks_manifest_validator_tests_and_all_31_packages():
    payload = _payload()
    assert len(payload["reviewed_foundation"]) == 3
    assert len(payload["bound_packages"]) == 31
    for binding in (
        *payload["reviewed_foundation"].values(),
        *payload["bound_packages"].values(),
    ):
        raw = (review.REPO_ROOT / binding["path"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == binding["sha256"]


def test_v5_p1_is_closed_by_direct_lineage_and_joint_v2_bindings():
    packages = _payload()["bound_packages"]
    assert {
        key: packages[key] for key in review.REQUIRED_TRANSITIVE_BINDINGS
    } == review.REQUIRED_TRANSITIVE_BINDINGS
    assert packages["legacy_lineage_runtime"]["path"].endswith(
        "active_return_lineage_v1.py"
    )
    assert packages["legacy_joint_v2_runtime"]["path"].endswith(
        "active_joint_inference_v2.py"
    )


def test_lineage_byte_mutation_invalidates_v6_before_trusted_use(tmp_path):
    payload = json.loads(manifest.DEFAULT_PATH.read_text(encoding="ascii"))
    for binding in payload["packages"].values():
        source = manifest.REPO_ROOT / binding["path"]
        target = tmp_path / binding["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    lineage = tmp_path / payload["packages"]["legacy_lineage_runtime"]["path"]
    lineage.write_bytes(lineage.read_bytes() + b"\n# adversarial mutation\n")
    with pytest.raises(ValueError, match="v6 bound package differs"):
        manifest.validate_raw(manifest.DEFAULT_PATH.read_bytes(), repo_root=tmp_path)


def test_indirect_joint_kernel_is_exact_and_checked_before_statistics():
    for binding in review.INDIRECT_KERNEL_BINDINGS.values():
        raw = (review.REPO_ROOT / binding["path"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == binding["sha256"]
    source = inspect.getsource(joint.legacy_joint._assert_kernel)
    assert "implementation.read_bytes()" in source
    assert "kernel.DEFAULT_PATH.read_bytes()" in source
    assert inspect.getsourcelines(joint.legacy_joint.execute_sealed_family)[1] > 0
    execute_source = inspect.getsource(joint.legacy_joint.execute_sealed_family)
    assert execute_source.index("_assert_kernel()") < execute_source.index("kernel.execute_synthetic")


def test_both_v4_trust_boundary_p1s_remain_fail_closed(monkeypatch):
    assert tuple(inspect.signature(evidence.consume_real_evidence).parameters) == ()
    assert tuple(inspect.signature(joint.execute_real_joint_inference).parameters) == ()
    with pytest.raises(evidence.ActiveEvidenceConsumptionV2Error):
        evidence.consume_real_evidence()
    with pytest.raises(joint.ActiveJointInferenceV3Error):
        joint.execute_real_joint_inference()

    monkeypatch.setattr(pareto, "REAL_OWNER_OPTION_BUILD_ENABLED", True)
    monkeypatch.setattr(
        pareto,
        "REAL_EVIDENCE_BINDINGS",
        {
            name: {key: "caller-controlled" for key in binding}
            for name, binding in pareto.REAL_EVIDENCE_BINDINGS.items()
        },
    )
    with pytest.raises(RuntimeError, match="not implemented or callable"):
        pareto.build_owner_options_from_reviewed_evidence()


def test_caller_arrays_metrics_paths_reviews_and_manifests_are_not_arguments():
    assert set(inspect.signature(evidence.consume_real_evidence).parameters) == set()
    assert set(inspect.signature(joint.execute_real_joint_inference).parameters) == set()
    assert set(inspect.signature(pareto.build_owner_options_from_reviewed_evidence).parameters) == {
        "owner_profile_id",
        "repo_root",
    }
    with pytest.raises(TypeError):
        pareto.build_owner_options_from_reviewed_evidence(metrics=[])
    with pytest.raises(TypeError):
        evidence.consume_real_evidence(review={"P0": [], "P1": []})
    with pytest.raises(TypeError):
        joint.execute_real_joint_inference(path="caller.json")


def test_v6_authority_scan_is_recursive_for_current_vocabulary():
    assert manifest._true_grant_keys({"deep": [{"capital_authority": True}]}) == {
        "capital_authority"
    }
    assert manifest._true_grant_keys({"deep": {"deployment_permitted": True}}) == {
        "deployment_permitted"
    }
    assert manifest._true_grant_keys({"approval_required": True}) == set()
    assert tuple(review.iter_true_grants({"deep": [{"trades_authorized": True}]})) == (
        "deep.0.trades_authorized",
    )


def test_p2_authority_vocabulary_limit_is_recorded_not_hidden():
    assert manifest._true_grant_keys({"trading_allowed": True}) == set()
    assert manifest._true_grant_keys({"owner_consideration_authorized": "yes"}) == set()
    assert manifest._true_grant_keys({"allocation_authorized": 1}) == set()
    assert tuple(review.iter_true_grants({"trading_allowed": True})) == (
        "trading_allowed",
    )
    assert _payload()["accepted_components"][
        "deny_by_default_authority_vocabulary_complete"
    ] is False


def test_bound_runtime_has_no_broker_or_order_submission_imports():
    runtime_keys = {
        "owner_direction_validator",
        "static_frontier_validator",
        "active_v2_executor",
        "optimizer_v2_executor",
        "legacy_lineage_runtime",
        "evidence_v2_gate",
        "legacy_joint_v2_runtime",
        "joint_v3_executor",
        "pareto_v3_builder",
        "dormant_gates_validator",
    }
    packages = _payload()["bound_packages"]
    for key in runtime_keys:
        source = (review.REPO_ROOT / packages[key]["path"]).read_text(encoding="ascii")
        assert "app.integrations" not in source
        assert "ibkr" not in source.lower()
        assert "place_order" not in source
        assert "submit_order" not in source


def test_dormant_gates_remain_zero_weight_and_name_only():
    binding = _payload()["bound_packages"]["dormant_gates_artifact"]
    gates = json.loads(
        (review.REPO_ROOT / binding["path"]).read_text(encoding="ascii")
    )["gates"]
    assert len(gates) == 3
    assert all(gate["maximum_pre_gate_capital_weight"] == 0.0 for gate in gates.values())
    assert all(
        all(isinstance(item, str) for item in gate["required_evidence"])
        for gate in gates.values()
    )
    assert all("required_evidence_bindings" not in gate for gate in gates.values())


@pytest.mark.parametrize(
    "mutation",
    [
        lambda payload: payload["preserved_authority"].update(
            owner_consideration_authorized=True
        ),
        lambda payload: payload["preserved_authority"].update(
            real_outcome_access_authorized=True
        ),
        lambda payload: payload["preserved_authority"].update(
            capital_deployment_authorized=True
        ),
        lambda payload: payload["preserved_authority"].update(trades_authorized=True),
        lambda payload: payload["verdict"].update(owner_acceptance_granted=True),
        lambda payload: payload["verdict"].update(
            real_outcome_or_prior_access_granted=True
        ),
        lambda payload: payload["verdict"].update(
            policy_or_operational_authority_granted=True
        ),
        lambda payload: payload["verdict"].update(P1_findings=1),
        lambda payload: payload["accepted_components"].update(
            deny_by_default_authority_vocabulary_complete=True
        ),
    ],
)
def test_review_semantics_reject_authority_or_finding_overstatement(mutation):
    payload = copy.deepcopy(_payload())
    mutation(payload)
    with pytest.raises(review.HybridFoundationV6ReviewError):
        review.validate_review_semantics(payload)


def test_review_reader_rejects_duplicate_nonfinite_symlink_and_special_file(tmp_path):
    with pytest.raises(review.HybridFoundationV6ReviewError, match="duplicate"):
        review._strict_json(b'{"a":1,"a":2}')
    with pytest.raises(review.HybridFoundationV6ReviewError, match="non-finite"):
        review._strict_json(b'{"a":NaN}')

    target = tmp_path / "target.json"
    target.write_text("{}", encoding="ascii")
    (tmp_path / "link.json").symlink_to(target)
    with pytest.raises(OSError):
        review._read_beneath(tmp_path, "link.json")

    fifo = tmp_path / "input.fifo"
    os.mkfifo(fifo)
    with pytest.raises(review.HybridFoundationV6ReviewError, match="regular file"):
        review._read_beneath(tmp_path, "input.fifo")


def test_review_artifact_and_test_file_are_ascii():
    for path in (review.DEFAULT_PATH, Path(__file__)):
        path.read_bytes().decode("ascii")
