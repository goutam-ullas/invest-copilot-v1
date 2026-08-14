"""Metadata-only validator for the results-blind private-evidence adapter contract."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
CONTRACT_PATH = REPO_ROOT / "docs/fund/stage4-private-evidence-adapter-contract-v1-2026-08-08.json"
CONTRACT_SHA256 = "5839a8644306ae66ab13e486dacc40b60b525fb1c07098975b97b3911a6348f1"


class PrivateEvidenceAdapterContractError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateEvidenceAdapterContractError(message)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_semantics(payload: Mapping[str, Any]) -> None:
    _require((payload.get("schema_version"), payload.get("artifact")) == ("1.0", "stage4_private_evidence_adapter_contract_v1"), "adapter contract identity differs")
    for binding in payload["bindings"].values():
        _require(_sha(REPO_ROOT / binding["path"]) == binding["sha256"], "public adapter binding differs")
    private = payload["private_input_identity_declared_without_read"]
    _require(private["sha256"] == "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f", "private identity differs")
    _require((private["bytes"], private["rows"]) == (63884, 182), "private shape declaration differs")
    architecture = payload["architecture"]
    _require(architecture["runtime_v3_private_helpers_imported"] is False, "private runtime helper import opened")
    _require(architecture["real_values_relabelled_as_synthetic"] is False, "real values may not be relabelled")
    _require(architecture["adapter_reader_implemented_in_v1"] is False and architecture["adapter_execution_implemented_in_v1"] is False, "metadata-only boundary opened")
    _require(all(value is False for value in payload["review_boundary"].values()), "results-blind review boundary opened")
    authority = payload["authority"]
    _require(authority["adapter_contract_declared"] is True, "adapter contract not declared")
    _require(all(value is False for key, value in authority.items() if key != "adapter_contract_declared"), "adapter or capital authority opened")


def load_and_validate() -> dict[str, Any]:
    raw = CONTRACT_PATH.read_bytes()
    _require(CONTRACT_SHA256 != "TO_BE_BOUND", "adapter contract hash not bound")
    _require(hashlib.sha256(raw).hexdigest() == CONTRACT_SHA256, "adapter contract bytes differ")
    payload = json.loads(raw.decode("ascii"))
    validate_semantics(payload)
    return {
        "valid": True,
        "metadata_only": True,
        "private_file_opened": False,
        "adapter_reader_construction_authorized": False,
        "private_evidence_consumption_authorized": False,
        "real_inference_authorized": False,
        "trades_authorized": False,
    }


__all__ = ["load_and_validate", "validate_semantics"]
