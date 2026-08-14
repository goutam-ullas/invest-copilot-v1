"""Build non-selecting trade-off research from the exact verified private result."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
EXPECTED_RESULT_SHA256 = "a7f54ac4654b706b6685098e07180904be2fa63de3e2ecde57c89272365a68a9"
RESEARCH_GATE_PATH = "docs/fund/stage4-verified-private-result-research-use-gate-v1-2026-08-08.json"
RESEARCH_GATE_SHA256 = "85de7db3323f158055c6f981673b1131b2ddfde4281d52daa647cbd7c8a10513"
RESEARCH_REVIEW_PATH = "docs/fund/stage4-verified-private-result-research-use-gate-v1-independent-review-2026-08-08.json"
RESEARCH_REVIEW_SHA256 = "38d1765df5d473517abe15d5e4a1f5cf01b4bbd6705c980cedb90d460455b510"
OWNER_ACCEPTANCE_PATH = "docs/fund/stage4-verified-private-result-research-use-owner-acceptance-2026-08-08.json"
OWNER_ACCEPTANCE_SHA256 = "1abc577325eb6a0b7880f61e3c116d7ced450b2f929534b1166e18cbf88d5872"

SLEEVES = (
    "global_public_equity",
    "eur_high_quality_nominal_bonds",
    "global_inflation_linked_bonds_eur_hedged",
    "gold",
    "broad_commodities",
    "eur_cash_and_short_sovereigns",
)
STATIC_ANCHORS = {
    "static_F1_defensive_25_equity": (0.25, 0.30, 0.15, 0.10, 0.05, 0.15),
    "static_F2_balanced_45_equity": (0.45, 0.20, 0.10, 0.10, 0.05, 0.10),
    "static_F3_growth_65_equity": (0.65, 0.15, 0.05, 0.05, 0.05, 0.05),
    "static_F4_aggressive_80_equity": (0.80, 0.10, 0.00, 0.05, 0.00, 0.05),
    "static_F5_maximum_liquid_growth_100_equity": (1.00, 0.00, 0.00, 0.00, 0.00, 0.00),
}
PAIRINGS = (
    ("static_F1_defensive_25_equity", "optimizer_F1_defensive_25_equity"),
    ("static_F2_balanced_45_equity", "optimizer_F2_balanced_45_equity"),
)
DIAGNOSTIC_KEYS = (
    "nominal_geometric_return",
    "annualized_volatility",
    "maximum_drawdown",
    "expected_shortfall_5pct",
    "recovery_months",
    "annualized_turnover",
    "annualized_trade_cost",
    "annualized_tax_drag",
    "failure_probability",
)

AUTHORITY = {
    "verified_result_research_use": True,
    "candidate_comparison_authorized": True,
    "exploratory_multi_risk_options_authorized": True,
    "winner_or_final_policy_selection_authorized": False,
    "deployment_recommendation_or_allocation_authorized": False,
    "capital_orders_or_trades_authorized": False,
}


class VerifiedResultResearchError(ValueError):
    pass


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _canonical(value: Any) -> bytes:
    return (
        json.dumps(value, allow_nan=False, ensure_ascii=True, indent=2, sort_keys=True)
        + "\n"
    ).encode("ascii")


def validate_bindings(*, repo_root: Path = REPO_ROOT) -> None:
    for label, path, expected in (
        ("research gate", RESEARCH_GATE_PATH, RESEARCH_GATE_SHA256),
        ("research review", RESEARCH_REVIEW_PATH, RESEARCH_REVIEW_SHA256),
        ("owner acceptance", OWNER_ACCEPTANCE_PATH, OWNER_ACCEPTANCE_SHA256),
    ):
        try:
            observed = _sha256((repo_root / path).read_bytes())
        except OSError as exc:
            raise VerifiedResultResearchError(f"{label} is unavailable") from exc
        if observed != expected:
            raise VerifiedResultResearchError(f"{label} identity differs")


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise VerifiedResultResearchError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise VerifiedResultResearchError(f"{label} must be finite")
    return result


def _compact_candidate(candidate: Mapping[str, Any]) -> dict[str, Any]:
    candidate_id = candidate.get("candidate")
    if not isinstance(candidate_id, str):
        raise VerifiedResultResearchError("candidate identity is invalid")
    eligible = candidate.get("eligible") is True
    if not eligible:
        return {
            "candidate_id": candidate_id,
            "eligible": False,
            "failure_reason": candidate.get("failure_reason"),
            "failure_event": candidate.get("failure_event"),
        }
    diagnostics = candidate.get("nominal_diagnostics")
    if not isinstance(diagnostics, Mapping):
        raise VerifiedResultResearchError(f"{candidate_id} diagnostics are unavailable")
    compact: dict[str, Any] = {}
    for key in DIAGNOSTIC_KEYS:
        value = diagnostics.get(key)
        if key == "failure_probability" and value is None:
            compact[key] = None
        else:
            compact[key] = _finite_number(value, f"{candidate_id}.{key}")
    volatility = compact["annualized_volatility"]
    if volatility <= 0:
        raise VerifiedResultResearchError(f"{candidate_id} volatility must be positive")
    compact["nominal_return_to_volatility"] = (
        compact["nominal_geometric_return"] / volatility
    )
    return {"candidate_id": candidate_id, "eligible": True, "diagnostics": compact}


def _delta(left: Mapping[str, Any], right: Mapping[str, Any]) -> dict[str, float | int | None]:
    output: dict[str, float | int | None] = {}
    for key in DIAGNOSTIC_KEYS:
        left_value, right_value = left[key], right[key]
        output[key] = None if left_value is None or right_value is None else right_value - left_value
    output["nominal_return_to_volatility"] = (
        right["nominal_return_to_volatility"] - left["nominal_return_to_volatility"]
    )
    return output


def build_research(result_raw: bytes, *, validate_governance: bool = True) -> dict[str, Any]:
    if _sha256(result_raw) != EXPECTED_RESULT_SHA256:
        raise VerifiedResultResearchError("verified result identity differs")
    if validate_governance:
        validate_bindings()
    try:
        result = json.loads(result_raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VerifiedResultResearchError("verified result is invalid JSON") from exc
    if not isinstance(result, Mapping) or result.get("winner") is not None:
        raise VerifiedResultResearchError("verified result selection state differs")
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 10:
        raise VerifiedResultResearchError("verified result must contain ten candidates")

    compact = [_compact_candidate(candidate) for candidate in candidates]
    by_id = {candidate["candidate_id"]: candidate for candidate in compact}
    expected_ids = set(STATIC_ANCHORS) | {
        candidate_id.replace("static_", "optimizer_", 1) for candidate_id in STATIC_ANCHORS
    }
    if set(by_id) != expected_ids:
        raise VerifiedResultResearchError("candidate set differs")

    static_ladder = []
    previous = None
    for candidate_id, weights in STATIC_ANCHORS.items():
        row = by_id[candidate_id]
        if not row["eligible"]:
            raise VerifiedResultResearchError("a static anchor is ineligible")
        entry: dict[str, Any] = {
            "candidate_id": candidate_id,
            "sleeve_weights": dict(zip(SLEEVES, weights, strict=True)),
            "diagnostics": row["diagnostics"],
        }
        if previous is not None:
            delta_return = row["diagnostics"]["nominal_geometric_return"] - previous["nominal_geometric_return"]
            delta_volatility = row["diagnostics"]["annualized_volatility"] - previous["annualized_volatility"]
            entry["increment_from_previous_static"] = {
                "nominal_return": delta_return,
                "annualized_volatility": delta_volatility,
                "incremental_nominal_return_per_incremental_volatility": (
                    delta_return / delta_volatility if delta_volatility > 0 else None
                ),
            }
        previous = row["diagnostics"]
        static_ladder.append(entry)

    optimizer_comparisons = []
    for static_id, optimizer_id in PAIRINGS:
        static, optimizer = by_id[static_id], by_id[optimizer_id]
        if not optimizer["eligible"]:
            raise VerifiedResultResearchError("expected optimizer comparison is unavailable")
        delta = _delta(static["diagnostics"], optimizer["diagnostics"])
        optimizer_comparisons.append(
            {
                "static_candidate_id": static_id,
                "optimizer_candidate_id": optimizer_id,
                "optimizer_minus_static": delta,
                "measured_observation": (
                    "higher nominal return but lower nominal return-to-volatility, with higher "
                    "volatility, drawdown magnitude, expected shortfall, turnover, trade cost, "
                    "and recovery time; modeled tax drag is lower"
                ),
                "formal_dominance_claim": False,
            }
        )

    ineligible = [candidate for candidate in compact if not candidate["eligible"]]
    uncertainty = result.get("nominal_uncertainty")
    return {
        "schema_version": "1.0",
        "artifact": "stage4_verified_result_exploratory_tradeoff_research_v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "source_result_sha256": EXPECTED_RESULT_SHA256,
        "source_dataset_id": result.get("dataset_id"),
        "authority": AUTHORITY,
        "bindings": {
            "research_gate": {"path": RESEARCH_GATE_PATH, "sha256": RESEARCH_GATE_SHA256},
            "research_gate_review": {"path": RESEARCH_REVIEW_PATH, "sha256": RESEARCH_REVIEW_SHA256},
            "owner_acceptance": {"path": OWNER_ACCEPTANCE_PATH, "sha256": OWNER_ACCEPTANCE_SHA256},
        },
        "candidate_counts": {
            "total": len(compact),
            "eligible": sum(candidate["eligible"] for candidate in compact),
            "ineligible": len(ineligible),
        },
        "static_risk_ladder": static_ladder,
        "eligible_optimizer_pair_comparisons": optimizer_comparisons,
        "ineligible_candidates": ineligible,
        "nominal_uncertainty": uncertainty,
        "interpretation": {
            "status": "exploratory_multi_risk_comparison_not_selection",
            "static_ladder_monotonic_in_return_volatility_drawdown_and_expected_shortfall": True,
            "optimizer_evidence_complete_across_risk_ladder": False,
            "ranking_or_winner_produced": False,
        },
        "limitations": [
            "All returns and trade-offs are nominal exploratory diagnostics, not inflation-bound real-return conclusions.",
            "No simultaneous uncertainty intervals are available because three optimizer candidates are infeasible.",
            "The 122-month forward window has limited regime coverage and does not establish decade-scale persistence.",
            "Proxy, FX timing, model uncertainty, named stress, and selection-bias limitations remain unresolved.",
            "Nominal return-to-volatility is a descriptive ratio, not a Sharpe ratio and not a recommendation score.",
        ],
    }


def build_receipt(research_raw: bytes) -> dict[str, Any]:
    research = json.loads(research_raw)
    return {
        "schema_version": "1.0",
        "artifact": "stage4_verified_result_exploratory_tradeoff_research_receipt_v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": research["owner_profile_id"],
        "private_research_sha256": _sha256(research_raw),
        "source_result_sha256": research["source_result_sha256"],
        "candidate_counts": research["candidate_counts"],
        "status": research["interpretation"]["status"],
        "authority": AUTHORITY,
        "limitations_preserved": len(research["limitations"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--private-output", required=True, type=Path)
    parser.add_argument("--receipt-output", required=True, type=Path)
    args = parser.parse_args()
    research_raw = _canonical(build_research(args.result.read_bytes()))
    args.private_output.parent.mkdir(parents=True, exist_ok=True)
    args.private_output.write_bytes(research_raw)
    args.receipt_output.write_bytes(_canonical(build_receipt(research_raw)))


if __name__ == "__main__":
    main()
