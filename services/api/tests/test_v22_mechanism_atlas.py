from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_mechanism_atlas as atlas


pytestmark = pytest.mark.unit


def _payload():
    return copy.deepcopy(atlas.load_mechanism_atlas_manifest())


def test_seed_mechanism_atlas_manifest_is_valid():
    payload = _payload()
    summary = atlas.summarize_mechanism_atlas(payload)

    assert atlas.validate_mechanism_atlas_manifest(payload) == ()
    assert summary["valid"] is True
    assert summary["record_count"] == 6
    assert summary["capital_authority_present"] is False
    assert summary["minimum_mechanisms_present"] is True
    assert summary["maturity_counts"]["seed_prior"] == 6
    assert payload["status"] == atlas.MANIFEST_STATUS
    assert payload["authority"] == atlas.ATLAS_AUTHORITY
    assert payload["policy"] == atlas.ATLAS_POLICY


def test_minimum_mechanism_families_are_present():
    payload = _payload()
    record_ids = {record["mechanism_id"] for record in payload["records"]}

    assert record_ids >= atlas.MINIMUM_MECHANISMS


def test_atlas_authority_cannot_be_widened():
    payload = _payload()
    payload["authority"]["allocation"] = True

    issues = atlas.validate_mechanism_atlas_manifest(payload)

    assert "atlas_authority_widened_or_changed" in issues


def test_policy_cannot_allow_mechanism_prior_to_admit_capital():
    payload = _payload()
    payload["policy"]["mechanism_prior_can_admit_capital"] = True

    issues = atlas.validate_mechanism_atlas_manifest(payload)

    assert "atlas_policy_widened_or_changed" in issues


def test_record_paths_must_be_safe_relative_paths():
    payload = _payload()
    payload["records"][0]["record_path"] = "../outside.md"

    issues = atlas.validate_mechanism_atlas_manifest(payload)

    assert "record_0_record_path_must_be_safe_relative_path" in issues


def test_missing_record_file_is_rejected():
    payload = _payload()
    payload["records"][0]["record_path"] = "docs/fund/mechanism-atlas/missing.md"

    issues = atlas.validate_mechanism_atlas_manifest(payload)

    assert "record_0_record_path_missing" in issues


def test_duplicate_and_invalid_mechanism_ids_fail_closed():
    payload = _payload()
    payload["records"][1]["mechanism_id"] = payload["records"][0]["mechanism_id"]
    payload["records"][2]["mechanism_id"] = "GLOBAL_EQUITY"

    issues = atlas.validate_mechanism_atlas_manifest(payload)

    assert "duplicate_mechanism_id:mech-global-equity-risk-premium" in issues
    assert "record_2_invalid_mechanism_id" in issues


def test_linked_v22_idea_ids_are_validated():
    payload = _payload()
    payload["records"][0]["linked_v22_ideas"].append("capital-ready")

    issues = atlas.validate_mechanism_atlas_manifest(payload)

    assert "record_0_linked_v22_ideas_invalid_id" in issues


def test_record_text_must_preserve_authority_and_required_headings():
    payload = _payload()
    payload["records"][0]["mechanism_id"] = "mech-equity-renamed"

    issues = atlas.validate_mechanism_atlas_manifest(payload)

    assert "record_0_record_mechanism_id_mismatch" in issues


def test_summary_surfaces_linked_idea_counts():
    summary = atlas.summarize_mechanism_atlas(_payload())

    assert summary["linked_idea_counts"]["v22-baseline-frontier-r04-r16"] >= 3
    assert summary["linked_idea_counts"]["v22-managed-futures-bnp-route"] >= 2
