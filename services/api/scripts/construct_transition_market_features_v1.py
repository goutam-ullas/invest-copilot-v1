"""Construct the label-free T1 market feature panel from admitted raw sources."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import pathlib
import sys
import tempfile
from datetime import date

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.transition_aware_allocation_t1_market import (  # noqa: E402
    build_total_return_levels,
    common_monthly_eur_levels,
    monthly_eur_levels,
    parse_dbc_distributions,
    parse_efa_distributions,
    parse_fmp_prices,
    parse_fmp_splits,
    parse_spy_distributions,
    six_month_returns,
)


ROOT = pathlib.Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".fund-account-truth/pilot_project_owner_personal_fund"
ACQUISITION = PRIVATE / "transition-aware-t1/market-lineage-acquisition-v1"
OFFICIAL = PRIVATE / "transition-aware-t1/official-issuer-fallback-v1"
OFFICIAL_MANIFEST = ROOT.parents[1] / "docs/fund/transition-aware-allocation-t1-official-source-manifest-v1-2026-08-16.json"
FX = PRIVATE / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv"
EXPECTED = {
    "acquisition_manifest": "6bf9403db7bc6c9a868fc39080e621a44c4f128bfbeedcb9d40bb73f0881466f",
    "spy_distributions": "c1d0376e2167155555c44b9aa1fda2a0f988db9baeca6a3f883656d9caac76b0",
    "efa_distributions": "799e3c69ce993ce1770a71069cd1440445fec0b3e949f68e3595e47fda04c201",
    "dbc_distributions": "7337eeb71802061102d85c051178c059507b8c07a75fea7a9718e775f374ae41",
    "gld_prospectus": "0922fc16e6e3b40e4e89bdcf90e16a36d7b0a7b777552430b75d971596875974",
    "dexuseu": "f83d6a687db723d45588d50a2b2cdf103e8e108660a40dc9808a43e83cd82ca1",
    "official_source_manifest": "c918ffc9d6051f341f63b1b3f5b5d97dd34c586f6a47dee648025fa6f13d025f",
}


def _raw(path: pathlib.Path, expected: str) -> bytes:
    value = path.read_bytes()
    if hashlib.sha256(value).hexdigest() != expected:
        raise ValueError(f"source hash mismatch: {path.name}")
    return value


def _canonical(value) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("ascii")


def _verified_acquisition_manifest(raw: bytes) -> dict:
    manifest = json.loads(raw)
    supplied_hash = manifest.pop("manifest_sha256", None)
    if hashlib.sha256(_canonical(manifest)).hexdigest() != supplied_hash:
        raise ValueError("acquisition manifest self-hash mismatch")
    return manifest


def _validate_output_scope(result: dict) -> None:
    required_false = {
        "labels", "outcomes", "model_fit", "selection", "allocation",
        "deployment", "orders", "trades",
    }
    if set(result.get("authority", {})) != required_false:
        raise ValueError("output authority fields differ")
    if any(result["authority"].values()):
        raise ValueError("output grants prohibited authority")
    prohibited = {"label", "outcome", "state", "forecast", "portfolio_return"}
    if prohibited & set(result):
        raise ValueError("output contains a prohibited top-level field")
    if any(prohibited & set(row) for row in result.get("rows", [])):
        raise ValueError("output row contains a prohibited field")


def _publish_atomic(output: pathlib.Path, raw: bytes) -> None:
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as handle:
            temporary = pathlib.Path(handle.name)
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(0o600)
        if output.exists():
            raise ValueError("market feature output appeared during construction")
        temporary.replace(output)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _fx() -> dict[date, float]:
    raw = _raw(FX, EXPECTED["dexuseu"])
    rows = csv.DictReader(raw.decode("utf-8").splitlines())
    result = {date.fromisoformat(row["date"]): float(row["value"]) for row in rows}
    if not result or min(result.values()) <= 0:
        raise ValueError("FX source is empty or invalid")
    return result


def main() -> int:
    output = PRIVATE / "transition-aware-t1/market-feature-panel-v1.json"
    if output.exists():
        raise ValueError("market feature output already exists")
    manifest_raw = _raw(ACQUISITION / "manifest.json", EXPECTED["acquisition_manifest"])
    _raw(OFFICIAL_MANIFEST, EXPECTED["official_source_manifest"])
    manifest = _verified_acquisition_manifest(manifest_raw)
    records = {(row["symbol"], row["endpoint_id"]): row for row in manifest["records"]}

    distribution_raw = {
        "SPY": _raw(OFFICIAL / "spy-historical-distributions.xlsx", EXPECTED["spy_distributions"]),
        "EFA": _raw(OFFICIAL / "efa-official-product-page.html", EXPECTED["efa_distributions"]),
        "DBC": _raw(OFFICIAL / "dbc-official-distributions.json", EXPECTED["dbc_distributions"]),
    }
    _raw(OFFICIAL / "gld-official-prospectus.pdf", EXPECTED["gld_prospectus"])
    distributions = {
        "SPY": parse_spy_distributions(distribution_raw["SPY"]),
        "GLD": {},
        "DBC": parse_dbc_distributions(distribution_raw["DBC"]),
        "EFA": parse_efa_distributions(distribution_raw["EFA"]),
    }
    fx = _fx()
    monthly = {}
    usd_levels = {}
    source_summary = {}
    for symbol in ("SPY", "GLD", "DBC", "EFA"):
        price_record = records[(symbol, "prices")]
        split_record = records[(symbol, "splits")]
        if price_record["status"] != "ACQUIRED":
            raise ValueError(f"price source is not acquired: {symbol}")
        if split_record["status"] not in {"ACQUIRED", "ACQUIRED_EMPTY"}:
            raise ValueError(f"split source is not acquired: {symbol}")
        price_raw = _raw(ACQUISITION / price_record["raw_file"], price_record["raw_sha256"])
        split_raw = _raw(ACQUISITION / split_record["raw_file"], split_record["raw_sha256"])
        prices = parse_fmp_prices(price_raw, symbol)
        splits = parse_fmp_splits(split_raw, symbol)
        levels = build_total_return_levels(prices, distributions[symbol], splits)
        usd_levels[symbol] = levels
        source_summary[symbol] = {
            "price_count": len(prices),
            "first_price": min(prices).isoformat(),
            "last_price": max(prices).isoformat(),
            "distribution_count": len(distributions[symbol]),
            "first_distribution": min(distributions[symbol]).isoformat() if distributions[symbol] else None,
            "last_distribution": max(distributions[symbol]).isoformat() if distributions[symbol] else None,
            "split_count": len(splits),
        }
    monthly.update(common_monthly_eur_levels(
        {symbol: usd_levels[symbol] for symbol in ("SPY", "GLD", "DBC")}, fx
    ))
    monthly["EFA"] = monthly_eur_levels(usd_levels["EFA"], fx)
    for symbol in monthly:
        source_summary[symbol]["monthly_shared_fx_count"] = len(monthly[symbol])
    returns = {symbol: six_month_returns(values) for symbol, values in monthly.items()}
    common = sorted(set(returns["SPY"]) & set(returns["GLD"]) & set(returns["DBC"]))
    if not common:
        raise ValueError("market feature panel has no common months")
    rows = [
        {
            "month": month,
            "global_equity_momentum": returns["SPY"][month],
            "gold_relative_momentum": returns["GLD"][month] - returns["SPY"][month],
            "commodity_momentum": returns["DBC"][month],
            "ex_us_equity_momentum_diagnostic": returns["EFA"].get(month),
            "source_dates": {
                symbol: monthly[symbol][month]["source_date"]
                for symbol in ("SPY", "GLD", "DBC", "EFA") if month in monthly[symbol]
            },
        }
        for month in common
    ]
    payload = {
        "schema_version": "1.0",
        "artifact": "transition_aware_t1_label_free_market_feature_panel_v1",
        "source_semantics": {
            "prices": "raw_unadjusted_US_exchange_closes",
            "distributions": "official_issuer_ex_date_cash_per_share",
            "splits": "FMP_effective_date_ratio",
            "fx": "official_Dexuseu_USD_per_EUR_exact_shared_date",
            "monthly_rule": "last_date_in_calendar_month_shared_by_asset_close_and_FX",
            "momentum_rule": "six_calendar_month_EUR_total_return",
            "future_corporate_actions_used": False,
        },
        "source_hashes": EXPECTED,
        "source_summary": source_summary,
        "row_count": len(rows),
        "first_month": rows[0]["month"],
        "last_month": rows[-1]["month"],
        "rows": rows,
        "content_sanity": {
            field: {
                "minimum": min(row[field] for row in rows),
                "maximum": max(row[field] for row in rows),
                "negative": sum(row[field] < 0 for row in rows),
                "zero": sum(row[field] == 0 for row in rows),
                "positive": sum(row[field] > 0 for row in rows),
            }
            for field in (
                "global_equity_momentum", "gold_relative_momentum", "commodity_momentum"
            )
        },
        "authority": {
            "labels": False, "outcomes": False, "model_fit": False,
            "selection": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False,
        },
    }
    result = {**payload, "panel_sha256": hashlib.sha256(_canonical(payload)).hexdigest()}
    _validate_output_scope(result)
    _publish_atomic(output, _canonical(result) + b"\n")
    public = {key: result[key] for key in (
        "artifact", "source_semantics", "source_hashes", "source_summary",
        "row_count", "first_month", "last_month", "authority", "panel_sha256",
    )}
    print(json.dumps(public, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
