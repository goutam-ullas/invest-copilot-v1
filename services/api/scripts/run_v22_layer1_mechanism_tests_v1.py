"""Build V22 Layer 1 current-vintage mechanism tests.

This runner measures mechanism-level evidence from the locked D4/L1 data bed.
It produces research-prior evidence only; it does not admit candidates, select
capital, or claim prospective forecast skill.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import d4_v6_deep_history as d4  # noqa: E402
from app.fund_policy import v22_mechanism_tests  # noqa: E402


AS_OF_DATE = "2026-08-19"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
OWNER_TRUTH_ROOT = SERVICE_ROOT / ".fund-account-truth" / OWNER_PROFILE_ID

DOCS_ROOT = REPO_ROOT / "docs/fund"
ATLAS_ROOT = DOCS_ROOT / "mechanism-atlas"

JST_PATH = OWNER_TRUTH_ROOT / "d4-source-data/jst-d4-normalized.csv"
D4_RESULT_PATH = OWNER_TRUTH_ROOT / "d4-deep-history-outcome-v4/result.json"
D5_QV_RESULT_PATH = OWNER_TRUTH_ROOT / "d5-factor-satellite-f2a-us-pit-v4/private-result.json"
D5_QV_CUSTOM_RESULT_PATH = (
    OWNER_TRUTH_ROOT / "d5-qv-custom-us-shadow-v1/private-result.json"
)
BIS_PANEL_PATH = (
    OWNER_TRUTH_ROOT
    / "v22-layer1-bis-selected-panel-v1/normalized/bis-selected-long-panel-v1.csv"
)

SCORECARDS_PATH = (
    ATLAS_ROOT / "v22-layer1-mechanism-scorecards-v1-2026-08-19.json"
)
DATA_BED_MANIFEST_PATH = (
    ATLAS_ROOT / "v22-layer1-global-data-bed-manifest-2026-08-19.json"
)
ATLAS_MANIFEST_PATH = ATLAS_ROOT / "v22-mechanism-atlas-manifest-2026-08-19.json"
D4_SOURCE_DISPOSITION_PATH = DOCS_ROOT / "d4-final-source-admission-disposition-2026-08-15.md"
WDI_RECEIPT_PATH = DOCS_ROOT / "v22-layer1-wdi-panel-public-receipt-2026-08-19.json"
IMF_WEO_RECEIPT_PATH = DOCS_ROOT / "v22-layer1-imf-weo-panel-public-receipt-2026-08-19.json"
BIS_RECEIPT_PATH = DOCS_ROOT / "v22-layer1-bis-selected-panel-public-receipt-2026-08-19.json"

OUTPUT_JSON = ATLAS_ROOT / "v22-layer1-mechanism-tests-v1-2026-08-19.json"
OUTPUT_MD = ATLAS_ROOT / "v22-layer1-mechanism-tests-v1-2026-08-19.md"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _repo_relative(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path.relative_to(SERVICE_ROOT))


def _file_reference(path: Path) -> dict[str, str]:
    return {"path": _repo_relative(path), "sha256": _sha256(path)}


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _safe_mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def _safe_median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _jst_panel_rows() -> list[dict[str, Any]]:
    panel = d4.build_panel(d4.load_jst(JST_PATH.read_bytes()))
    rows: list[dict[str, Any]] = []
    for iso, year_rows in panel.items():
        for year, row in year_rows.items():
            inflation = row["inflation"]
            bill_real = (1.0 + row["bill_rate_proxy"]) / (1.0 + inflation) - 1.0
            bond_real = (1.0 + row["bond"]) / (1.0 + inflation) - 1.0
            rows.append(
                {
                    "iso": iso,
                    "year": year,
                    "inflation": inflation,
                    "equity_real": row["equity_real"],
                    "bill_real": bill_real,
                    "bond_real": bond_real,
                }
            )
    return rows


def _equity_premium_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_country: dict[str, list[dict[str, Any]]] = defaultdict(list)
    excess_returns: list[float] = []
    for row in rows:
        by_country[str(row["iso"])].append(row)
        excess_returns.append(float(row["equity_real"]) - float(row["bill_real"]))

    country_means = {
        iso: statistics.fmean(
            float(row["equity_real"]) - float(row["bill_real"]) for row in iso_rows
        )
        for iso, iso_rows in by_country.items()
    }

    ten_year_relative_wealth: list[float] = []
    for iso_rows in by_country.values():
        ordered = sorted(iso_rows, key=lambda row: int(row["year"]))
        for start in range(0, len(ordered) - 9):
            window = ordered[start : start + 10]
            equity_wealth = math.prod(1.0 + float(row["equity_real"]) for row in window)
            bill_wealth = math.prod(1.0 + float(row["bill_real"]) for row in window)
            ten_year_relative_wealth.append(equity_wealth / bill_wealth - 1.0)

    ten_year_hit_count = sum(value > 0 for value in ten_year_relative_wealth)
    return {
        "country_count": len(country_means),
        "country_positive_mean_excess_count": sum(value > 0 for value in country_means.values()),
        "median_country_mean_excess_return": _safe_median(list(country_means.values())),
        "pooled_mean_excess_return": _safe_mean(excess_returns),
        "pooled_median_excess_return": _safe_median(excess_returns),
        "ten_year_window_count": len(ten_year_relative_wealth),
        "ten_year_equity_beats_bill_count": ten_year_hit_count,
        "ten_year_equity_beats_bill_rate": (
            ten_year_hit_count / len(ten_year_relative_wealth)
            if ten_year_relative_wealth
            else None
        ),
        "median_ten_year_relative_wealth_vs_bill": _safe_median(
            ten_year_relative_wealth
        ),
    }


def _duration_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_country: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_country[str(row["iso"])].append(row)

    high_inflation_bond_real: list[float] = []
    non_high_inflation_bond_real: list[float] = []
    high_weaker_country_count = 0
    eligible_country_count = 0

    for iso_rows in by_country.values():
        country_rows = sorted(iso_rows, key=lambda row: int(row["year"]))
        inflation_values = sorted(float(row["inflation"]) for row in country_rows)
        if not inflation_values:
            continue
        threshold = inflation_values[int(0.75 * (len(inflation_values) - 1))]
        high_rows = [row for row in country_rows if float(row["inflation"]) >= threshold]
        other_rows = [row for row in country_rows if float(row["inflation"]) < threshold]
        if not high_rows or not other_rows:
            continue
        high_values = [float(row["bond_real"]) for row in high_rows]
        other_values = [float(row["bond_real"]) for row in other_rows]
        high_inflation_bond_real.extend(high_values)
        non_high_inflation_bond_real.extend(other_values)
        eligible_country_count += 1
        if statistics.fmean(high_values) < statistics.fmean(other_values):
            high_weaker_country_count += 1

    negative_equity_rows = [row for row in rows if float(row["equity_real"]) < 0.0]
    bond_beats_count = sum(
        float(row["bond_real"]) > float(row["equity_real"])
        for row in negative_equity_rows
    )

    return {
        "eligible_country_count": eligible_country_count,
        "high_inflation_weaker_country_count": high_weaker_country_count,
        "median_high_inflation_bond_real_return": _safe_median(high_inflation_bond_real),
        "median_non_high_inflation_bond_real_return": _safe_median(
            non_high_inflation_bond_real
        ),
        "negative_equity_years": len(negative_equity_rows),
        "bond_beats_equity_in_negative_equity_years_count": bond_beats_count,
        "bond_beats_equity_in_negative_equity_years_rate": (
            bond_beats_count / len(negative_equity_rows)
            if negative_equity_rows
            else None
        ),
        "median_bond_real_return_in_negative_equity_years": _safe_median(
            [float(row["bond_real"]) for row in negative_equity_rows]
        ),
    }


def _inflation_real_assets_metrics() -> dict[str, Any]:
    result = _load_json(D4_RESULT_PATH)
    stress = result["panel_b_stress"]
    named_episodes = stress["named_episodes"]
    drawdowns = stress["exhaustive"]
    return {
        "named_episode_total_returns": {
            "stagflation_1973_1974": {
                "aqr_commodity_excess_return": named_episodes[
                    "aqr_commodity_excess_return"
                ]["STAGFLATION_1973_74"]["metric"]["cumulative_return"],
                "world_bank_gold_usd_price_change": named_episodes[
                    "world_bank_usd_gold_price_change"
                ]["STAGFLATION_1973_74"]["metric"]["cumulative_return"],
                "us_equity_total_return": named_episodes[
                    "ken_french_us_equity_total_return"
                ]["STAGFLATION_1973_74"]["metric"]["cumulative_return"],
            },
            "postwar_inflation_1946_1948": {
                "aqr_commodity_excess_return": named_episodes[
                    "aqr_commodity_excess_return"
                ]["POSTWAR_INFLATION_1946_48"]["metric"]["cumulative_return"],
                "us_equity_total_return": named_episodes[
                    "ken_french_us_equity_total_return"
                ]["POSTWAR_INFLATION_1946_48"]["metric"]["cumulative_return"],
                "gold_status": named_episodes["world_bank_usd_gold_price_change"][
                    "POSTWAR_INFLATION_1946_48"
                ]["status"],
            },
            "deflation_1930_1932": {
                "aqr_commodity_excess_return": named_episodes[
                    "aqr_commodity_excess_return"
                ]["DEFLATION_1931"]["metric"]["cumulative_return"],
                "us_equity_total_return": named_episodes[
                    "ken_french_us_equity_total_return"
                ]["DEFLATION_1931"]["metric"]["cumulative_return"],
                "gold_status": named_episodes["world_bank_usd_gold_price_change"][
                    "DEFLATION_1931"
                ]["status"],
            },
        },
        "exhaustive_deepest_drawdowns": {
            "aqr_commodity_excess_return": drawdowns["aqr_commodity_excess_return"][
                "deepest_drawdown"
            ]["drawdown"],
            "world_bank_gold_usd_price_change": drawdowns[
                "world_bank_usd_gold_price_change"
            ]["deepest_drawdown"]["drawdown"],
            "us_equity_total_return": drawdowns["ken_french_us_equity_total_return"][
                "deepest_drawdown"
            ]["drawdown"],
        },
        "longest_recovery_years": {
            "aqr_commodity_excess_return": drawdowns["aqr_commodity_excess_return"][
                "longest_completed_recovery"
            ]["duration_years"],
            "world_bank_gold_usd_price_change": drawdowns[
                "world_bank_usd_gold_price_change"
            ]["longest_completed_recovery"]["duration_years"],
            "us_equity_total_return": drawdowns["ken_french_us_equity_total_return"][
                "longest_completed_recovery"
            ]["duration_years"],
        },
    }


def _quality_value_metrics() -> dict[str, Any]:
    qv_result = _load_json(D5_QV_RESULT_PATH)
    custom_result = _load_json(D5_QV_CUSTOM_RESULT_PATH)
    qv_long_only = qv_result["candidates"]["qv_long_only"]
    global_momentum = qv_result["candidates"]["global_momentum"]
    custom_summary = custom_result["summary"]
    return {
        "qv_long_only_equal_weight_minus_cap_weight": qv_long_only["summary"],
        "global_momentum_comparator": global_momentum["summary"],
        "custom_top50_expression_test": custom_summary,
        "expression_disposition": {
            "qv_long_only": qv_long_only["summary"]["disposition"],
            "custom_top50_shadow": custom_summary["disposition"],
        },
    }


def _bis_credit_liquidity_metrics() -> dict[str, Any]:
    by_area_period: dict[tuple[str, int], dict[str, float]] = defaultdict(dict)
    areas: set[str] = set()

    def quarter_index(period: str) -> int | None:
        try:
            year_text, quarter_text = period.split("-Q", 1)
            quarter = int(quarter_text)
            if quarter not in {1, 2, 3, 4}:
                return None
            return int(year_text) * 4 + quarter
        except ValueError:
            return None

    with BIS_PANEL_PATH.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            status = row.get("value_status")
            if status != "observed":
                continue
            selected_series_id = str(row.get("selected_series_id", ""))
            area = str(row.get("reference_area_code", ""))
            period = str(row.get("period", ""))
            period_index = quarter_index(period)
            value_text = row.get("value")
            if not area or period_index is None or value_text in (None, ""):
                continue
            try:
                value = float(value_text)
            except ValueError:
                continue
            by_area_period[(area, period_index)][selected_series_id] = value
            areas.add(area)

    matched_real_house_yoy: list[float] = []
    matched_areas: set[str] = set()
    high_gap_real_house_yoy: list[float] = []
    normal_gap_real_house_yoy: list[float] = []
    bust_real_house_yoy: list[float] = []
    non_bust_real_house_yoy: list[float] = []

    for (area, period_index), values in sorted(by_area_period.items()):
        real_house_price = values.get("bis_house_price_real_index")
        prior_values = by_area_period.get((area, period_index - 4), {})
        prior_real_house_price = prior_values.get("bis_house_price_real_index")
        if (
            real_house_price is None
            or prior_real_house_price is None
            or prior_real_house_price <= 0.0
        ):
            continue
        real_house_yoy = real_house_price / prior_real_house_price - 1.0
        credit_gap = values.get("bis_credit_gap_private")
        prior_credit_gap = prior_values.get("bis_credit_gap_private")
        if credit_gap is not None:
            matched_real_house_yoy.append(real_house_yoy)
            matched_areas.add(area)
            if credit_gap >= 10.0:
                high_gap_real_house_yoy.append(real_house_yoy)
            else:
                normal_gap_real_house_yoy.append(real_house_yoy)
        if credit_gap is not None and prior_credit_gap is not None:
            credit_gap_yoy = credit_gap - prior_credit_gap
            if credit_gap_yoy <= -5.0:
                bust_real_house_yoy.append(real_house_yoy)
            else:
                non_bust_real_house_yoy.append(real_house_yoy)

    return {
        "area_count": len(areas),
        "overlap_area_count": len(matched_areas),
        "overlap_real_house_price_and_credit_gap_observations": len(
            matched_real_house_yoy
        ),
        "high_private_credit_gap_threshold": 10.0,
        "high_private_credit_gap_observations": len(high_gap_real_house_yoy),
        "normal_private_credit_gap_observations": len(normal_gap_real_house_yoy),
        "median_real_house_price_yoy_high_private_credit_gap": _safe_median(
            high_gap_real_house_yoy
        ),
        "median_real_house_price_yoy_normal_private_credit_gap": _safe_median(
            normal_gap_real_house_yoy
        ),
        "private_credit_gap_bust_yoy_change_threshold": -5.0,
        "credit_bust_observations": len(bust_real_house_yoy),
        "non_bust_observations": len(non_bust_real_house_yoy),
        "median_real_house_price_yoy_credit_bust": _safe_median(bust_real_house_yoy),
        "median_real_house_price_yoy_non_bust": _safe_median(non_bust_real_house_yoy),
        "negative_real_house_price_yoy_rate_credit_bust": (
            sum(value < 0 for value in bust_real_house_yoy)
            / len(bust_real_house_yoy)
            if bust_real_house_yoy
            else None
        ),
        "negative_real_house_price_yoy_rate_non_bust": (
            sum(value < 0 for value in non_bust_real_house_yoy)
            / len(non_bust_real_house_yoy)
            if non_bust_real_house_yoy
            else None
        ),
    }


def _build_mechanism_tests() -> list[dict[str, Any]]:
    jst_rows = _jst_panel_rows()
    equity_metrics = _equity_premium_metrics(jst_rows)
    duration_metrics = _duration_metrics(jst_rows)
    inflation_metrics = _inflation_real_assets_metrics()
    quality_value_metrics = _quality_value_metrics()
    liquidity_metrics = _bis_credit_liquidity_metrics()

    qv_summary = quality_value_metrics[
        "qv_long_only_equal_weight_minus_cap_weight"
    ]
    custom_qv_summary = quality_value_metrics["custom_top50_expression_test"]
    momentum_summary = quality_value_metrics["global_momentum_comparator"]

    return [
        {
            "mechanism_id": "mech-global-equity-risk-premium",
            "tested_claim": (
                "Broad ownership of productive enterprise has historically earned "
                "a positive real return premium over local short cash bills across "
                "deep-history countries, while remaining crash-prone over finite horizons."
            ),
            "test_status": "SUPPORTIVE_LIMITED",
            "post_test_mechanism_grade": "MEASURED_PRIOR_MEDIUM",
            "capital_authority": False,
            "source_ids": [
                "jst_macrohistory_r6",
                "ken_french_research_factors",
                "world_bank_wdi",
                "imf_weo_sdmx",
            ],
            "data_vintage_classification": "current_vintage_non_point_in_time_historical_panel",
            "sample": {
                "primary_panel": "Jordà-Schularick-Taylor Macrohistory Database R6",
                "countries": equity_metrics["country_count"],
                "annual_panel_years": "1871-2020",
                "ten_year_country_windows": equity_metrics["ten_year_window_count"],
            },
            "metrics": equity_metrics,
            "interpretation": (
                "The first-principle ownership-premium mechanism is strongly present "
                "in the available deep-history panel: every country has a positive "
                "mean real equity excess return over local bills, and equities beat "
                "bills in roughly four out of five rolling ten-year country windows. "
                "The mechanism remains risky because the result is horizon- and "
                "regime-dependent, not a guarantee of future realized premium."
            ),
            "limitations": [
                "The panel is current-vintage and not a point-in-time investable research record.",
                "Country equity indices, investor taxes, implementation vehicles, capital controls, and survivorship details are not fully represented.",
                "A positive mechanism prior does not choose valuation-aware timing, geography, vehicle, or risk sizing.",
            ],
            "required_next_evidence": [
                "Build candidate expressions that separate strategic equity beta from valuation, currency, concentration, and drawdown controls.",
                "Run point-in-time or forward evidence before any candidate receives capital authority.",
                "Stress candidate rules across inflation shocks, wars, depression, valuation extremes, and market-closure episodes.",
            ],
        },
        {
            "mechanism_id": "mech-duration-real-rate",
            "tested_claim": (
                "Sovereign duration can hedge deflationary growth shocks but is "
                "vulnerable when inflation and real-rate repricing dominate."
            ),
            "test_status": "MIXED_REGIME_DEPENDENT",
            "post_test_mechanism_grade": "MEASURED_PRIOR_LOW",
            "capital_authority": False,
            "source_ids": [
                "jst_macrohistory_r6",
                "world_bank_wdi",
                "ecb_eonia_estr_cash_rates",
            ],
            "data_vintage_classification": "current_vintage_non_point_in_time_historical_panel",
            "sample": {
                "primary_panel": "Jordà-Schularick-Taylor Macrohistory Database R6",
                "countries": duration_metrics["eligible_country_count"],
                "annual_panel_years": "1871-2020",
                "negative_equity_years": duration_metrics["negative_equity_years"],
            },
            "metrics": duration_metrics,
            "interpretation": (
                "The hedge mechanism is real but conditional: bonds beat equities "
                "in most negative-equity years, yet real bond returns are materially "
                "worse in high-inflation country-years across every eligible country. "
                "Duration should therefore be treated as a regime-dependent tool, "
                "not a universal safe asset."
            ),
            "limitations": [
                "Annual sovereign-bond total returns are too coarse to identify exact crisis-timing or policy-rate transmission.",
                "Historical sovereign default, capital controls, currency pegs, and investor domicile effects require separate treatment.",
                "The test says little about optimal maturity, TIPS versus nominal bonds, or currency-hedged implementation.",
            ],
            "required_next_evidence": [
                "Create candidate rules that condition duration exposure on inflation trend, real-rate level, fiscal stress, and growth shock indicators.",
                "Add point-in-time yield-curve and inflation-expectation data for investable bond universes.",
                "Stress duration sizing against 1970s inflation, 1994-style bond shocks, zero-rate exits, and debt-sustainability episodes.",
            ],
        },
        {
            "mechanism_id": "mech-inflation-real-assets",
            "tested_claim": (
                "Scarce real assets and commodity-linked exposures can provide "
                "inflation shock resilience, but may suffer long drawdowns and "
                "deflationary weakness."
            ),
            "test_status": "MIXED_REGIME_DEPENDENT",
            "post_test_mechanism_grade": "MEASURED_PRIOR_LOW",
            "capital_authority": False,
            "source_ids": [
                "aqr_commodities_for_the_long_run",
                "world_bank_gold_pink_sheet",
                "ken_french_research_factors",
                "jst_macrohistory_r6",
                "bis_data_portal",
            ],
            "data_vintage_classification": "current_vintage_non_point_in_time_historical_panel",
            "sample": {
                "primary_panels": [
                    "AQR commodities excess-return history",
                    "World Bank gold USD annual price history",
                    "Ken French U.S. market total-return check",
                ],
                "named_episodes": [
                    "1930-1932 deflation",
                    "1946-1948 postwar inflation",
                    "1973-1974 stagflation",
                    "1994 bond shock",
                ],
            },
            "metrics": inflation_metrics,
            "interpretation": (
                "The inflation-resilience mechanism is visible in stagflation and "
                "postwar inflation episodes, where commodities and gold behave very "
                "differently from U.S. equities. The same data also show very deep "
                "and long drawdowns, so the mechanism is a hedge candidate rather "
                "than a standalone return engine."
            ),
            "limitations": [
                "Commodity data are excess returns and do not fully specify collateral return, fees, taxes, or fund implementation.",
                "Gold is a USD spot-price proxy, not a complete investable total-return vehicle.",
                "Inflation linkage differs across energy, metals, agriculture, real estate, infrastructure, and inflation-linked bonds.",
            ],
            "required_next_evidence": [
                "Split candidate expressions by real-asset channel instead of treating inflation hedges as one bucket.",
                "Require carry, roll yield, liquidity, tax, and vehicle-cost analysis before any candidate admission.",
                "Test hedge sizing against deflation, stagflation, supply shocks, and long sideways markets.",
            ],
        },
        {
            "mechanism_id": "mech-quality-value-profitability",
            "tested_claim": (
                "Companies with attractive valuation, profitability, balance-sheet "
                "strength, and shareholder-yield traits may earn a compensated or "
                "behavioral premium after costs, but expression design matters."
            ),
            "test_status": "PENALIZED_EXPRESSION_NOT_MECHANISM",
            "post_test_mechanism_grade": "MEASURED_PRIOR_LOW",
            "capital_authority": False,
            "source_ids": [
                "ken_french_research_factors",
                "d5_us_qv_pit_research_output",
            ],
            "data_vintage_classification": "mixed_locked_pit_research_output_and_current_vintage_public_factor_context",
            "sample": {
                "locked_us_pit_monthly_observations": qv_summary[
                    "observation_count"
                ],
                "custom_top50_monthly_observations": custom_qv_summary[
                    "observation_count"
                ],
                "qv_expression": "locked D5 U.S. QV long-only equal-weight minus cap-weight active return",
                "negative_expression": "locked D5 custom top-50 concentrated shadow expression",
            },
            "metrics": quality_value_metrics,
            "interpretation": (
                "The broad QV expression preserved in D5 remains supportive after "
                "cost sensitivity and sample splits, but the custom top-50 expression "
                "failed badly. The correct update is not to reject the mechanism; it "
                "is to penalize concentrated expression design and require stronger "
                "global and forward validation."
            ),
            "limitations": [
                "The favorable QV evidence is U.S.-centric and expression-specific.",
                "Point-in-time field quality, survivorship control, rebalance mechanics, and transaction-cost assumptions need continued audit.",
                "The failed custom expression warns against converting a mechanism prior into a concentrated stock-picking candidate.",
            ],
            "required_next_evidence": [
                "Build global, sector-neutral, capacity-aware QV candidates before considering admission.",
                "Compare simple transparent factor recipes against ETF/index implementations and manager products.",
                "Require current-vintage global replication plus point-in-time or forward evidence before learning-pilot capital.",
            ],
        },
        {
            "mechanism_id": "mech-trend-following-managed-futures",
            "tested_claim": (
                "Time-series trend following may harvest behavioral underreaction "
                "and crisis convexity across futures markets."
            ),
            "test_status": "INSUFFICIENT_DIRECT_DATA",
            "post_test_mechanism_grade": "SEED_PRIOR",
            "capital_authority": False,
            "source_ids": [
                "aqr_commodities_for_the_long_run",
                "ken_french_research_factors",
                "d5_us_momentum_pit_research_output",
            ],
            "data_vintage_classification": "insufficient_direct_managed_futures_point_in_time_data",
            "sample": {
                "available_proxy": "locked D5 global momentum comparator",
                "proxy_monthly_observations": momentum_summary["observation_count"],
                "direct_managed_futures_panel_status": "not_yet_installed",
            },
            "metrics": {
                "global_momentum_proxy_summary": momentum_summary,
                "direct_cross_asset_futures_trend_test_available": False,
            },
            "interpretation": (
                "The existing momentum proxy is not enough to test managed-futures "
                "trend following. This mechanism remains a plausible seed prior, "
                "but Layer 1 should not upgrade it until direct multi-asset futures "
                "or fund-index evidence is installed."
            ),
            "limitations": [
                "The available proxy is not a multi-asset time-series trend strategy.",
                "Futures collateral return, margin, roll, turnover, fees, and implementation constraints are missing.",
                "Crisis-alpha claims require direct stress-window evidence, not equity momentum extrapolation.",
            ],
            "required_next_evidence": [
                "Acquire direct managed-futures index, CTA, or transparent futures trend data with costs and crisis windows.",
                "Test trend models across commodities, rates, equities, and currencies with realistic collateral and transaction costs.",
                "Keep the mechanism out of candidate admission until direct evidence exists.",
            ],
        },
        {
            "mechanism_id": "mech-liquidity-forced-selling-crowding",
            "tested_claim": (
                "Leverage, credit booms, crowding, and forced selling amplify losses "
                "and create regime risk that should shape sizing, rebalancing, and "
                "liquidity guardrails."
            ),
            "test_status": "RISK_MECHANISM_SUPPORTED_NOT_RETURN_EDGE",
            "post_test_mechanism_grade": "MEASURED_PRIOR_LOW",
            "capital_authority": False,
            "source_ids": [
                "bis_data_portal",
                "world_bank_wdi",
                "jst_macrohistory_r6",
            ],
            "data_vintage_classification": "current_vintage_non_point_in_time_risk_panel",
            "sample": {
                "primary_panel": "BIS selected credit, property price, and exchange-rate series",
                "areas": liquidity_metrics["area_count"],
                "overlap_real_house_price_and_credit_gap_observations": liquidity_metrics[
                    "overlap_real_house_price_and_credit_gap_observations"
                ],
            },
            "metrics": liquidity_metrics,
            "interpretation": (
                "The BIS panel supports liquidity and credit-cycle variables as risk "
                "diagnostics: credit-gap bust observations have weaker real house "
                "price behavior and higher negative-outcome frequency than non-bust "
                "observations. This is useful for guardrails and stress warnings, "
                "not as a standalone return edge."
            ),
            "limitations": [
                "The BIS panel is macro-financial and does not directly measure fund-level crowding or forced liquidation.",
                "Credit gaps are revised statistical constructs and may not be available point-in-time in the same form.",
                "Risk-diagnostic usefulness still needs connection to investable portfolio actions and false-positive costs.",
            ],
            "required_next_evidence": [
                "Convert credit, leverage, and liquidity indicators into guardrail triggers before using them in candidate rules.",
                "Add market-level liquidity, volatility, spread, positioning, and fund-flow data where available.",
                "Measure whether guardrail actions reduce drawdown and forced-selling risk without excessive opportunity cost.",
            ],
        },
    ]


def _aggregate(mechanism_tests: list[dict[str, Any]]) -> dict[str, Any]:
    status_counts: dict[str, int] = {}
    grade_counts: dict[str, int] = {}
    for test in mechanism_tests:
        status = str(test["test_status"])
        grade = str(test["post_test_mechanism_grade"])
        status_counts[status] = status_counts.get(status, 0) + 1
        grade_counts[grade] = grade_counts.get(grade, 0) + 1
    return {
        "mechanism_count": len(mechanism_tests),
        "test_status_counts": status_counts,
        "post_test_grade_counts": grade_counts,
        "capital_authority_present": any(
            test["capital_authority"] not in (False, "none")
            for test in mechanism_tests
        ),
        "candidate_admission_count": sum(
            test["capital_authority"] not in (False, "none")
            for test in mechanism_tests
        ),
        "research_prior_summary": {
            "strongest_base_mechanism_for_candidate_origination": "mech-global-equity-risk-premium",
            "promising_but_expression_penalized": "mech-quality-value-profitability",
            "most_guardrail_relevant": [
                "mech-duration-real-rate",
                "mech-liquidity-forced-selling-crowding",
            ],
            "needs_direct_data_before_upgrade": "mech-trend-following-managed-futures",
        },
    }


def build_artifact() -> dict[str, Any]:
    mechanism_tests = _build_mechanism_tests()
    return {
        "schema_version": v22_mechanism_tests.SCHEMA_VERSION,
        "artifact": v22_mechanism_tests.ARTIFACT,
        "as_of_date": AS_OF_DATE,
        "owner_profile_id": OWNER_PROFILE_ID,
        "status": v22_mechanism_tests.RESULT_STATUS,
        "authority": v22_mechanism_tests.AUTHORITY,
        "policy": v22_mechanism_tests.POLICY,
        "input_references": {
            "mechanism_scorecards_v1": _file_reference(SCORECARDS_PATH),
            "data_bed_manifest": _file_reference(DATA_BED_MANIFEST_PATH),
            "mechanism_atlas_manifest": _file_reference(ATLAS_MANIFEST_PATH),
            "d4_source_disposition": _file_reference(D4_SOURCE_DISPOSITION_PATH),
            "d4_deep_history_result": _file_reference(D4_RESULT_PATH),
            "wdi_receipt": _file_reference(WDI_RECEIPT_PATH),
            "imf_weo_receipt": _file_reference(IMF_WEO_RECEIPT_PATH),
            "bis_selected_receipt": _file_reference(BIS_RECEIPT_PATH),
            "d5_us_qv_pit_result": _file_reference(D5_QV_RESULT_PATH),
            "d5_qv_custom_us_shadow_result": _file_reference(
                D5_QV_CUSTOM_RESULT_PATH
            ),
        },
        "methodology": {
            "uses_current_vintage_public_or_existing_locked_results": True,
            "separates_mechanism_prior_from_candidate_admission": True,
            "does_not_use_results_as_forecast_skill_claim": True,
            "records_negative_and_mixed_evidence": True,
            "requires_pit_or_forward_evidence_before_capital_authority": True,
            "primary_question": (
                "Does a proposed economic mechanism deserve to remain in the "
                "candidate-origination pool, be penalized, or require more direct "
                "data before candidate design?"
            ),
        },
        "mechanism_tests": mechanism_tests,
        "aggregate_results": _aggregate(mechanism_tests),
        "next_actions": [
            "Build the first V22 candidate-origination slate from mechanisms, not owner picks.",
            "Tag each candidate with mechanism lineage, expression risk, required evidence, and no-capital status.",
            "Prioritize direct data acquisition for managed-futures trend and global QV replication.",
            "Convert liquidity and duration findings into guardrail candidates before applying them to allocation.",
        ],
    }


def write_markdown(artifact: dict[str, Any]) -> None:
    aggregate = artifact["aggregate_results"]
    lines = [
        "# V22 Layer 1 Mechanism Tests v1",
        "",
        f"**As of:** {artifact['as_of_date']}",
        f"**Owner profile:** {artifact['owner_profile_id']}",
        f"**Status:** {artifact['status']}",
        "",
        "## Authority",
        "",
        "This artifact can update mechanism research priors and feed candidate origination. It cannot admit candidates, authorize learning-pilot capital, select risk points, allocate, deploy, order, or trade.",
        "",
        "## Aggregate Results",
        "",
        f"- Mechanisms tested: {aggregate['mechanism_count']}",
        f"- Test status counts: `{json.dumps(aggregate['test_status_counts'], sort_keys=True)}`",
        f"- Post-test grade counts: `{json.dumps(aggregate['post_test_grade_counts'], sort_keys=True)}`",
        f"- Capital authority present: `{aggregate['capital_authority_present']}`",
        f"- Candidate admissions: `{aggregate['candidate_admission_count']}`",
        "",
        "## Mechanism Results",
        "",
        "| Mechanism | Status | Post-Test Grade | Interpretation |",
        "| --- | --- | --- | --- |",
    ]

    for test in artifact["mechanism_tests"]:
        lines.append(
            "| "
            + " | ".join(
                [
                    test["mechanism_id"],
                    test["test_status"],
                    test["post_test_mechanism_grade"],
                    test["interpretation"],
                ]
            )
            + " |"
        )

    lines.extend(
        [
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
    errors = v22_mechanism_tests.validate_mechanism_tests_artifact(OUTPUT_JSON)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(json.dumps(v22_mechanism_tests.summarize_mechanism_tests(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
