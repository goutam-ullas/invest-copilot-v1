"""Verify and deterministically replay the canonical Stage 4 evidence build."""

from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
import io
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import canonical_real_evidence_v1 as evidence


REPO_ROOT = evidence.REPO_ROOT
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-canonical-real-evidence-execution-manifest-v1-2026-08-08.json"
ARTIFACT_SHA256 = "4798a087642365f04cb4087270b99512a4b68f2e79dae61e808d9e42888d3a43"


def _parse_fx_snapshot(raw: bytes) -> dict[date, Decimal]:
    reader = csv.DictReader(io.StringIO(raw.decode("ascii"), newline=""), strict=True)
    if reader.fieldnames != ["date", "value", "source_ref", "payload_sha256"]:
        raise ValueError("FX snapshot schema differs")
    values: dict[date, Decimal] = {}
    for row in reader:
        observed = date.fromisoformat(row["date"])
        if observed in values:
            raise ValueError("duplicate FX snapshot date")
        if len(row["payload_sha256"]) != 64:
            raise ValueError("FX payload identity differs")
        values[observed] = evidence._decimal(row["value"])
    return values


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False).encode("ascii") + b"\n"


def load_validate_and_recompute(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> Mapping[str, Any]:
    raw = path.read_bytes()
    if evidence._sha256(raw) != ARTIFACT_SHA256:
        raise ValueError("execution manifest exact bytes differ")
    manifest = evidence._strict_json(raw)
    if (
        manifest.get("schema_version"),
        manifest.get("artifact"),
        manifest.get("owner_profile_id"),
    ) != (
        "1.0",
        "stage4_canonical_real_evidence_execution_manifest_v1",
        "pilot_project_owner_personal_fund",
    ):
        raise ValueError("execution manifest identity differs")
    if manifest["contract"]["sha256"] != evidence.CONTRACT_SHA256:
        raise ValueError("execution contract identity differs")
    contract = evidence.load_and_validate_contract(repo_root=repo_root)
    for binding in manifest["implementation"].values():
        if binding.endswith(".py"):
            continue
    module = repo_root / manifest["implementation"]["module_path"]
    script = repo_root / manifest["implementation"]["script_path"]
    if evidence._sha256(module.read_bytes()) != manifest["implementation"]["module_sha256"]:
        raise ValueError("evidence implementation differs")
    if evidence._sha256(script.read_bytes()) != manifest["implementation"]["script_sha256"]:
        raise ValueError("evidence script differs")

    for binding in manifest["private_files"].values():
        private = repo_root / binding["path"]
        if evidence._sha256(private.read_bytes()) != binding["sha256"]:
            raise ValueError("private evidence file differs")
        if private.stat().st_size != binding["bytes"]:
            raise ValueError("private evidence byte count differs")

    source_levels = {}
    for sleeve in evidence.SLEEVE_ORDER:
        binding = contract["source_payloads"][sleeve]
        source_levels[sleeve] = evidence.parse_level_csv((repo_root / binding["path"]).read_bytes())
    private = manifest["private_files"]
    fx_raw = (repo_root / private["DEXUSEU_snapshot"]["path"]).read_bytes()
    result = evidence.build_joint_evidence(source_levels, _parse_fx_snapshot(fx_raw))
    if result["replay"] != manifest["deterministic_replay"]:
        raise ValueError("deterministic replay digest differs")

    levels_raw = evidence.csv_bytes(
        result["level_rows"], ("month_end", "anchor_date", *evidence.SLEEVE_ORDER)
    )
    returns_raw = evidence.csv_bytes(
        result["return_rows"],
        ("month_end", "prior_anchor_date", "current_anchor_date", *evidence.SLEEVE_ORDER),
    )
    ledger_payload = {
        "schema_version": "1.0",
        "artifact": "stage4_forward_prior_input_ledger_v1",
        "minimum_prior_months": evidence.MIN_PRIOR_MONTHS,
        "entries": result["forward_prior_ledger"],
        "abstentions": result["abstentions"],
        "authority": {
            "information_set_evidence_only": True,
            "expected_return_or_covariance_estimate": False,
            "optimizer_or_inference_authority": False,
        },
    }
    expected = {
        "joint_EUR_levels": levels_raw,
        "joint_EUR_returns": returns_raw,
        "forward_prior_input_ledger": _json_bytes(ledger_payload),
    }
    for key, expected_raw in expected.items():
        actual_raw = (repo_root / private[key]["path"]).read_bytes()
        if actual_raw != expected_raw:
            raise ValueError(f"recomputed private evidence differs: {key}")

    assessment = manifest["sample_assessment"]
    if (
        assessment["joint_anchor_count"],
        assessment["joint_return_count"],
        assessment["forward_prior_origin_count"],
        assessment["abstention_count"],
        assessment["disposition"],
    ) != (
        len(result["level_rows"]),
        len(result["return_rows"]),
        len(result["forward_prior_ledger"]),
        len(result["abstentions"]),
        "lower_data_research_only_five_fold_design_infeasible",
    ):
        raise ValueError("sample assessment differs")
    authority = manifest["authority"]
    if authority["canonical_evidence_constructed"] is not True:
        raise ValueError("canonical construction status differs")
    if any(
        authority[key] is not False
        for key in (
            "real_evidence_consumption_for_inference_authorized",
            "expected_return_or_covariance_estimation_authorized",
            "optimizer_execution_authorized",
            "active_inference_authorized",
            "empirical_candidate_selection_authorized",
            "policy_weights_approved",
            "allocation_authorized",
            "capital_deployment_authorized",
            "orders_authorized",
            "trades_authorized",
        )
    ):
        raise ValueError("execution manifest opens downstream authority")
    return {
        "valid": True,
        "deterministic_recomputation_matches": True,
        "joint_anchor_count": len(result["level_rows"]),
        "joint_return_count": len(result["return_rows"]),
        "forward_prior_origin_count": len(result["forward_prior_ledger"]),
        "five_fold_design_feasible": False,
        "inference_authorized": False,
        "trades_authorized": False,
    }
