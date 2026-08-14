import copy
import json
from pathlib import Path

import pytest

from app.fund_policy.strategic_long_history_source_contract_v3 import (
    IDENTITIES, OFFICIAL_REFERENCES, PUBLIC_URLS, SLEEVE_ORDER, SP2B_REQUIREMENTS,
    validate_contract,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
FUND_DOCS = REPO_ROOT / "docs" / "fund"


def _load(name: str) -> dict:
    return json.loads((FUND_DOCS / name).read_text(encoding="utf-8"))


def _payload() -> dict:
    return _load("strategic-policy-long-history-source-contract-v3-2026-08-09.json")


def _required_fields() -> tuple[str, ...]:
    return tuple(_load("strategic-policy-long-history-source-contract-v1-2026-08-09.json")["required_metadata_fields"])


def test_exact_contract_validates() -> None:
    validate_contract(_payload(), _required_fields(), REPO_ROOT)


@pytest.mark.parametrize("sleeve", SLEEVE_ORDER)
@pytest.mark.parametrize("field", ("primary_family", "exact_identifier", "return_variant"))
def test_every_identity_semantic_mutation_fails(sleeve: str, field: str) -> None:
    payload = _payload()
    payload["supported_identity_granularity"][sleeve][field] = "REBOUND"
    with pytest.raises(ValueError, match="identity semantics changed"):
        validate_contract(payload, _required_fields(), REPO_ROOT)


@pytest.mark.parametrize("sleeve", SLEEVE_ORDER)
@pytest.mark.parametrize("field", ("evidence_id", "supported_identity", "unsupported_claims"))
def test_every_official_reference_semantic_mutation_fails(sleeve: str, field: str) -> None:
    payload = _payload()
    if field == "unsupported_claims":
        current = payload["official_reference_semantics"][sleeve][field]
        payload["official_reference_semantics"][sleeve][field] = ["REBOUND"] if not current else []
    else:
        payload["official_reference_semantics"][sleeve][field] = "REBOUND"
    with pytest.raises(ValueError, match="official reference semantics changed"):
        validate_contract(payload, _required_fields(), REPO_ROOT)


@pytest.mark.parametrize("evidence_id", tuple(PUBLIC_URLS))
def test_every_public_URL_or_byte_binding_overclaim_fails(evidence_id: str) -> None:
    payload = _payload()
    payload["evidence_registry"][evidence_id]["url"] = "https://example.invalid/rebound"
    with pytest.raises(ValueError, match="public reference URL semantics changed"):
        validate_contract(payload, _required_fields(), REPO_ROOT)

    payload = _payload()
    payload["evidence_registry"][evidence_id]["maximum_supported_state"] = "SOURCE_BOUND"
    with pytest.raises(ValueError, match="public evidence overclaim"):
        validate_contract(payload, _required_fields(), REPO_ROOT)


def test_source_hash_and_authenticated_review_pair_mutations_fail() -> None:
    payload = _payload()
    payload["evidence_registry"]["SP1_MATRIX"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="evidence hash mismatch"):
        validate_contract(payload, _required_fields(), REPO_ROOT)

    payload = _payload()
    field = payload["authenticated_field_states"][SLEEVE_ORDER[0]]["overrides"]["sleeve_id"]
    field["evidence_ids"].remove("SP1_MATRIX")
    with pytest.raises(ValueError, match="authenticated source-review pair"):
        validate_contract(payload, _required_fields(), REPO_ROOT)


@pytest.mark.parametrize("requirement", SP2B_REQUIREMENTS)
def test_every_SP2b_prerequisite_removal_fails(requirement: str) -> None:
    payload = _payload()
    payload["SP2b_required_before_any_value_access"].remove(requirement)
    with pytest.raises(ValueError, match="SP2b prerequisite semantics changed"):
        validate_contract(payload, _required_fields(), REPO_ROOT)


def test_public_reference_cannot_authenticate_reviewed_field() -> None:
    payload = _payload()
    field = payload["authenticated_field_states"][SLEEVE_ORDER[0]]["overrides"]["sleeve_id"]
    field["evidence_ids"] = ["PUBLIC_CASH"]
    with pytest.raises(ValueError):
        validate_contract(payload, _required_fields(), REPO_ROOT)


def test_unknown_field_premature_admission_and_each_authority_fail() -> None:
    payload = _payload()
    payload["authenticated_field_states"][SLEEVE_ORDER[0]]["overrides"]["invented"] = {
        "state": "ABSENT", "evidence_ids": []
    }
    with pytest.raises(ValueError, match="unknown field"):
        validate_contract(payload, _required_fields(), REPO_ROOT)

    payload = _payload()
    payload["authenticated_field_states"][SLEEVE_ORDER[0]]["overall_admissibility_state"] = "ADMITTED"
    with pytest.raises(ValueError, match="premature metadata admission"):
        validate_contract(payload, _required_fields(), REPO_ROOT)

    base = _payload()
    for authority in base["authority"]:
        payload = copy.deepcopy(base)
        payload["authority"][authority] = True
        with pytest.raises(ValueError, match="authority opened"):
            validate_contract(payload, _required_fields(), REPO_ROOT)


def test_expected_identity_constants_match_contract() -> None:
    observed = {
        sleeve: (value["primary_family"], value["exact_identifier"], value["return_variant"])
        for sleeve, value in _payload()["supported_identity_granularity"].items()
    }
    assert observed == IDENTITIES
    observed_references = {
        sleeve: (value["evidence_id"], value["supported_identity"], tuple(value["unsupported_claims"]))
        for sleeve, value in _payload()["official_reference_semantics"].items()
    }
    assert observed_references == OFFICIAL_REFERENCES
