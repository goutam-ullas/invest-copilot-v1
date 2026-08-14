from __future__ import annotations

import copy
import hashlib
import json
import os

import pytest

from app.fund_policy import active_evidence_consumption_v2 as evidence
from app.fund_policy import active_joint_inference_v3 as joint
from app.fund_policy import hybrid_foundation_manifest_v5 as manifest
from app.fund_policy import hybrid_foundation_manifest_v5_review as review
from app.fund_policy import pareto_owner_options_v3 as pareto


def _payload():
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def test_exact_review_rejects_v5_and_preserves_all_real_and_capital_authority():
    assert review.load_and_validate() == {
        "valid": True,
        "P0_findings": 0,
        "P1_findings": 1,
        "P2_findings": 3,
        "both_v4_trust_boundary_P1_findings_closed": True,
        **review.PRESERVED_AUTHORITY,
    }
    payload = _payload()
    assert all(value is False for value in payload["preserved_authority"].values())
    assert payload["verdict"]["exact_foundation_accepted_for_owner_consideration"] is False


def test_review_rechecks_manifest_validator_tests_and_all_25_packages():
    payload = _payload()
    assert len(payload["reviewed_foundation"]) == 3
    assert len(payload["bound_packages"]) == 25
    for binding in (
        *payload["reviewed_foundation"].values(),
        *payload["bound_packages"].values(),
    ):
        raw = (review.REPO_ROOT / binding["path"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == binding["sha256"]


def test_both_v4_trust_boundary_p1_findings_are_closed_for_real_authority(
    monkeypatch,
):
    with pytest.raises(evidence.ActiveEvidenceConsumptionV2Error):
        evidence.consume_real_evidence()
    with pytest.raises(joint.ActiveJointInferenceV3Error):
        joint.execute_real_joint_inference()

    monkeypatch.setattr(pareto, "REAL_OWNER_OPTION_BUILD_ENABLED", True)
    monkeypatch.setattr(
        pareto,
        "REAL_EVIDENCE_BINDINGS",
        {
            name: {key: "caller-value" for key in binding}
            for name, binding in pareto.REAL_EVIDENCE_BINDINGS.items()
        },
    )
    with pytest.raises(RuntimeError, match="not implemented or callable"):
        pareto.build_owner_options_from_reviewed_evidence()


def test_unbound_lineage_implementation_is_on_executable_synthetic_path():
    payload = _payload()
    bound_paths = {binding["path"] for binding in payload["bound_packages"].values()}
    lineage_path = "services/api/app/fund_policy/active_return_lineage_v1.py"
    assert lineage_path not in bound_paths

    evidence_source = (
        review.REPO_ROOT / "services/api/app/fund_policy/active_evidence_consumption_v2.py"
    ).read_text(encoding="ascii")
    joint_source = (
        review.REPO_ROOT / "services/api/app/fund_policy/active_joint_inference_v3.py"
    ).read_text(encoding="ascii")
    assert "active_return_lineage_v1 as legacy_lineage" in evidence_source
    assert "legacy_lineage.validate_sealed_trial" in evidence_source
    assert "Path(legacy_lineage.__file__)" not in evidence_source
    assert "legacy_joint.execute_sealed_family" in joint_source


def test_v5_scanner_is_recursive_but_misses_authority_aliases_and_non_boolean_grants():
    assert manifest._true_grant_keys(
        {"deep": [{"trades_authorized": True}]}
    ) == {"trades_authorized"}
    assert manifest._true_grant_keys({"capital_authority": True}) == set()
    assert manifest._true_grant_keys({"deployment_permitted": True}) == set()
    assert manifest._true_grant_keys({"owner_consideration_authorized": "yes"}) == set()
    assert manifest._true_grant_keys({"allocation_authorized": 1}) == set()
    assert tuple(review.iter_true_authorities({"capital_authority": True})) == (
        "capital_authority",
    )


def test_dormant_gates_are_zero_weight_but_evidence_is_only_name_bound():
    payload = _payload()
    binding = payload["bound_packages"]["dormant_gates_artifact"]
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
            real_prior_access_authorized=True
        ),
        lambda payload: payload["preserved_authority"].update(
            capital_deployment_authorized=True
        ),
        lambda payload: payload["verdict"].update(
            exact_foundation_accepted_for_owner_consideration=True
        ),
        lambda payload: payload["verdict"].update(owner_acceptance_granted=True),
        lambda payload: payload["verdict"].update(P1_findings=0),
        lambda payload: payload["accepted_components"].update(
            complete_transitive_runtime_dependency_binding=True
        ),
    ],
)
def test_review_semantics_reject_authority_or_finding_overstatement(mutation):
    payload = copy.deepcopy(_payload())
    mutation(payload)
    with pytest.raises(review.HybridFoundationV5ReviewError):
        review.validate_review_semantics(payload)


def test_review_reader_rejects_duplicate_nonfinite_symlink_and_special_file(tmp_path):
    with pytest.raises(review.HybridFoundationV5ReviewError, match="duplicate"):
        review._strict_json(b'{"a":1,"a":2}')
    with pytest.raises(review.HybridFoundationV5ReviewError, match="non-finite"):
        review._strict_json(b'{"a":NaN}')

    target = tmp_path / "target.json"
    target.write_text("{}", encoding="ascii")
    (tmp_path / "link.json").symlink_to(target)
    with pytest.raises(OSError):
        review._read_beneath(tmp_path, "link.json")

    fifo = tmp_path / "input.fifo"
    os.mkfifo(fifo)
    with pytest.raises(review.HybridFoundationV5ReviewError, match="regular file"):
        review._read_beneath(tmp_path, "input.fifo")
