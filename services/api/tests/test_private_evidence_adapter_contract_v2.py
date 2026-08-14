from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import private_evidence_adapter_contract_v2 as adapter


def _payload():
    return json.loads(adapter.CONTRACT_PATH.read_text(encoding="ascii"))


def test_v2_exact_contract_authorizes_construction_only_after_clean_review():
    assert adapter.load_and_validate() == {"valid": True, "metadata_only": True, "successor_construction_after_clean_review": True, "private_path_access": False, "private_evidence_consumption": False, "real_inference": False, "trades": False}
    assert adapter.__all__ == ["load_and_validate"]


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p["frozen_private_identity_declared_without_access"].update(path="other.csv"),
        lambda p: p["future_exact_csv_contract"].update(header=[]),
        lambda p: p["normative_successor_requirements"].update(must_not_import_runtime_v3_private_helpers=False),
        lambda p: p["normative_successor_requirements"].update(supported_future_entrypoint="unsafe"),
        lambda p: p["future_single_buffer_reader_protocol"].update(no_check_use_second_read=False),
        lambda p: p["authority"].update(private_evidence_consumption_authorized=True),
    ],
)
def test_v2_private_validator_rejects_every_critical_semantic_mutation(mutation):
    payload = copy.deepcopy(_payload())
    mutation(payload)
    with pytest.raises(adapter.PrivateEvidenceAdapterContractV2Error):
        adapter._validate_semantics(payload)


def test_v2_freezes_anchor_chain_csv_grammar_and_single_buffer_protocol():
    payload = _payload()
    csv_contract = payload["future_exact_csv_contract"]
    assert csv_contract["rows"] == 182
    assert "each_next_prior_equals_previous_current" in csv_contract["anchor_chain"]
    assert csv_contract["terminal_newline"] == "exactly_one_required"
    reader = payload["future_single_buffer_reader_protocol"]
    assert reader["single_immutable_byte_buffer_read"] is True
    assert reader["parse_only_the_same_verified_buffer"] is True
    assert reader["any_read_identity_parse_validation_or_kernel_failure"] == "abstain_no_partial_output"


def test_v2_current_review_remains_results_blind_and_private_closed():
    payload = _payload()
    assert all(value is False for value in payload["current_review_boundary"].values())
    assert payload["authority"]["reader_and_authority_neutral_kernel_construction_authorized_after_clean_review"] is True
    assert payload["authority"]["private_path_access_during_construction_authorized"] is False
    assert payload["authority"]["private_evidence_consumption_authorized"] is False
