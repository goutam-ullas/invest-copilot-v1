#!/usr/bin/env python3
"""Create one immutable, owner-private proxy evidence extract from Neon."""

from __future__ import annotations

import hashlib
import csv
import io
import json
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy.pre_inception_proxy_evidence import (  # noqa: E402
    ECB_SERIES,
    canonical_csv_bytes,
    canonical_json_bytes,
    coverage,
    sha256_bytes,
    publish_private_directory,
    validate_macro_rows,
    validate_market_rows,
    write_once,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
CONTRACT = REPO_ROOT / "docs/fund/pre-inception-proxy-contract-v1-2026-08-10.json"
CONTRACT_SHA256 = "42838053be5c23aec70989ba8ac5d80d822a1c8466da3331790a7d40aa2c1f1d"
ENV_FILE = REPO_ROOT / "services/.env"
PRIVATE_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-proxies/evidence-v1"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/pre-inception-proxy-evidence-v1-public-receipt-2026-08-10.json"
TERMINAL_STATE = REPO_ROOT / "docs/fund/pre-inception-proxy-evidence-v1-terminal-state-2026-08-10.json"
EXPECTED_DATABASE_IDENTITY_SHA256 = "01d2c182b94357abd23f1ea1a215660a40bc86562925734b9783bf3d96c8ce43"
EXPECTED_DATABASE_HOST_SHA256 = "39974884fbdf4aaf326153702bcd6bb6d068a4871e4ceb81194dd496da0376b5"
MAX_MARKET_ROWS = 6000
MAX_MACRO_ROWS = 2000
MAX_EXTRACT_BYTES = 5_000_000

MARKET_QUERY = """
WITH raw AS (
  SELECT UPPER(symbol) AS symbol, (ts AT TIME ZONE 'UTC')::date AS ts, close_tr, LOWER(source) AS source
  FROM market_price_daily
  WHERE LOWER(source) = 'yfinance'
    AND UPPER(symbol) IN ('SPY','EFA','EEM','GLD')
    AND close_tr IS NOT NULL
    AND (ts AT TIME ZONE 'UTC')::date >= DATE '2007-08-01'
    AND (ts AT TIME ZONE 'UTC')::date < CASE WHEN UPPER(symbol) = 'GLD' THEN DATE '2011-05-01' ELSE DATE '2011-06-01' END
)
SELECT symbol, ts,
       CASE WHEN COUNT(DISTINCT close_tr) = 1 AND MAX(octet_length(close_tr::text)) <= 64
            THEN MIN(close_tr)::text ELSE '__CONFLICT_OR_OVERSIZE__' END AS close_tr,
       CASE WHEN COUNT(DISTINCT source) = 1 AND MAX(octet_length(source)) <= 32
            THEN MIN(source) ELSE '__CONFLICT_OR_OVERSIZE__' END AS source,
       COUNT(*) AS source_row_count
FROM raw
GROUP BY symbol, ts
ORDER BY symbol, ts
LIMIT 6000
""".strip()

MACRO_QUERY = """
SELECT
  CASE WHEN octet_length(research_profile_id) <= 64 THEN research_profile_id ELSE '__OVERSIZE__' END AS research_profile_id,
  CASE WHEN octet_length(source_registry_hash) <= 64 THEN source_registry_hash ELSE '__OVERSIZE__' END AS source_registry_hash,
  CASE WHEN octet_length(source_id) <= 64 THEN source_id ELSE '__OVERSIZE__' END AS source_id,
  CASE WHEN octet_length(series_id) <= 64 THEN series_id ELSE '__OVERSIZE__' END AS series_id,
  CASE WHEN octet_length(observation_date) <= 16 THEN observation_date ELSE '__OVERSIZE__' END AS observation_date,
  available_at, retrieved_at,
  CASE WHEN octet_length(release_id) <= 128 THEN release_id ELSE '__OVERSIZE__' END AS release_id,
  CASE WHEN octet_length(revision_id) <= 128 THEN revision_id ELSE '__OVERSIZE__' END AS revision_id,
  CASE WHEN octet_length(value::text) <= 64 THEN value::text ELSE '__OVERSIZE__' END AS value,
  CASE WHEN octet_length(source_payload_hash) <= 64 THEN source_payload_hash ELSE '__OVERSIZE__' END AS source_payload_hash
FROM fund_macro_source_vintages
WHERE research_profile_id = 'account_independent_v1'
  AND source_id = 'ecb_data_portal'
  AND series_id IN ('IRS.M.DE.L.L40.CI.0000.EUR.N.Z','IRS.M.IT.L.L40.CI.0000.EUR.N.Z','IRS.M.NL.L.L40.CI.0000.EUR.N.Z')
  AND observation_date >= '2007-08-01'
  AND observation_date <= '2009-04-30'
ORDER BY series_id, observation_date, available_at, retrieved_at, release_id,
         revision_id, source_registry_hash, source_payload_hash
LIMIT 2000
""".strip()

MARKET_FIELDS = ("symbol", "ts", "close_tr", "source", "source_row_count")
MACRO_FIELDS = (
    "research_profile_id", "source_registry_hash", "source_id", "series_id",
    "observation_date", "available_at", "retrieved_at", "release_id",
    "revision_id", "value", "source_payload_hash",
)


def read_database_url(env_file: Path) -> str:
    selected: dict[str, str] = {}
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if key not in {"DATABASE_URL", "NEON_CONN_STR"}:
            continue
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if value:
            selected[key] = value
    database_url = selected.get("DATABASE_URL") or selected.get("NEON_CONN_STR")
    if not database_url:
        raise ValueError("database URL is unavailable")
    parsed = urlsplit(database_url)
    query_pairs = sorted(parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True))
    allowed = [
        [("sslmode", "require")], [("sslmode", "verify-full")],
        [("channel_binding", "require"), ("sslmode", "require")],
        [("channel_binding", "require"), ("sslmode", "verify-full")],
    ]
    host_hash = sha256_bytes((parsed.hostname or "").encode("ascii"))
    if parsed.scheme not in {"postgres", "postgresql"} or query_pairs not in allowed or host_hash != EXPECTED_DATABASE_HOST_SHA256:
        raise ValueError("database URL violates the fixed Neon/TLS boundary")
    authenticated_query = [
        (key, "verify-full" if key == "sslmode" else value)
        for key, value in query_pairs
    ]
    authenticated_query.append(("sslrootcert", "system"))
    authenticated_query.sort()
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(authenticated_query), parsed.fragment))


def public_receipt(private: dict[str, object], private_receipt_bytes: bytes) -> dict[str, object]:
    transaction = private["transaction"]
    assert isinstance(transaction, dict)
    return {
        "schema_version": "1.0",
        "artifact": "pre_inception_proxy_evidence_v1_public_receipt",
        "contract_sha256": CONTRACT_SHA256,
        "private_receipt_sha256": sha256_bytes(private_receipt_bytes),
        "market_extract_sha256": private["market_extract_sha256"],
        "macro_extract_sha256": private["macro_extract_sha256"],
        "market_coverage": private["market_coverage"],
        "macro_coverage": private["macro_coverage"],
        "macro_source_registry_hashes": private["macro_source_registry_hashes"],
        "database_identity_sha256": transaction["database_identity_sha256"],
        "transaction_evidence_sha256": sha256_bytes(canonical_json_bytes(transaction)),
        "contains_economic_values": False,
        "authority": {"research_evidence": True, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }


def finish_publication_from_private() -> int:
    receipt_path = PRIVATE_ROOT / "evidence-receipt.json"
    market_path = PRIVATE_ROOT / "market-total-return-extract.csv"
    macro_path = PRIVATE_ROOT / "ecb-yield-vintage-extract.csv"
    private_bytes = receipt_path.read_bytes()
    private = json.loads(private_bytes)
    market_bytes = market_path.read_bytes()
    macro_bytes = macro_path.read_bytes()
    if sha256_bytes(market_bytes) != private.get("market_extract_sha256") or sha256_bytes(macro_bytes) != private.get("macro_extract_sha256"):
        raise ValueError("recoverable private bundle hash mismatch")
    expected_top_level = {
        "schema_version", "artifact", "contract_sha256", "market_query_sha256",
        "macro_query_sha256", "market_extract_sha256", "macro_extract_sha256",
        "market_coverage", "macro_coverage", "macro_source_registry_hashes",
        "transaction", "contains_private_economic_values",
        "database_transaction_rolled_back", "provider_calls", "database_writes",
    }
    if set(private) != expected_top_level or private.get("schema_version") != "1.0" or private.get("artifact") != "pre_inception_proxy_private_evidence_v1":
        raise ValueError("private receipt schema differs")
    if private.get("contract_sha256") != CONTRACT_SHA256 or private.get("market_query_sha256") != sha256_bytes(MARKET_QUERY.encode("utf-8")) or private.get("macro_query_sha256") != sha256_bytes(MACRO_QUERY.encode("utf-8")):
        raise ValueError("private receipt contract or query binding differs")
    transaction = private.get("transaction")
    if not isinstance(transaction, dict) or transaction.get("isolation") != "repeatable read" or transaction.get("read_only") != "on" or transaction.get("timezone") != "UTC" or transaction.get("database_identity_sha256") != EXPECTED_DATABASE_IDENTITY_SHA256:
        raise ValueError("private receipt transaction identity differs")
    if private.get("contains_private_economic_values") is not True or private.get("database_transaction_rolled_back") is not True or private.get("provider_calls") is not False or private.get("database_writes") is not False:
        raise ValueError("private receipt controls differ")
    market_rows = validate_market_rows(csv.DictReader(io.StringIO(market_bytes.decode("utf-8"))))
    macro_rows = validate_macro_rows(csv.DictReader(io.StringIO(macro_bytes.decode("utf-8"))))
    if private.get("market_coverage") != coverage(market_rows, "symbol", "ts") or private.get("macro_coverage") != coverage(macro_rows, "series_id", "observation_date"):
        raise ValueError("private receipt coverage differs")
    registry_hashes = {
        series: sorted({str(row["source_registry_hash"]) for row in macro_rows if row["series_id"] == series})
        for series in ECB_SERIES
    }
    if private.get("macro_source_registry_hashes") != registry_hashes:
        raise ValueError("private receipt registry bindings differ")
    public = public_receipt(private, private_bytes)
    public_bytes = json.dumps(public, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    if PUBLIC_RECEIPT.exists():
        if PUBLIC_RECEIPT.read_bytes() != public_bytes:
            raise ValueError("existing public receipt differs")
    else:
        write_once(PUBLIC_RECEIPT, public_bytes)
    terminal = {
        "schema_version": "1.0", "artifact": "pre_inception_proxy_evidence_v1_terminal_state",
        "state": "COMPLETED", "public_receipt_sha256": sha256_bytes(public_bytes),
        "private_receipt_sha256": sha256_bytes(private_bytes),
        "allocation": False, "deployment": False, "orders": False, "trades": False,
    }
    terminal_bytes = json.dumps(terminal, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    if TERMINAL_STATE.exists():
        raise FileExistsError("evidence extraction is already complete")
    write_once(TERMINAL_STATE, terminal_bytes)
    print(json.dumps(public, indent=2, sort_keys=True))
    return 0


def main() -> int:
    if hashlib.sha256(CONTRACT.read_bytes()).hexdigest() != CONTRACT_SHA256:
        raise ValueError("proxy contract hash differs")
    if TERMINAL_STATE.exists():
        raise FileExistsError("evidence extraction is already complete")
    if PRIVATE_ROOT.exists():
        return finish_publication_from_private()
    if PUBLIC_RECEIPT.exists():
        raise ValueError("public receipt exists without a recoverable private bundle")
    database_url = read_database_url(ENV_FILE)
    engine = create_engine(database_url, pool_pre_ping=False, connect_args={"connect_timeout": 10})
    transaction_evidence: dict[str, str] = {}
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            transaction = connection.begin()
            try:
                connection.execute(text("SET TRANSACTION READ ONLY"))
                connection.execute(text("SET LOCAL statement_timeout = '30000ms'"))
                connection.execute(text("SET LOCAL TIME ZONE 'UTC'"))
                isolation = str(connection.execute(text("SHOW transaction_isolation")).scalar_one()).casefold()
                read_only = str(connection.execute(text("SHOW transaction_read_only")).scalar_one()).casefold()
                timezone = str(connection.execute(text("SHOW timezone")).scalar_one())
                snapshot = str(connection.execute(text("SELECT txid_current_snapshot()::text")).scalar_one())
                identity = dict(connection.execute(text("SELECT current_database() AS db, current_user AS usr")).mappings().one())
                identity_sha = sha256_bytes(canonical_json_bytes(identity))
                if isolation != "repeatable read" or read_only not in {"on", "true"}:
                    raise ValueError("database transaction is not repeatable-read read-only")
                if timezone != "UTC":
                    raise ValueError("database transaction timezone is not UTC")
                if identity_sha != EXPECTED_DATABASE_IDENTITY_SHA256:
                    raise ValueError("database identity differs")
                market = validate_market_rows(connection.execute(text(MARKET_QUERY)).mappings().all())
                macro = validate_macro_rows(connection.execute(text(MACRO_QUERY)).mappings().all())
                if len(market) >= MAX_MARKET_ROWS or len(macro) >= MAX_MACRO_ROWS:
                    raise ValueError("extract reached its hard row ceiling")
                transaction_evidence = {
                    "isolation": isolation,
                    "read_only": "on",
                    "timezone": timezone,
                    "snapshot_identity_sha256": sha256_bytes(snapshot.encode("ascii")),
                    "database_identity_sha256": identity_sha,
                }
            finally:
                transaction.rollback()
    finally:
        engine.dispose()

    market_bytes = canonical_csv_bytes(market, MARKET_FIELDS)
    macro_bytes = canonical_csv_bytes(macro, MACRO_FIELDS)
    if len(market_bytes) > MAX_EXTRACT_BYTES or len(macro_bytes) > MAX_EXTRACT_BYTES:
        raise ValueError("extract reached its hard byte ceiling")
    registry_hashes = {
        series: sorted({str(row["source_registry_hash"]) for row in macro if row["series_id"] == series})
        for series in ECB_SERIES
    }
    private_receipt = {
        "schema_version": "1.0",
        "artifact": "pre_inception_proxy_private_evidence_v1",
        "contract_sha256": CONTRACT_SHA256,
        "market_query_sha256": sha256_bytes(MARKET_QUERY.encode("utf-8")),
        "macro_query_sha256": sha256_bytes(MACRO_QUERY.encode("utf-8")),
        "market_extract_sha256": sha256_bytes(market_bytes),
        "macro_extract_sha256": sha256_bytes(macro_bytes),
        "market_coverage": coverage(market, "symbol", "ts"),
        "macro_coverage": coverage(macro, "series_id", "observation_date"),
        "macro_source_registry_hashes": registry_hashes,
        "transaction": transaction_evidence,
        "contains_private_economic_values": True,
        "database_transaction_rolled_back": True,
        "provider_calls": False,
        "database_writes": False,
    }
    private_receipt_bytes = canonical_json_bytes(private_receipt) + b"\n"
    publish_private_directory(PRIVATE_ROOT, {
        "market-total-return-extract.csv": market_bytes,
        "ecb-yield-vintage-extract.csv": macro_bytes,
        "evidence-receipt.json": private_receipt_bytes,
    })
    return finish_publication_from_private()


if __name__ == "__main__":
    raise SystemExit(main())
