"""Audit owned Neon and FMP coverage for the selected-market QV bridge."""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

import requests
from dotenv import dotenv_values
from sqlalchemy import create_engine, text

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.d5_qv_existing_bridge_audit import (  # noqa: E402
    build_assessment, canonical_bytes, summarize_provider_response,
)


ROOT = pathlib.Path(__file__).resolve().parents[3]
OUTPUT = ROOT / "docs/fund/d5-qv-existing-regional-bridge-audit-v1-2026-08-18.json"
SYMBOLS = ("BMW.DE", "7203.T")
ENDPOINTS = (
    ("profile", "profile", {}),
    ("eod", "historical-price-eod/full", {"from": "2024-01-01", "to": "2024-01-10"}),
    ("splits", "splits", {"from": "2000-01-01", "to": "2026-08-18"}),
    ("dividends", "dividends", {"from": "2024-01-01", "to": "2026-08-18"}),
)


def _credentials() -> tuple[str, str]:
    env = dotenv_values(ROOT / "services/.env")
    database_url, fmp_key = env.get("NEON_CONN_STR"), env.get("FMP_API_KEY")
    if not database_url or not fmp_key:
        raise RuntimeError("NEON_CONN_STR and FMP_API_KEY are required")
    return str(database_url), str(fmp_key)


def _owned_inventory(database_url: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    engine = create_engine(database_url, connect_args={"connect_timeout": 10})
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            regions = connection.execute(text("""
                SELECT region, source, count(*) AS rows, count(DISTINCT symbol) AS symbols,
                       min(ts)::text AS first_date, max(ts)::text AS last_date
                FROM market_price_daily GROUP BY region, source ORDER BY rows DESC
            """)).mappings().all()
            exchanges = connection.execute(text("""
                SELECT exchange, count(*) AS securities,
                       sum(CASE WHEN active THEN 1 ELSE 0 END) AS active,
                       sum(CASE WHEN delisted_utc IS NOT NULL THEN 1 ELSE 0 END) AS delisted
                FROM pit_ticker_reference GROUP BY exchange ORDER BY securities DESC
            """)).mappings().all()
            return [dict(row) for row in regions], [dict(row) for row in exchanges]
        finally:
            transaction.rollback()


def _fmp_probes(api_key: str) -> list[dict[str, Any]]:
    session = requests.Session()
    session.headers.update({"User-Agent": "InvestCopilotResearch/1.0"})
    rows = []
    for symbol in SYMBOLS:
        for label, endpoint, extra in ENDPOINTS:
            response = session.get(
                f"https://financialmodelingprep.com/stable/{endpoint}",
                params={"symbol": symbol, "apikey": api_key, **extra}, timeout=20,
            )
            try:
                payload = response.json()
            except requests.JSONDecodeError:
                payload = None
            row = summarize_provider_response(response.status_code, payload, response.content)
            row.update({"symbol": symbol, "endpoint": label})
            rows.append(row)
    return rows


def main() -> int:
    database_url, fmp_key = _credentials()
    regions, exchanges = _owned_inventory(database_url)
    payload = build_assessment(regions, exchanges, _fmp_probes(fmp_key))
    OUTPUT.write_bytes(canonical_bytes(payload))
    print(json.dumps({
        "output": str(OUTPUT),
        "content_sha256": payload["content_sha256"],
        "existing_owned_bridge_sufficient": False,
        "trades": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
