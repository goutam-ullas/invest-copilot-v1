"""Fail-closed validation for results-blind outcome-source sealing."""

from __future__ import annotations

import hashlib
import json
import stat
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_MANIFEST_PATH = REPO_ROOT / "docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json"
DEFAULT_METHODOLOGY_PATH = REPO_ROOT / "docs/fund/stage3-outcome-reconciliation-methodology-2026-08-06.json"
DEFAULT_PRIVATE_ROOT = (
    REPO_ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data"
)
MANIFEST_CANONICAL_SHA256 = "74372156fc8a7e90c87af1bda64b25ce4bbf54c17d2fca64a4f7974c65f36663"
MANIFEST_FILE_SHA256 = "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9"
METHODOLOGY_CANONICAL_SHA256 = "69a8d74a2da2ab0190f53944adad7ef8c828d185e4a69612e3c90bbd561c3958"


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def file_hash(path: Path) -> str:
    """Hash opaque bytes; this deliberately does not parse observation files."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _verified_child(root: Path, recorded_name: str, expected_hash: str) -> Path:
    if not recorded_name or Path(recorded_name).name != recorded_name:
        raise ValueError("outcome source path is unsafe")
    resolved_root = root.resolve()
    path = root / recorded_name
    if path.is_symlink() or path.resolve().parent != resolved_root:
        raise ValueError("outcome source escapes private root")
    if not path.is_file() or file_hash(path) != expected_hash:
        raise ValueError(f"outcome source is missing or changed: {recorded_name}")
    return path


def _verify_repository_binding(binding: Mapping[str, Any], *, repo_root: Path) -> None:
    relative = str(binding.get("path") or "")
    if not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ValueError("outcome repository binding path is unsafe")
    path = repo_root / relative
    resolved_root = repo_root.resolve()
    if (
        path.is_symlink()
        or resolved_root not in path.resolve().parents
        or not path.is_file()
        or file_hash(path) != binding.get("sha256")
    ):
        raise ValueError(f"outcome repository binding is missing or changed: {relative}")


def _contains_result_payload(value: Any) -> bool:
    if isinstance(value, Mapping):
        forbidden = {
            "data", "observations", "prices", "return_series", "returns", "results",
            "scenario_outcomes", "values",
        }
        return bool(forbidden & set(value)) or any(_contains_result_payload(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_result_payload(item) for item in value)
    return False


def _validate_lineage_metadata(lineage: Mapping[str, Any], item: Mapping[str, Any]) -> None:
    expected_fields = {
        "acquisition", "artifact", "contains_observations", "controls", "first_date",
        "instrument", "last_date", "normalized_sha256", "parser_version", "raw_sha256",
        "retrieved_at", "row_count", "schema_version",
    }
    if item["instrument_id"] == "global-equity-spdr-acwi-imi-acc":
        expected_fields.add("corporate_action_evidence")
    if set(lineage) != expected_fields or _contains_result_payload(lineage):
        raise ValueError("issuer lineage sidecar fields differ from observation-free contract")
    acquisition = lineage.get("acquisition") or {}
    acquisition_fields = set(acquisition)
    remote_fields = {"content_type", "final_url", "redirect_urls", "requested_url"}
    local_export_fields = remote_fields | {"local_export_name", "mode", "retrieval_time_basis"}
    if acquisition_fields not in (remote_fields, local_export_fields) or not isinstance(
        acquisition.get("redirect_urls"), list
    ) or any(not isinstance(url, str) for url in acquisition["redirect_urls"]) or any(
        not isinstance(acquisition.get(key), str)
        for key in acquisition_fields - {"redirect_urls"}
    ):
        raise ValueError("issuer acquisition metadata fields differ from observation-free contract")
    controls = lineage.get("controls") or {}
    if set(controls) != {
        "capital_deployment_authorized", "database_mutation_performed",
        "official_source_identity_verified", "orders_created", "private_raw_and_normalized_data",
        "trades_authorized",
    } or any(not isinstance(value, bool) for value in controls.values()):
        raise ValueError("issuer lineage control fields differ from observation-free contract")
    instrument = lineage.get("instrument") or {}
    instrument_fields = {
        "currency", "expected_name", "expected_use_of_income", "inception_date", "instrument_id",
        "isin", "minimum_observations", "provider", "series_semantics", "sleeve", "source_format",
        "source_url",
    }
    if item["instrument_id"] == "global-equity-spdr-acwi-imi-acc":
        instrument_fields.add("share_splits")
    if set(instrument) != instrument_fields:
        raise ValueError("issuer instrument metadata fields differ from observation-free contract")
    instrument_string_fields = instrument_fields - {
        "expected_use_of_income", "minimum_observations", "share_splits",
    }
    if (
        any(not isinstance(instrument.get(key), str) for key in instrument_string_fields)
        or instrument.get("expected_use_of_income") is not None
        and not isinstance(instrument.get("expected_use_of_income"), str)
        or type(instrument.get("minimum_observations")) is not int
        or "share_splits" in instrument and not isinstance(instrument["share_splits"], list)
    ):
        raise ValueError("issuer instrument metadata value types differ")
    for split in instrument.get("share_splits") or []:
        if not isinstance(split, Mapping) or set(split) != {
            "effective_date", "evidence_retrieved_at", "evidence_sha256", "evidence_url",
            "ratio_new_per_old",
        } or any(not isinstance(split.get(key), str) for key in (
            "effective_date", "evidence_retrieved_at", "evidence_sha256", "evidence_url",
        )) or type(split.get("ratio_new_per_old")) not in (int, float):
            raise ValueError("issuer split metadata fields differ from observation-free contract")
    events = lineage.get("corporate_action_evidence", [])
    if not isinstance(events, list):
        raise ValueError("issuer event metadata must be a list")
    for event in events:
        if (
            not isinstance(event, Mapping)
            or set(event) != {"effective_date", "path", "retrieved_at", "sha256", "url"}
            or any(not isinstance(value, str) for value in event.values())
        ):
            raise ValueError("issuer event metadata fields differ from observation-free contract")
    if (
        any(not isinstance(lineage.get(key), str) for key in (
            "artifact", "first_date", "last_date", "normalized_sha256", "parser_version",
            "raw_sha256", "retrieved_at", "schema_version",
        ))
        or type(lineage.get("row_count")) is not int
        or type(lineage.get("contains_observations")) is not bool
    ):
        raise ValueError("issuer lineage scalar metadata value types differ")
    if lineage.get("contains_observations") is not False:
        raise ValueError("issuer lineage sidecar unexpectedly contains observations")
    if (
        instrument.get("instrument_id") != item["instrument_id"]
        or instrument.get("sleeve") != item["sleeve"]
        or instrument.get("currency") != item["currency"]
        or instrument.get("series_semantics") != item["series_semantics"]
        or lineage.get("first_date") != item["first_date"]
        or lineage.get("last_date") != item["last_date"]
        or lineage.get("row_count") != item["row_count"]
        or lineage.get("raw_sha256") != item["raw"]["sha256"]
        or lineage.get("normalized_sha256") != item["normalized"]["sha256"]
    ):
        raise ValueError("issuer lineage metadata differs from outcome manifest")


def validate_outcome_source_manifest(
    payload: Mapping[str, Any],
    *,
    repo_root: Path = REPO_ROOT,
    private_root: Path = DEFAULT_PRIVATE_ROOT,
    verify_files: bool = True,
) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "source_root", "repository_bindings", "seal_method", "prior_machine_processing", "series",
        "classification", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("outcome source manifest fields differ from the exact contract")
    if canonical_hash(payload) != MANIFEST_CANONICAL_SHA256:
        raise ValueError("outcome source manifest differs from frozen content")
    if _contains_result_payload(payload):
        raise ValueError("outcome source manifest contains observation or result payloads")
    method = payload["seal_method"]
    if method["file_bytes_hashed"] is not True or method["lineage_metadata_read"] is not True:
        raise ValueError("outcome source seal method is incomplete")
    if any(method[key] is not False for key in (
        "normalized_observations_parsed", "raw_source_values_read", "return_values_computed",
        "scenario_outcomes_inspected", "calibration_run", "external_fetch_performed",
        "database_mutation_performed",
    )):
        raise ValueError("outcome source seal crossed the results-blind boundary")
    prior = payload["prior_machine_processing"]
    if (
        prior["machine_processed_before_this_results_blind_freeze"] is not True
        or prior["human_result_inspection_established"] is not False
        or prior["quarantine_status"]
        != "superseded_non_preregistered_research_candidate_do_not_open_or_consume"
        or prior["superseded_path_must_be_absent"] is not True
        or prior["quarantined_file_must_be_read_only"] is not True
        or any(prior[key] is not False for key in (
            "eligible_for_threshold_selection", "eligible_for_calibration_acceptance",
            "eligible_for_scenario_selection", "eligible_for_allocation",
        ))
    ):
        raise ValueError("prior machine-processed outcome package is not quarantined")
    _verify_repository_binding(
        {"path": prior["reference"], "sha256": prior["reference_sha256"]}, repo_root=repo_root
    )

    series = payload["series"]
    expected_sleeves = {
        "cash", "broad_commodities", "global_equity", "gold",
        "inflation_linked_bonds", "nominal_government_bonds",
    }
    if len(series) != 6 or {item.get("sleeve") for item in series} != expected_sleeves:
        raise ValueError("outcome source manifest must bind exactly six sleeves")
    if len({item.get("instrument_id") for item in series}) != 6:
        raise ValueError("outcome source instruments are not unique")

    if verify_files:
        for binding in payload["repository_bindings"].values():
            _verify_repository_binding(binding, repo_root=repo_root)
        for item in series:
            raw = _verified_child(private_root, item["raw"]["path"], item["raw"]["sha256"])
            normalized = _verified_child(
                private_root, item["normalized"]["path"], item["normalized"]["sha256"]
            )
            lineage_path = _verified_child(
                private_root, item["lineage"]["path"], item["lineage"]["sha256"]
            )
            # Only the observation-free lineage sidecar is parsed.
            lineage = json.loads(lineage_path.read_text(encoding="utf-8"))
            _validate_lineage_metadata(lineage, item)
            if not raw.is_file() or not normalized.is_file():
                raise ValueError("sealed outcome files disappeared during validation")
            if "corporate_action_evidence" in item:
                event = item["corporate_action_evidence"]
                _verified_child(private_root, event["path"], event["sha256"])
        scenario_root = private_root.parent / "scenario-foundation"
        superseded = scenario_root / "joint-sleeve-calibration.json"
        quarantined = (
            scenario_root / "quarantined/joint-sleeve-calibration-pre-results-blind-freeze.json"
        )
        if superseded.exists() or superseded.is_symlink():
            raise ValueError("superseded joint-sleeve calibration remains consumable")
        if (
            quarantined.is_symlink()
            or not quarantined.is_file()
            or file_hash(quarantined) != prior["quarantined_private_file_sha256"]
            or quarantined.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
        ):
            raise ValueError("prior joint-sleeve calibration quarantine is not physically enforced")

    classification = payload["classification"]
    if classification != {
        "role": "final_corrected_realized_outcome_candidate_only",
        "historical_known_by_input_authority": False,
        "new_fetch_required_before_methodology_build": False,
        "outcome_values_reopened_during_this_seal": False,
        "prior_machine_processing_disclosed": True,
        "outcome_candidate_admitted": False,
        "reconciliation_complete": False,
    }:
        raise ValueError("outcome source classification differs")
    authority = payload["authority"]
    if authority["source_sealing_and_methodology_development_authorized"] is not True or any(
        authority[key] is not False
        for key in authority
        if key != "source_sealing_and_methodology_development_authorized"
    ):
        raise ValueError("outcome source authority exceeds results-blind methodology development")
    return {
        "valid": True,
        "sealed_series": 6,
        "observation_values_read": False,
        "new_fetch_required": False,
        "outcome_admitted": False,
        "calibration_authorized": False,
    }


def load_and_validate_outcome_source_manifest(
    path: Path = DEFAULT_MANIFEST_PATH, *, private_root: Path = DEFAULT_PRIVATE_ROOT
) -> dict[str, Any]:
    return validate_outcome_source_manifest(
        json.loads(path.read_text(encoding="utf-8")), private_root=private_root
    )


def validate_outcome_reconciliation_methodology(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "bindings", "results_blind_attestation", "outcome_definition", "monthly_alignment",
        "currency_translation", "income_fees_and_events", "split_protocol",
        "outcome_maturity_and_revisions", "broker_and_listing_reconciliation",
        "deterministic_execution_order_after_access_is_authorized",
        "required_outputs_before_outcome_admission", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("outcome reconciliation methodology fields differ from the exact contract")
    if canonical_hash(payload) != METHODOLOGY_CANONICAL_SHA256:
        raise ValueError("outcome reconciliation methodology differs from frozen content")
    for binding in payload["bindings"].values():
        _verify_repository_binding(binding, repo_root=repo_root)
    attestation = payload["results_blind_attestation"]
    if attestation != {
        "issuer_observation_values_reopened_for_this_methodology": False,
        "returns_computed_for_this_methodology": False,
        "scenario_results_read": False,
        "candidate_parameters_calibrated": False,
        "thresholds_selected_from_observed_errors": False,
        "new_data_fetched": False,
        "prior_machine_processing_exists_and_is_quarantined": True,
        "prior_private_results_human_inspection_established": False,
    }:
        raise ValueError("outcome methodology results-blind boundary differs")
    if payload["outcome_definition"]["use_as_model_feature"] is not False:
        raise ValueError("realized outcomes cannot become historical regime inputs")
    alignment = payload["monthly_alignment"]
    if (
        alignment["maximum_selected_observation_age_at_month_end_calendar_days"] != 7
        or "no_carry_forward" not in alignment["month_missing_rule"]
        or "exact_same_prior_and_current_anchor_dates" not in alignment["joint_panel_rule"]
        or alignment["frozen_latest_eligible_month_end"] != "2026-07-31"
    ):
        raise ValueError("outcome alignment or missingness policy differs")
    fx = payload["currency_translation"]
    if (
        fx["fx_source"]["series_id"] != "DEXUSEU"
        or fx["fx_source"]["quote_convention"] != "USD_per_EUR"
        or fx["fx_carry_forward_permitted"] is not False
        or fx["fx_interpolation_permitted"] is not False
        or fx["fx_source"]["fixing_timezone"] != "America/New_York"
        or fx["calendar_date_alignment_tolerance_days"] != 0
        or fx["production_outcome_admission_before_same_timestamp_resolution"] is not False
    ):
        raise ValueError("outcome FX policy differs")
    broker = payload["broker_and_listing_reconciliation"]
    if (
        broker["unexplained_events_permitted"] != 0
        or broker["numeric_admission_thresholds_defined_here"] is not False
        or broker["development_window_can_pass_admission"] is not False
        or broker["same_timestamp_fx_alignment_resolved"] is not False
    ):
        raise ValueError("outcome reconciliation exceeded accepted threshold governance")
    authority = payload["authority"]
    if authority["methodology_frozen_for_independent_review"] is not True or any(
        authority[key] is not False for key in authority if key != "methodology_frozen_for_independent_review"
    ):
        raise ValueError("outcome methodology grants premature authority")
    return {
        "valid": True,
        "results_blind": True,
        "methodology_frozen": True,
        "numeric_thresholds_defined": False,
        "outcome_value_access_authorized": False,
        "calibration_authorized": False,
    }


def load_and_validate_outcome_reconciliation_methodology(
    path: Path = DEFAULT_METHODOLOGY_PATH,
) -> dict[str, Any]:
    return validate_outcome_reconciliation_methodology(json.loads(path.read_text(encoding="utf-8")))
