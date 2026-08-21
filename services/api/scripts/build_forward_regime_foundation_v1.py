#!/usr/bin/env python3
"""Build the public F8.0 foundation contract and readable receipt."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.fund_policy.forward_regime_foundation_v1 import (  # noqa: E402
    build_foundation_contract,
    validate_foundation_contract,
)


SOURCES = {
    "master_plan_v11": ROOT / "docs/fund/master-plan-v11-forward-expectations-and-regime-paths-2026-08-20.md",
    "frontier_kit_v9": ROOT / "docs/fund/v9-frontier-convergence-kit-v1-2026-08-15.json",
    "scenario_contract_d6": ROOT / "docs/fund/d6-base-scenario-assumption-contract-v1-2026-08-15.json",
    "pmo1_terminal_disposition": ROOT / "docs/fund/pmo1-science-v2-master-plan-disposition-2026-08-14.json",
}
JSON_OUTPUT = ROOT / "docs/fund/f8-forward-expectations-regime-paths-foundation-v1-2026-08-20.json"
MD_OUTPUT = ROOT / "docs/fund/f8-forward-expectations-regime-paths-foundation-v1-2026-08-20.md"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    contract = build_foundation_contract({key: _sha256(path) for key, path in SOURCES.items()})
    validate_foundation_contract(contract)
    encoded = (json.dumps(contract, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    JSON_OUTPUT.write_bytes(encoded)
    contract_hash = hashlib.sha256(encoded).hexdigest()
    MD_OUTPUT.write_text(
        "\n".join([
            "# F8 Forward Expectations And Regime Paths: Foundation V1",
            "",
            "**Status:** research foundation complete; no economic-value access or model fitting",
            f"**Contract SHA-256:** `{contract_hash}`",
            "**Authority:** no selection, tactical tilts, allocation, deployment, orders, or trades",
            "",
            "## What Is Now Frozen",
            "",
            "- Six core economic states, two liquidity overlays, and two policy overlays form 24 exact joint states.",
            "- The horizon is ten years in forty quarterly steps across the unchanged R04-R16 frontier.",
            "- Structural sleeve-return decompositions, baselines, validation tests, outputs, and fallback behavior are fixed.",
            "- The taxonomy cannot be changed after conditional returns or portfolio outcomes are seen.",
            "",
            "## What This Does Not Yet Claim",
            "",
            "No current regime probability, transition probability, expected return, likely-performance range, or preferred frontier point has been estimated. F8.1 next admits sources and reconciles return conventions; F8.2 then builds the unconditional structural expectations before any conditional regime model is fitted.",
            "",
            "## Fail-Safe",
            "",
            "The regime layer must beat climatology and the unconditional structural model out of sample. If it does not, the fund keeps the unconditional forward ranges and named stress cases, and makes no regime-conditioned claim.",
            "",
        ]),
        encoding="ascii",
    )
    print(json.dumps({
        "contract": str(JSON_OUTPUT.relative_to(ROOT)),
        "contract_sha256": contract_hash,
        "joint_state_count": len(contract["joint_states"]),
        "status": contract["status"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
