"""Build the V22 Rank 3 managed-futures exact-selection rubric receipt."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_rank3_managed_futures_exact_selection_rubric as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-managed-futures-exact-selection-rubric-v1-2026-08-20.md"

RANK3_INTAKE_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-intake-and-data-fitness-v1-2026-08-20.json"
DOCUMENT_BINDING_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"
SEMANTIC_REVIEW_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-semantic-review-v1-2026-08-20.json"


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_reference(path: Path, role: str) -> dict[str, str]:
    return {
        "path": str(path.relative_to(REPO_ROOT)),
        "sha256": _sha256_path(path),
        "role": role,
    }


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _rubric() -> dict[str, Any]:
    return {
        "rubric_version": "v22_rank3_managed_futures_non_return_exact_selection_rubric_v1",
        "performance_or_return_inputs_used": False,
        "gates": [
            {
                "gate_id": "document_availability",
                "name": "Current official document availability",
                "required_for_exact_selection": True,
                "allowed_statuses_for_selection": ["PASS"],
                "evidence_inputs": ["official_document_binding", "semantic_review"],
                "rationale": "Exact product selection requires current issuer KID, factsheet, prospectus and exchange evidence.",
            },
            {
                "gate_id": "identity_reconciliation",
                "name": "Issuer, exchange and IBKR identity reconciliation",
                "required_for_exact_selection": True,
                "allowed_statuses_for_selection": ["PASS"],
                "evidence_inputs": ["official_document_binding", "rank3_intake_private_contract_ids"],
                "rationale": "Ticker, ISIN, exchange, currency, WKN/Bloomberg and IBKR contract details must match before any product action.",
            },
            {
                "gate_id": "currency_hedge_fit",
                "name": "Currency and hedge fit",
                "required_for_exact_selection": True,
                "allowed_statuses_for_selection": ["PASS"],
                "evidence_inputs": ["semantic_review"],
                "rationale": "EUR trading/share currency must not be confused with hedge status; owner must choose hedged versus unhedged exposure intent.",
            },
            {
                "gate_id": "risk_disclosure_fit",
                "name": "Risk disclosure and sizing fit",
                "required_for_exact_selection": True,
                "allowed_statuses_for_selection": ["PASS"],
                "evidence_inputs": ["semantic_review"],
                "rationale": "Derivative-heavy risk indicator and 4-year holding-period semantics must fit the candidate role and sizing rule.",
            },
            {
                "gate_id": "cost_tax_fit",
                "name": "Cost and tax fit",
                "required_for_exact_selection": True,
                "allowed_statuses_for_selection": ["PASS"],
                "evidence_inputs": ["semantic_review", "cost_context", "tax_status"],
                "rationale": "Ongoing charges, transaction costs, exit/conversion fees and owner tax treatment must be reconciled before ranking.",
            },
            {
                "gate_id": "execution_liquidity_fit",
                "name": "Execution liquidity and NAV-deviation fit",
                "required_for_exact_selection": True,
                "allowed_statuses_for_selection": ["PASS"],
                "evidence_inputs": ["rank3_intake_quote_diagnostics", "prospective_execution_evidence"],
                "rationale": "Daily quote bars are diagnostics only; exact selection needs executable quotes, depth, fill and NAV-deviation evidence.",
            },
            {
                "gate_id": "history_evidence_fit",
                "name": "History and evidence fit",
                "required_for_exact_selection": False,
                "allowed_statuses_for_selection": ["PASS", "DEFER"],
                "evidence_inputs": ["rank3_intake_private_history"],
                "rationale": "Short history limits confidence but does not alone reject a forward-learning candidate.",
            },
            {
                "gate_id": "forward_ledger_readiness",
                "name": "Forward ledger readiness",
                "required_for_exact_selection": True,
                "allowed_statuses_for_selection": ["PASS"],
                "evidence_inputs": ["future_preregistration"],
                "rationale": "If a product survives, benchmark, funding, cost and course-correction rules must be sealed before outcome access.",
            },
        ],
        "decision_rule": (
            "A subject can be exactly selected only if every required gate is PASS. "
            "A DEFER gate prioritizes the next workstream but does not select a product. "
            "Any HARD_BLOCK prevents selection until resolved."
        ),
    }


def _gate(gate_id: str, status: str, evidence_basis: str, *, blocking: bool) -> dict[str, Any]:
    return {
        "gate_id": gate_id,
        "status": status,
        "evidence_basis": evidence_basis,
        "selection_blocking": blocking,
    }


def _dbmfe_application(intake: Mapping[str, Any], semantic_review: Mapping[str, Any]) -> dict[str, Any]:
    reviews = {item["subject_id"]: item for item in semantic_review["subject_semantic_reviews"]}
    dbmfe = reviews["managed-futures-imgp-r-eur"]
    records = {item["instrument_id"]: item for item in intake["instrument_data_fitness"]}
    data = records["managed-futures-imgp-r-eur"]
    gates = [
        _gate("document_availability", "PASS", "English KID, factsheet, prospectus, portfolio composition and Euronext listing are bound.", blocking=False),
        _gate("identity_reconciliation", "DEFER", "Issuer/Euronext identity and IBKR con_id exist, but a current formal reconciliation artifact is still needed.", blocking=True),
        _gate("currency_hedge_fit", "DEFER", "DBMFE is EUR share currency but issuer marks it unhedged; owner must accept or reject unhedged USD-accounting-currency exposure.", blocking=True),
        _gate("risk_disclosure_fit", "PASS", "KID risk indicator 4/7 and 4-year holding period are recorded for sizing guardrails.", blocking=False),
        _gate("cost_tax_fit", "DEFER", "KID/factsheet costs are recorded, but Dutch tax/withholding treatment remains unresolved.", blocking=True),
        _gate("execution_liquidity_fit", "DEFER", f"Quote bars show median half-spread {data['quote_bar_diagnostics']['median_half_spread_bps']} bps but are not executable depth/fill evidence.", blocking=True),
        _gate("history_evidence_fit", "DEFER", f"Private adjusted history has {data['adjusted_last_history']['row_count']} rows; enough for implementation checks, not long-horizon evidence.", blocking=False),
        _gate("forward_ledger_readiness", "DEFER", "Benchmark, funding, cost, thresholds and course-correction rules are not yet sealed for a forward ledger.", blocking=True),
    ]
    return {
        "subject_id": "managed-futures-imgp-r-eur",
        "symbol": "DBMFE",
        "isin": "LU2951555403",
        "standing": "unselected_due_diligence_subject",
        "gate_results": gates,
        "hard_blocks": [gate["gate_id"] for gate in gates if gate["status"] == "HARD_BLOCK"],
        "defer_items": [gate["gate_id"] for gate in gates if gate["status"] == "DEFER"],
        "passes": sum(1 for gate in gates if gate["status"] == "PASS"),
        "overall_status": "PRIORITIZE_NEXT_GATES_NOT_SELECTED",
        "exact_product_selected": False,
    }


def _mfeh_application(intake: Mapping[str, Any], semantic_review: Mapping[str, Any]) -> dict[str, Any]:
    reviews = {item["subject_id"]: item for item in semantic_review["subject_semantic_reviews"]}
    mfeh = reviews["managed-futures-imgp-mfeh"]
    records = {item["instrument_id"]: item for item in intake["instrument_data_fitness"]}
    data = records["managed-futures-imgp-mfeh"]
    gates = [
        _gate("document_availability", "HARD_BLOCK", "Issuer-advertised English KID currently returns HTTP 404; German KID is bound but not silently substitutable.", blocking=True),
        _gate("identity_reconciliation", "DEFER", "Issuer/Deutsche Boerse/Xetra identity and IBKR con_id exist, but a current formal reconciliation artifact is still needed.", blocking=True),
        _gate("currency_hedge_fit", "DEFER", "MFEH appears EUR HP/passive hedged, but hedge semantics are blocked pending English KID or translation gate.", blocking=True),
        _gate("risk_disclosure_fit", "PASS", "Bound German KID records risk indicator 4/7 and 4-year holding period.", blocking=False),
        _gate("cost_tax_fit", "DEFER", "KID/factsheet costs are recorded, but Dutch tax/withholding treatment remains unresolved.", blocking=True),
        _gate("execution_liquidity_fit", "DEFER", f"Quote bars show median half-spread {data['quote_bar_diagnostics']['median_half_spread_bps']} bps and are not executable depth/fill evidence.", blocking=True),
        _gate("history_evidence_fit", "DEFER", f"Private adjusted history has only {data['adjusted_last_history']['row_count']} rows.", blocking=False),
        _gate("forward_ledger_readiness", "DEFER", "Benchmark, funding, cost, thresholds and course-correction rules are not yet sealed for a forward ledger.", blocking=True),
    ]
    return {
        "subject_id": "managed-futures-imgp-mfeh",
        "symbol": "MFEH",
        "isin": "LU3359622902",
        "standing": "unselected_due_diligence_subject",
        "gate_results": gates,
        "hard_blocks": [gate["gate_id"] for gate in gates if gate["status"] == "HARD_BLOCK"],
        "defer_items": [gate["gate_id"] for gate in gates if gate["status"] == "DEFER"],
        "passes": sum(1 for gate in gates if gate["status"] == "PASS"),
        "overall_status": "HARD_BLOCKED_NOT_SELECTED",
        "exact_product_selected": False,
    }


def build_artifact() -> dict[str, Any]:
    intake = _load_json(RANK3_INTAKE_PATH)
    binding = _load_json(DOCUMENT_BINDING_PATH)
    semantic_review = _load_json(SEMANTIC_REVIEW_PATH)
    if semantic_review["interpretation"]["exact_product_selected"] is not False:
        raise ValueError("semantic review unexpectedly selected a product")
    if binding["status"] != "official_document_binding_installed_with_mfeh_english_kid_blocker_no_product_selection":
        raise ValueError("document binding status unexpected")
    applications = [_dbmfe_application(intake, semantic_review), _mfeh_application(intake, semantic_review)]
    generated_at = datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds")
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": generated_at,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "rank3_intake": _file_reference(RANK3_INTAKE_PATH, "Rank 3 managed-futures intake and private history/quote diagnostics"),
            "official_document_binding": _file_reference(DOCUMENT_BINDING_PATH, "current official document hash-binding receipt"),
            "semantic_review": _file_reference(SEMANTIC_REVIEW_PATH, "hash-bound semantic review receipt"),
        },
        "rubric": _rubric(),
        "applications": applications,
        "queue_decision": {
            "rank3_lane_status": "CONTINUE_DUE_DILIGENCE_NO_EXACT_PRODUCT_SELECTED",
            "next_workstream_priority": "DBMFE_FIRST_NONRETURN_GATES",
            "reason": "DBMFE has no hard document block and better implementation data, but remains unselected until identity, currency-policy, tax, execution and forward-ledger gates pass.",
            "capital_authority_present": False,
        },
        "interpretation": {
            "result_label": "NON_RETURN_RUBRIC_APPLIED_NO_EXACT_PRODUCT_SELECTED",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "The methodology now produces candidate priority from evidence gates rather than owner nomination or return ranking.",
                "DBMFE is first in the next workstream because it has no hard document blocker and richer implementation evidence, not because it has proven returns.",
                "MFEH is held behind a hard document blocker until the English KID resolves or a translation-review gate is explicitly approved.",
                "No subject passes exact selection today.",
            ],
            "remaining_blockers": [
                "Create issuer/exchange/IBKR identity reconciliation for DBMFE.",
                "Make an owner policy decision on unhedged DBMFE versus hedged-class preference.",
                "Resolve Dutch tax/withholding treatment.",
                "Collect executable quote, depth, fill, commission and NAV-deviation evidence.",
                "Seal benchmark, funding, cost and course-correction rules before forward ledger activation.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "performance_or_return_inputs_used": False,
            "rubric_pre_registered_before_any_rank3_return_comparison": True,
            "mfeh_hard_document_block_preserved": True,
            "dbmfe_prioritized_but_not_selected": True,
            "both_subjects_unselected": True,
            "no_candidate_admission_or_allocation": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Build the DBMFE-first issuer/exchange/IBKR identity reconciliation artifact.",
            "Prepare an owner currency-policy decision memo for unhedged DBMFE versus waiting for hedged MFEH.",
            "Build the DBMFE execution/NAV-deviation evidence collection plan using read-only IBKR data.",
            "If DBMFE clears identity, currency, tax and execution gates, seal the forward ledger preregistration.",
        ],
    }
    issues = policy.validate_exact_selection_rubric(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    applications = {item["subject_id"]: item for item in payload["applications"]}
    dbmfe = applications["managed-futures-imgp-r-eur"]
    mfeh = applications["managed-futures-imgp-mfeh"]
    lines = [
        "# V22 Layer 1 Rank 3 Managed-Futures Exact-Selection Rubric",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        (
            "A non-return exact-selection rubric has been applied to DBMFE and MFEH. "
            "No product is selected. No candidate is admitted. No capital authority exists."
        ),
        "",
        f"- Next workstream priority: {payload['queue_decision']['next_workstream_priority']}",
        f"- DBMFE status: {dbmfe['overall_status']} ({dbmfe['passes']} passes, {len(dbmfe['defer_items'])} defers, {len(dbmfe['hard_blocks'])} hard blocks)",
        f"- MFEH status: {mfeh['overall_status']} ({mfeh['passes']} passes, {len(mfeh['defer_items'])} defers, {len(mfeh['hard_blocks'])} hard blocks)",
        "",
        "## Interpretation",
        "",
        (
            "DBMFE is prioritized for the next non-return gates because it has no hard document "
            "block and better implementation evidence. It remains unselected because identity, "
            "currency-policy, tax, execution and forward-ledger gates are not complete. MFEH "
            "is hard-blocked by the missing English KID."
        ),
        "",
        "## Boundary",
        "",
        "No historical returns, backtests, performance tables or after-tax rankings were used.",
        "",
        "## Next Actions",
        "",
    ]
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_exact_selection_rubric(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
