#!/usr/bin/env python3
"""Export the exact D5 sealed evidence through one read-only database snapshot."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy.d5_sealed_evidence_export import (  # noqa: E402
    MARK_FIELDS,
    MAX_FILE_BYTES,
    POSITION_FIELDS,
    QV_SERIES_FIELDS,
    SEAL_FIELDS,
    canonical_json_bytes,
    canonical_jsonl_bytes,
    group_counts,
    public_receipt,
    sha256_bytes,
    validate_private_receipt,
    validate_marks,
    validate_positions,
    validate_qv_series,
    validate_relationships,
    validate_seals,
)
from app.fund_policy.pre_inception_proxy_evidence import (  # noqa: E402
    publish_private_directory,
    write_once,
)
from scripts.extract_pre_inception_proxy_evidence import (  # noqa: E402
    EXPECTED_DATABASE_IDENTITY_SHA256,
    read_database_url,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = REPO_ROOT / "services/.env"
PRIVATE_ROOT = (
    REPO_ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d5-claude-sealed-evidence-v1"
)
PUBLIC_RECEIPT = (
    REPO_ROOT / "docs/fund/d5-claude-sealed-evidence-v1-public-receipt-2026-08-14.json"
)

POSITION_QUERY = """
SELECT id, anchor_date, model_version, book_type, symbol, region, weight, sector,
       realized_365d, scored_at, created_at
FROM paper_book_positions
WHERE (model_version = 'macro_revision:v1' AND book_type = 'macro_revision')
   OR (model_version = 'futures_tsmom:v1' AND book_type = 'futures_trend')
   OR (model_version = 'long_vol_tail_mt:v1' AND book_type = 'long_vol_tail_mt')
   OR (model_version = 'qv_factor:v1' AND book_type = 'qv_factor')
ORDER BY model_version, book_type, anchor_date, region, symbol, id
LIMIT 50000
""".strip()

SEAL_QUERY = """
SELECT ledger, anchor_date, model_version, scope, committed_digest, n_rows,
       committed_at, universe_id, universe_sha, readout_rule
FROM ledger_seal_commitments
WHERE ledger = 'paper_book' AND (
      (model_version = 'macro_revision:v1' AND scope = 'macro_revision')
   OR (model_version = 'futures_tsmom:v1' AND scope = 'futures_trend')
   OR (model_version = 'long_vol_tail_mt:v1' AND scope = 'long_vol_tail_mt')
   OR (model_version = 'qv_factor:v1' AND scope = 'qv_factor'))
ORDER BY model_version, scope, anchor_date
LIMIT 1000
""".strip()

MARK_QUERY = """
SELECT id, model_version, book_type, anchor_date, mark_date, region, book_return,
       benchmark_return, active_return, n_positions, n_priced, priced_weight, created_at
FROM paper_book_daily_marks
WHERE (model_version = 'macro_revision:v1' AND book_type = 'macro_revision')
   OR (model_version = 'futures_tsmom:v1' AND book_type = 'futures_trend')
   OR (model_version = 'long_vol_tail_mt:v1' AND book_type = 'long_vol_tail_mt')
   OR (model_version = 'qv_factor:v1' AND book_type = 'qv_factor')
ORDER BY model_version, book_type, anchor_date, mark_date, region, id
LIMIT 10000
""".strip()

QV_SERIES_QUERY = """
SELECT model_version, region, ym, net_return, created_at
FROM factor_pod_series
WHERE model_version IN (
  'qv_factor:v1', 'qv_factor:v1r2', 'qv_factor:v1r3_b00',
  'qv_factor:v1r3_b05', 'qv_factor:v1r3_b10', 'qv_factor:v1r3_b20',
  'qv_factor:v1r4_ftd', 'qv_factor:v2', 'qv_factor:v2r2',
  'qv_factor:v5_f9f12')
ORDER BY model_version, region, ym
LIMIT 5000
""".strip()

QUERIES = {
    "sealed_positions": POSITION_QUERY,
    "seal_commitments": SEAL_QUERY,
    "daily_marks": MARK_QUERY,
    "qv_factor_series": QV_SERIES_QUERY,
}
PRIVATE_FILES = {
    "sealed_positions": "sealed-positions.jsonl",
    "seal_commitments": "seal-commitments.jsonl",
    "daily_marks": "daily-marks.jsonl",
    "qv_factor_series": "qv-factor-series.jsonl",
}


def _validated_rows(raw: dict[str, list[dict]]) -> dict[str, list[dict]]:
    output = {
        "sealed_positions": validate_positions(raw["sealed_positions"]),
        "seal_commitments": validate_seals(raw["seal_commitments"]),
        "daily_marks": validate_marks(raw["daily_marks"]),
        "qv_factor_series": validate_qv_series(raw["qv_factor_series"]),
    }
    validate_relationships(
        output["sealed_positions"], output["seal_commitments"], output["daily_marks"]
    )
    return output


def _extract_metadata(name: str, rows: list[dict], payload: bytes) -> dict:
    if len(payload) > MAX_FILE_BYTES:
        raise ValueError(f"{name} export reached its hard byte ceiling")
    group_fields = {
        "sealed_positions": ("model_version", "book_type"),
        "seal_commitments": ("model_version", "scope"),
        "daily_marks": ("model_version", "book_type"),
        "qv_factor_series": ("model_version",),
    }[name]
    fields = {
        "sealed_positions": POSITION_FIELDS,
        "seal_commitments": SEAL_FIELDS,
        "daily_marks": MARK_FIELDS,
        "qv_factor_series": QV_SERIES_FIELDS,
    }[name]
    return {
        "file": PRIVATE_FILES[name],
        "sha256": sha256_bytes(payload),
        "row_count": len(rows),
        "group_counts": group_counts(rows, group_fields),
        "fields": list(fields),
    }


def _finish_from_private() -> dict:
    receipt_path = PRIVATE_ROOT / "private-receipt.json"
    private_bytes = receipt_path.read_bytes()
    private = json.loads(private_bytes)
    expected_query_hashes = {
        name: sha256_bytes(query.encode("utf-8")) for name, query in sorted(QUERIES.items())
    }
    validate_private_receipt(
        private,
        expected_database_identity_sha256=EXPECTED_DATABASE_IDENTITY_SHA256,
        expected_query_hashes=expected_query_hashes,
    )
    if set(private.get("extracts", {})) != set(PRIVATE_FILES):
        raise ValueError("private receipt extract set differs")
    raw: dict[str, list[dict]] = {}
    payloads: dict[str, bytes] = {}
    for name, filename in PRIVATE_FILES.items():
        payload = (PRIVATE_ROOT / filename).read_bytes()
        payloads[name] = payload
        item = private["extracts"][name]
        if item.get("file") != filename:
            raise ValueError("private evidence filename differs")
        if set(item) != {"file", "sha256", "row_count", "group_counts", "fields"}:
            raise ValueError("private extract metadata schema differs")
        if sha256_bytes(payload) != item["sha256"]:
            raise ValueError("private evidence file hash differs")
        raw[name] = [json.loads(line) for line in payload.splitlines() if line]
    rows = _validated_rows(raw)
    for name in rows:
        expected_metadata = _extract_metadata(name, rows[name], payloads[name])
        if private["extracts"][name] != expected_metadata:
            raise ValueError("private extract metadata differs from validated evidence")
    public = public_receipt(private, private_bytes)
    public_bytes = json.dumps(public, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    if PUBLIC_RECEIPT.exists():
        if PUBLIC_RECEIPT.read_bytes() != public_bytes:
            raise ValueError("existing public receipt differs")
    else:
        write_once(PUBLIC_RECEIPT, public_bytes)
    return public


def main() -> int:
    if PRIVATE_ROOT.exists():
        public = _finish_from_private()
        print(json.dumps(public, indent=2, sort_keys=True))
        return 0
    if PUBLIC_RECEIPT.exists():
        raise ValueError("public receipt exists without its private evidence bundle")

    database_url = read_database_url(ENV_FILE)
    engine = create_engine(database_url, pool_pre_ping=False, connect_args={"connect_timeout": 10})
    raw: dict[str, list[dict]] = {}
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
                timezone_name = str(connection.execute(text("SHOW timezone")).scalar_one())
                snapshot = str(connection.execute(text("SELECT txid_current_snapshot()::text")).scalar_one())
                identity = dict(connection.execute(text(
                    "SELECT current_database() AS db, current_user AS usr"
                )).mappings().one())
                identity_sha = sha256_bytes(canonical_json_bytes(identity))
                if isolation != "repeatable read" or read_only not in {"on", "true"}:
                    raise ValueError("database transaction is not repeatable-read read-only")
                if timezone_name != "UTC" or identity_sha != EXPECTED_DATABASE_IDENTITY_SHA256:
                    raise ValueError("database identity or timezone differs")
                for name, query in QUERIES.items():
                    raw[name] = [dict(row) for row in connection.execute(text(query)).mappings().all()]
                transaction_evidence = {
                    "isolation": isolation,
                    "read_only": "on",
                    "timezone": timezone_name,
                    "snapshot_identity_sha256": sha256_bytes(snapshot.encode("ascii")),
                    "database_identity_sha256": identity_sha,
                }
            finally:
                transaction.rollback()
    finally:
        engine.dispose()

    rows = _validated_rows(raw)
    payloads = {name: canonical_jsonl_bytes(value) for name, value in rows.items()}
    extracts = {
        name: _extract_metadata(name, rows[name], payloads[name]) for name in sorted(rows)
    }
    private_receipt = {
        "schema_version": "1.0",
        "artifact": "d5_claude_sealed_evidence_v1_private_receipt",
        "as_of_date": "2026-08-14",
        "queries": {name: sha256_bytes(query.encode("utf-8")) for name, query in sorted(QUERIES.items())},
        "extracts": extracts,
        "transaction": transaction_evidence,
        "contains_private_economic_values": True,
        "database_transaction_rolled_back": True,
        "database_writes": False,
        "provider_calls": False,
        "historical_rerun": False,
        "outcome_calculation": False,
    }
    private_bytes = canonical_json_bytes(private_receipt) + b"\n"
    files = {PRIVATE_FILES[name]: payload for name, payload in payloads.items()}
    files["private-receipt.json"] = private_bytes
    publish_private_directory(PRIVATE_ROOT, files)
    public = _finish_from_private()
    print(json.dumps(public, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
