from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_layer1_data_bed as data_bed


pytestmark = pytest.mark.unit


def _payload():
    return copy.deepcopy(data_bed.load_layer1_data_bed_manifest())


def test_layer1_data_bed_manifest_is_valid_seed():
    payload = _payload()
    summary = data_bed.summarize_layer1_data_bed(payload)

    assert data_bed.validate_layer1_data_bed_manifest(payload) == ()
    assert summary["valid"] is True
    assert summary["source_count"] == 11
    assert summary["data_family_count"] == 11
    assert summary["regime_label_count"] == 12
    assert summary["mechanism_test_pack_count"] == 6
    assert summary["capital_authority_present"] is False
    assert summary["source_status_counts"]["acquired_and_role_admitted"] == 8
    assert summary["source_status_counts"]["target_source_census"] == 1
    assert payload["status"] == data_bed.MANIFEST_STATUS
    assert payload["authority"] == data_bed.DATA_BED_AUTHORITY
    assert payload["policy"] == data_bed.DATA_BED_POLICY


def test_minimum_global_sources_are_present():
    payload = _payload()
    source_ids = {source["source_id"] for source in payload["source_catalog"]}

    assert source_ids >= data_bed.MINIMUM_SOURCES


def test_minimum_data_families_are_present():
    payload = _payload()
    family_ids = {family["family_id"] for family in payload["data_families"]}

    assert family_ids >= data_bed.MINIMUM_DATA_FAMILIES


def test_minimum_seed_mechanism_test_packs_are_present():
    payload = _payload()
    test_pack_ids = {
        pack["mechanism_id"] for pack in payload["mechanism_test_packs"]
    }

    assert test_pack_ids >= data_bed.MINIMUM_TEST_PACKS


def test_data_bed_authority_cannot_be_widened():
    payload = _payload()
    payload["authority"]["orders"] = True

    issues = data_bed.validate_layer1_data_bed_manifest(payload)

    assert "data_bed_authority_widened_or_changed" in issues


def test_policy_cannot_allow_mechanism_scores_to_grant_capital():
    payload = _payload()
    payload["policy"]["mechanism_scores_cannot_grant_capital_authority"] = False

    issues = data_bed.validate_layer1_data_bed_manifest(payload)

    assert "data_bed_policy_widened_or_changed" in issues


def test_design_and_scorecard_references_must_exist():
    payload = _payload()
    payload["design_reference"] = "docs/fund/mechanism-atlas/missing.md"
    payload["scorecard_template"] = "../escape.md"

    issues = data_bed.validate_layer1_data_bed_manifest(payload)

    assert "design_reference_missing" in issues
    assert "scorecard_template_must_be_safe_relative_path" in issues


def test_source_catalog_rejects_duplicate_and_unknown_families():
    payload = _payload()
    payload["source_catalog"][1]["source_id"] = payload["source_catalog"][0]["source_id"]
    payload["source_catalog"][2]["data_families"].append("not_a_family")

    issues = data_bed.validate_layer1_data_bed_manifest(payload)

    assert "duplicate_source_id:jst_macrohistory_r6" in issues
    assert "source_catalog_unknown_data_families:not_a_family" in issues


def test_source_external_references_must_be_urls_or_empty():
    payload = _payload()
    payload["source_catalog"][0]["external_reference"] = "macrohistory.net/database"

    issues = data_bed.validate_layer1_data_bed_manifest(payload)

    assert "source_0_external_reference_must_be_url_or_empty" in issues


def test_mechanism_test_pack_requires_known_data_families():
    payload = _payload()
    payload["mechanism_test_packs"][0]["required_data_families"].append(
        "mystery_family"
    )

    issues = data_bed.validate_layer1_data_bed_manifest(payload)

    assert "test_pack_0_unknown_required_data_families:mystery_family" in issues


def test_invalid_mechanism_ids_are_rejected_in_data_families_and_tests():
    payload = _payload()
    payload["data_families"][0]["mechanisms"][0] = "bad_mechanism"
    payload["mechanism_test_packs"][0]["mechanism_id"] = "bad_mechanism"

    issues = data_bed.validate_layer1_data_bed_manifest(payload)

    assert "family_0_mechanisms_invalid_id" in issues
    assert "test_pack_0_invalid_mechanism_id" in issues


def test_phase_status_and_duplicates_are_rejected():
    payload = _payload()
    payload["acquisition_phases"][1]["phase_id"] = payload["acquisition_phases"][0][
        "phase_id"
    ]
    payload["acquisition_phases"][2]["status"] = "started_without_plan"

    issues = data_bed.validate_layer1_data_bed_manifest(payload)

    assert "duplicate_phase_id:L1D0" in issues
    assert "phase_2_invalid_status" in issues
