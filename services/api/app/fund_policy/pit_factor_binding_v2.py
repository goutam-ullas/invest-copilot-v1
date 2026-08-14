"""Strict no-results validation for the sealed-market Stage 3 factor binding v2."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable, Mapping


CONTRACT_VERSION = "stage3-pit-factor-binding:v2"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
RESEARCH_PROFILE_ID = "account_independent_v1"
CONTRACT_REPOSITORY_PATH = (
    "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-v2.json"
)
PREDECESSOR_CONTRACT_REPOSITORY_PATH = (
    "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund.json"
)
PREDECESSOR_FILE_SHA256 = (
    "2f8a5a3dcec8f43d60ec7d0d00fdb786ad2e44e010c0f2dd0e54e46238dc59fb"
)
PREDECESSOR_CANONICAL_SHA256 = (
    "2cc7534d0ec46712a9c2f30fb1291fbf3d2883d82ae0c2fcf76e736718cb1b6a"
)
EXPECTED_BINDING_CANONICAL_SHA256 = (
    "a5884b6b16f121ccf2a05eefab34126c3ae9bb72cd9e1a5682bd0440254d53af"
)
REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_BINDING_PATH = REPO_ROOT / CONTRACT_REPOSITORY_PATH
DEFAULT_PREDECESSOR_BINDING_PATH = REPO_ROOT / PREDECESSOR_CONTRACT_REPOSITORY_PATH
DEFAULT_STATUS_PATH = (
    REPO_ROOT / "docs/fund/stage3-pit-factor-binding-status-v2-2026-08-06.json"
)

FRED_MANIFEST_HASH = "a8bdcb6ad17735fce5242f3f69d77656782ead3a8c378e5750bdbcdeab8c0a96"
ECB_MANIFEST_HASH = "1553e445cc0d1289e7ccdf31e866bd483c5ef19a313252da247827490b663dd6"
MARKET_MANIFEST_HASH = "98e4b3f6ab26e295377fd59c09f8fcdfe7cd25b57aa40cbf6a5407d870689649"
MARKET_DATASET_HASH = "c2bc0f6a9118bdffa369e41b089662141554621e253014ae6a4ce6862c12d360"
MARKET_PACKAGE_FILE_SHA256 = (
    "3d59ed8b4c704fbe606343f428cda01c2da318db934d25e3829296b1326aa31a"
)
MARKET_PROVENANCE_CANONICAL_SHA256 = (
    "24ca2d6008729651115e4318c24275ba1a0110039cb56e3c75235a3943f78002"
)
MARKET_PROVENANCE_FILE_SHA256 = (
    "ef7e293ba876a3ba3d6e4e268e17d57553990d1d336fd71ed05e2086ef9eacec"
)
MARKET_MANIFEST_KEY = f"market_price_manifest_{MARKET_MANIFEST_HASH}"
MARKET_PACKAGE_REPOSITORY_PATH = (
    "services/api/private/fund_market_price_packages/"
    f"fund-market-price-{MARKET_MANIFEST_HASH}-{MARKET_PACKAGE_FILE_SHA256}.json"
)
MARKET_PROVENANCE_REPOSITORY_PATH = (
    "docs/fund/stage3-market-price-retrieval-provenance-2026-08-06.json"
)
MARKET_ROW_COUNT = 20_491
MARKET_FACTORS = {
    "energy_commodities",
    "global_equity",
    "technology_equity",
    "technology_relative_equity",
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
FISCAL_SUPPORTING_HASHES = {
    "99b0c15313df46c68589dcfe98acbd8ff8fea26efd7e78ed0856cd5def0adada",
    "b1cb0a7875b5ede690041748eebfb431418d0390cd6d711b0068d560df5c74e8",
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
    MARKET_MANIFEST_KEY: {
        "source_id": "yfinance",
        "storage_kind": "immutable_normalized_market_price_snapshot",
        "status": "sealed_research_proxy_zero_authority",
        "manifest_hash": MARKET_MANIFEST_HASH,
        "supporting_hashes": {
            MARKET_PACKAGE_FILE_SHA256,
            MARKET_PROVENANCE_CANONICAL_SHA256,
        },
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
_MARKET_SEAL_FIELDS = {
    "dataset_hash", "package_file_sha256", "package_repository_path", "row_count",
    "historical_pit_authority", "retrieval_provenance_canonical_sha256",
    "retrieval_provenance_file_sha256", "retrieval_provenance_repository_path",
    "provider_retrieval_dependent", "provider_repeatability_claimed",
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
    "binding_contract", "predecessor_binding", "market_research_seal", "summary",
    "blocked_factors", "controls",
}
_STATUS_BINDING_FIELDS = {"path", "file_sha256", "canonical_content_sha256"}
_STATUS_MARKET_FIELDS = {
    "manifest_key", "manifest_hash", "dataset_hash", "package_file_sha256",
    "row_count", "status", "historical_pit_authority",
    "retrieval_provenance_canonical_sha256", "provider_retrieval_dependent",
}
_STATUS_SUMMARY_FIELDS = {
    "factor_count", "admissible_factor_count", "blocked_factor_count", "final_complete",
}
_STATUS_CONTROL_FIELDS = {
    "research_only", "calibration_data_accessed", "calibration_input_emitted",
    "database_write_performed", "preregistration_v2_modified",
    "preregistration_v3_produced",
}
_FORBIDDEN_KEYS = {
    "authority", "authorities", "account_results", "calibration_estimates",
    "empirical_outcomes", "episode_returns", "factor_outcomes", "portfolio_losses",
    "scenario_magnitudes", "scenario_outcomes", "trade_recommendations",
}
_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
ArtifactResolver = Callable[[str], Path]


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


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def filesystem_artifact_resolver(root: str | Path) -> ArtifactResolver:
    """Return a resolver for repository-relative evidence under a configurable root.

    Owners and CI jobs may mount the exact-hash evidence tree at any root and pass
    this resolver (or ``artifact_root`` to ``validate_binding_contract``). Paths
    cannot escape that root, and resolved files must still match the frozen hashes.
    """
    resolved_root = Path(root).resolve()

    def resolve(repository_path: str) -> Path:
        candidate = (resolved_root / repository_path).resolve()
        if not candidate.is_relative_to(resolved_root):
            raise ValueError("artifact repository path escapes the configured root")
        return candidate

    return resolve


def _validate_repository_artifacts(resolve_artifact: ArtifactResolver) -> None:
    package_path = resolve_artifact(MARKET_PACKAGE_REPOSITORY_PATH)
    provenance_path = resolve_artifact(MARKET_PROVENANCE_REPOSITORY_PATH)
    if not package_path.is_file() or _sha256_file(package_path) != MARKET_PACKAGE_FILE_SHA256:
        raise ValueError("sealed market package file is missing or hash-mismatched")
    if not provenance_path.is_file() or _sha256_file(provenance_path) != MARKET_PROVENANCE_FILE_SHA256:
        raise ValueError("market retrieval provenance file is missing or hash-mismatched")


def _validate_manifests(raw: Any) -> dict[str, Mapping[str, Any]]:
    if not isinstance(raw, list) or len(raw) != 4:
        raise ValueError("exactly four source manifest records are required")
    records: dict[str, Mapping[str, Any]] = {}
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ValueError(f"source_manifests[{index}] must be an object")
        key = str(item.get("manifest_key", ""))
        expected_fields = _MANIFEST_FIELDS | (_MARKET_SEAL_FIELDS if key == MARKET_MANIFEST_KEY else set())
        record = _require_fields(item, expected_fields, f"source_manifests[{index}]")
        if key in records:
            raise ValueError("source manifest keys must be unique")
        if record["normalized_data_only"] is not True:
            raise ValueError("source manifests must disclose normalized-data-only retention")
        if not isinstance(record["supporting_hashes"], list):
            raise ValueError("supporting_hashes must be a list")
        if not isinstance(record["series_ids"], list) or not isinstance(record["factor_ids"], list):
            raise ValueError("manifest series_ids and factor_ids must be lists")
        records[key] = record
    if set(records) != set(EXPECTED_MANIFEST_METADATA):
        raise ValueError("source manifest registry differs from the governed v2 set")
    for key, expected in EXPECTED_MANIFEST_METADATA.items():
        record = records[key]
        for field in ("source_id", "storage_kind", "status", "manifest_hash"):
            if record[field] != expected[field]:
                raise ValueError(f"source manifest metadata differs: {key}.{field}")
        for field in ("supporting_hashes", "series_ids", "factor_ids"):
            if set(record[field]) != expected[field]:
                raise ValueError(f"source manifest association differs: {key}.{field}")
    market = records[MARKET_MANIFEST_KEY]
    expected_seal = {
        "dataset_hash": MARKET_DATASET_HASH,
        "package_file_sha256": MARKET_PACKAGE_FILE_SHA256,
        "package_repository_path": MARKET_PACKAGE_REPOSITORY_PATH,
        "row_count": MARKET_ROW_COUNT,
        "historical_pit_authority": False,
        "retrieval_provenance_canonical_sha256": MARKET_PROVENANCE_CANONICAL_SHA256,
        "retrieval_provenance_file_sha256": MARKET_PROVENANCE_FILE_SHA256,
        "retrieval_provenance_repository_path": MARKET_PROVENANCE_REPOSITORY_PATH,
        "provider_retrieval_dependent": True,
        "provider_repeatability_claimed": False,
    }
    for field, expected in expected_seal.items():
        if market[field] != expected:
            raise ValueError(f"sealed market metadata differs: {field}")
    return records


def validate_binding_contract(
    payload: Mapping[str, Any], *, verify_repository_artifacts: bool = True,
    artifact_root: str | Path | None = None,
    artifact_resolver: ArtifactResolver | None = None,
) -> dict[str, Any]:
    """Validate v2 without producing factor values, calibration inputs, or outcomes.

    Runtime validation is fail-closed by default and verifies both evidence files.
    ``artifact_root`` relocates the repository-shaped evidence tree for another
    owner or CI. ``artifact_resolver`` supports nonstandard mounts/object caches;
    it receives each governed repository-relative path. Exact SHA-256 checks are
    mandatory with either mechanism. Portable structural tests must explicitly
    set ``verify_repository_artifacts=False``.
    """
    if artifact_root is not None and artifact_resolver is not None:
        raise ValueError("configure either artifact_root or artifact_resolver, not both")
    _reject_prohibited_content(payload)
    contract = _require_fields(payload, _TOP_FIELDS, "binding contract")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage3_pit_eleven_factor_binding_contract",
        "contract_version": CONTRACT_VERSION,
        "as_of_date": "2026-08-06",
        "owner_profile_id": OWNER_PROFILE_ID,
        "research_profile_id": RESEARCH_PROFILE_ID,
        "policy_currency": "EUR",
    }
    for field, expected in identity.items():
        if contract[field] != expected:
            raise ValueError(f"binding identity differs: {field}")
    manifests = _validate_manifests(contract["source_manifests"])
    rules = _require_fields(contract["global_rules"], _GLOBAL_FIELDS, "global_rules")
    if rules["silent_proxy_substitution_permitted"] is not False:
        raise ValueError("silent proxy substitution is forbidden")
    if rules["raw_provider_payloads_retained"] is not False:
        raise ValueError("contract must retain the explicit no-raw-payload limitation")
    if rules["minimum_prior_months"] != 120 or rules["maximum_publication_lag_days"] != 120:
        raise ValueError("history and publication-lag limits differ")

    factors_raw = contract["factors"]
    if not isinstance(factors_raw, list) or len(factors_raw) != 11:
        raise ValueError("exactly eleven factor bindings are required")
    factors: dict[str, Mapping[str, Any]] = {}
    referenced_factors = {key: set() for key in manifests}
    referenced_series = {key: set() for key in manifests}
    for index, item in enumerate(factors_raw):
        factor = _require_fields(item, _FACTOR_FIELDS, f"factors[{index}]")
        factor_id = str(factor["factor_id"])
        if factor_id in factors or factor_id not in EXPECTED_FACTORS:
            raise ValueError(f"factor IDs must be unique and governed: {factor_id}")
        expected_unit, expected_measure = FACTOR_CONTRACT[factor_id]
        if factor["unit"] != expected_unit or factor["semantic_measure"] != expected_measure:
            raise ValueError(f"factor semantics differ: {factor_id}")
        if factor["silent_proxy_substitution_permitted"] is not False:
            raise ValueError(f"silent proxy substitution is forbidden: {factor_id}")
        if not isinstance(factor["semantic_proxy_caveats"], list) or not factor["semantic_proxy_caveats"]:
            raise ValueError(f"semantic/proxy caveats are required: {factor_id}")
        if not isinstance(factor["blockers"], list) or not factor["blockers"]:
            raise ValueError(f"explicit blockers are required: {factor_id}")
        if not str(factor["admissibility_status"]).startswith("blocked_"):
            raise ValueError(f"factor cannot claim admission: {factor_id}")
        sources = factor["source_series"]
        if not isinstance(sources, list) or not sources:
            raise ValueError(f"source_series must be a non-empty list: {factor_id}")
        market_source_count = 0
        for source_index, source in enumerate(sources):
            record = _require_fields(
                source, _SOURCE_FIELDS, f"{factor_id}.source_series[{source_index}]"
            )
            manifest_key = str(record["manifest_key"])
            if manifest_key not in manifests:
                raise ValueError(f"unknown source manifest reference: {factor_id}")
            referenced_factors[manifest_key].add(factor_id)
            referenced_series[manifest_key].add(str(record["series_id"]))
            if manifest_key == MARKET_MANIFEST_KEY:
                market_source_count += 1
                if record["table"] != "fund_market_price_snapshot_rows":
                    raise ValueError(f"market source is not immutable snapshot storage: {factor_id}")
                if record["source_id"] != "yfinance" or record["series_id"] not in {"SPY", "USO", "XLK"}:
                    raise ValueError(f"market source identity differs: {factor_id}")
        if factor_id in MARKET_FACTORS:
            expected_count = 2 if factor_id == "technology_relative_equity" else 1
            if market_source_count != expected_count:
                raise ValueError(f"market source-leg association differs: {factor_id}")
            blockers = set(factor["blockers"])
            if "historical_as_known_lineage_absent" not in blockers:
                raise ValueError(f"historical as-known blocker is required: {factor_id}")
            if "binding_not_integrated_into_a_new_preregistration_version" not in blockers:
                raise ValueError(f"preregistration integration blocker is required: {factor_id}")
            if any(item in blockers for item in {
                "market_total_return_manifest_hash_pending", "market_provider_precedence_not_sealed"
            }):
                raise ValueError(f"closed technical blocker was retained: {factor_id}")
            if not any("provider_retrieval_dependent" in caveat for caveat in factor["semantic_proxy_caveats"]):
                raise ValueError(f"provider retrieval dependence is undisclosed: {factor_id}")
        factors[factor_id] = factor
    if set(factors) != EXPECTED_FACTORS:
        raise ValueError("factor set differs from the governed eleven-factor contract")
    for key, manifest in manifests.items():
        if set(manifest["factor_ids"]) != referenced_factors[key]:
            raise ValueError(f"source manifest factor associations do not match references: {key}")
        if not referenced_series[key].issubset(set(manifest["series_ids"])):
            raise ValueError(f"source manifest series coverage does not match references: {key}")
    relative_blockers = set(factors["technology_relative_equity"]["blockers"])
    if "two_leg_horizon_operator_not_implemented" not in relative_blockers:
        raise ValueError("two-leg horizon operator blocker is required")

    status = _require_fields(contract["status"], _STATUS_FIELDS, "status")
    expected_status = {
        "factor_count": 11,
        "admissible_factor_count": 0,
        "blocked_factor_count": 11,
        "final_complete": False,
        "calibration_input_emitted": False,
        "database_write_performed": False,
    }
    if dict(status) != expected_status:
        raise ValueError("binding status overstates completion or activity")
    content_hash = canonical_hash(contract)
    if content_hash != EXPECTED_BINDING_CANONICAL_SHA256:
        raise ValueError("binding differs from the reviewed v2 canonical contract hash")
    if verify_repository_artifacts:
        resolver = artifact_resolver or filesystem_artifact_resolver(
            artifact_root if artifact_root is not None else REPO_ROOT
        )
        _validate_repository_artifacts(resolver)
    return {
        "valid": True,
        "contract_version": CONTRACT_VERSION,
        "factor_count": 11,
        "blocked_factor_count": 11,
        "final_complete": False,
        "content_hash": content_hash,
        "market_manifest_hash": MARKET_MANIFEST_HASH,
    }


def validate_status_artifact(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the separate v2 no-results status record and repository binding."""
    _reject_prohibited_content(payload)
    status = _require_fields(payload, _STATUS_ARTIFACT_FIELDS, "status artifact")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage3_pit_factor_binding_status_v2",
        "as_of_date": "2026-08-06",
        "owner_profile_id": OWNER_PROFILE_ID,
    }
    for field, expected in identity.items():
        if status[field] != expected:
            raise ValueError(f"status identity differs: {field}")
    binding = _require_fields(status["binding_contract"], _STATUS_BINDING_FIELDS, "binding_contract")
    if binding["path"] != CONTRACT_REPOSITORY_PATH:
        raise ValueError("status references the wrong v2 binding path")
    if binding["canonical_content_sha256"] != EXPECTED_BINDING_CANONICAL_SHA256:
        raise ValueError("status canonical binding hash differs")
    if not _HASH_PATTERN.fullmatch(str(binding["file_sha256"])):
        raise ValueError("status binding file hash is malformed")
    if _sha256_file(DEFAULT_BINDING_PATH) != binding["file_sha256"]:
        raise ValueError("status binding file hash does not match repository bytes")
    predecessor = _require_fields(
        status["predecessor_binding"], _STATUS_BINDING_FIELDS, "predecessor_binding"
    )
    if dict(predecessor) != {
        "path": PREDECESSOR_CONTRACT_REPOSITORY_PATH,
        "file_sha256": PREDECESSOR_FILE_SHA256,
        "canonical_content_sha256": PREDECESSOR_CANONICAL_SHA256,
    }:
        raise ValueError("status predecessor binding differs")
    if not DEFAULT_PREDECESSOR_BINDING_PATH.is_file():
        raise ValueError("v1 predecessor binding is missing")
    if _sha256_file(DEFAULT_PREDECESSOR_BINDING_PATH) != PREDECESSOR_FILE_SHA256:
        raise ValueError("v1 predecessor binding file hash differs")
    predecessor_payload = json.loads(
        DEFAULT_PREDECESSOR_BINDING_PATH.read_text(encoding="utf-8")
    )
    if canonical_hash(predecessor_payload) != PREDECESSOR_CANONICAL_SHA256:
        raise ValueError("v1 predecessor canonical content hash differs")
    market = _require_fields(status["market_research_seal"], _STATUS_MARKET_FIELDS, "market_research_seal")
    expected_market = {
        "manifest_key": MARKET_MANIFEST_KEY,
        "manifest_hash": MARKET_MANIFEST_HASH,
        "dataset_hash": MARKET_DATASET_HASH,
        "package_file_sha256": MARKET_PACKAGE_FILE_SHA256,
        "row_count": MARKET_ROW_COUNT,
        "status": "sealed_research_proxy_zero_authority",
        "historical_pit_authority": False,
        "retrieval_provenance_canonical_sha256": MARKET_PROVENANCE_CANONICAL_SHA256,
        "provider_retrieval_dependent": True,
    }
    if dict(market) != expected_market:
        raise ValueError("status market research seal differs")
    summary = _require_fields(status["summary"], _STATUS_SUMMARY_FIELDS, "summary")
    if dict(summary) != {
        "factor_count": 11, "admissible_factor_count": 0,
        "blocked_factor_count": 11, "final_complete": False,
    }:
        raise ValueError("status summary overstates completion")
    if status["blocked_factors"] != sorted(EXPECTED_FACTORS):
        raise ValueError("status blocked-factor list differs")
    controls = _require_fields(status["controls"], _STATUS_CONTROL_FIELDS, "controls")
    if dict(controls) != {
        "research_only": True,
        "calibration_data_accessed": False,
        "calibration_input_emitted": False,
        "database_write_performed": False,
        "preregistration_v2_modified": False,
        "preregistration_v3_produced": False,
    }:
        raise ValueError("status controls overstate authority or activity")
    return {
        "valid": True,
        "contract_content_hash": EXPECTED_BINDING_CANONICAL_SHA256,
        "blocked_factor_count": 11,
        "final_complete": False,
        "market_manifest_hash": MARKET_MANIFEST_HASH,
    }
