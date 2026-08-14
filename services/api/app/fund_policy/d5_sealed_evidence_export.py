"""Bounded validation and serialization for the D5 sealed-evidence export."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Iterable, Mapping, Sequence


BOOK_PAIRS = (
    ("macro_revision:v1", "macro_revision"),
    ("futures_tsmom:v1", "futures_trend"),
    ("long_vol_tail_mt:v1", "long_vol_tail_mt"),
    ("qv_factor:v1", "qv_factor"),
)

QV_SERIES_MODELS = (
    "qv_factor:v1",
    "qv_factor:v1r2",
    "qv_factor:v1r3_b00",
    "qv_factor:v1r3_b05",
    "qv_factor:v1r3_b10",
    "qv_factor:v1r3_b20",
    "qv_factor:v1r4_ftd",
    "qv_factor:v2",
    "qv_factor:v2r2",
    "qv_factor:v5_f9f12",
)

POSITION_FIELDS = (
    "id", "anchor_date", "model_version", "book_type", "symbol", "region",
    "weight", "sector", "realized_365d", "scored_at", "created_at",
)
SEAL_FIELDS = (
    "ledger", "anchor_date", "model_version", "scope", "committed_digest",
    "n_rows", "committed_at", "universe_id", "universe_sha", "readout_rule",
)
MARK_FIELDS = (
    "id", "model_version", "book_type", "anchor_date", "mark_date", "region",
    "book_return", "benchmark_return", "active_return", "n_positions",
    "n_priced", "priced_weight", "created_at",
)
QV_SERIES_FIELDS = ("model_version", "region", "ym", "net_return", "created_at")

MAX_ROWS = {
    "sealed_positions": 50_000,
    "seal_commitments": 1_000,
    "daily_marks": 10_000,
    "qv_factor_series": 5_000,
}
MAX_FILE_BYTES = 25_000_000


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")


def _normalize(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("database timestamp must be timezone-aware")
        return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("numeric evidence must be finite")
        return value
    raise TypeError(f"unsupported evidence value type: {type(value).__name__}")


def normalize_rows(rows: Iterable[Mapping[str, Any]], fields: Sequence[str]) -> list[dict[str, Any]]:
    expected = set(fields)
    output = []
    for original in rows:
        if set(original) != expected:
            raise ValueError("database evidence columns differ from the fixed schema")
        output.append({field: _normalize(original[field]) for field in fields})
    return output


def canonical_jsonl_bytes(rows: Sequence[Mapping[str, Any]]) -> bytes:
    if not rows:
        return b""
    return b"".join(canonical_json_bytes(dict(row)) + b"\n" for row in rows)


def _require_date(value: Any, field: str) -> str:
    text = str(value)
    try:
        date.fromisoformat(text[:10])
    except ValueError as exc:
        raise ValueError(f"{field} is not an ISO date") from exc
    return text


def _require_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 256:
        raise ValueError(f"{field} is missing or oversized")
    return value


def _require_sha(value: Any, field: str) -> str:
    text = _require_text(value, field)
    if len(text) != 64 or any(ch not in "0123456789abcdef" for ch in text):
        raise ValueError(f"{field} is not lowercase SHA-256 text")
    return text


def _book_pair(row: Mapping[str, Any], scope_field: str = "book_type") -> tuple[str, str]:
    return str(row["model_version"]), str(row[scope_field])


def validate_positions(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    output = normalize_rows(rows, POSITION_FIELDS)
    if not output or len(output) >= MAX_ROWS["sealed_positions"]:
        raise ValueError("sealed-position extract is empty or reached its hard row ceiling")
    seen_ids: set[int] = set()
    seen_keys: set[tuple[str, str, str, str, str]] = set()
    groups: set[tuple[str, str]] = set()
    for row in output:
        pair = _book_pair(row)
        if pair not in BOOK_PAIRS:
            raise ValueError("sealed-position extract escaped the fixed book allowlist")
        groups.add(pair)
        row_id = int(row["id"])
        key = (
            _require_date(row["anchor_date"], "anchor_date"), pair[0], pair[1],
            _require_text(row["symbol"], "symbol"), _require_text(row["region"], "region"),
        )
        if row_id in seen_ids or key in seen_keys:
            raise ValueError("sealed-position extract contains a duplicate identity")
        if row["weight"] is None or not math.isfinite(float(row["weight"])):
            raise ValueError("sealed position has no finite weight")
        if row["realized_365d"] is not None and not math.isfinite(float(row["realized_365d"])):
            raise ValueError("sealed position has a non-finite outcome")
        seen_ids.add(row_id)
        seen_keys.add(key)
    if groups != set(BOOK_PAIRS):
        raise ValueError("sealed-position extract is missing a required book family")
    return sorted(output, key=lambda r: (
        str(r["model_version"]), str(r["book_type"]), str(r["anchor_date"]),
        str(r["region"]), str(r["symbol"]), int(r["id"]),
    ))


def validate_seals(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    output = normalize_rows(rows, SEAL_FIELDS)
    if not output or len(output) >= MAX_ROWS["seal_commitments"]:
        raise ValueError("seal extract is empty or reached its hard row ceiling")
    seen: set[tuple[str, str, str, str]] = set()
    groups: set[tuple[str, str]] = set()
    for row in output:
        if row["ledger"] != "paper_book":
            raise ValueError("seal extract contains a non-book ledger")
        pair = _book_pair(row, "scope")
        if pair not in BOOK_PAIRS:
            raise ValueError("seal extract escaped the fixed book allowlist")
        groups.add(pair)
        key = ("paper_book", _require_date(row["anchor_date"], "anchor_date"), pair[0], pair[1])
        if key in seen:
            raise ValueError("seal extract contains a duplicate identity")
        _require_sha(row["committed_digest"], "committed_digest")
        if int(row["n_rows"]) < 1:
            raise ValueError("seal row count must be positive")
        if row["universe_sha"] is not None:
            _require_sha(row["universe_sha"], "universe_sha")
        seen.add(key)
    if groups != set(BOOK_PAIRS):
        raise ValueError("seal extract is missing a required book family")
    return sorted(output, key=lambda r: (
        str(r["model_version"]), str(r["scope"]), str(r["anchor_date"]),
    ))


def validate_marks(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    output = normalize_rows(rows, MARK_FIELDS)
    if len(output) >= MAX_ROWS["daily_marks"]:
        raise ValueError("mark extract reached its hard row ceiling")
    seen: set[tuple[str, str, str, str, str]] = set()
    for row in output:
        pair = _book_pair(row)
        if pair not in BOOK_PAIRS:
            raise ValueError("mark extract escaped the fixed book allowlist")
        key = (
            pair[0], pair[1], _require_date(row["anchor_date"], "anchor_date"),
            _require_date(row["mark_date"], "mark_date"), _require_text(row["region"], "region"),
        )
        if key in seen:
            raise ValueError("mark extract contains a duplicate identity")
        for field in ("book_return", "benchmark_return", "active_return", "priced_weight"):
            if row[field] is not None and not math.isfinite(float(row[field])):
                raise ValueError("mark extract contains a non-finite value")
        seen.add(key)
    return sorted(output, key=lambda r: (
        str(r["model_version"]), str(r["book_type"]), str(r["anchor_date"]),
        str(r["mark_date"]), str(r["region"]), int(r["id"]),
    ))


def validate_qv_series(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    output = normalize_rows(rows, QV_SERIES_FIELDS)
    if not output or len(output) >= MAX_ROWS["qv_factor_series"]:
        raise ValueError("QV series extract is empty or reached its hard row ceiling")
    seen: set[tuple[str, str, str]] = set()
    models: set[str] = set()
    for row in output:
        model = str(row["model_version"])
        if model not in QV_SERIES_MODELS:
            raise ValueError("QV series extract escaped the fixed model allowlist")
        key = (model, _require_text(row["region"], "region"), _require_text(row["ym"], "ym"))
        if key in seen:
            raise ValueError("QV series extract contains a duplicate identity")
        if row["net_return"] is None or not math.isfinite(float(row["net_return"])):
            raise ValueError("QV series row has no finite net return")
        seen.add(key)
        models.add(model)
    if models != set(QV_SERIES_MODELS):
        raise ValueError("QV series extract is missing a required historical variant")
    return sorted(output, key=lambda r: (
        str(r["model_version"]), str(r["region"]), str(r["ym"]),
    ))


def book_digest(rows: Sequence[Mapping[str, Any]]) -> str:
    digest = hashlib.sha256()
    for row in sorted(rows, key=lambda r: str(r["symbol"])):
        weight = "" if row["weight"] is None else f"{float(row['weight']):.6f}"
        digest.update((
            f"{row['symbol']}|{row['region'] or ''}|{row['anchor_date']}|"
            f"{row['model_version']}|{row['book_type']}|{weight}\n"
        ).encode("utf-8"))
    return digest.hexdigest()


def validate_relationships(
    positions: Sequence[Mapping[str, Any]],
    seals: Sequence[Mapping[str, Any]],
    marks: Sequence[Mapping[str, Any]],
) -> None:
    grouped: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for row in positions:
        key = (str(row["model_version"]), str(row["book_type"]), str(row["anchor_date"]))
        grouped.setdefault(key, []).append(row)
    sealed_keys: set[tuple[str, str, str]] = set()
    for seal in seals:
        key = (str(seal["model_version"]), str(seal["scope"]), str(seal["anchor_date"]))
        rows = grouped.get(key)
        if rows is None:
            raise ValueError("seal has no matching exported positions")
        if int(seal["n_rows"]) != len(rows):
            raise ValueError("seal row count differs from exported positions")
        if str(seal["committed_digest"]) != book_digest(rows):
            raise ValueError("seal digest differs from exported positions")
        sealed_keys.add(key)
    if sealed_keys != set(grouped):
        raise ValueError("exported position anchor lacks a write-once commitment")
    for mark in marks:
        key = (str(mark["model_version"]), str(mark["book_type"]), str(mark["anchor_date"]))
        if key not in sealed_keys:
            raise ValueError("mark has no matching exported seal")


def group_counts(rows: Sequence[Mapping[str, Any]], fields: Sequence[str]) -> dict[str, int]:
    counts = Counter("|".join(str(row[field]) for field in fields) for row in rows)
    return dict(sorted(counts.items()))


def validate_private_receipt(
    private: Mapping[str, Any],
    *,
    expected_database_identity_sha256: str,
    expected_query_hashes: Mapping[str, str],
) -> None:
    if private.get("schema_version") != "1.0":
        raise ValueError("private receipt schema version differs")
    if private.get("artifact") != "d5_claude_sealed_evidence_v1_private_receipt":
        raise ValueError("private receipt identity differs")
    if private.get("as_of_date") != "2026-08-14":
        raise ValueError("private receipt date differs")
    required_flags = {
        "contains_private_economic_values": True,
        "database_transaction_rolled_back": True,
        "database_writes": False,
        "provider_calls": False,
        "historical_rerun": False,
        "outcome_calculation": False,
    }
    for field, expected in required_flags.items():
        if private.get(field) is not expected:
            raise ValueError(f"private receipt {field} claim differs")
    if private.get("queries") != dict(sorted(expected_query_hashes.items())):
        raise ValueError("private receipt query hashes differ")
    transaction = private.get("transaction")
    if not isinstance(transaction, Mapping):
        raise ValueError("private receipt transaction evidence is missing")
    if set(transaction) != {
        "isolation", "read_only", "timezone", "snapshot_identity_sha256",
        "database_identity_sha256",
    }:
        raise ValueError("private receipt transaction evidence schema differs")
    if transaction.get("isolation") != "repeatable read":
        raise ValueError("private receipt isolation differs")
    if transaction.get("read_only") != "on" or transaction.get("timezone") != "UTC":
        raise ValueError("private receipt transaction controls differ")
    if transaction.get("database_identity_sha256") != expected_database_identity_sha256:
        raise ValueError("private receipt database identity differs")
    _require_sha(transaction.get("snapshot_identity_sha256"), "snapshot_identity_sha256")


def public_receipt(private: Mapping[str, Any], private_receipt_bytes: bytes) -> dict[str, Any]:
    extracts = private["extracts"]
    transaction = private["transaction"]
    return {
        "schema_version": "1.0",
        "artifact": "d5_claude_sealed_evidence_v1_public_receipt",
        "as_of_date": "2026-08-14",
        "private_receipt_sha256": sha256_bytes(private_receipt_bytes),
        "database_identity_sha256": transaction["database_identity_sha256"],
        "transaction_evidence_sha256": sha256_bytes(canonical_json_bytes(transaction)),
        "extracts": {
            name: {
                "sha256": item["sha256"],
                "row_count": item["row_count"],
                "group_counts": item["group_counts"],
            }
            for name, item in sorted(extracts.items())
        },
        "contains_economic_values": False,
        "private_values_published": False,
        "database_transaction_rolled_back": private["database_transaction_rolled_back"],
        "database_writes": private["database_writes"],
        "historical_rerun": private["historical_rerun"],
        "outcome_calculation": private["outcome_calculation"],
        "authority": {
            "research_evidence": True,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
