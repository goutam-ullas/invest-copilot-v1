"""Fail-closed validation for the inventory-first market-lineage assessment."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_INVENTORY_PATH = REPO_ROOT / "docs/fund/stage3-existing-market-lineage-inventory-2026-08-06.json"
DEFAULT_CORRECTION_PATH = REPO_ROOT / "docs/fund/stage3-existing-market-lineage-inventory-v2-2026-08-06.json"
DEFAULT_FINDING_ID_CORRECTION_PATH = REPO_ROOT / "docs/fund/stage3-existing-market-lineage-inventory-v3-2026-08-06.json"
INVENTORY_CANONICAL_SHA256 = "9f0a4defab1460d841b77c7d2726ea23b39ffaa79cf346918d561cef7c936ae2"
INVENTORY_FILE_SHA256 = "b74cff54242412463e2ed49833159f8f06323bdf6a28e314e603da461b3efc34"
FIRST_REVIEW_FILE_SHA256 = "48b74befd368c4b74ab12ee6aeb5568bad1109fcb7c66ae8f98005a28c7c28f9"
CORRECTION_CANONICAL_SHA256 = "1fe248e8a73afb1a66b0d30db17841292ebdfeb5f9078876ea67169c24c84468"
CORRECTION_FILE_SHA256 = "a26f29b3c4d1ec5615fd83a539ae66ea41f034e36794b6c502655b001eadc9fd"
SECOND_REVIEW_FILE_SHA256 = "721ec3606f2d293ea2ad1dadd0e454d5d0fccc738f39f1406a16c6103d75a4e2"
FINDING_ID_CORRECTION_CANONICAL_SHA256 = "224eeb0d3e317a44c41cbf6b376e9b04e7d076d6a5ba24f98d98f35a8362c10f"
REPOSITORY_BINDINGS = {
    "official_issuer_history_lineage": {
        "path": "docs/fund/stage2-official-issuer-history-lineage-2026-08-04.json",
        "file_sha256": "0d89501a8ee61287a2b0be237dbbd13dcb058d918f20da54449559d92b555abd",
    },
    "ibkr_market_data_acquisition": {
        "path": "docs/fund/stage2-ibkr-market-data-acquisition-2026-08-05.json",
        "file_sha256": "69736d0365bf8ee8cd5b73cf8385a66c6be32dd36e420984a3132ceb4d81fa1a",
    },
    "market_price_foundation_status": {
        "path": "docs/fund/stage3-market-price-foundation-status-2026-08-06.json",
        "file_sha256": "19543cf53ef473aeb790d2235fb71faac313ded70ee1cf225aa017a38a8c292b",
    },
    "market_price_retrieval_provenance": {
        "path": "docs/fund/stage3-market-price-retrieval-provenance-2026-08-06.json",
        "file_sha256": "ef7e293ba876a3ba3d6e4e268e17d57553990d1d336fd71ed05e2086ef9eacec",
    },
    "factor_binding_v2": {
        "path": "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-v2.json",
        "file_sha256": "bddc5e3e63bf33196364ea83c26430917a0d73d8c7ce50d9fc004c7ef3b559bc",
    },
    "pit_walk_forward_design": {
        "path": "docs/fund/stage3-pit-walk-forward-oos-design-2026-08-06.json",
        "file_sha256": "9b9bd02235e8b3b8a520da466a485bf45cb7942d967edb32fd74b735ec643af4",
    },
    "joint_sleeve_candidate_preflight": {
        "path": "docs/fund/stage3-joint-sleeve-calibration-preflight-2026-08-05.json",
        "file_sha256": "47d8063514a938a403a7f98ea837538410c9d8a5b0fc9441ac3a6d3a093a2f23",
    },
}


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")).hexdigest()


def validate_repository_bindings(*, repo_root: Path = REPO_ROOT) -> None:
    for name, binding in REPOSITORY_BINDINGS.items():
        path = repo_root / binding["path"]
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != binding["file_sha256"]:
            raise ValueError(f"market-lineage inventory binding is missing or changed: {name}")


def validate_existing_market_lineage_inventory(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT, verify_repository_artifacts: bool = True
) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "repository_bindings", "inventory_method", "database_inventory",
        "exact_owner_instrument_outcome_inventory", "strict_historical_market_input_assessment",
        "inventory_disposition", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("market-lineage inventory fields differ from the exact contract")
    if canonical_hash(payload) != INVENTORY_CANONICAL_SHA256:
        raise ValueError("market-lineage inventory differs from frozen content")
    if payload["repository_bindings"] != REPOSITORY_BINDINGS:
        raise ValueError("market-lineage inventory repository bindings differ")
    if verify_repository_artifacts:
        validate_repository_bindings(repo_root=repo_root)

    method = payload["inventory_method"]
    required_true = {
        "repository_and_private_archive_read", "configured_neon_database_read",
    }
    required_false = {
        "external_market_provider_calls", "new_market_data_downloaded", "database_rows_written",
        "empirical_scenario_outcomes_inspected", "account_results_inspected", "private_holdings_queried",
    }
    if any(method[key] is not True for key in required_true) or any(
        method[key] is not False for key in required_false
    ) or method["database_transaction_mode"] != "read_only_rolled_back":
        raise ValueError("inventory-only method boundary differs")

    database = payload["database_inventory"]
    sealed = database["fund_market_price_snapshot_rows"]
    if (
        sealed["rows"] != 20491
        or sealed["historical_pit_authority"] is not False
        or sealed["classification"] != "reproducible_current_vintage_research_proxy"
    ):
        raise ValueError("sealed proxy classification differs")
    if database["pit_price_daily"]["minimum_120_month_history_met"] is not False:
        raise ValueError("five-year Polygon panel cannot satisfy the 120-month gate")
    if any(database["sharadar_sep"]["target_etf_rows"][symbol] != 0 for symbol in ("SPY", "USO", "XLK")):
        raise ValueError("Sharadar cannot be silently substituted for absent target ETFs")

    outcomes = payload["exact_owner_instrument_outcome_inventory"]
    if (
        len(outcomes["series"]) != 6
        or outcomes["new_fetch_required_before_candidate_build"] is not False
        or outcomes["outcome_admission_currently_granted"] is not False
        or "do_not_use_as_historical_market_state_inputs" not in outcomes["required_before_use"]
    ):
        raise ValueError("existing outcome-candidate boundary differs")
    inputs = payload["strict_historical_market_input_assessment"]
    if inputs["strict_historical_as_known_lineage_available"] is not False or set(inputs["required_factors"]) != {
        "energy_commodities", "global_equity", "technology_equity", "technology_relative_equity",
    }:
        raise ValueError("strict historical market-input blocker differs")
    disposition = payload["inventory_disposition"]
    if (
        disposition["outcome_path"] != "use_existing_exact_issuer_histories_first_no_new_fetch"
        or disposition["market_input_path"] != "remain_blocked_pending_final_proxy_and_methodology_reassessment"
        or disposition["vendor_procurement_now"] != "not_authorized_and_premature"
    ):
        raise ValueError("inventory disposition differs")
    authority = payload["authority"]
    if authority["inventory_and_methodology_development_authorized"] is not True or any(
        authority[key] is not False for key in authority if key != "inventory_and_methodology_development_authorized"
    ):
        raise ValueError("market-lineage inventory authority exceeds methodology development")
    return {
        "valid": True,
        "exact_outcome_series_available": 6,
        "new_outcome_fetch_required": False,
        "strict_market_inputs_resolved": False,
        "vendor_procurement_authorized": False,
        "calibration_run_authorized": False,
    }


def load_and_validate_existing_market_lineage_inventory(
    path: Path = DEFAULT_INVENTORY_PATH,
) -> dict[str, Any]:
    return validate_existing_market_lineage_inventory(json.loads(path.read_text(encoding="utf-8")))


def validate_existing_market_lineage_correction(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status",
        "base_inventory", "first_independent_review", "correction", "preserved_conclusions",
        "controls", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("market-lineage correction fields differ")
    if canonical_hash(payload) != CORRECTION_CANONICAL_SHA256:
        raise ValueError("market-lineage correction differs from frozen content")
    base = payload["base_inventory"]
    if base != {
        "path": "docs/fund/stage3-existing-market-lineage-inventory-2026-08-06.json",
        "file_sha256": INVENTORY_FILE_SHA256,
        "canonical_content_sha256": INVENTORY_CANONICAL_SHA256,
    }:
        raise ValueError("market-lineage correction base binding differs")
    review = payload["first_independent_review"]
    if review != {
        "path": "docs/fund/stage3-existing-market-lineage-inventory-independent-review-2026-08-06.json",
        "file_sha256": FIRST_REVIEW_FILE_SHA256,
        "finding_id": "P3-INV-001",
    }:
        raise ValueError("market-lineage correction review binding differs")
    for binding in (base, review):
        path = repo_root / binding["path"]
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != binding["file_sha256"]:
            raise ValueError("market-lineage correction evidence is missing or changed")
    correction = payload["correction"]
    if correction != {
        "json_pointer": "/database_inventory/market_price_daily/sources/other",
        "incorrect_value": 67458,
        "corrected_value": 6758,
        "calculation": "stooq_5083_plus_polygon_delayed_781_plus_polygon_backfill_493_plus_yfinance_repair_238_plus_stooq_delayed_163",
        "corrected_source_total": 6297052,
        "expected_table_total": 6297052,
    }:
        raise ValueError("market-lineage correction arithmetic differs")
    conclusions = payload["preserved_conclusions"]
    if conclusions != {
        "existing_exact_issuer_histories_can_build_final_corrected_outcome_candidate_without_new_fetch": True,
        "strict_historical_market_input_lineage_available": False,
        "outcome_admission_currently_granted": False,
        "vendor_procurement_now": "not_authorized_and_premature",
    }:
        raise ValueError("market-lineage correction changed a conclusion")
    if any(value is not False for value in payload["controls"].values()):
        raise ValueError("market-lineage correction changed access, method, or authority")
    authority = payload["authority"]
    if authority["inventory_and_methodology_development_authorized"] is not True or any(
        authority[key] is not False for key in authority if key != "inventory_and_methodology_development_authorized"
    ):
        raise ValueError("market-lineage correction authority exceeds methodology development")
    return {
        "valid": True,
        "corrected_other_source_rows": 6758,
        "corrected_source_total": 6297052,
        "methodology_changed": False,
        "authority_changed": False,
    }


def load_and_validate_existing_market_lineage_correction(
    path: Path = DEFAULT_CORRECTION_PATH,
) -> dict[str, Any]:
    return validate_existing_market_lineage_correction(json.loads(path.read_text(encoding="utf-8")))


def validate_existing_market_lineage_finding_id_correction(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status",
        "prior_correction_overlay", "second_independent_review", "correction",
        "preserved_arithmetic", "preserved_conclusions", "controls", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("finding-id correction fields differ")
    if canonical_hash(payload) != FINDING_ID_CORRECTION_CANONICAL_SHA256:
        raise ValueError("finding-id correction differs from frozen content")
    prior = payload["prior_correction_overlay"]
    if prior != {
        "path": "docs/fund/stage3-existing-market-lineage-inventory-v2-2026-08-06.json",
        "file_sha256": CORRECTION_FILE_SHA256,
        "canonical_content_sha256": CORRECTION_CANONICAL_SHA256,
    }:
        raise ValueError("finding-id correction prior overlay binding differs")
    review = payload["second_independent_review"]
    if review != {
        "path": "docs/fund/stage3-existing-market-lineage-inventory-independent-review-v2-2026-08-06.json",
        "file_sha256": SECOND_REVIEW_FILE_SHA256,
    }:
        raise ValueError("finding-id correction review binding differs")
    for binding in (prior, review):
        path = repo_root / binding["path"]
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != binding["file_sha256"]:
            raise ValueError("finding-id correction evidence is missing or changed")
    if payload["correction"] != {
        "json_pointer": "/first_independent_review/finding_id",
        "incorrect_value": "P3-INV-001",
        "corrected_value": "P3-EMLI-001",
    }:
        raise ValueError("finding-id correction is not exact")
    if payload["preserved_arithmetic"] != {
        "other_source_rows": 6758,
        "corrected_source_total": 6297052,
        "expected_table_total": 6297052,
    }:
        raise ValueError("finding-id correction changed source arithmetic")
    if payload["preserved_conclusions"] != {
        "existing_exact_issuer_histories_can_build_final_corrected_outcome_candidate_without_new_fetch": True,
        "strict_historical_market_input_lineage_available": False,
        "outcome_admission_currently_granted": False,
        "vendor_procurement_now": "not_authorized_and_premature",
    }:
        raise ValueError("finding-id correction changed a conclusion")
    if any(value is not False for value in payload["controls"].values()):
        raise ValueError("finding-id correction changed data, method, or authority")
    authority = payload["authority"]
    if authority["inventory_and_methodology_development_authorized"] is not True or any(
        authority[key] is not False for key in authority if key != "inventory_and_methodology_development_authorized"
    ):
        raise ValueError("finding-id correction authority exceeds methodology development")
    return {
        "valid": True,
        "corrected_finding_id": "P3-EMLI-001",
        "corrected_source_total": 6297052,
        "methodology_changed": False,
        "authority_changed": False,
    }


def load_and_validate_existing_market_lineage_finding_id_correction(
    path: Path = DEFAULT_FINDING_ID_CORRECTION_PATH,
) -> dict[str, Any]:
    return validate_existing_market_lineage_finding_id_correction(
        json.loads(path.read_text(encoding="utf-8"))
    )
