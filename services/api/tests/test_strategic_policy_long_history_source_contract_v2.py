import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.strategic_long_history_source_contract_v2 import (
    FALSE_AUTHORITY_FIELDS,
    IDENTITIES,
    SLEEVE_ORDER,
    STATE_ORDER,
    validate_contract,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
FUND_DOCS = REPO_ROOT / "docs" / "fund"
ARTIFACT_PATH = FUND_DOCS / "strategic-policy-long-history-source-contract-v2-2026-08-09.json"


def _load(name: str) -> dict:
    return json.loads((FUND_DOCS / name).read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _required_fields() -> tuple[str, ...]:
    return tuple(_load("strategic-policy-long-history-source-contract-v1-2026-08-09.json")["required_metadata_fields"])


def test_v2_bindings_and_contract_validate() -> None:
    payload = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    for binding in payload["bindings"].values():
        assert _sha256(REPO_ROOT / binding["path"]) == binding["sha256"]
    validate_contract(payload, _required_fields())


def test_identity_and_state_semantics_are_exact() -> None:
    payload = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    assert tuple(payload["supported_identity_granularity"]) == SLEEVE_ORDER
    assert tuple(payload["field_state_machine"]["states"]) == STATE_ORDER
    assert {
        key: value["primary_family"]
        for key, value in payload["supported_identity_granularity"].items()
    } == IDENTITIES
    assert all(
        reference["evidence_state"] == "DOCUMENTED_UNVERIFIED"
        and reference["byte_archived_and_hash_bound"] is False
        for reference in payload["official_metadata_references"]
    )


@pytest.mark.parametrize("sleeve_id", SLEEVE_ORDER)
def test_each_identity_mutation_fails(sleeve_id: str) -> None:
    payload = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    payload["supported_identity_granularity"][sleeve_id]["primary_family"] = "REBOUND"
    with pytest.raises(ValueError, match="identity changed"):
        validate_contract(payload, _required_fields())


@pytest.mark.parametrize("state", STATE_ORDER)
def test_each_state_sequence_mutation_fails(state: str) -> None:
    payload = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    payload["field_state_machine"]["states"].remove(state)
    with pytest.raises(ValueError, match="state sequence changed"):
        validate_contract(payload, _required_fields())


@pytest.mark.parametrize("field", sorted(FALSE_AUTHORITY_FIELDS))
def test_each_downstream_authority_mutation_fails(field: str) -> None:
    payload = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    payload["authority"][field] = True
    with pytest.raises(ValueError, match="downstream authority opened"):
        validate_contract(payload, _required_fields())


def test_unknown_metadata_field_and_premature_admission_fail() -> None:
    payload = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    unknown = copy.deepcopy(payload)
    unknown["per_sleeve_field_states"][SLEEVE_ORDER[0]]["overrides"]["invented"] = "SOURCE_BOUND"
    with pytest.raises(ValueError, match="unknown metadata field"):
        validate_contract(unknown, _required_fields())

    admitted = copy.deepcopy(payload)
    admitted["per_sleeve_field_states"][SLEEVE_ORDER[0]]["overall_admissibility_state"] = "ADMITTED"
    with pytest.raises(ValueError, match="premature metadata admission"):
        validate_contract(admitted, _required_fields())


def test_SP2b_cannot_reuse_rejected_v1_rules_or_open_values() -> None:
    payload = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    for field in ("v1_numeric_bounds_accepted", "v1_minimum_overlap_accepted", "economic_values_permitted"):
        mutation = copy.deepcopy(payload)
        mutation["SP2b_transferability_gate"][field] = True
        with pytest.raises(ValueError):
            validate_contract(mutation, _required_fields())
