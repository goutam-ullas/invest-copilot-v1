"""Read-only Stage 2A/3A empirical research foundation.

The output is intentionally account independent. Proxy and latest-revised data
can support model development, but cannot satisfy exact-index, point-in-time,
tax, owner-acceptance, or current-account gates.
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from sqlalchemy import bindparam, inspect, text

from .scenario_foundation import REFERENCE_PORTFOLIOS, SCENARIO_REGISTRY
from .fred_vintages import summarize_fred_vintages
from .ecb_history import summarize_ecb_histories


DEFAULT_RESEARCH_CONFIG = (
    Path(__file__).resolve().parents[2] / "config/fund_research/account_independent_v1.json"
)
SEVERITY_QUANTILES = {"reference": 0.0, "mild": 0.50, "moderate": 0.75, "severe": 0.90, "extreme": 0.975}
MIN_FACTOR_OBSERVATIONS = 120
MAX_POINT_IN_TIME_PUBLICATION_LAG_DAYS = 120


def estimate_generic_implementation_cost(
    *,
    notional: float,
    commission_rate: float,
    minimum_commission: float,
    spread_bps: float,
    impact_coefficient_bps: float,
    participation_rate: float,
    fx_bps: float = 0.0,
    financing_bps_annual: float = 0.0,
    holding_days: int = 0,
) -> dict[str, float]:
    """Transparent generic cost equation; caller supplies instrument inputs."""
    values = (
        notional, commission_rate, minimum_commission, spread_bps,
        impact_coefficient_bps, participation_rate, fx_bps, financing_bps_annual,
    )
    if any(not math.isfinite(float(value)) or float(value) < 0 for value in values):
        raise ValueError("generic cost inputs must be finite and nonnegative")
    if notional <= 0 or participation_rate > 1 or holding_days < 0:
        raise ValueError("invalid notional, participation rate, or holding period")
    commission = max(minimum_commission, notional * commission_rate)
    spread = notional * spread_bps / 10_000.0
    market_impact = notional * impact_coefficient_bps / 10_000.0 * math.sqrt(participation_rate)
    fx_conversion = notional * fx_bps / 10_000.0
    financing = notional * financing_bps_annual / 10_000.0 * holding_days / 365.0
    components = {
        "commission": commission,
        "spread": spread,
        "market_impact": market_impact,
        "fx_conversion": fx_conversion,
        "financing": financing,
    }
    return {**components, "total": sum(components.values()), "total_bps": sum(components.values()) / notional * 10_000.0}


def load_research_config(path: str | Path = DEFAULT_RESEARCH_CONFIG) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("schema_version") != "1.0" or payload.get("policy_currency") != "EUR":
        raise ValueError("invalid account-independent research config")
    return payload


def _sha(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _quantile(values: Sequence[float], q: float) -> float | None:
    finite = sorted(float(value) for value in values if math.isfinite(float(value)))
    if not finite:
        return None
    position = (len(finite) - 1) * q
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return finite[lower]
    weight = position - lower
    return finite[lower] * (1.0 - weight) + finite[upper] * weight


def _month_key(value: Any) -> str:
    return str(value)[:7]


def _contemporaneously_available(row: Mapping[str, Any]) -> bool:
    try:
        observed = datetime.fromisoformat(str(row["observed_at"])[:10]).date()
        available = datetime.fromisoformat(
            str(row["available_at"]).replace("Z", "+00:00")
        ).date()
    except (KeyError, TypeError, ValueError):
        return False
    lag = (available - observed).days
    return 0 <= lag <= MAX_POINT_IN_TIME_PUBLICATION_LAG_DAYS


def _monthly_levels(rows: Sequence[Mapping[str, Any]], date_field: str, value_field: str) -> list[tuple[str, float]]:
    monthly: dict[str, tuple[str, float]] = {}
    for row in rows:
        try:
            raw_date = str(row[date_field])
            value = float(row[value_field])
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(value):
            continue
        month = _month_key(raw_date)
        if month not in monthly or raw_date > monthly[month][0]:
            monthly[month] = (raw_date, value)
    return [(month, monthly[month][1]) for month in sorted(monthly)]


def _changes(levels: Sequence[tuple[str, float]], *, scale: float = 1.0, returns: bool = False) -> list[float]:
    out: list[float] = []
    for (_, previous), (_, current) in zip(levels, levels[1:]):
        if returns:
            if previous <= 0:
                continue
            value = current / previous - 1.0
        else:
            value = (current - previous) * scale
        if math.isfinite(value):
            out.append(value)
    return out


def _dated_returns(levels: Sequence[tuple[str, float]]) -> dict[str, float]:
    return dict(zip((month for month, _ in levels[1:]), _changes(levels, returns=True)))


def _translate_usd_returns_to_eur(
    returns: Mapping[str, float], eurusd_returns: Mapping[str, float]
) -> dict[str, float]:
    return {
        month: (1.0 + value) / (1.0 + eurusd_returns[month]) - 1.0
        for month, value in returns.items()
        if month in eurusd_returns and eurusd_returns[month] > -1.0
    }


def _yoy_changes(levels: Sequence[tuple[str, float]]) -> list[float]:
    by_month = dict(levels)
    yoy: list[tuple[str, float]] = []
    for month, value in levels:
        year, month_number = map(int, month.split("-"))
        prior = by_month.get(f"{year - 1:04d}-{month_number:02d}")
        if prior and prior > 0:
            yoy.append((month, (value / prior - 1.0) * 100.0))
    return _changes(yoy)


def _query_rows(conn, sql: str, params: Mapping[str, Any], expanding: str | None = None) -> list[dict[str, Any]]:
    statement = text(sql)
    if expanding:
        statement = statement.bindparams(bindparam(expanding, expanding=True))
    return [dict(row) for row in conn.execute(statement, dict(params)).mappings().all()]


def _load_series(
    conn, config: Mapping[str, Any], as_of_date: date
) -> tuple[dict[str, list[float]], dict[str, Any], dict[str, dict[str, float]], dict[str, Any]]:
    factors = config["factor_series"]
    market_symbols = sorted({
        str(value)
        for spec in factors.values()
        for key, value in spec.items()
        if key in {"symbol", "secondary_symbol"} and value
    } | {str(value) for value in config["reference_sleeve_proxies"].values() if value})
    macro_ids = sorted({
        str(value)
        for spec in factors.values()
        for key, value in spec.items()
        if key in {"series_id", "secondary_series_id"} and value
    })
    market_rows = _query_rows(
        conn,
        """SELECT UPPER(symbol) AS series_id, ts AS observed_at, close_tr AS value
           FROM market_price_daily WHERE region='us' AND UPPER(symbol) IN :ids
             AND close_tr IS NOT NULL AND ts<=:as_of ORDER BY UPPER(symbol), ts""",
        {"ids": market_symbols, "as_of": as_of_date.isoformat()},
        "ids",
    ) if market_symbols and inspect(conn).has_table("market_price_daily") else []
    macro_rows = _query_rows(
        conn,
        """SELECT series_id, date AS observed_at, value FROM macro_fred_series
           WHERE series_id IN :ids AND date<=:as_of ORDER BY series_id, date""",
        {"ids": macro_ids, "as_of": as_of_date.isoformat()},
        "ids",
    ) if macro_ids and inspect(conn).has_table("macro_fred_series") else []
    vintage_rows = _query_rows(
        conn,
        """SELECT series_id, observation_date AS observed_at, available_at, value
           FROM fund_macro_source_vintages
           WHERE research_profile_id=:profile_id
             AND series_id IN :ids AND observation_date<=:as_of
             AND available_at<=:as_of_timestamp
           ORDER BY series_id, observation_date, available_at""",
        {
            "profile_id": config["research_profile_id"],
            "ids": macro_ids,
            "as_of": as_of_date.isoformat(),
            "as_of_timestamp": f"{as_of_date.isoformat()}T23:59:59+00:00",
        },
        "ids",
    ) if macro_ids and inspect(conn).has_table("fund_macro_source_vintages") else []
    market_grouped: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    macro_grouped: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    vintage_grouped: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in market_rows:
        market_grouped[str(row["series_id"])].append(row)
    for row in macro_rows:
        macro_grouped[str(row["series_id"])].append(row)
    seen_initial: set[tuple[str, str]] = set()
    for row in vintage_rows:
        if not _contemporaneously_available(row):
            continue
        key = (str(row["series_id"]), str(row["observed_at"]))
        if key in seen_initial:
            continue
        seen_initial.add(key)
        vintage_grouped[key[0]].append(row)

    eurusd_id = str(config["currency_translation"]["series_id"])
    eurusd_rows = vintage_grouped.get(eurusd_id) or macro_grouped.get(eurusd_id, [])
    eurusd_returns = _dated_returns(_monthly_levels(eurusd_rows, "observed_at", "value"))

    samples: dict[str, list[float]] = {}
    lineage: dict[str, Any] = {}
    for factor, spec in factors.items():
        kind = spec["kind"]
        values: list[float] = []
        source_rows: list[dict[str, Any]] = []
        point_in_time_vintages = False
        if kind in {"market_return", "market_relative_return"}:
            primary = _monthly_levels(market_grouped.get(str(spec.get("symbol")), []), "observed_at", "value")
            primary_returns = _dated_returns(primary)
            if spec.get("market_currency") == "USD":
                primary_returns = _translate_usd_returns_to_eur(primary_returns, eurusd_returns)
                source_rows.extend(eurusd_rows)
            source_rows.extend(market_grouped.get(str(spec.get("symbol")), []))
            if kind == "market_relative_return":
                secondary = _monthly_levels(market_grouped.get(str(spec.get("secondary_symbol")), []), "observed_at", "value")
                secondary_returns = _dated_returns(secondary)
                if spec.get("market_currency") == "USD":
                    secondary_returns = _translate_usd_returns_to_eur(secondary_returns, eurusd_returns)
                values = [primary_returns[month] - secondary_returns[month] for month in sorted(set(primary_returns) & set(secondary_returns))]
                source_rows.extend(market_grouped.get(str(spec.get("secondary_symbol")), []))
            else:
                values = list(primary_returns.values())
        elif kind in {"macro_change", "macro_return", "macro_yoy_change", "macro_difference_change"}:
            primary_id = str(spec.get("series_id"))
            primary_rows = vintage_grouped.get(primary_id) or macro_grouped.get(primary_id, [])
            point_in_time_vintages = bool(vintage_grouped.get(primary_id))
            primary = _monthly_levels(primary_rows, "observed_at", "value")
            source_rows.extend(primary_rows)
            if kind == "macro_return":
                values = _changes(primary, returns=True)
            elif kind == "macro_yoy_change":
                values = _yoy_changes(primary)
            elif kind == "macro_difference_change":
                secondary_id = str(spec.get("secondary_series_id"))
                secondary_rows = vintage_grouped.get(secondary_id) or macro_grouped.get(secondary_id, [])
                point_in_time_vintages = (
                    point_in_time_vintages and bool(vintage_grouped.get(secondary_id))
                )
                secondary = dict(_monthly_levels(secondary_rows, "observed_at", "value"))
                difference = [(month, value - secondary[month]) for month, value in primary if month in secondary]
                values = _changes(difference, scale=float(spec.get("scale", 1.0)))
                source_rows.extend(secondary_rows)
            else:
                values = _changes(primary, scale=float(spec.get("scale", 1.0)))
        samples[factor] = values
        observed_dates = sorted(str(row["observed_at"]) for row in source_rows)
        lineage[factor] = {
            "kind": kind,
            "unit": spec["unit"],
            "proxy": bool(spec.get("proxy")),
            "sample_count": len(values),
            "first_observation": observed_dates[0] if observed_dates else None,
            "last_observation": observed_dates[-1] if observed_dates else None,
            "source_content_hash": _sha(source_rows) if source_rows else None,
            "point_in_time_vintages": point_in_time_vintages,
            "first_available_at": min(
                (str(row["available_at"]) for row in source_rows if row.get("available_at")),
                default=None,
            ),
            "last_available_at": max(
                (str(row["available_at"]) for row in source_rows if row.get("available_at")),
                default=None,
            ),
            "policy_currency": config["policy_currency"],
            "currency_translation": config["currency_translation"] if spec.get("market_currency") == "USD" else None,
        }
    reference_monthly: dict[str, dict[str, float]] = {}
    for sleeve, symbol in config["reference_sleeve_proxies"].items():
        if not symbol:
            reference_monthly[sleeve] = {}
            continue
        levels = _monthly_levels(market_grouped.get(str(symbol), []), "observed_at", "value")
        usd_returns = _dated_returns(levels)
        reference_monthly[sleeve] = _translate_usd_returns_to_eur(usd_returns, eurusd_returns)
    vintage_coverage = (
        summarize_fred_vintages(conn, research_profile_id=config["research_profile_id"])
        if inspect(conn).has_table("fund_macro_source_vintages")
        else {"series_count": 0, "vintage_rows": 0, "series": {}}
    )
    ecb_coverage = (
        summarize_ecb_histories(conn, research_profile_id=config["research_profile_id"])
        if inspect(conn).has_table("fund_macro_source_vintages")
        else {"series_count": 0, "vintage_rows": 0, "series": {}}
    )
    return samples, lineage, reference_monthly, {
        "fred_alfred": vintage_coverage,
        "ecb_data_portal": ecb_coverage,
        "point_in_time_max_publication_lag_days": MAX_POINT_IN_TIME_PUBLICATION_LAG_DAYS,
    }


def _factor_calibration(samples: Mapping[str, Sequence[float]], lineage: Mapping[str, Any]) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for factor, values in samples.items():
        absolute = [abs(float(value)) for value in values if math.isfinite(float(value))]
        quantiles = {name: _quantile(absolute, q) for name, q in {
            "p50": 0.50, "p75": 0.75, "p90": 0.90, "p975": 0.975,
        }.items()}
        sufficient = len(absolute) >= MIN_FACTOR_OBSERVATIONS
        output[factor] = {
            **lineage[factor],
            "absolute_change_quantiles": quantiles,
            "quantile_role": "one_month_marginal_diagnostic_not_scenario_calibration",
            "sufficient_observations": sufficient,
            "empirically_calibratable": sufficient and lineage[factor]["kind"] != "unavailable",
        }
    return output


def _scenario_candidates(
    calibration: Mapping[str, Any], samples: Mapping[str, Sequence[float]],
    *, point_in_time_macro_complete: bool,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    negative = {"down", "tighter", "better"}
    for scenario in SCENARIO_REGISTRY:
        shocks: dict[str, Any] = {}
        blockers: list[str] = []
        for factor, shock in scenario.shocks.items():
            factor_data = calibration[factor]
            q = SEVERITY_QUANTILES[shock.severity]
            absolute = [abs(float(value)) for value in samples[factor] if math.isfinite(float(value))]
            magnitude = 0.0 if q == 0 else _quantile(absolute, q)
            if shock.severity != "reference" and not factor_data["empirically_calibratable"]:
                blockers.append(f"factor_not_empirically_calibratable:{factor}")
            sign = -1.0 if shock.direction in negative else 1.0
            if shock.direction in {"mixed", "unchanged"}:
                sign = 0.0
            coherent_horizon_calibration_available = shock.severity == "reference"
            if not coherent_horizon_calibration_available:
                blockers.append("horizon_matched_joint_calibration_required")
            point = (
                sign * magnitude
                if coherent_horizon_calibration_available and magnitude is not None
                else None
            )
            shocks[factor] = {
                "direction": shock.direction,
                "severity": shock.severity,
                "unit": shock.unit,
                "point": point,
                "lower": (
                    None if point is None else
                    -_quantile(absolute, min(q + 0.025, 0.99)) if sign < 0 else
                    -magnitude if shock.direction == "mixed" else
                    0.0 if shock.direction == "unchanged" else
                    _quantile(absolute, max(q - 0.05, 0.0))
                ),
                "upper": (
                    None if point is None else
                    -_quantile(absolute, max(q - 0.05, 0.0)) if sign < 0 else
                    magnitude if shock.direction == "mixed" else
                    0.0 if shock.direction == "unchanged" else
                    _quantile(absolute, min(q + 0.025, 0.99))
                ),
                "source_content_hash": factor_data["source_content_hash"],
                "method": (
                    "reference_zero_no_shock"
                    if shock.severity == "reference"
                    else "withheld_pending_horizon_matched_joint_calibration"
                ),
                "diagnostic_marginal_quantile": magnitude,
            }
        candidates.append({
            "scenario_id": scenario.scenario_id,
            "shocks": shocks,
            "factor_coverage_complete": not blockers,
            "complete": False,
            "calibration_accepted": False,
            "blockers": sorted(set(blockers)),
            "acceptance_blockers": [
                *([] if point_in_time_macro_complete else ["macro_vintage_coverage_incomplete"]),
                "empirical_calibration_not_independently_signed",
            ],
        })
    return candidates


def _drawdown(returns: Sequence[float]) -> float | None:
    if not returns:
        return None
    wealth = peak = 1.0
    worst = 0.0
    for value in returns:
        wealth *= 1.0 + value
        peak = max(peak, wealth)
        worst = min(worst, wealth / peak - 1.0)
    return worst


def _risk_metrics(returns: Sequence[float]) -> dict[str, Any]:
    clean = [float(value) for value in returns if math.isfinite(float(value))]
    if len(clean) < 2:
        return {"observations": len(clean), "annualized_volatility": None, "historical_es_97_5": None, "max_drawdown": None}
    losses = sorted((-value for value in clean), reverse=True)
    tail_count = max(1, math.ceil(len(losses) * 0.025))
    return {
        "observations": len(clean),
        "annualized_volatility": statistics.stdev(clean) * math.sqrt(12.0),
        "historical_es_97_5": statistics.mean(losses[:tail_count]),
        "max_drawdown": _drawdown(clean),
    }


def _reference_risk(
    reference_monthly: Mapping[str, Mapping[str, float]], config: Mapping[str, Any]
) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for portfolio_id, weights in REFERENCE_PORTFOLIOS.items():
        blockers: list[str] = ["reference_inputs_are_proxies_not_exact_policy_series"]
        sleeve_returns: dict[str, Mapping[str, float]] = {}
        for sleeve in weights:
            history = reference_monthly.get(sleeve, {})
            if history:
                sleeve_returns[sleeve] = history
            else:
                blockers.append(f"reference_sleeve_return_history_unavailable:{sleeve}")
        modeled_weight = sum(weights[sleeve] for sleeve in sleeve_returns)
        if modeled_weight < 1.0 - 1e-12:
            blockers.append("partial_metrics_assume_zero_return_for_unmodeled_weight")
        common_months = sorted(set.intersection(*(set(values) for values in sleeve_returns.values()))) if sleeve_returns else []
        returns = [
            sum(weights[sleeve] * sleeve_returns[sleeve][month] for sleeve in sleeve_returns)
            for month in common_months
        ]
        output[portfolio_id] = {
            **_risk_metrics(returns),
            "history_complete": len(common_months) >= MIN_FACTOR_OBSERVATIONS,
            "complete": False,
            "blockers": blockers,
            "modeled_weight": modeled_weight,
            "unmodeled_weight": 1.0 - modeled_weight,
            "first_common_month": common_months[0] if common_months else None,
            "last_common_month": common_months[-1] if common_months else None,
            "policy_currency": config["policy_currency"],
            "proxy_research_only": True,
        }
    return output


def build_account_independent_foundation(conn, config: Mapping[str, Any], *, as_of_date: date) -> dict[str, Any]:
    samples, lineage, reference_monthly, vintage_coverage = _load_series(conn, config, as_of_date)
    calibration = _factor_calibration(samples, lineage)
    macro_kinds = {"macro_change", "macro_return", "macro_yoy_change", "macro_difference_change"}
    point_in_time_macro_complete = all(
        factor["point_in_time_vintages"] and factor["sufficient_observations"]
        for factor in calibration.values()
        if factor["kind"] in macro_kinds
    )
    scenarios = _scenario_candidates(
        calibration, samples, point_in_time_macro_complete=point_in_time_macro_complete
    )
    source_registry = config["source_registry"]
    stage2_blockers = [
        "exact_instrument_private_candidates_not_reconciled_or_canonically_published",
        "netherlands_hicp_authenticated_preview_not_canonically_published",
        "generic_cost_priors_not_broker_or_owner_accepted",
        "composite_policy_benchmark_requires_stage4_policy_weights",
    ]
    stage3_blockers = sorted({
        blocker for scenario in scenarios for blocker in scenario["blockers"]
    } | ({
        "macro_vintage_coverage_incomplete",
    } if not point_in_time_macro_complete else set()) | {
        "empirical_calibration_not_independently_signed",
        "reference_risk_uses_investable_proxies_not_exact_policy_indexes",
    })
    report = {
        "report_type": "fund_account_independent_stage2a_stage3a",
        "as_of_date": as_of_date.isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "policy_currency": config["policy_currency"],
        "stage2a": {
            "source_registry": source_registry,
            "source_registry_hash": _sha(source_registry),
            "generic_cost_priors": config["generic_cost_priors"],
            "factor_data_coverage": lineage,
            "macro_vintage_coverage": vintage_coverage,
            "implementation_complete": True,
            "acceptance_complete": False,
            "blockers": stage2_blockers,
        },
        "stage3a": {
            "factor_calibration": calibration,
            "factor_data_reassessment": config.get("factor_data_reassessment", {}),
            "point_in_time_macro_complete": point_in_time_macro_complete,
            "scenario_candidates": scenarios,
            "reference_risk": _reference_risk(reference_monthly, config),
            "implementation_complete": True,
            "acceptance_complete": False,
            "blockers": stage3_blockers,
        },
        "controls": {
            "read_only": True,
            "account_data_used": False,
            "current_account_results_created": False,
            "candidate_selection_authorized": False,
            "capital_deployment_authorized": False,
            "trade_execution_authorized": False,
        },
    }
    report["content_hash"] = _sha({key: value for key, value in report.items() if key not in {"generated_at", "content_hash"}})
    return report
