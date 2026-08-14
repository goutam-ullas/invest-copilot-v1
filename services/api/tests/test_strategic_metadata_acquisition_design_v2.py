from __future__ import annotations

import copy
import hashlib
import inspect
import json

import pytest

from app.fund_policy.strategic_metadata_acquisition_design_v2 import (
    DEFAULT_PATH, EXPECTED_CANONICAL_SHA256, EXPECTED_FILE_SHA256, TARGET_IDS,
    load_and_validate_design_v2, validate_design_v2,
)


def _payload() -> dict:
    return json.loads(DEFAULT_PATH.read_text())


def test_exact_v2_design_validates_with_all_current_authority_closed() -> None:
    assert hashlib.sha256(DEFAULT_PATH.read_bytes()).hexdigest() == EXPECTED_FILE_SHA256
    result = load_and_validate_design_v2()
    assert result == {
        "valid": True, "results_blind": True, "target_count": 6,
        "external_entitlement_reads_authorized": False,
        "implementation_authorized": False, "run_authorized": False,
        "content_hash": EXPECTED_CANONICAL_SHA256,
    }


def test_governance_loader_has_no_binding_bypass() -> None:
    assert "verify_repository_bindings" not in inspect.signature(validate_design_v2).parameters
    assert "verify_repository_bindings" not in inspect.signature(load_and_validate_design_v2).parameters


@pytest.mark.parametrize(
    ("field", "replacement"),
    [("schema_version", ""), ("artifact", "x"), ("as_of_date", None),
     ("owner_profile_id", "other"), ("status", "accepted"), ("purpose", "x"),
     ("run_id", "other-run")],
)
def test_every_governance_identity_mutation_fails(field: str, replacement) -> None:
    payload = _payload()
    payload[field] = replacement
    with pytest.raises(ValueError, match="exact design"):
        validate_design_v2(payload)


def test_top_level_addition_or_deletion_fails() -> None:
    payload = _payload()
    payload["extra"] = False
    with pytest.raises(ValueError):
        validate_design_v2(payload)
    payload = _payload()
    payload.pop("failure_classes")
    with pytest.raises(ValueError):
        validate_design_v2(payload)


@pytest.mark.parametrize("target_id", TARGET_IDS)
def test_target_URL_identity_field_or_content_type_mutation_fails(target_id: str) -> None:
    index = TARGET_IDS.index(target_id)
    for mutate in (
        lambda target: target.update(exact_URL=target["exact_URL"] + "?x=1"),
        lambda target: target.update(ISIN="XX0000000000"),
        lambda target: target.update(benchmark_identity="substitute"),
        lambda target: target["allowed_fields"].append("price"),
        lambda target: target["content_types"].append("application/json"),
    ):
        payload = copy.deepcopy(_payload())
        mutate(payload["targets"][index])
        with pytest.raises(ValueError):
            validate_design_v2(payload)


@pytest.mark.parametrize("section", [
    "scope_reduction", "transport_contract", "identity_gate", "value_blind_parser_contract",
    "durability_contract", "output_contract", "failure_classes",
    "requested_future_owner_authority",
])
def test_each_operational_contract_mutation_fails(section: str) -> None:
    payload = _payload()
    value = payload[section]
    if isinstance(value, list):
        value.append("extra")
    else:
        value["extra"] = False
    with pytest.raises(ValueError):
        validate_design_v2(payload)


@pytest.mark.parametrize("authority", tuple(_payload()["authority"]))
def test_each_current_authority_opening_fails(authority: str) -> None:
    payload = _payload()
    payload["authority"][authority] = True
    with pytest.raises(ValueError):
        validate_design_v2(payload)


def test_external_entitlement_and_value_access_remain_false() -> None:
    payload = _payload()
    assert payload["scope_reduction"] == {
        "repository_governance_metadata_read": True,
        "FMP_API_or_account_read": False,
        "IBKR_API_or_gateway_read": False,
        "Neon_query_or_database_read": False,
        "reason": "external_entitlement_reads_require_separate_exact_request_contracts_and_are_not_needed_for_the_six_public_document_attempts",
    }
    assert payload["transport_contract"]["redirects_permitted"] == 0
    assert payload["value_blind_parser_contract"][
        "observation_date_value_price_NAV_return_index_level_yield_distribution_FX_series_or_portfolio_value"
    ] is False
    assert all(value is False for value in payload["authority"].values())
