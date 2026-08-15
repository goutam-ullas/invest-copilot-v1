#!/usr/bin/env python3
"""Construct the private D7 gross benchmark panel from reviewed source identities."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.strategic_measurement_d7_benchmarks import (  # noqa: E402
    common_date_month_end_levels,
    exact_date_divide,
    load_daily_levels,
    monthly_returns,
)


OWNER = "pilot_project_owner_personal_fund"
PRIVATE_ROOT = ROOT / "services/api/.fund-account-truth" / OWNER / "d7-measurement"
PUBLIC_RECEIPT = ROOT / "docs/fund/strategic-measurement-d7-gross-benchmark-panel-receipt-v3-2026-08-15.json"
PANEL_AUTHORITY = {
    "selection": False, "ranking": False, "metric_admission": False,
    "automatic_portfolio_use": False, "allocation": False, "deployment": False,
    "orders": False, "trades": False,
}


def _bytes(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")


def _coverage(returns: list[tuple[str, float]]) -> dict:
    return {
        "start_month": returns[0][0],
        "end_month": returns[-1][0],
        "observation_count": len(returns),
    }


def _write_once(path: Path, data: bytes) -> None:
    if path.exists():
        if path.read_bytes() != data:
            raise RuntimeError(f"immutable D7 artifact differs: {path.name}")
        return
    path.write_bytes(data)


def verified_source_paths(source_package: dict) -> dict[str, Path]:
    sources = {}
    for item in source_package["sources"]:
        source = Path(item["source_path"])
        if hashlib.sha256(source.read_bytes()).hexdigest() != item["source_sha256"]:
            raise RuntimeError(f"D7 source bytes differ: {item['source_id']}")
        sources[item["source_id"]] = source
    return sources


def main() -> None:
    source_path = PRIVATE_ROOT / "benchmark-source-package-v2.json"
    source_raw = source_path.read_bytes()
    source_package = json.loads(source_raw)
    if source_package.get("artifact") != "d7_owner_private_benchmark_source_package":
        raise RuntimeError("D7 source package identity differs")
    sources = verified_source_paths(source_package)
    spyi_usd = load_daily_levels(sources["spyi_official_accumulating_nav_usd"])
    eunh_eur = load_daily_levels(sources["eunh_official_growth_10000_eur"])
    fx = load_daily_levels(sources["fred_dexuseu_usd_per_eur"])
    cash = load_daily_levels(sources["ecb_eonia_estr_plus_8_5bp_cash"])
    spy_usd = load_daily_levels(sources["spy_neon_investable_sp500_proxy_usd"])

    spyi_eur_daily = exact_date_divide(spyi_usd, fx)
    spy_eur_daily = exact_date_divide(spy_usd, fx)
    l1 = monthly_returns(spyi_eur_daily)
    cash_returns = monthly_returns(cash)
    sp_context_proxy = monthly_returns(spy_eur_daily)

    common_levels = common_date_month_end_levels(spyi_eur_daily, eunh_eur)
    l2 = []
    for (day, values), (_, prior) in zip(common_levels[1:], common_levels):
        equity_return = values[0] / prior[0] - 1.0
        bond_return = values[1] / prior[1] - 1.0
        l2.append((day[:7], 0.6 * equity_return + 0.4 * bond_return))

    series = {
        "L1_world_equity_gross_eur": l1,
        "L2_balanced_60_40_gross_eur_monthly_rebalanced": l2,
        "SPY_investable_sp500_proxy_gross_eur": sp_context_proxy,
        "EUR_synthetic_cash_gross": cash_returns,
    }
    package = {
        "schema_version": "1.0",
        "artifact": "d7_owner_private_gross_benchmark_panel",
        "owner_profile_id": OWNER,
        "status": "GROSS_RESEARCH_PANEL_NOT_AFTER_COST_METRIC_ADMISSION",
        "source_package_sha256": hashlib.sha256(source_raw).hexdigest(),
        "transformations": {
            "usd_to_eur": "USD level divided by DEXUSEU USD-per-EUR on exact dates only",
            "month_end": "last admitted observation per month",
            "balanced_60_40": "last exact common SPYI-EUNH date per month; 60/40 monthly rebalance",
            "costs": "not_applied_D3_incomplete",
            "owner_tax": "excluded_from_fund_returns_reported_separately",
        },
        "series": {key: [{"month": month, "return": value} for month, value in rows] for key, rows in series.items()},
        "authority": dict(PANEL_AUTHORITY),
    }
    private_bytes = _bytes(package)
    private_path = PRIVATE_ROOT / "gross-benchmark-panel-v3.json"
    _write_once(private_path, private_bytes)
    receipt = {
        "schema_version": "1.0",
        "artifact": "d7_gross_benchmark_panel_public_receipt",
        "owner_profile_id": OWNER,
        "as_of_date": "2026-08-15",
        "status": "GROSS_PANEL_CONSTRUCTED_AFTER_COST_ADMISSION_BLOCKED_ON_D3",
        "private_panel_sha256": hashlib.sha256(private_bytes).hexdigest(),
        "source_package_sha256": package["source_package_sha256"],
        "series": {key: _coverage(rows) for key, rows in series.items()},
        "limitations": [
            "SPY is an investable proxy and not the official S&P 500 Total Return Index",
            "instrument costs are not applied until D3 completes",
            "volatility-matched context requires a selected policy return series",
            "provisional owner tax remains outside fund returns",
        ],
        "authority": package["authority"],
    }
    _write_once(PUBLIC_RECEIPT, _bytes(receipt))
    print(json.dumps({"private_panel_sha256": receipt["private_panel_sha256"], "public_receipt": str(PUBLIC_RECEIPT)}, sort_keys=True))


if __name__ == "__main__":
    main()
