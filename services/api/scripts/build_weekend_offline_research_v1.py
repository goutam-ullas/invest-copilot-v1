"""Build a compact offline status package from already-admitted fund evidence."""

from __future__ import annotations

import hashlib
import json
import pathlib
from datetime import date
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs/fund"
AS_OF = date(2026, 9, 5)
SOURCES = {
    "qv_history": DOCS / "qv-r10-r14-history-forward-stress-result-v1-2026-08-22.json",
    "qv_compression": DOCS / "qv-direct-index-compression-result-v2a-2026-08-22.json",
    "qv_candidate": DOCS / "qv-direct-index-current-candidate-receipt-v1-2026-08-22.json",
    "qv_plan": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/qv-finalist-prospective-v1/declaration.json",
    "regional_equity": DOCS / "v22-equity-architecture-exact-overlap-portfolio-utility-v2-2026-08-20.json",
    "managed_futures": DOCS / "managed-futures-fast-path-result-v1-2026-08-22.json",
    "pmo1_science": DOCS / "pmo1-science-evaluation-v2-result-2026-08-14.json",
    "d7_preview": DOCS / "strategic-d7-directional-preview-v2-2026-09-05.json",
    "bnp_kid": ROOT / (
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund/official-documents/"
        "weekend-bnp-managed-futures-v1-2026-09-05/folow-priip-kid-en-2026-05-29.pdf"
    ),
    "bnp_index_notice": ROOT / (
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund/official-documents/"
        "weekend-bnp-managed-futures-v1-2026-09-05/folow-index-information-to-shareholders-2026-03.pdf"
    ),
}


def _load(path: pathlib.Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _binding(path: pathlib.Path) -> dict[str, Any]:
    return {
        "path": str(path.relative_to(ROOT)),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def build_result() -> dict[str, Any]:
    qv_history = _load(SOURCES["qv_history"])
    qv_compression = _load(SOURCES["qv_compression"])
    qv_candidate = _load(SOURCES["qv_candidate"])
    qv_plan = _load(SOURCES["qv_plan"])
    regional = _load(SOURCES["regional_equity"])
    managed = _load(SOURCES["managed_futures"])
    pmo1 = _load(SOURCES["pmo1_science"])
    d7 = _load(SOURCES["d7_preview"])

    planning = {
        row["configuration_id"]: row
        for row in qv_plan["configurations"]
    }
    qv_rows = []
    for identifier, values in sorted(qv_history["configurations"].items()):
        if values["point"] not in {"R10", "R12", "R14"}:
            continue
        if values["qv_dose_of_equity"] not in {0.1, 0.2, 0.3, 0.5}:
            continue
        historical_uplift_bps = values["historical"]["delta_vs_same_point_q00"]["cagr"] * 10_000
        entry_cost_bps = planning[identifier]["reference_nav_cost_plan"]["total_planning_cost_bps_of_nav"]
        qv_rows.append({
            "configuration": identifier,
            "qv_percent_of_equity": values["qv_dose_of_equity"] * 100,
            "qv_percent_of_nav": values["qv_weight_of_nav"] * 100,
            "historical_cagr_uplift_bps_per_year": historical_uplift_bps,
            "planned_one_time_entry_cost_bps_of_nav": entry_cost_bps,
            "historical_uplift_years_to_recover_entry_cost": entry_cost_bps / historical_uplift_bps,
            "largest_current_name_percent_of_nav": (
                values["current_candidate_concentration_translation"]
                ["maximum_single_name_weight_of_total_nav"] * 100
            ),
        })

    active = qv_history["qv_active_evidence"]["summary_eur"]
    regional_metrics = regional["metrics"]
    d7_rows = d7["current_entry_cost_preview"]["frontier_known_sleeve_contributions"]
    return {
        "schema_version": "1.0",
        "artifact": "weekend_offline_research_status_v1",
        "as_of_date": AS_OF.isoformat(),
        "source_bindings": {key: _binding(path) for key, path in SOURCES.items()},
        "qv": {
            "construction": {
                "holding_count": qv_candidate["holding_count"],
                "effective_holdings": qv_candidate["weight_summary"]["effective_holdings"],
                "largest_name_percent_of_sleeve": qv_candidate["weight_summary"]["maximum"] * 100,
                "smallest_tracking_candidate": qv_compression["decision"]["smallest_passing_target"],
                "post_result_design": True,
            },
            "historical_active_return": {
                "annualized_mean_bps": active["annualized_arithmetic_mean"] * 10_000,
                "normal_95_interval_bps": [
                    active["normal_95_interval_lower"] * 10_000,
                    active["normal_95_interval_upper"] * 10_000,
                ],
                "zero_inside_interval": (
                    active["normal_95_interval_lower"] <= 0 <= active["normal_95_interval_upper"]
                ),
            },
            "configuration_economics": qv_rows,
            "resolved_offline": [
                "200 names is the smallest tested compression candidate that passed its frozen tracking gate.",
                "The normalized one-time entry cost is small relative to the favorable historical uplift in every carried configuration.",
                "Q50 remains a concentration boundary, not a preferred allocation.",
            ],
            "still_requires_live_or_forward_evidence": [
                "exact contract and fractional-share eligibility for all 200 current names",
                "observed spreads and recurring rebalance cost at actual sleeve notionals",
                "sector attribution, tax-lot operation and prospective tracking",
                "forward confirmation because historical alpha uncertainty includes zero and the 200-name design followed earlier results",
            ],
            "disposition": "CONTINUE_IMPLEMENTATION_RESEARCH_NO_ADMISSION",
        },
        "regional_equity": {
            "candidate": regional["methodology"]["candidate_weights_percent"],
            "exact_common_window": {
                "first": regional["panel"]["first_common_date"],
                "last": regional["panel"]["last_common_date"],
                "return_intervals": regional["panel"]["common_return_intervals"],
            },
            "gross_metrics": {
                "candidate_cagr": regional_metrics["candidate_cagr"],
                "spyi_cagr": regional_metrics["benchmark_cagr"],
                "annualized_active_return": regional_metrics["annualized_active_return"],
                "candidate_volatility": regional_metrics["candidate_volatility"],
                "spyi_volatility": regional_metrics["benchmark_volatility"],
                "candidate_max_drawdown": regional_metrics["candidate_max_drawdown"],
                "spyi_max_drawdown": regional_metrics["benchmark_max_drawdown"],
            },
            "disposition": "SHORT_WINDOW_TRIAGE_ONLY_NO_SUPERIORITY_CLAIM",
            "blocker": "EXUS exact history begins in 2024; a long-horizon test needs a predeclared index bridge or more time.",
        },
        "managed_futures": {
            "mechanism_supported": managed["disposition"]["aqr_diversification_mechanism_supported"],
            "higher_return_frontier_shift_established": managed["disposition"]["higher_return_frontier_shift_established"],
            "product_history_status": managed["disposition"]["product_history_status"],
            "offline_conclusion": "Mechanism evidence survives, but no exact funded product inherits it.",
            "exact_product_public_document_findings": {
                "launch_date": "2026-05-29",
                "strategy": "synthetic long/short futures and forwards through TRS with daily trend and risk-contribution allocation",
                "target_annualized_volatility": "10%-15%",
                "ongoing_cost_percent_per_year": 0.60,
                "estimated_transaction_cost_percent_per_year": 0.20,
                "performance_fee_percent": 0.0,
                "summary_risk_indicator": "4_of_7",
                "index_rules_status": "AVAILABLE_ON_REQUEST_NOT_PUBLICLY_COMPLETE",
                "interpretation": "The KID closes headline cost and product-structure facts but not the proprietary index-rules gate.",
                "official_urls": [
                    "https://docfinder.bnpparibas-am.com/api/files/3077fda6-737c-4908-8a30-cf7fc744777e/512",
                    "https://docfinder.bnpparibas-am.com/api/files/d449e92a-6d02-4c97-8968-11dd59e99342",
                ],
            },
            "remaining_product_gates": [
                "complete exact-product rules and governing documents",
                "eligible live liquidity observations",
                "exact-account eligibility and after-cost frontier utility",
            ],
            "disposition": "CONTINUE_PRODUCT_DILIGENCE_ZERO_WEIGHT",
        },
        "pmo1": {
            "status": pmo1["status"],
            "claims": [
                {
                    "claim": claim["claim"],
                    "observations": claim["observation_count"],
                    "decision": claim["decision"],
                }
                for claim in pmo1["claims"]
            ],
            "conclusion": "No tested macro claim reliably beat climatology; PMO1 remains descriptive and has no allocation authority.",
            "disposition": "SCIENCE_RUN_COMPLETE_NO_TIMING_ADMISSION",
        },
        "d7": {
            "preview_available": True,
            "frontier_rows_found": len(d7_rows),
            "status": d7.get("status"),
            "disposition": "PROVISIONAL_COST_CONTEXT_ONLY",
        },
        "authority": {
            "research_only": True,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }


def _pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def write_outputs(result: dict[str, Any]) -> None:
    json_path = DOCS / f"weekend-offline-research-status-v1-{AS_OF.isoformat()}.json"
    md_path = DOCS / f"weekend-offline-research-status-v1-{AS_OF.isoformat()}.md"
    json_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    qv = result["qv"]
    regional = result["regional_equity"]
    metrics = regional["gross_metrics"]
    lines = [
        "# Weekend Offline Research Status V1",
        "",
        f"**As of:** {result['as_of_date']}",
        "**Authority:** research only; no selection, allocation, deployment, orders or trades",
        "",
        "## Executive Result",
        "",
        "The weekend work closes plumbing and interpretation gaps; it does not select a portfolio. "
        "QV remains the most promising return satellite but is not admitted. The regional equity "
        "challenger remains a short-window diagnostic. Managed futures retains mechanism merit, "
        "while exact-product evidence remains incomplete.",
        "",
        "## QV Implementation Economics",
        "",
        f"The 200-stock target has {qv['construction']['effective_holdings']:.1f} effective holdings "
        f"and a {qv['construction']['largest_name_percent_of_sleeve']:.1f}% largest sleeve weight. "
        f"Historical active return was {qv['historical_active_return']['annualized_mean_bps']:.1f} bp/year, "
        f"with a 95% interval of {qv['historical_active_return']['normal_95_interval_bps'][0]:.1f} to "
        f"{qv['historical_active_return']['normal_95_interval_bps'][1]:.1f} bp; zero remains plausible.",
        "",
        "| Configuration | QV / equity | QV / NAV | Historical CAGR uplift | Planned entry cost / NAV | Uplift years to recover | Largest name / NAV |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in qv["configuration_economics"]:
        lines.append(
            f"| {row['configuration']} | {row['qv_percent_of_equity']:.0f}% | "
            f"{row['qv_percent_of_nav']:.2f}% | {row['historical_cagr_uplift_bps_per_year']:.1f} bp/yr | "
            f"{row['planned_one_time_entry_cost_bps_of_nav']:.1f} bp | "
            f"{row['historical_uplift_years_to_recover_entry_cost']:.2f} | "
            f"{row['largest_current_name_percent_of_nav']:.2f}% |"
        )
    lines.extend([
        "",
        "The entry-cost arithmetic does not solve recurring rebalance cost, tax lots, sector "
        "concentration or forward alpha. Q10-Q30 continue as research finalists; Q50 remains the "
        "concentration boundary.",
        "",
        "## Regional Equity Challenger",
        "",
        f"The exact 60/25/10/5 UCITS mix returned {_pct(metrics['candidate_cagr'])} gross versus "
        f"{_pct(metrics['spyi_cagr'])} for SPYI, with {_pct(metrics['candidate_volatility'])} versus "
        f"{_pct(metrics['spyi_volatility'])} volatility and {_pct(metrics['candidate_max_drawdown'])} "
        f"versus {_pct(metrics['spyi_max_drawdown'])} maximum drawdown. The common window is only "
        f"{regional['exact_common_window']['first']} to {regional['exact_common_window']['last']}; "
        "this is not evidence that the mix is superior over a full cycle.",
        "",
        "## Managed Futures",
        "",
        "The independent trend-following mechanism remains plausible. The prior direct-futures "
        "test did not establish a higher-return frontier shift, and no funded product can inherit "
        "the mechanism result. The exact product KID now binds a 0.60% annual ongoing-cost estimate, "
        "0.20% estimated transaction cost, no performance fee, synthetic TRS implementation and a "
        "10%-15% volatility target. Complete BNPXCTUC rules remain available only on request, while "
        "live liquidity, account eligibility and after-cost portfolio utility remain open.",
        "",
        "## PMO1 Macro Forecasting",
        "",
        "The completed science run selected climatology over the candidate for growth, inflation "
        "and real yields. This closes the old manifest/science tail but does not admit tactical timing.",
        "",
        "## Monday-Dependent Work",
        "",
        "- QV and BNP schedules now use the guarded read-only runtime; the next genuine session will reveal any contract or entitlement issue with a stable reason code.",
        "- D3 requires genuine session observations, especially EXXY; the provisional D7 preview remains incomplete.",
        "- China research requiring MacroMicro values remains separate and blocked on that data route.",
        "",
        "No result in this package authorizes selection, allocation, deployment, orders or trades.",
        "",
    ])
    md_path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    write_outputs(build_result())
