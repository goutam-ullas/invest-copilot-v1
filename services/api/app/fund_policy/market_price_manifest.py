"""Immutable research-proxy packages for isolated market-price extracts."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from sqlalchemy import inspect, text


MANIFEST_VERSION = "fund-market-price-manifest:v2"
PACKAGE_VERSION = "fund-market-price-package:v1"
PACKAGE_SCHEMA_VERSION = "1.0"
PACKAGE_ARTIFACT = "fund_market_price_canonical_package"
ARCHIVE_CLASS = "normalized_provider_extract"
PROVIDER_ID = "yfinance"
REQUIRED_SYMBOLS = ("SPY", "USO", "XLK")
REQUEST_START = "1993-01-01"
ADJUSTMENT_BASIS = "split_and_dividend_adjusted_total_return_proxy"
RETENTION_DISCLOSURE = (
    "Canonical normalized provider rows and their extract hash are retained; "
    "raw provider HTTP response payloads are not retained. Historical provider "
    "availability timestamps are not claimed or reconstructed."
)
SEALED_STATUS = "sealed_research_proxy_zero_authority"
PRIVATE_PACKAGE_DIRECTORY = Path(__file__).resolve().parents[2] / "private/fund_market_price_packages"
COVERAGE_EXPECTATIONS: dict[str, dict[str, Any]] = {
    "SPY": {
        "inception_not_before": "1993-01-29",
        "inception_not_after": "1993-02-05",
        "minimum_daily_rows": 8000,
        "minimum_months": 390,
    },
    "XLK": {
        "inception_not_before": "1998-12-22",
        "inception_not_after": "1998-12-31",
        "minimum_daily_rows": 6500,
        "minimum_months": 320,
    },
    "USO": {
        "inception_not_before": "2006-04-10",
        "inception_not_after": "2006-04-17",
        "minimum_daily_rows": 4800,
        "minimum_months": 230,
    },
}
_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_PACKAGE_FILE_PATTERN = re.compile(
    r"^fund-market-price-(?P<manifest_hash>[0-9a-f]{64})-"
    r"(?P<file_sha256>[0-9a-f]{64})\.json$"
)
_PACKAGE_KEYS = frozenset({
    "schema_version",
    "artifact",
    "package_version",
    "package_payload_hash",
    "manifest",
    "rows",
})
_EXTERNAL_GOVERNED_KEYS = frozenset({
    "authority",
    "historical_pit_authority",
    "scenario_outcome_authority",
    "calibration_authority",
    "admission_authority",
    "deployment_authority",
    "trade_authority",
    "deployable_weight",
    "outcome",
    "outcomes",
    "scenario_outcome",
    "scenario_outcomes",
})
POSTGRES_INSERT_CHUNK_SIZE = 500
_ROW_COLUMNS = (
    "provider_id",
    "provider_symbol",
    "symbol",
    "region",
    "observation_date",
    "archive_retrieved_at",
    "currency",
    "close_tr",
    "adjustment_basis",
    "normalized_extract_hash",
)
_EXTRACT_COLUMNS = (
    "provider_id",
    "provider_symbol",
    "symbol",
    "region",
    "observation_date",
    "currency",
    "close_tr",
    "adjustment_basis",
)


def canonical_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload,
        allow_nan=False,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def content_hash(payload: Any) -> str:
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def _canonical_date(value: Any) -> str:
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    else:
        try:
            parsed = date.fromisoformat(str(value))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid provider trading date: {value}") from exc
    return parsed.isoformat()


def _canonical_timestamp(value: Any) -> str:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid archive retrieval timestamp: {value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _canonical_number(value: Any) -> str:
    if isinstance(value, bool):
        raise ValueError("close_tr must be numeric, not boolean")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("close_tr must be numeric") from exc
    if not number.is_finite() or not math.isfinite(float(number)) or number <= 0:
        raise ValueError("close_tr must be finite and positive")
    rendered = format(number.normalize(), "f")
    return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered


def canonical_market_row(row: Mapping[str, Any]) -> dict[str, str]:
    forbidden = {"available_at", "known_by", "known_by_timestamp", "source_payload_hash"}
    present_forbidden = sorted(field for field in forbidden if field in row)
    if present_forbidden:
        raise ValueError(
            "market snapshot row contains forbidden historical-known-by fields: "
            + ",".join(present_forbidden)
        )
    unexpected = sorted(set(row) - set(_ROW_COLUMNS))
    if unexpected:
        raise ValueError(f"market snapshot row has unexpected fields: {','.join(unexpected)}")
    missing = [column for column in _ROW_COLUMNS if row.get(column) is None]
    if missing:
        raise ValueError(f"market snapshot row is incomplete: {','.join(missing)}")
    normalized = {column: str(row[column]) for column in _ROW_COLUMNS}
    normalized["provider_id"] = normalized["provider_id"].lower()
    normalized["provider_symbol"] = normalized["provider_symbol"].upper()
    normalized["symbol"] = normalized["symbol"].upper()
    normalized["region"] = normalized["region"].lower()
    normalized["currency"] = normalized["currency"].upper()
    normalized["observation_date"] = _canonical_date(row["observation_date"])
    normalized["archive_retrieved_at"] = _canonical_timestamp(row["archive_retrieved_at"])
    normalized["close_tr"] = _canonical_number(row["close_tr"])
    if normalized["provider_id"] != PROVIDER_ID:
        raise ValueError("cross-provider market snapshots are forbidden")
    if normalized["provider_symbol"] != normalized["symbol"]:
        raise ValueError("provider symbol aliases are not permitted in this contract")
    if normalized["symbol"] not in REQUIRED_SYMBOLS:
        raise ValueError(f"unexpected market snapshot symbol: {normalized['symbol']}")
    if normalized["region"] != "us" or normalized["currency"] != "USD":
        raise ValueError("market snapshot rows must be US-listed USD proxies")
    if normalized["adjustment_basis"] != ADJUSTMENT_BASIS:
        raise ValueError("close_tr adjustment basis does not match the frozen contract")
    if not _HASH_PATTERN.fullmatch(normalized["normalized_extract_hash"]):
        raise ValueError("normalized_extract_hash must be a SHA-256 hash")
    return normalized


def build_request_contract(*, as_of: date | str, start: date | str = REQUEST_START) -> dict[str, Any]:
    start_date = date.fromisoformat(str(start))
    as_of_date = date.fromisoformat(str(as_of))
    if start_date.isoformat() != REQUEST_START:
        raise ValueError(f"fixed market extract start must be {REQUEST_START}")
    if start_date > as_of_date:
        raise ValueError("market extract start must not follow as_of")
    return {
        "provider": PROVIDER_ID,
        "symbols": list(REQUIRED_SYMBOLS),
        "start": REQUEST_START,
        "end_exclusive": (as_of_date + timedelta(days=1)).isoformat(),
        "interval": "1d",
        "auto_adjust": True,
        "actions": False,
        "progress": False,
        "threads": False,
        "field": "Close",
        "date_identity": "provider_trading_date_index",
        "source_policy": "one_isolated_request_per_symbol_no_stitch_no_fallback",
    }


def validate_request_contract(contract: Mapping[str, Any]) -> dict[str, Any]:
    expected_keys = {
        "provider", "symbols", "start", "end_exclusive", "interval", "auto_adjust",
        "actions", "progress", "threads", "field", "date_identity", "source_policy",
    }
    if set(contract) != expected_keys:
        raise ValueError("market request contract fields do not match the frozen contract")
    normalized = dict(contract)
    if normalized["provider"] != PROVIDER_ID or tuple(normalized["symbols"]) != REQUIRED_SYMBOLS:
        raise ValueError("market request contract has the wrong provider or symbol universe")
    for field, expected in {
        "auto_adjust": True, "actions": False, "progress": False, "threads": False,
    }.items():
        if type(normalized[field]) is not bool or normalized[field] is not expected:
            raise ValueError(f"market request contract {field} must be {expected}")
    rebuilt = build_request_contract(
        start=normalized["start"],
        as_of=date.fromisoformat(str(normalized["end_exclusive"])) - timedelta(days=1),
    )
    if normalized != rebuilt:
        raise ValueError("market request contract differs from the frozen extraction contract")
    return rebuilt


def _extract_basis(row: Mapping[str, Any]) -> dict[str, str]:
    return {column: str(row[column]) for column in _EXTRACT_COLUMNS}


def bind_normalized_extract(
    rows: Iterable[Mapping[str, Any]], *, archive_retrieved_at: datetime | str
) -> tuple[list[dict[str, str]], str]:
    retrieval = _canonical_timestamp(archive_retrieved_at)
    basis_rows: list[dict[str, str]] = []
    identities: set[tuple[str, str]] = set()
    for row in rows:
        symbol = str(row.get("symbol") or "").upper()
        observation_date = _canonical_date(row.get("observation_date"))
        identity = (symbol, observation_date)
        if identity in identities:
            raise ValueError(f"duplicate provider trading-date row: {symbol}:{observation_date}")
        identities.add(identity)
        basis = {
            "provider_id": str(row.get("provider_id") or "").lower(),
            "provider_symbol": str(row.get("provider_symbol") or "").upper(),
            "symbol": symbol,
            "region": str(row.get("region") or "").lower(),
            "observation_date": observation_date,
            "currency": str(row.get("currency") or "").upper(),
            "close_tr": _canonical_number(row.get("close_tr")),
            "adjustment_basis": str(row.get("adjustment_basis") or ""),
        }
        canonical_market_row({
            **basis,
            "archive_retrieved_at": retrieval,
            "normalized_extract_hash": "0" * 64,
        })
        basis_rows.append(basis)
    actual_symbols = {row["symbol"] for row in basis_rows}
    if actual_symbols != set(REQUIRED_SYMBOLS):
        missing = sorted(set(REQUIRED_SYMBOLS) - actual_symbols)
        extra = sorted(actual_symbols - set(REQUIRED_SYMBOLS))
        raise ValueError(f"market snapshot symbol coverage mismatch missing={missing} extra={extra}")
    basis_rows.sort(key=lambda row: (row["symbol"], row["observation_date"]))
    extract_hash = content_hash(basis_rows)
    bound = [canonical_market_row({
        **row,
        "archive_retrieved_at": retrieval,
        "normalized_extract_hash": extract_hash,
    }) for row in basis_rows]
    return bound, extract_hash


def extract_yfinance_rows(
    request_contract: Mapping[str, Any],
    *,
    archive_retrieved_at: datetime | str,
    downloader: Callable[..., Any] | None = None,
) -> tuple[list[dict[str, str]], str]:
    """Perform fresh provider calls; this path never reads an internal price table."""
    contract = validate_request_contract(request_contract)
    if downloader is None:
        import yfinance as yf

        downloader = yf.download
    extracted: list[dict[str, Any]] = []
    for symbol in contract["symbols"]:
        frame = downloader(
            symbol,
            start=contract["start"],
            end=contract["end_exclusive"],
            interval=contract["interval"],
            auto_adjust=contract["auto_adjust"],
            actions=contract["actions"],
            progress=contract["progress"],
            threads=contract["threads"],
        )
        if frame is None or getattr(frame, "empty", True):
            raise ValueError(f"yfinance returned no rows for {symbol}")
        try:
            close = frame[contract["field"]]
        except (KeyError, TypeError) as exc:
            raise ValueError(f"yfinance adjusted Close is unavailable for {symbol}") from exc
        if hasattr(close, "columns"):
            if symbol not in close.columns:
                raise ValueError(f"yfinance adjusted Close has no exact {symbol} column")
            close = close[symbol]
        for index, value in close.items():
            trading_date = (
                index.date() if hasattr(index, "date")
                else date.fromisoformat(str(index)[:10])
            )
            extracted.append({
                "provider_id": PROVIDER_ID,
                "provider_symbol": symbol,
                "symbol": symbol,
                "region": "us",
                "observation_date": trading_date.isoformat(),
                "currency": "USD",
                "close_tr": value,
                "adjustment_basis": ADJUSTMENT_BASIS,
            })
    return bind_normalized_extract(extracted, archive_retrieved_at=archive_retrieved_at)


def extractor_code_hash(paths: Sequence[Path]) -> str:
    bindings = [
        {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for path in sorted(paths, key=lambda item: item.name)
    ]
    return content_hash(bindings)


def _month_keys(first: str, last: str) -> list[str]:
    current = date.fromisoformat(first).replace(day=1)
    terminal = date.fromisoformat(last).replace(day=1)
    keys = []
    while current <= terminal:
        keys.append(current.strftime("%Y-%m"))
        current = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
    return keys


def validate_fixed_coverage(
    rows: Sequence[Mapping[str, str]], *, as_of_date: str
) -> dict[str, Any]:
    as_of = date.fromisoformat(as_of_date)
    result: dict[str, Any] = {"contract": COVERAGE_EXPECTATIONS, "symbols": {}}
    for symbol in REQUIRED_SYMBOLS:
        symbol_rows = sorted(
            (row for row in rows if row["symbol"] == symbol),
            key=lambda row: row["observation_date"],
        )
        if not symbol_rows:
            raise ValueError(f"coverage failure {symbol}: no rows")
        dates = [row["observation_date"] for row in symbol_rows]
        first = dates[0]
        last = dates[-1]
        expectation = COVERAGE_EXPECTATIONS[symbol]
        if not expectation["inception_not_before"] <= first <= expectation["inception_not_after"]:
            raise ValueError(f"coverage failure {symbol}: inception {first} is outside bounds")
        if len(dates) < expectation["minimum_daily_rows"]:
            raise ValueError(f"coverage failure {symbol}: insufficient daily rows")
        observed_months = {value[:7] for value in dates}
        required_months = set(_month_keys(first, last))
        missing_months = sorted(required_months - observed_months)
        if missing_months:
            raise ValueError(
                f"coverage failure {symbol}: incomplete monthly continuity at {missing_months[0]}"
            )
        if len(observed_months) < expectation["minimum_months"]:
            raise ValueError(f"coverage failure {symbol}: insufficient months")
        terminal_lag = (as_of - date.fromisoformat(last)).days
        if not 0 <= terminal_lag <= 7:
            raise ValueError(f"coverage failure {symbol}: terminal observation lag exceeds 7 days")
        result["symbols"][symbol] = {
            "row_count": len(dates),
            "month_count": len(observed_months),
            "first_observation_date": first,
            "last_observation_date": last,
            "terminal_lag_calendar_days": terminal_lag,
            "monthly_continuity_complete": True,
        }
    return result


def build_market_price_manifest(
    rows: Iterable[Mapping[str, Any]],
    *,
    research_profile_id: str,
    retrieval_batch_id: str,
    request_contract: Mapping[str, Any],
    provider_package_version: str,
    code_hash: str,
) -> dict[str, Any]:
    if not research_profile_id or not retrieval_batch_id or not provider_package_version:
        raise ValueError("research profile, retrieval batch and provider package version are required")
    if not _HASH_PATTERN.fullmatch(code_hash):
        raise ValueError("extractor code hash must be a SHA-256 hash")
    contract = validate_request_contract(request_contract)
    canonical_rows = sorted(
        (canonical_market_row(row) for row in rows),
        key=lambda row: (row["symbol"], row["observation_date"]),
    )
    identities = [(row["symbol"], row["observation_date"]) for row in canonical_rows]
    if len(identities) != len(set(identities)):
        raise ValueError("market snapshot has duplicate symbol trading dates")
    extract_basis = [_extract_basis(row) for row in canonical_rows]
    normalized_extract_hash = content_hash(extract_basis)
    if {row["normalized_extract_hash"] for row in canonical_rows} != {normalized_extract_hash}:
        raise ValueError("normalized provider extract hash does not match source rows")
    as_of_date = (
        date.fromisoformat(contract["end_exclusive"]) - timedelta(days=1)
    ).isoformat()
    coverage = validate_fixed_coverage(canonical_rows, as_of_date=as_of_date)
    archive_timestamps = sorted({row["archive_retrieved_at"] for row in canonical_rows})
    if len(archive_timestamps) != 1:
        raise ValueError("one market package must have exactly one archive retrieval timestamp")
    archive_timestamp = datetime.fromisoformat(archive_timestamps[0])
    latest_observation = max(date.fromisoformat(row["observation_date"]) for row in canonical_rows)
    earliest_valid_archive = datetime.combine(
        max(date.fromisoformat(as_of_date), latest_observation),
        datetime.min.time(),
        tzinfo=timezone.utc,
    )
    if archive_timestamp < earliest_valid_archive:
        raise ValueError(
            "archive_retrieved_at must be on or after as_of_date and the latest observation"
        )
    payload = {
        "schema_version": "2.0",
        "artifact": "fund_market_price_manifest",
        "manifest_version": MANIFEST_VERSION,
        "archive_class": ARCHIVE_CLASS,
        "status": SEALED_STATUS,
        "research_profile_id": research_profile_id,
        "provider_id": PROVIDER_ID,
        "symbols": list(REQUIRED_SYMBOLS),
        "retrieval_batch_id": retrieval_batch_id,
        "as_of_date": as_of_date,
        "request_contract": contract,
        "provider_package": {"name": PROVIDER_ID, "version": provider_package_version},
        "extractor_code_hash": code_hash,
        "archive_retrieval_timestamp": archive_timestamps[0],
        "historical_known_by_timestamp": None,
        "historical_pit_authority": False,
        "raw_provider_response_payloads_retained": False,
        "retention_disclosure": RETENTION_DISCLOSURE,
        "normalized_provider_extract_hash": normalized_extract_hash,
        "dataset_order": ["symbol", "observation_date"],
        "dataset_hash": content_hash(canonical_rows),
        "row_count": len(canonical_rows),
        "coverage": coverage,
        "authority": {
            "research_proxy_only": True,
            "historical_pit_authority": False,
            "scenario_outcome_authority": False,
            "calibration_authority": False,
            "admission_authority": False,
            "deployment_authority": False,
            "trade_authority": False,
            "deployable_weight": 0,
        },
    }
    return {**payload, "manifest_hash": content_hash(payload)}


def verify_market_price_manifest(
    manifest: Mapping[str, Any], rows: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    supplied = dict(manifest)
    manifest_hash = supplied.pop("manifest_hash", None)
    if not isinstance(manifest_hash, str) or content_hash(supplied) != manifest_hash:
        return {"verified": False, "reason": "manifest_hash_mismatch"}
    try:
        rebuilt = build_market_price_manifest(
            rows,
            research_profile_id=str(supplied["research_profile_id"]),
            retrieval_batch_id=str(supplied["retrieval_batch_id"]),
            request_contract=supplied["request_contract"],
            provider_package_version=str(supplied["provider_package"]["version"]),
            code_hash=str(supplied["extractor_code_hash"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        return {"verified": False, "reason": "row_rebuild_failed", "detail": str(exc)}
    if rebuilt != dict(manifest):
        return {
            "verified": False,
            "reason": "rows_do_not_match_manifest",
            "expected_dataset_hash": supplied.get("dataset_hash"),
            "actual_dataset_hash": rebuilt.get("dataset_hash"),
        }
    return {
        "verified": True,
        "manifest_hash": manifest_hash,
        "dataset_hash": supplied["dataset_hash"],
        "row_count": supplied["row_count"],
    }


def build_market_price_package(
    manifest: Mapping[str, Any], rows: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    canonical_rows = sorted(
        (canonical_market_row(row) for row in rows),
        key=lambda row: (row["symbol"], row["observation_date"]),
    )
    verification = verify_market_price_manifest(manifest, canonical_rows)
    if not verification["verified"]:
        raise ValueError(f"cannot package invalid market manifest: {verification['reason']}")
    wrapper = {
        "schema_version": PACKAGE_SCHEMA_VERSION,
        "artifact": PACKAGE_ARTIFACT,
        "package_version": PACKAGE_VERSION,
        "manifest": dict(manifest),
        "rows": canonical_rows,
    }
    return {**wrapper, "package_payload_hash": content_hash(wrapper)}


def _reject_external_authority_fields(value: Any, *, path: str = "$") -> None:
    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            key = str(raw_key)
            normalized = key.lower()
            if normalized in _EXTERNAL_GOVERNED_KEYS or normalized.endswith("_authority"):
                raise ValueError(f"market package has authority/outcome field outside manifest: {path}.{key}")
            _reject_external_authority_fields(child, path=f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_external_authority_fields(child, path=f"{path}[{index}]")


def _validate_package_wrapper(package: Mapping[str, Any]) -> dict[str, Any]:
    external = {key: value for key, value in package.items() if key != "manifest"}
    _reject_external_authority_fields(external)
    if set(package) != _PACKAGE_KEYS:
        missing = sorted(_PACKAGE_KEYS - set(package))
        extra = sorted(set(package) - _PACKAGE_KEYS)
        raise ValueError(f"market package keys do not match schema missing={missing} extra={extra}")
    if package["schema_version"] != PACKAGE_SCHEMA_VERSION:
        raise ValueError("market package schema_version does not match the exact contract")
    if package["artifact"] != PACKAGE_ARTIFACT:
        raise ValueError("market package artifact does not match the exact contract")
    if package["package_version"] != PACKAGE_VERSION:
        raise ValueError("market package version does not match the exact contract")
    hash_basis = {
        key: package[key] for key in sorted(_PACKAGE_KEYS)
        if key != "package_payload_hash"
    }
    if not _HASH_PATTERN.fullmatch(str(package["package_payload_hash"])):
        raise ValueError("market package payload hash must be a SHA-256 hash")
    if package["package_payload_hash"] != content_hash(hash_basis):
        raise ValueError("market package payload hash mismatch")
    return hash_basis


def canonical_package_bytes(package: Mapping[str, Any]) -> bytes:
    return canonical_bytes(dict(package)) + b"\n"


def write_private_market_price_package(
    package: Mapping[str, Any], *, directory: Path = PRIVATE_PACKAGE_DIRECTORY
) -> dict[str, Any]:
    _validate_package_wrapper(package)
    manifest_hash = str(package["manifest"]["manifest_hash"])
    package_bytes = canonical_package_bytes(package)
    file_hash = hashlib.sha256(package_bytes).hexdigest()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    path = directory / f"fund-market-price-{manifest_hash}-{file_hash}.json"
    if path.exists() and path.read_bytes() != package_bytes:
        raise ValueError("canonical market package path already contains different bytes")
    if not path.exists():
        temporary = path.with_suffix(".tmp")
        temporary.write_bytes(package_bytes)
        os.chmod(temporary, 0o600)
        temporary.replace(path)
    os.chmod(path, 0o600)
    return {
        "package_path": str(path.resolve()),
        "package_file_sha256": file_hash,
        "package_payload_hash": package["package_payload_hash"],
        "manifest_hash": manifest_hash,
    }


def load_market_price_package(
    path: Path, *, expected_manifest_hash: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not _HASH_PATTERN.fullmatch(expected_manifest_hash):
        raise ValueError("expected manifest hash must be a SHA-256 hash")
    match = _PACKAGE_FILE_PATTERN.fullmatch(path.name)
    if not match:
        raise ValueError("market package filename does not bind its file SHA-256")
    filename_manifest_hash = match.group("manifest_hash")
    if filename_manifest_hash != expected_manifest_hash:
        raise ValueError("market package filename manifest hash does not match expected manifest hash")
    raw = path.read_bytes()
    file_hash = hashlib.sha256(raw).hexdigest()
    if file_hash != match.group("file_sha256"):
        raise ValueError("market package file SHA-256 does not match its bound path")
    try:
        package = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("market package is not valid JSON") from exc
    if not isinstance(package, dict) or canonical_package_bytes(package) != raw:
        raise ValueError("market package bytes are not canonical")
    _validate_package_wrapper(package)
    manifest = package.get("manifest")
    rows = package.get("rows")
    if not isinstance(manifest, Mapping) or not isinstance(rows, list):
        raise ValueError("market package is missing manifest or rows")
    if manifest.get("manifest_hash") != expected_manifest_hash:
        raise ValueError("market package does not match expected manifest hash")
    if manifest.get("manifest_hash") != filename_manifest_hash:
        raise ValueError("market package manifest hash does not match its bound path")
    verification = verify_market_price_manifest(manifest, rows)
    if not verification["verified"]:
        raise ValueError(f"market package manifest verification failed: {verification['reason']}")
    binding = {
        "package_path": str(path.resolve()),
        "package_file_sha256": file_hash,
        "package_payload_hash": package["package_payload_hash"],
        "manifest_hash": expected_manifest_hash,
    }
    return package, binding


_SNAPSHOT_INSERT_COLUMNS = (
    "manifest_hash",
    "row_hash",
    "symbol",
    "provider_symbol",
    "provider_id",
    "region",
    "observation_date",
    "archive_retrieved_at",
    "currency",
    "close_tr",
    "adjustment_basis",
    "normalized_extract_hash",
)


def _insert_snapshot_rows(conn, payload: Sequence[Mapping[str, Any]]) -> None:
    column_sql = ",".join(_SNAPSHOT_INSERT_COLUMNS)
    prefix = f"INSERT INTO fund_market_price_snapshot_rows ({column_sql}) VALUES "
    if conn.engine.dialect.name != "postgresql":
        placeholders = ",".join(f":{column}" for column in _SNAPSHOT_INSERT_COLUMNS)
        conn.execute(text(prefix + f"({placeholders})"), list(payload))
        return
    for start in range(0, len(payload), POSTGRES_INSERT_CHUNK_SIZE):
        chunk = payload[start:start + POSTGRES_INSERT_CHUNK_SIZE]
        params: dict[str, Any] = {}
        values_sql = []
        for row_index, row in enumerate(chunk):
            names = []
            for column in _SNAPSHOT_INSERT_COLUMNS:
                parameter = f"{column}_{row_index}"
                names.append(f":{parameter}")
                params[parameter] = row[column]
            values_sql.append("(" + ",".join(names) + ")")
        conn.execute(text(prefix + ",".join(values_sql)), params)


def persist_market_price_manifest(
    conn, manifest: Mapping[str, Any], rows: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    required = {"fund_market_price_manifests", "fund_market_price_snapshot_rows"}
    if conn.engine.dialect.name == "postgresql":
        present = {
            table_name for table_name in required
            if conn.execute(text("SELECT to_regclass(:name)"), {"name": table_name}).scalar()
        }
    else:
        present = set(inspect(conn).get_table_names())
    if not required.issubset(present):
        raise ValueError("market-price manifest schema is not installed")
    canonical_rows = [canonical_market_row(row) for row in rows]
    verification = verify_market_price_manifest(manifest, canonical_rows)
    if not verification["verified"]:
        raise ValueError(f"market-price manifest verification failed: {verification['reason']}")
    existing = conn.execute(text(
        "SELECT manifest_hash,manifest_json FROM fund_market_price_manifests "
        "WHERE research_profile_id=:profile AND retrieval_batch_id=:batch"
    ), {
        "profile": manifest["research_profile_id"],
        "batch": manifest["retrieval_batch_id"],
    }).mappings().first()
    canonical_manifest = canonical_bytes(dict(manifest)).decode("ascii")
    if existing:
        stored = (
            json.loads(existing["manifest_json"])
            if isinstance(existing["manifest_json"], str)
            else existing["manifest_json"]
        )
        if existing["manifest_hash"] != manifest["manifest_hash"] or stored != dict(manifest):
            raise ValueError("retrieval batch is already sealed with different content")
        stored_verification = verify_stored_market_price_manifest(conn, manifest["manifest_hash"])
        if not stored_verification["verified"]:
            raise ValueError(
                "idempotent replay found invalid stored market rows: "
                + stored_verification["reason"]
            )
        return {**stored_verification, "applied": False, "already_present": True}
    conn.execute(text("""
        INSERT INTO fund_market_price_manifests
          (manifest_hash,research_profile_id,provider_id,retrieval_batch_id,as_of_date,
           symbols_json,request_contract_json,provider_package_version,extractor_code_hash,
           normalized_provider_extract_hash,dataset_hash,row_count,archive_class,
           raw_provider_response_payloads_retained,historical_pit_authority,manifest_json,status)
        VALUES
          (:manifest_hash,:profile,:provider,:batch,:as_of,:symbols,:request,:package_version,
           :code_hash,:extract_hash,:dataset_hash,:row_count,:archive_class,:raw_retained,
           :historical_pit_authority,:manifest,:status)
    """), {
        "manifest_hash": manifest["manifest_hash"],
        "profile": manifest["research_profile_id"],
        "provider": manifest["provider_id"],
        "batch": manifest["retrieval_batch_id"],
        "as_of": manifest["as_of_date"],
        "symbols": json.dumps(manifest["symbols"], separators=(",", ":")),
        "request": json.dumps(manifest["request_contract"], sort_keys=True, separators=(",", ":")),
        "package_version": manifest["provider_package"]["version"],
        "code_hash": manifest["extractor_code_hash"],
        "extract_hash": manifest["normalized_provider_extract_hash"],
        "dataset_hash": manifest["dataset_hash"],
        "row_count": manifest["row_count"],
        "archive_class": manifest["archive_class"],
        "raw_retained": False,
        "historical_pit_authority": False,
        "manifest": canonical_manifest,
        "status": manifest["status"],
    })
    snapshot_payload = [
        {**row, "manifest_hash": manifest["manifest_hash"], "row_hash": content_hash(row)}
        for row in canonical_rows
    ]
    _insert_snapshot_rows(conn, snapshot_payload)
    return {**verification, "applied": True, "already_present": False}


def verify_stored_market_price_manifest(conn, manifest_hash: str) -> dict[str, Any]:
    if not _HASH_PATTERN.fullmatch(manifest_hash):
        return {"verified": False, "reason": "invalid_manifest_hash"}
    if conn.engine.dialect.name == "postgresql":
        schema_present = bool(conn.execute(
            text("SELECT to_regclass('fund_market_price_manifests')")
        ).scalar())
    else:
        schema_present = inspect(conn).has_table("fund_market_price_manifests")
    if not schema_present:
        return {"verified": False, "reason": "manifest_schema_not_installed"}
    stored = conn.execute(text(
        "SELECT manifest_json FROM fund_market_price_manifests WHERE manifest_hash=:hash"
    ), {"hash": manifest_hash}).scalar()
    if stored is None:
        return {"verified": False, "reason": "stored_manifest_not_found"}
    manifest = json.loads(stored) if isinstance(stored, str) else stored
    stored_rows = conn.execute(text("""
        SELECT row_hash,provider_id,provider_symbol,symbol,region,observation_date,
               archive_retrieved_at,currency,close_tr,adjustment_basis,normalized_extract_hash
        FROM fund_market_price_snapshot_rows
        WHERE manifest_hash=:hash ORDER BY symbol,observation_date
    """), {"hash": manifest_hash}).mappings().all()
    rows = []
    for stored_row in stored_rows:
        row = canonical_market_row({column: stored_row[column] for column in _ROW_COLUMNS})
        if stored_row["row_hash"] != content_hash(row):
            return {"verified": False, "reason": "stored_row_hash_mismatch"}
        rows.append(row)
    return verify_market_price_manifest(manifest, rows)
