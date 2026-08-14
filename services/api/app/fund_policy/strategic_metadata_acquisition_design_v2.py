"""Exact validator for the remediated SP2a metadata acquisition design."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.fund_policy.strategic_metadata_acquisition_design_v1 import validate_design as validate_v1


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-design-v2-2026-08-09.json"
EXPECTED_FILE_SHA256 = "1f0fa10491e08703139952b60a53071723d25d1fa030508495af4649a9d39f21"
EXPECTED_CANONICAL_SHA256 = "5bb528e42d69cb20a23275ebe120af0a61587da1ef82e9c8f886c49f07bd547f"
EXPECTED_BINDINGS = {
    "v1_design": ("docs/fund/strategic-policy-metadata-acquisition-design-v1-2026-08-09.json", "c293d5309ed90e1a009652296dc03e8edae3cf96ca0827cb79dd7278e88d5d79"),
    "v1_validator": ("services/api/app/fund_policy/strategic_metadata_acquisition_design_v1.py", "a3c702e015d9cc08b5df40d794204b159304834391f298a8f7151e42380bd710"),
    "v1_tests": ("services/api/tests/test_strategic_metadata_acquisition_design_v1.py", "ef1de829cd08bcb7a7f9ef6b5bdd2cb10f163de73204946d8307d686fa3bd930"),
    "v1_independent_review": ("docs/fund/strategic-policy-metadata-acquisition-design-v1-independent-review-2026-08-09.json", "8626cfd04a1c5fa81478af9adf2d60e0e1d9c565f9afbe831c20b651b2bda30b"),
    "accepted_SP2a_schema": ("docs/fund/strategic-policy-long-history-source-contract-v5-2026-08-09.json", "026e6259e43835d27a94da4cdb100030ba25d8b42a14a4fc82bd875bd16c0e44"),
    "metadata_gap_result": ("docs/fund/strategic-policy-long-history-metadata-gap-reconciliation-v1-2026-08-09.json", "41557e5d0ad85e3ad799091df7e5dcad839fa5d6791af3ecd88b7e7dc148efa3"),
    "owner_instrument_identity": ("docs/fund/stage2-ibkr-market-data-listing-proposal-2026-08-05.json", "b0a9f76f72c6573847666be218a40a78c3e27a12b0ab775f56684a8d3f3340e1"),
}
TARGET_IDS = (
    "cash_EUR_overnight", "global_equity", "nominal_EUR_government_bonds",
    "EUR_inflation_linked_bonds", "physical_gold", "broad_commodities",
)


def _hash_bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def validate_design_v2(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    if _canonical_hash(payload) != EXPECTED_CANONICAL_SHA256:
        raise ValueError("metadata acquisition v2 differs from exact design")
    bindings = payload.get("bindings")
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("metadata acquisition v2 bindings differ")
    for key, (path, sha256) in EXPECTED_BINDINGS.items():
        if bindings[key] != {"path": path, "sha256": sha256}:
            raise ValueError(f"metadata acquisition v2 binding differs: {key}")
        candidate = repo_root / path
        if not candidate.is_file() or _hash_bytes(candidate) != sha256:
            raise ValueError(f"metadata acquisition v2 binding missing or changed: {key}")
    validate_v1(json.loads((repo_root / EXPECTED_BINDINGS["v1_design"][0]).read_text()), repo_root)
    if tuple(target["target_id"] for target in payload["targets"]) != TARGET_IDS:
        raise ValueError("metadata acquisition v2 target order differs")
    if payload["transport_contract"]["redirects_permitted"] != 0:
        raise ValueError("metadata acquisition v2 permits redirects")
    if any(payload["scope_reduction"][key] for key in (
        "FMP_API_or_account_read", "IBKR_API_or_gateway_read", "Neon_query_or_database_read"
    )):
        raise ValueError("metadata acquisition v2 opens external entitlement reads")
    if any(payload["authority"].values()):
        raise ValueError("metadata acquisition v2 opens current authority")
    return {
        "valid": True,
        "results_blind": True,
        "target_count": 6,
        "external_entitlement_reads_authorized": False,
        "implementation_authorized": False,
        "run_authorized": False,
        "content_hash": EXPECTED_CANONICAL_SHA256,
    }


def load_and_validate_design_v2(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    if path.resolve() != DEFAULT_PATH.resolve():
        raise ValueError("metadata acquisition governance loader requires exact path")
    if _hash_bytes(path) != EXPECTED_FILE_SHA256:
        raise ValueError("metadata acquisition v2 file bytes differ")
    return validate_design_v2(json.loads(path.read_text()))
