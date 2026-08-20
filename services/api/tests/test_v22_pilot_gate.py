from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import v22_pilot_gate as pilot_gate


pytestmark = pytest.mark.unit


def _valid_guardrail_manifest():
    return {
        "schema_version": "1.0",
        "artifact": "v22_guardrail_manifest",
        "idea_id": "v22-example-learning-pilot",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "authority": copy.deepcopy(pilot_gate.GUARDRAIL_AUTHORITY),
        "limits": {
            "max_position_weight": 0.01,
            "max_sleeve_weight": 0.02,
            "max_loss_budget": 100.0,
            "max_drawdown_review": 0.05,
            "max_tracking_regret": 0.03,
            "max_turnover": 1.0,
            "max_spread": 0.01,
            "max_illiquid_days": 0,
        },
        "no_trade_conditions": sorted(pilot_gate.REQUIRED_NO_TRADE_CONDITIONS),
        "course_correction": {
            "hold_conditions": ["loss inside expected envelope and thesis intact"],
            "review_conditions": ["drawdown exceeds review band"],
            "freeze_conditions": ["source lineage missing"],
            "retire_conditions": ["mechanism failure condition triggered"],
        },
    }


def _valid_pilot_authorization():
    return {
        "schema_version": "1.0",
        "artifact": "v22_learning_pilot_authorization",
        "idea_id": "v22-example-learning-pilot",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "owner_decision_required",
        "authority": copy.deepcopy(pilot_gate.PILOT_AUTHORITY),
        "required_evidence": {
            key: f"docs/fund/example/{key}.md"
            for key in pilot_gate.REQUIRED_EVIDENCE_KEYS
        },
        "pilot_design": {
            "pilot_objective": "Measure execution, tracking and owner holdability at tiny size.",
            "why_paper_evidence_is_insufficient": "Spread, tax lot and behavior evidence need live observation.",
            "instrument_or_expression": "Exact pilot expression",
            "baseline_or_benchmark": "Current V22 baseline",
            "maximum_pilot_size": 1000.0,
            "maximum_loss_budget": 100.0,
            "sunset_date": "2027-08-19",
            "review_cadence": "monthly",
            "graduation_rule": "Requires fresh production review and owner decision.",
            "retirement_rule": "Retire if loss budget, data lineage or thesis-break rule fails.",
        },
        "owner_decision": {
            "owner_approval_required": True,
            "owner_approved": False,
            "owner_approval_reference": "",
            "owner_approval_sha256": "",
        },
        "post_decision_authority": copy.deepcopy(pilot_gate.POST_DECISION_AUTHORITY),
    }


def test_guardrail_manifest_final_package_can_pass():
    assert pilot_gate.validate_guardrail_manifest(
        _valid_guardrail_manifest(), require_final=True
    ) == ()


def test_guardrail_template_is_schema_valid_but_not_final_ready():
    path = (
        pilot_gate.REPO_ROOT
        / "docs/fund/templates/v22-guardrail-manifest-template.json"
    )
    template = json.loads(path.read_text(encoding="utf-8"))

    assert pilot_gate.validate_guardrail_manifest(template, require_final=False) == ()
    issues = pilot_gate.validate_guardrail_manifest(template, require_final=True)

    assert "artifact_identity_differs" in issues
    assert "invalid_idea_id" in issues
    assert "limit_max_position_weight_must_be_finite_number" in issues
    assert "course_correction_hold_conditions_must_be_nonempty_for_pilot" in issues


def test_guardrail_rejects_widened_authority_and_missing_no_trade_condition():
    payload = _valid_guardrail_manifest()
    payload["authority"]["orders"] = True
    payload["no_trade_conditions"].remove("missing_owner_authority")

    issues = pilot_gate.validate_guardrail_manifest(payload, require_final=True)

    assert "guardrail_authority_widened_or_changed" in issues
    assert "no_trade_conditions_missing_required:missing_owner_authority" in issues


def test_guardrail_rejects_position_larger_than_sleeve_and_noninteger_illiquidity():
    payload = _valid_guardrail_manifest()
    payload["limits"]["max_position_weight"] = 0.03
    payload["limits"]["max_illiquid_days"] = 1.5

    issues = pilot_gate.validate_guardrail_manifest(payload, require_final=True)

    assert "limit_position_exceeds_sleeve" in issues
    assert "limit_max_illiquid_days_must_be_integer" in issues


def test_learning_pilot_draft_can_request_owner_decision_without_authorizing():
    payload = _valid_pilot_authorization()

    assert pilot_gate.validate_learning_pilot_authorization(payload) == ()


def test_learning_pilot_template_cannot_pass_as_real_package():
    path = (
        pilot_gate.REPO_ROOT
        / "docs/fund/templates/v22-learning-pilot-authorization-template.json"
    )
    template = json.loads(path.read_text(encoding="utf-8"))

    issues = pilot_gate.validate_learning_pilot_authorization(template)

    assert "artifact_identity_differs" in issues
    assert "invalid_idea_id" in issues
    assert (
        "required_evidence_guardrail_manifest_reference_must_be_nonempty_safe_relative_path"
        in issues
    )
    assert "pilot_design_maximum_pilot_size_must_be_positive_number" in issues


def test_learning_pilot_owner_approval_requires_hash_bound_artifact(
    tmp_path, monkeypatch
):
    payload = _valid_pilot_authorization()
    approval = tmp_path / "owner-approval.json"
    approval.write_text('{"owner_approved":true}\n', encoding="utf-8")
    monkeypatch.setattr(pilot_gate, "REPO_ROOT", tmp_path)
    payload["status"] = "owner_approved"
    payload["owner_decision"]["owner_approved"] = True
    payload["owner_decision"]["owner_approval_reference"] = "owner-approval.json"
    payload["owner_decision"]["owner_approval_sha256"] = hashlib.sha256(
        approval.read_bytes()
    ).hexdigest()

    assert pilot_gate.validate_learning_pilot_authorization(
        payload, require_owner_approved=True
    ) == ()


def test_learning_pilot_rejects_unbound_owner_approval():
    payload = _valid_pilot_authorization()
    payload["status"] = "owner_approved"
    payload["owner_decision"]["owner_approved"] = True

    issues = pilot_gate.validate_learning_pilot_authorization(
        payload, require_owner_approved=True
    )

    assert "owner_approval_reference_must_be_nonempty_safe_relative_path" in issues
    assert "owner_approval_sha256_required" in issues


def test_learning_pilot_rejects_missing_owner_approval_file():
    payload = _valid_pilot_authorization()
    payload["status"] = "owner_approved"
    payload["owner_decision"]["owner_approved"] = True
    payload["owner_decision"][
        "owner_approval_reference"
    ] = "docs/fund/example/missing-owner-approval.json"
    payload["owner_decision"]["owner_approval_sha256"] = "a" * 64

    issues = pilot_gate.validate_learning_pilot_authorization(
        payload, require_owner_approved=True
    )

    assert "owner_approval_reference_missing" in issues


def test_learning_pilot_rejects_stealth_production_authority():
    payload = _valid_pilot_authorization()
    payload["authority"]["production_admission"] = True
    payload["post_decision_authority"]["automatic_scaling_authorized"] = True

    issues = pilot_gate.validate_learning_pilot_authorization(payload)

    assert "pilot_authority_widened_or_changed" in issues
    assert "post_decision_authority_widened_or_changed" in issues


def test_learning_pilot_rejects_loss_budget_above_pilot_size_and_path_escape():
    payload = _valid_pilot_authorization()
    payload["pilot_design"]["maximum_loss_budget"] = 2000.0
    payload["required_evidence"]["idea_evidence_sheet_reference"] = "../outside.md"

    issues = pilot_gate.validate_learning_pilot_authorization(payload)

    assert "pilot_design_loss_budget_exceeds_pilot_size" in issues
    assert (
        "required_evidence_idea_evidence_sheet_reference_must_be_nonempty_safe_relative_path"
        in issues
    )
