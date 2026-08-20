"""Build the V22 exact-overlap portfolio utility receipt."""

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

from app.fund_policy import v22_equity_architecture_overlap_utility as policy  # noqa: E402


GENERATED_AT = "2026-08-20T11:36:00+02:00"
DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-equity-architecture-exact-overlap-portfolio-utility-v2-2026-08-20.md"
FITNESS_PATH = DOCS_ROOT / "v22-equity-architecture-ucits-return-liquidity-fitness-v1-2026-08-20.json"
CONTRACT_BINDING_PATH = DOCS_ROOT / "v22-equity-architecture-ibkr-contract-response-and-history-binding-v1-2026-08-20.json"
MARKET_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/market-data"
BENCHMARK_LINEAGE_PATH = MARKET_ROOT / "v22-spyi-benchmark-refresh-v1-2026-08-20-lineage.json"

WEIGHTS = {
    "sxr8-ishares-core-sp-500-ucits": 0.60,
    "exus-xtrackers-msci-world-ex-usa-ucits": 0.25,
    "is3n-ishares-core-msci-em-imi-ucits": 0.10,
    "zprr-spdr-russell-2000-us-small-cap-ucits": 0.05,
}
BENCHMARK_ID = "global-equity-spdr-acwi-imi-acc"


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


def _candidate_path(levels_by_id: Mapping[str, Mapping[date, float]], common_dates: list[date]) -> tuple[list[float], int, float]:
    weights = dict(WEIGHTS)
    returns: list[float] = []
    rebalance_turnovers: list[float] = []
    for left, right in zip(common_dates, common_dates[1:]):
        if right.year != left.year:
            turnover = 0.5 * sum(abs(WEIGHTS[key] - weights[key]) for key in WEIGHTS)
            rebalance_turnovers.append(turnover)
            weights = dict(WEIGHTS)
        component_returns = {
            key: levels_by_id[key][right] / levels_by_id[key][left] - 1.0
            for key in WEIGHTS
        }
        portfolio_return = sum(weights[key] * component_returns[key] for key in WEIGHTS)
        returns.append(portfolio_return)
        ending = {
            key: weights[key] * (1.0 + component_returns[key])
            for key in WEIGHTS
        }
        denominator = sum(ending.values())
        weights = {key: value / denominator for key, value in ending.items()}
    average_turnover = statistics.fmean(rebalance_turnovers) if rebalance_turnovers else 0.0
    return returns, len(rebalance_turnovers), average_turnover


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


def _max_drawdown(returns: list[float]) -> float:
    wealth = peak = 1.0
    worst = 0.0
    for item in returns:
        wealth *= 1.0 + item
        peak = max(peak, wealth)
        worst = min(worst, wealth / peak - 1.0)
    return worst


def _worst_rolling_return(returns: list[float], width: int) -> float:
    if len(returns) < width:
        return _compound(returns)
    return min(_compound(returns[index - width:index]) for index in range(width, len(returns) + 1))


def _round(value: float, digits: int = 10) -> float:
    if not math.isfinite(value):
        raise ValueError("public metric is non-finite")
    return round(float(value), digits)


def build_artifact() -> dict[str, Any]:
    fitness = _load_json(FITNESS_PATH)
    binding = _load_json(CONTRACT_BINDING_PATH)
    benchmark_lineage = _load_json(BENCHMARK_LINEAGE_PATH)
    if _sha256(BENCHMARK_LINEAGE_PATH) != "d926a2dcc3ec2e49685a06f5c029532e1a50a655d342ac1b25cb5ad087475d6e":
        raise ValueError("benchmark lineage hash changed")
    candidate_levels: dict[str, dict[date, float]] = {}
    for history in binding["history_bindings"]:
        instrument_id = history["instrument_id"]
        if instrument_id not in WEIGHTS:
            continue
        series = history["series"]["ADJUSTED_LAST"]
        csv_path = MARKET_ROOT / series["private_csv"]
        if _sha256(csv_path) != series["sha256"]:
            raise ValueError(f"{instrument_id} adjusted history hash mismatch")
        candidate_levels[instrument_id] = _levels(_read_csv(csv_path))
    benchmark_history, benchmark_levels = _history_from_manifest(
        benchmark_lineage, "ADJUSTED_LAST"
    )
    if benchmark_history["sha256"] != "902ab7bf29d1e0984d67e82b97fff6b4963393e01b26d78ea85c84c8cec6b4b2":
        raise ValueError("benchmark adjusted history hash changed")
    common_dates = sorted(
        set(benchmark_levels).intersection(*(set(values) for values in candidate_levels.values()))
    )
    if len(common_dates) < 253:
        raise ValueError("exact overlap panel needs at least one year of returns")
    candidate_returns, rebalance_count, avg_turnover = _candidate_path(
        candidate_levels, common_dates
    )
    benchmark_returns = _series_returns(benchmark_levels, common_dates)
    active = [left - right for left, right in zip(candidate_returns, benchmark_returns, strict=True)]
    candidate_vol = _volatility(candidate_returns)
    benchmark_vol = _volatility(benchmark_returns)
    metrics = {
        "candidate_cagr": _round(_cagr(candidate_returns, common_dates[0], common_dates[-1])),
        "benchmark_cagr": _round(_cagr(benchmark_returns, common_dates[0], common_dates[-1])),
        "annualized_active_return": _round(statistics.fmean(active) * 252),
        "annualized_tracking_error": _round(_volatility(active)),
        "candidate_volatility": _round(candidate_vol),
        "benchmark_volatility": _round(benchmark_vol),
        "candidate_max_drawdown": _round(_max_drawdown(candidate_returns)),
        "benchmark_max_drawdown": _round(_max_drawdown(benchmark_returns)),
        "candidate_return_per_volatility": _round(_cagr(candidate_returns, common_dates[0], common_dates[-1]) / candidate_vol),
        "benchmark_return_per_volatility": _round(_cagr(benchmark_returns, common_dates[0], common_dates[-1]) / benchmark_vol),
        "worst_rolling_252d_candidate_return": _round(_worst_rolling_return(candidate_returns, 252)),
        "worst_rolling_252d_benchmark_return": _round(_worst_rolling_return(benchmark_returns, 252)),
        "annual_rebalance_count": rebalance_count,
        "average_one_way_turnover_at_rebalance": _round(avg_turnover),
    }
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
            "fitness_receipt_v1": _file_reference(
                FITNESS_PATH,
                "authorizes exact short-overlap research and blocks long-horizon interpretation",
            ),
            "candidate_contract_history_binding_v1": _file_reference(
                CONTRACT_BINDING_PATH,
                "hash-bound exact candidate contract and private adjusted-history binding",
            ),
            "benchmark_private_lineage": _file_reference(
                BENCHMARK_LINEAGE_PATH,
                "private SPYI benchmark adjusted-history lineage",
            ),
        },
        "benchmark_binding": {
            "instrument_id": BENCHMARK_ID,
            "isin": benchmark_lineage["instrument"]["isin"],
            "con_id": benchmark_lineage["instrument"]["con_id"],
            "symbol": benchmark_lineage["instrument"]["symbol"],
            "private_lineage_manifest": {
                "reference": str(BENCHMARK_LINEAGE_PATH.relative_to(REPO_ROOT)),
                "sha256": _sha256(BENCHMARK_LINEAGE_PATH),
            },
            "adjusted_last_history": {
                "first_date": benchmark_history["first_date"],
                "last_date": benchmark_history["last_date"],
                "row_count": benchmark_history["row_count"],
                "private_csv_sha256": benchmark_history["sha256"],
            },
        },
        "methodology": {
            "candidate_weights_percent": {
                instrument_id: round(weight * 100, 10)
                for instrument_id, weight in WEIGHTS.items()
            },
            "rebalancing": "annual_calendar_year_first_common_return_interval",
            "return_frequency": "daily_close_to_close_adjusted_last_common_dates",
            "cost_tax_withholding_treatment": "gross_of_cost_tax_and_withholding",
            "benchmark": BENCHMARK_ID,
            "prohibited_interpretations": [
                "long-horizon proof",
                "forecast skill claim",
                "candidate admission",
                "learning pilot authorization",
                "allocation",
                "orders",
                "trades",
            ],
        },
        "panel": {
            "first_common_date": common_dates[0].isoformat(),
            "last_common_date": common_dates[-1].isoformat(),
            "common_level_observations": len(common_dates),
            "common_return_intervals": len(common_dates) - 1,
            "included_candidate_instrument_ids": list(WEIGHTS),
            "benchmark_instrument_id": BENCHMARK_ID,
            "window_status": "SHORT_EXACT_OVERLAP_ONLY_NOT_LONG_HORIZON",
        },
        "metrics": metrics,
        "interpretation": {
            "result_label": "SHORT_WINDOW_RESEARCH_TRIAGE_ONLY",
            "sample_sufficiency": "LOW_TWO_POINT_FOUR_YEAR_EXUS_ERA_WINDOW",
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "long_horizon_claim_made": False,
            "capital_authority_present": False,
            "primary_caveats": [
                "The benchmark history is refreshed through 2026-08-20, but the exact common panel remains short because EXUS begins in March 2024.",
                "The result is gross of transaction costs, taxes, withholding, spreads and implementation frictions.",
                "EXUS short exact history means this cannot validate the 10-year architecture question.",
                "No prospective execution-liquidity evidence is included.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "private_history_hashes_verified_by_builder": True,
            "benchmark_hash_verified_by_builder": True,
            "all_series_common_dates_only": True,
            "exus_short_history_not_bridged": True,
            "gross_only_label_present": True,
            "no_raw_rows_publication": True,
            "no_candidate_admission_or_allocation": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Prepare a cost/tax/withholding overlay for the short overlap window if the gross result remains interesting.",
            "Choose either exact-overlap-only research, EXUS wait, or a separately preregistered index bridge before any long-horizon test.",
            "Collect prospective executable quote observations before any execution-liquidity gate can pass.",
            "Preserve the v1 overlap receipt as the pre-refresh benchmark snapshot and use v2 for refreshed benchmark research triage.",
        ],
    }
    issues = policy.validate_overlap_utility(artifact)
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


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    metrics = payload["metrics"]
    panel = payload["panel"]
    lines = [
        "# V22 Exact-Overlap Portfolio Utility",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        (
            "The 60/25/10/5 exact UCITS expression has been compared with SPYI "
            "over the exact common private-history window only. This is a short-window "
            "gross research triage result, not a long-horizon claim or admission decision."
        ),
        "",
        f"- Window: {panel['first_common_date']} to {panel['last_common_date']} ({panel['common_return_intervals']} daily return intervals)",
        f"- Candidate CAGR: {_pct(metrics['candidate_cagr'])}",
        f"- SPYI CAGR: {_pct(metrics['benchmark_cagr'])}",
        f"- Annualized active return: {_pct(metrics['annualized_active_return'])}",
        f"- Annualized tracking error: {_pct(metrics['annualized_tracking_error'])}",
        f"- Candidate volatility: {_pct(metrics['candidate_volatility'])}",
        f"- SPYI volatility: {_pct(metrics['benchmark_volatility'])}",
        f"- Candidate max drawdown: {_pct(metrics['candidate_max_drawdown'])}",
        f"- SPYI max drawdown: {_pct(metrics['benchmark_max_drawdown'])}",
        "",
        "## Boundary",
        "",
        "This receipt is gross of costs, taxes, withholding, spreads and implementation frictions. EXUS is not bridged. Raw IBKR rows remain private. No candidate admission, pilot, allocation, orders or trades are authorized.",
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
    print(json.dumps(policy.summarize_overlap_utility(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
