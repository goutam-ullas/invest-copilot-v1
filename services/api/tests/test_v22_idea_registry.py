from __future__ import annotations

import copy
from pathlib import Path

import pytest

from app.fund_policy import v22_idea_registry as registry


pytestmark = pytest.mark.unit


def _payload():
    return copy.deepcopy(registry.load_idea_registry())


def test_initial_registry_is_valid_owner_approved_governance_only():
    payload = _payload()
    summary = registry.summarize_registry(payload)

    assert registry.validate_idea_registry(payload) == ()
    assert summary["valid"] is True
    assert summary["entry_count"] == 14
    assert summary["capital_authority_present"] is False
    assert summary["state_counts"]["BASELINE_SPINE_INPUT"] == 1
    assert summary["state_counts"]["HISTORICALLY_SURVIVED"] == 1
    assert summary["state_counts"]["FORWARD_EVIDENCE"] == 1
    assert summary["state_counts"]["RETIRED"] == 5
    assert summary["state_counts"]["UNRESOLVED"] == 3
    assert payload["status"] == registry.REGISTRY_STATUS
    assert payload["authority"] == registry.REGISTRY_AUTHORITY
    assert payload["state_policy"] == registry.STATE_POLICY
    tactical = next(
        entry for entry in payload["entries"]
        if entry["idea_id"] == "v22-daily-tactical-overlay"
    )
    assert tactical["evidence_state"] == "RETIRED"
    assert tactical["pilot_authority"] is False
    assert tactical["production_authority"] is False
    assert tactical["allocation_authority"] is False


def test_registry_authority_cannot_be_widened():
    payload = _payload()
    payload["authority"]["allocation"] = True

    issues = registry.validate_idea_registry(payload)

    assert "registry_authority_widened_or_changed" in issues


def test_entry_capital_authority_is_rejected_in_governance_registry():
    payload = _payload()
    payload["entries"][1]["pilot_authority"] = True

    issues = registry.validate_idea_registry(payload)

    assert "entry_1_pilot_authority_must_be_false_in_governance_registry" in issues


def test_historical_survival_can_start_learning_but_not_production():
    assert registry.transition_allowed(
        "HISTORICALLY_SURVIVED", "FORWARD_EVIDENCE"
    )
    assert registry.transition_allowed(
        "HISTORICALLY_SURVIVED", "LEARNING_PILOT_ELIGIBLE"
    )
    assert not registry.transition_allowed(
        "HISTORICALLY_SURVIVED", "PRODUCTION_ELIGIBLE"
    )


def test_retired_idea_cannot_be_promoted_by_transition_table():
    assert not registry.transition_allowed("RETIRED", "TESTABLE_CANDIDATE")
    assert registry.transition_allowed("RETIRED", "RETIRED")


def test_duplicate_ids_and_unknown_states_fail_closed():
    payload = _payload()
    payload["entries"][1]["idea_id"] = payload["entries"][0]["idea_id"]
    payload["entries"][2]["evidence_state"] = "CAPITAL_READY"

    issues = registry.validate_idea_registry(payload)

    assert "duplicate_idea_id:v22-baseline-frontier-r04-r16" in issues
    assert "entry_2_invalid_evidence_state" in issues


def test_baseline_spine_state_is_not_available_to_active_ideas():
    payload = _payload()
    payload["entries"][0]["record_kind"] = "idea"

    issues = registry.validate_idea_registry(payload)

    assert "entry_0_non_baseline_cannot_use_baseline_state" in issues


def test_non_baseline_state_is_not_available_to_baseline_spine():
    payload = _payload()
    payload["entries"][0]["evidence_state"] = "HISTORICALLY_SURVIVED"

    issues = registry.validate_idea_registry(payload)

    assert "entry_0_baseline_spine_requires_baseline_state" in issues


def test_artifact_references_must_be_safe_relative_paths():
    payload = _payload()
    payload["entries"][0]["evidence_artifacts"][0]["reference"] = "../outside.json"

    issues = registry.validate_idea_registry(payload)

    assert "entry_0_artifact_0_reference_must_be_safe_relative_path" in issues


def test_summary_surfaces_blockers_without_granting_authority():
    summary = registry.summarize_registry(_payload())

    assert summary["open_blocker_count"] > 0
    assert summary["capital_authority_present"] is False
    assert any(
        item["idea_id"] == "v22-baseline-frontier-r04-r16"
        and "D3 five complete sessions" in item["blockers"]
        for item in summary["open_blockers"]
    )


def test_minimum_v22_template_set_exists():
    template_dir = registry.REPO_ROOT / "docs/fund/templates"
    expected = {
        "v22-idea-evidence-sheet-template.md",
        "v22-candidate-origination-slate-template.md",
        "v22-mechanism-atlas-record-template.md",
        "v22-decision-contract-template.md",
        "v22-data-fitness-review-template.md",
        "v22-preregistration-template.md",
        "v22-forward-ledger-declaration-template.json",
        "v22-portfolio-utility-report-template.md",
        "v22-guardrail-manifest-template.json",
        "v22-learning-pilot-authorization-template.json",
        "v22-postmortem-template.md",
    }

    assert {path.name for path in Path(template_dir).iterdir()} >= expected
