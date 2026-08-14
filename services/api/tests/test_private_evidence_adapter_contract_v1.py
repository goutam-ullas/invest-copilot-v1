from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import private_evidence_adapter_contract_v1 as adapter


def _payload():
    return json.loads(adapter.CONTRACT_PATH.read_text(encoding="ascii"))


def test_metadata_only_adapter_contract_is_exactly_bound_and_closed():
    assert adapter.load_and_validate() == {
        "valid": True,
        "metadata_only": True,
        "private_file_opened": False,
        "adapter_reader_construction_authorized": False,
        "private_evidence_consumption_authorized": False,
        "real_inference_authorized": False,
        "trades_authorized": False,
    }


def test_contract_binds_exact_private_identity_without_opening_it():
    payload = _payload()
    identity = payload["private_input_identity_declared_without_read"]
    assert identity["rows"] == 182
    assert identity["sha256"] == "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"
    assert all(value is False for value in payload["review_boundary"].values())


def test_contract_forbids_relabelling_and_private_runtime_helper_imports():
    payload = _payload()
    assert payload["architecture"]["real_values_relabelled_as_synthetic"] is False
    assert payload["architecture"]["runtime_v3_private_helpers_imported"] is False
    assert payload["architecture"]["adapter_reader_implemented_in_v1"] is False


@pytest.mark.parametrize(
    ("section", "key"),
    [
        ("review_boundary", "private_file_open_or_stat"),
        ("authority", "adapter_reader_construction_authorized"),
        ("authority", "private_evidence_consumption_authorized"),
        ("authority", "real_runtime_execution_or_inference_authorized"),
        ("authority", "trades_authorized"),
    ],
)
def test_contract_rejects_opened_authority(section, key):
    payload = copy.deepcopy(_payload())
    payload[section][key] = True
    with pytest.raises(adapter.PrivateEvidenceAdapterContractError):
        adapter.validate_semantics(payload)


def test_contract_rejects_changed_private_identity_or_public_binding(monkeypatch):
    payload = copy.deepcopy(_payload())
    payload["private_input_identity_declared_without_read"]["sha256"] = "0" * 64
    with pytest.raises(adapter.PrivateEvidenceAdapterContractError):
        adapter.validate_semantics(payload)

    monkeypatch.setattr(adapter, "CONTRACT_SHA256", "0" * 64)
    with pytest.raises(adapter.PrivateEvidenceAdapterContractError, match="bytes differ"):
        adapter.load_and_validate()
