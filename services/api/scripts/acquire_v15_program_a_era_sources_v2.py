#!/usr/bin/env python3
"""Acquire the bounded owner and official inputs for Program A v2."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys

from dotenv import dotenv_values
from sqlalchemy import create_engine, text


ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
OWNER_ROOT = API / ".fund-account-truth/pilot_project_owner_personal_fund"
OUTPUT = OWNER_ROOT / "v15-program-a-era-sources-v2"
RECEIPT = ROOT / "docs/fund/v15-program-a-era-source-acquisition-receipt-v2-2026-08-21.json"

URLS = {
    "euro_nominal_10y": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=IRLTLT01EZM156N",
    "euro_hicp": "https://data-api.ecb.europa.eu/service/data/ICP/M.U2.N.000000.4.INX?startPeriod=1999-01&format=csvdata",
    "ecb_spf": "https://www.ecb.europa.eu/stats/prices/indic/forecast/shared/files/SPF_individual_forecasts.zip",
}

MARKET_SQL = """
WITH raw AS (
  SELECT UPPER(symbol) AS symbol, (ts AT TIME ZONE 'UTC')::date AS date,
         close_tr::text AS close_tr, LOWER(source) AS source
  FROM market_price_daily
  WHERE UPPER(symbol) IN ('SPY','EFA','EEM')
    AND LOWER(source) = 'yfinance'
    AND close_tr IS NOT NULL
    AND (ts AT TIME ZONE 'UTC')::date >= DATE '1998-01-01'
    AND (ts AT TIME ZONE 'UTC')::date < DATE '2012-02-01'
)
SELECT symbol, date, MIN(close_tr) AS close_tr, MIN(source) AS source,
       COUNT(*) AS source_row_count
FROM raw
GROUP BY symbol, date
HAVING COUNT(DISTINCT close_tr) = 1 AND COUNT(DISTINCT source) = 1
ORDER BY symbol, date
""".strip()


def sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def database_url() -> str:
    for path in (ROOT / "services/.env", API / ".env"):
        if not path.exists():
            continue
        values = dotenv_values(path)
        value = values.get("NEON_CONN_STR") or values.get("DATABASE_URL")
        if value:
            return str(value)
    value = os.getenv("NEON_CONN_STR") or os.getenv("DATABASE_URL")
    if not value:
        raise RuntimeError("owner database URL is unavailable")
    return value


def fetch(url: str) -> bytes:
    result = subprocess.run(
        [
            "curl", "--location", "--fail", "--silent", "--show-error",
            "--retry", "3", "--retry-all-errors", "--connect-timeout", "15",
            "--max-time", "90", "--header", "Accept: text/csv,*/*", url,
        ],
        check=True, capture_output=True,
    )
    if not result.stdout:
        raise ValueError(f"empty official response: {url}")
    return result.stdout


def market_extract() -> bytes:
    engine = create_engine(database_url(), pool_pre_ping=False, connect_args={"connect_timeout": 10})
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            transaction = connection.begin()
            try:
                connection.execute(text("SET TRANSACTION READ ONLY"))
                rows = [dict(row._mapping) for row in connection.execute(text(MARKET_SQL))]
            finally:
                transaction.rollback()
    finally:
        engine.dispose()
    if not rows or {row["symbol"] for row in rows} != {"SPY", "EFA", "EEM"}:
        raise ValueError("owner market extract is incomplete")
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=("symbol", "date", "close_tr", "source", "source_row_count"), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def csv_sanity(body: bytes, date_field: str, value_field: str) -> dict[str, object]:
    rows = list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))
    valid = [row for row in rows if row.get(value_field) not in (None, "", ".")]
    values = [float(row[value_field]) for row in valid]
    return {
        "observations": len(valid),
        "first": [[row[date_field], row[value_field]] for row in valid[:3]],
        "last": [[row[date_field], row[value_field]] for row in valid[-3:]],
        "minimum": min(values), "maximum": max(values),
        "negative": sum(value < 0 for value in values),
        "zero": sum(value == 0 for value in values),
        "positive": sum(value > 0 for value in values),
    }


def main() -> int:
    if OUTPUT.exists() or RECEIPT.exists():
        raise FileExistsError("Program A v2 source acquisition is write-once")
    payloads = {
        "owner-equity-total-return.csv": market_extract(),
        "euro-nominal-10y.csv": fetch(URLS["euro_nominal_10y"]),
        "euro-hicp.csv": fetch(URLS["euro_hicp"]),
        "ecb-spf.zip": fetch(URLS["ecb_spf"]),
    }
    OUTPUT.mkdir(mode=0o700, parents=True)
    for name, body in payloads.items():
        path = OUTPUT / name
        path.write_bytes(body)
        path.chmod(0o600)
    market_rows = list(csv.DictReader(io.StringIO(payloads["owner-equity-total-return.csv"].decode())))
    market_coverage = {}
    for symbol in ("SPY", "EFA", "EEM"):
        rows = [row for row in market_rows if row["symbol"] == symbol]
        market_coverage[symbol] = {"rows": len(rows), "first": rows[0]["date"], "last": rows[-1]["date"]}
    receipt = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_era_source_acquisition_receipt_v2",
        "status": "COMPLETE",
        "bindings": {name: {"sha256": sha(body), "bytes": len(body)} for name, body in payloads.items()},
        "market_coverage": market_coverage,
        "content_sanity": {
            "euro_nominal_10y": csv_sanity(payloads["euro-nominal-10y.csv"], "observation_date", "IRLTLT01EZM156N"),
            "euro_hicp": csv_sanity(payloads["euro-hicp.csv"], "TIME_PERIOD", "OBS_VALUE"),
        },
        "source_urls": URLS,
        "controls": {"database_read_only": True, "database_writes": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
