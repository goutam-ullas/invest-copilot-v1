"""Build receipt for V22 first-slate selected research artifacts 2-4."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_selected_research_artifacts as selected_policy  # noqa: E402


AS_OF_DATE = "2026-08-19"
DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = (
    DOCS_ROOT / "v22-first-slate-selected-research-artifacts-v1-2026-08-19.json"
)
OUTPUT_MD = DOCS_ROOT / "v22-first-slate-selected-research-artifacts-v1-2026-08-19.md"

EQUITY_PREREG = DOCS_ROOT / "v22-equity-architecture-exact-ucits-prereg-v1-2026-08-19.md"
QV_REVIEW = DOCS_ROOT / "v22-avwc-spyi-qv-fidelity-review-v1-2026-08-19.md"
BNP_PACK = DOCS_ROOT / "v22-bnp-managed-futures-direct-evidence-pack-v1-2026-08-19.md"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_reference(path: Path) -> dict[str, str]:
    return {"path": str(path.relative_to(REPO_ROOT)), "sha256": _sha256(path)}


def build_artifact() -> dict[str, Any]:
    selected_artifacts = [
        {
            "queue_rank": 2,
            "candidate_id": "slate-v1-equity-architecture-exact-ucits",
            "registry_idea_id": "v22-equity-architecture-60-25-10-5",
            "artifact_type": "preregistration",
            "artifact_path": str(EQUITY_PREREG.relative_to(REPO_ROOT)),
            "sha256": _sha256(EQUITY_PREREG),
            "current_v22_state": "TESTABLE_CANDIDATE",
            "current_decision": "PREREGISTERED_FOR_DATA_FITNESS_ONLY_NO_OUTCOME_ACCESS",
            "next_required_event": "Read-only IBKR contract responses, hash-bound return histories, EXUS route decision and liquidity observations.",
            "capital_authority": False,
        },
        {
            "queue_rank": 3,
            "candidate_id": "slate-v1-avwc-spyi-qv-fidelity",
            "registry_idea_id": "v22-avwc-spyi-challenger",
            "artifact_type": "fidelity_review",
            "artifact_path": str(QV_REVIEW.relative_to(REPO_ROOT)),
            "sha256": _sha256(QV_REVIEW),
            "current_v22_state": "FORWARD_EVIDENCE",
            "current_decision": "CONTINUE_FORWARD_AND_FIDELITY_RESEARCH_ONLY",
            "next_required_event": "Owner decision on Avantis enriched-field request versus licensed security-factor data after direct field source census; continue F3 accrual.",
            "capital_authority": False,
        },
        {
            "queue_rank": 4,
            "candidate_id": "slate-v1-bnp-managed-futures-direct-evidence",
            "registry_idea_id": "v22-managed-futures-bnp-route",
            "artifact_type": "direct_evidence_pack",
            "artifact_path": str(BNP_PACK.relative_to(REPO_ROOT)),
            "sha256": _sha256(BNP_PACK),
            "current_v22_state": "MECHANISM_CANDIDATE",
            "current_decision": "CONTINUE_DIRECT_EVIDENCE_COLLECTION_ONLY",
            "next_required_event": "Five complete liquidity sessions, full methodology request outcome, exact-account eligibility evidence and current full governing document status.",
            "capital_authority": False,
        },
    ]

    return {
        "schema_version": selected_policy.SCHEMA_VERSION,
        "artifact": selected_policy.ARTIFACT,
        "as_of_date": AS_OF_DATE,
        "owner_profile_id": selected_policy.OWNER_PROFILE_ID,
        "status": selected_policy.STATUS,
        "authority": selected_policy.AUTHORITY,
        "scope": {
            "source_slate_id": "v22-slate-2026-08-19-layer1-first",
            "covered_slate_ranks": [2, 3, 4],
            "excluded_rank_1_handled_elsewhere": True,
            "rank_1_external_session_note": (
                "The 'Assess 10-year...' session continues the D3/D7 baseline "
                "decision-kit work under its pre-registered schedule."
            ),
        },
        "input_references": {
            "candidate_origination_slate_v1": _file_reference(
                DOCS_ROOT / "v22-candidate-origination-slate-v1-2026-08-19.json"
            ),
            "equity_architecture_result_v3": _file_reference(
                DOCS_ROOT / "v20-global-equity-architecture-result-v3-2026-08-19.json"
            ),
            "equity_architecture_terminal_assessment": _file_reference(
                DOCS_ROOT / "eqa2-equity-architecture-terminal-assessment-2026-08-19.md"
            ),
            "qv_confidence_result_v3": _file_reference(
                DOCS_ROOT / "v20-qv-confidence-result-v3-2026-08-19.json"
            ),
            "qv_terminal_assessment": _file_reference(
                DOCS_ROOT / "v20-qv-and-global-equity-terminal-assessment-2026-08-19.md"
            ),
            "qv_holdings_fidelity_result": _file_reference(
                DOCS_ROOT / "d5-qv-equity-etf-fidelity-result-v1-2026-08-18.json"
            ),
            "qv_f3_ledger_declaration": _file_reference(
                DOCS_ROOT / "d5-factor-satellite-f3-ledger-declaration-v3-2026-08-17.json"
            ),
            "managed_futures_roster": _file_reference(
                DOCS_ROOT / "v17-g1-funded-managed-futures-roster-v1-2026-08-18.md"
            ),
            "managed_futures_product_route_evidence": _file_reference(
                DOCS_ROOT / "v17-g1-g2-product-route-evidence-v1-2026-08-18.json"
            ),
            "managed_futures_bnp_document_receipt": _file_reference(
                DOCS_ROOT / "v17-g1-bnp-operational-document-receipt-v1-2026-08-18.json"
            ),
            "managed_futures_bnp_liquidity_installation": _file_reference(
                DOCS_ROOT
                / "v17-g1-bnp-liquidity-series-installation-receipt-v1-2026-08-18.json"
            ),
            "managed_futures_bnp_first_observation": _file_reference(
                DOCS_ROOT / "v17-g1-bnp-liquidity-observation-v1-2026-08-18.json"
            ),
            "managed_futures_bnp_index_assessment": _file_reference(
                DOCS_ROOT / "v17-g1-bnp-index-description-assessment-v1-2026-08-18.md"
            ),
            "equity_architecture_ucits_census_result": _file_reference(
                DOCS_ROOT / "v22-equity-architecture-ucits-census-result-v1-2026-08-19.json"
            ),
            "qv_fidelity_refresh_result": _file_reference(
                DOCS_ROOT / "v22-avwc-spyi-fidelity-refresh-result-v1-2026-08-19.json"
            ),
            "managed_futures_bnp_next_gate_status": _file_reference(
                DOCS_ROOT / "v22-bnp-managed-futures-next-gate-status-v1-2026-08-19.json"
            ),
        },
        "selected_artifacts": selected_artifacts,
        "aggregate_results": {
            "installed_artifact_count": len(selected_artifacts),
            "covered_queue_ranks": [2, 3, 4],
            "rank_1_excluded_by_owner_direction": True,
            "capital_authority_present": False,
            "current_work_status": "first_slate_items_2_to_4_have_first_research_artifacts",
        },
        "next_actions": [
            "Use the installed UCITS census and binding-preparation receipts to collect read-only contract responses, hash-bound histories and the ex-USA route decision.",
            "Use the installed AVWC direct factor-field source census to prepare the issuer/vendor data decision while F3 accrues.",
            "Use the installed BNP next-gate status to mature liquidity sessions and resolve methodology, document and account-eligibility blockers.",
            "Do not prepare any pilot package until portfolio utility, guardrails and owner learning-pilot budget exist.",
        ],
    }


def write_markdown(artifact: dict[str, Any]) -> None:
    lines = [
        "# V22 First-Slate Selected Research Artifacts V1",
        "",
        f"**Date:** {artifact['as_of_date']}",
        f"**Owner profile:** `{artifact['owner_profile_id']}`",
        f"**Status:** {artifact['status']}",
        "",
        "## Scope",
        "",
        artifact["scope"]["rank_1_external_session_note"],
        "",
        "## Installed Artifacts",
        "",
        "| Queue rank | Candidate | Artifact | Decision | Next event |",
        "| ---: | --- | --- | --- | --- |",
    ]
    for item in artifact["selected_artifacts"]:
        lines.append(
            "| "
            + " | ".join(
                [
                    str(item["queue_rank"]),
                    item["candidate_id"],
                    item["artifact_path"],
                    item["current_decision"],
                    item["next_required_event"],
                ]
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "## Authority",
            "",
            "These artifacts define research gates only. They do not admit candidates, authorize pilots, select risk points, allocate capital, place orders or trade.",
            "",
            "## Next Actions",
            "",
        ]
    )
    for action in artifact["next_actions"]:
        lines.append(f"- {action}")
    lines.append("")
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    OUTPUT_JSON.write_text(json.dumps(artifact, indent=2, sort_keys=True), encoding="utf-8")
    write_markdown(artifact)
    errors = selected_policy.validate_selected_research_artifacts(OUTPUT_JSON)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(json.dumps(selected_policy.summarize_selected_research_artifacts(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
