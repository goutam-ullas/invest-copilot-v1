"""Validate retained D4 payloads and acquire only seven untouched artifacts."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin

import pdfplumber
import requests

from scripts import acquire_d4_extended_sources_v1 as predecessor


REPO_ROOT = Path(__file__).resolve().parents[3]
PREDECESSOR_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-extended-sources-v1"
OUTPUT_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-source-continuation-v1"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/d4-source-continuation-public-receipt-2026-08-14.json"
REQUEST_PATH = "docs/fund/d4-source-continuation-and-offline-validation-owner-decision-request-2026-08-14.md"
REQUEST_SHA256 = "9dcb4e44d0287356debeb0fb3bc792c5ac4edcbbdfd2ceb55091553b73fee2e8"
ACCEPTANCE_PATH = "docs/fund/d4-source-continuation-owner-acceptance-2026-08-14.json"

RETAINED = {
    "aqr_commodities": ("aqr_commodities/commodities-long-run-monthly.xlsx", "eeb89c65fa7dca2bfbbebb7af2cbecade7b470d6a4da52883e9413a162b5fe75"),
    "world_bank_gold": ("world_bank_gold/CMO-Historical-Data-Monthly.xlsx", "bd89b83eeceadaecb803018c104f76b316d2df3fae28ef7afde48021100c7e11"),
    "ecb_cash": ("ecb_cash/eonia.csv", "d62ee2b5c3e349d69bbc2eb9237651d31c7fdfd6ccc12694085231348ded384f"),
}

CONTINUATION = {
    "aqr_commodities": {
        "hosts": {"aqr.com", "www.aqr.com"},
        "artifacts": [("library-context.html", "https://www.aqr.com/Insights/Datasets/About-the-AQR-Data-Library", "html")],
    },
    "world_bank_gold": {
        "hosts": {"worldbank.org", "www.worldbank.org"},
        "artifacts": [("dataset-terms.html", "https://www.worldbank.org/en/about/legal/terms-of-use-for-datasets", "html")],
    },
    "ecb_cash": {
        "hosts": {"ecb.europa.eu", "www.ecb.europa.eu", "data-api.ecb.europa.eu"},
        "artifacts": [
            ("estr.csv", "https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2X2A25.WT?format=csvdata&startPeriod=2019-10-01&endPeriod=2026-08-03", "estr_csv"),
            ("estr-index.csv", "https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2QQF08.CI?format=csvdata&startPeriod=2019-10-01&endPeriod=2026-08-03", "estr_index_csv"),
            ("transition.html", "https://www.ecb.europa.eu/stats/euro-short-term-rates/interest_rate_benchmarks/WG_euro_risk-free_rates/html/transition.en.html", "html"),
            ("compounding-rules.pdf", "https://www.ecb.europa.eu/stats/euro-short-term-rates/interest_rate_benchmarks/WG_euro_risk-free_rates/shared/pdf/ecb.Compounded_euro_short-term_rate_calculation_rules.sv.pdf", "pdf"),
            ("terms.html", "https://www.ecb.europa.eu/services/disclaimer/html/index.en.html", "html"),
        ],
    },
}

CONTACTED_PREDECESSOR_URLS = {
    predecessor.SOURCES["aqr_commodities"]["artifacts"][0][1],
    predecessor.SOURCES["aqr_commodities"]["artifacts"][1][1],
    predecessor.SOURCES["world_bank_gold"]["artifacts"][0][1],
    predecessor.SOURCES["world_bank_gold"]["artifacts"][1][1],
    predecessor.SOURCES["ecb_cash"]["artifacts"][0][1],
}
ALL_CONTINUATION_URLS = {url for config in CONTINUATION.values() for _, url, _ in config["artifacts"]}
COMPARATORS = {
    "eonia": (REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/cash-benchmark/ecb-eonia-raw.csv", "7db144f104dcae42a072d79adb69407637bdd5c91a4afd1b77d27e36ede22458"),
    "estr": (REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/cash-benchmark/ecb-estr-raw.csv", "c60b74e9013aa2d409d75360cfb2668b4a5d8508e42763b61999f074d7fcafde"),
}

ACCEPTANCE_KEYS = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "owner_identity", "accepted_request", "owner_statement", "authorization"}
TRUE_AUTHORITY = {"implementation", "synthetic_testing", "independent_review", "offline_validation_of_three_retained_payloads", "one_request_for_each_of_seven_unrequested_artifacts"}
FALSE_AUTHORITY = {"repeat_request_for_retained_artifacts", "outcome_construction", "calibration", "selection", "candidate_admission", "allocation", "deployment", "orders", "trades"}


def _month_key(value: date) -> int:
    return value.year * 12 + value.month


def _parse_aqr_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError("AQR month key type differs")


def validate_retained_aqr(body: bytes) -> dict[str, Any]:
    result, workbook = predecessor._safe_workbook(body)
    try:
        if "Commodities for the Long Run" not in workbook.sheetnames:
            raise ValueError("AQR exact worksheet is absent")
        sheet = workbook["Commodities for the Long Run"]
        if sheet.cell(11, 2).value != "Excess return of equal-weight commodities portfolio":
            raise ValueError("AQR selected-series header differs")
        if sheet.cell(11, 7).value != "Excess return of long/short commodities portfolio":
            raise ValueError("AQR excluded long-short identity differs")
        dates: list[date] = []
        values: list[float] = []
        for row in sheet.iter_rows(min_row=12, min_col=1, max_col=2, values_only=True):
            if row[0] is None and row[1] is None:
                continue
            dates.append(_parse_aqr_date(row[0]))
            value = float(row[1])
            if not math.isfinite(value):
                raise ValueError("AQR selected value is nonfinite")
            values.append(value)
    finally:
        workbook.close()
    keys = [_month_key(value) for value in dates]
    if len(dates) != 1780 or dates[0] != date(1877, 2, 28) or dates[-1] != date(2025, 5, 30) or len(set(keys)) != len(keys) or any(right - left != 1 for left, right in zip(keys, keys[1:])):
        raise ValueError("AQR exact monthly coverage differs")
    result.update({"worksheet": "Commodities for the Long Run", "selected_series": "Excess return of equal-weight commodities portfolio", "row_count": len(values), "first_month": dates[0].isoformat(), "last_month": dates[-1].isoformat()})
    return result


def _parse_world_bank_month(value: Any) -> date:
    if not isinstance(value, str) or len(value) != 7 or value[4] != "M":
        raise ValueError("World Bank month key differs")
    return date(int(value[:4]), int(value[5:]), 1)


def validate_retained_world_bank(body: bytes) -> dict[str, Any]:
    result, workbook = predecessor._safe_workbook(body)
    try:
        if "Monthly Prices" not in workbook.sheetnames:
            raise ValueError("World Bank exact worksheet is absent")
        sheet = workbook["Monthly Prices"]
        gold_columns = [cell.column for cell in sheet[5] if cell.value == "Gold"]
        if len(gold_columns) != 1 or sheet.cell(6, gold_columns[0]).value != "($/troy oz)":
            raise ValueError("World Bank Gold identity or unit differs")
        column = gold_columns[0]
        dates: list[date] = []
        for row in sheet.iter_rows(min_row=7, min_col=1, max_col=column, values_only=True):
            if row[0] is None and row[column - 1] is None:
                continue
            dates.append(_parse_world_bank_month(row[0]))
            value = float(row[column - 1])
            if not math.isfinite(value) or value <= 0:
                raise ValueError("World Bank Gold observation is invalid")
    finally:
        workbook.close()
    keys = [_month_key(value) for value in dates]
    if len(dates) != 780 or dates[0] != date(1960, 1, 1) or dates[-1] != date(2024, 12, 1) or len(set(keys)) != len(keys) or any(right - left != 1 for left, right in zip(keys, keys[1:])):
        raise ValueError("World Bank Gold exact monthly coverage differs")
    result.update({"worksheet": "Monthly Prices", "selected_series": "Gold", "unit": "$/troy oz", "row_count": len(dates), "first_month": "1960-01", "last_month": "2024-12"})
    return result


def _read_bound_comparator(name: str) -> bytes:
    path, expected_hash = COMPARATORS[name]
    body = path.read_bytes()
    if predecessor.sha256_bytes(body) != expected_hash:
        raise ValueError(f"{name} comparator hash differs")
    return body


def validate_retained_eonia(body: bytes) -> dict[str, Any]:
    reader = csv.DictReader(io.StringIO(body.decode("utf-8-sig")))
    rows = list(reader)
    if not rows or {row["KEY"] for row in rows} != {"EON.D.EONIA_TO.RATE"} or {row["FREQ"] for row in rows} != {"D"} or {row["UNIT"] for row in rows} != {"PC"}:
        raise ValueError("EONIA identity differs")
    dates = [date.fromisoformat(row["TIME_PERIOD"]) for row in rows]
    if dates != sorted(set(dates)) or dates[0] != date(1999, 1, 4) or dates[-1] != date(2019, 9, 30):
        raise ValueError("EONIA date identity differs")
    expected = predecessor._target_business_days(dates[0], dates[-1]) | {date(1999, 4, 2), date(1999, 4, 5)}
    if set(dates) != expected:
        raise ValueError("historical EONIA calendar differs")
    retained_body = _read_bound_comparator("eonia")
    retained_rows = {row["TIME_PERIOD"]: row["OBS_VALUE"] for row in csv.DictReader(io.StringIO(retained_body.decode("utf-8-sig")))}
    values = {row["TIME_PERIOD"]: row["OBS_VALUE"] for row in rows}
    overlap = set(values).intersection(retained_rows)
    if not overlap or any(values[key] != retained_rows[key] for key in overlap):
        raise ValueError("EONIA retained overlap differs")
    return {"series_key": "EON.D.EONIA_TO.RATE", "frequency": "D", "unit": "PC", "row_count": len(rows), "first_date": dates[0].isoformat(), "last_date": dates[-1].isoformat(), "retained_overlap_rows": len(overlap)}


def validate_acceptance() -> None:
    if predecessor.sha256_bytes((REPO_ROOT / REQUEST_PATH).read_bytes()) != REQUEST_SHA256:
        raise ValueError("successor request hash differs")
    body = predecessor._load_json(REPO_ROOT / ACCEPTANCE_PATH)
    if set(body) != ACCEPTANCE_KEYS or body.get("schema_version") != "1.0" or body.get("artifact") != "d4_source_continuation_owner_acceptance":
        raise ValueError("continuation acceptance schema differs")
    if body.get("as_of_date") != "2026-08-14" or body.get("owner_profile_id") != "pilot_project_owner_personal_fund" or body.get("owner_identity") != "contact@example.com" or body.get("owner_statement") != "Approved":
        raise ValueError("continuation owner facts differ")
    if body.get("accepted_request") != {"path": REQUEST_PATH, "sha256": REQUEST_SHA256}:
        raise ValueError("continuation request binding differs")
    authority = body.get("authorization", {})
    if set(authority) != TRUE_AUTHORITY | FALSE_AUTHORITY or any(authority.get(key) is not True for key in TRUE_AUTHORITY) or any(authority.get(key) is not False for key in FALSE_AUTHORITY):
        raise ValueError("continuation authority differs")


def _validate_retained(source_id: str) -> dict[str, Any]:
    relative, expected_hash = RETAINED[source_id]
    path = PREDECESSOR_ROOT / relative
    body = path.read_bytes()
    if predecessor.sha256_bytes(body) != expected_hash:
        raise ValueError("retained payload hash differs")
    return {"aqr_commodities": validate_retained_aqr, "world_bank_gold": validate_retained_world_bank, "ecb_cash": validate_retained_eonia}[source_id](body)


def _fetch(url: str, hosts: set[str], get: Callable[..., Any]) -> tuple[Any, list[str]]:
    current = url
    redirects: list[str] = []
    for _ in range(6):
        predecessor._validate_url(current, hosts)
        response = get(current, timeout=180, allow_redirects=False, stream=True, headers={"User-Agent": "invest-copilot-owner-research/1.0"})
        if response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("Location")
            if not location:
                raise ValueError("redirect lacks Location")
            next_url = urljoin(current, location)
            predecessor._validate_url(next_url, hosts)
            if next_url in CONTACTED_PREDECESSOR_URLS or next_url in ALL_CONTINUATION_URLS:
                raise ValueError("redirect targets a reserved D4 endpoint")
            redirects.append(current)
            current = next_url
            close = getattr(response, "close", None)
            if close:
                close()
            continue
        predecessor._validate_url(response.url, hosts)
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code}")
        return response, redirects
    raise ValueError("redirect limit exceeded")


def validate_new_artifact(source_id: str, filename: str, kind: str, body: bytes) -> dict[str, Any]:
    if kind == "estr_csv":
        result, observations = predecessor._parse_ecb(body, kind)
        retained_body = _read_bound_comparator("estr")
        _, retained = predecessor._parse_ecb(retained_body, kind, enforce_endpoints=False, enforce_calendar=False)
        overlap = set(observations).intersection(retained)
        if not overlap or any(observations[key] != retained[key] for key in overlap):
            raise ValueError("ESTR retained overlap differs")
        result["retained_overlap_rows"] = len(overlap)
        return result
    if kind == "estr_index_csv":
        return predecessor._parse_ecb(body, kind)[0]
    if kind == "pdf":
        if not body.startswith(b"%PDF-"):
            raise ValueError("payload is not a PDF")
        with pdfplumber.open(io.BytesIO(body)) as document:
            text = " ".join((page.extract_text() or "") for page in document.pages[:3]).lower()
        if "compounded" not in text or "euro short-term rate" not in text or "calculation rules" not in text:
            raise ValueError("ECB compounding-rules PDF identity differs")
        return {"file_type": "pdf", "identity": "compounded_euro_short_term_rate_calculation_rules"}
    return predecessor.validate_artifact(source_id, filename, kind, body, REPO_ROOT)


def _run_source(source_id: str, get: Callable[..., Any] = requests.get, *, synthetic: bool = False, output_root: Path = OUTPUT_ROOT) -> dict[str, Any]:
    if not synthetic and (get is not requests.get or output_root.resolve() != OUTPUT_ROOT.resolve()):
        raise ValueError("production continuation must use canonical transport and root")
    if any(url in CONTACTED_PREDECESSOR_URLS for _, url, _ in CONTINUATION[source_id]["artifacts"]):
        raise ValueError("continuation includes an already contacted endpoint")
    source_root = output_root / source_id
    marker = source_root / "continuation-attempt-consumed.json"
    if marker.exists():
        return _recover_source_result(source_id, source_root)
    retained_validation = _validate_retained(source_id)
    predecessor._write_once(marker, (json.dumps({"source_id": source_id, "consumed_at": datetime.now(timezone.utc).isoformat()}, sort_keys=True) + "\n").encode("ascii"))
    records: list[dict[str, Any]] = []
    status, failure = "completed", None
    try:
        config = CONTINUATION[source_id]
        for filename, url, kind in config["artifacts"]:
            response, redirects = _fetch(url, config["hosts"], get)
            body = predecessor._read_bounded_response(response)
            predecessor._write_once(source_root / filename, body)
            record = {"filename": filename, "requested_url": url, "final_url": response.url, "redirect_chain": redirects, "retrieved_at": datetime.now(timezone.utc).isoformat(), "http_status": response.status_code, "headers": dict(response.headers), "bytes": len(body), "sha256": predecessor.sha256_bytes(body), "validation": {"status": "pending"}}
            records.append(record)
            try:
                content_length = response.headers.get("Content-Length")
                if content_length and not response.headers.get("Content-Encoding") and int(content_length) != len(body):
                    raise ValueError("response Content-Length differs")
                if any(key.lower() in {"x-next-page", "x-continuation-token"} for key in response.headers):
                    raise ValueError("unexpected continuation metadata")
                record["validation"] = {"status": "passed", "evidence": validate_new_artifact(source_id, filename, kind, body)}
            except Exception as exc:
                record["validation"] = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
                raise
    except Exception as exc:
        status, failure = "terminal_failure", f"{type(exc).__name__}: {exc}"
    private = {"schema_version": "1.0", "artifact": "d4_source_continuation_private_receipt", "source_id": source_id, "status": status, "retained_validation": retained_validation, "records": records, "failure": failure}
    receipt_bytes = (json.dumps(private, indent=2, sort_keys=True) + "\n").encode("utf-8")
    predecessor._write_once(source_root / "private-receipt.json", receipt_bytes)
    return {"source_id": source_id, "status": status, "retained_validation_passed": True, "new_artifact_count": len(records), "private_receipt_sha256": predecessor.sha256_bytes(receipt_bytes), "failure_reason": failure}


def _recover_source_result(source_id: str, source_root: Path) -> dict[str, Any]:
    receipt_path = source_root / "private-receipt.json"
    if not receipt_path.exists():
        return {"source_id": source_id, "status": "terminal_failure", "retained_validation_passed": False, "new_artifact_count": 0, "private_receipt_sha256": None, "failure_reason": "continuation consumed before terminal private receipt"}
    receipt_bytes = receipt_path.read_bytes()
    receipt = json.loads(receipt_bytes, object_pairs_hook=predecessor._reject_duplicate_keys)
    expected_keys = {"schema_version", "artifact", "source_id", "status", "retained_validation", "records", "failure"}
    if set(receipt) != expected_keys or receipt.get("schema_version") != "1.0" or receipt.get("artifact") != "d4_source_continuation_private_receipt" or receipt.get("source_id") != source_id:
        raise ValueError("continuation private receipt identity differs")
    records = receipt.get("records", [])
    expected_files = [filename for filename, _, _ in CONTINUATION[source_id]["artifacts"]]
    expected_urls = [url for _, url, _ in CONTINUATION[source_id]["artifacts"]]
    if not isinstance(receipt.get("retained_validation"), dict) or receipt["retained_validation"] != _validate_retained(source_id):
        raise ValueError("continuation retained validation differs")
    if [record.get("filename") for record in records] != expected_files[:len(records)]:
        raise ValueError("continuation artifact prefix differs")
    record_keys = {"filename", "requested_url", "final_url", "redirect_chain", "retrieved_at", "http_status", "headers", "bytes", "sha256", "validation"}
    for index, record in enumerate(records):
        if set(record) != record_keys or record.get("requested_url") != expected_urls[index] or record.get("http_status") != 200:
            raise ValueError("continuation record schema or transport identity differs")
        predecessor._validate_url(record.get("final_url", ""), CONTINUATION[source_id]["hosts"])
        if record.get("final_url") in CONTACTED_PREDECESSOR_URLS or record.get("final_url") in ALL_CONTINUATION_URLS and record.get("final_url") != record.get("requested_url"):
            raise ValueError("continuation final URL is a predecessor endpoint")
        if not isinstance(record.get("redirect_chain"), list) or any(url in CONTACTED_PREDECESSOR_URLS or url in ALL_CONTINUATION_URLS and url != record.get("requested_url") for url in record["redirect_chain"]):
            raise ValueError("continuation redirect lineage differs")
        path = source_root / record["filename"]
        body = path.read_bytes() if path.is_file() else b""
        if predecessor.sha256_bytes(body) != record.get("sha256") or len(body) != record.get("bytes"):
            raise ValueError("continuation file binding differs")
    if receipt.get("status") == "completed":
        if receipt.get("failure") is not None or [record.get("filename") for record in records] != expected_files:
            raise ValueError("completed continuation artifact set differs")
        for record in records:
            if record.get("validation", {}).get("status") != "passed":
                raise ValueError("completed continuation file binding differs")
    elif receipt.get("status") == "terminal_failure":
        if not receipt.get("failure") or any(record.get("validation", {}).get("status") not in {"passed", "failed"} for record in records):
            raise ValueError("failed continuation receipt differs")
    else:
        raise ValueError("continuation private receipt status differs")
    return {"source_id": source_id, "status": receipt["status"], "retained_validation_passed": bool(receipt.get("retained_validation")), "new_artifact_count": len(records), "private_receipt_sha256": predecessor.sha256_bytes(receipt_bytes), "failure_reason": receipt.get("failure")}


def _validate_public_receipt(path: Path) -> dict[str, Any]:
    body = predecessor._load_json(path)
    expected_keys = {"schema_version", "artifact", "as_of_date", "accepted_request_sha256", "terminal_status", "results", "authority"}
    if set(body) != expected_keys or body.get("schema_version") != "1.0" or body.get("artifact") != "d4_source_continuation_public_receipt" or body.get("as_of_date") != "2026-08-14" or body.get("accepted_request_sha256") != REQUEST_SHA256:
        raise ValueError("continuation public receipt identity differs")
    expected_authority = {"offline_source_validation_completed_as_historical_fact": True, "continuation_attempts_consumed_as_historical_fact": True, "outcome_construction": False, "calibration": False, "selection": False, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False}
    if body.get("authority") != expected_authority:
        raise ValueError("continuation public authority differs")
    results = body.get("results", [])
    if [result.get("source_id") for result in results] != list(CONTINUATION):
        raise ValueError("continuation public source order differs")
    for index, source_id in enumerate(CONTINUATION):
        if results[index] != _recover_source_result(source_id, OUTPUT_ROOT / source_id):
            raise ValueError("continuation public/private result differs")
    completed = all(result["status"] == "completed" for result in results)
    expected_status = "completed" if completed else "completed_with_terminal_source_failure"
    if body.get("terminal_status") != expected_status:
        raise ValueError("continuation public terminal status differs")
    return body


def main() -> int:
    validate_acceptance()
    if PUBLIC_RECEIPT.exists():
        existing = _validate_public_receipt(PUBLIC_RECEIPT)
        return 0 if existing.get("terminal_status") == "completed" else 1
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    results = []
    for source_id in CONTINUATION:
        try:
            results.append(_run_source(source_id))
        except Exception as exc:
            results.append({"source_id": source_id, "status": "terminal_failure", "retained_validation_passed": False, "new_artifact_count": 0, "private_receipt_sha256": None, "failure_reason": f"{type(exc).__name__}: {exc}"})
    completed = all(result["status"] == "completed" for result in results)
    public = {"schema_version": "1.0", "artifact": "d4_source_continuation_public_receipt", "as_of_date": "2026-08-14", "accepted_request_sha256": REQUEST_SHA256, "terminal_status": "completed" if completed else "completed_with_terminal_source_failure", "results": results, "authority": {"offline_source_validation_completed_as_historical_fact": True, "continuation_attempts_consumed_as_historical_fact": True, "outcome_construction": False, "calibration": False, "selection": False, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False}}
    predecessor._write_once(PUBLIC_RECEIPT, (json.dumps(public, indent=2, sort_keys=True) + "\n").encode("utf-8"), 0o644)
    return 0 if completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
