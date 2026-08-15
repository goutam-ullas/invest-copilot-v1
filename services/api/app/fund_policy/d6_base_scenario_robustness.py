"""Pure base-D6 assumption-conditioned scenario arithmetic."""

from __future__ import annotations

import hashlib
import json
import math
from numbers import Real
from typing import Any, Mapping, Sequence


V7_SOURCE_SHA256 = "f18b7464d99cbdd6d8f899ad7f895111b24f0b2b3ab7e5e03735d61717484aad"
FRONTIER_COMPOSITION_SHA256 = "fadaf4db17da54b8ac46d6c31baf34733f24d6e56073f32d2ce867c777a38863"
POINT_IDS = ("R04", "R06", "R08", "R10", "R12", "R14", "R16")
SLEEVES = (
    "global_equity",
    "nominal_bonds",
    "inflation_linked_bonds",
    "gold",
    "broad_commodities",
    "cash",
)
SCENARIO_IDS = (
    "disinflationary_growth",
    "inflationary_growth",
    "stagflation_positive_stock_bond_correlation",
    "deflationary_credit_contraction",
    "fiscal_dominance_currency_debasement",
    "liquidity_crisis",
    "productivity_upside",
    "prolonged_real_stagnation",
)
CASE_IDS = ("lower", "point", "upper")
LABELS = {
    "disinflationary_growth": "Disinflationary growth",
    "inflationary_growth": "Inflationary growth",
    "stagflation_positive_stock_bond_correlation": "Stagflation with positive stock-bond correlation",
    "deflationary_credit_contraction": "Deflationary credit contraction",
    "fiscal_dominance_currency_debasement": "Fiscal dominance or currency debasement",
    "liquidity_crisis": "Liquidity crisis",
    "productivity_upside": "Productivity upside",
    "prolonged_real_stagnation": "Prolonged real stagnation",
}
SCENARIO_RATIONALES = {
    "disinflationary_growth": "Growth persists while inflation and discount-rate pressure ease.",
    "inflationary_growth": "Nominal growth supports equities while inflation pressures duration.",
    "stagflation_positive_stock_bond_correlation": "Weak growth and inflation shock equities and nominal duration together.",
    "deflationary_credit_contraction": "Risk assets and commodities fall while high-quality duration rallies.",
    "fiscal_dominance_currency_debasement": "Term-premium and currency-confidence stress hurts duration while real assets help.",
    "liquidity_crisis": "A sharp risk liquidation hurts equities and commodities while high-quality duration provides partial ballast.",
    "productivity_upside": "Productivity-led earnings growth lifts equities while higher real yields pressure real-duration assets.",
    "prolonged_real_stagnation": "The first year of a persistent low-growth environment produces muted nominal asset returns.",
}
MAGNITUDE_RATIONALES = {
    "disinflationary_growth": "The point case uses +10% equity and +8% nominal bonds; five-percentage-point equity and four-percentage-point bond steps test weaker and stronger benign transmission.",
    "inflationary_growth": "The point case balances +5% equity against -5% nominal bonds and +10% commodities; five-percentage-point steps test growth and inflation transmission uncertainty.",
    "stagflation_positive_stock_bond_correlation": "The point case reuses the established co-loss direction with -20% equity and -15% nominal bonds; ten-point equity and bond/real-asset steps expose severity sensitivity.",
    "deflationary_credit_contraction": "The point case pairs -20% equity and commodities with +8% nominal bonds; ten-point risk-asset and five-point duration steps test flight-to-quality strength.",
    "fiscal_dominance_currency_debasement": "The point case applies -10% equity, -17% nominal bonds, -7% inflation-linked bonds, and +10% gold; eight-to-ten-point steps test term-premium and real-asset protection uncertainty.",
    "liquidity_crisis": "The point case uses the established -35% equity and -20% commodity stress with +5% high-quality nominal bonds; ten-point risk-asset and five-point ballast steps test liquidation severity.",
    "productivity_upside": "The point case applies +20% equity with modest nominal-bond gains and losses in real-duration and real assets; five-point equity and two-to-five-point diversifier steps test transmission.",
    "prolonged_real_stagnation": "The point case represents a muted first year, with 0% equity, +2% bonds and cash, and -2% commodities; broad bounds acknowledge that a persistent-growth narrative does not determine one-year market returns tightly.",
}
SLEEVE_RATIONALES = {
    "global_equity": "earnings and equity risk-premium response",
    "nominal_bonds": "high-quality duration, carry, and spread response",
    "inflation_linked_bonds": "real-yield, inflation-accrual, and carry response",
    "gold": "real-yield, currency-confidence, and safe-haven response",
    "broad_commodities": "demand, supply, and inflation response",
    "cash": "one-year policy-rate and cash-carry response",
}
AUTHORITY = {
    "ranking": False,
    "selection": False,
    "tactical_weights": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}
ASSUMPTION_PACK_SHA256 = "17dc9e539dd4a6e099e57d937bdd7de0294219d74ff7f8c0062037a708256cdc"

# Complete joint 12-month nominal-total-return sensitivity vectors. These are
# declared research judgments, not estimates, forecasts, or confidence bounds.
ASSUMPTION_VECTORS = {
    "disinflationary_growth": {
        "lower": (0.05, 0.04, 0.00, -0.05, -0.05, 0.01),
        "point": (0.10, 0.08, 0.03, 0.00, 0.00, 0.02),
        "upper": (0.15, 0.12, 0.06, 0.05, 0.05, 0.03),
    },
    "inflationary_growth": {
        "lower": (0.00, -0.10, -0.05, 0.00, 0.05, 0.02),
        "point": (0.05, -0.05, 0.00, 0.05, 0.10, 0.03),
        "upper": (0.10, 0.00, 0.05, 0.10, 0.15, 0.04),
    },
    "stagflation_positive_stock_bond_correlation": {
        "lower": (-0.30, -0.25, -0.05, 0.00, 0.10, 0.02),
        "point": (-0.20, -0.15, 0.03, 0.10, 0.20, 0.03),
        "upper": (-0.10, -0.05, 0.10, 0.20, 0.30, 0.04),
    },
    "deflationary_credit_contraction": {
        "lower": (-0.30, 0.03, 0.01, -0.10, -0.30, 0.005),
        "point": (-0.20, 0.08, 0.06, 0.00, -0.20, 0.015),
        "upper": (-0.10, 0.13, 0.11, 0.10, -0.10, 0.025),
    },
    "fiscal_dominance_currency_debasement": {
        "lower": (-0.20, -0.25, -0.15, 0.00, -0.05, 0.02),
        "point": (-0.10, -0.17, -0.07, 0.10, 0.05, 0.03),
        "upper": (0.00, -0.09, 0.01, 0.20, 0.15, 0.04),
    },
    "liquidity_crisis": {
        "lower": (-0.45, 0.00, -0.05, -0.10, -0.30, 0.01),
        "point": (-0.35, 0.05, 0.00, 0.00, -0.20, 0.015),
        "upper": (-0.25, 0.10, 0.05, 0.10, -0.10, 0.02),
    },
    "productivity_upside": {
        "lower": (0.15, -0.01, -0.08, -0.10, -0.10, 0.015),
        "point": (0.20, 0.02, -0.06, -0.05, -0.05, 0.025),
        "upper": (0.25, 0.05, -0.04, 0.00, 0.00, 0.035),
    },
    "prolonged_real_stagnation": {
        "lower": (-0.10, -0.03, -0.03, -0.10, -0.10, 0.01),
        "point": (0.00, 0.02, 0.02, 0.00, -0.02, 0.02),
        "upper": (0.10, 0.07, 0.07, 0.10, 0.06, 0.03),
    },
}


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{label} must be finite numeric")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite numeric")
    return result


def _composition_hash(points: Sequence[Mapping[str, Any]]) -> str:
    payload = [
        {"point_id": point["point_id"], "weights": point["weights"]}
        for point in points
    ]
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def _scenario_contract() -> list[dict[str, Any]]:
    scenarios = []
    for scenario_id in SCENARIO_IDS:
        cases = []
        for case_id in CASE_IDS:
            cells = {}
            for sleeve, value in zip(SLEEVES, ASSUMPTION_VECTORS[scenario_id][case_id], strict=True):
                cells[sleeve] = {
                    "return": value,
                    "assumption_basis": "RESEARCH_JUDGMENT",
                    "author": "Codex research",
                    "date": "2026-08-15",
                    "rationale": f"{SCENARIO_RATIONALES[scenario_id]} This {case_id} case reflects the {SLEEVE_RATIONALES[sleeve]}.",
                }
            cases.append({
                "case_id": case_id,
                "joint_coherence_rationale": (
                    f"This is the complete {case_id} joint vector for {LABELS[scenario_id]}; "
                    "all six entries move together and may not be recombined across cases."
                ),
                "sleeve_assumptions": cells,
            })
        scenarios.append({
            "scenario_id": scenario_id,
            "label": LABELS[scenario_id],
            "horizon_months": 12,
            "return_convention": "EUR_EQUIVALENT_NOMINAL_TOTAL_RETURN_OVER_12_MONTHS_PRE_TAX_BEFORE_IMPLEMENTATION_COSTS",
            "interpretation": "ASSUMPTION_CONDITIONED_12M_ROBUSTNESS_NOT_FORECAST",
            "magnitude_rationale": MAGNITUDE_RATIONALES[scenario_id],
            "horizon_rationale": "A common 12-month first-year effect permits like-for-like frontier comparison without annualizing shorter shocks or claiming the narrative ends after one year.",
            "cases": cases,
        })
    return scenarios


def build_contract() -> dict[str, Any]:
    scenarios = _scenario_contract()
    assumption_pack_sha256 = hashlib.sha256(canonical_bytes(scenarios)).hexdigest()
    if assumption_pack_sha256 != ASSUMPTION_PACK_SHA256:
        raise ValueError("D6 exact assumption pack differs")
    result = {
        "schema_version": "2.0",
        "artifact": "d6_base_scenario_robustness_contract",
        "v7_source_sha256": V7_SOURCE_SHA256,
        "frontier_composition_sha256": FRONTIER_COMPOSITION_SHA256,
        "assumption_pack_sha256": ASSUMPTION_PACK_SHA256,
        "scenario_order": list(SCENARIO_IDS),
        "case_order": list(CASE_IDS),
        "sleeve_order": list(SLEEVES),
        "assumption_count": len(SCENARIO_IDS) * len(CASE_IDS) * len(SLEEVES),
        "aggregation": "STATIC_WEIGHT_LINEAR_SLEEVE_CONTRIBUTIONS",
        "joint_case_semantics": "JOINT_VECTOR_NO_MARGINAL_RECOMBINATION",
        "cross_scenario_aggregation": "FORBIDDEN_OVERLAPPING_NARRATIVES",
        "scenarios": scenarios,
        "authority": dict(AUTHORITY),
    }
    validate_contract(result)
    return result


def validate_contract(contract: Mapping[str, Any]) -> None:
    required = {
        "schema_version", "artifact", "v7_source_sha256", "frontier_composition_sha256",
        "assumption_pack_sha256", "scenario_order", "case_order", "sleeve_order", "assumption_count", "aggregation",
        "joint_case_semantics",
        "cross_scenario_aggregation", "scenarios", "authority",
    }
    if not isinstance(contract, Mapping) or set(contract) != required:
        raise ValueError("D6 base scenario contract schema differs")
    if (
        contract["schema_version"] != "2.0"
        or contract["artifact"] != "d6_base_scenario_robustness_contract"
        or contract["v7_source_sha256"] != V7_SOURCE_SHA256
        or contract["frontier_composition_sha256"] != FRONTIER_COMPOSITION_SHA256
        or contract["assumption_pack_sha256"] != ASSUMPTION_PACK_SHA256
        or contract["scenario_order"] != list(SCENARIO_IDS)
        or contract["case_order"] != list(CASE_IDS)
        or contract["sleeve_order"] != list(SLEEVES)
        or contract["assumption_count"] != 144
        or contract["aggregation"] != "STATIC_WEIGHT_LINEAR_SLEEVE_CONTRIBUTIONS"
        or contract["joint_case_semantics"] != "JOINT_VECTOR_NO_MARGINAL_RECOMBINATION"
        or contract["cross_scenario_aggregation"] != "FORBIDDEN_OVERLAPPING_NARRATIVES"
        or contract["authority"] != AUTHORITY
    ):
        raise ValueError("D6 base scenario contract identity differs")
    scenarios = contract["scenarios"]
    if not isinstance(scenarios, list) or [item.get("scenario_id") for item in scenarios] != list(SCENARIO_IDS):
        raise ValueError("D6 base scenario order differs")
    for scenario in scenarios:
        if set(scenario) != {
            "scenario_id", "label", "horizon_months", "return_convention", "interpretation",
            "magnitude_rationale", "horizon_rationale", "cases",
        }:
            raise ValueError("D6 base scenario schema differs")
        scenario_id = scenario["scenario_id"]
        if (
            scenario["label"] != LABELS[scenario_id]
            or scenario["horizon_months"] != 12
            or scenario["return_convention"] != "EUR_EQUIVALENT_NOMINAL_TOTAL_RETURN_OVER_12_MONTHS_PRE_TAX_BEFORE_IMPLEMENTATION_COSTS"
            or scenario["interpretation"] != "ASSUMPTION_CONDITIONED_12M_ROBUSTNESS_NOT_FORECAST"
            or scenario["magnitude_rationale"] != MAGNITUDE_RATIONALES[scenario_id]
            or not isinstance(scenario["horizon_rationale"], str)
            or len(scenario["horizon_rationale"]) < 80
        ):
            raise ValueError("D6 base scenario convention differs")
        cases = scenario["cases"]
        if not isinstance(cases, list) or [case.get("case_id") for case in cases] != list(CASE_IDS):
            raise ValueError("D6 base scenario case order differs")
        prior_values = {sleeve: -math.inf for sleeve in SLEEVES}
        for case in cases:
            if set(case) != {"case_id", "joint_coherence_rationale", "sleeve_assumptions"}:
                raise ValueError("D6 base scenario case schema differs")
            expected_joint = (
                f"This is the complete {case['case_id']} joint vector for {LABELS[scenario_id]}; "
                "all six entries move together and may not be recombined across cases."
            )
            if case["joint_coherence_rationale"] != expected_joint:
                raise ValueError("D6 base scenario joint-vector semantics differ")
            cells = case["sleeve_assumptions"]
            if not isinstance(cells, Mapping) or set(cells) != set(SLEEVES):
                raise ValueError("D6 base scenario sleeve set differs")
            for sleeve, cell in cells.items():
                if not isinstance(cell, Mapping) or set(cell) != {"return", "assumption_basis", "author", "date", "rationale"}:
                    raise ValueError("D6 base scenario assumption schema differs")
                value = _finite(cell["return"], f"{scenario_id}.{case['case_id']}.{sleeve}")
                if value < -1.0 or value < prior_values[sleeve]:
                    raise ValueError("D6 base scenario return order differs")
                prior_values[sleeve] = value
                if (
                    cell["assumption_basis"] != "RESEARCH_JUDGMENT"
                    or cell["author"] != "Codex research"
                    or cell["date"] != "2026-08-15"
                    or not isinstance(cell["rationale"], str)
                    or len(cell["rationale"].strip()) < 30
                ):
                    raise ValueError("D6 base scenario assumption metadata differs")
    if hashlib.sha256(canonical_bytes(scenarios)).hexdigest() != ASSUMPTION_PACK_SHA256:
        raise ValueError("D6 exact assumption pack differs")


def _validate_points(points: Sequence[Mapping[str, Any]], expected_hash: str) -> list[dict[str, Any]]:
    if not isinstance(points, list):
        raise ValueError("D6 frontier points differ")
    by_id = {}
    for point in points:
        if not isinstance(point, Mapping) or set(point) != {"point_id", "weights"}:
            raise ValueError("D6 frontier point schema differs")
        point_id = point["point_id"]
        if point_id not in POINT_IDS or point_id in by_id or not isinstance(point["weights"], Mapping):
            raise ValueError("D6 frontier point set differs")
        if set(point["weights"]) != set(SLEEVES):
            raise ValueError("D6 frontier sleeve set differs")
        weights = {sleeve: _finite(point["weights"][sleeve], f"{point_id}.{sleeve}") for sleeve in SLEEVES}
        if any(value < 0 for value in weights.values()) or not math.isclose(sum(weights.values()), 1.0, abs_tol=1e-12):
            raise ValueError("D6 frontier weights differ")
        by_id[point_id] = {"point_id": point_id, "weights": weights}
    if set(by_id) != set(POINT_IDS):
        raise ValueError("D6 frontier point set differs")
    canonical = [by_id[point_id] for point_id in POINT_IDS]
    if _composition_hash(canonical) != expected_hash:
        raise ValueError("D6 frontier composition binding differs")
    return canonical


def _weighted_case(
    weights: Mapping[str, float], sleeve_assumptions: Mapping[str, Mapping[str, Any]]
) -> tuple[dict[str, float], float]:
    if set(weights) != set(SLEEVES) or set(sleeve_assumptions) != set(SLEEVES):
        raise ValueError("D6 weighted-case sleeve set differs")
    contributions = {
        sleeve: _finite(weights[sleeve], f"weight.{sleeve}")
        * _finite(sleeve_assumptions[sleeve]["return"], f"assumption.{sleeve}")
        for sleeve in SLEEVES
    }
    return contributions, sum(contributions.values())


def validate_result(
    result: Mapping[str, Any],
    contract: Mapping[str, Any],
    points: Sequence[Mapping[str, Any]],
    *,
    v7_source_sha256: str,
) -> None:
    validate_contract(contract)
    canonical_points = _validate_points(points, FRONTIER_COMPOSITION_SHA256)
    required = {
        "schema_version", "artifact", "contract_sha256", "v7_source_sha256",
        "frontier_composition_sha256", "assumption_pack_sha256", "point_order",
        "scenario_order", "case_order", "portfolio_row_count", "contribution_cell_count",
        "cross_scenario_aggregation", "authority", "points",
    }
    if not isinstance(result, Mapping) or set(result) != required:
        raise ValueError("D6 base result schema differs")
    if (
        result["schema_version"] != "2.0"
        or result["artifact"] != "d6_base_scenario_robustness_result"
        or result["contract_sha256"] != hashlib.sha256(canonical_bytes(contract)).hexdigest()
        or result["v7_source_sha256"] != v7_source_sha256
        or v7_source_sha256 != V7_SOURCE_SHA256
        or result["frontier_composition_sha256"] != FRONTIER_COMPOSITION_SHA256
        or result["assumption_pack_sha256"] != ASSUMPTION_PACK_SHA256
        or result["point_order"] != list(POINT_IDS)
        or result["scenario_order"] != list(SCENARIO_IDS)
        or result["case_order"] != list(CASE_IDS)
        or result["cross_scenario_aggregation"] is not None
        or result["authority"] != AUTHORITY
    ):
        raise ValueError("D6 base result identity differs")
    output_points = result["points"]
    if not isinstance(output_points, list) or [item.get("point_id") for item in output_points] != list(POINT_IDS):
        raise ValueError("D6 base result point order differs")
    row_count = 0
    contribution_count = 0
    for output_point, input_point in zip(output_points, canonical_points, strict=True):
        if set(output_point) != {"point_id", "weights", "scenario_results"} or output_point["weights"] != input_point["weights"]:
            raise ValueError("D6 base result point differs")
        scenario_results = output_point["scenario_results"]
        if not isinstance(scenario_results, list) or [item.get("scenario_id") for item in scenario_results] != list(SCENARIO_IDS):
            raise ValueError("D6 base result scenario order differs")
        for output_scenario, input_scenario in zip(scenario_results, contract["scenarios"], strict=True):
            if set(output_scenario) != {
                "scenario_id", "label", "horizon_months", "return_convention", "interpretation", "cases",
            }:
                raise ValueError("D6 base result scenario schema differs")
            for field in ("scenario_id", "label", "horizon_months", "return_convention", "interpretation"):
                if output_scenario[field] != input_scenario[field]:
                    raise ValueError("D6 base result scenario identity differs")
            cases = output_scenario["cases"]
            if not isinstance(cases, list) or [item.get("case_id") for item in cases] != list(CASE_IDS):
                raise ValueError("D6 base result case order differs")
            prior_return = -math.inf
            for output_case, input_case in zip(cases, input_scenario["cases"], strict=True):
                if set(output_case) != {"case_id", "portfolio_return", "sleeve_contributions", "contributions_reconcile"}:
                    raise ValueError("D6 base result case schema differs")
                if output_case["case_id"] != input_case["case_id"] or output_case["contributions_reconcile"] is not True:
                    raise ValueError("D6 base result case identity differs")
                expected_contributions, expected_return = _weighted_case(
                    input_point["weights"], input_case["sleeve_assumptions"]
                )
                supplied = output_case["sleeve_contributions"]
                if not isinstance(supplied, Mapping) or set(supplied) != set(SLEEVES):
                    raise ValueError("D6 base result contribution schema differs")
                supplied_values = {
                    sleeve: _finite(supplied[sleeve], f"contribution.{sleeve}")
                    for sleeve in SLEEVES
                }
                if supplied_values != expected_contributions:
                    raise ValueError("D6 base result contribution differs")
                supplied_return = _finite(output_case["portfolio_return"], "portfolio return")
                if (
                    supplied_return != expected_return
                    or sum(supplied_values.values()) != supplied_return
                    or supplied_return < prior_return
                ):
                    raise ValueError("D6 base result portfolio return differs")
                prior_return = supplied_return
                row_count += 1
                contribution_count += len(supplied)
    if (
        result["portfolio_row_count"] != row_count
        or row_count != 168
        or result["contribution_cell_count"] != contribution_count
        or contribution_count != 1008
    ):
        raise ValueError("D6 base result counts differ")


def evaluate(
    contract: Mapping[str, Any],
    points: Sequence[Mapping[str, Any]],
    *,
    v7_source_sha256: str,
) -> dict[str, Any]:
    validate_contract(contract)
    if v7_source_sha256 != contract["v7_source_sha256"]:
        raise ValueError("D6 V7 source binding differs")
    canonical_points = _validate_points(points, contract["frontier_composition_sha256"])
    output_points = []
    for point in canonical_points:
        scenario_results = []
        for scenario in contract["scenarios"]:
            cases = []
            prior_return = -math.inf
            for case in scenario["cases"]:
                contributions, portfolio_return = _weighted_case(point["weights"], case["sleeve_assumptions"])
                if portfolio_return < prior_return:
                    raise ValueError("D6 portfolio contribution reconciliation differs")
                prior_return = portfolio_return
                cases.append({
                    "case_id": case["case_id"],
                    "portfolio_return": portfolio_return,
                    "sleeve_contributions": contributions,
                    "contributions_reconcile": True,
                })
            scenario_results.append({
                "scenario_id": scenario["scenario_id"],
                "label": scenario["label"],
                "horizon_months": 12,
                "return_convention": scenario["return_convention"],
                "interpretation": scenario["interpretation"],
                "cases": cases,
            })
        output_points.append({
            "point_id": point["point_id"],
            "weights": point["weights"],
            "scenario_results": scenario_results,
        })
    result = {
        "schema_version": "2.0",
        "artifact": "d6_base_scenario_robustness_result",
        "contract_sha256": hashlib.sha256(canonical_bytes(contract)).hexdigest(),
        "v7_source_sha256": v7_source_sha256,
        "frontier_composition_sha256": contract["frontier_composition_sha256"],
        "assumption_pack_sha256": contract["assumption_pack_sha256"],
        "point_order": list(POINT_IDS),
        "scenario_order": list(SCENARIO_IDS),
        "case_order": list(CASE_IDS),
        "portfolio_row_count": 168,
        "contribution_cell_count": 1008,
        "cross_scenario_aggregation": None,
        "authority": dict(AUTHORITY),
        "points": output_points,
    }
    validate_result(result, contract, canonical_points, v7_source_sha256=v7_source_sha256)
    return result
