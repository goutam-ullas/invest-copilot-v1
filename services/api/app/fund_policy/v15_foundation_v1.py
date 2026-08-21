"""Validation helpers for the V15 adaptive and opportunity-set foundations."""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence


ORIGINS = ("2002", "2007", "2012", "2017", "2022")
REQUIRED_ORIGIN_FIELDS = (
    "macro_vintage",
    "equity_starting_conditions_vintage",
    "rates_and_inflation_vintage",
    "six_sleeve_successor_outcomes",
)
DISPOSITIONS = (
    "ADVANCE_CHEAP_RESEARCH",
    "ADVANCE_EXACT_PRODUCT_AND_DATA_DUE_DILIGENCE",
    "HOLD_EVIDENCE_OR_IMPLEMENTATION_BLOCKED",
    "DEFER_OUTSIDE_FIRST_LIQUID_MANDATE",
    "REJECT_CURRENT_EXPRESSION",
)
PRODUCT_SOURCE_GRADES = (
    "OFFICIAL_PRODUCT_PAGE",
    "OFFICIAL_FACTSHEET",
    "OFFICIAL_KID",
)


def assess_origins(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if tuple(str(row.get("origin")) for row in rows) != ORIGINS:
        raise ValueError("historical origins differ or are out of order")
    output = []
    for row in rows:
        if any(field not in row for field in REQUIRED_ORIGIN_FIELDS):
            raise ValueError("origin availability fields are incomplete")
        if any(row[field] not in {"EXACT_PIT", "PARTIAL_PIT", "RECONSTRUCTED_NON_VINTAGE", "MISSING"} for field in REQUIRED_ORIGIN_FIELDS):
            raise ValueError("origin availability classification is invalid")
        exact = all(row[field] == "EXACT_PIT" for field in REQUIRED_ORIGIN_FIELDS)
        output.append({"origin": row["origin"], "full_v15_counterfactual_ready": exact})
    return {
        "origins": output,
        "ready_origin_count": sum(item["full_v15_counterfactual_ready"] for item in output),
        "all_origins_ready": all(item["full_v15_counterfactual_ready"] for item in output),
    }


def validate_candidates(candidates: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    if not candidates:
        raise ValueError("opportunity set is empty")
    ids = [str(candidate.get("candidate_id")) for candidate in candidates]
    if len(ids) != len(set(ids)) or any(not candidate_id for candidate_id in ids):
        raise ValueError("candidate identities are empty or duplicated")
    counts = {disposition: 0 for disposition in DISPOSITIONS}
    for candidate in candidates:
        required = {
            "candidate_id", "family", "role", "economic_exposure", "base_overlap",
            "local_evidence", "data_readiness", "vehicle_readiness", "disposition",
            "next_test", "blockers",
        }
        if set(candidate) != required:
            raise ValueError(f"candidate fields differ: {candidate.get('candidate_id')}")
        if candidate["disposition"] not in DISPOSITIONS:
            raise ValueError("candidate disposition is invalid")
        if not candidate["role"] or not candidate["economic_exposure"] or not candidate["next_test"]:
            raise ValueError("candidate economics are incomplete")
        if not isinstance(candidate["blockers"], list):
            raise ValueError("candidate blockers must be a list")
        counts[candidate["disposition"]] += 1
    return counts


def validate_no_authority(authority: Mapping[str, bool]) -> None:
    required = {"selection", "allocation", "deployment", "orders", "trades"}
    if set(authority) != required or any(authority.values()):
        raise ValueError("foundation artifact carries portfolio authority")


def validate_product_sources(products: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Validate current-product evidence without treating it as sleeve admission."""
    if not products:
        raise ValueError("product source manifest is empty")
    required = {
        "candidate_id", "product_name", "isin", "source_url", "source_grade",
        "share_class_currency", "ucits", "economic_role", "established_facts",
        "unresolved_checks", "research_status",
    }
    isins: set[str] = set()
    counts = {grade: 0 for grade in PRODUCT_SOURCE_GRADES}
    for product in products:
        if set(product) != required:
            raise ValueError(f"product source fields differ: {product.get('candidate_id')}")
        isin = str(product["isin"])
        if len(isin) != 12 or not isin.isalnum() or isin in isins:
            raise ValueError("product ISIN is invalid or duplicated")
        isins.add(isin)
        if product["source_grade"] not in PRODUCT_SOURCE_GRADES:
            raise ValueError("product source grade is invalid")
        if not str(product["source_url"]).startswith("https://"):
            raise ValueError("product source must be HTTPS")
        if product["ucits"] is not True:
            raise ValueError("current liquid-mandate expression is not UCITS")
        if product["research_status"] != "EXPRESSION_EXISTS_NOT_ADMITTED":
            raise ValueError("product source manifest implies unsupported admission")
        if not product["established_facts"] or not product["unresolved_checks"]:
            raise ValueError("product source facts or unresolved checks are empty")
        counts[product["source_grade"]] += 1
    return counts


def portfolio_return(weights: Mapping[str, float], sleeve_returns: Mapping[str, float]) -> float:
    if tuple(weights) != tuple(sleeve_returns):
        raise ValueError("weight and return sleeve order differs")
    if not math.isclose(sum(float(value) for value in weights.values()), 1.0, abs_tol=1e-12):
        raise ValueError("weights do not sum to one")
    if any(not math.isfinite(float(value)) for value in (*weights.values(), *sleeve_returns.values())):
        raise ValueError("portfolio input is nonfinite")
    return sum(float(weights[sleeve]) * float(sleeve_returns[sleeve]) for sleeve in weights)


def portfolio_volatility(weights: Mapping[str, float], covariance: Sequence[Sequence[float]]) -> float:
    values = [float(value) for value in weights.values()]
    if len(covariance) != len(values) or any(len(row) != len(values) for row in covariance):
        raise ValueError("covariance dimensions differ")
    variance = sum(values[i] * float(covariance[i][j]) * values[j] for i in range(len(values)) for j in range(len(values)))
    if not math.isfinite(variance) or variance < -1e-12:
        raise ValueError("portfolio variance is invalid")
    return math.sqrt(max(0.0, variance))


def choose_robust_candidate(
    anchor: Mapping[str, float],
    candidates: Sequence[Mapping[str, float]],
    views: Sequence[Mapping[str, float]],
    covariance: Sequence[Sequence[float]],
    *,
    volatility_tolerance: float = 0.0025,
) -> dict[str, Any]:
    if not candidates or not views:
        raise ValueError("candidate grid and views are required")
    anchor_volatility = portfolio_volatility(anchor, covariance)
    eligible = []
    for index, candidate in enumerate(candidates):
        if tuple(candidate) != tuple(anchor):
            raise ValueError("candidate sleeve order differs")
        candidate_volatility = portfolio_volatility(candidate, covariance)
        if abs(candidate_volatility - anchor_volatility) > volatility_tolerance:
            continue
        regrets = [portfolio_return(candidate, view) - portfolio_return(anchor, view) for view in views]
        turnover = 0.5 * sum(abs(float(candidate[sleeve]) - float(anchor[sleeve])) for sleeve in anchor)
        eligible.append({
            "candidate_index": index,
            "weights": dict(candidate),
            "volatility": candidate_volatility,
            "minimum_relative_return": min(regrets),
            "view_relative_returns": regrets,
            "turnover": turnover,
        })
    if not eligible:
        return {"status": "ABSTAIN_NO_MATCHED_RISK_CANDIDATE", "anchor_volatility": anchor_volatility}
    winner = sorted(eligible, key=lambda item: (-item["minimum_relative_return"], item["turnover"], item["candidate_index"]))[0]
    if winner["minimum_relative_return"] <= 0:
        return {
            "status": "ABSTAIN_NO_ROBUST_IMPROVEMENT",
            "anchor_volatility": anchor_volatility,
            "best_candidate": winner,
        }
    return {"status": "ROBUST_CANDIDATE_IDENTIFIED", "anchor_volatility": anchor_volatility, "best_candidate": winner}


def stage_weights(current: Mapping[str, float], target: Mapping[str, float], *, fraction: float = 0.25) -> dict[str, float]:
    if tuple(current) != tuple(target) or not 0 < fraction <= 1:
        raise ValueError("staging inputs are invalid")
    staged = {sleeve: float(current[sleeve]) + fraction * (float(target[sleeve]) - float(current[sleeve])) for sleeve in current}
    if any(value < -1e-12 for value in staged.values()) or not math.isclose(sum(staged.values()), 1.0, abs_tol=1e-12):
        raise ValueError("staged weights are invalid")
    return staged


__all__ = (
    "DISPOSITIONS",
    "ORIGINS",
    "REQUIRED_ORIGIN_FIELDS",
    "assess_origins",
    "choose_robust_candidate",
    "portfolio_return",
    "portfolio_volatility",
    "stage_weights",
    "validate_candidates",
    "validate_no_authority",
    "validate_product_sources",
)
