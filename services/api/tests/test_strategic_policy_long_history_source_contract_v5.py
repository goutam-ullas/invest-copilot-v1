import copy
import json
from pathlib import Path

import pytest

from app.fund_policy.strategic_long_history_source_contract_v5 import (
    ABSENT_ADMISSION, EXACT_SUPPORTED_FIELDS, SLEEVE_ORDER, validate_contract,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
ARTIFACT_PATH = REPO_ROOT / "docs" / "fund" / "strategic-policy-long-history-source-contract-v5-2026-08-09.json"


def _payload() -> dict:
    return json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))


def test_exact_v5_contract_validates() -> None:
    validate_contract(_payload(), REPO_ROOT)
    assert _payload()["field_state_corrections"] == ABSENT_ADMISSION


@pytest.mark.parametrize("evidence_id", tuple(EXACT_SUPPORTED_FIELDS))
def test_evidence_scope_cannot_broaden_narrow_or_reorder(evidence_id: str) -> None:
    base = _payload()
    original = base["exact_supported_fields"][evidence_id]
    mutations = [
        original + ["admissibility_state"],
        original[:-1],
        list(reversed(original)),
    ]
    for mutation in mutations:
        payload = copy.deepcopy(base)
        payload["exact_supported_fields"][evidence_id] = mutation
        with pytest.raises(ValueError, match="evidence claim scope changed"):
            validate_contract(payload, REPO_ROOT)


@pytest.mark.parametrize("sleeve", SLEEVE_ORDER)
def test_SP1_cannot_authenticate_SP2_admissibility(sleeve: str) -> None:
    payload = _payload()
    payload["field_state_corrections"][sleeve]["admissibility_state"] = {
        "state": "INDEPENDENTLY_REVIEWED",
        "evidence_ids": ["SP1_MATRIX", "SP1_TERMINAL_REVIEW"],
    }
    with pytest.raises(ValueError, match="admission correction changed"):
        validate_contract(payload, REPO_ROOT)


def test_binding_and_every_authority_mutation_fail() -> None:
    payload = _payload()
    payload["bindings"]["SP2_v4"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="binding semantics changed"):
        validate_contract(payload, REPO_ROOT)

    base = _payload()
    for authority in base["authority"]:
        payload = copy.deepcopy(base)
        payload["authority"][authority] = True
        with pytest.raises(ValueError, match="authority schema changed or opened"):
            validate_contract(payload, REPO_ROOT)
