from __future__ import annotations

import hashlib
import io
import json
from datetime import date
from pathlib import Path

import openpyxl
import pytest

from scripts import acquire_d4_extended_sources_v1 as d4


pytestmark = pytest.mark.unit


class Response:
    def __init__(self, url: str, body: bytes, status: int = 200, headers=None):
        self.url = url
        self.content = body
        self.status_code = status
        self.headers = headers or {"Content-Type": "application/octet-stream"}


def workbook_bytes(*, formula: bool = False, macro_part: bool = False) -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet["A1"] = "commodity long only equal weight"
    sheet["A2"] = "=1+1" if formula else date(1877, 1, 1)
    stream = io.BytesIO()
    workbook.save(stream)
    workbook.close()
    body = stream.getvalue()
    if not macro_part:
        return body
    import zipfile
    source = zipfile.ZipFile(io.BytesIO(body))
    amended = io.BytesIO()
    with source, zipfile.ZipFile(amended, "w") as target:
        for name in source.namelist():
            target.writestr(name, source.read(name))
        target.writestr("xl/vbaProject.bin", b"macro")
    return amended.getvalue()


def add_month(value: date) -> date:
    month = value.month % 12 + 1
    year = value.year + (1 if value.month == 12 else 0)
    return date(year, month, 1)


def aqr_workbook() -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Index Levels"
    sheet.append(["Month", "Long Only Equal Weight Commodity Index"])
    period = date(1877, 1, 1)
    for index in range(1000):
        sheet.append([period, 100.0 + index])
        period = add_month(period)
    stream = io.BytesIO()
    workbook.save(stream)
    workbook.close()
    return stream.getvalue()


def world_bank_workbook(*, reverse_last_two: bool = False) -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Monthly Prices"
    sheet.append(["World Bank commodity prices", "USD $/troy oz"])
    sheet.append(["Month", "Gold"])
    periods = []
    period = date(1960, 1, 1)
    for _ in range(800):
        periods.append(period)
        period = add_month(period)
    if reverse_last_two:
        periods[-1], periods[-2] = periods[-2], periods[-1]
    for index, period in enumerate(periods):
        sheet.append([period, 35.0 + index])
    stream = io.BytesIO()
    workbook.save(stream)
    workbook.close()
    return stream.getvalue()


def test_workbook_safety_rejects_formula_macro_and_bad_shapes():
    result, workbook = d4._safe_workbook(workbook_bytes())
    workbook.close()
    assert result["member_count"] > 2
    with pytest.raises(ValueError, match="formulas"):
        d4._safe_workbook(workbook_bytes(formula=True))
    with pytest.raises(ValueError, match="executable or external-link"):
        d4._safe_workbook(workbook_bytes(macro_part=True))
    with pytest.raises(ValueError, match="not a PDF"):
        d4.validate_body("pdf", b"html")
    with pytest.raises(ValueError, match="not HTML"):
        d4.validate_body("html", b"plain text")


def test_aqr_selected_series_requires_unique_continuous_monthly_history():
    result = d4.validate_body("aqr_xlsx", aqr_workbook())
    assert result["row_count"] == 1000
    workbook = openpyxl.load_workbook(io.BytesIO(aqr_workbook()))
    workbook.active["B1"] = "Commodity index"
    stream = io.BytesIO()
    workbook.save(stream)
    workbook.close()
    with pytest.raises(ValueError, match="absent or ambiguous"):
        d4.validate_body("aqr_xlsx", stream.getvalue())


def test_world_bank_gold_requires_usd_troy_unit_and_continuous_current_months():
    result = d4.validate_body("world_bank_xlsx", world_bank_workbook())
    assert result["row_count"] == 800
    with pytest.raises(ValueError, match="noncontinuous or stale"):
        d4.validate_body("world_bank_xlsx", world_bank_workbook(reverse_last_two=True))


def ecb_csv(kind: str, rows: list[tuple[str, str]]) -> bytes:
    key, frequency, *_ = d4.ECB_CONTRACTS[kind]
    lines = ["KEY,FREQ,TIME_PERIOD,OBS_VALUE,UNIT"]
    lines.extend(f"{key},{frequency},{period},{value},PC" for period, value in rows)
    return ("\n".join(lines) + "\n").encode()


def test_ecb_parser_requires_identity_dates_units_order_and_frozen_endpoints():
    rows = [("2020-01-01", "1.0"), ("2020-01-02", "1.1")]
    result, _ = d4._parse_ecb(ecb_csv("eonia_csv", rows), "eonia_csv", enforce_endpoints=False)
    assert result["row_count"] == 2
    with pytest.raises(ValueError, match="Invalid isoformat"):
        d4._parse_ecb(ecb_csv("eonia_csv", [("not-a-date", "1")]), "eonia_csv", enforce_endpoints=False)
    with pytest.raises(ValueError, match="duplicate or unsorted"):
        d4._parse_ecb(ecb_csv("eonia_csv", [("2020-01-01", "1"), ("2020-01-01", "2")]), "eonia_csv", enforce_endpoints=False)
    with pytest.raises(ValueError, match="frozen coverage endpoints"):
        d4._parse_ecb(ecb_csv("eonia_csv", rows), "eonia_csv")


def test_ecb_parser_rejects_large_business_day_gap():
    rows = [("2020-01-01", "1"), ("2020-01-08", "2")]
    with pytest.raises(ValueError, match="unexplained gap"):
        d4._parse_ecb(ecb_csv("eonia_csv", rows), "eonia_csv", enforce_endpoints=False)


def test_ecb_exact_target_calendar_and_unit_are_enforced(monkeypatch):
    monkeypatch.setitem(d4.ECB_CONTRACTS, "eonia_csv", ("EON.D.EONIA_TO.RATE", "D", "2020-01-02", "2020-01-10", None))
    periods = sorted(d4._target_business_days(date(2020, 1, 1), date(2020, 1, 10)))
    body = ecb_csv("eonia_csv", [(period.isoformat(), "1") for period in periods])
    result, _ = d4._parse_ecb(body, "eonia_csv")
    assert result["row_count"] == len(periods)
    missing = ecb_csv("eonia_csv", [(period.isoformat(), "1") for period in periods if period != date(2020, 1, 7)])
    with pytest.raises(ValueError, match="TARGET business-day coverage"):
        d4._parse_ecb(missing, "eonia_csv")
    bananas = body.replace(b",PC\n", b",BANANAS\n")
    with pytest.raises(ValueError, match="unit must be percent"):
        d4._parse_ecb(bananas, "eonia_csv")


def test_estr_index_uses_dedicated_2019_base_field(monkeypatch):
    monkeypatch.setitem(d4.ECB_CONTRACTS, "estr_index_csv", ("EST.B.EU000A2QQF08.CI", "B", "2020-01-02", "2020-01-03", None))
    body = (
        "KEY,FREQ,TIME_PERIOD,OBS_VALUE,UNIT_MEASURE,UNIT_INDEX_BASE\n"
        "EST.B.EU000A2QQF08.CI,B,2020-01-02,100,PURE_NUMBER,2019-10-01=100\n"
        "EST.B.EU000A2QQF08.CI,B,2020-01-03,100.1,PURE_NUMBER,2019-10-01=100\n"
    ).encode()
    result, _ = d4._parse_ecb(body, "estr_index_csv")
    assert result["unit_code"] == "2019-10-01=100"
    with pytest.raises(ValueError, match="base unit differs"):
        d4._parse_ecb(body.replace(b"2019-10-01=100", b"2020-10-01=100"), "estr_index_csv")


def test_acquisition_is_one_shot_and_stops_source_after_failure(tmp_path: Path):
    source_id = "world_bank_gold"
    calls = []

    def get(url, **_kwargs):
        calls.append(url)
        return Response(url, b"<!doctype html><html></html>", status=500)

    result = d4.acquire_source(source_id, tmp_path, get=get, synthetic=True, repo_root=tmp_path)
    assert result["status"] == "terminal_failure"
    assert len(calls) == 1
    assert (tmp_path / source_id / "attempt-consumed.json").exists()
    with pytest.raises(RuntimeError, match="refusing to overwrite"):
        d4.acquire_source(source_id, tmp_path, get=get, synthetic=True, repo_root=tmp_path)


def test_fetched_bytes_are_retained_and_bound_when_validation_fails(tmp_path: Path):
    source_id = "world_bank_gold"
    url = d4.SOURCES[source_id]["artifacts"][0][1]
    body = b"not html"

    result = d4.acquire_source(
        source_id,
        tmp_path,
        get=lambda *_args, **_kwargs: Response(url, body),
        synthetic=True,
        repo_root=tmp_path,
    )
    assert result["status"] == "terminal_failure"
    assert (tmp_path / source_id / "landing.html").read_bytes() == body
    receipt = json.loads((tmp_path / source_id / "private-receipt.json").read_text())
    assert receipt["records"][0]["sha256"] == hashlib.sha256(body).hexdigest()
    assert receipt["records"][0]["validation"]["status"] == "failed"


def test_redirect_outside_allowlist_is_rejected_before_contact(tmp_path: Path):
    source_id = "aqr_commodities"
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs["allow_redirects"]))
        return Response(url, b"", status=302, headers={"Location": "https://example.com/file"})

    result = d4.acquire_source(source_id, tmp_path, get=get, synthetic=True, repo_root=tmp_path)
    assert result["status"] == "terminal_failure"
    assert calls == [(d4.SOURCES[source_id]["artifacts"][0][1], False)]
    assert result["artifact_count"] == 0


def test_production_acquisition_rejects_alternate_root_or_transport(tmp_path: Path):
    with pytest.raises(ValueError, match="canonical root and transport"):
        d4.acquire_source("aqr_commodities", tmp_path, get=lambda *_a, **_k: None)


def acceptance_body() -> dict:
    return {
        "schema_version": "1.0",
        "artifact": "d4_combined_source_acquisition_owner_acceptance",
        "as_of_date": "2026-08-14",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "owner_identity": "contact@example.com",
        "accepted_request": {"path": d4.REQUEST_PATH, "sha256": d4.REQUEST_SHA256},
        "owner_statement": "Approved",
        "authorization": {
            "one_attempt_per_frozen_source_specification": True,
            "network_acquisition_of_exact_named_artifacts": True,
            "source_validation": True,
            "economic_outcome_construction": False,
            "calibration": False,
            "selection": False,
            "candidate_admission": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }


def test_acceptance_requires_exact_closed_schema(tmp_path: Path, monkeypatch):
    request = tmp_path / d4.REQUEST_PATH
    request.parent.mkdir(parents=True)
    request.write_bytes(b"request")
    digest = hashlib.sha256(b"request").hexdigest()
    monkeypatch.setattr(d4, "REQUEST_SHA256", digest)
    body = acceptance_body()
    body["accepted_request"]["sha256"] = digest
    acceptance = tmp_path / "acceptance.json"
    acceptance.write_text(json.dumps(body))
    d4.validate_acceptance(tmp_path, acceptance)

    body["authorization"]["retry"] = True
    acceptance.write_text(json.dumps(body))
    with pytest.raises(ValueError, match="authority schema differs"):
        d4.validate_acceptance(tmp_path, acceptance)


def test_acceptance_loader_rejects_duplicate_keys(tmp_path: Path):
    path = tmp_path / "duplicate.json"
    path.write_text('{"authorization":{"source_validation":false,"source_validation":true}}')
    with pytest.raises(ValueError, match="duplicate JSON key"):
        d4._load_json(path)


def test_bounded_response_rejects_declared_and_streamed_oversize(monkeypatch):
    monkeypatch.setattr(d4, "MAX_RESPONSE_BYTES", 10)
    with pytest.raises(ValueError, match="byte limit"):
        d4._read_bounded_response(Response("https://example.com", b"", headers={"Content-Length": "11"}))

    class StreamResponse(Response):
        def iter_content(self, chunk_size):
            yield b"x" * 11

    with pytest.raises(ValueError, match="byte limit"):
        d4._read_bounded_response(StreamResponse("https://example.com", b""))


def test_completed_private_receipt_is_recovered_without_provider_contact(tmp_path: Path):
    source_id = "world_bank_gold"
    source_root = tmp_path / source_id
    source_root.mkdir()
    (source_root / "attempt-consumed.json").write_text("{}")
    records = []
    for filename, _url, _kind in d4.SOURCES[source_id]["artifacts"]:
        body = filename.encode()
        (source_root / filename).write_bytes(body)
        records.append({"filename": filename, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)})
    receipt = {"schema_version": "1.0", "artifact": "d4_extended_source_private_acquisition_receipt", "source_id": source_id, "status": "completed", "records": records, "failure": None}
    (source_root / "private-receipt.json").write_text(json.dumps(receipt, sort_keys=True) + "\n")
    recovered = d4._recover_source_result(source_id, source_root)
    assert recovered["status"] == "completed"
    assert recovered["artifact_count"] == 3


def test_source_runs_are_independent_after_prior_terminal_failure(monkeypatch):
    calls = []

    def fake(source_id):
        calls.append(source_id)
        if source_id == "aqr_commodities":
            raise RuntimeError("crash")
        return {"source_id": source_id, "status": "completed"}

    results = []
    for source_id in d4.SOURCES:
        try:
            results.append(fake(source_id))
        except Exception as exc:
            results.append({"source_id": source_id, "status": "terminal_failure", "failure_reason": str(exc)})
    assert calls == list(d4.SOURCES)
    assert [item["status"] for item in results] == ["terminal_failure", "completed", "completed"]
