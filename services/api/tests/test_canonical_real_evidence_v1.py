from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import json

import pytest

from app.fund_policy import canonical_real_evidence_v1 as policy


def _month_anchors(count: int) -> list[date]:
    values = []
    year, month = 2015, 1
    for _ in range(count):
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        values.append(date(next_year, next_month, 1) - timedelta(days=1))
        year, month = next_year, next_month
    return values


def test_contract_is_exact_and_opens_no_inference_authority():
    contract = policy.load_and_validate_contract()
    assert contract["authority"]["canonical_private_input_construction_authorized"] is True
    assert contract["authority"]["real_evidence_consumption_for_inference_authorized"] is False
    assert contract["authority"]["trades_authorized"] is False


def test_joint_panel_translation_returns_and_forward_prior_are_deterministic():
    dates = _month_anchors(63)
    sources = {}
    for sleeve_index, sleeve in enumerate(policy.SLEEVE_ORDER):
        sources[sleeve] = {
            observed: Decimal(100 + sleeve_index) + Decimal(index)
            for index, observed in enumerate(dates)
        }
    fx = {observed: Decimal("2") for observed in dates}
    first = policy.build_joint_evidence(sources, fx)
    second = policy.build_joint_evidence(sources, fx)
    assert first == second
    assert len(first["return_rows"]) == 62
    assert len(first["forward_prior_ledger"]) == 2
    assert first["level_rows"][0]["global_public_equity"] == "50"
    assert first["forward_prior_ledger"][0]["prior_row_count"] == 60
    assert len(first["replay"]["return_rows_sha256"]) == 64


def test_nonconsecutive_months_are_abstained_not_bridged():
    dates = _month_anchors(3)
    dates.pop(1)
    sources = {
        sleeve: {observed: Decimal(100 + index) for index, observed in enumerate(dates)}
        for sleeve in policy.SLEEVE_ORDER
    }
    result = policy.build_joint_evidence(sources, {observed: Decimal(1) for observed in dates})
    assert result["return_rows"] == []
    assert result["abstentions"][0]["reason"] == "nonconsecutive_joint_anchor_months"


def test_malformed_level_data_fails_closed():
    with pytest.raises(ValueError, match="schema"):
        policy.parse_level_csv(b"date,close\n2020-01-01,1\n")
    with pytest.raises(ValueError, match="duplicate"):
        policy.parse_level_csv(b"date,value\n2020-01-01,1\n2020-01-01,2\n")
    with pytest.raises(ValueError, match="finite and positive"):
        policy.parse_level_csv(b"date,value\n2020-01-01,NaN\n")


def test_downstream_authority_mutation_is_rejected():
    payload = json.loads(policy.DEFAULT_CONTRACT_PATH.read_text(encoding="ascii"))
    payload["authority"]["optimizer_execution_authorized"] = True
    changed = json.dumps(payload, sort_keys=True).encode("ascii")
    assert policy._sha256(changed) != policy.CONTRACT_SHA256
