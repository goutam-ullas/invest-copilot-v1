from __future__ import annotations

import hashlib
import inspect
import json
import shutil

import pytest

from app.fund_policy import pareto_owner_options_v2 as v2
from app.fund_policy import pareto_owner_options_v3 as policy


def test_preregistration_freezes_owner_universe_rules_fixture_and_closed_real_gate():
    path = (
        policy.REPO_ROOT
        / "docs/fund/stage4-pareto-owner-options-prereg-v3-2026-08-08.json"
    )
    prereg = json.loads(path.read_text(encoding="ascii"))

    assert prereg["owner_profile_id"] == policy.OWNER_PROFILE_ID
    assert prereg["foundation_bindings"] == policy.FOUNDATION_BINDINGS
    assert prereg["candidate_universe"]["ordered_ledger"] == list(
        policy.CANDIDATE_LEDGER
    )
    assert prereg["candidate_universe"]["candidate_count"] == 15
    assert tuple(prereg["metric_order"]) == policy.METRIC_ORDER == v2.METRIC_ORDER
    assert {
        metric: (
            rule["direction"],
            rule["uncertainty_bound_used"],
            rule["comparison_tolerance"],
            rule["strict_improvement_tolerance"],
        )
        for metric, rule in prereg["metrics"].items()
    } == policy.METRIC_RULES == v2.METRIC_RULES
    assert tuple(prereg["deterministic_rules"]["role_order"]) == policy.ROLE_ORDER
    assert prereg["synthetic_fixture"]["fixture_id"] == policy.SYNTHETIC_FIXTURE_ID
    assert prereg["synthetic_fixture"]["sha256"] == policy.SYNTHETIC_FIXTURE_SHA256
    assert prereg["future_real_evidence_gate"]["configured_bindings"] == {
        name: dict(binding) for name, binding in policy.REAL_EVIDENCE_BINDINGS.items()
    }
    assert prereg["authority"] == policy.AUTHORITY
    assert all(value is False for value in policy.AUTHORITY.values())


def test_exact_predecessor_and_rejected_review_bytes_are_required(tmp_path):
    for binding in policy.FOUNDATION_BINDINGS.values():
        source = policy.REPO_ROOT / binding["path"]
        target = tmp_path / binding["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    policy.validate_foundation_bindings(repo_root=tmp_path)

    changed = tmp_path / policy.FOUNDATION_BINDINGS["rejected_v4_review"]["path"]
    changed.write_bytes(changed.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="rejected_v4_review binding differs"):
        policy.validate_foundation_bindings(repo_root=tmp_path)


def test_foundation_hashes_and_exact_p1_finding_are_bound():
    for binding in policy.FOUNDATION_BINDINGS.values():
        assert hashlib.sha256(
            (policy.REPO_ROOT / binding["path"]).read_bytes()
        ).hexdigest() == binding["sha256"]

    review_binding = policy.FOUNDATION_BINDINGS["rejected_v4_review"]
    review = json.loads(
        (policy.REPO_ROOT / review_binding["path"]).read_text(encoding="ascii")
    )
    assert review["status"] == "independent_review_complete_v4_rejected_pending_remediation"
    assert any(
        finding["finding_id"] == "P1_Pareto_evidence_is_self_certified_by_the_caller"
        for finding in review["findings"]["P1"]
    )


def test_current_builder_accepts_only_exact_fixture_identity_and_no_evidence_payload():
    parameters = inspect.signature(policy.build_synthetic_diagnostics).parameters
    assert set(parameters) == {"fixture_id", "owner_profile_id", "repo_root"}
    assert "candidates" not in parameters
    assert "metrics" not in parameters
    assert "feasibility" not in parameters
    assert "admission" not in parameters

    with pytest.raises(ValueError, match="exact registered synthetic fixture identity"):
        policy.build_synthetic_diagnostics("caller-authored-fixture")
    with pytest.raises(TypeError):
        policy.build_synthetic_diagnostics(candidates=[])


def test_synthetic_diagnostics_are_deterministic_complete_and_never_owner_evidence():
    first = policy.build_synthetic_diagnostics()
    second = policy.build_synthetic_diagnostics(policy.SYNTHETIC_FIXTURE_ID)

    assert first == second
    assert first["artifact_class"] == "synthetic_diagnostics_only"
    assert first["owner_evidence_eligible"] is False
    assert first["owner_profile_id"] == policy.OWNER_PROFILE_ID
    assert first["synthetic_fixture_sha256"] == policy.SYNTHETIC_FIXTURE_SHA256
    assert first["candidate_universe"] == list(policy.CANDIDATE_LEDGER)
    assert len(first["candidate_universe"]) == 15
    assert first["synthetic_role_diagnostics"]
    assert all(
        set(row) == {
            "diagnostic_order",
            "diagnostic_role",
            "synthetic_candidate_id",
            "synthetic_mandate_bucket",
            "synthetic_conservative_metric_values",
        }
        for row in first["synthetic_role_diagnostics"]
    )
    assert first["output_authority"] == policy.AUTHORITY
    assert all(value is False for value in first["output_authority"].values())
    assert "options" not in first
    assert "recommendation" not in first
    assert "allocation" not in first
    assert "trade" not in first


def test_owner_identity_cannot_be_substituted_on_either_entry_point():
    with pytest.raises(ValueError, match="owner_profile_id"):
        policy.build_synthetic_diagnostics(owner_profile_id="caller_owner")
    with pytest.raises(ValueError, match="owner_profile_id"):
        policy.build_owner_options_from_reviewed_evidence(
            owner_profile_id="caller_owner"
        )


def test_real_build_is_uncallable_and_paths_cannot_be_supplied_by_caller():
    parameters = inspect.signature(
        policy.build_owner_options_from_reviewed_evidence
    ).parameters
    assert set(parameters) == {"owner_profile_id", "repo_root"}
    assert policy.REAL_OWNER_OPTION_BUILD_ENABLED is False
    assert set(policy.REAL_EVIDENCE_BINDINGS) == {
        "canonical_static_metrics",
        "optimizer_results",
        "active_joint_disposition",
        "post_outcome_evidence_manifest",
    }
    assert all(
        value is None
        for binding in policy.REAL_EVIDENCE_BINDINGS.values()
        for value in binding.values()
    )
    with pytest.raises(
        RuntimeError, match="disabled pending concrete independently reviewed evidence"
    ):
        policy.build_owner_options_from_reviewed_evidence()
    with pytest.raises(TypeError):
        policy.build_owner_options_from_reviewed_evidence(
            canonical_static_metrics="caller.json"
        )


def test_no_public_self_seal_or_generic_owner_option_builder_exists():
    public_functions = {
        name
        for name, value in vars(policy).items()
        if inspect.isfunction(value) and not name.startswith("_")
    }
    assert public_functions == {
        "build_owner_options_from_reviewed_evidence",
        "build_synthetic_diagnostics",
        "validate_foundation_bindings",
    }
    assert not hasattr(policy, "seal_metric_lineage")
    assert not hasattr(policy, "build_pareto_owner_options")
