#!/usr/bin/env python3
"""Inventory existing market lineage without provider calls or database writes."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[3]


def _factor_symbols(binding_path: Path) -> list[str]:
    payload = json.loads(binding_path.read_text(encoding="utf-8"))
    symbols: set[str] = set()
    for factor in payload.get("factors", []):
        for source in factor.get("source_series", []):
            if source.get("table") == "fund_market_price_snapshot_rows":
                symbol = str(source.get("series_id") or "").strip().upper()
                if symbol:
                    symbols.add(symbol)
    return sorted(symbols)


def _load_database_url() -> str:
    value = os.getenv("NEON_CONN_STR")
    if value:
        return value
    try:
        from dotenv import dotenv_values
    except ImportError as exc:
        raise RuntimeError("NEON_CONN_STR is unset and python-dotenv is unavailable") from exc
    for path in (REPO_ROOT / "services/.env", REPO_ROOT / "services/api/.env"):
        if path.is_file():
            candidate = dotenv_values(path).get("NEON_CONN_STR")
            if candidate:
                return str(candidate)
    raise RuntimeError("NEON_CONN_STR is unavailable")


def _issuer_inventory(owner_profile_id: str) -> list[dict[str, Any]]:
    directory = (
        REPO_ROOT / "services/api/.fund-account-truth" / owner_profile_id / "issuer-market-data"
    )
    rows: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*-lineage.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        instrument = payload.get("instrument") or {}
        rows.append({
            "instrument_id": instrument.get("instrument_id"),
            "series_semantics": instrument.get("series_semantics"),
            "currency": instrument.get("currency"),
            "row_count": payload.get("row_count"),
            "first_date": payload.get("first_date"),
            "last_date": payload.get("last_date"),
            "raw_sha256": payload.get("raw_sha256"),
            "normalized_sha256": payload.get("normalized_sha256"),
        })
    return rows


def audit(owner_profile_id: str, binding_path: Path) -> dict[str, Any]:
    from sqlalchemy import create_engine, text

    symbols = _factor_symbols(binding_path)
    engine = create_engine(_load_database_url(), pool_pre_ping=True)
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            sealed = conn.execute(text("""
                SELECT symbol, count(*) AS rows, min(observation_date) AS first_date,
                       max(observation_date) AS last_date,
                       count(DISTINCT archive_retrieved_at) AS retrieval_batches
                FROM fund_market_price_snapshot_rows
                WHERE symbol = ANY(:symbols)
                GROUP BY symbol ORDER BY symbol
            """), {"symbols": symbols}).mappings().all()
            broad = conn.execute(text("""
                SELECT source, count(*) AS rows, count(DISTINCT symbol) AS symbols,
                       min(ts) AS first_date, max(ts) AS last_date,
                       count(close_tr) AS total_return_rows
                FROM market_price_daily GROUP BY source ORDER BY rows DESC
            """)).mappings().all()
            polygon = conn.execute(text("""
                SELECT count(*) AS rows, count(DISTINCT symbol) AS symbols,
                       count(DISTINCT ts) AS trading_days, min(ts) AS first_date, max(ts) AS last_date
                FROM pit_price_daily
            """)).mappings().one()
            sharadar_targets = conn.execute(text("""
                SELECT ticker, count(*) AS rows FROM sharadar_sep
                WHERE ticker = ANY(:symbols) GROUP BY ticker ORDER BY ticker
            """), {"symbols": symbols}).mappings().all()
            vintages = conn.execute(text("""
                SELECT count(*) AS rows, count(DISTINCT series_id) AS series,
                       count(DISTINCT (source_id, series_id, observation_date)) AS observation_keys
                FROM fund_macro_source_vintages
            """)).mappings().one()
            result = {
                "schema_version": "1.0",
                "artifact": "existing_market_lineage_read_only_audit",
                "owner_profile_id": owner_profile_id,
                "factor_binding": str(binding_path.relative_to(REPO_ROOT)),
                "target_market_symbols": symbols,
                "database": {
                    "sealed_market_proxy_coverage": [dict(row) for row in sealed],
                    "broad_market_store_by_source": [dict(row) for row in broad],
                    "polygon_pit_panel": dict(polygon),
                    "sharadar_target_etf_coverage": [dict(row) for row in sharadar_targets],
                    "macro_vintage_store": dict(vintages),
                },
                "official_issuer_histories": _issuer_inventory(owner_profile_id),
                "controls": {
                    "database_transaction": "read_only_rolled_back",
                    "provider_calls_performed": False,
                    "database_writes_performed": False,
                    "private_holdings_queried": False,
                    "observation_values_emitted": False,
                },
            }
        finally:
            transaction.rollback()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner-profile", required=True)
    parser.add_argument("--factor-binding", type=Path)
    args = parser.parse_args()
    binding = args.factor_binding or (
        REPO_ROOT / "services/api/config/fund_factor_bindings" / f"{args.owner_profile}-v2.json"
    )
    if not binding.is_absolute():
        binding = REPO_ROOT / binding
    print(json.dumps(audit(args.owner_profile, binding), indent=2, default=str, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
