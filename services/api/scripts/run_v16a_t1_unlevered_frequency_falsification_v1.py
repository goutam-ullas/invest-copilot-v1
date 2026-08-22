#!/usr/bin/env python3
"""One-shot V16A T1 unlevered frequency falsification."""

from __future__ import annotations

import bisect
import hashlib
import json
import math
import random
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import mean

from app.fund_policy import v16a_daily_tactical_overlay as kernel


ROOT = Path(__file__).resolve().parents[3]
PREREG = ROOT / "docs/fund/v16a-t1-unlevered-frequency-falsification-prereg-v1-2026-08-22.md"
T0 = ROOT / "docs/fund/v16a-t0-product-and-data-feasibility-v1-2026-08-22.md"
OUT = ROOT / "docs/fund/v16a-t1-unlevered-frequency-falsification-result-v1-2026-08-22.json"
PRIVATE = ROOT / "services/api/private/fund_source_packages/v16a-t1-unlevered-v1-2026-08-22.json"
STRESS_WINDOWS = {
    "GFC": (date(2008, 6, 1), date(2009, 6, 30)),
    "EURO_SOVEREIGN": (date(2010, 4, 1), date(2012, 7, 31)),
    "COVID": (date(2020, 2, 1), date(2020, 6, 30)),
    "INFLATION_2022": (date(2022, 1, 1), date(2022, 12, 31)),
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _env() -> dict[str, str]:
    from dotenv import dotenv_values

    values = dotenv_values(ROOT / "services/.env")
    return {str(key): str(value) for key, value in values.items() if value is not None}


def _json_url(url: str) -> tuple[object, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "dawo-research/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        raw = response.read()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def _fmp_vt(key: str) -> tuple[list[tuple[date, float]], dict[str, str]]:
    query = urllib.parse.urlencode({
        "symbol": "VT", "from": "2008-01-01", "apikey": key,
    })
    url = "https://financialmodelingprep.com/stable/historical-price-eod/dividend-adjusted?" + query
    payload, raw_sha = _json_url(url)
    rows = payload.get("historical", []) if isinstance(payload, dict) else payload
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("FMP VT dividend-adjusted response is empty")
    output = []
    field = None
    for row in rows:
        if not isinstance(row, dict) or "date" not in row:
            continue
        for candidate in ("adjClose", "adjustedClose", "close"):
            if row.get(candidate) is not None:
                field = field or candidate
                value = row[candidate]
                break
        else:
            continue
        output.append((date.fromisoformat(str(row["date"])[:10]), float(value)))
    return sorted(dict(output).items()), {
        "provider": "FMP_STARTER_OWNER_RESEARCH",
        "endpoint_semantics": "dividend-adjusted EOD",
        "selected_field": str(field),
        "raw_response_sha256": raw_sha,
    }


def _fred(series_id: str, key: str) -> tuple[list[tuple[date, float]], str]:
    query = urllib.parse.urlencode({
        "series_id": series_id,
        "api_key": key,
        "file_type": "json",
        "observation_start": "1999-01-01",
    })
    payload, raw_sha = _json_url("https://api.stlouisfed.org/fred/series/observations?" + query)
    observations = payload.get("observations", []) if isinstance(payload, dict) else []
    rows = []
    for row in observations:
        try:
            rows.append((date.fromisoformat(str(row["date"])), float(row["value"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not rows:
        raise RuntimeError(f"FRED {series_id} response is empty")
    return rows, raw_sha


def _neon_ief(url: str) -> tuple[list[tuple[date, float]], dict[str, object]]:
    from sqlalchemy import create_engine, text

    engine = create_engine(url, pool_pre_ping=True)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            rows = connection.execute(text("""
                SELECT CAST(ts AS date) AS day, min(close_tr) AS lo, max(close_tr) AS hi,
                       string_agg(DISTINCT source, ',' ORDER BY source) AS sources
                FROM market_price_daily
                WHERE upper(symbol)='IEF' AND close_tr IS NOT NULL
                GROUP BY CAST(ts AS date) ORDER BY day
            """)).mappings().all()
        finally:
            transaction.rollback()
    output, sources = [], set()
    for row in rows:
        if not math.isclose(float(row["lo"]), float(row["hi"]), rel_tol=0, abs_tol=1e-10):
            raise RuntimeError(f"IEF same-day total-return levels differ on {row['day']}")
        output.append((row["day"], float(row["lo"])))
        sources.update(str(row["sources"] or "").split(","))
    if not output:
        raise RuntimeError("Neon IEF total-return history is empty")
    return output, {
        "provider": "OWNER_CONTROLLED_NEON",
        "table": "market_price_daily.close_tr",
        "transaction": "READ_ONLY_ROLLED_BACK",
        "sources": sorted(item for item in sources if item),
    }


def _lookup(rows: list[tuple[date, float]], target: date, max_age: int = 10) -> float:
    dates = [item[0] for item in rows]
    index = bisect.bisect_right(dates, target) - 1
    if index < 0 or (target - dates[index]).days > max_age:
        raise RuntimeError(f"no timely observation for {target}")
    return rows[index][1]


def _eur_panel(
    levels_usd: list[tuple[date, float]],
    fx: list[tuple[date, float]],
    ecb_rate: list[tuple[date, float]],
) -> tuple[list[date], list[float], list[float]]:
    dates = [item[0] for item in levels_usd]
    prices = [value / _lookup(fx, day) for day, value in levels_usd]
    cash = [0.0]
    for previous, current in zip(dates, dates[1:]):
        annual_rate = _lookup(ecb_rate, previous) / 100
        cash.append(annual_rate * (current - previous).days / 360)
    kernel.validate_panel(dates, prices, cash)
    return dates, prices, cash


def _sanity(dates: list[date], prices: list[float], cash: list[float]) -> dict[str, object]:
    returns = [prices[index] / prices[index - 1] - 1 for index in range(1, len(prices))]
    rows = [{"date": day.isoformat(), "eur_total_return_level": value}
            for day, value in zip(dates, prices, strict=True)]
    return {
        "row_count": len(rows),
        "first_date": dates[0].isoformat(),
        "last_date": dates[-1].isoformat(),
        "first_ten": rows[:10],
        "last_ten": rows[-10:],
        "daily_return_minimum": min(returns),
        "daily_return_maximum": max(returns),
        "daily_return_sign_counts": {
            "negative": sum(value < 0 for value in returns),
            "zero": sum(value == 0 for value in returns),
            "positive": sum(value > 0 for value in returns),
        },
        "duplicate_dates": len(dates) - len(set(dates)),
        "missing_values": sum(not math.isfinite(value) for value in prices + cash),
        "units_interpretation": "EUR total-return level; daily decimal returns",
        "reviewer_countersignature": "PENDING_FINAL_IMPLEMENTATION_REVIEW",
    }


def _annual_differences(
    dates: list[date], strategy: list[float], control: list[float]
) -> list[float]:
    grouped: dict[int, list[float]] = defaultdict(list)
    for day, candidate, baseline in zip(dates[kernel.WARMUP:], strategy, control, strict=True):
        grouped[day.year].append(math.log1p(candidate) - math.log1p(baseline))
    return [sum(values) for _, values in sorted(grouped.items()) if len(values) >= 200]


def _sign_flip_pvalue(values: list[float], seed: int) -> float:
    observed = mean(values)
    if observed <= 0 or len(values) < 8:
        return 1.0
    rng = random.Random(seed)
    trials = 50_000
    exceed = 1
    for _ in range(trials):
        draw = mean(value if rng.random() < 0.5 else -value for value in values)
        exceed += draw >= observed
    return exceed / (trials + 1)


def _holm(pvalues: dict[str, float]) -> dict[str, float]:
    ordered = sorted(pvalues, key=pvalues.get)
    adjusted, running = {}, 0.0
    total = len(ordered)
    for index, key in enumerate(ordered):
        running = max(running, min(1.0, (total - index) * pvalues[key]))
        adjusted[key] = running
    return adjusted


def _candidate_result(
    candidate: str, dates: list[date], prices: list[float], cash: list[float]
) -> dict[str, object]:
    primary, doubled, inference_inputs = {}, {}, {}
    stress_families = [name for name, (start, end) in STRESS_WINDOWS.items()
                       if sum(start <= day <= end for day in dates[kernel.WARMUP:]) >= 20]
    for frequency in kernel.FREQUENCIES:
        primary[frequency] = kernel.evaluate_frequency(dates, prices, cash, frequency, 10)
        doubled[frequency] = kernel.evaluate_frequency(dates, prices, cash, frequency, 20)
        paths = kernel.frequency_paths(dates, prices, cash, frequency, 10)
        strategy = paths["strategy_returns"][kernel.WARMUP:]
        asset = paths["asset_returns"][kernel.WARMUP:]
        target_vol = primary[frequency]["strategy"]["annualized_volatility"]
        control, _ = kernel.matched_volatility_control(asset, cash[kernel.WARMUP:], target_vol)
        annual = _annual_differences(dates, strategy, control)
        inference_inputs[frequency] = {
            "complete_annual_blocks": len(annual),
            "raw_p_value": _sign_flip_pvalue(annual, kernel.RANDOM_SEED + len(candidate) + len(frequency)),
        }
    return {
        "candidate": candidate,
        "stress_families": stress_families,
        "primary_10bp": primary,
        "doubled_20bp": doubled,
        "inference_inputs": inference_inputs,
    }


def _apply_gate(results: list[dict[str, object]]) -> None:
    raw = {f"{row['candidate']}::{frequency}": values["raw_p_value"]
           for row in results
           for frequency, values in row["inference_inputs"].items()}
    adjusted = _holm(raw)
    for row in results:
        passes = []
        for frequency in kernel.FREQUENCIES:
            key = f"{row['candidate']}::{frequency}"
            primary = row["primary_10bp"][frequency]
            doubled = row["doubled_20bp"][frequency]
            strategy, static = primary["strategy"], primary["matched_volatility_static"]
            buy, random_null = primary["buy_and_hold"], primary["matched_random"]
            drawdown_improvement = 1 - abs(strategy["maximum_drawdown"]) / abs(buy["maximum_drawdown"])
            es_improvement = 1 - abs(strategy["expected_shortfall_5pct"]) / abs(buy["expected_shortfall_5pct"])
            components = {
                "positive_excess_cagr_vs_matched_static": strategy["cagr"] > static["cagr"],
                "sharpe_improvement_and_random_null": strategy["sharpe"] - buy["sharpe"] >= 0.10 and strategy["sharpe"] > random_null["sharpe"],
                "tail_improvement": (drawdown_improvement >= 0.10 or es_improvement >= 0.10) and drawdown_improvement >= -0.05 and es_improvement >= -0.05,
                "doubled_cost_positive_excess": doubled["strategy"]["cagr"] > doubled["matched_volatility_static"]["cagr"],
                "two_stress_families": len(row["stress_families"]) >= 2,
                "holm_adjusted_p_at_most_005": adjusted[key] <= 0.05,
            }
            # Chronological halves are recomputed from exact paths.
            paths = kernel.frequency_paths(
                PANELS[row["candidate"]][0], PANELS[row["candidate"]][1], PANELS[row["candidate"]][2], frequency, 10
            )
            start = kernel.WARMUP
            midpoint = start + (len(paths["strategy_returns"]) - start) // 2
            halves_ok = True
            for lo, hi in ((start, midpoint), (midpoint, len(paths["strategy_returns"]))):
                strategy_half = kernel.metrics(paths["strategy_returns"][lo:hi], PANELS[row["candidate"]][2][lo:hi])
                buy_half = kernel.metrics(paths["asset_returns"][lo:hi], PANELS[row["candidate"]][2][lo:hi])
                halves_ok = halves_ok and strategy_half["sharpe"] >= buy_half["sharpe"]
            components["both_halves_nonnegative_sharpe_improvement"] = halves_ok
            passed = all(components.values())
            row["inference_inputs"][frequency]["holm_adjusted_p_value"] = adjusted[key]
            row["inference_inputs"][frequency]["gate_components"] = components
            row["inference_inputs"][frequency]["passed"] = passed
            if passed:
                passes.append(frequency)
        row["t1_passed_frequencies"] = passes
        row["t1_disposition"] = "HISTORICALLY_SURVIVED_PAPER_ONLY" if passes else "RETIRED_T1_FAILED"


PANELS: dict[str, tuple[list[date], list[float], list[float]]] = {}


def main() -> int:
    if OUT.exists():
        raise RuntimeError("V16A T1 one-shot result already exists")
    env = _env()
    required = ("FMP_API_KEY", "FRED_API_KEY")
    if any(not env.get(key) for key in required):
        raise RuntimeError("required owner-authorized API key is unavailable")
    database_url = env.get("NEON_CONN_STR") or env.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("owner-controlled Neon connection is unavailable")

    vt, vt_source = _fmp_vt(env["FMP_API_KEY"])
    ief, ief_source = _neon_ief(database_url)
    fx, fx_sha = _fred("DEXUSEU", env["FRED_API_KEY"])
    cash_rate, cash_sha = _fred("ECBDFR", env["FRED_API_KEY"])
    PANELS["GLOBAL_EQUITY_VT_PROXY"] = _eur_panel(vt, fx, cash_rate)
    PANELS["GOVERNMENT_BOND_IEF_PROXY"] = _eur_panel(ief, fx, cash_rate)

    source_bindings = {
        "GLOBAL_EQUITY_VT_PROXY": vt_source,
        "GOVERNMENT_BOND_IEF_PROXY": ief_source,
        "EURUSD_FRED_DEXUSEU_raw_sha256": fx_sha,
        "EUR_CASH_FRED_ECBDFR_raw_sha256": cash_sha,
    }
    private_payload = {
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "sources": source_bindings,
        "panels": {
            name: {"dates": [day.isoformat() for day in panel[0]], "eur_levels": panel[1], "eur_cash_returns": panel[2]}
            for name, panel in PANELS.items()
        },
    }
    PRIVATE.parent.mkdir(parents=True, exist_ok=True)
    PRIVATE.write_text(json.dumps(private_payload, sort_keys=True, separators=(",", ":")) + "\n")

    results = [_candidate_result(name, *panel) for name, panel in PANELS.items()]
    _apply_gate(results)
    payload = {
        "schema_version": "1.0",
        "artifact": "v16a_t1_unlevered_frequency_falsification_result_v1",
        "status": "ONE_SHOT_COMPLETE_NO_LEVERAGE_OR_CAPITAL_AUTHORITY",
        "bindings": {
            "preregistration_sha256": _sha(PREREG),
            "t0_sha256": _sha(T0),
            "implementation_sha256": _sha(Path(__file__)),
            "kernel_sha256": _sha(Path(kernel.__file__)),
            "private_input_sha256": _sha(PRIVATE),
        },
        "source_bindings": source_bindings,
        "content_sanity": {name: _sanity(*panel) for name, panel in PANELS.items()},
        "results": results,
        "limitations": [
            "VT_AND_IEF_ARE_US_LISTED_RESEARCH_PROXIES_NOT_EXACT_UCITS_IMPLEMENTATIONS",
            "IEF_IS_US_TREASURY_DURATION_NOT_EUR_SOVEREIGN_BASKET",
            "PRIMARY_COST_IS_PROVISIONAL_PENDING_D3",
            "PROVISIONAL_OWNER_TAX_NOT_APPLIED_TO_SELECTION",
            "HISTORICAL_SURVIVAL_IF_ANY_PERMITS_PAPER_EVIDENCE_ONLY",
        ],
        "authority": {
            "leveraged_outcome_access": False,
            "inverse_outcome_access": False,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    OUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps({row["candidate"]: row["t1_disposition"] for row in results}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
