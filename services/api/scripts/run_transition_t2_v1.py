"""Authenticated one-shot T2 probability-only historical falsification."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

API = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API))

from app.fund_policy.transition_aware_allocation_t1_macro import canonical_hash
from app.fund_policy.transition_aware_allocation_t2_runner import run_probability_falsification


ROOT = Path(__file__).resolve().parents[3]
PRIVATE = API / ".fund-account-truth/pilot_project_owner_personal_fund/transition-aware-t1"
PANEL = PRIVATE / "label-free-feature-panel-v2.json"
CENSUS = PRIVATE / "label-census-v1.json"
OUTPUT = PRIVATE / "t2-probability-falsification-v1.json"
PUBLIC_PENDING = PRIVATE / "t2-public-receipt-pending-v1.json"
PUBLIC_RECEIPT = ROOT / "docs/fund/transition-aware-allocation-t2-public-receipt-v1-2026-08-16.json"
AUTHORITY = ROOT / "docs/fund/transition-aware-allocation-t2-execution-authority-v1-2026-08-16.json"
SCOPE = ROOT / "docs/fund/transition-aware-allocation-t2-execution-scope-v1-2026-08-16.md"
T0 = API / "config/fund_research/transition_aware_allocation_t0_v1.json"
EXPECTED = {
    "panel_file": "68b8b091226222bacc3e749b705f444c2454f7a02369e246d0d80af467f79d0a",
    "panel_digest": "39f8f4206cc7236be7f828dae1701e8cfd271de40fd056d0007b69d0aa0e2fb8",
    "census_file": "e43aa8a7cb5ac6b1a8c39fa854249ef5005aedb1b549d7451b801bb250681a70",
    "census_digest": "f03099cbdf36f1644ce5fa3f5af00b02b710993cdeb3dda1d7a84900719a81c3",
    "scope": "eaffff8aa6ef63d681fb25d3a7ea833bfb15f732b6f105a72be3b34bc119d4cd",
    "t0": "4c4ab38fd5bae70438b0922fcf500b8e3d991c97376a73a5b1700670b51224f0",
}
IMPLEMENTATION_PATHS = {
    "services/api/app/fund_policy/transition_aware_allocation_t2.py",
    "services/api/app/fund_policy/transition_aware_allocation_t2_runner.py",
    "services/api/scripts/run_transition_t2_v1.py",
    "services/api/tests/test_transition_aware_allocation_t2.py",
}


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_write(path: Path, payload: dict, *, mode: int) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as stream:
            json.dump(payload, stream, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def validate_authority(payload: dict) -> None:
    expected_keys = {"schema_version", "artifact", "owner_profile_id", "decision", "implementation_hashes", "independent_review", "authority"}
    if set(payload) != expected_keys or payload["schema_version"] != "1.0" or payload["owner_profile_id"] != "pilot_project_owner_personal_fund" or payload["artifact"] != "transition_aware_t2_execution_authority_v1" or payload["decision"] != "APPROVED_ONE_PROBABILITY_ONLY_HISTORICAL_RUN":
        raise ValueError("T2 execution authority identity changed")
    permitted = {"implementation": True, "synthetic_testing": True, "one_historical_probability_run": True, "portfolio_outcomes": False, "allocation": False, "deployment": False, "orders": False, "trades": False}
    if payload["authority"] != permitted or payload["independent_review"].get("verdict") != "CLEAN" or payload["independent_review"].get("severity_counts") != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}:
        raise ValueError("T2 execution authority or review changed")
    if set(payload["implementation_hashes"]) != IMPLEMENTATION_PATHS:
        raise ValueError("T2 reviewed implementation set changed")
    for relative, expected_hash in payload["implementation_hashes"].items():
        path = ROOT / relative
        if not path.is_file() or file_hash(path) != expected_hash:
            raise ValueError(f"reviewed T2 implementation changed: {relative}")
    review_path = ROOT / payload["independent_review"]["path"]
    if not review_path.is_file() or file_hash(review_path) != payload["independent_review"]["sha256"]:
        raise ValueError("T2 independent review changed")


def build_public_receipt(private: dict) -> dict:
    if private.get("artifact") != "transition_aware_t2_probability_falsification_v1" or private.get("owner_profile_id") != "pilot_project_owner_personal_fund":
        raise ValueError("private T2 result identity changed")
    result = private.get("result")
    if not isinstance(result, dict):
        raise ValueError("private T2 result body changed")
    public = {
        "schema_version": "1.0", "artifact": "transition_aware_t2_public_receipt_v1",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "summaries": result["summaries"], "abstentions": result["abstentions"],
        "portfolio_family": result["portfolio_family"],
        "external_validity_diagnostics": result["external_validity_diagnostics"],
        "historical_disposition": result["historical_disposition"],
        "private_result_sha256": private["result_sha256"], "authority": private["authority"],
    }
    public["receipt_sha256"] = canonical_hash(public)
    return public


def validate_public_receipt(payload: dict, expected: dict) -> None:
    digest = payload.get("receipt_sha256")
    unsigned = {key: value for key, value in payload.items() if key != "receipt_sha256"}
    if not isinstance(digest, str) or canonical_hash(unsigned) != digest:
        raise ValueError("pending T2 public receipt changed")
    if payload != expected:
        raise ValueError("pending T2 public receipt differs from private result")


def load_completed_private_result() -> dict:
    payload = json.loads(OUTPUT.read_text(encoding="ascii"))
    digest = payload.get("result_sha256")
    unsigned = {key: value for key, value in payload.items() if key != "result_sha256"}
    if not isinstance(digest, str) or canonical_hash(unsigned) != digest:
        raise ValueError("completed private T2 result changed")
    expected_authority = {
        "historical_probability_scoring": True, "portfolio_outcomes": False,
        "selection": False, "allocation": False, "deployment": False,
        "orders": False, "trades": False, "automatic_portfolio_use": False,
    }
    if payload.get("schema_version") != "1.0" or payload.get("authority") != expected_authority:
        raise ValueError("completed private T2 authority changed")
    return payload


def recover_publication_only() -> None:
    if not OUTPUT.is_file() or PUBLIC_RECEIPT.exists() or not PUBLIC_PENDING.is_file():
        raise ValueError("T2 publication-only recovery state is invalid")
    public = json.loads(PUBLIC_PENDING.read_text(encoding="ascii"))
    expected = build_public_receipt(load_completed_private_result())
    validate_public_receipt(public, expected)
    atomic_write(PUBLIC_RECEIPT, public, mode=0o644)
    PUBLIC_PENDING.unlink()


def _load_bound(path: Path, expected_file: str, digest_field: str, expected_digest: str) -> dict:
    if file_hash(path) != expected_file:
        raise ValueError(f"authenticated input changed: {path.name}")
    payload = json.loads(path.read_text(encoding="ascii"))
    digest = payload.pop(digest_field)
    if digest != expected_digest or canonical_hash(payload) != digest:
        raise ValueError(f"authenticated input self-hash changed: {path.name}")
    payload[digest_field] = digest
    return payload


def main() -> None:
    if OUTPUT.exists() and not PUBLIC_RECEIPT.exists():
        recover_publication_only()
        return
    if OUTPUT.exists() or PUBLIC_RECEIPT.exists() or PUBLIC_PENDING.exists():
        raise ValueError("one-shot T2 output already exists")
    if file_hash(SCOPE) != EXPECTED["scope"] or file_hash(T0) != EXPECTED["t0"]:
        raise ValueError("T2 scope or T0 changed")
    validate_authority(json.loads(AUTHORITY.read_text(encoding="ascii")))
    panel = _load_bound(PANEL, EXPECTED["panel_file"], "panel_sha256", EXPECTED["panel_digest"])
    census = _load_bound(CENSUS, EXPECTED["census_file"], "census_sha256", EXPECTED["census_digest"])
    result = run_probability_falsification(panel, census)
    payload = {
        "schema_version": "1.0", "artifact": "transition_aware_t2_probability_falsification_v1",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "input_hashes": dict(EXPECTED), "result": result,
        "authority": {
            "historical_probability_scoring": True, "portfolio_outcomes": False,
            "selection": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False, "automatic_portfolio_use": False,
        },
    }
    payload["result_sha256"] = canonical_hash(payload)
    public = build_public_receipt(payload)
    atomic_write(PUBLIC_PENDING, public, mode=0o600)
    atomic_write(OUTPUT, payload, mode=0o600)
    atomic_write(PUBLIC_RECEIPT, public, mode=0o644)
    PUBLIC_PENDING.unlink()
    print(json.dumps(public, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
