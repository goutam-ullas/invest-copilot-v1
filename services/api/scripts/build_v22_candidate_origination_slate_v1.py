"""Build the first V22 process-generated candidate-origination slate."""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_candidate_origination_slate as slate_policy  # noqa: E402


AS_OF_DATE = "2026-08-19"
DOCS_ROOT = REPO_ROOT / "docs/fund"
ATLAS_ROOT = DOCS_ROOT / "mechanism-atlas"

IDEA_REGISTRY_PATH = DOCS_ROOT / "v22-idea-registry-initial-2026-08-19.json"
ATLAS_MANIFEST_PATH = ATLAS_ROOT / "v22-mechanism-atlas-manifest-2026-08-19.json"
DATA_BED_MANIFEST_PATH = (
    ATLAS_ROOT / "v22-layer1-global-data-bed-manifest-2026-08-19.json"
)
SCORECARDS_PATH = ATLAS_ROOT / "v22-layer1-mechanism-scorecards-v1-2026-08-19.json"
MECHANISM_TESTS_PATH = (
    ATLAS_ROOT / "v22-layer1-mechanism-tests-v1-2026-08-19.json"
)
INTEGRATED_QUALITY_REGIME_MAP_PATH = (
    ATLAS_ROOT / "v22-layer1-integrated-quality-regime-map-v1-2026-08-19.json"
)

OUTPUT_JSON = DOCS_ROOT / "v22-candidate-origination-slate-v1-2026-08-19.json"
OUTPUT_MD = DOCS_ROOT / "v22-candidate-origination-slate-v1-2026-08-19.md"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_reference(path: Path) -> dict[str, str]:
    return {"path": str(path.relative_to(REPO_ROOT)), "sha256": _sha256(path)}


def _score(**values: int) -> dict[str, int]:
    missing = set(slate_policy.SCORE_DIMENSIONS) - set(values)
    extra = set(values) - set(slate_policy.SCORE_DIMENSIONS)
    if missing or extra:
        raise ValueError(f"score dimension mismatch missing={missing} extra={extra}")
    return {dimension: int(values[dimension]) for dimension in slate_policy.SCORE_DIMENSIONS}


def _candidate(
    *,
    rank: int,
    candidate_id: str,
    candidate_name: str,
    lane: str,
    intended_role: str,
    mechanism_ids: list[str],
    portfolio_gap: str,
    thesis_action_pair: str,
    exact_expression_or_research_expression: str,
    registry_idea_id: str,
    recommended_v22_entry_state: str,
    key_blockers: list[str],
    score_breakdown: dict[str, int],
    disposition: str,
    rationale: str,
) -> dict[str, Any]:
    return {
        "rank": rank,
        "candidate_id": candidate_id,
        "candidate_name": candidate_name,
        "lane": lane,
        "intended_role": intended_role,
        "mechanism_ids": mechanism_ids,
        "portfolio_gap": portfolio_gap,
        "thesis_action_pair": thesis_action_pair,
        "exact_expression_or_research_expression": exact_expression_or_research_expression,
        "registry_idea_id": registry_idea_id,
        "recommended_v22_entry_state": recommended_v22_entry_state,
        "key_blockers": key_blockers,
        "score_breakdown": score_breakdown,
        "total_score": sum(score_breakdown.values()),
        "disposition": disposition,
        "capital_authority": False,
        "rationale": rationale,
    }


def _build_candidates() -> list[dict[str, Any]]:
    candidates = [
        _candidate(
            rank=1,
            candidate_id="slate-v1-baseline-frontier-decision-kit",
            candidate_name="D3/D7 baseline frontier decision kit",
            lane="baseline_improvement",
            intended_role="baseline allocation spine",
            mechanism_ids=[
                "mech-global-equity-risk-premium",
                "mech-duration-real-rate",
                "mech-inflation-real-assets",
                "mech-liquidity-forced-selling-crowding",
            ],
            portfolio_gap=(
                "The owner still needs a selected baseline risk point before any "
                "active or diversifier candidate can be judged against the actual portfolio."
            ),
            thesis_action_pair=(
                "Given the owner constraints and the D1-D7 evidence, select no "
                "portfolio action now, but complete the read-only D3/D7 decision "
                "kit so the eventual baseline is explicit before new risk is considered."
            ),
            exact_expression_or_research_expression=(
                "R04-R16 frontier decision kit with same-snapshot D3 transition "
                "costs and D7 owner utility framing."
            ),
            registry_idea_id="v22-baseline-frontier-r04-r16",
            recommended_v22_entry_state="BASELINE_SPINE_INPUT",
            key_blockers=[
                "D3 needs five complete sessions for provisional transition evidence.",
                "The owner has not selected a risk point or authorized implementation.",
            ],
            score_breakdown=_score(
                portfolio_gap_relevance=5,
                mechanism_strength=4,
                evidence_availability=5,
                falsifiability=5,
                investability=5,
                cost_tax_liquidity_quality=4,
                downside_if_wrong=5,
                learning_value=4,
            ),
            disposition="SELECT_FOR_RESEARCH",
            rationale=(
                "The baseline is the denominator for every later idea. It has the "
                "highest process priority because it reduces decision ambiguity "
                "without adding capital authority."
            ),
        ),
        _candidate(
            rank=2,
            candidate_id="slate-v1-equity-architecture-exact-ucits",
            candidate_name="Exact UCITS global-equity architecture challenger",
            lane="implementation_improvement",
            intended_role="equity sleeve implementation and concentration control",
            mechanism_ids=[
                "mech-global-equity-risk-premium",
                "mech-liquidity-forced-selling-crowding",
            ],
            portfolio_gap=(
                "SPYI is the least-assumption global beta control, but the owner "
                "still needs to know whether regional concentration can be reduced "
                "without excess cost, tax drag or tracking regret."
            ),
            thesis_action_pair=(
                "Given the measured global equity premium and concentration-risk "
                "lesson, test a frozen 60/25/10/5 regional UCITS implementation "
                "against SPYI only on exact cost, tax, withholding and tracking terms."
            ),
            exact_expression_or_research_expression=(
                "Frozen 60/25/10/5 regional equity challenger versus SPYI, using "
                "exact EEA/UCITS instruments only after a preregistered cost and "
                "withholding review."
            ),
            registry_idea_id="v22-equity-architecture-60-25-10-5",
            recommended_v22_entry_state="TESTABLE_CANDIDATE",
            key_blockers=[
                "Exact UCITS product set not frozen.",
                "Withholding, tax, tracking, spread and cost analysis incomplete.",
            ],
            score_breakdown=_score(
                portfolio_gap_relevance=4,
                mechanism_strength=4,
                evidence_availability=4,
                falsifiability=5,
                investability=4,
                cost_tax_liquidity_quality=5,
                downside_if_wrong=4,
                learning_value=4,
            ),
            disposition="SELECT_FOR_RESEARCH",
            rationale=(
                "This is the cleanest post-baseline implementation question: it "
                "uses the strongest Layer 1 mechanism but asks a narrow exact-product question."
            ),
        ),
        _candidate(
            rank=3,
            candidate_id="slate-v1-avwc-spyi-qv-fidelity",
            candidate_name="AVWC/SPYI broad quality-value fidelity review",
            lane="return_enhancement",
            intended_role="equity sleeve return-improvement research",
            mechanism_ids=["mech-quality-value-profitability"],
            portfolio_gap=(
                "The broad QV premise survived in U.S. PIT evidence, but the custom "
                "concentrated expression failed and exact ETF mappings have not earned admission."
            ),
            thesis_action_pair=(
                "Given the expression-penalized QV mechanism prior, continue AVWC/SPYI "
                "forward and holdings-fidelity research to see whether a diversified "
                "expression deserves a future utility review."
            ),
            exact_expression_or_research_expression=(
                "AVWC versus SPYI holdings, spread, cost and forward-evidence review; "
                "no inherited alpha from QDVB/QDVI or the rejected top-50 construction."
            ),
            registry_idea_id="v22-avwc-spyi-challenger",
            recommended_v22_entry_state="FORWARD_EVIDENCE",
            key_blockers=[
                "Direct AVWC country, sector, valuation, profitability and company-size fields remain unresolved after source census.",
                "Forward evidence is immature.",
                "Portfolio utility and guardrail artifacts do not exist.",
            ],
            score_breakdown=_score(
                portfolio_gap_relevance=4,
                mechanism_strength=3,
                evidence_availability=3,
                falsifiability=4,
                investability=4,
                cost_tax_liquidity_quality=4,
                downside_if_wrong=3,
                learning_value=5,
            ),
            disposition="SELECT_FOR_RESEARCH",
            rationale=(
                "QV remains worth studying, but only through diversified mechanism "
                "fidelity, direct field access and forward evidence. This keeps the "
                "learning path alive without reviving failed concentrated mappings."
            ),
        ),
        _candidate(
            rank=4,
            candidate_id="slate-v1-bnp-managed-futures-direct-evidence",
            candidate_name="BNP managed-futures direct evidence route",
            lane="diversifier_resilience",
            intended_role="crisis and inflation-resilience diversifier research",
            mechanism_ids=[
                "mech-trend-following-managed-futures",
                "mech-liquidity-forced-selling-crowding",
            ],
            portfolio_gap=(
                "The baseline still lacks a directly evidenced liquid diversifier "
                "that can help when equity and duration both struggle."
            ),
            thesis_action_pair=(
                "Given insufficient direct trend evidence, collect exact BNP product "
                "documents, account eligibility, liquidity observations and strategy "
                "history before any managed-futures candidate can move beyond mechanism-candidate status."
            ),
            exact_expression_or_research_expression=(
                "BNP Paribas managed-futures route already identified in G1; direct "
                "evidence pack must include documents, eligibility, spreads, volume, "
                "history and after-cost role fit."
            ),
            registry_idea_id="v22-managed-futures-bnp-route",
            recommended_v22_entry_state="MECHANISM_CANDIDATE",
            key_blockers=[
                "Direct managed-futures mechanism evidence is not installed.",
                "BNP account eligibility and complete product documents are unresolved.",
                "Five and twenty complete Euronext Paris liquidity sessions have not matured.",
            ],
            score_breakdown=_score(
                portfolio_gap_relevance=5,
                mechanism_strength=2,
                evidence_availability=2,
                falsifiability=4,
                investability=3,
                cost_tax_liquidity_quality=2,
                downside_if_wrong=4,
                learning_value=5,
            ),
            disposition="SELECT_FOR_RESEARCH",
            rationale=(
                "The portfolio need is high, but Layer 1 deliberately keeps trend "
                "at seed prior until direct data exists. That makes this a data-acquisition "
                "priority, not a capital candidate."
            ),
        ),
        _candidate(
            rank=5,
            candidate_id="slate-v1-d6-scenario-guardrail-research",
            candidate_name="Scenario guardrail research from D6",
            lane="scenario_weakness",
            intended_role="baseline stress and course-correction rule research",
            mechanism_ids=[
                "mech-duration-real-rate",
                "mech-inflation-real-assets",
                "mech-liquidity-forced-selling-crowding",
            ],
            portfolio_gap=(
                "The Layer 1 duration, inflation and liquidity tests show regime-dependent "
                "risk, but the fund has not converted those findings into objective guardrail rules."
            ),
            thesis_action_pair=(
                "Given mixed duration/inflation evidence, design non-tactical guardrail "
                "tests that define when to review risk rather than panic-react or forecast-trade."
            ),
            exact_expression_or_research_expression=(
                "D6 scenario and guardrail research linked to inflation shocks, rate "
                "shocks, credit busts and liquidity stress; no tactical allocation signal."
            ),
            registry_idea_id="v22-d6-prospective-probabilities",
            recommended_v22_entry_state="TESTABLE_CANDIDATE",
            key_blockers=[
                "Forecast probabilities are unproven and noncritical.",
                "Guardrail triggers need point-in-time definitions and false-positive cost analysis.",
            ],
            score_breakdown=_score(
                portfolio_gap_relevance=4,
                mechanism_strength=3,
                evidence_availability=2,
                falsifiability=4,
                investability=1,
                cost_tax_liquidity_quality=4,
                downside_if_wrong=5,
                learning_value=3,
            ),
            disposition="DEFER_AT_ORIGINATION",
            rationale=(
                "This is useful risk-process research, but it should not distract "
                "from baseline completion or direct diversifier evidence."
            ),
        ),
        _candidate(
            rank=6,
            candidate_id="slate-v1-cat-bonds-emd-census",
            candidate_name="Cat-bond and EMD exact data census",
            lane="diversifier_resilience",
            intended_role="unresolved diversifier census",
            mechanism_ids=[
                "mech-inflation-real-assets",
                "mech-liquidity-forced-selling-crowding",
            ],
            portfolio_gap=(
                "Cat bonds and emerging-market debt remain unresolved because exact "
                "investable histories and product routes are missing."
            ),
            thesis_action_pair=(
                "Given the unresolved diversifier gap, perform a bounded exact data "
                "and product census before considering any test or pilot path."
            ),
            exact_expression_or_research_expression=(
                "Exact EEA-accessible cat-bond and emerging-market debt product/data census; "
                "no proxy rescue from failed U.S. REIT, IG credit or high-yield screens."
            ),
            registry_idea_id="v22-cat-bonds-emd-unresolved",
            recommended_v22_entry_state="UNRESOLVED",
            key_blockers=[
                "Exact investable total-return histories are missing.",
                "Product access, KID availability, spread, fee and tax treatment are unknown.",
            ],
            score_breakdown=_score(
                portfolio_gap_relevance=3,
                mechanism_strength=2,
                evidence_availability=2,
                falsifiability=4,
                investability=2,
                cost_tax_liquidity_quality=2,
                downside_if_wrong=4,
                learning_value=3,
            ),
            disposition="DEFER_AT_ORIGINATION",
            rationale=(
                "Worth preserving as a data blocker, but not as urgent as baseline, "
                "global-equity implementation, QV fidelity or managed-futures direct evidence."
            ),
        ),
        _candidate(
            rank=7,
            candidate_id="slate-v1-concentrated-qv-rescue-reject",
            candidate_name="Reject concentrated QV rescue",
            lane="reject_retire",
            intended_role="failure-inversion discipline",
            mechanism_ids=["mech-quality-value-profitability"],
            portfolio_gap=(
                "The owner does not need another concentrated stock-selection rescue "
                "that increases expression risk after the top-50 construction failed."
            ),
            thesis_action_pair=(
                "Given the failed custom top-50 evidence and expression-penalized "
                "QV prior, reject concentrated QV rescue work unless a materially "
                "new ex-ante thesis appears."
            ),
            exact_expression_or_research_expression=(
                "No follow-on top-50 rescue, no QDVB/QDVI parameter rescue and no "
                "concentrated score-portfolio tournament."
            ),
            registry_idea_id="v22-qdvb-qdvi-exact-pair",
            recommended_v22_entry_state="RETIRED",
            key_blockers=[
                "The exact pair is retired.",
                "The custom top-50 expression failed and should not be rescued by parameter search.",
            ],
            score_breakdown=_score(
                portfolio_gap_relevance=1,
                mechanism_strength=1,
                evidence_availability=4,
                falsifiability=5,
                investability=1,
                cost_tax_liquidity_quality=1,
                downside_if_wrong=1,
                learning_value=3,
            ),
            disposition="REJECT_AT_ORIGINATION",
            rationale=(
                "A real slate must kill attractive but low-quality follow-ons. This "
                "reject entry protects the process from turning a broad mechanism "
                "prior into a concentrated rescue tournament."
            ),
        ),
    ]
    totals = [candidate["total_score"] for candidate in candidates]
    if totals != sorted(totals, reverse=True):
        raise ValueError("candidates are not sorted by total score")
    return candidates


def _aggregate(candidates: list[dict[str, Any]], selected: list[dict[str, str]], deferred: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "candidate_count": len(candidates),
        "selected_for_research_count": len(selected),
        "rejected_or_deferred_count": len(deferred),
        "disposition_counts": dict(
            sorted(Counter(candidate["disposition"] for candidate in candidates).items())
        ),
        "capital_authority_present": any(
            candidate["capital_authority"] is not False for candidate in candidates
        ),
        "top_candidate_id": candidates[0]["candidate_id"],
        "required_lanes_present": sorted(
            {candidate["lane"] for candidate in candidates}
            & slate_policy.REQUIRED_COMPOSITION
        ),
    }


def build_artifact() -> dict[str, Any]:
    candidates = _build_candidates()
    selected = [
        {
            "candidate_id": "slate-v1-baseline-frontier-decision-kit",
            "registry_idea_id": "v22-baseline-frontier-r04-r16",
            "initial_v22_state": "BASELINE_SPINE_INPUT",
            "required_first_artifact": "D3 provisional transition-cost package and D7 owner decision kit",
            "reason_selected": "The baseline must be explicit before any incremental idea can be judged.",
        },
        {
            "candidate_id": "slate-v1-equity-architecture-exact-ucits",
            "registry_idea_id": "v22-equity-architecture-60-25-10-5",
            "initial_v22_state": "TESTABLE_CANDIDATE",
            "required_first_artifact": "Exact UCITS cost, tax, withholding and tracking preregistration",
            "reason_selected": "It is a narrow implementation test anchored to the strongest measured mechanism prior.",
        },
        {
            "candidate_id": "slate-v1-avwc-spyi-qv-fidelity",
            "registry_idea_id": "v22-avwc-spyi-challenger",
            "initial_v22_state": "FORWARD_EVIDENCE",
            "required_first_artifact": "QV idea evidence sheet and holdings-fidelity review",
            "reason_selected": "The QV mechanism is still plausible, but expression risk must be controlled before any utility review.",
        },
        {
            "candidate_id": "slate-v1-bnp-managed-futures-direct-evidence",
            "registry_idea_id": "v22-managed-futures-bnp-route",
            "initial_v22_state": "MECHANISM_CANDIDATE",
            "required_first_artifact": "Managed-futures data fitness and exact product evidence pack",
            "reason_selected": "The diversifier gap is important and the direct evidence gap is now explicit.",
        },
    ]
    deferred = [
        {
            "candidate_id": "slate-v1-d6-scenario-guardrail-research",
            "reason": "Useful risk-process research, but not urgent enough to precede baseline and direct diversifier work.",
            "reopen_condition": "Reopen after D3/D7 closeout or if a specific guardrail manifest approaches pilot eligibility.",
        },
        {
            "candidate_id": "slate-v1-cat-bonds-emd-census",
            "reason": "Still a data census, not a testable candidate.",
            "reopen_condition": "Reopen when exact investable histories, EEA products and cost/tax/liquidity facts are available.",
        },
        {
            "candidate_id": "slate-v1-concentrated-qv-rescue-reject",
            "reason": "The prior evidence rejects concentrated QV rescue work and the owner portfolio does not need this expression risk.",
            "reopen_condition": "Only a materially new ex-ante thesis and diversified expression can reopen the route.",
        },
    ]
    return {
        "schema_version": slate_policy.SCHEMA_VERSION,
        "artifact": slate_policy.ARTIFACT,
        "slate_id": slate_policy.SLATE_ID,
        "as_of_date": AS_OF_DATE,
        "owner_profile_id": slate_policy.OWNER_PROFILE_ID,
        "status": slate_policy.SLATE_STATUS,
        "authority": slate_policy.SLATE_AUTHORITY,
        "policy": slate_policy.SLATE_POLICY,
        "input_references": {
            "idea_registry_initial": _file_reference(IDEA_REGISTRY_PATH),
            "mechanism_atlas_manifest": _file_reference(ATLAS_MANIFEST_PATH),
            "data_bed_manifest": _file_reference(DATA_BED_MANIFEST_PATH),
            "integrated_quality_regime_map_v1": _file_reference(
                INTEGRATED_QUALITY_REGIME_MAP_PATH
            ),
            "mechanism_scorecards_v1": _file_reference(SCORECARDS_PATH),
            "mechanism_tests_v1": _file_reference(MECHANISM_TESTS_PATH),
        },
        "objective": (
            "Generate the first V22 research queue from owner constraints, portfolio "
            "gaps, mechanism-test evidence, data-quality/regime-map coverage, "
            "scorecard gaps and failure lessons, without owner hand-picking "
            "candidates or granting capital authority."
        ),
        "source_lanes": [
            "baseline_improvement",
            "diversifier_resilience",
            "return_enhancement",
            "implementation_improvement",
            "scenario_weakness",
            "failure_inversion",
            "reject_retire",
        ],
        "scoring_dimensions": list(slate_policy.SCORE_DIMENSIONS),
        "required_slate_composition": sorted(slate_policy.REQUIRED_COMPOSITION),
        "candidates": candidates,
        "selected_research_entries": selected,
        "rejected_or_deferred_at_origination": deferred,
        "aggregate_results": _aggregate(candidates, selected, deferred),
        "current_decision": slate_policy.CURRENT_DECISION,
        "next_actions": [
            "Complete the D3/D7 baseline decision kit before any incremental capital idea is judged.",
            "Prepare the exact UCITS equity-architecture preregistration.",
            "Create the QV evidence sheet and holdings-fidelity review for AVWC/SPYI.",
            "Use the AVWC direct factor-field source census to prepare an issuer or vendor data decision before portfolio utility work.",
            "Prepare the managed-futures data-fitness and BNP product-evidence pack.",
            "Use the integrated quality/regime map to prioritize future source additions without treating descriptive regime labels as timing signals.",
            "Do not reopen concentrated QV rescue work without a materially new ex-ante thesis.",
        ],
    }


def write_markdown(artifact: dict[str, Any]) -> None:
    aggregate = artifact["aggregate_results"]
    lines = [
        "# V22 Candidate Origination Slate v1",
        "",
        f"**Slate ID:** `{artifact['slate_id']}`",
        f"**Date opened:** {artifact['as_of_date']}",
        f"**Owner profile:** `{artifact['owner_profile_id']}`",
        f"**Decision:** `{artifact['current_decision']}`",
        "",
        "## Authority",
        "",
        "This slate ranks research priorities only. It cannot admit a candidate, authorize a pilot, select a risk point, allocate capital, place orders or trade.",
        "",
        "## Aggregate Results",
        "",
        f"- Candidates generated: {aggregate['candidate_count']}",
        f"- Selected for research queue: {aggregate['selected_for_research_count']}",
        f"- Rejected or deferred: {aggregate['rejected_or_deferred_count']}",
        f"- Disposition counts: `{json.dumps(aggregate['disposition_counts'], sort_keys=True)}`",
        f"- Capital authority present: `{aggregate['capital_authority_present']}`",
        "",
        "## Candidate Slate",
        "",
        "| Rank | Candidate | Lane | Total | Disposition | Registry ID | Key blocker |",
        "| ---: | --- | --- | ---: | --- | --- | --- |",
    ]
    for candidate in artifact["candidates"]:
        lines.append(
            "| "
            + " | ".join(
                [
                    str(candidate["rank"]),
                    candidate["candidate_name"],
                    candidate["lane"],
                    str(candidate["total_score"]),
                    candidate["disposition"],
                    candidate["registry_idea_id"],
                    candidate["key_blockers"][0],
                ]
            )
            + " |"
        )

    lines.extend(["", "## Selected Research Entries", ""])
    for selected in artifact["selected_research_entries"]:
        lines.append(
            f"- `{selected['registry_idea_id']}`: {selected['required_first_artifact']}"
        )

    lines.extend(["", "## Rejected Or Deferred At Origination", ""])
    for item in artifact["rejected_or_deferred_at_origination"]:
        lines.append(
            f"- `{item['candidate_id']}`: {item['reason']} Reopen condition: {item['reopen_condition']}"
        )

    lines.extend(["", "## Next Actions", ""])
    for action in artifact["next_actions"]:
        lines.append(f"- {action}")
    lines.append("")
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    OUTPUT_JSON.write_text(json.dumps(artifact, indent=2, sort_keys=True), encoding="utf-8")
    write_markdown(artifact)
    errors = slate_policy.validate_candidate_origination_slate(OUTPUT_JSON)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(json.dumps(slate_policy.summarize_candidate_origination_slate(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
