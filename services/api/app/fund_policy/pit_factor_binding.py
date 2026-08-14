"""Strict no-results validation for the Stage 3 eleven-factor binding contract."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping


CONTRACT_VERSION = "stage3-pit-factor-binding:v1"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
RESEARCH_PROFILE_ID = "account_independent_v1"
CONTRACT_REPOSITORY_PATH = (
    "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund.json"
)
EXPECTED_BINDING_CANONICAL_SHA256 = (
    "2cc7534d0ec46712a9c2f30fb1291fbf3d2883d82ae0c2fcf76e736718cb1b6a"
)
REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_BINDING_PATH = (
    REPO_ROOT
    / "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund.json"
)
DEFAULT_STATUS_PATH = (
    REPO_ROOT / "docs/fund/stage3-pit-factor-binding-status-2026-08-06.json"
)

FRED_MANIFEST_HASH = "a8bdcb6ad17735fce5242f3f69d77656782ead3a8c378e5750bdbcdeab8c0a96"
ECB_MANIFEST_HASH = "1553e445cc0d1289e7ccdf31e866bd483c5ef19a313252da247827490b663dd6"
FISCAL_SUPPORTING_HASHES = {
    "99b0c15313df46c68589dcfe98acbd8ff8fea26efd7e78ed0856cd5def0adada",
    "b1cb0a7875b5ede690041748eebfb431418d0390cd6d711b0068d560df5c74e8",
}
EXPECTED_FACTORS = {
    "credit_spreads",
    "energy_commodities",
    "fiscal_stress",
    "global_equity",
    "growth",
    "inflation",
    "market_liquidity",
    "real_yield",
    "technology_equity",
    "technology_relative_equity",
    "ten_year_yield",
}
MARKET_FACTORS = {
    "energy_commodities",
    "global_equity",
    "technology_equity",
    "technology_relative_equity",
}
FACTOR_CONTRACT = {
    "credit_spreads": ("basis_points", "change_bps"),
    "energy_commodities": ("decimal_return", "total_return_pct"),
    "fiscal_stress": ("standard_score", "fiscal_stress_composite_change"),
    "global_equity": ("decimal_return", "total_return_pct"),
    "growth": ("percentage_point", "real_growth_direction_and_acceleration"),
    "inflation": ("percentage_point", "inflation_direction_and_acceleration"),
    "market_liquidity": ("decimal_change", "bid_ask_and_haircut_change_pct"),
    "real_yield": ("basis_points", "change_bps"),
    "technology_equity": ("decimal_return", "total_return_pct"),
    "technology_relative_equity": ("decimal_return", "technology_minus_global_return"),
    "ten_year_yield": ("basis_points", "change_bps"),
}
EXPECTED_FACTOR_SOURCES = {
    "credit_spreads": [("fund_macro_source_vintages", "fred_alfred", "BAA10Y", "primary_level", "fred_normalized_vintage_2026_08_06")],
    "energy_commodities": [("market_price_daily", "market_price_daily", "USO", "usd_total_return_index", "market_total_return_vintage_pending"), ("fund_macro_source_vintages", "fred_alfred", "DEXUSEU", "usd_per_eur_fx_level", "fred_normalized_vintage_2026_08_06")],
    "fiscal_stress": [("macro_country_series", "fred", "mts_receipts_usd_mn", "candidate_revenue_input", "fiscal_snapshot_seals_non_vintage"), ("macro_country_series", "fiscaldata", "interest_expense_usd", "candidate_interest_input", "fiscal_snapshot_seals_non_vintage"), ("macro_country_series", "fred", "mts_deficit_usd_mn", "candidate_deficit_input", "fiscal_snapshot_seals_non_vintage"), ("macro_country_series", "fiscaldata", "debt_outstanding_usd", "candidate_debt_input", "fiscal_snapshot_seals_non_vintage"), ("macro_country_series", "fred", "gdp_nominal", "candidate_denominator_input", "fiscal_snapshot_seals_non_vintage")],
    "global_equity": [("market_price_daily", "market_price_daily", "SPY", "usd_total_return_index", "market_total_return_vintage_pending"), ("fund_macro_source_vintages", "fred_alfred", "DEXUSEU", "usd_per_eur_fx_level", "fred_normalized_vintage_2026_08_06")],
    "growth": [("fund_macro_source_vintages", "fred_alfred", "INDPRO", "primary_level", "fred_normalized_vintage_2026_08_06")],
    "inflation": [("fund_macro_source_vintages", "fred_alfred", "CPIAUCSL", "primary_level", "fred_normalized_vintage_2026_08_06")],
    "market_liquidity": [("fund_macro_source_vintages", "fred_alfred", "STLFSI4", "rejected_financial_stress_candidate", "fred_normalized_vintage_2026_08_06")],
    "real_yield": [("fund_macro_source_vintages", "fred_alfred", "DGS10", "nominal_yield_level", "fred_normalized_vintage_2026_08_06"), ("fund_macro_source_vintages", "fred_alfred", "T10YIE", "breakeven_inflation_level", "fred_normalized_vintage_2026_08_06")],
    "technology_equity": [("market_price_daily", "market_price_daily", "XLK", "usd_total_return_index", "market_total_return_vintage_pending"), ("fund_macro_source_vintages", "fred_alfred", "DEXUSEU", "usd_per_eur_fx_level", "fred_normalized_vintage_2026_08_06")],
    "technology_relative_equity": [("market_price_daily", "market_price_daily", "XLK", "technology_usd_total_return_index", "market_total_return_vintage_pending"), ("market_price_daily", "market_price_daily", "SPY", "global_proxy_usd_total_return_index", "market_total_return_vintage_pending"), ("fund_macro_source_vintages", "fred_alfred", "DEXUSEU", "shared_usd_per_eur_fx_level", "fred_normalized_vintage_2026_08_06")],
    "ten_year_yield": [("fund_macro_source_vintages", "fred_alfred", "DGS10", "primary_level", "fred_normalized_vintage_2026_08_06")],
}
EXPECTED_MANIFEST_METADATA = {
    "fred_normalized_vintage_2026_08_06": {
        "source_id": "fred_alfred",
        "storage_kind": "immutable_normalized_vintage_baseline",
        "status": "sealed_live_verified",
        "manifest_hash": FRED_MANIFEST_HASH,
        "supporting_hashes": set(),
        "series_ids": {
            "BAA10Y", "BAMLH0A0HYM2", "CPIAUCSL", "DEXUSEU", "DGS10",
            "FEDFUNDS", "INDPRO", "STLFSI4", "T10Y2Y", "T10YIE", "VIXCLS",
        },
        "factor_ids": EXPECTED_FACTORS - {"fiscal_stress"},
    },
    "ecb_normalized_vintage_2026_08_06": {
        "source_id": "ecb_data_portal",
        "storage_kind": "immutable_normalized_vintage_baseline",
        "status": "sealed_live_verified_reference_only",
        "manifest_hash": ECB_MANIFEST_HASH,
        "supporting_hashes": set(),
        "series_ids": {
            "EST.B.EU000A2QQF08.CI", "HICP.M.NL.N.000000.4D0.INX",
            "ICP.M.NL.N.000000.4.ANR", "ICP.M.NL.N.000000.4.INX",
            "IRS.M.DE.L.L40.CI.0000.EUR.N.Z", "IRS.M.IT.L.L40.CI.0000.EUR.N.Z",
            "IRS.M.NL.L.L40.CI.0000.EUR.N.Z",
        },
        "factor_ids": set(),
    },
    "market_total_return_vintage_pending": {
        "source_id": "market_price_daily",
        "storage_kind": "mutable_multi_provider_total_return_store",
        "status": "pending_immutable_manifest",
        "manifest_hash": None,
        "supporting_hashes": set(),
        "series_ids": {"SPY", "USO", "XLK"},
        "factor_ids": MARKET_FACTORS,
    },
    "fiscal_snapshot_seals_non_vintage": {
        "source_id": "macro_country_series",
        "storage_kind": "mutable_published_lag_snapshot_store",
        "status": "blocked_not_historical_vintage_manifest",
        "manifest_hash": None,
        "supporting_hashes": FISCAL_SUPPORTING_HASHES,
        "series_ids": {
            "debt_outstanding_usd", "gdp_nominal", "interest_expense_usd",
            "mts_deficit_usd_mn", "mts_receipts_usd_mn",
        },
        "factor_ids": {"fiscal_stress"},
    },
}

_TOP_FIELDS = {
    "schema_version", "artifact", "contract_version", "as_of_date",
    "owner_profile_id", "research_profile_id", "policy_currency",
    "source_manifests", "global_rules", "factors", "status",
}
_MANIFEST_FIELDS = {
    "manifest_key", "source_id", "storage_kind", "status", "manifest_hash",
    "supporting_hashes", "series_ids", "factor_ids", "normalized_data_only",
}
_GLOBAL_FIELDS = {
    "observation_frequency", "canonical_month_timestamp", "joint_alignment",
    "level_horizon_window", "return_horizon_window", "missing_value_policy",
    "minimum_prior_months", "maximum_publication_lag_days",
    "silent_proxy_substitution_permitted", "raw_provider_payloads_retained",
}
_FACTOR_FIELDS = {
    "factor_id", "semantic_measure", "unit", "raw_series_kind",
    "prepared_series_kind", "source_series", "monthly_timestamp_rule",
    "transformation", "horizon_aggregation", "lag_pit_rule",
    "semantic_proxy_caveats", "silent_proxy_substitution_permitted",
    "admissibility_status", "blockers",
}
_SOURCE_FIELDS = {"table", "source_id", "series_id", "role", "manifest_key"}
_STATUS_FIELDS = {
    "factor_count", "admissible_factor_count", "blocked_factor_count",
    "final_complete", "calibration_input_emitted", "database_write_performed",
}
_STATUS_ARTIFACT_FIELDS = {
    "schema_version", "artifact", "as_of_date", "owner_profile_id",
    "binding_contract", "summary", "blocked_factors", "controls",
}
_STATUS_BINDING_FIELDS = {"path", "file_sha256", "canonical_content_sha256"}
_STATUS_SUMMARY_FIELDS = {
    "factor_count", "admissible_factor_count", "blocked_factor_count", "final_complete",
}
_STATUS_CONTROL_FIELDS = {
    "research_only", "calibration_data_accessed", "database_write_performed",
    "v2_preregistration_modified",
}
_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_FORBIDDEN_KEYS = {
    "authority", "authorities", "account_results", "calibration_estimates",
    "empirical_outcomes", "episode_returns", "factor_outcomes", "portfolio_losses",
    "scenario_magnitudes", "scenario_outcomes", "trade_recommendations",
}


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()


def _require_fields(value: Any, expected: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be an object")
    unknown = set(value) - expected
    missing = expected - set(value)
    if unknown or missing:
        raise ValueError(
            f"{label} has unknown or missing fields: "
            f"unknown={sorted(unknown)}, missing={sorted(missing)}"
        )
    return value


def _reject_prohibited_content(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            normalized = str(key).lower()
            if normalized in _FORBIDDEN_KEYS or "outcome" in normalized or normalized == "results":
                raise ValueError(f"results or authority field is prohibited: {key}")
            _reject_prohibited_content(nested)
    elif isinstance(value, list):
        for nested in value:
            _reject_prohibited_content(nested)


def _factor_source_tuple(source: Mapping[str, Any]) -> tuple[str, str, str, str, str]:
    return tuple(str(source[field]) for field in (
        "table", "source_id", "series_id", "role", "manifest_key"
    ))


def _validate_manifests(raw: Any) -> dict[str, Mapping[str, Any]]:
    if not isinstance(raw, list) or len(raw) != 4:
        raise ValueError("exactly four source manifest records are required")
    records: dict[str, Mapping[str, Any]] = {}
    for index, item in enumerate(raw):
        record = _require_fields(item, _MANIFEST_FIELDS, f"source_manifests[{index}]")
        key = str(record["manifest_key"])
        if key in records:
            raise ValueError("source manifest keys must be unique")
        if record["normalized_data_only"] is not True:
            raise ValueError("source manifests must disclose normalized-data-only retention")
        if not isinstance(record["supporting_hashes"], list):
            raise ValueError("supporting_hashes must be a list")
        if not isinstance(record["series_ids"], list) or not isinstance(record["factor_ids"], list):
            raise ValueError("manifest series_ids and factor_ids must be lists")
        records[key] = record
    expected_keys = {
        "fred_normalized_vintage_2026_08_06", "ecb_normalized_vintage_2026_08_06",
        "market_total_return_vintage_pending", "fiscal_snapshot_seals_non_vintage",
    }
    if set(records) != expected_keys:
        raise ValueError("source manifest registry differs from the governed set")
    for key, expected in EXPECTED_MANIFEST_METADATA.items():
        record = records[key]
        for field in ("source_id", "storage_kind", "status", "manifest_hash"):
            if record[field] != expected[field]:
                raise ValueError(f"source manifest metadata differs: {key}.{field}")
        for field in ("supporting_hashes", "series_ids", "factor_ids"):
            if set(record[field]) != expected[field]:
                raise ValueError(f"source manifest association differs: {key}.{field}")
    if records["fred_normalized_vintage_2026_08_06"]["manifest_hash"] != FRED_MANIFEST_HASH:
        raise ValueError("FRED manifest hash differs from the reviewed seal")
    if records["ecb_normalized_vintage_2026_08_06"]["manifest_hash"] != ECB_MANIFEST_HASH:
        raise ValueError("ECB manifest hash differs from the reviewed seal")
    market = records["market_total_return_vintage_pending"]
    if market["manifest_hash"] is not None or market["status"] != "pending_immutable_manifest":
        raise ValueError("market manifest must remain pending until an exact hash exists")
    fiscal = records["fiscal_snapshot_seals_non_vintage"]
    if fiscal["manifest_hash"] is not None or set(fiscal["supporting_hashes"]) != FISCAL_SUPPORTING_HASHES:
        raise ValueError("fiscal snapshot seals cannot be promoted to a vintage manifest")
    return records


def validate_binding_contract(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the closed eleven-factor contract without producing factor data."""
    _reject_prohibited_content(payload)
    contract = _require_fields(payload, _TOP_FIELDS, "binding contract")
    expected_identity = {
        "schema_version": "1.0",
        "artifact": "stage3_pit_eleven_factor_binding_contract",
        "contract_version": CONTRACT_VERSION,
        "as_of_date": "2026-08-06",
        "owner_profile_id": OWNER_PROFILE_ID,
        "research_profile_id": RESEARCH_PROFILE_ID,
        "policy_currency": "EUR",
    }
    for field, expected in expected_identity.items():
        if contract[field] != expected:
            raise ValueError(f"binding identity differs: {field}")
    manifests = _validate_manifests(contract["source_manifests"])
    rules = _require_fields(contract["global_rules"], _GLOBAL_FIELDS, "global_rules")
    if rules["silent_proxy_substitution_permitted"] is not False:
        raise ValueError("silent proxy substitution is forbidden")
    if rules["raw_provider_payloads_retained"] is not False:
        raise ValueError("contract must retain the explicit no-raw-payload limitation")
    if rules["minimum_prior_months"] != 120 or isinstance(rules["minimum_prior_months"], bool):
        raise ValueError("minimum prior months must remain 120")
    if rules["maximum_publication_lag_days"] != 120 or isinstance(
        rules["maximum_publication_lag_days"], bool
    ):
        raise ValueError("maximum publication lag must remain 120 days")

    factors_raw = contract["factors"]
    if not isinstance(factors_raw, list) or len(factors_raw) != 11:
        raise ValueError("exactly eleven factor bindings are required")
    factors: dict[str, Mapping[str, Any]] = {}
    manifest_references = set(manifests)
    referenced_factors = {key: set() for key in manifests}
    referenced_series = {key: set() for key in manifests}
    for index, item in enumerate(factors_raw):
        factor = _require_fields(item, _FACTOR_FIELDS, f"factors[{index}]")
        factor_id = str(factor["factor_id"])
        if factor_id in factors:
            raise ValueError("factor IDs must be unique")
        if factor_id not in EXPECTED_FACTORS:
            raise ValueError(f"unknown factor: {factor_id}")
        expected_unit, expected_measure = FACTOR_CONTRACT[factor_id]
        if factor["unit"] != expected_unit or factor["semantic_measure"] != expected_measure:
            raise ValueError(f"factor semantics differ: {factor_id}")
        if factor["silent_proxy_substitution_permitted"] is not False:
            raise ValueError(f"silent proxy substitution is forbidden: {factor_id}")
        if not isinstance(factor["semantic_proxy_caveats"], list) or not factor[
            "semantic_proxy_caveats"
        ]:
            raise ValueError(f"semantic/proxy caveats are required: {factor_id}")
        if not isinstance(factor["blockers"], list) or not factor["blockers"]:
            raise ValueError(f"explicit blockers are required: {factor_id}")
        if not str(factor["admissibility_status"]).startswith("blocked_"):
            raise ValueError(f"factor cannot claim admission: {factor_id}")
        sources = factor["source_series"]
        if not isinstance(sources, list):
            raise ValueError(f"source_series must be a list: {factor_id}")
        normalized_sources = []
        for source_index, source in enumerate(sources):
            source_record = _require_fields(
                source, _SOURCE_FIELDS, f"{factor_id}.source_series[{source_index}]"
            )
            if source_record["manifest_key"] not in manifest_references:
                raise ValueError(f"unknown source manifest reference: {factor_id}")
            referenced_factors[str(source_record["manifest_key"])].add(factor_id)
            referenced_series[str(source_record["manifest_key"])].add(
                str(source_record["series_id"])
            )
            normalized_sources.append(_factor_source_tuple(source_record))
        if normalized_sources != EXPECTED_FACTOR_SOURCES[factor_id]:
            raise ValueError(f"source binding differs or silently substitutes a proxy: {factor_id}")
        factors[factor_id] = factor
    if set(factors) != EXPECTED_FACTORS:
        raise ValueError("factor set differs from the governed eleven-factor contract")
    for key, manifest in manifests.items():
        if set(manifest["factor_ids"]) != referenced_factors[key]:
            raise ValueError(f"source manifest factor associations do not match references: {key}")
        if not referenced_series[key].issubset(set(manifest["series_ids"])):
            raise ValueError(f"source manifest series coverage does not match references: {key}")

    for factor_id in MARKET_FACTORS:
        if "market_total_return_manifest_hash_pending" not in factors[factor_id]["blockers"]:
            raise ValueError(f"market factor must remain blocked pending its manifest: {factor_id}")
    for factor_id in ("fiscal_stress", "market_liquidity"):
        if not factors[factor_id]["admissibility_status"].startswith("blocked_"):
            raise ValueError(f"factor must remain explicitly blocked: {factor_id}")
    relative = factors["technology_relative_equity"]
    if relative["horizon_aggregation"] != (
        "technology_relative_return_h=(product_of_1_plus_XLK_EUR_returns_t_plus_1_through_t_plus_h_minus_1)-"
        "(product_of_1_plus_SPY_EUR_returns_t_plus_1_through_t_plus_h_minus_1)"
    ):
        raise ValueError("technology relative horizon semantics differ")
    if relative["transformation"] != (
        "compute_XLK_EUR_monthly_return_and_SPY_EUR_monthly_return_separately_using_"
        "(1+usd_return)/(1+fx_return)-1;do_not_form_and_compound_monthly_active_returns"
    ):
        raise ValueError("technology relative monthly semantics differ")

    status = _require_fields(contract["status"], _STATUS_FIELDS, "status")
    blocked_count = sum(
        str(factor["admissibility_status"]).startswith("blocked_") for factor in factors.values()
    )
    if status != {
        "factor_count": 11,
        "admissible_factor_count": 0,
        "blocked_factor_count": blocked_count,
        "final_complete": False,
        "calibration_input_emitted": False,
        "database_write_performed": False,
    }:
        raise ValueError("binding status overstates completion or activity")
    if blocked_count and status["final_complete"] is not False:
        raise ValueError("final-complete claim is forbidden while factors are blocked")
    content_hash = canonical_hash(contract)
    if content_hash != EXPECTED_BINDING_CANONICAL_SHA256:
        raise ValueError("binding contract differs from the reviewed canonical contract hash")
    return {
        "valid": True,
        "contract_version": CONTRACT_VERSION,
        "factor_count": 11,
        "blocked_factor_count": blocked_count,
        "final_complete": False,
        "content_hash": content_hash,
    }


def load_binding_contract(path: str | Path = DEFAULT_BINDING_PATH) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_binding_contract(payload)
    return payload


def validate_status_artifact(
    payload: Mapping[str, Any],
    *,
    binding_path: str | Path = DEFAULT_BINDING_PATH,
) -> dict[str, Any]:
    _reject_prohibited_content(payload)
    status = _require_fields(payload, _STATUS_ARTIFACT_FIELDS, "status artifact")
    if status["schema_version"] != "1.0" or status["artifact"] != "stage3_pit_factor_binding_status":
        raise ValueError("status artifact identity differs")
    if status["as_of_date"] != "2026-08-06" or status["owner_profile_id"] != OWNER_PROFILE_ID:
        raise ValueError("status artifact scope differs")
    path = Path(binding_path)
    binding = json.loads(path.read_text(encoding="utf-8"))
    validation = validate_binding_contract(binding)
    binding_record = _require_fields(
        status["binding_contract"], _STATUS_BINDING_FIELDS, "status binding_contract"
    )
    if binding_record["path"] != CONTRACT_REPOSITORY_PATH:
        raise ValueError("status artifact binds the wrong contract path")
    if binding_record["file_sha256"] != hashlib.sha256(path.read_bytes()).hexdigest():
        raise ValueError("status artifact contract file hash mismatch")
    if binding_record["canonical_content_sha256"] != validation["content_hash"]:
        raise ValueError("status artifact contract content hash mismatch")
    summary = _require_fields(status["summary"], _STATUS_SUMMARY_FIELDS, "status summary")
    if summary != {
        "factor_count": 11,
        "admissible_factor_count": 0,
        "blocked_factor_count": 11,
        "final_complete": False,
    }:
        raise ValueError("status summary overstates completion")
    if status["blocked_factors"] != sorted(EXPECTED_FACTORS):
        raise ValueError("status artifact must enumerate every blocked factor")
    controls = _require_fields(status["controls"], _STATUS_CONTROL_FIELDS, "status controls")
    if controls != {
        "research_only": True,
        "calibration_data_accessed": False,
        "database_write_performed": False,
        "v2_preregistration_modified": False,
    }:
        raise ValueError("status controls differ from the no-results boundary")
    return {
        "valid": True,
        "contract_content_hash": validation["content_hash"],
        "blocked_factor_count": 11,
        "final_complete": False,
    }
