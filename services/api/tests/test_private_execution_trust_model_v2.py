from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.private_execution_trust_model import PrivateExecutionTrustModelError
from app.fund_policy.private_execution_trust_model_v2 import load_and_validate


ROOT = Path(__file__).resolve().parents[3]
RELATIVES = {
    "config": "services/api/config/fund_execution/pilot_project_owner_private_execution_trust.json",
    "schema": "services/api/config/fund_execution/private_execution_trust.schema.json",
    "protocol": "docs/fund/stage4-trusted-owner-private-execution-protocol-v1-2026-08-08.json",
    "direction": "docs/fund/stage4-private-execution-trust-boundary-owner-direction-2026-08-08.json",
    "review": "docs/fund/stage4-private-ten-candidate-executor-construction-v5-independent-review-2026-08-08.json",
}


def _fixture(tmp_path: Path) -> dict[str, Path]:
    paths = {}
    for key, relative in RELATIVES.items():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / relative).read_bytes())
        paths[key] = target
    return paths


def _validate(paths: dict[str, Path]):
    return load_and_validate(config_path=paths["config"], schema_path=paths["schema"], protocol_path=paths["protocol"], owner_direction_path=paths["direction"], v5_review_path=paths["review"])


def _mutate(path: Path, operation) -> None:
    payload = json.loads(path.read_text())
    operation(payload)
    path.write_text(json.dumps(payload, indent=2) + "\n")


def test_frozen_v2_validation_accepts_only_option_a_closed_protocol():
    result = load_and_validate()
    assert result["trust_model"] == "trusted_owner_administrator"
    assert result["independent_recomputation_required"] is True
    assert result["private_access"] is result["result_use"] is result["trades"] is False


@pytest.mark.parametrize("authority_key", [
    "private_path_access_authorized",
    "private_evidence_consumption_authorized",
    "real_execution_or_inference_authorized",
    "result_use_authorized",
    "candidate_selection_or_Pareto_authorized",
    "allocation_capital_orders_or_trades_authorized",
])
def test_every_missing_authority_closure_fails(tmp_path, authority_key):
    paths = _fixture(tmp_path)
    _mutate(paths["protocol"], lambda doc: doc["authority"].pop(authority_key))
    with pytest.raises(PrivateExecutionTrustModelError):
        _validate(paths)


def test_missing_recomputation_checks_fails(tmp_path):
    paths = _fixture(tmp_path)
    _mutate(paths["protocol"], lambda doc: doc["independent_recomputation_gate"].pop("required_checks"))
    with pytest.raises(PrivateExecutionTrustModelError):
        _validate(paths)


def test_additional_authority_field_fails(tmp_path):
    paths = _fixture(tmp_path)
    _mutate(paths["protocol"], lambda doc: doc["authority"].update(unreviewed_authority=False))
    with pytest.raises(PrivateExecutionTrustModelError):
        _validate(paths)


def test_coordinated_owner_direction_and_protocol_rebinding_fails(tmp_path):
    paths = _fixture(tmp_path)
    _mutate(paths["direction"], lambda doc: doc["decision"].update(independent_recomputation_before_result_use_required=False))
    new_hash = hashlib.sha256(paths["direction"].read_bytes()).hexdigest()
    _mutate(paths["protocol"], lambda doc: doc["bindings"]["owner_direction"].update(sha256=new_hash))
    with pytest.raises(PrivateExecutionTrustModelError):
        _validate(paths)


def test_modified_v5_rejection_fails_even_if_disposition_remains_rejected(tmp_path):
    paths = _fixture(tmp_path)
    _mutate(paths["review"], lambda doc: doc.update(review_scope="weakened"))
    with pytest.raises(PrivateExecutionTrustModelError):
        _validate(paths)
