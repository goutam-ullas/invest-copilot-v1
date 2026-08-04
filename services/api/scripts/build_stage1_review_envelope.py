"""Seal the corrected Stage 1 artifacts for process-separated review."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from typing import Any, Mapping

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from scripts.build_fund_account_truth_stage1 import _deployable_arithmetic_valid  # noqa: E402


def _load(path: pathlib.Path) -> tuple[dict[str, Any] | None, str]:
    data = path.read_bytes()
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = None
    return payload, hashlib.sha256(data).hexdigest()


def _owner_id(payload: Mapping[str, Any]) -> Any:
    if payload.get("owner_profile_id") is not None:
        return payload.get("owner_profile_id")
    artifact = payload.get("artifact")
    return artifact.get("owner_profile_id") if isinstance(artifact, Mapping) else None


def build_envelope(paths: dict[str, pathlib.Path], repository_root: pathlib.Path) -> dict[str, Any]:
    loaded = {name: _load(path) for name, path in paths.items()}
    final_truth = loaded["final_account_truth"][0]
    input_truth = loaded["input_account_truth"][0]
    deployable = loaded["deployable_capital"][0]
    exceptions = loaded["exception_register"][0]
    owner_profile_id = final_truth.get("artifact", {}).get("owner_profile_id")
    if not owner_profile_id or any(
        _owner_id(payload) not in {None, owner_profile_id}
        for payload, _digest in loaded.values() if isinstance(payload, Mapping)
    ):
        raise ValueError("Stage 1 envelope owner mismatch")
    if final_truth.get("blockers") != ["open_stage1_exception:S1-E08"]:
        raise ValueError("final account truth must have only S1-E08 open")
    if input_truth.get("blockers") != ["open_stage1_exception:S1-E08"]:
        raise ValueError("input account truth must have only S1-E08 open")
    if exceptions.get("blocking_exception_count") != 1 or next(
        item for item in exceptions["exceptions"] if item["id"] == "S1-E08"
    ).get("status") != "open":
        raise ValueError("exception register must leave only S1-E08 open")
    if not _deployable_arithmetic_valid(deployable):
        raise ValueError("deployable arithmetic is invalid")
    dependencies = deployable.get("dependencies", {})
    if dependencies.get("input_account_truth_sha256") != loaded["input_account_truth"][1]:
        raise ValueError("deployable input account-truth hash mismatch")
    if dependencies.get("tax_reserve_sha256") != loaded["tax_reserve"][1]:
        raise ValueError("deployable tax-reserve hash mismatch")
    if deployable.get("gates", {}).get("capital_deployment_authorized") is not False:
        raise ValueError("deployable artifact must remain unauthorized")

    artifact_bindings = {}
    for name, path in sorted(paths.items()):
        artifact_bindings[name] = {
            "path": str(path.resolve().relative_to(repository_root.resolve())),
            "sha256": loaded[name][1],
        }
    return {
        "schema_version": "1.0",
        "artifact": "stage_1_independent_review_input_envelope",
        "owner_profile_id": owner_profile_id,
        "generated_at": final_truth.get("artifact", {}).get("generated_at"),
        "status": "frozen_pending_independent_review",
        "statement_date": deployable.get("statement_date"),
        "currency": deployable.get("currency"),
        "deployable_capital_eur": deployable.get("calculation", {}).get("deployable_capital_eur"),
        "artifact_bindings": artifact_bindings,
        "invariants": {
            "deployable_arithmetic_recomputed": True,
            "deployable_input_account_truth_hash_valid": True,
            "deployable_tax_reserve_hash_valid": True,
            "final_account_truth_only_blocker": "open_stage1_exception:S1-E08",
            "S1_E01_through_S1_E07_closed": True,
            "S1_E08_open": True,
        },
        "required_review": {
            "model": "process_separated_codex_adversarial_review",
            "advisory_only": True,
            "owner_signature_after_pass_required": True,
            "qualified_tax_review_not_substituted": True,
        },
        "controls": {
            "capital_deployment_authorized": False,
            "orders_created": False,
            "database_mutation_performed": False,
            "raw_records_included": False,
            "account_ids_included": False,
            "symbols_included": False,
            "trade_execution_authorized": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Seal Stage 1 independent-review inputs")
    for name in (
        "final_account_truth", "input_account_truth", "deployable_capital",
        "exception_register", "tax_reserve", "reconciliation", "position_roll",
        "realized_results", "external_marks", "ledger_lineage", "owner_conditions",
        "prior_review",
    ):
        parser.add_argument(f"--{name.replace('_', '-')}", type=pathlib.Path, required=True)
    parser.add_argument("--repository-root", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    args = parser.parse_args()
    paths = {
        name: getattr(args, name) for name in (
            "final_account_truth", "input_account_truth", "deployable_capital",
            "exception_register", "tax_reserve", "reconciliation", "position_roll",
            "realized_results", "external_marks", "ledger_lineage", "owner_conditions",
            "prior_review",
        )
    }
    result = build_envelope(paths, args.repository_root)
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": result["status"],
        "artifact_binding_count": len(result["artifact_bindings"]),
        "deployable_capital_eur": result["deployable_capital_eur"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
