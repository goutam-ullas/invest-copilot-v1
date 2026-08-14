"""One-shot acquisition of the exact owner-approved D4 extended sources."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import tempfile
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlparse

import openpyxl
import requests


REPO_ROOT = Path(__file__).resolve().parents[3]
OUTPUT_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-extended-sources-v1"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/d4-extended-source-acquisition-public-receipt-2026-08-14.json"
REQUEST_PATH = "docs/fund/d4-combined-source-acquisition-owner-decision-request-2026-08-14.md"
REQUEST_SHA256 = "26bc5371dfea38c99736bac850f1848ddcf6df5d8a5f4286b137e747c3ce14ea"
ACCEPTANCE_PATH = "docs/fund/d4-combined-source-acquisition-owner-acceptance-2026-08-14.json"

SOURCES: dict[str, dict[str, Any]] = {
    "aqr_commodities": {
        "hosts": {"aqr.com", "www.aqr.com"},
        "artifacts": [
            ("landing.html", "https://www.aqr.com/insights/datasets/commodities-for-the-long-run-index-level-data-monthly", "html"),
            ("commodities-long-run-monthly.xlsx", "https://www.aqr.com/-/media/AQR/Documents/Insights/Data-Sets/Commodities-for-the-Long-Run-Index-Level-Data-Monthly.xlsx", "aqr_xlsx"),
            ("library-context.html", "https://www.aqr.com/Insights/Datasets/About-the-AQR-Data-Library", "html"),
        ],
    },
    "world_bank_gold": {
        "hosts": {"worldbank.org", "www.worldbank.org", "thedocs.worldbank.org"},
        "artifacts": [
            ("landing.html", "https://www.worldbank.org/en/research/commodity-markets", "html"),
            ("CMO-Historical-Data-Monthly.xlsx", "https://thedocs.worldbank.org/en/doc/5d903e848db1d1b83e0ec8f744e55570-0350012021/related/CMO-Historical-Data-Monthly.xlsx", "world_bank_xlsx"),
            ("dataset-terms.html", "https://www.worldbank.org/en/about/legal/terms-of-use-for-datasets", "html"),
        ],
    },
    "ecb_cash": {
        "hosts": {"ecb.europa.eu", "www.ecb.europa.eu", "data-api.ecb.europa.eu"},
        "artifacts": [
            ("eonia.csv", "https://data-api.ecb.europa.eu/service/data/EON/D.EONIA_TO.RATE?format=csvdata&startPeriod=1999-01-04&endPeriod=2019-09-30", "eonia_csv"),
            ("estr.csv", "https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2X2A25.WT?format=csvdata&startPeriod=2019-10-01&endPeriod=2026-08-03", "estr_csv"),
            ("estr-index.csv", "https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2QQF08.CI?format=csvdata&startPeriod=2019-10-01&endPeriod=2026-08-03", "estr_index_csv"),
            ("transition.html", "https://www.ecb.europa.eu/stats/euro-short-term-rates/interest_rate_benchmarks/WG_euro_risk-free_rates/html/transition.en.html", "html"),
            ("compounding-rules.pdf", "https://www.ecb.europa.eu/stats/euro-short-term-rates/interest_rate_benchmarks/WG_euro_risk-free_rates/shared/pdf/ecb.Compounded_euro_short-term_rate_calculation_rules.sv.pdf", "pdf"),
            ("terms.html", "https://www.ecb.europa.eu/services/disclaimer/html/index.en.html", "html"),
        ],
    },
}

ECB_CONTRACTS = {
    "eonia_csv": ("EON.D.EONIA_TO.RATE", "D", "1999-01-04", "2019-09-30", "ecb-eonia-raw.csv"),
    "estr_csv": ("EST.B.EU000A2X2A25.WT", "B", "2019-10-01", "2026-08-03", "ecb-estr-raw.csv"),
    "estr_index_csv": ("EST.B.EU000A2QQF08.CI", "B", "2019-10-01", "2026-08-03", None),
}
ACCEPTANCE_KEYS = {
    "schema_version", "artifact", "as_of_date", "owner_profile_id", "owner_identity",
    "accepted_request", "owner_statement", "authorization",
}
AUTHORITY_KEYS = {
    "one_attempt_per_frozen_source_specification", "network_acquisition_of_exact_named_artifacts",
    "source_validation", "economic_outcome_construction", "calibration", "selection",
    "candidate_admission", "allocation", "deployment", "orders", "trades",
}
FORBIDDEN_ZIP_PARTS = ("vbaproject", "externallinks", "embeddings", "oleobjects")
MAX_RESPONSE_BYTES = 100_000_000
MAX_ZIP_UNCOMPRESSED_BYTES = 250_000_000
MAX_ZIP_MEMBER_BYTES = 100_000_000
MAX_ZIP_COMPRESSION_RATIO = 200


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_keys)
    if not isinstance(value, dict):
        raise ValueError("JSON artifact must be an object")
    return value


def _write_once(path: Path, body: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists():
        raise RuntimeError(f"refusing to overwrite: {path}")
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
        os.chmod(path, mode)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _validate_url(url: str, hosts: set[str]) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in hosts or parsed.username or parsed.password:
        raise ValueError(f"URL outside frozen HTTPS allowlist: {url}")


def _fetch_with_safe_redirects(url: str, hosts: set[str], get: Callable[..., Any]) -> tuple[Any, list[str]]:
    current = url
    redirects: list[str] = []
    for _ in range(6):
        _validate_url(current, hosts)
        response = get(
            current,
            timeout=180,
            allow_redirects=False,
            stream=True,
            headers={"User-Agent": "invest-copilot-owner-research/1.0"},
        )
        if response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("Location")
            if not location:
                raise ValueError("redirect lacks Location")
            next_url = urljoin(current, location)
            _validate_url(next_url, hosts)
            redirects.append(current)
            current = next_url
            close = getattr(response, "close", None)
            if close:
                close()
            continue
        _validate_url(response.url, hosts)
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code}")
        return response, redirects
    raise ValueError("redirect limit exceeded")


def _read_bounded_response(response: Any) -> bytes:
    length = response.headers.get("Content-Length")
    if length and int(length) > MAX_RESPONSE_BYTES:
        raise ValueError("response exceeds byte limit")
    iterator = getattr(response, "iter_content", None)
    chunks = iterator(chunk_size=64 * 1024) if callable(iterator) else (response.content,)
    body = bytearray()
    for chunk in chunks:
        body.extend(chunk)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError("response exceeds byte limit")
    return bytes(body)


def _safe_workbook(body: bytes) -> tuple[dict[str, Any], openpyxl.Workbook]:
    if not zipfile.is_zipfile(io.BytesIO(body)):
        raise ValueError("payload is not an OOXML workbook")
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        names = archive.namelist()
        total_size = sum(info.file_size for info in archive.infolist())
        if total_size > MAX_ZIP_UNCOMPRESSED_BYTES:
            raise ValueError("workbook uncompressed size exceeds limit")
        for info in archive.infolist():
            ratio = info.file_size / max(1, info.compress_size)
            if info.file_size > MAX_ZIP_MEMBER_BYTES or ratio > MAX_ZIP_COMPRESSION_RATIO:
                raise ValueError("workbook member exceeds size or compression-ratio limit")
        lowered = [name.lower() for name in names]
        if any(part in name for name in lowered for part in FORBIDDEN_ZIP_PARTS):
            raise ValueError("workbook contains executable or external-link parts")
        if not {"[Content_Types].xml", "xl/workbook.xml"}.issubset(names):
            raise ValueError("workbook structure is incomplete")
        manifest = sha256_bytes(json.dumps(
            [(name, sha256_bytes(archive.read(name))) for name in sorted(names)],
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode("ascii"))
    workbook = openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=False)
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            if any(cell.data_type == "f" for cell in row):
                workbook.close()
                raise ValueError("workbook contains formulas")
    return {"member_count": len(names), "member_manifest_sha256": manifest}, workbook


def _validate_aqr_workbook(body: bytes) -> dict[str, Any]:
    result, workbook = _safe_workbook(body)
    candidates: list[tuple[str, int, int, list[date], list[float]]] = []
    try:
        for sheet in workbook.worksheets:
            rows = list(sheet.iter_rows(values_only=True))
            width = max((len(row) for row in rows), default=0)
            for date_column in range(width):
                dated_rows = [(index, value.date() if isinstance(value, datetime) else value) for index, row in enumerate(rows) if date_column < len(row) and isinstance((value := row[date_column]), (date, datetime))]
                if len(dated_rows) < 1000:
                    continue
                start_row = dated_rows[0][0]
                dates = [value for _, value in dated_rows]
                for value_column in range(width):
                    header = " ".join(str(rows[index][value_column]).lower() for index in range(start_row) if value_column < len(rows[index]) and rows[index][value_column] is not None)
                    if "equal" not in header or "long" not in header or "commodit" not in header:
                        continue
                    values = [rows[index][value_column] for index, _ in dated_rows if value_column < len(rows[index])]
                    if len(values) == len(dates) and all(isinstance(value, (int, float)) and math.isfinite(float(value)) for value in values):
                        candidates.append((sheet.title, date_column, value_column, dates, [float(value) for value in values]))
    finally:
        workbook.close()
    if len(candidates) != 1:
        raise ValueError("AQR long-only equal-weight selected series is absent or ambiguous")
    sheet_name, _, _, dates, values = candidates[0]
    month_keys = [value.year * 12 + value.month for value in dates]
    if dates[0].year > 1880 or len(set(month_keys)) != len(month_keys) or any(right - left != 1 for left, right in zip(month_keys, month_keys[1:])):
        raise ValueError("AQR monthly key or historical coverage is invalid")
    if not all(math.isfinite(value) for value in values):
        raise ValueError("AQR selected observations are nonfinite")
    result.update({"worksheet": sheet_name, "row_count": len(dates), "first_month": dates[0].isoformat(), "last_month": dates[-1].isoformat()})
    return result


def _validate_world_bank_workbook(body: bytes) -> dict[str, Any]:
    result, workbook = _safe_workbook(body)
    candidate = [sheet for sheet in workbook.worksheets if "monthly" in sheet.title.lower()]
    if len(candidate) != 1:
        workbook.close()
        raise ValueError("World Bank monthly worksheet identity is ambiguous")
    sheet = candidate[0]
    rows = list(sheet.iter_rows(values_only=True))
    workbook.close()
    gold_columns: list[int] = []
    header_row = -1
    for row_index, row in enumerate(rows[:20]):
        matches = [index for index, value in enumerate(row) if isinstance(value, str) and value.strip().lower() == "gold"]
        if matches:
            header_row, gold_columns = row_index, matches
            break
    if len(gold_columns) != 1:
        raise ValueError("World Bank Gold column identity is ambiguous")
    column = gold_columns[0]
    nearby = " ".join(str(row[column]).lower() for row in rows[max(0, header_row - 4):header_row + 4] if column < len(row) and row[column] is not None)
    if ("troy" not in nearby and "toz" not in nearby) or ("$" not in nearby and "usd" not in nearby):
        raise ValueError("World Bank Gold unit is not USD per troy ounce")
    observations: list[tuple[date, float]] = []
    for row in rows[header_row + 1:]:
        if not row or column >= len(row):
            continue
        period, value = row[0], row[column]
        if isinstance(period, datetime):
            period = period.date()
        if isinstance(period, date) and isinstance(value, (int, float)) and math.isfinite(float(value)) and float(value) > 0:
            observations.append((period, float(value)))
    if len(observations) < 700 or observations[0][0] > date(1960, 1, 31):
        raise ValueError("World Bank Gold monthly coverage is incomplete")
    if len({period for period, _ in observations}) != len(observations):
        raise ValueError("World Bank Gold months are duplicated")
    month_keys = [period.year * 12 + period.month for period, _ in observations]
    if any(right - left != 1 for left, right in zip(month_keys, month_keys[1:])) or observations[-1][0] < date(2026, 6, 1):
        raise ValueError("World Bank Gold monthly coverage is noncontinuous or stale")
    result.update({"worksheet": sheet.title, "row_count": len(observations), "first_month": observations[0][0].isoformat(), "last_month": observations[-1][0].isoformat()})
    return result


def _easter_sunday(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f, g = (b + 8) // 25, (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    return date(year, month, (h + l - 7 * m + 114) % 31 + 1)


def _target_business_days(start: date, end: date) -> set[date]:
    holidays: set[date] = set()
    for year in range(start.year, end.year + 1):
        easter = _easter_sunday(year)
        holidays.update({date(year, 1, 1), easter - timedelta(days=2), easter + timedelta(days=1), date(year, 5, 1), date(year, 12, 25), date(year, 12, 26)})
    holidays.update({date(1999, 12, 31), date(2001, 12, 31)})
    days: set[date] = set()
    current = start
    delta = timedelta(days=1)
    while current <= end:
        if current.weekday() < 5 and current not in holidays:
            days.add(current)
        current += delta
    return days


def _parse_ecb(body: bytes, kind: str, *, enforce_endpoints: bool = True, enforce_calendar: bool = True) -> tuple[dict[str, Any], dict[str, str]]:
    expected_key, expected_frequency, expected_first, expected_last, _ = ECB_CONTRACTS[kind]
    reader = csv.DictReader(io.StringIO(body.decode("utf-8-sig")))
    required = {"KEY", "FREQ", "TIME_PERIOD", "OBS_VALUE"}
    if reader.fieldnames is None or not required.issubset(reader.fieldnames):
        raise ValueError("ECB CSV lacks required identity columns")
    observations: dict[str, str] = {}
    prior: date | None = None
    units: set[str] = set()
    observed_dates: set[date] = set()
    for row in reader:
        if row["KEY"] != expected_key or row["FREQ"] != expected_frequency:
            raise ValueError("ECB series key or frequency differs")
        period = date.fromisoformat(row["TIME_PERIOD"])
        value = float(row["OBS_VALUE"])
        if not math.isfinite(value):
            raise ValueError("ECB CSV contains nonfinite observation")
        if prior is not None and not (period > prior) or row["TIME_PERIOD"] in observations:
            raise ValueError("ECB dates are duplicate or unsorted")
        if prior is not None and (period - prior).days > 5:
            raise ValueError("ECB business-day coverage has an unexplained gap")
        prior = period
        observations[row["TIME_PERIOD"]] = row["OBS_VALUE"]
        observed_dates.add(period)
        unit = row.get("UNIT_INDEX_BASE") if kind == "estr_index_csv" else row.get("UNIT") or row.get("UNIT_MEASURE")
        if unit:
            units.add(unit)
    if not observations or enforce_endpoints and (next(iter(observations)) != expected_first or next(reversed(observations)) != expected_last):
        raise ValueError("ECB response does not reach frozen coverage endpoints")
    if len(units) != 1:
        raise ValueError("ECB unit metadata is absent or ambiguous")
    unit = next(iter(units))
    if kind in {"eonia_csv", "estr_csv"} and unit != "PC":
        raise ValueError("ECB rate unit must be percent")
    if kind == "estr_index_csv" and unit != "2019-10-01=100":
        raise ValueError("ECB compounded-index base unit differs")
    if enforce_endpoints and enforce_calendar:
        expected_dates = _target_business_days(date.fromisoformat(expected_first), date.fromisoformat(expected_last))
        if observed_dates != expected_dates:
            raise ValueError("ECB TARGET business-day coverage differs")
    return {"row_count": len(observations), "first_date": expected_first, "last_date": expected_last, "series_key": expected_key, "frequency": expected_frequency, "unit_code": unit}, observations


def _validate_ecb(body: bytes, kind: str, repo_root: Path) -> dict[str, Any]:
    result, observations = _parse_ecb(body, kind)
    retained_name = ECB_CONTRACTS[kind][4]
    if retained_name:
        retained_path = repo_root / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/cash-benchmark" / retained_name
        _, retained = _parse_ecb(retained_path.read_bytes(), kind, enforce_endpoints=False, enforce_calendar=False)
        overlap = set(observations).intersection(retained)
        if not overlap or any(observations[key] != retained[key] for key in overlap):
            raise ValueError("ECB retained-snapshot overlap differs")
        result["retained_overlap_rows"] = len(overlap)
    return result


def validate_body(kind: str, body: bytes, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    if not body:
        raise ValueError("empty response")
    if kind == "aqr_xlsx":
        return _validate_aqr_workbook(body)
    if kind == "world_bank_xlsx":
        return _validate_world_bank_workbook(body)
    if kind in ECB_CONTRACTS:
        return _validate_ecb(body, kind, repo_root)
    if kind == "pdf":
        if not body.startswith(b"%PDF-"):
            raise ValueError("payload is not a PDF")
        return {"file_type": "pdf"}
    text = body[:8192].decode("utf-8", errors="ignore").lower()
    if "<html" not in text and "<!doctype html" not in text:
        raise ValueError("payload is not HTML")
    return {"file_type": "html"}


def validate_artifact(source_id: str, filename: str, kind: str, body: bytes, repo_root: Path) -> dict[str, Any]:
    result = validate_body(kind, body, repo_root)
    if kind == "html":
        text = body.decode("utf-8", errors="ignore").lower()
        required = {
            ("aqr_commodities", "landing.html"): ("commodit", "long run"),
            ("aqr_commodities", "library-context.html"): ("data library", "simulated"),
            ("world_bank_gold", "landing.html"): ("commodity", "markets"),
            ("world_bank_gold", "dataset-terms.html"): ("terms", "datasets"),
            ("ecb_cash", "transition.html"): ("eonia", "short-term"),
            ("ecb_cash", "terms.html"): ("disclaimer", "copyright"),
        }[(source_id, filename)]
        if any(token not in text for token in required):
            raise ValueError(f"HTML source identity differs: {filename}")
    return result


def validate_acceptance(repo_root: Path, acceptance_path: Path) -> None:
    if sha256_bytes((repo_root / REQUEST_PATH).read_bytes()) != REQUEST_SHA256:
        raise ValueError("approved D4 request hash differs")
    body = _load_json(acceptance_path)
    if set(body) != ACCEPTANCE_KEYS or body.get("schema_version") != "1.0" or body.get("artifact") != "d4_combined_source_acquisition_owner_acceptance":
        raise ValueError("D4 acceptance schema or identity differs")
    if body.get("as_of_date") != "2026-08-14" or body.get("owner_profile_id") != "pilot_project_owner_personal_fund" or body.get("owner_identity") != "contact@example.com" or body.get("owner_statement") != "Approved":
        raise ValueError("D4 acceptance owner facts differ")
    if body.get("accepted_request") != {"path": REQUEST_PATH, "sha256": REQUEST_SHA256}:
        raise ValueError("D4 acceptance does not bind the exact request")
    authority = body.get("authorization", {})
    if set(authority) != AUTHORITY_KEYS:
        raise ValueError("D4 acceptance authority schema differs")
    for key in ("one_attempt_per_frozen_source_specification", "network_acquisition_of_exact_named_artifacts", "source_validation"):
        if authority.get(key) is not True:
            raise ValueError(f"required authority is absent: {key}")
    for key in AUTHORITY_KEYS - {"one_attempt_per_frozen_source_specification", "network_acquisition_of_exact_named_artifacts", "source_validation"}:
        if authority.get(key) is not False:
            raise ValueError(f"forbidden authority differs: {key}")


def acquire_source(source_id: str, output_root: Path, get: Callable[..., Any], *, synthetic: bool = False, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    if not synthetic and (output_root.resolve() != OUTPUT_ROOT.resolve() or get is not requests.get or repo_root.resolve() != REPO_ROOT.resolve()):
        raise ValueError("production acquisition must use canonical root and transport")
    config = SOURCES[source_id]
    source_root = output_root / source_id
    source_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    marker = source_root / "attempt-consumed.json"
    _write_once(marker, (json.dumps({"source_id": source_id, "consumed_at": datetime.now(timezone.utc).isoformat()}, sort_keys=True) + "\n").encode("ascii"))
    records: list[dict[str, Any]] = []
    try:
        for filename, url, kind in config["artifacts"]:
            response, redirects = _fetch_with_safe_redirects(url, config["hosts"], get)
            body = _read_bounded_response(response)
            _write_once(source_root / filename, body)
            record = {
                "filename": filename,
                "requested_url": url,
                "final_url": response.url,
                "redirect_chain": redirects,
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "http_status": response.status_code,
                "headers": dict(response.headers),
                "bytes": len(body),
                "sha256": sha256_bytes(body),
                "validation": {"status": "pending"},
            }
            records.append(record)
            try:
                content_length = response.headers.get("Content-Length")
                if content_length and not response.headers.get("Content-Encoding") and int(content_length) != len(body):
                    raise ValueError("response Content-Length differs")
                if any(key.lower() in {"x-next-page", "x-continuation-token"} for key in response.headers):
                    raise ValueError("unexpected continuation metadata")
                record["validation"] = {"status": "passed", "evidence": validate_artifact(source_id, filename, kind, body, repo_root)}
            except Exception as exc:
                record["validation"] = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
                raise
        status, failure = "completed", None
    except Exception as exc:
        status, failure = "terminal_failure", f"{type(exc).__name__}: {exc}"
    private_receipt = {"schema_version": "1.0", "artifact": "d4_extended_source_private_acquisition_receipt", "source_id": source_id, "status": status, "records": records, "failure": failure}
    receipt_bytes = (json.dumps(private_receipt, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _write_once(source_root / "private-receipt.json", receipt_bytes)
    return {"source_id": source_id, "status": status, "artifact_count": len(records), "private_receipt_sha256": sha256_bytes(receipt_bytes), "failure_reason": failure}


def _run_source(source_id: str) -> dict[str, Any]:
    source_root = OUTPUT_ROOT / source_id
    if (source_root / "attempt-consumed.json").exists():
        return _recover_source_result(source_id, source_root)
    try:
        return acquire_source(source_id, OUTPUT_ROOT, requests.get)
    except Exception as exc:
        return {"source_id": source_id, "status": "terminal_failure", "artifact_count": 0, "private_receipt_sha256": None, "failure_reason": f"{type(exc).__name__}: {exc}"}


def _recover_source_result(source_id: str, source_root: Path) -> dict[str, Any]:
    receipt_path = source_root / "private-receipt.json"
    if not receipt_path.exists():
        return {"source_id": source_id, "status": "terminal_failure", "artifact_count": 0, "private_receipt_sha256": None, "failure_reason": "attempt consumed before terminal private receipt"}
    receipt_bytes = receipt_path.read_bytes()
    receipt = json.loads(receipt_bytes, object_pairs_hook=_reject_duplicate_keys)
    if set(receipt) != {"schema_version", "artifact", "source_id", "status", "records", "failure"} or receipt.get("schema_version") != "1.0" or receipt.get("artifact") != "d4_extended_source_private_acquisition_receipt" or receipt.get("source_id") != source_id:
        raise ValueError("existing private receipt identity differs")
    expected_files = [item[0] for item in SOURCES[source_id]["artifacts"]]
    records = receipt.get("records", [])
    if receipt.get("status") == "completed":
        if receipt.get("failure") is not None or [record.get("filename") for record in records] != expected_files:
            raise ValueError("completed private receipt artifact set differs")
        for record in records:
            path = source_root / record["filename"]
            if not path.is_file() or sha256_bytes(path.read_bytes()) != record.get("sha256") or path.stat().st_size != record.get("bytes"):
                raise ValueError("completed private receipt file binding differs")
    elif receipt.get("status") != "terminal_failure":
        raise ValueError("existing private receipt status differs")
    return {"source_id": source_id, "status": receipt["status"], "artifact_count": len(records), "private_receipt_sha256": sha256_bytes(receipt_bytes), "failure_reason": receipt.get("failure")}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.parse_args()
    validate_acceptance(REPO_ROOT, REPO_ROOT / ACCEPTANCE_PATH)
    if PUBLIC_RECEIPT.exists():
        existing = _load_json(PUBLIC_RECEIPT)
        if existing.get("artifact") != "d4_extended_source_acquisition_public_receipt" or existing.get("accepted_request_sha256") != REQUEST_SHA256:
            raise ValueError("existing public receipt identity differs")
        return 0 if existing.get("terminal_status") == "completed" else 1
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    results = [_run_source(source_id) for source_id in SOURCES]
    completed = all(item["status"] == "completed" for item in results)
    public = {
        "schema_version": "1.0", "artifact": "d4_extended_source_acquisition_public_receipt", "as_of_date": "2026-08-14",
        "accepted_request_sha256": REQUEST_SHA256, "terminal_status": "completed" if completed else "completed_with_terminal_source_failure",
        "results": results,
        "authority": {"source_acquisition_attempts_consumed_as_historical_fact": True, "all_sources_validated": completed, "economic_values_published": False, "outcome_construction": False, "calibration": False, "selection": False, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    _write_once(PUBLIC_RECEIPT, (json.dumps(public, indent=2, sort_keys=True) + "\n").encode("utf-8"), 0o644)
    return 0 if completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
