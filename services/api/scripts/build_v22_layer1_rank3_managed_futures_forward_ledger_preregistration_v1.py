"""Build the V22 Rank 3 managed-futures forward-ledger preregistration."""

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

from app.fund_policy import v22_layer1_rank3_managed_futures_forward_ledger_preregistration as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-forward-ledger-preregistration-v1-2026-08-20.md"
)

EXACT_SELECTION_RUBRIC_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-exact-selection-rubric-v1-2026-08-20.json"
)
OWNER_DECISION_RECEIPT_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-owner-decision-receipt-v1-2026-08-20.json"
)
DBMFE_EXECUTION_PLAN_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-dbmfe-execution-nav-deviation-plan-v1-2026-08-20.json"
)
MFEH_EXECUTION_PLAN_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-mfeh-execution-nav-deviation-plan-v1-2026-08-20.json"
)
MFEH_SCHEDULE_ACTIVATION_AUTH_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-mfeh-schedule-activation-owner-authorization-v1-2026-08-20.json"
)
TAX_EVIDENCE_REQUEST_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-tax-evidence-request-v1-2026-08-20.json"
)
EXECUTION_EVIDENCE_SCHEDULE_PATH = REPO_ROOT / (
    "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund.json"
)
MARKET_REGISTRY_PATH = REPO_ROOT / (
    "services/api/config/fund_market_data/pilot_project_owner_personal_fund.json"
)


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_reference(path: Path, role: str) -> dict[str, str]:
    return {"path": str(path.relative_to(REPO_ROOT)), "sha256": _sha256_path(path), "role": role}


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _assert_no_authority(name: str, payload: Mapping[str, Any]) -> None:
    authority = payload.get("authority")
    if not isinstance(authority, Mapping):
        raise ValueError(f"{name} authority object missing")
    forbidden = {
        "exact_product_selection",
        "product_admission",
        "candidate_admission",
        "learning_pilot_authorization",
        "allocation",
        "deployment",
        "orders",
        "trades",
    }
    widened = sorted(key for key in forbidden if authority.get(key) is not False)
    if widened:
        raise ValueError(f"{name} unexpectedly authorizes: {', '.join(widened)}")


def build_artifact() -> dict[str, Any]:
    rubric = _load_json(EXACT_SELECTION_RUBRIC_PATH)
    owner = _load_json(OWNER_DECISION_RECEIPT_PATH)
    dbmfe_execution = _load_json(DBMFE_EXECUTION_PLAN_PATH)
    mfeh_execution = _load_json(MFEH_EXECUTION_PLAN_PATH)
    mfeh_activation = _load_json(MFEH_SCHEDULE_ACTIVATION_AUTH_PATH)
    tax = _load_json(TAX_EVIDENCE_REQUEST_PATH)
    schedule = _load_json(EXECUTION_EVIDENCE_SCHEDULE_PATH)
    registry = _load_json(MARKET_REGISTRY_PATH)

    for name, payload in (
        ("exact selection rubric", rubric),
        ("owner decision receipt", owner),
        ("DBMFE execution plan", dbmfe_execution),
        ("MFEH execution plan", mfeh_execution),
        ("MFEH schedule activation", mfeh_activation),
        ("tax evidence request", tax),
    ):
        _assert_no_authority(name, payload)

    if rubric["interpretation"]["exact_product_selected"] is not False:
        raise ValueError("rubric unexpectedly selected a product")
    if owner["authority"]["learning_pilot_authorization"] is not False:
        raise ValueError("owner decision receipt unexpectedly authorizes a pilot")
    if tax["tax_gate_status"]["specialist_confirmed"] is not False:
        raise ValueError("tax gate unexpectedly confirmed")
    if dbmfe_execution["current_evidence_status"]["all_enabled_slots_gate_satisfied"] is not False:
        raise ValueError("DBMFE execution gate unexpectedly satisfied")
    if mfeh_activation["decision_effects"]["mfeh_added_to_read_only_schedule"] is not True:
        raise ValueError("MFEH schedule activation is not bound")
    if mfeh_activation["registry_preflight_state"]["runtime_scheduler_validation_passed"] is not True:
        raise ValueError("MFEH registry preflight did not pass")
    if schedule["controls"]["orders_authorized"] is not False:
        raise ValueError("execution evidence schedule unexpectedly authorizes orders")
    if registry["controls"]["orders_authorized"] is not False:
        raise ValueError("market data registry unexpectedly authorizes orders")

    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": dict(policy.AUTHORITY),
        "policy": dict(policy.POLICY),
        "input_references": {
            "exact_selection_rubric": _file_reference(
                EXACT_SELECTION_RUBRIC_PATH,
                "non-return exact-selection rubric; no product selected",
            ),
            "owner_decision_receipt": _file_reference(
                OWNER_DECISION_RECEIPT_PATH,
                "owner decisions integrated without pilot, allocation, order or trade authority",
            ),
            "dbmfe_execution_nav_deviation_plan": _file_reference(
                DBMFE_EXECUTION_PLAN_PATH,
                "DBMFE read-only execution/NAV-deviation measurement plan and current insufficiency state",
            ),
            "mfeh_execution_nav_deviation_plan": _file_reference(
                MFEH_EXECUTION_PLAN_PATH,
                "MFEH read-only execution/NAV-deviation measurement plan",
            ),
            "mfeh_schedule_activation_owner_authorization": _file_reference(
                MFEH_SCHEDULE_ACTIVATION_AUTH_PATH,
                "owner-approved MFEH read-only schedule activation with runtime preflight pass",
            ),
            "managed_futures_tax_evidence_request": _file_reference(
                TAX_EVIDENCE_REQUEST_PATH,
                "vehicle-specific Dutch tax and withholding evidence request",
            ),
            "execution_evidence_schedule": _file_reference(
                EXECUTION_EVIDENCE_SCHEDULE_PATH,
                "read-only DBMFE/MFEH execution-evidence roster and controls",
            ),
            "fund_market_data_registry": _file_reference(
                MARKET_REGISTRY_PATH,
                "hash-bound market-data registry with current DBMFE/MFEH contract rows",
            ),
        },
        "candidate_scope": {
            "scope_status": "two_unselected_due_diligence_subjects",
            "subjects": [
                {
                    "subject_id": "managed-futures-imgp-r-eur",
                    "symbol": "DBMFE",
                    "isin": "LU2951555403",
                    "share_class": "iMGP R-EUR share class",
                    "currency_and_hedge_status": "EUR trading currency; owner accepted unhedged fit for future consideration only",
                    "research_standing": "active_research_not_selected",
                },
                {
                    "subject_id": "managed-futures-imgp-mfeh",
                    "symbol": "MFEH",
                    "isin": "LU3359622902",
                    "share_class": "iMGP MFEH EUR HP/passive hedged share class",
                    "currency_and_hedge_status": "EUR trading currency; hedged-share-class semantics accepted for research only",
                    "research_standing": "active_research_not_selected",
                },
            ],
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
        },
        "activation_requirements": {
            "current_state": {
                "exact_product_selected": False,
                "owner_learning_pilot_authorized": False,
                "capital_amount_or_risk_point_approved": False,
                "tax_gate_confirmed": False,
                "execution_gate_satisfied": False,
                "forward_ledger_rules_sealed": True,
            },
            "required_before_ledger_start": [
                "exact_product_selection",
                "explicit_owner_learning_pilot_authorization",
                "owner_capital_amount_or_risk_point",
                "authenticated_vehicle_specific_tax_review",
                "execution_nav_deviation_gate_review",
                "frozen_benchmark_identity_at_decision_date",
                "frozen_cost_tax_and_course_correction_rules",
            ],
            "forbidden_before_activation": [
                "allocation",
                "deployment",
                "orders",
                "trades",
                "publishing raw private IBKR observations",
                "claiming pilot performance",
            ],
        },
        "benchmark_protocol": {
            "primary_benchmark_rule": (
                "Use the owner-selected V22 base frontier point frozen on the exact-selection "
                "decision date. If no owner base point exists, the ledger cannot activate."
            ),
            "context_benchmarks": [
                "unaugmented V22 base frontier point at the same owner risk point",
                "current owner portfolio or cash baseline if explicitly bound at pilot authorization",
                "broad global equity and balanced reference portfolios for context only, not admission",
            ],
            "relative_measurement_rule": (
                "Measure incremental after-cost contribution versus the frozen base, and label "
                "all tax-sensitive results provisional until the specialist tax review is bound."
            ),
            "freeze_timing": (
                "Benchmark identity, benchmark source, funding source and cost fields freeze before "
                "any pilot outcome rows are visible."
            ),
            "outcome_access_boundary": (
                "No realized pilot outcome may be read or summarized until the benchmark and "
                "funding rules are sealed in a later owner-authorized pilot packet."
            ),
        },
        "funding_and_sizing_protocol": {
            "initial_weight_rule": "Weight is exactly zero until owner pilot authorization sets a bounded pilot size.",
            "funding_source_rule": (
                "Funding source must be named by the owner at pilot authorization; do not infer "
                "a source from optimization output or current holdings."
            ),
            "sizing_rule": (
                "Pilot size is a guardrail-controlled owner decision, not a reward for backtests "
                "or a model-generated tactical allocation."
            ),
            "cash_drag_rule": (
                "Record uninvested cash drag and any funding-source opportunity cost as explicit "
                "ledger fields rather than hiding them in residual performance."
            ),
            "owner_reapproval_required_for": [
                "increasing pilot capital or risk budget",
                "changing the selected product or listing",
                "changing benchmark identity",
                "changing funding source",
                "continuing after a hard stop or material process breach",
            ],
        },
        "cost_and_tax_protocol": {
            "cost_fields": [
                "ongoing charges or total expense ratio",
                "management and fund-of-funds layered fees if disclosed",
                "bid-ask half spread",
                "observed NAV deviation at entry and review marks",
                "broker commissions and exchange fees",
                "FX conversion or hedge-related cost where applicable",
                "Dutch tax and withholding treatment once authenticated",
                "cash drag and funding-source opportunity cost",
            ],
            "execution_cost_rule": (
                "Before any owner-authorized pilot, use only hash-bound quote/depth and NAV-deviation "
                "evidence; after a pilot, use actual fills if and only if owner authorization created them."
            ),
            "tax_measurement_rule": (
                "No after-tax product ranking or vehicle-specific admission is allowed until the "
                "Dutch tax specialist response is authenticated and separately reviewed."
            ),
            "blocked_until_tax_confirmation": [
                "after_tax_candidate_ranking",
                "vehicle_specific_tax_admission",
                "qualified tax advice claims",
            ],
            "allowed_before_tax_confirmation": [
                "pre-tax reporting",
                "clearly labeled provisional after-tax sensitivity",
                "tax evidence collection and specialist question refinement",
            ],
        },
        "measurement_schedule": {
            "pre_pilot_inputs": [
                "future pre-registered read-only quote/depth observations",
                "hash-bound official NAV snapshots",
                "authenticated Dutch tax response when received",
                "owner pilot authorization packet if later approved",
            ],
            "pilot_ledger_fields": [
                "decision_date",
                "selected_product_identity",
                "benchmark_identity",
                "funding_source",
                "owner_approved_pilot_size",
                "entry_quote_depth_hash",
                "entry_nav_snapshot_hash",
                "actual_fill_records_hash_if_any",
                "ongoing_cost_fields",
                "tax_treatment_reference_hash",
                "monthly_mark",
                "course_correction_decision",
            ],
            "cadence": (
                "Pre-pilot evidence follows due read-only windows; if a pilot is later approved, "
                "ledger review cadence is monthly with event reviews only for objective triggers."
            ),
            "maturity_labels": [
                {
                    "label": "pre_pilot_design_only",
                    "requirements": "rules sealed; no selected product, pilot, capital, order or trade authority",
                    "admission_effect": "none",
                },
                {
                    "label": "early_pilot_monitoring",
                    "requirements": "first valid owner-authorized pilot mark and evidence hashes, if a pilot is approved",
                    "admission_effect": "none",
                },
                {
                    "label": "provisional_operating_evidence",
                    "requirements": "at least three month-end marks or sixty calendar days after an approved pilot start",
                    "admission_effect": "none",
                },
                {
                    "label": "annual_context",
                    "requirements": "twelve month-end marks after an approved pilot start",
                    "admission_effect": "none",
                },
            ],
            "forward_evidence_use": (
                "Forward evidence updates confidence, sizing and stop/review decisions; it is not "
                "a guarantee of future returns and is not required to accumulate for years before "
                "a bounded owner-authorized pilot can begin."
            ),
        },
        "course_correction_protocol": {
            "review_cadence": "Monthly by default, with event reviews only for objective pre-registered triggers.",
            "objective_review_triggers": [
                "authenticated tax response changes after-tax feasibility",
                "execution/NAV-deviation review fails or materially exceeds pre-registered review bands",
                "contract identity, listing, currency or hedge semantics break",
                "official document, NAV source or market-data source becomes unavailable or unhashable",
                "actual fills in a later pilot materially differ from pre-pilot quote/depth evidence",
                "owner-approved pilot drawdown or volatility guardrail is breached",
            ],
            "forbidden_triggers": [
                "panic reaction to a short-term price move",
                "hindsight optimization after seeing pilot outcomes",
                "changing rules because a different product recently outperformed",
                "unstated discretionary override by the model",
            ],
            "allowed_decisions": [
                "continue evidence collection",
                "pause or kill due diligence",
                "reduce or stop a later owner-approved pilot",
                "request a new owner decision",
                "open a new independently reviewed successor artifact",
            ],
            "change_control": (
                "Any material rule change requires a new versioned artifact before using the changed "
                "rule on future observations."
            ),
        },
        "falsification_and_stop_review_protocol": {
            "hard_process_failures": [
                "any account, portfolio, order, execution or trade request before explicit owner authorization",
                "raw private observation rows published in a public artifact",
                "input hash or identity mismatch after artifact publication",
            ],
            "research_kill_or_pause_conditions": [
                "Dutch tax response cannot support vehicle-specific feasibility",
                "execution/NAV-deviation evidence remains unavailable or fails review after sufficient windows",
                "official documents contradict current identity, currency or hedge interpretation",
                "market-data entitlement or venue routing cannot produce clean evidence",
            ],
            "pilot_stop_or_reduce_conditions": [
                "owner-approved drawdown, risk or liquidity guardrail is breached",
                "actual fills materially worse than pre-pilot execution evidence",
                "tax or regulatory interpretation changes materially",
                "benchmark or funding source can no longer be measured cleanly",
            ],
            "review_disposition_rule": [
                "every pause, kill, reduce or continue decision must cite the exact trigger and evidence hash",
                "lack of a clear trigger defaults to no course-correction action",
            ],
        },
        "publication_and_privacy": {
            "private_inputs": [
                "raw IBKR quote/depth observations",
                "raw future fill records if an owner-authorized pilot later exists",
                "private account-specific pilot sizing details unless separately authorized for publication",
            ],
            "public_outputs": [
                "artifact hashes",
                "gate statuses",
                "evidence counts and public summary statistics",
                "course-correction decisions without raw private rows",
            ],
            "raw_private_rows_published": False,
            "performance_publication_before_pilot": False,
        },
        "interpretation": {
            "result_label": "FORWARD_LEDGER_RULES_SEALED_NOT_LEDGER_ACTIVATION",
            "forward_ledger_rules_sealed": True,
            "ledger_activated": False,
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "The forward-ledger process blocker is reduced because benchmark, funding, cost and course-correction rules are now preregistered.",
                "The ledger itself is not active and cannot start until exact selection, tax, execution evidence, owner pilot authorization and owner capital/risk sizing are separately approved.",
                "Forward evidence is framed as adaptive evidence for future sizing and course-correction, not as a guarantee or a multi-year admission prerequisite.",
                "No return ranking, historical performance claim, after-tax ranking or product admission was made.",
            ],
            "remaining_blockers": [
                "Collect DBMFE and MFEH execution/NAV-deviation evidence over future valid windows.",
                "Obtain authenticated Dutch tax and withholding response.",
                "Prepare a separate owner exact-selection and learning-pilot packet only after tax and execution gates clear.",
                "Owner must choose pilot capital/risk point and funding source before any ledger activation.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "performance_or_return_inputs_used": False,
            "exact_product_selected": False,
            "candidate_admission_or_allocation": False,
            "benchmark_rule_bound": True,
            "funding_rule_bound": True,
            "cost_tax_rule_bound": True,
            "course_correction_rule_bound": True,
            "tax_gate_still_blocked": True,
            "execution_gate_still_blocked": True,
            "ledger_activation_authority_absent": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Keep this preregistration bound into Rank 3 gate-state and any later owner exact-selection or pilot packet.",
            "Continue collecting only future due-window read-only execution/NAV evidence.",
            "Wait for authenticated Dutch tax evidence before any after-tax ranking or vehicle-specific admission.",
            "Keep exact selection, learning pilot, allocation, orders and trades closed.",
        ],
    }
    issues = policy.validate_forward_ledger_preregistration(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    lines = [
        "# V22 Layer 1 Rank 3 Managed-Futures Forward-Ledger Preregistration",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        "- Forward-ledger benchmark, funding, cost and course-correction rules are sealed.",
        "- The ledger is not active.",
        "- No product is selected.",
        "- No candidate is admitted.",
        "- No pilot, allocation, order or trade authority exists.",
        "",
        "## What Remains Blocked",
        "",
    ]
    lines.extend(f"- {item}" for item in payload["interpretation"]["remaining_blockers"])
    lines.extend(["", "## Course-Correction Boundary", ""])
    lines.extend(f"- {item}" for item in payload["course_correction_protocol"]["objective_review_triggers"])
    lines.extend(["", "## Next Actions", ""])
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_forward_ledger_preregistration(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
