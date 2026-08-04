"""Build a private Stage 3 account exposure snapshot without database writes."""

from __future__ import annotations

import argparse
import csv
import json
import hashlib
import os
import pathlib
import sys
from collections import defaultdict
from datetime import datetime, timezone

from dotenv import load_dotenv
from sqlalchemy import bindparam, text

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.db import get_engine  # noqa: E402
from app.fund_policy.account_exposure_snapshot import (  # noqa: E402
    build_account_exposure_snapshot,
    calculate_adv_eur,
    calculate_return_beta,
)
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402


def main() -> int:
    repo_root = pathlib.Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    parser.add_argument("--sleeve-config", type=pathlib.Path, required=True)
    parser.add_argument("--private-root", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    parser.add_argument(
        "--signed-account-truth",
        type=pathlib.Path,
        default=repo_root / "docs/fund/account-truth-stage1-2026-08-03.json",
    )
    parser.add_argument(
        "--signed-stage1-completion",
        type=pathlib.Path,
        default=repo_root / "docs/fund/stage1-signed-completion-2026-08-04.json",
    )
    args = parser.parse_args()
    load_dotenv(pathlib.Path(__file__).resolve().parents[1] / ".env")
    owner = load_owner_profile(args.owner_config)
    sleeve_config = json.loads(args.sleeve_config.read_text(encoding="utf-8"))
    normalized = args.private_root / "normalized-online"
    positions_path = normalized / "open_positions_lots.csv"
    with positions_path.open(encoding="utf-8", newline="") as handle:
        position_rows = list(csv.DictReader(handle))
    latest_date = max(row["reportdate"] for row in position_rows)
    latest = [row for row in position_rows if row["reportdate"] == latest_date]
    symbols = sorted({row["symbol"].upper() for row in latest})
    fx_by_symbol: defaultdict[str, list[float]] = defaultdict(list)
    for row in latest:
        fx_by_symbol[row["symbol"].upper()].append(float(row["fxratetobase"]))

    expanding = bindparam("symbols", expanding=True)
    with get_engine().connect() as conn:
        profiles = conn.execute(text("""
            SELECT symbol, sector, industry, source
            FROM company_profiles
            WHERE region='us' AND UPPER(symbol) IN :symbols
        """).bindparams(expanding), {"symbols": symbols}).mappings().all()
        betas = conn.execute(text("""
            SELECT DISTINCT ON (UPPER(symbol)) symbol, beta, source, computed_at
            FROM symbol_beta
            WHERE region='us' AND UPPER(symbol) IN :symbols AND computed_at<=:as_of
            ORDER BY UPPER(symbol), computed_at DESC
        """).bindparams(expanding), {
            "symbols": symbols,
            "as_of": f"{latest_date[:4]}-{latest_date[4:6]}-{latest_date[6:]}T23:59:59+00:00",
        }).mappings().all()
        market_rows = conn.execute(text("""
            SELECT symbol, ts, close, volume FROM (
              SELECT UPPER(symbol) AS symbol, ts, close, volume,
                     ROW_NUMBER() OVER (PARTITION BY UPPER(symbol) ORDER BY ts DESC) AS row_number
              FROM market_price_daily
              WHERE region='us' AND UPPER(symbol) IN :symbols AND ts<=:as_of
                AND close IS NOT NULL AND volume IS NOT NULL
            ) ranked WHERE row_number<=:lookback
        """).bindparams(expanding), {
            "symbols": symbols,
            "as_of": f"{latest_date[:4]}-{latest_date[4:6]}-{latest_date[6:]}",
            "lookback": int(sleeve_config["liquidity"]["adv_lookback_sessions"]),
        }).mappings().all()
        beta_symbols = [*symbols, str(sleeve_config["liquidity"]["beta_benchmark_symbol"])]
        beta_rows = conn.execute(text("""
            SELECT symbol, ts, price_level FROM (
              SELECT UPPER(symbol) AS symbol, ts, COALESCE(close_tr, close) AS price_level,
                     ROW_NUMBER() OVER (PARTITION BY UPPER(symbol) ORDER BY ts DESC) AS row_number
              FROM market_price_daily
              WHERE region='us' AND UPPER(symbol) IN :symbols AND ts<=:as_of
                AND COALESCE(close_tr, close) IS NOT NULL
            ) ranked WHERE row_number<=:lookback
            ORDER BY symbol, ts
        """).bindparams(expanding), {
            "symbols": beta_symbols,
            "as_of": f"{latest_date[:4]}-{latest_date[4:6]}-{latest_date[6:]}",
            "lookback": int(sleeve_config["liquidity"]["beta_lookback_sessions"]) + 1,
        }).mappings().all()
    def jsonable(rows):
        return [
            {
                key: value.isoformat() if hasattr(value, "isoformat") else value
                for key, value in dict(row).items()
            }
            for row in rows
        ]

    profile_rows = jsonable(profiles)
    persisted_beta_rows = jsonable(betas)
    persisted_market_rows = jsonable(market_rows)
    persisted_beta_level_rows = jsonable(beta_rows)
    profile_by_symbol = {
        str(row["symbol"]).upper(): dict(row) for row in profile_rows
    }
    beta_by_symbol = {
        str(row["symbol"]).upper(): dict(row) for row in persisted_beta_rows
    }
    for symbol, override in sleeve_config.get("sector_overrides", {}).items():
        profile_by_symbol.setdefault(
            symbol.upper(), {**dict(override), "provisional_override": True}
        )
    dollar_volume: defaultdict[str, list[float]] = defaultdict(list)
    for row in market_rows:
        dollar_volume[str(row["symbol"]).upper()].append(float(row["close"]) * float(row["volume"]))
    required_adv_observations = int(sleeve_config["liquidity"]["adv_lookback_sessions"])
    adv_eur = {}
    for symbol, values in dollar_volume.items():
        estimate = calculate_adv_eur(
            values,
            fx_by_symbol[symbol],
            required_observations=required_adv_observations,
        )
        if estimate is not None:
            adv_eur[symbol] = estimate
    beta_levels: defaultdict[str, dict[str, float]] = defaultdict(dict)
    for row in beta_rows:
        beta_levels[str(row["symbol"]).upper()][str(row["ts"])[:10]] = float(
            row["price_level"]
        )
    benchmark_symbol = str(sleeve_config["liquidity"]["beta_benchmark_symbol"]).upper()
    for symbol in symbols:
        if symbol in beta_by_symbol:
            continue
        fallback = calculate_return_beta(
            beta_levels[symbol],
            beta_levels[benchmark_symbol],
            minimum_observations=int(
                sleeve_config["liquidity"]["minimum_beta_return_observations"]
            ),
        )
        if fallback:
            beta_by_symbol[symbol] = {
                **fallback,
                "source": f"calculated_{benchmark_symbol.lower()}_aligned_returns",
            }
    def content_hash(payload):
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()

    enrichment_evidence = {
        "schema_version": "1.0",
        "artifact": "stage3_private_account_enrichment_evidence",
        "owner_profile_id": owner.profile_id,
        "as_of_date": f"{latest_date[:4]}-{latest_date[4:6]}-{latest_date[6:]}",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "query_policy": {
            "company_profile_region": "us",
            "beta_computed_at_lte_account_as_of": True,
            "adv_lookback_sessions": int(sleeve_config["liquidity"]["adv_lookback_sessions"]),
            "beta_lookback_sessions": int(sleeve_config["liquidity"]["beta_lookback_sessions"]),
            "beta_benchmark_symbol": benchmark_symbol,
            "minimum_beta_return_observations": int(
                sleeve_config["liquidity"]["minimum_beta_return_observations"]
            ),
        },
        "company_profile_rows": profile_rows,
        "stored_beta_rows": persisted_beta_rows,
        "adv_market_rows": persisted_market_rows,
        "fallback_beta_level_rows": persisted_beta_level_rows,
        "profile_mapping": profile_by_symbol,
        "beta_mapping": beta_by_symbol,
        "adv_eur_mapping": adv_eur,
    }
    enrichment_path = (
        args.private_root / "scenario-foundation/account-exposure-enrichment.json"
    )
    enrichment_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    enrichment_path.write_text(
        json.dumps(enrichment_evidence, indent=2, sort_keys=True) + "\n"
    )
    os.chmod(enrichment_path, 0o600)
    enrichment_lineage = {
        "as_of_date": enrichment_evidence["as_of_date"],
        "retrieved_at": enrichment_evidence["retrieved_at"],
        "raw_evidence_hash": hashlib.sha256(enrichment_path.read_bytes()).hexdigest(),
        "profile_mapping_hash": content_hash(profile_by_symbol),
        "beta_mapping_hash": content_hash(beta_by_symbol),
        "adv_mapping_hash": content_hash(adv_eur),
    }
    package = build_account_exposure_snapshot(
        positions_path=positions_path,
        nav_path=normalized / "nav_summary.csv",
        normalization_lineage_path=normalized / "normalization-lineage.json",
        signed_account_truth_path=args.signed_account_truth,
        signed_stage1_completion_path=args.signed_stage1_completion,
        account_scope_confirmation_path=(
            args.private_root / "owner_account_scope_confirmation.json"
        ),
        intake_manifest_path=args.private_root / "manifest.json",
        provider_scope_path=args.private_root / "snaptrade_account_scope.json",
        sleeve_config=sleeve_config,
        profile_by_symbol=profile_by_symbol,
        beta_by_symbol=beta_by_symbol,
        adv_eur_by_symbol=adv_eur,
        enrichment_evidence_path=enrichment_path,
        enrichment_lineage=enrichment_lineage,
        owner_profile_id=owner.profile_id,
    )
    private_path = args.private_root / "scenario-foundation/account-exposure-snapshot.json"
    private_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    private_path.write_text(json.dumps(package["private_snapshot"], indent=2, sort_keys=True) + "\n")
    os.chmod(private_path, 0o600)
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(package["public_summary"], indent=2, sort_keys=True) + "\n")
    print(json.dumps(package["public_summary"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
