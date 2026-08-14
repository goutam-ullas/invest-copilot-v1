"""Authenticate the owner account-truth basis for D3C research."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True)
class D3CAccountTruthContext:
    owner_profile_id: str
    valuation_basis_date: str
    signed_mandate_nav_eur: float
    signed_deployable_capital_eur: float
    retained_tax_reserve_eur: float
    current_exact_nav_claimed: bool
    research_rollforward_eligible: bool


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _exact_keys(value: Any, expected: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or set(value) != expected:
        raise ValueError(f"{label} schema is invalid")
    return value


def _bound_path(repo_root: Path, binding: Any, label: str) -> Path:
    item = _exact_keys(binding, {"path", "sha256"}, label)
    path = (repo_root / str(item["path"])).resolve()
    if path != repo_root and repo_root not in path.parents:
        raise ValueError(f"{label} path escapes repository")
    if not path.is_file() or _sha256(path) != item["sha256"]:
        raise ValueError(f"{label} hash binding is invalid")
    return path


def load_d3c_account_truth_context(
    config_path: Path, *, repo_root: Path, owner_profile_id: str,
) -> D3CAccountTruthContext:
    """Load a hash-bound no-material-change research roll-forward."""
    root = repo_root.resolve()
    config = json.loads(config_path.resolve().read_text(encoding="utf-8"))
    _exact_keys(config, {
        "schema_version", "artifact", "owner_profile_id", "base_d3_contract",
        "account_truth_rollforward", "controls",
    }, "D3C owner context")
    if (
        config["schema_version"] != "1.0"
        or config["artifact"] != "strategic_d3c_authenticated_owner_context"
        or config["owner_profile_id"] != owner_profile_id
    ):
        raise ValueError("D3C owner context identity is invalid")
    _bound_path(root, config["base_d3_contract"], "base D3 contract")
    roll_path = _bound_path(root, config["account_truth_rollforward"], "account truth roll-forward")
    controls = _exact_keys(config["controls"], {
        "research_only", "owner_specific_transition_research_authorized",
        "allocation_authorized", "capital_deployment_authorized",
        "orders_authorized", "trades_authorized",
    }, "D3C controls")
    if (
        controls["research_only"] is not True
        or controls["owner_specific_transition_research_authorized"] is not True
        or any(controls[key] is not False for key in (
            "allocation_authorized", "capital_deployment_authorized",
            "orders_authorized", "trades_authorized",
        ))
    ):
        raise ValueError("D3C context grants prohibited authority")

    roll = json.loads(roll_path.read_text(encoding="utf-8"))
    _exact_keys(roll, {
        "schema_version", "artifact", "owner_profile_id", "attestation_date",
        "owner_statement", "normalized_interpretation", "bound_evidence",
        "research_basis", "controls",
    }, "account truth roll-forward")
    if (
        roll["schema_version"] != "1.0"
        or roll["artifact"] != "stage1_account_truth_owner_no_material_change_rollforward"
        or roll["owner_profile_id"] != owner_profile_id
    ):
        raise ValueError("account truth roll-forward identity is invalid")
    interpretation = _exact_keys(roll["normalized_interpretation"], {
        "material_account_change_since_signed_snapshot",
        "signed_snapshot_research_rollforward_authorized",
        "d3c_owner_specific_research_may_proceed", "new_broker_valuation_created",
        "valuation_basis_date", "expires_on_next_material_change",
    }, "roll-forward interpretation")
    if (
        interpretation["material_account_change_since_signed_snapshot"] is not False
        or interpretation["signed_snapshot_research_rollforward_authorized"] is not True
        or interpretation["d3c_owner_specific_research_may_proceed"] is not True
        or interpretation["new_broker_valuation_created"] is not False
        or interpretation["expires_on_next_material_change"] is not True
    ):
        raise ValueError("account truth is not eligible for research roll-forward")
    evidence = _exact_keys(roll["bound_evidence"], {
        "signed_account_truth", "signed_completion", "deployable_capital", "closure_evidence",
    }, "roll-forward evidence")
    evidence_paths = {
        label: _bound_path(root, binding, label.replace("_", " "))
        for label, binding in evidence.items()
    }
    basis = _exact_keys(roll["research_basis"], {
        "signed_mandate_nav_eur", "signed_deployable_capital_eur",
        "retained_tax_reserve_eur", "prices_rolled_forward", "current_exact_nav_claimed",
    }, "roll-forward research basis")
    if basis["prices_rolled_forward"] is not False or basis["current_exact_nav_claimed"] is not False:
        raise ValueError("roll-forward cannot claim refreshed prices or exact current NAV")
    roll_controls = _exact_keys(roll["controls"], {
        "research_only", "owner_specific_transition_research_authorized",
        "instrument_admission_granted", "allocation_authorized",
        "capital_deployment_authorized", "orders_authorized", "trades_authorized",
    }, "roll-forward controls")
    if (
        roll_controls["research_only"] is not True
        or roll_controls["owner_specific_transition_research_authorized"] is not True
        or any(roll_controls[key] is not False for key in (
            "instrument_admission_granted", "allocation_authorized",
            "capital_deployment_authorized", "orders_authorized", "trades_authorized",
        ))
    ):
        raise ValueError("roll-forward grants prohibited authority")
    nav = float(basis["signed_mandate_nav_eur"])
    deployable = float(basis["signed_deployable_capital_eur"])
    reserve = float(basis["retained_tax_reserve_eur"])
    if not all(math.isfinite(value) and value >= 0 for value in (nav, deployable, reserve)):
        raise ValueError("roll-forward capital values are invalid")
    if nav <= 0 or abs(nav - deployable - reserve) > 0.01:
        raise ValueError("roll-forward capital does not reconcile")
    signed = json.loads(evidence_paths["signed_completion"].read_text(encoding="utf-8"))
    account_truth = json.loads(
        evidence_paths["signed_account_truth"].read_text(encoding="utf-8")
    )
    deployable_record = json.loads(
        evidence_paths["deployable_capital"].read_text(encoding="utf-8")
    )
    closure = json.loads(evidence_paths["closure_evidence"].read_text(encoding="utf-8"))
    signed_amount = float((signed.get("deployable_capital") or {}).get("amount"))
    deployable_calculation = deployable_record.get("calculation") or {}
    closure_result = closure.get("closure_result") or {}
    account_identity = account_truth.get("artifact") or {}
    account_stage = account_truth.get("stage_assessment") or {}
    account_deployable = account_truth.get("deployable_capital_calculation") or {}
    account_calculation = account_deployable.get("calculation") or {}
    if (
        signed.get("schema_version") != "1.0"
        or signed.get("artifact") != "stage_1_signed_completion_envelope"
        or signed.get("owner_profile_id") != owner_profile_id
        or signed.get("status") != "passed_owner_signed"
        or (signed.get("deployable_capital") or {}).get("currency") != "EUR"
        or ((signed.get("bound_artifacts") or {}).get("signed_account_truth") or {}).get("sha256")
        != _sha256(evidence_paths["signed_account_truth"])
        or closure.get("owner_profile_id") != owner_profile_id
        or closure.get("schema_version") != "1.0"
        or closure.get("artifact") != "stage_1_exception_closure_evidence"
        or closure_result.get("currency") != "EUR"
        or ((signed.get("bound_artifacts") or {}).get("closure_evidence") or {}).get("sha256")
        != _sha256(evidence_paths["closure_evidence"])
        or deployable_record.get("schema_version") != "1.0"
        or deployable_record.get("artifact") != "stage_1_deployable_capital_calculation"
        or deployable_record.get("owner_profile_id") != owner_profile_id
        or deployable_record.get("currency") != "EUR"
        or account_identity.get("stage") != "stage_1_account_truth"
        or account_identity.get("owner_profile_id") != owner_profile_id
        or account_identity.get("source_mode") != "read_only"
        or account_stage.get("status") != "passed_owner_signed"
        or account_stage.get("complete") is not True
        or account_stage.get("signed_reconciliation") is not True
        or account_deployable.get("schema_version") != "1.0"
        or account_deployable.get("artifact") != "stage_1_deployable_capital_calculation"
        or account_deployable.get("owner_profile_id") != owner_profile_id
        or account_deployable.get("currency") != "EUR"
        or signed.get("statement_date") != interpretation["valuation_basis_date"]
        or not isinstance(roll.get("owner_statement"), str)
        or not roll["owner_statement"].strip()
        or date.fromisoformat(str(roll["attestation_date"]))
        < date.fromisoformat(str(interpretation["valuation_basis_date"]))
        or abs(signed_amount - deployable) > 0.01
        or abs(float(deployable_calculation.get("reconciled_net_broker_nav_eur")) - nav) > 0.01
        or abs(float(deployable_calculation.get("deployable_capital_eur")) - deployable) > 0.01
        or abs(float(deployable_calculation.get("less_tax_reserve_eur")) - reserve) > 0.01
        or abs(float(closure_result.get("reconciled_net_broker_nav_eur")) - nav) > 0.01
        or abs(float(closure_result.get("deployable_capital_eur")) - deployable) > 0.01
        or abs(float(closure_result.get("less_tax_reserve_eur")) - reserve) > 0.01
        or abs(float(account_calculation.get("reconciled_net_broker_nav_eur")) - nav) > 0.01
        or abs(float(account_calculation.get("deployable_capital_eur")) - deployable) > 0.01
        or abs(float(account_calculation.get("less_tax_reserve_eur")) - reserve) > 0.01
    ):
        raise ValueError("roll-forward semantics do not match signed account truth")
    return D3CAccountTruthContext(
        owner_profile_id=owner_profile_id,
        valuation_basis_date=str(interpretation["valuation_basis_date"]),
        signed_mandate_nav_eur=nav,
        signed_deployable_capital_eur=deployable,
        retained_tax_reserve_eur=reserve,
        current_exact_nav_claimed=False,
        research_rollforward_eligible=True,
    )
