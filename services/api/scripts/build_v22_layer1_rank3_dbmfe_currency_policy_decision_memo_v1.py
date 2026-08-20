"""Build the V22 Rank 3 DBMFE currency-policy owner decision memo."""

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

from app.fund_policy import v22_layer1_rank3_dbmfe_currency_policy_decision_memo as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-dbmfe-currency-policy-decision-memo-v1-2026-08-20.md"

SEMANTIC_REVIEW_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-semantic-review-v1-2026-08-20.json"
EXACT_SELECTION_RUBRIC_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-exact-selection-rubric-v1-2026-08-20.json"
IDENTITY_RECONCILIATION_PATH = DOCS_ROOT / "v22-layer1-rank3-dbmfe-identity-reconciliation-v1-2026-08-20.json"
FX_OWNER_ACCEPTANCE_PATH = DOCS_ROOT / "stage3-outcome-FX-policy-v3-owner-acceptance-2026-08-09.json"
FX_PROPOSAL_PATH = DOCS_ROOT / "stage3-outcome-FX-policy-proposal-v3-2026-08-09.json"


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


def build_artifact() -> dict[str, Any]:
    semantic = _load_json(SEMANTIC_REVIEW_PATH)
    exact_rubric = _load_json(EXACT_SELECTION_RUBRIC_PATH)
    identity = _load_json(IDENTITY_RECONCILIATION_PATH)
    fx_acceptance = _load_json(FX_OWNER_ACCEPTANCE_PATH)
    fx_proposal = _load_json(FX_PROPOSAL_PATH)
    reviews = {item["subject_id"]: item for item in semantic["subject_semantic_reviews"]}
    dbmfe = reviews["managed-futures-imgp-r-eur"]
    currency = dbmfe["currency_and_hedge"]
    if currency["issuer_currency_hedged_flag"] is not False:
        raise ValueError("DBMFE is unexpectedly hedged")
    if identity["identity_gate_result"]["core_identity_matched"] is not True:
        raise ValueError("DBMFE identity is not reconciled")
    if exact_rubric["queue_decision"]["next_workstream_priority"] != "DBMFE_FIRST_NONRETURN_GATES":
        raise ValueError("DBMFE is no longer the next workstream")
    if fx_acceptance["authorization"]["selection"] is not False or fx_proposal["authority"]["selection_authorized"] is not False:
        raise ValueError("Prior FX policy unexpectedly authorizes selection")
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
            "semantic_review": _file_reference(SEMANTIC_REVIEW_PATH, "semantic review proving DBMFE unhedged status and USD accounting currency"),
            "exact_selection_rubric": _file_reference(EXACT_SELECTION_RUBRIC_PATH, "non-return rubric prioritizing DBMFE but not selecting it"),
            "dbmfe_identity_reconciliation": _file_reference(IDENTITY_RECONCILIATION_PATH, "DBMFE core identity reconciliation with venue caveats"),
            "outcome_fx_policy_v3_owner_acceptance": _file_reference(FX_OWNER_ACCEPTANCE_PATH, "owner accepted FX measurement construction authority only, not selection"),
            "outcome_fx_policy_v3_proposal": _file_reference(FX_PROPOSAL_PATH, "accepted FX measurement policy proposal preserving EUR measurement convention"),
        },
        "currency_facts": {
            "owner_reporting_currency": "EUR",
            "fund_accounting_currency": currency["fund_accounting_currency"],
            "share_currency": currency["share_currency"],
            "issuer_currency_hedged_flag": currency["issuer_currency_hedged_flag"],
            "share_class_hedge_indicator": currency["share_class_hedge_indicator"],
            "problem_statement": "DBMFE is operationally cleaner but gives an EUR owner exposure to an unhedged share class of a USD-accounting-currency fund.",
            "decision_needed": "Owner must decide whether unhedged DBMFE may continue toward future exact selection, or whether managed futures should wait for a hedged class such as MFEH after its blockers clear.",
        },
        "decision_options": [
            {
                "option_id": "A_REJECT_UNHEDGED_DBMFE",
                "label": "Reject unhedged DBMFE",
                "decision": "Do not let DBMFE advance beyond research documentation unless a hedged alternative clears gates.",
                "when_reasonable": "Best if the managed-futures role is meant to diversify portfolio risks without adding discretionary USD currency exposure.",
                "tradeoff": "Avoids unhedged-currency mismatch but may delay or prevent the managed-futures sleeve if MFEH remains blocked or too illiquid.",
                "effect_on_rank3": "DBMFE becomes held; MFEH stays hard-blocked until English KID or translation gate resolves.",
                "capital_authority_created": False,
            },
            {
                "option_id": "B_CONTINUE_READ_ONLY_GATES_NO_SELECTION",
                "label": "Continue read-only gates",
                "decision": "Keep DBMFE first for non-return evidence work while preserving no-selection status until a later owner currency decision.",
                "when_reasonable": "Best if the owner wants more execution, NAV-deviation, tax and implementation evidence before deciding on unhedged exposure.",
                "tradeoff": "Preserves momentum without capital risk, but does not resolve the selection blocker.",
                "effect_on_rank3": "Build execution/NAV-deviation plan and tax evidence next; exact selection remains forbidden.",
                "capital_authority_created": False,
            },
            {
                "option_id": "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE",
                "label": "Accept unhedged fit",
                "decision": "Permit DBMFE to pass the currency-policy gate for future exact-selection consideration, subject to all other gates.",
                "when_reasonable": "Best only if the owner intentionally accepts USD-linked unhedged currency behavior as part of the managed-futures diversifier role.",
                "tradeoff": "Clears a major blocker but increases the need for strict sizing, stress, drawdown and course-correction guardrails.",
                "effect_on_rank3": "Currency-policy gate may be marked pass in a future artifact, but no capital authority exists until separate admission and pilot gates pass.",
                "capital_authority_created": False,
            },
        ],
        "recommended_process_position": {
            "position": "CONTINUE_READ_ONLY_NONRETURN_GATES_WHILE_OWNER_DECIDES",
            "reason": "Execution/NAV-deviation and tax evidence can be collected without accepting unhedged exposure or selecting the product.",
            "allowed_now": [
                "execution_and_nav_deviation_evidence_plan",
                "vehicle_specific_tax_evidence_request",
                "MFEH_english_kid_recheck_or_translation_gate_design",
            ],
            "forbidden_until_owner_acceptance": [
                "exact_product_selection",
                "candidate_admission",
                "learning_pilot_authorization",
                "allocation",
                "orders",
                "trades",
            ],
        },
        "owner_decision_request": {
            "decision_status": "OWNER_DECISION_REQUIRED_NOT_RECORDED",
            "allowed_owner_responses": [
                "A_REJECT_UNHEDGED_DBMFE",
                "B_CONTINUE_READ_ONLY_GATES_NO_SELECTION",
                "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE",
            ],
            "default_until_owner_decision": "NO_EXACT_SELECTION_NO_ADMISSION_NO_CAPITAL",
            "required_owner_statement_template": (
                "Owner chooses <A_REJECT_UNHEDGED_DBMFE | B_CONTINUE_READ_ONLY_GATES_NO_SELECTION | "
                "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE> for V22 Rank 3 DBMFE currency policy. "
                "This authorizes no selection, admission, allocation, orders or trades unless separately stated in a later exact gate."
            ),
        },
        "interpretation": {
            "result_label": "CURRENCY_POLICY_DECISION_REQUEST_ONLY",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "DBMFE's evidence advantage is operational/documentary, not a currency-policy approval.",
                "The prior FX policy supports EUR measurement mechanics; it does not authorize selecting an unhedged USD-accounting-currency exposure.",
                "The safest process is to continue read-only execution, NAV-deviation and tax gates while preserving no-selection status.",
                "An explicit owner response is needed before the currency-policy gate can pass.",
            ],
            "remaining_blockers": [
                "Owner currency-policy decision for DBMFE unhedged exposure.",
                "Dutch tax and withholding treatment.",
                "Prospective executable quote/depth/fill/NAV-deviation evidence.",
                "Forward ledger benchmark/funding/cost/course-correction preregistration.",
                "MFEH English KID or owner-approved translation gate if the hedged route remains preferred.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "prior_fx_policy_bound": True,
            "dbmfe_unhedged_caveat_preserved": True,
            "owner_decision_recorded": False,
            "performance_or_return_inputs_used": False,
            "after_tax_candidate_ranking_made": False,
            "no_candidate_admission_or_allocation": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Build the DBMFE execution/NAV-deviation evidence plan under read-only constraints.",
            "Prepare a vehicle-specific Dutch tax evidence request for DBMFE/MFEH.",
            "Await explicit owner currency-policy response before marking the currency gate pass.",
            "If owner chooses B, continue evidence work only; if C, later update the rubric after other gates are ready.",
        ],
    }
    issues = policy.validate_currency_policy_memo(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    facts = payload["currency_facts"]
    lines = [
        "# V22 Layer 1 Rank 3 DBMFE Currency-Policy Decision Memo",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Decision Needed",
        "",
        (
            "DBMFE is operationally cleaner than MFEH right now, but it is not currency hedged. "
            "The owner must decide whether an unhedged EUR share class of a USD-accounting-currency "
            "fund can continue toward future exact selection."
        ),
        "",
        f"- Owner reporting currency: {facts['owner_reporting_currency']}",
        f"- Fund accounting currency: {facts['fund_accounting_currency']}",
        f"- Share currency: {facts['share_currency']}",
        f"- Issuer currency-hedged flag: {facts['issuer_currency_hedged_flag']}",
        "",
        "## Options",
        "",
    ]
    for option in payload["decision_options"]:
        lines.append(f"- {option['option_id']}: {option['label']} - {option['effect_on_rank3']}")
    lines.extend(
        [
            "",
            "## Recommended Process",
            "",
            (
                "Continue read-only non-return gates while the owner decides. This allows execution, "
                "NAV-deviation and tax evidence work to proceed without accepting unhedged exposure "
                "or selecting the product."
            ),
            "",
            "## Boundary",
            "",
            "No product is selected. No candidate is admitted. No allocation, order or trade authority exists.",
            "",
            "## Next Actions",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_currency_policy_memo(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
