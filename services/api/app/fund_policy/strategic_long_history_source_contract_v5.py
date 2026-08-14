from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.fund_policy.strategic_long_history_source_contract_v4 import (
    AUTHORITY_KEYS,
    REQUIRED_FIELDS,
    _validate_claim_scoped_field,
    validate_contract as validate_v4,
)


SLEEVE_ORDER = (
    "cash_EUR_overnight", "global_equity", "nominal_EUR_government_bonds",
    "EUR_inflation_linked_bonds", "physical_gold", "broad_commodities",
)
EXACT_SUPPORTED_FIELDS = {
    "SP1_MATRIX": ("sleeve_id", "exact_owner_instrument_id", "native_currency"),
    "SP1_TERMINAL_REVIEW": ("sleeve_id", "exact_owner_instrument_id", "native_currency"),
    "PUBLIC_CASH": ("exact_product_benchmark_name_and_version_chain", "provider_and_identifier", "return_type_and_distribution_reinvestment", "methodology_versions_and_effective_dates"),
    "PUBLIC_GLOBAL_EQUITY": ("exact_product_benchmark_name_and_version_chain", "provider_and_identifier"),
    "PUBLIC_NOMINAL_BONDS": ("exact_product_benchmark_name_and_version_chain", "provider_and_identifier"),
    "PUBLIC_INFLATION_BONDS": ("exact_product_benchmark_name_and_version_chain", "provider_and_identifier"),
    "PUBLIC_GOLD": ("exact_product_benchmark_name_and_version_chain", "provider_and_identifier"),
    "PUBLIC_COMMODITIES": ("exact_product_benchmark_name_and_version_chain", "provider_and_identifier", "return_type_and_distribution_reinvestment"),
}
ABSENT_ADMISSION = {sleeve: {"admissibility_state": {"state": "ABSENT", "evidence_ids": []}} for sleeve in SLEEVE_ORDER}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_contract(payload: Mapping[str, Any], repo_root: Path) -> None:
    if payload.get("artifact") != "strategic_policy_long_history_source_contract_v5":
        raise ValueError("unexpected artifact")
    expected_bindings = {
        "SP2_v4": ("docs/fund/strategic-policy-long-history-source-contract-v4-2026-08-09.json", "1b2a98b93d9b592932fbf986bcd5ff9a54fbb194248378798efe37e686b15136"),
        "SP2_v4_independent_review": ("docs/fund/strategic-policy-long-history-source-contract-v4-independent-review-2026-08-09.json", "cf74349050c8768eba1399b7cb0a872b7de37ecc76c8e65a0e4d0bc7b153f5bc"),
    }
    observed_bindings = {key: (value["path"], value["sha256"]) for key, value in payload["bindings"].items()}
    if observed_bindings != expected_bindings:
        raise ValueError("binding semantics changed")
    for path, expected_hash in expected_bindings.values():
        if _sha256(repo_root / path) != expected_hash:
            raise ValueError("binding hash mismatch")

    observed_scopes = {key: tuple(value) for key, value in payload["exact_supported_fields"].items()}
    if observed_scopes != EXACT_SUPPORTED_FIELDS:
        raise ValueError("evidence claim scope changed")
    if payload["field_state_corrections"] != ABSENT_ADMISSION:
        raise ValueError("admission correction changed")
    if tuple(payload["authority"]) != AUTHORITY_KEYS or any(payload["authority"].values()):
        raise ValueError("authority schema changed or opened")

    v4 = json.loads((repo_root / payload["bindings"]["SP2_v4"]["path"]).read_text(encoding="utf-8"))
    validate_v4(v4, repo_root)
    v3 = json.loads((repo_root / v4["bindings"]["SP2_v3"]["path"]).read_text(encoding="utf-8"))
    registry = copy.deepcopy(v4["claim_scoped_evidence_registry"])
    for evidence_id, supported_fields in EXACT_SUPPORTED_FIELDS.items():
        registry[evidence_id]["supported_fields"] = list(supported_fields)

    for sleeve, state_map in v3["authenticated_field_states"].items():
        effective_overrides = copy.deepcopy(state_map["overrides"])
        effective_overrides.update(ABSENT_ADMISSION[sleeve])
        for field in REQUIRED_FIELDS:
            state_payload = effective_overrides.get(field, state_map["default"])
            _validate_claim_scoped_field(field, state_payload, registry)
        if state_map["overall_admissibility_state"] != "UNRESOLVED_METADATA":
            raise ValueError("premature overall admission")
