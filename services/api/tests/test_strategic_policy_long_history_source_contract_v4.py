import copy
import json
from pathlib import Path

import pytest

from app.fund_policy.strategic_long_history_source_contract_v4 import (
    AUTHORITY_KEYS, REQUIRED_FIELDS, TRANSITIONS, validate_contract,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
ARTIFACT_PATH = REPO_ROOT / "docs" / "fund" / "strategic-policy-long-history-source-contract-v4-2026-08-09.json"


def _payload() -> dict:
    return json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))


def test_exact_v4_contract_validates() -> None:
    validate_contract(_payload(), REPO_ROOT)
    assert tuple(_payload()["required_fields"]) == REQUIRED_FIELDS
    assert _payload()["transition_enforcement"] == TRANSITIONS


def test_binding_source_or_review_substitution_fails() -> None:
    for binding in ("SP2_v3", "SP2_v3_independent_review"):
        payload = _payload()
        payload["bindings"][binding]["path"] = "docs/fund/mandate-charter-2026-08-03.md"
        with pytest.raises(ValueError, match="binding identity changed"):
            validate_contract(payload, REPO_ROOT)


@pytest.mark.parametrize("field", REQUIRED_FIELDS)
def test_caller_cannot_remove_or_replace_any_required_field(field: str) -> None:
    payload = _payload()
    payload["required_fields"].remove(field)
    with pytest.raises(ValueError, match="required fields changed"):
        validate_contract(payload, REPO_ROOT)


@pytest.mark.parametrize("rule", tuple(TRANSITIONS))
def test_transition_rule_deletion_or_rebinding_fails(rule: str) -> None:
    payload = _payload()
    payload["transition_enforcement"].pop(rule)
    with pytest.raises(ValueError, match="transition semantics changed"):
        validate_contract(payload, REPO_ROOT)

    payload = _payload()
    payload["transition_enforcement"][rule] = "REBOUND"
    with pytest.raises(ValueError, match="transition semantics changed"):
        validate_contract(payload, REPO_ROOT)


@pytest.mark.parametrize("authority", AUTHORITY_KEYS)
def test_authority_key_deletion_addition_or_opening_fails(authority: str) -> None:
    payload = _payload()
    payload["authority"].pop(authority)
    with pytest.raises(ValueError, match="authority schema changed or opened"):
        validate_contract(payload, REPO_ROOT)

    payload = _payload()
    payload["authority"][authority] = True
    with pytest.raises(ValueError, match="authority schema changed or opened"):
        validate_contract(payload, REPO_ROOT)

    payload = _payload()
    payload["authority"]["invented"] = False
    with pytest.raises(ValueError, match="authority schema changed or opened"):
        validate_contract(payload, REPO_ROOT)


def test_evidence_identity_and_claim_scope_mutations_fail() -> None:
    base = _payload()
    for evidence_id, evidence in base["claim_scoped_evidence_registry"].items():
        payload = copy.deepcopy(base)
        identity_field = "url" if "url" in evidence else "path"
        payload["claim_scoped_evidence_registry"][evidence_id][identity_field] = "REBOUND"
        with pytest.raises(ValueError, match="evidence identity changed"):
            validate_contract(payload, REPO_ROOT)

        payload = copy.deepcopy(base)
        payload["claim_scoped_evidence_registry"][evidence_id]["supported_fields"] = ["role"]
        with pytest.raises(ValueError):
            validate_contract(payload, REPO_ROOT)


def test_unrelated_field_escalation_and_review_substitution_fail() -> None:
    payload = _payload()
    v3_path = REPO_ROOT / payload["bindings"]["SP2_v3"]["path"]
    v3 = json.loads(v3_path.read_text(encoding="utf-8"))
    field = v3["authenticated_field_states"]["global_equity"]["overrides"][
        "exact_product_benchmark_name_and_version_chain"
    ]
    assert field["evidence_ids"] == ["PUBLIC_GLOBAL_EQUITY"]

    payload["claim_scoped_evidence_registry"]["PUBLIC_GLOBAL_EQUITY"]["supported_fields"] = [
        "admissibility_state"
    ]
    with pytest.raises(ValueError, match="evidence does not support field"):
        validate_contract(payload, REPO_ROOT)

    payload = _payload()
    payload["claim_scoped_evidence_registry"]["SP1_TERMINAL_REVIEW"][
        "reviews_evidence_id"
    ] = "PUBLIC_GLOBAL_EQUITY"
    with pytest.raises(ValueError, match="evidence identity changed"):
        validate_contract(payload, REPO_ROOT)
