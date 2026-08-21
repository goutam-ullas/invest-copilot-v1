#!/usr/bin/env python3
"""Read-only owner extract for PIT-observable equity payout proxies."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, text


ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
OUTPUT = API / ".fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-equity-payout-v2"
RECEIPT = ROOT / "docs/fund/v15-program-a-equity-payout-source-receipt-v2-2026-08-21.json"
QUERY = """
WITH raw AS (
  SELECT UPPER(symbol) AS symbol, (ts AT TIME ZONE 'UTC')::date AS date,
         close::text AS close, close_tr::text AS close_tr, LOWER(source) AS source
  FROM market_price_daily
  WHERE UPPER(symbol) IN ('SPY','EFA','EEM') AND LOWER(source) = 'yfinance'
    AND close IS NOT NULL AND close_tr IS NOT NULL
    AND (ts AT TIME ZONE 'UTC')::date >= DATE '1998-01-01'
    AND (ts AT TIME ZONE 'UTC')::date <= DATE '2026-08-21'
)
SELECT symbol, date, MIN(close) AS close, MIN(close_tr) AS close_tr,
       MIN(source) AS source, COUNT(*) AS source_row_count
FROM raw GROUP BY symbol, date
HAVING COUNT(DISTINCT close) = 1 AND COUNT(DISTINCT close_tr) = 1
ORDER BY symbol, date
""".strip()


def database_url() -> str:
    for path in (ROOT / "services/.env", API / ".env"):
        if path.exists():
            values = dotenv_values(path)
            value = values.get("NEON_CONN_STR") or values.get("DATABASE_URL")
            if value:
                return str(value)
    value = os.getenv("NEON_CONN_STR") or os.getenv("DATABASE_URL")
    if not value:
        raise RuntimeError("owner database URL unavailable")
    return value


def main() -> int:
    if OUTPUT.exists() or RECEIPT.exists():
        raise FileExistsError("equity payout supplement is write-once")
    engine = create_engine(database_url(), pool_pre_ping=False, connect_args={"connect_timeout": 10})
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            transaction = connection.begin()
            try:
                connection.execute(text("SET TRANSACTION READ ONLY"))
                rows = [dict(row._mapping) for row in connection.execute(text(QUERY))]
            finally:
                transaction.rollback()
    finally:
        engine.dispose()
    if {row["symbol"] for row in rows} != {"SPY", "EFA", "EEM"}:
        raise ValueError("payout source universe differs")
    buffer = io.StringIO(newline="")
    fields = ("symbol", "date", "close", "close_tr", "source", "source_row_count")
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader(); writer.writerows(rows)
    body = buffer.getvalue().encode("utf-8")
    OUTPUT.mkdir(mode=0o700, parents=True)
    path = OUTPUT / "equity-price-and-total-return.csv"
    path.write_bytes(body); path.chmod(0o600)
    coverage = {}
    for symbol in ("SPY", "EFA", "EEM"):
        selected = [row for row in rows if row["symbol"] == symbol]
        coverage[symbol] = {"rows": len(selected), "first": str(selected[0]["date"]), "last": str(selected[-1]["date"])}
    receipt = {
        "schema_version": "1.0", "artifact": "v15_program_a_equity_payout_source_receipt_v2",
        "status": "COMPLETE", "private_extract_sha256": hashlib.sha256(body).hexdigest(),
        "query_sha256": hashlib.sha256(QUERY.encode()).hexdigest(), "coverage": coverage,
        "interpretation": "twelve_month_total_return_divided_by_price_return_minus_one_is_a_distribution_proxy_not_an_issuer_dividend_yield",
        "controls": {"database_read_only": True, "database_writes": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
