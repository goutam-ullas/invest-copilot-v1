"""Pure calculations for the V28 fiscal, currency, and hedge bridge."""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence


AUTHORITY = {key: False for key in ("selection", "allocation", "deployment", "orders", "trades")}
FOCUS_POINTS = ("R08", "R10", "R12", "R14")
QV_DOSES = (0.0, 0.1, 0.2, 0.3, 0.5)


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def _percentile_rank(values: Sequence[float], value: float) -> float:
    if not values:
        raise ValueError("percentile sample is empty")
    return sum(item <= value for item in values) / len(values)


def summarize_auctions(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    clean = []
    for row in rows:
        if row.get("security_term") not in {"10-Year", "30-Year"}:
            raise ValueError("auction term outside the bounded panel")
        if row.get("inflation_index_security") != "No":
            raise ValueError("inflation-indexed auction entered nominal panel")
        total = _finite(row["total_accepted"], "total accepted")
        primary = _finite(row["primary_dealer_accepted"], "primary accepted")
        direct = _finite(row["direct_bidder_accepted"], "direct accepted")
        indirect = _finite(row["indirect_bidder_accepted"], "indirect accepted")
        competitive_sponsorship = primary + direct + indirect
        if total <= 0 or competitive_sponsorship <= 0:
            raise ValueError("auction accepted amounts must be positive")
        clean.append({
            "auction_date": str(row["auction_date"]),
            "security_term": str(row["security_term"]),
            "cusip": str(row["cusip"]),
            "reopening": str(row["reopening"]),
            "high_yield_pct": _finite(row["high_yield"], "high yield"),
            "bid_to_cover": _finite(row["bid_to_cover_ratio"], "bid to cover"),
            "offering_usd": _finite(row["offering_amt"], "offering amount"),
            "primary_dealer_share": primary / competitive_sponsorship,
            "direct_bidder_share": direct / competitive_sponsorship,
            "indirect_bidder_share": indirect / competitive_sponsorship,
            "competitive_sponsorship_coverage_of_total_accepted": competitive_sponsorship / total,
        })
    if not clean:
        raise ValueError("nominal auction panel is empty")

    by_term = {}
    for term in ("10-Year", "30-Year"):
        term_rows = sorted((row for row in clean if row["security_term"] == term), key=lambda row: row["auction_date"])
        if len(term_rows) < 4:
            raise ValueError(f"{term} auction history is too short")
        latest = term_rows[-1]
        btc = [row["bid_to_cover"] for row in term_rows]
        dealer = [row["primary_dealer_share"] for row in term_rows]
        by_term[term] = {
            "observations": len(term_rows),
            "first_auction_date": term_rows[0]["auction_date"],
            "latest": latest,
            "bid_to_cover_min": min(btc),
            "bid_to_cover_median": sorted(btc)[len(btc) // 2],
            "latest_bid_to_cover_percentile": _percentile_rank(btc, latest["bid_to_cover"]),
            "latest_primary_dealer_share_percentile": _percentile_rank(dealer, latest["primary_dealer_share"]),
        }
    return {
        "period": {"first": min(row["auction_date"] for row in clean), "last": max(row["auction_date"] for row in clean)},
        "observations": len(clean),
        "by_term": by_term,
        "interpretation": "AUCTION_DEMAND_PANEL_ONLY_NO_WHEN_ISSUED_TAIL_OR_SECONDARY_LIQUIDITY",
    }


def exposure_matrix(
    frontier_weights: Mapping[str, Mapping[str, float]],
    spyi_us_country_share: float,
    challenger_us_country_share: float,
) -> list[dict[str, Any]]:
    spyi_share = _finite(spyi_us_country_share, "SPYI US share")
    challenger_share = _finite(challenger_us_country_share, "challenger US share")
    if not 0 <= spyi_share <= 1 or not 0 <= challenger_share <= 1:
        raise ValueError("country shares must lie in [0, 1]")
    rows = []
    for point_id in FOCUS_POINTS:
        weights = frontier_weights.get(point_id)
        if not isinstance(weights, Mapping):
            raise ValueError(f"missing frontier weights for {point_id}")
        equity_weight = _finite(weights.get("global_equity"), "equity weight")
        rows.append({
            "point_id": point_id,
            "equity_weight": equity_weight,
            "challenger_total_portfolio_us_country_proxy": equity_weight * challenger_share,
            "qv_doses": [
                {
                    "qv_dose_of_equity": dose,
                    "equity_sleeve_us_country_proxy": (1 - dose) * spyi_share + dose,
                    "total_portfolio_us_country_proxy": equity_weight * ((1 - dose) * spyi_share + dose),
                }
                for dose in QV_DOSES
            ],
        })
    return rows


def hedge_carry_proxy(
    usd_overnight_pct: float,
    eur_overnight_pct: float,
    usd_observation_date: str | None = None,
    eur_observation_date: str | None = None,
) -> dict[str, Any]:
    usd = _finite(usd_overnight_pct, "USD overnight rate")
    eur = _finite(eur_overnight_pct, "EUR overnight rate")
    return {
        "usd_overnight_pct": usd,
        "eur_overnight_pct": eur,
        "usd_observation_date": usd_observation_date,
        "eur_observation_date": eur_observation_date,
        "indicative_annual_drag_to_hedge_usd_into_eur_pct": usd - eur,
        "boundary": "SHORT_RATE_DIFFERENTIAL_PROXY_NOT_EXECUTABLE_FORWARD_QUOTE; EXCLUDES_CROSS_CURRENCY_BASIS_FEES_AND_ROLL_SLIPPAGE",
    }


def duration_shocks(candidates: Sequence[Mapping[str, Any]], shocks_bps: Sequence[int]) -> list[dict[str, Any]]:
    result = []
    for candidate in candidates:
        ytm = _finite(candidate["ytm_pct"], "YTM")
        duration = _finite(candidate["duration_years"], "duration")
        if ytm < -5 or duration <= 0:
            raise ValueError("duration candidate fields outside bounds")
        row = dict(candidate)
        row["one_year_rate_shock_approximation"] = [
            {
                "yield_shock_bps": int(shock),
                "price_effect_pct": -duration * shock / 100.0,
                "carry_plus_price_effect_pct": ytm - duration * shock / 100.0,
            }
            for shock in shocks_bps
        ]
        result.append(row)
    return result


def scenario_biographies(d6: Mapping[str, Any]) -> list[dict[str, Any]]:
    points = {row["point_id"]: row for row in d6["points"]}
    rows = []
    for point_id in FOCUS_POINTS:
        point = points[point_id]
        scenarios = {row["scenario_id"]: row for row in point["scenario_results"]}
        cases = {}
        for scenario_id in (
            "fiscal_dominance_currency_debasement",
            "stagflation_positive_stock_bond_correlation",
            "liquidity_crisis",
            "deflationary_credit_contraction",
            "productivity_upside",
        ):
            scenario = scenarios[scenario_id]
            case_returns = {
                item["case_id"]: _finite(item["portfolio_return"], "scenario return")
                for item in scenario["cases"]
            }
            point_case = next(item for item in scenario["cases"] if item["case_id"] == "point")
            cases[scenario_id] = {
                "portfolio_return": _finite(point_case["portfolio_return"], "scenario return"),
                "case_returns": case_returns,
                "sleeve_contributions": dict(point_case["sleeve_contributions"]),
                "interpretation": scenario["interpretation"],
            }
        fiscal = cases["fiscal_dominance_currency_debasement"]["sleeve_contributions"]
        liquidity = cases["liquidity_crisis"]["sleeve_contributions"]
        rows.append({
            "point_id": point_id,
            "weights": dict(point["weights"]),
            "cases": cases,
            "outer_assumption_range": {
                "minimum": min(value for case in cases.values() for value in case["case_returns"].values()),
                "maximum": max(value for case in cases.values() for value in case["case_returns"].values()),
                "boundary": "ENVELOPE_ACROSS_FROZEN_D6_ASSUMPTIONS_NOT_PROBABILITY_WEIGHTED_FORWARD_INTERVAL",
            },
            "plain_language": {
                "fiscal_dominance": "Nominal bonds and equities are the principal modeled losses; gold, commodities, and cash partly offset them.",
                "liquidity_crisis": "Equity is the principal modeled loss; nominal bonds help, while commodities can also fall in liquidation.",
                "largest_fiscal_drag": min(fiscal, key=fiscal.get),
                "largest_liquidity_drag": min(liquidity, key=liquidity.get),
            },
        })
    return rows


def build_result(inputs: Mapping[str, Any], d6: Mapping[str, Any], auction_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if inputs.get("authority") != AUTHORITY:
        raise ValueError("authority must remain closed")
    auction = summarize_auctions(auction_rows)
    exposure = exposure_matrix(inputs["frontier_weights"], inputs["spyi_us_country_share"], inputs["challenger_us_country_share"])
    return {
        "schema_version": "1.0",
        "artifact": "v28_fiscal_hedge_bridge_result_v1",
        "as_of_date": inputs["as_of_date"],
        "status": "V28_RESEARCH_EXECUTED_POST_BUYBACK_EFFECT_REMAINS_TIME_GATED",
        "treasury_auction_diagnostics": auction,
        "intervention_timing": dict(inputs["intervention_timing"]),
        "equity_country_exposure": {
            "spyi_country_of_risk_as_of": inputs["spyi_country_of_risk_as_of"],
            "spyi_us_country_share": inputs["spyi_us_country_share"],
            "challenger_us_country_share": inputs["challenger_us_country_share"],
            "qv_country_scope": "UNITED_STATES_ONLY_RESEARCH_UNIVERSE",
            "matrix": exposure,
            "boundary": "COUNTRY_OF_RISK_PROXY_NOT_EXACT_USD_BETA_REVENUE_EXPOSURE_OR_CURRENCY_DELTA",
        },
        "fx_hedge_economics": hedge_carry_proxy(
            inputs["sofr_pct"], inputs["estr_pct"], inputs["sofr_date"], inputs["estr_date"]
        ),
        "sovereign_duration_roles": duration_shocks(inputs["duration_candidates"], (-100, 100, 200)),
        "duration_evidence": dict(inputs["duration_evidence"]),
        "scenario_biographies": scenario_biographies(d6),
        "conclusion": {
            "acute_treasury_crisis": "NOT_ESTABLISHED",
            "structural_fiscal_pressure": "CONFIRMED_BY_V28_V1",
            "current_hedges": "GOLD_COMMODITIES_CASH_LINKERS_AND_NOMINAL_BONDS_HAVE_SCENARIO_SPECIFIC_NOT_UNIVERSAL_ROLES",
            "fx_hedging": "ECONOMICALLY_MEANINGFUL_COST_PROXY_REQUIRES_SCENARIO_AND_EXACT_FORWARD_TEST_BEFORE_ADMISSION",
            "long_duration": "NOT_ADMITTED_AS_FRONTIER_SHIFTER; RETAINED_ONLY_AS_DEFLATION_SCENARIO_ROLE",
            "portfolio_action": None,
        },
        "open_evidence": [
            "post_2026_09_09_long_end_buyback_execution_and_secondary_liquidity",
            "when_issued_auction_tail_series",
            "exact_EURUSD_forward_quotes_and_roll_costs",
            "economic_currency_exposure_beyond_country_of_risk",
        ],
        "sources": dict(inputs["sources"]),
        "authority": dict(AUTHORITY),
    }
