#!/usr/bin/env python3
"""Build an explicitly provisional F8.2 structural-return preview."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.fund_policy.forward_structural_returns_v1 import (  # noqa: E402
    CASES,
    additive_driver_return,
    cash_return,
    equity_nominal_return,
    frontier_nominal_return,
    inflation_linked_bond_nominal_return,
    nominal_bond_return,
    validate_ordered_cases,
)


ASSESSMENT = ROOT / "docs/fund/f8-current-starting-conditions-assessment-v1-2026-08-20.json"
FRONTIER = ROOT / "docs/fund/v9-frontier-convergence-kit-v1-2026-08-15.json"
JSON_OUTPUT = ROOT / "docs/fund/f8-structural-prior-preview-v2-2026-08-20.json"
MD_OUTPUT = ROOT / "docs/fund/f8-structural-prior-preview-v2-2026-08-20.md"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _annual_valuation_change(start_pe: float, terminal_pe: float, years: int = 10) -> float:
    return (terminal_pe / start_pe) ** (1 / years) - 1


def _real_return(nominal: float, inflation: float) -> float:
    return (1 + nominal) / (1 + inflation) - 1


def main() -> None:
    assessment = json.loads(ASSESSMENT.read_text())
    frontier = json.loads(FRONTIER.read_text())
    observations = assessment["observations"]
    spyi = observations["SPYI"]
    eunh = observations["EUNH"]
    ibci = observations["IBCI"]

    inflation = {"pessimistic": .015, "central": .02, "optimistic": .025}
    assumptions = {
        "global_equity": {
            "observed_dividend_yield": spyi["index_dividend_yield"],
            "observed_current_year_pe": spyi["current_year_price_to_earnings"],
            "terminal_pe": {"pessimistic": 14.0, "central": 16.0, "optimistic": 19.0},
            "net_buyback_yield": {"pessimistic": -.002, "central": .005, "optimistic": .01},
            "real_earnings_growth": {"pessimistic": 0.0, "central": .015, "optimistic": .025},
            "real_earnings_growth_definition": (
                "aggregate_corporate_real_earnings_growth_before_per_share_buyback_effect"
            ),
            "inflation": inflation,
            "fees": .0017,
            "fund_level_tax_tracking_drag": {
                "pessimistic": .005, "central": .003, "optimistic": .0015,
            },
        },
        "nominal_bonds": {
            "observed_yield_to_maturity": (
                eunh["weighted_average_yield_to_maturity"]["raw_value"] / 100
            ),
            "observed_effective_duration": eunh["effective_duration"]["raw_value"],
            "roll_carry_adjustment": {
                "pessimistic": -.002, "central": 0.0, "optimistic": .002,
            },
            "terminal_yield_change": {
                "pessimistic": .01, "central": 0.0, "optimistic": -.01,
            },
            "annual_default_loss": 0.0,
            "fees": eunh["expense_ratio"]["raw_value"] / 100,
        },
        "inflation_linked_bonds": {
            "observed_real_yield": ibci["real_yield"]["raw_value"] / 100,
            "observed_effective_duration": ibci["effective_duration"]["raw_value"],
            "inflation": inflation,
            "terminal_real_yield_change": {
                "pessimistic": .0075, "central": 0.0, "optimistic": -.0075,
            },
            "fees": ibci["expense_ratio"]["raw_value"] / 100,
        },
        "gold": {
            "inflation": inflation,
            "annual_real_price_change": {
                "pessimistic": -.035, "central": 0.0, "optimistic": .035,
            },
            "fees": .0012,
            "confidence": "LOW_SCENARIO_SENSITIVE_NON_INCOME_ASSET",
        },
        "broad_commodities": {
            "collateral_yield": {
                "pessimistic": .01, "central": .0175, "optimistic": .03,
            },
            "curve_roll": {"pessimistic": -.04, "central": -.01, "optimistic": .01},
            "spot_inflation_response": inflation,
            "fees_and_implementation_drag": .0046,
            "confidence": "LOW_EXCESS_TO_TOTAL_RETURN_BRIDGE_PENDING",
        },
        "cash": {
            "average_short_rate": {
                "pessimistic": .005, "central": .0175, "optimistic": .03,
            },
            "fees": .001,
        },
    }

    sleeve_returns = {case: {} for case in CASES}
    for case in CASES:
        equity = assumptions["global_equity"]
        sleeve_returns[case]["global_equity"] = equity_nominal_return(
            dividend_yield=equity["observed_dividend_yield"],
            net_buyback_yield=equity["net_buyback_yield"][case],
            real_earnings_growth=equity["real_earnings_growth"][case],
            inflation=equity["inflation"][case],
            annual_valuation_normalization=_annual_valuation_change(
                equity["observed_current_year_pe"], equity["terminal_pe"][case]
            ),
            fund_fee=equity["fees"],
            fund_level_tax_tracking_drag=equity["fund_level_tax_tracking_drag"][case],
        )
        bonds = assumptions["nominal_bonds"]
        sleeve_returns[case]["nominal_bonds"] = nominal_bond_return(
            yield_to_maturity=bonds["observed_yield_to_maturity"],
            roll_carry_adjustment=bonds["roll_carry_adjustment"][case],
            annual_default_loss=bonds["annual_default_loss"],
            effective_duration=bonds["observed_effective_duration"],
            terminal_yield_change=bonds["terminal_yield_change"][case],
            horizon_years=10,
            fees_and_tax=bonds["fees"],
        )
        linkers = assumptions["inflation_linked_bonds"]
        sleeve_returns[case]["inflation_linked_bonds"] = inflation_linked_bond_nominal_return(
            starting_real_yield=linkers["observed_real_yield"],
            inflation=linkers["inflation"][case],
            effective_duration=linkers["observed_effective_duration"],
            terminal_real_yield_change=linkers["terminal_real_yield_change"][case],
            horizon_years=10,
            fees_and_tax=linkers["fees"],
        )
        gold = assumptions["gold"]
        sleeve_returns[case]["gold"] = additive_driver_return(
            drivers={
                "inflation": gold["inflation"][case],
                "real_price_change": gold["annual_real_price_change"][case],
            },
            implementation_drag=gold["fees"],
        )
        commodities = assumptions["broad_commodities"]
        sleeve_returns[case]["broad_commodities"] = additive_driver_return(
            drivers={
                "collateral_yield": commodities["collateral_yield"][case],
                "curve_roll": commodities["curve_roll"][case],
                "spot_inflation_response": commodities["spot_inflation_response"][case],
            },
            implementation_drag=commodities["fees_and_implementation_drag"],
        )
        cash = assumptions["cash"]
        sleeve_returns[case]["cash"] = cash_return(
            average_short_rate=cash["average_short_rate"][case], fees_and_tax=cash["fees"]
        )

    for sleeve in sleeve_returns["central"]:
        validate_ordered_cases({case: sleeve_returns[case][sleeve] for case in CASES})

    point_results = {}
    for point in frontier["points"]:
        weights = dict(zip(
            point["composition"]["sleeve_order"],
            point["composition"]["binary64_weights"],
            strict=True,
        ))
        nominal = {
            case: frontier_nominal_return(weights=weights, sleeve_returns=sleeve_returns[case])
            for case in CASES
        }
        validate_ordered_cases(nominal)
        point_results[point["point_id"]] = {
            "weights": weights,
            "nominal_annual_return": nominal,
            "real_annual_return": {
                case: _real_return(nominal[case], inflation[case]) for case in CASES
            },
        }

    result = {
        "schema_version": "1.0",
        "artifact": "f8_structural_prior_preview_v2",
        "status": "PROVISIONAL_UNCONDITIONAL_PRIOR_SENSITIVITY_NOT_DECISION_READY",
        "source_bindings": {
            "starting_conditions_assessment": _sha256(ASSESSMENT),
            "frontier_kit": _sha256(FRONTIER),
            "arithmetic_kernel": _sha256(
                API_ROOT / "app/fund_policy/forward_structural_returns_v1.py"
            ),
        },
        "assumptions": assumptions,
        "prior_classification": {
            "observed_current": [
                "SPYI_index_dividend_yield", "SPYI_current_year_PE",
                "EUNH_YTM_and_duration", "IBCI_real_yield_and_duration",
            ],
            "structural_judgment_pending_calibration": [
                "terminal_equity_PE", "aggregate_real_earnings_growth",
                "net_buyback_yield", "average_cash_rate", "gold_real_price_change",
                "commodity_collateral_yield", "commodity_curve_roll",
                "equity_fund_level_tax_tracking_drag",
            ],
            "unresolved": [
                "state_conditional_joint_dependence", "transition_probabilities",
                "EXXY_specific_excess_to_total_return_bridge",
            ],
        },
        "sleeve_nominal_annual_returns": sleeve_returns,
        "points": point_results,
        "interpretation": {
            "central_is_not_a_probability_weighted_forecast": True,
            "cases_are_parameter_sensitivities_not_regimes": True,
            "cases_are_not_percentiles_or_probabilities": True,
            "joint_case_dependence_is_not_admitted": True,
            "historical_2012_2026_mean_used_as_forward_return": False,
            "gold_and_commodity_confidence": "LOW",
            "next_required_step": (
                "independent_assumption_review_then_regime_conditional_distributions_"
                "and_probability_weighted_simulation"
            ),
        },
        "authority": {
            "selection": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False,
        },
    }
    encoded = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    JSON_OUTPUT.write_bytes(encoded)

    lines = [
        "# F8 Structural Prior Preview V2", "",
        f"**Status:** `{result['status']}`",
        f"**Result SHA-256:** `{hashlib.sha256(encoded).hexdigest()}`",
        "**Authority:** research sensitivity only; no selection, allocation, deployment, orders, or trades",
        "", "## Frontier Preview", "",
        "| Point | Pessimistic nominal | Central nominal | Optimistic nominal | Central real |",
        "|---|---:|---:|---:|---:|",
    ]
    for point_id, point in point_results.items():
        lines.append(
            f"| {point_id} | {point['nominal_annual_return']['pessimistic']:.2%} | "
            f"{point['nominal_annual_return']['central']:.2%} | "
            f"{point['nominal_annual_return']['optimistic']:.2%} | "
            f"{point['real_annual_return']['central']:.2%} |"
        )
    lines.extend([
        "", "## Reading This Correctly", "",
        "These are transparent ten-year annualized marginal parameter envelopes, not probabilities, percentiles, named regimes, or promises. The central column is an assumption set, not the expected value of a fitted regime model. The result deliberately does not reuse the 2012-2026 realized mean as its forward return.",
        "",
        "Gold and commodity ranges are widest and lowest-confidence because they have no stable cash-flow anchor and the commodity excess-to-total-return bridge remains provisional. The next scientific step is to estimate conditional distributions and transition probabilities, then test whether that layer improves on climatology and this unconditional baseline.",
        "",
    ])
    MD_OUTPUT.write_text("\n".join(lines), encoding="ascii")
    print(json.dumps({
        "path": str(JSON_OUTPUT.relative_to(ROOT)),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "status": result["status"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
