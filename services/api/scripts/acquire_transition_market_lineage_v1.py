"""Acquire bounded market lineage inputs for transition-aware T1 research."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import pathlib
import shutil
import tempfile
from datetime import date, datetime, timezone
from typing import Any, Mapping

import requests


BASE_URL = "https://financialmodelingprep.com/stable"
SYMBOL_STARTS = {
    "SPY": "1993-01-01",
    "GLD": "2004-01-01",
    "DBC": "2006-01-01",
    "EFA": "2001-01-01",
}
ENDPOINTS = {
    "prices": "historical-price-eod/full",
    "distributions": "dividends-company",
    "splits": "splits",
}
MAX_RESPONSE_BYTES = 20_000_000


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("ascii")


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _atomic_write(path: pathlib.Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        handle.write(raw)
        temporary = pathlib.Path(handle.name)
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def _rows(payload: Any, endpoint_id: str) -> list[Mapping[str, Any]]:
    if isinstance(payload, list):
        rows = payload
    if endpoint_id == "prices" and isinstance(payload, Mapping):
        historical = payload.get("historical")
        if isinstance(historical, list):
            rows = historical
        else:
            raise ValueError("prices response lacks historical rows")
    elif not isinstance(payload, list):
        raise ValueError("endpoint response must be a list")
    if any(not isinstance(row, Mapping) for row in rows):
        raise ValueError("endpoint response contains a non-object row")
    normalized = list(rows)
    for row in normalized:
        raw_date = str(row.get("date") or "")
        if len(raw_date) < 10:
            raise ValueError("endpoint row lacks a date")
        try:
            date.fromisoformat(raw_date[:10])
        except ValueError as exc:
            raise ValueError("endpoint row has an invalid date") from exc
        try:
            if endpoint_id == "prices":
                raw_value = row["close"]
                if isinstance(raw_value, bool):
                    raise ValueError
                value = float(raw_value)
                if not math.isfinite(value) or value <= 0:
                    raise ValueError
            elif endpoint_id == "distributions":
                raw_value = row.get("dividend", row.get("adjDividend"))
                if isinstance(raw_value, bool):
                    raise ValueError
                value = float(raw_value)
                if not math.isfinite(value) or value < 0:
                    raise ValueError
            elif endpoint_id == "splits":
                raw_numerator = row["numerator"]
                raw_denominator = row["denominator"]
                if isinstance(raw_numerator, bool) or isinstance(raw_denominator, bool):
                    raise ValueError
                numerator = float(raw_numerator)
                denominator = float(raw_denominator)
                if (not math.isfinite(numerator) or not math.isfinite(denominator)
                        or numerator <= 0 or denominator <= 0):
                    raise ValueError
            else:
                raise ValueError("unknown endpoint")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{endpoint_id} row has invalid economic fields") from exc
    return normalized


def _date_bounds(rows: list[Mapping[str, Any]]) -> tuple[str | None, str | None]:
    dates = sorted(
        str(row.get("date"))[:10]
        for row in rows
        if row.get("date") and len(str(row.get("date"))) >= 10
    )
    return (dates[0], dates[-1]) if dates else (None, None)


def run_acquisition(
    *,
    session: Any,
    api_key: str,
    output_dir: pathlib.Path,
    fetched_at: datetime,
    timeout_seconds: int = 30,
) -> dict[str, Any]:
    if not api_key:
        raise ValueError("FMP_API_KEY is required")
    if fetched_at.tzinfo is None:
        raise ValueError("fetched_at must be timezone aware")
    if output_dir.exists():
        raise ValueError("output directory already exists")
    output_dir.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    staging = pathlib.Path(tempfile.mkdtemp(prefix=f".{output_dir.name}-", dir=output_dir.parent))
    os.chmod(staging, 0o700)
    records: list[dict[str, Any]] = []
    try:
        for symbol, start in SYMBOL_STARTS.items():
            for endpoint_id, endpoint_path in ENDPOINTS.items():
                params = {"symbol": symbol, "apikey": api_key}
                public_params = {"symbol": symbol}
                if endpoint_id == "prices":
                    params.update({"from": start, "to": "2026-08-16"})
                    public_params.update({"from": start, "to": "2026-08-16"})
                try:
                    response = session.get(
                        f"{BASE_URL}/{endpoint_path}", params=params,
                        timeout=timeout_seconds, allow_redirects=False,
                    )
                except requests.RequestException:
                    records.append({
                        "symbol": symbol, "endpoint_id": endpoint_id,
                        "endpoint_path": endpoint_path,
                        "parameters_without_api_key": public_params,
                        "http_status": None, "content_type": "", "raw_file": None,
                        "raw_bytes": 0, "raw_sha256": None, "row_count": 0,
                        "first_date": None, "last_date": None,
                        "status": "NETWORK_FAILED",
                    })
                    continue
                raw = bytes(response.content)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise ValueError(f"response exceeds cap: {symbol}:{endpoint_id}")
                filename = f"{symbol.lower()}-{endpoint_id}.json"
                secret_echo = api_key.encode() in raw
                if not secret_echo:
                    _atomic_write(staging / filename, raw)
                parsed: Any = None
                parse_error = False
                schema_error = False
                rows: list[Mapping[str, Any]] = []
                try:
                    parsed = json.loads(raw)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    parse_error = True
                if not parse_error:
                    try:
                        rows = _rows(parsed, endpoint_id)
                    except ValueError:
                        schema_error = True
                first_date, last_date = _date_bounds(rows)
                status = "ACQUIRED" if rows else "ACQUIRED_EMPTY"
                if secret_echo:
                    status = "SECRET_ECHO_BLOCKED"
                elif 300 <= response.status_code < 400:
                    status = "REDIRECT_BLOCKED"
                elif response.status_code in {401, 402, 403}:
                    status = "ENTITLEMENT_BLOCKED"
                elif response.status_code != 200:
                    status = "HTTP_FAILED"
                elif parse_error:
                    status = "INVALID_JSON"
                elif schema_error:
                    status = "SCHEMA_INVALID"
                elif not rows and endpoint_id == "prices":
                    status = "EMPTY_PRICE_HISTORY"
                records.append({
                    "symbol": symbol,
                    "endpoint_id": endpoint_id,
                    "endpoint_path": endpoint_path,
                    "parameters_without_api_key": public_params,
                    "http_status": int(response.status_code),
                    "content_type": str(response.headers.get("content-type", "")),
                    "raw_file": None if secret_echo else filename,
                    "raw_bytes": len(raw),
                    "raw_sha256": _sha256(raw),
                    "row_count": len(rows),
                    "first_date": first_date,
                    "last_date": last_date,
                    "status": status,
                })
        payload = {
        "schema_version": "1.0",
        "artifact": "transition_aware_t1_market_lineage_acquisition_v1",
        "fetched_at": fetched_at.astimezone(timezone.utc).isoformat(),
        "provider": "financialmodelingprep",
        "request_count": len(records),
        "records": records,
        "authority": {
            "database_write": False,
            "feature_admission": False,
            "outcome_access": False,
            "model_fit": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
        }
        manifest = {**payload, "manifest_sha256": _sha256(_canonical_bytes(payload))}
        _atomic_write(staging / "manifest.json", _canonical_bytes(manifest) + b"\n")
        staging.replace(output_dir)
        return manifest
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=pathlib.Path, required=True)
    parser.add_argument("--timeout-seconds", type=int, default=30)
    args = parser.parse_args()

    from dotenv import load_dotenv

    load_dotenv(pathlib.Path(__file__).resolve().parents[2] / ".env")
    result = run_acquisition(
        session=requests.Session(),
        api_key=os.environ.get("FMP_API_KEY", "").strip(),
        output_dir=args.output_dir,
        fetched_at=datetime.now(timezone.utc),
        timeout_seconds=args.timeout_seconds,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    failed = [
        record for record in result["records"]
        if record["status"] not in {"ACQUIRED", "ACQUIRED_EMPTY"}
    ]
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
