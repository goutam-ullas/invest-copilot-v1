"""Build the V22 cost/tax/withholding/spread overlay receipt."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_equity_architecture_cost_overlay as policy  # noqa: E402


GENERATED_AT = "2026-08-20T12:18:00+02:00"
DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-equity-architecture-cost-tax-withholding-spread-overlay-v1-2026-08-20.md"
OVERLAP_PATH = DOCS_ROOT / "v22-equity-architecture-exact-overlap-portfolio-utility-v2-2026-08-20.json"
CONTRACT_BINDING_PATH = DOCS_ROOT / "v22-equity-architecture-ibkr-contract-response-and-history-binding-v1-2026-08-20.json"
COST_CONFIG_PATH = REPO_ROOT / "services/api/config/fund_costs/pilot_project_owner_personal_fund.json"
TAX_STATUS_PATH = DOCS_ROOT / "stage2-dutch-tax-measurement-status-2026-08-06.json"
MARKET_LIQUIDITY_METHOD_PATH = DOCS_ROOT / "stage3-market-liquidity-method-proposal-2026-08-06.json"
MARKET_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/market-data"
BENCHMARK_LINEAGE_PATH = MARKET_ROOT / "v22-spyi-benchmark-refresh-v1-2026-08-20-lineage.json"

WEIGHTS = {
    "sxr8-ishares-core-sp-500-ucits": 0.60,
    "exus-xtrackers-msci-world-ex-usa-ucits": 0.25,
    "is3n-ishares-core-msci-em-imi-ucits": 0.10,
    "zprr-spdr-russell-2000-us-small-cap-ucits": 0.05,
}
BENCHMARK_ID = "global-equity-spdr-acwi-imi-acc"
SLEEVE_PROXY = "global_equity"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_reference(path: Path, role: str) -> dict[str, str]:
    return {
        "path": str(path.relative_to(REPO_ROOT)),
        "sha256": _sha256(path),
        "role": role,
    }


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _parse_date(value: str) -> date:
    value = str(value).strip()
    if len(value) == 8 and value.isdigit():
        return datetime.strptime(value, "%Y%m%d").date()
    return date.fromisoformat(value)


def _levels(rows: list[Mapping[str, Any]]) -> dict[date, float]:
    output: dict[date, float] = {}
    for row in rows:
        observed = _parse_date(str(row.get("date") or ""))
        close = float(row.get("close"))
        if observed in output or not math.isfinite(close) or close <= 0:
            raise ValueError("levels require unique dates and positive finite closes")
        output[observed] = close
    if not output:
        raise ValueError("empty level history")
    return dict(sorted(output.items()))


def _history_from_manifest(manifest: Mapping[str, Any], series_name: str) -> tuple[dict[str, Any], dict[date, float]]:
    series = manifest.get("series") or {}
    item = series.get(series_name) or {}
    csv_name = item.get("path")
    if not isinstance(csv_name, str) or Path(csv_name).name != csv_name:
        raise ValueError(f"{series_name} CSV path invalid")
    csv_path = MARKET_ROOT / csv_name
    if _sha256(csv_path) != item.get("sha256"):
        raise ValueError(f"{csv_name} hash mismatch")
    return dict(item), _levels(_read_csv(csv_path))


def _candidate_histories(binding: Mapping[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[date, float]]]:
    history_by_id: dict[str, dict[str, Any]] = {}
    levels_by_id: dict[str, dict[date, float]] = {}
    for history in binding["history_bindings"]:
        instrument_id = history["instrument_id"]
        if instrument_id not in WEIGHTS:
            continue
        history_by_id[instrument_id] = dict(history)
        series = history["series"]["ADJUSTED_LAST"]
        csv_path = MARKET_ROOT / series["private_csv"]
        if _sha256(csv_path) != series["sha256"]:
            raise ValueError(f"{instrument_id} adjusted history hash mismatch")
        levels_by_id[instrument_id] = _levels(_read_csv(csv_path))
    if set(history_by_id) != set(WEIGHTS):
        raise ValueError("candidate history set incomplete")
    return history_by_id, levels_by_id


def _candidate_returns_and_turnovers(
    levels_by_id: Mapping[str, Mapping[date, float]],
    common_dates: list[date],
    *,
    one_way_cost_rate: float = 0.0,
) -> tuple[list[float], list[float], list[float]]:
    weights = dict(WEIGHTS)
    returns: list[float] = []
    turnover_events: list[float] = []
    cost_events: list[float] = []
    for left, right in zip(common_dates, common_dates[1:]):
        cost_rate = 0.0
        if right.year != left.year:
            turnover = 0.5 * sum(abs(WEIGHTS[key] - weights[key]) for key in WEIGHTS)
            turnover_events.append(turnover)
            cost_rate = turnover * one_way_cost_rate
            cost_events.append(cost_rate)
            weights = dict(WEIGHTS)
        component_returns = {
            key: levels_by_id[key][right] / levels_by_id[key][left] - 1.0
            for key in WEIGHTS
        }
        gross_return = sum(weights[key] * component_returns[key] for key in WEIGHTS)
        returns.append((1.0 - cost_rate) * (1.0 + gross_return) - 1.0)
        ending = {
            key: weights[key] * (1.0 + component_returns[key])
            for key in WEIGHTS
        }
        denominator = sum(ending.values())
        weights = {key: value / denominator for key, value in ending.items()}
    return returns, turnover_events, cost_events


def _series_returns(levels: Mapping[date, float], common_dates: list[date]) -> list[float]:
    return [
        levels[right] / levels[left] - 1.0
        for left, right in zip(common_dates, common_dates[1:])
    ]


def _compound(returns: list[float]) -> float:
    return math.prod(1.0 + item for item in returns) - 1.0


def _cagr(returns: list[float], first: date, last: date) -> float:
    elapsed_years = (last - first).days / 365.25
    if elapsed_years <= 0:
        raise ValueError("elapsed years must be positive")
    return (1.0 + _compound(returns)) ** (1.0 / elapsed_years) - 1.0


def _volatility(returns: list[float]) -> float:
    if len(returns) < 2:
        raise ValueError("volatility requires at least two returns")
    return statistics.stdev(returns) * math.sqrt(252)


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        raise ValueError("percentile requires non-empty values")
    ordered = sorted(values)
    index = (len(ordered) - 1) * percentile
    lower = math.floor(index)
    upper = math.ceil(index)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] * (upper - index) + ordered[upper] * (index - lower)


def _round(value: float, digits: int = 10) -> float:
    if not math.isfinite(value):
        raise ValueError("public metric is non-finite")
    return round(float(value), digits)


def _round_bps(value: float) -> float:
    return _round(value, 4)


def _quote_levels_from_candidate(
    history_by_id: Mapping[str, Mapping[str, Any]],
    instrument_id: str,
    series_name: str,
) -> dict[date, float]:
    series = history_by_id[instrument_id]["series"][series_name]
    csv_path = MARKET_ROOT / series["private_csv"]
    if _sha256(csv_path) != series["sha256"]:
        raise ValueError(f"{instrument_id} {series_name} history hash mismatch")
    return _levels(_read_csv(csv_path))


def _spread_summary(
    instrument_id: str,
    weight: float,
    bid_levels: Mapping[date, float],
    ask_levels: Mapping[date, float],
    common_dates: list[date],
) -> dict[str, Any]:
    common_set = set(common_dates)
    paired_dates = sorted(common_set.intersection(bid_levels).intersection(ask_levels))
    half_spreads: list[float] = []
    invalid = len(common_dates) - len(paired_dates)
    for observed in paired_dates:
        bid = bid_levels[observed]
        ask = ask_levels[observed]
        mid = (ask + bid) / 2.0
        if not (
            math.isfinite(bid)
            and math.isfinite(ask)
            and bid > 0
            and ask > 0
            and ask > bid
            and math.isfinite(mid)
            and mid > 0
        ):
            invalid += 1
            continue
        half_spreads.append((ask - bid) / mid * 10000.0 / 2.0)
    return {
        "instrument_id": instrument_id,
        "weight_percent": _round(weight * 100),
        "paired_common_quote_bar_observations": len(paired_dates),
        "valid_positive_spread_observations": len(half_spreads),
        "invalid_or_crossed_quote_bar_observations": invalid,
        "median_half_spread_bps": _round_bps(_percentile(half_spreads, 0.50)),
        "p95_half_spread_bps": _round_bps(_percentile(half_spreads, 0.95)),
    }


def _global_equity_components(cost_config: Mapping[str, Any]) -> tuple[dict[str, float], dict[str, str], dict[str, str]]:
    components: dict[str, float] = {}
    statuses: dict[str, str] = {}
    rules: dict[str, str] = {}
    for component, spec in cost_config["components"].items():
        values = spec.get("values")
        if values is None:
            value = float(spec["default_value"])
        else:
            value = float(values[SLEEVE_PROXY])
        components[component] = value
        statuses[component] = spec["evidence_status_by_instrument"].get(SLEEVE_PROXY, spec["evidence_status"]) if "evidence_status_by_instrument" in spec else spec["evidence_status"]
        rules[component] = spec["application_rule"]
    return components, statuses, rules


def _scenario(
    *,
    quote_half_spread_bps: float,
    cost_components: Mapping[str, float],
    common_dates: list[date],
    levels_by_id: Mapping[str, Mapping[date, float]],
    benchmark_returns: list[float],
) -> dict[str, Any]:
    total_one_way_bps = (
        quote_half_spread_bps
        + cost_components["commissions_and_fees"]
        + cost_components["market_impact"]
    )
    costed_returns, turnovers, cost_events = _candidate_returns_and_turnovers(
        levels_by_id,
        common_dates,
        one_way_cost_rate=total_one_way_bps / 10000.0,
    )
    if len(costed_returns) != len(benchmark_returns):
        raise ValueError("candidate and benchmark return counts must match")
    active = [
        left - right
        for left, right in zip(costed_returns, benchmark_returns)
    ]
    total_drag_bps = sum(cost_events) * 10000.0
    elapsed_years = (common_dates[-1] - common_dates[0]).days / 365.25
    return {
        "quote_half_spread_bps": _round_bps(quote_half_spread_bps),
        "commission_bps": _round_bps(cost_components["commissions_and_fees"]),
        "market_impact_sensitivity_bps": _round_bps(cost_components["market_impact"]),
        "fx_conversion_bps": 0,
        "total_one_way_cost_bps": _round_bps(total_one_way_bps),
        "annual_rebalance_count": len(turnovers),
        "average_one_way_turnover_at_rebalance": _round(statistics.fmean(turnovers) if turnovers else 0.0),
        "total_candidate_rebalance_cost_drag_bps_over_window": _round_bps(total_drag_bps),
        "annualized_candidate_rebalance_cost_drag_bps": _round_bps(total_drag_bps / elapsed_years),
        "cost_adjusted_candidate_cagr": _round(_cagr(costed_returns, common_dates[0], common_dates[-1])),
        "cost_adjusted_annualized_active_return": _round(statistics.fmean(active) * 252),
    }


def build_artifact() -> dict[str, Any]:
    overlap = _load_json(OVERLAP_PATH)
    binding = _load_json(CONTRACT_BINDING_PATH)
    cost_config = _load_json(COST_CONFIG_PATH)
    tax_status = _load_json(TAX_STATUS_PATH)
    liquidity_method = _load_json(MARKET_LIQUIDITY_METHOD_PATH)
    benchmark_lineage = _load_json(BENCHMARK_LINEAGE_PATH)
    if liquidity_method.get("quote_spread_leg", {}).get("daily_pairing", {}).get("crossed_quote_repair_permitted") is not False:
        raise ValueError("quote-spread method must reject crossed quote bars")
    history_by_id, candidate_levels = _candidate_histories(binding)
    _, benchmark_levels = _history_from_manifest(benchmark_lineage, "ADJUSTED_LAST")
    common_dates = sorted(
        set(benchmark_levels).intersection(*(set(values) for values in candidate_levels.values()))
    )
    panel = overlap["panel"]
    if (
        common_dates[0].isoformat() != panel["first_common_date"]
        or common_dates[-1].isoformat() != panel["last_common_date"]
        or len(common_dates) != panel["common_level_observations"]
    ):
        raise ValueError("cost overlay common dates must match gross overlap receipt")
    gross_candidate_returns, turnovers, _ = _candidate_returns_and_turnovers(
        candidate_levels, common_dates
    )
    benchmark_returns = _series_returns(benchmark_levels, common_dates)
    if len(gross_candidate_returns) != len(benchmark_returns):
        raise ValueError("gross candidate and benchmark return counts must match")
    instrument_summaries: list[dict[str, Any]] = []
    for instrument_id, weight in WEIGHTS.items():
        instrument_summaries.append(
            _spread_summary(
                instrument_id,
                weight,
                _quote_levels_from_candidate(history_by_id, instrument_id, "BID"),
                _quote_levels_from_candidate(history_by_id, instrument_id, "ASK"),
                common_dates,
            )
        )
    _, benchmark_bid_levels = _history_from_manifest(benchmark_lineage, "BID")
    _, benchmark_ask_levels = _history_from_manifest(benchmark_lineage, "ASK")
    benchmark_summary = _spread_summary(
        BENCHMARK_ID,
        1.0,
        benchmark_bid_levels,
        benchmark_ask_levels,
        common_dates,
    )
    all_summaries = instrument_summaries + [benchmark_summary]
    weighted_median_half_spread_bps = sum(
        WEIGHTS[item["instrument_id"]] * item["median_half_spread_bps"]
        for item in instrument_summaries
    )
    weighted_p95_half_spread_bps = sum(
        WEIGHTS[item["instrument_id"]] * item["p95_half_spread_bps"]
        for item in instrument_summaries
    )
    cost_components, evidence_statuses, application_rules = _global_equity_components(cost_config)
    median_case = _scenario(
        quote_half_spread_bps=weighted_median_half_spread_bps,
        cost_components=cost_components,
        common_dates=common_dates,
        levels_by_id=candidate_levels,
        benchmark_returns=benchmark_returns,
    )
    p95_case = _scenario(
        quote_half_spread_bps=weighted_p95_half_spread_bps,
        cost_components=cost_components,
        common_dates=common_dates,
        levels_by_id=candidate_levels,
        benchmark_returns=benchmark_returns,
    )
    contracts = {
        contract["instrument_id"]: contract
        for contract in binding["contracts"]
        if contract["instrument_id"] in WEIGHTS
    }
    instrument_currencies = {
        instrument_id: contracts[instrument_id]["currency"]
        for instrument_id in WEIGHTS
    }
    instrument_currencies[BENCHMARK_ID] = benchmark_lineage["instrument"]["currency"]
    if not turnovers:
        raise ValueError("expected annual rebalance events in overlap window")
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": GENERATED_AT,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "candidate_id": "slate-v1-equity-architecture-exact-ucits",
        "registry_idea_id": "v22-equity-architecture-60-25-10-5",
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "gross_overlap_utility_v2": _file_reference(
                OVERLAP_PATH,
                "gross exact-overlap SPYI comparison before implementation frictions",
            ),
            "candidate_contract_history_binding_v1": _file_reference(
                CONTRACT_BINDING_PATH,
                "exact candidate contracts and private adjusted/BID/ASK history hashes",
            ),
            "benchmark_private_lineage": _file_reference(
                BENCHMARK_LINEAGE_PATH,
                "private SPYI benchmark adjusted/BID/ASK history lineage",
            ),
            "research_cost_model_config": _file_reference(
                COST_CONFIG_PATH,
                "owner-scoped research cost model and evidence statuses",
            ),
            "dutch_tax_measurement_status": _file_reference(
                TAX_STATUS_PATH,
                "owner-accepted provisional Dutch tax measurement boundary",
            ),
            "market_liquidity_methodology": _file_reference(
                MARKET_LIQUIDITY_METHOD_PATH,
                "daily BID/ASK bar spread methodology and non-executable quote-bar boundary",
            ),
        },
        "panel": {
            "first_common_date": common_dates[0].isoformat(),
            "last_common_date": common_dates[-1].isoformat(),
            "common_level_observations": len(common_dates),
            "common_return_intervals": len(common_dates) - 1,
            "benchmark_instrument_id": BENCHMARK_ID,
            "window_status": "SHORT_EXACT_OVERLAP_ONLY_NOT_LONG_HORIZON",
        },
        "cost_model_context": {
            "model_version": cost_config["model_version"],
            "asof_date": cost_config["asof_date"],
            "sleeve_proxy_used": SLEEVE_PROXY,
            "global_equity_components_bps": {
                key: _round_bps(value)
                for key, value in sorted(cost_components.items())
            },
            "evidence_status_by_component": dict(sorted(evidence_statuses.items())),
            "application_rule_by_component": dict(sorted(application_rules.items())),
        },
        "contract_currency_check": {
            "candidate_all_contracts_eur": all(
                instrument_currencies[instrument_id] == "EUR"
                for instrument_id in WEIGHTS
            ),
            "benchmark_contract_eur": instrument_currencies[BENCHMARK_ID] == "EUR",
            "fx_conversion_applied_bps": 0,
            "instrument_currencies": instrument_currencies,
        },
        "quote_bar_spread_diagnostics": {
            "method": "same_common_level_dates; close-to-close BID/ASK bar pairing; reject missing, nonpositive or ask<=bid pairs; no crossed-quote repair; derived summary statistics only",
            "candidate_weighted_median_half_spread_bps": _round_bps(weighted_median_half_spread_bps),
            "candidate_weighted_p95_half_spread_bps": _round_bps(weighted_p95_half_spread_bps),
            "benchmark_median_half_spread_bps": benchmark_summary["median_half_spread_bps"],
            "benchmark_p95_half_spread_bps": benchmark_summary["p95_half_spread_bps"],
            "instrument_summaries": all_summaries,
            "execution_gate_eligible": False,
        },
        "return_adjustment_scenarios": {
            "gross_reference": {
                "candidate_cagr": overlap["metrics"]["candidate_cagr"],
                "benchmark_cagr": overlap["metrics"]["benchmark_cagr"],
                "annualized_active_return": overlap["metrics"]["annualized_active_return"],
                "annualized_tracking_error": overlap["metrics"]["annualized_tracking_error"],
            },
            "ongoing_rebalance_median_quote_case": median_case,
            "ongoing_rebalance_p95_quote_case": p95_case,
            "establishment_one_way_sensitivity": {
                "candidate_one_way_cost_bps": _round_bps(median_case["total_one_way_cost_bps"]),
                "benchmark_one_way_cost_bps": _round_bps(
                    benchmark_summary["median_half_spread_bps"]
                    + cost_components["commissions_and_fees"]
                    + cost_components["market_impact"]
                ),
                "actual_current_holdings_required": True,
                "applied_to_admission_decision": False,
            },
        },
        "tax_and_withholding_treatment": {
            "fund_expense_ratio_applied_bps_per_year": 0,
            "fund_expense_ratio_rationale": "IBKR ADJUSTED_LAST history is treated as adjusted product-level price history; issuer TER is recorded but not deducted again.",
            "owner_withholding_tax_applied_bps": 0,
            "owner_withholding_tax_status": cost_config["components"]["withholding_tax"]["evidence_status"],
            "dutch_box3_tax_applied_to_returns_bps": 0,
            "dutch_box3_status": tax_status["accepted_measurement"]["provisional_after_tax_sensitivity"],
            "after_tax_candidate_ranking_authorized": tax_status["controls"]["after_tax_candidate_selection_authorized"],
            "specialist_confirmed": tax_status["controls"]["specialist_confirmed"],
        },
        "interpretation": {
            "result_label": "RESEARCH_SENSITIVITY_ONLY_NOT_ADMISSION",
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "after_tax_candidate_ranking_made": False,
            "primary_takeaways": [
                "Ongoing annual-rebalance friction is small in this short overlap window because realized one-way rebalance turnover is low.",
                "The one-time establishment cost is economically more visible than ongoing rebalance cost and requires actual current holdings before implementation planning.",
                "Taxes and withholding are not admitted into ranking; existing Dutch tax material permits only clearly labeled provisional sensitivity.",
                "Daily BID/ASK bars support spread diagnostics but still do not satisfy an execution-liquidity gate.",
            ],
            "remaining_blockers": [
                "Prospective executable quote, depth, fill and commission observations for exact listings.",
                "Dutch specialist confirmation before after-tax ranking or vehicle-specific tax admission.",
                "Owner-specific current holdings and intended trade path before establishment-cost measurement.",
                "Long-horizon equity architecture evidence remains blocked by the short exact EXUS history unless separately bridged.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "private_quote_hashes_verified_by_builder": True,
            "public_receipt_contains_raw_rows": False,
            "all_contract_currencies_checked": True,
            "tax_status_imported_from_owner_accepted_provisional_artifact": True,
            "fund_expense_ratio_double_count_prevented": True,
            "spread_bars_marked_non_executable": True,
            "no_after_tax_ranking_or_tax_advice": True,
            "no_candidate_admission_or_allocation": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Collect prospective executable quote snapshots and eventual small-fill observations for the exact EUR listings before any execution-liquidity gate can pass.",
            "Use this overlay to decide whether the gross short-window result is still worth deeper research, not to admit the candidate.",
            "Request Dutch specialist confirmation before any after-tax ranking, withholding treatment or vehicle-specific tax result is admitted.",
            "If implementation planning becomes authorized later, measure establishment cost from actual current holdings rather than a generic one-way turnover assumption.",
        ],
    }
    issues = policy.validate_cost_overlay(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def _bps(value: float) -> str:
    return f"{value:.2f} bps"


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    scenarios = payload["return_adjustment_scenarios"]
    spreads = payload["quote_bar_spread_diagnostics"]
    median_case = scenarios["ongoing_rebalance_median_quote_case"]
    p95_case = scenarios["ongoing_rebalance_p95_quote_case"]
    establishment = scenarios["establishment_one_way_sensitivity"]
    panel = payload["panel"]
    lines = [
        "# V22 Cost, Tax, Withholding and Spread Overlay",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        (
            "The gross exact-overlap result now has a research-only implementation-friction "
            "overlay. It keeps adjusted-price TER treatment, tax, withholding and execution "
            "frictions separate so none of them are silently double counted or over-admitted."
        ),
        "",
        f"- Window: {panel['first_common_date']} to {panel['last_common_date']} ({panel['common_return_intervals']} daily return intervals)",
        f"- Weighted candidate median half-spread diagnostic: {_bps(spreads['candidate_weighted_median_half_spread_bps'])}",
        f"- SPYI median half-spread diagnostic: {_bps(spreads['benchmark_median_half_spread_bps'])}",
        f"- Median-case ongoing rebalance drag: {_bps(median_case['annualized_candidate_rebalance_cost_drag_bps'])} annualized",
        f"- P95 quote-case ongoing rebalance drag: {_bps(p95_case['annualized_candidate_rebalance_cost_drag_bps'])} annualized",
        f"- Median-case cost-adjusted candidate CAGR: {_pct(median_case['cost_adjusted_candidate_cagr'])}",
        f"- Median-case cost-adjusted active return: {_pct(median_case['cost_adjusted_annualized_active_return'])}",
        f"- One-way establishment sensitivity, candidate: {_bps(establishment['candidate_one_way_cost_bps'])}",
        f"- One-way establishment sensitivity, SPYI: {_bps(establishment['benchmark_one_way_cost_bps'])}",
        "",
        "## Boundary",
        "",
        (
            "Fund expense ratios are recorded but not deducted again from adjusted histories. "
            "Withholding and Dutch tax are not applied to ranking. Daily BID/ASK bars remain "
            "non-executable diagnostics. No candidate admission, pilot, allocation, orders or "
            "trades are authorized."
        ),
        "",
        "## Next Actions",
        "",
    ]
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_cost_overlay(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
