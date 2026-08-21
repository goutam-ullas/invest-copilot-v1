#!/usr/bin/env python3
"""Run the frozen V15 discovery-only proxy-role falsification once."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[3]
PREREG = ROOT / "docs/fund/v15-program-b-proxy-role-falsification-preregistration-v1-2026-08-21.md"
READINESS = ROOT / "docs/fund/v15-program-b-market-data-readiness-v1-2026-08-21.json"
OUT = ROOT / "docs/fund/v15-program-b-proxy-role-falsification-result-v1-2026-08-21.json"

MODELS = {
    "EFA": ("SPY",),
    "EEM": ("SPY",),
    "LQD": ("SPY", "IEF"),
    "HYG": ("SPY", "IEF"),
    "VNQ": ("SPY", "IEF"),
    "TLT": ("IEF",),
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _database_url() -> str:
    from dotenv import dotenv_values

    env = dotenv_values(ROOT / "services/.env")
    value = env.get("DATABASE_URL") or env.get("NEON_CONN_STR")
    if not value:
        raise RuntimeError("owner-controlled Neon connection is unavailable")
    return str(value)


def _monthly_levels() -> dict[str, dict[str, float]]:
    from sqlalchemy import create_engine, text

    symbols = sorted(set(MODELS) | {factor for factors in MODELS.values() for factor in factors})
    query = text("""
        WITH daily AS (
          SELECT upper(symbol) AS symbol, CAST(ts AS date) AS day,
                 min(close_tr) AS lo, max(close_tr) AS hi
          FROM market_price_daily
          WHERE upper(symbol) = ANY(:symbols) AND close_tr IS NOT NULL
            AND ts >= '2007-12-01' AND ts < '2026-08-01'
          GROUP BY upper(symbol), CAST(ts AS date)
        ), ranked AS (
          SELECT symbol, day, lo, hi,
                 row_number() OVER (
                   PARTITION BY symbol, date_trunc('month', day)
                   ORDER BY day DESC
                 ) AS rank_in_month
          FROM daily
        )
        SELECT symbol, to_char(day, 'YYYY-MM') AS month, lo, hi
        FROM ranked WHERE rank_in_month=1 ORDER BY symbol, month
    """)
    engine = create_engine(_database_url(), pool_pre_ping=True)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            rows = connection.execute(query, {"symbols": symbols}).mappings().all()
        finally:
            transaction.rollback()
    levels: dict[str, dict[str, float]] = {symbol: {} for symbol in symbols}
    for row in rows:
        if not np.isclose(float(row["lo"]), float(row["hi"]), rtol=0, atol=1e-10):
            raise RuntimeError(f"same-day total-return values differ for {row['symbol']} {row['month']}")
        levels[str(row["symbol"])][str(row["month"])] = float(row["lo"])
    return levels


def _returns(levels: dict[str, float]) -> dict[str, float]:
    months = sorted(levels)
    output = {}
    for previous, current in zip(months, months[1:]):
        if int(current[:4]) * 12 + int(current[5:]) - (int(previous[:4]) * 12 + int(previous[5:])) != 1:
            continue
        output[current] = levels[current] / levels[previous] - 1.0
    return output


def _fit(candidate: str, factors: tuple[str, ...], returns: dict[str, dict[str, float]]) -> dict:
    months = sorted(set(returns[candidate]).intersection(*(set(returns[factor]) for factor in factors)))
    y = np.array([returns[candidate][month] for month in months], dtype=float)
    factor_matrix = np.column_stack([np.array([returns[factor][month] for month in months]) for factor in factors])
    x = np.column_stack([np.ones(len(months)), factor_matrix])
    coefficients, _, _, _ = np.linalg.lstsq(x, y, rcond=None)
    fitted = x @ coefficients
    residual = y - fitted
    total_variance = float(np.sum((y - np.mean(y)) ** 2))
    r_squared = 1.0 - float(np.sum(residual ** 2)) / total_variance
    total_vol = float(np.std(y, ddof=1) * np.sqrt(12))
    residual_vol = float(np.std(residual, ddof=1) * np.sqrt(12))
    residual_ratio = residual_vol / total_vol
    if r_squared >= 0.80 and residual_ratio <= 0.50:
        disposition = "MOSTLY_REPACKAGED"
    elif r_squared < 0.50 or residual_ratio >= 0.75:
        disposition = "DISTINCT_PROXY_BEHAVIOR"
    else:
        disposition = "PARTIALLY_DISTINCT"
    correlations = {factor: float(np.corrcoef(y, factor_matrix[:, index])[0, 1]) for index, factor in enumerate(factors)}
    tail = None
    if "SPY" in returns:
        spy_months = [month for month in months if month in returns["SPY"]]
        spy_values = np.array([returns["SPY"][month] for month in spy_months])
        cutoff = float(np.quantile(spy_values, 0.10))
        candidate_values = np.array([returns[candidate][month] for month in spy_months])
        mask = spy_values <= cutoff
        tail = {
            "spy_month_cutoff": cutoff,
            "observations": int(np.sum(mask)),
            "candidate_mean_return": float(np.mean(candidate_values[mask])),
            "spy_mean_return": float(np.mean(spy_values[mask])),
        }
    return {
        "candidate": candidate,
        "factors": list(factors),
        "first_month": months[0],
        "last_month": months[-1],
        "observations": len(months),
        "annualized_total_volatility": total_vol,
        "annualized_residual_volatility": residual_vol,
        "residual_to_total_volatility": residual_ratio,
        "r_squared": r_squared,
        "intercept_monthly": float(coefficients[0]),
        "factor_coefficients": {factor: float(coefficients[index + 1]) for index, factor in enumerate(factors)},
        "correlations": correlations,
        "worst_spy_decile": tail if candidate != "TLT" else None,
        "distinctness_disposition": disposition,
    }


def main() -> int:
    if OUT.exists():
        raise RuntimeError("one-shot result already exists")
    levels = _monthly_levels()
    returns = {symbol: _returns(values) for symbol, values in levels.items()}
    results = [_fit(candidate, factors, returns) for candidate, factors in MODELS.items()]
    payload = {
        "schema_version": "1.0",
        "artifact": "v15_program_b_proxy_role_falsification_result_v1",
        "status": "COMPLETE_DISCOVERY_ONLY_NO_ADMISSION",
        "bindings": {"preregistration": _sha(PREREG), "data_readiness": _sha(READINESS)},
        "results": results,
        "limitations": [
            "USD_US_LISTED_PROXIES_NOT_EXACT_EUR_UCITS_PRODUCTS",
            "STATISTICAL_DISTINCTNESS_IS_NOT_FRONTIER_IMPROVEMENT",
            "FULL_SAMPLE_REGRESSION_IS_NOT_POINT_IN_TIME_ALPHA_EVIDENCE",
            "COST_TAX_CURRENCY_AND_TRANSITION_EFFECTS_EXCLUDED",
        ],
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps({row["candidate"]: row["distinctness_disposition"] for row in results}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
