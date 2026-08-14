#!/usr/bin/env python3
"""Fresh V2 namespace for the repaired canonical strategic panel validation."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sys
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import validate_canonical_strategic_private_panel_v1 as runner  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
OWNER_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"


_SETTING_NAMES = (
    "RUN_STATE", "PUBLIC_RECEIPT", "RUN_STATE_ARTIFACT", "PUBLIC_RECEIPT_ARTIFACT",
    "IMPLEMENTATION_REVIEW_ARTIFACT", "CONTRACT", "CONTRACT_SHA256", "CONTRACT_REVIEW",
    "CONTRACT_REVIEW_SHA256", "IMPLEMENTATION_REVIEW", "IMPLEMENTATION_PATHS", "GOVERNANCE",
)


def _successor_settings() -> dict[str, object]:
    implementation_paths = (
        ROOT / "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py",
        ROOT / "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
        ROOT / "services/api/scripts/validate_canonical_strategic_private_panel_v1.py",
        Path(__file__).resolve(),
        ROOT / "services/api/tests/test_canonical_strategic_private_panel_validation_runner_v1.py",
        ROOT / "services/api/tests/test_canonical_strategic_private_panel_validation_runner_v2.py",
    )
    governance = (
        (ROOT / runner.adapter.CONTRACT[0], runner.adapter.CONTRACT[1]),
        (ROOT / runner.adapter.CONTRACT_REVIEW[0], runner.adapter.CONTRACT_REVIEW[1]),
        (
            ROOT / "docs/fund/canonical-strategic-private-panel-adapter-v3-implementation-independent-review-2026-08-11.json",
            "d5b68ff623ae41fa59268079a51f5e8ecca988cda20e1f210719630c7a2ace10",
        ),
        (
            ROOT / "docs/fund/canonical-strategic-private-panel-validation-runner-contract-v2-remediation-2026-08-11.json",
            "ac13cc675413d784543d2f4534055a44b305a81b66a7cb5e7ed18c3452ccb375",
        ),
        (
            ROOT / "docs/fund/canonical-strategic-private-panel-validation-runner-contract-v2-independent-review-2026-08-11.json",
            "d7ac123bd7c77adc8adf47ea45f6564765d38baf97b9c4d36ec02ac301ea062f",
        ),
        (
            ROOT / "docs/fund/canonical-strategic-private-panel-validation-v1-public-receipt-2026-08-11.json",
            "cd40664125fbe20fb491b367a14c13542c692d44a1ec9e1d0636bded174207d9",
        ),
    )
    return {
        "RUN_STATE": OWNER_ROOT / "canonical-strategic-private-panel-validation-v2.run-state.json",
        "PUBLIC_RECEIPT": ROOT / "docs/fund/canonical-strategic-private-panel-validation-v2-public-receipt-2026-08-11.json",
        "RUN_STATE_ARTIFACT": "canonical_strategic_private_panel_validation_v2_run_state",
        "PUBLIC_RECEIPT_ARTIFACT": "canonical_strategic_private_panel_validation_v2_public_receipt",
        "IMPLEMENTATION_REVIEW_ARTIFACT": "canonical_strategic_private_panel_validation_runner_v2_implementation_independent_review",
        "CONTRACT": ROOT / "docs/fund/canonical-strategic-private-panel-validation-runner-contract-v3-successor-2026-08-11.json",
        "CONTRACT_SHA256": "2fd7c38cf91485aa5f2fb631471c98ba81fa5af563008b6ede2aec4a0d03aafe",
        "CONTRACT_REVIEW": ROOT / "docs/fund/canonical-strategic-private-panel-validation-runner-contract-v3-independent-review-2026-08-11.json",
        "CONTRACT_REVIEW_SHA256": "5f4093f5ab9ddfeb2ba15fac4cc0dbbca7576830049c8e103790a0c9af613854",
        "IMPLEMENTATION_REVIEW": ROOT / "docs/fund/canonical-strategic-private-panel-validation-runner-v2-implementation-independent-review-2026-08-11.json",
        "IMPLEMENTATION_PATHS": implementation_paths,
        "GOVERNANCE": governance,
    }


@contextmanager
def configured() -> Iterator[None]:
    previous = {name: getattr(runner, name) for name in _SETTING_NAMES}
    try:
        for name, value in _successor_settings().items():
            setattr(runner, name, value)
        yield
    finally:
        for name, value in previous.items():
            setattr(runner, name, value)


def main() -> int:
    with configured():
        return runner.main()


if __name__ == "__main__":
    raise SystemExit(main())
