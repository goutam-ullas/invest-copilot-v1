"""Exact metadata-only validator for private-evidence adapter contract v2."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
CONTRACT_PATH = REPO_ROOT / "docs/fund/stage4-private-evidence-adapter-contract-v2-2026-08-08.json"
CONTRACT_SHA256 = "0d8ebcc43d4d4a567a01e7ad6e797b6d7cfb7807e47da05b2ebcd8b604f5affb"


class PrivateEvidenceAdapterContractV2Error(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateEvidenceAdapterContractV2Error(message)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_semantics(payload: Mapping[str, Any]) -> None:
    canonical = json.loads(CONTRACT_PATH.read_text(encoding="ascii"))
    _require(payload == canonical, "v2 semantic payload differs from exact canonical contract")
    _require((payload["schema_version"], payload["artifact"]) == ("2.0", "stage4_private_evidence_adapter_contract_v2"), "v2 identity differs")
    for binding in payload["bindings"].values():
        _require(_sha(REPO_ROOT / binding["path"]) == binding["sha256"], "v2 public binding differs")
    successor = payload["normative_successor_requirements"]
    _require(all(successor[key] is True for key in successor if key.startswith("must_") or key.endswith("private_path")), "normative successor restriction differs")
    reader = payload["future_single_buffer_reader_protocol"]
    _require(reader["single_immutable_byte_buffer_read"] is True and reader["parse_only_the_same_verified_buffer"] is True and reader["no_check_use_second_read"] is True, "single-buffer protocol differs")
    _require(reader["any_read_identity_parse_validation_or_kernel_failure"] == "abstain_no_partial_output", "failure protocol differs")
    _require(all(value is False for value in payload["current_review_boundary"].values()), "results-blind boundary opened")
    authority = payload["authority"]
    _require(authority["contract_declared"] is True and authority["reader_and_authority_neutral_kernel_construction_authorized_after_clean_review"] is True, "construction-only authority differs")
    _require(all(value is False for key, value in authority.items() if key not in {"contract_declared", "reader_and_authority_neutral_kernel_construction_authorized_after_clean_review"}), "private or capital authority opened")


def load_and_validate() -> dict[str, Any]:
    raw = CONTRACT_PATH.read_bytes()
    _require(CONTRACT_SHA256 != "TO_BE_BOUND", "v2 contract hash not bound")
    _require(hashlib.sha256(raw).hexdigest() == CONTRACT_SHA256, "v2 contract bytes differ")
    payload = json.loads(raw.decode("ascii"))
    _validate_semantics(payload)
    return {"valid": True, "metadata_only": True, "successor_construction_after_clean_review": True, "private_path_access": False, "private_evidence_consumption": False, "real_inference": False, "trades": False}


__all__ = ["load_and_validate"]
