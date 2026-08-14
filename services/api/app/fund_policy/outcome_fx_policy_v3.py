"""Exact validator for the database-owned FX revision-universe proposal."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.fund_policy.outcome_fx_policy_v2 import validate_outcome_fx_policy_v2


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-proposal-v3-2026-08-09.json"
EXPECTED_FILE_SHA256 = "1e4607205dca20168801604863b08a7dc3dda0196805cd2c4a1bf74f0141f7bf"
EXPECTED_CANONICAL_SHA256 = "2b3cde22907c1294729b787a6408c46e96744439fa194fd24d700c03bbd4f752"
EXPECTED_BINDINGS = {
    "v2_proposal": ("docs/fund/stage3-outcome-FX-policy-proposal-v2-2026-08-09.json", "2d2c7bdb80e958024ecf2bc96ee8eeadcab04362985857e75c796ba0c7f292f6"),
    "v2_implementation": ("services/api/app/fund_policy/outcome_fx_policy_v2.py", "70286ef85a3a980f5e9c0e656e1439e32e0ff8a1686a56f9531428ef9860c0ec"),
    "v2_tests": ("services/api/tests/test_outcome_fx_policy_v2.py", "e07556aa1b3a44964af2d8cac88755020dceb77b1feff6b808d9b8f5ea98d6f0"),
    "v2_independent_review": ("docs/fund/stage3-outcome-FX-policy-proposal-v2-independent-review-2026-08-09.json", "960c64daa51ef823834d99807da7e0207f477d84547b7adb2b6dc4813e5cbed5"),
    "manifest_verifier": ("services/api/app/fund_policy/macro_vintage_manifest.py", "c0fc4f737e2660b9b097db0f5e249b3f3a52c2e4e1995111abb11c2c3d28bb5f"),
}


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate_outcome_fx_policy_v3(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    if _canonical_hash(payload) != EXPECTED_CANONICAL_SHA256:
        raise ValueError("outcome FX v3 differs from exact proposal")
    for key, (path, sha256) in EXPECTED_BINDINGS.items():
        if payload["bindings"].get(key) != {"path": path, "sha256": sha256}:
            raise ValueError(f"outcome FX v3 binding differs: {key}")
        candidate = repo_root / path
        if not candidate.is_file() or _file_hash(candidate) != sha256:
            raise ValueError(f"outcome FX v3 binding missing or changed: {key}")
    if set(payload["bindings"]) != set(EXPECTED_BINDINGS):
        raise ValueError("outcome FX v3 binding set differs")
    v2 = json.loads((repo_root / EXPECTED_BINDINGS["v2_proposal"][0]).read_text())
    validate_outcome_fx_policy_v2(v2, repo_root=repo_root)
    universe = payload["manifest_universe_contract"]
    if universe["caller_supplied_rows_dates_cutoff_registry_manifest_query_or_connection"] is not False:
        raise ValueError("outcome FX v3 permits caller-supplied universe")
    selection = payload["revision_selection_contract"]
    if selection["multiple_distinct_revision_ids_at_first_rank"] != "ambiguous_abstain_entire_joint_window":
        raise ValueError("outcome FX v3 resolves ambiguous revisions")
    if any(payload["authority"].values()):
        raise ValueError("outcome FX v3 opens authority")
    return {"valid":True,"results_blind":True,"complete_universe_required":True,"ambiguous_latest_revision_abstains":True,"owner_decision":"pending","database_value_query_authorized":False,"content_hash":EXPECTED_CANONICAL_SHA256}


def load_and_validate_outcome_fx_policy_v3(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    if path.resolve() != DEFAULT_PATH.resolve():
        raise ValueError("outcome FX v3 governance loader requires exact path")
    if _file_hash(path) != EXPECTED_FILE_SHA256:
        raise ValueError("outcome FX v3 file bytes differ")
    return validate_outcome_fx_policy_v3(json.loads(path.read_text()))
