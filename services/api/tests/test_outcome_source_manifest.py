from __future__ import annotations

import copy
import json
import stat
import subprocess
import sys

import pytest

from app.fund_policy import outcome_source_manifest as osm
from app.fund_policy.outcome_source_manifest import (
    DEFAULT_MANIFEST_PATH,
    DEFAULT_METHODOLOGY_PATH,
    DEFAULT_PRIVATE_ROOT,
    _validate_lineage_metadata,
    _verify_repository_binding,
    _verified_child,
    load_and_validate_outcome_reconciliation_methodology,
    load_and_validate_outcome_source_manifest,
    validate_outcome_reconciliation_methodology,
    validate_outcome_source_manifest,
)


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_repository_outcome_source_manifest_validates_without_reading_observations():
    result = load_and_validate_outcome_source_manifest()

    assert result == {
        "valid": True,
        "sealed_series": 6,
        "observation_values_read": False,
        "new_fetch_required": False,
        "outcome_admitted": False,
        "calibration_authorized": False,
    }


def test_outcome_source_manifest_rejects_any_frozen_metadata_change():
    payload = _load(DEFAULT_MANIFEST_PATH)
    payload["series"][0]["row_count"] += 1

    with pytest.raises(ValueError, match="differs from frozen content"):
        validate_outcome_source_manifest(payload, verify_files=False)


def test_outcome_source_manifest_rejects_embedded_results():
    payload = _load(DEFAULT_MANIFEST_PATH)
    payload["results"] = [0.1]

    with pytest.raises(ValueError, match="fields differ"):
        validate_outcome_source_manifest(payload, verify_files=False)


def test_lineage_sidecar_rejects_hidden_value_payload():
    manifest = _load(DEFAULT_MANIFEST_PATH)
    item = manifest["series"][0]
    lineage = _load(DEFAULT_PRIVATE_ROOT / item["lineage"]["path"])
    lineage["acquisition"]["samples"] = [0.1]

    with pytest.raises(ValueError, match="observation-free contract"):
        _validate_lineage_metadata(lineage, item)


def test_lineage_sidecar_rejects_container_in_scalar_metadata_field():
    manifest = _load(DEFAULT_MANIFEST_PATH)
    item = manifest["series"][0]
    lineage = _load(DEFAULT_PRIVATE_ROOT / item["lineage"]["path"])
    lineage["acquisition"]["content_type"] = [0.1]

    with pytest.raises(ValueError, match="acquisition metadata"):
        _validate_lineage_metadata(lineage, item)


def test_lineage_sidecar_rejects_non_list_event_metadata():
    manifest = _load(DEFAULT_MANIFEST_PATH)
    item = next(
        candidate for candidate in manifest["series"]
        if candidate["instrument_id"] == "global-equity-spdr-acwi-imi-acc"
    )
    lineage = _load(DEFAULT_PRIVATE_ROOT / item["lineage"]["path"])
    lineage["corporate_action_evidence"] = {}

    with pytest.raises(ValueError, match="must be a list"):
        _validate_lineage_metadata(lineage, item)


def test_prior_machine_processed_package_is_physically_quarantined():
    scenario_root = DEFAULT_PRIVATE_ROOT.parent / "scenario-foundation"
    superseded = scenario_root / "joint-sleeve-calibration.json"
    quarantined = scenario_root / "quarantined/joint-sleeve-calibration-pre-results-blind-freeze.json"
    manifest = _load(DEFAULT_MANIFEST_PATH)["prior_machine_processing"]

    assert not superseded.exists()
    assert osm.file_hash(quarantined) == manifest["quarantined_private_file_sha256"]
    assert quarantined.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH) == 0


def test_joint_sleeve_builder_refuses_value_processing_while_quarantine_exists(tmp_path):
    script = DEFAULT_MANIFEST_PATH.parents[2] / "services/api/scripts/build_fund_joint_sleeve_calibration.py"
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--owner-config", str(tmp_path / "not-read-owner.json"),
            "--sleeve-config", str(tmp_path / "not-read-sleeves.json"),
            "--private-root", str(DEFAULT_PRIVATE_ROOT.parent),
            "--json-out", str(tmp_path / "must-not-exist.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "successor owner-accepted preregistration is required" in result.stderr
    assert not (tmp_path / "must-not-exist.json").exists()


def test_repository_binding_rejects_symlink(tmp_path):
    target = tmp_path / "target.json"
    target.write_text("{}\n", encoding="utf-8")
    link = tmp_path / "bound.json"
    link.symlink_to(target)

    with pytest.raises(ValueError, match="missing or changed"):
        _verify_repository_binding(
            {"path": "bound.json", "sha256": osm.file_hash(target)}, repo_root=tmp_path
        )


def test_opaque_source_hash_check_rejects_missing_or_changed_file(tmp_path):
    source = DEFAULT_PRIVATE_ROOT / "cash-xtrackers-eur-overnight-1c-history.csv"
    expected = next(
        item["normalized"]["sha256"]
        for item in _load(DEFAULT_MANIFEST_PATH)["series"]
        if item["instrument_id"] == "cash-xtrackers-eur-overnight-1c"
    )

    with pytest.raises(ValueError, match="missing or changed"):
        _verified_child(tmp_path, source.name, expected)
    target = tmp_path / source.name
    target.write_bytes(b"not-the-sealed-series")
    with pytest.raises(ValueError, match="missing or changed"):
        _verified_child(tmp_path, source.name, expected)


def test_repository_results_blind_outcome_methodology_validates():
    result = load_and_validate_outcome_reconciliation_methodology()

    assert result == {
        "valid": True,
        "results_blind": True,
        "methodology_frozen": True,
        "numeric_thresholds_defined": False,
        "outcome_value_access_authorized": False,
        "calibration_authorized": False,
    }


def test_outcome_methodology_rejects_premature_authority():
    payload = copy.deepcopy(_load(DEFAULT_METHODOLOGY_PATH))
    payload["authority"]["calibration_authorized"] = True

    with pytest.raises(ValueError, match="differs from frozen content"):
        validate_outcome_reconciliation_methodology(payload)


def test_outcome_methodology_semantically_rejects_premature_authority(monkeypatch):
    payload = copy.deepcopy(_load(DEFAULT_METHODOLOGY_PATH))
    payload["authority"]["calibration_authorized"] = True
    monkeypatch.setattr(osm, "METHODOLOGY_CANONICAL_SHA256", osm.canonical_hash(payload))

    with pytest.raises(ValueError, match="premature authority"):
        validate_outcome_reconciliation_methodology(payload)


def test_outcome_methodology_keeps_thresholds_outside_this_artifact():
    payload = _load(DEFAULT_METHODOLOGY_PATH)

    assert payload["broker_and_listing_reconciliation"]["numeric_admission_thresholds_defined_here"] is False
    assert payload["broker_and_listing_reconciliation"]["development_window_can_pass_admission"] is False
    assert payload["outcome_definition"]["use_as_model_feature"] is False


def test_outcome_methodology_freezes_common_endpoints_fx_and_split_controls():
    payload = _load(DEFAULT_METHODOLOGY_PATH)
    alignment = payload["monthly_alignment"]
    fx = payload["currency_translation"]
    split = payload["split_protocol"]

    assert "all_six_issuer_series_and_DEXUSEU" in alignment["common_endpoint_rule"]
    assert "exact_same_prior_and_current_anchor_dates" in alignment["joint_panel_rule"]
    assert alignment["frozen_latest_eligible_month_end"] == "2026-07-31"
    assert fx["fx_source"]["fixing_timezone"] == "America/New_York"
    assert fx["calendar_date_alignment_tolerance_days"] == 0
    assert fx["production_outcome_admission_before_same_timestamp_resolution"] is False
    assert split["bound_normalized_source_status"].startswith("already_adjusted")
    assert split["additional_adjustment_permitted"] is False
