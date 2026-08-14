from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.fund_policy.private_execution_trust_model import PrivateExecutionTrustModelError, load_and_validate


ROOT = Path(__file__).resolve().parents[3]


def _copy(tmp_path: Path, relative: str) -> Path:
    target = tmp_path / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((ROOT / relative).read_bytes())
    return target


def test_selected_trusted_owner_model_is_valid_and_opens_no_execution_authority():
    assert load_and_validate() == {
        "valid": True,
        "trust_model": "trusted_owner_administrator",
        "anti_administrator_attestation": False,
        "independent_recomputation_required": True,
        "private_access": False,
        "result_use": False,
        "trades": False,
    }


@pytest.mark.parametrize(
    ("relative", "mutation", "message"),
    [
        ("services/api/config/fund_execution/pilot_project_owner_private_execution_trust.json", lambda doc: doc["controls"].update(anti_administrator_attestation_claimed=True), "False was expected"),
        ("services/api/config/fund_execution/pilot_project_owner_private_execution_trust.json", lambda doc: doc["controls"].update(independent_recomputation_required=False), "True was expected"),
        ("docs/fund/stage4-trusted-owner-private-execution-protocol-v1-2026-08-08.json", lambda doc: doc["authority"].update(result_use_authorized=True), "protocol authority differs"),
        ("docs/fund/stage4-trusted-owner-private-execution-protocol-v1-2026-08-08.json", lambda doc: doc["independent_recomputation_gate"].update(result_use_opens_automatically=True), "independent recomputation gate differs"),
    ],
)
def test_fail_closed_mutations(tmp_path, relative, mutation, message):
    paths = {
        name: _copy(tmp_path, name)
        for name in (
            "services/api/config/fund_execution/pilot_project_owner_private_execution_trust.json",
            "services/api/config/fund_execution/private_execution_trust.schema.json",
            "docs/fund/stage4-trusted-owner-private-execution-protocol-v1-2026-08-08.json",
            "docs/fund/stage4-private-execution-trust-boundary-owner-direction-2026-08-08.json",
            "docs/fund/stage4-private-ten-candidate-executor-construction-v5-independent-review-2026-08-08.json",
        )
    }
    document = json.loads(paths[relative].read_text())
    mutation(document)
    paths[relative].write_text(json.dumps(document, indent=2) + "\n")
    with pytest.raises(PrivateExecutionTrustModelError, match=message):
        load_and_validate(
            config_path=paths["services/api/config/fund_execution/pilot_project_owner_private_execution_trust.json"],
            schema_path=paths["services/api/config/fund_execution/private_execution_trust.schema.json"],
            protocol_path=paths["docs/fund/stage4-trusted-owner-private-execution-protocol-v1-2026-08-08.json"],
            owner_direction_path=paths["docs/fund/stage4-private-execution-trust-boundary-owner-direction-2026-08-08.json"],
            v5_review_path=paths["docs/fund/stage4-private-ten-candidate-executor-construction-v5-independent-review-2026-08-08.json"],
        )
