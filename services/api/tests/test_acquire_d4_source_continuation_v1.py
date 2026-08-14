from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import acquire_d4_source_continuation_v1 as continuation


pytestmark = pytest.mark.unit


def test_continuation_has_exactly_seven_new_disjoint_endpoints():
    urls = [url for config in continuation.CONTINUATION.values() for _, url, _ in config["artifacts"]]
    assert len(urls) == len(set(urls)) == 7
    assert set(urls).isdisjoint(continuation.CONTACTED_PREDECESSOR_URLS)


def test_retained_payloads_validate_under_corrected_exact_semantics():
    aqr = continuation._validate_retained("aqr_commodities")
    gold = continuation._validate_retained("world_bank_gold")
    eonia = continuation._validate_retained("ecb_cash")
    assert aqr["row_count"] == 1780
    assert gold["row_count"] == 780
    assert eonia["row_count"] == 5311


def test_aqr_mixed_date_encoding_and_exact_header_are_required(tmp_path: Path):
    original = continuation.RETAINED["aqr_commodities"]
    assert continuation._parse_aqr_date("1877-02-28").year == 1877
    with pytest.raises(ValueError, match="month key type"):
        continuation._parse_aqr_date(1.5)
    assert original[1] == "eeb89c65fa7dca2bfbbebb7af2cbecade7b470d6a4da52883e9413a162b5fe75"


def test_world_bank_month_parser_is_exact():
    assert continuation._parse_world_bank_month("1960M01").isoformat() == "1960-01-01"
    for invalid in ("1960-01", "1960M1", 196001):
        with pytest.raises((ValueError, TypeError)):
            continuation._parse_world_bank_month(invalid)


def test_acceptance_is_closed_and_exact(monkeypatch, tmp_path: Path):
    request = tmp_path / continuation.REQUEST_PATH
    request.parent.mkdir(parents=True)
    request.write_text("request")
    digest = continuation.predecessor.sha256_bytes(b"request")
    acceptance = json.loads((continuation.REPO_ROOT / continuation.ACCEPTANCE_PATH).read_text())
    acceptance["accepted_request"]["sha256"] = digest
    acceptance["authorization"]["trades"] = True
    path = tmp_path / continuation.ACCEPTANCE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(acceptance))
    monkeypatch.setattr(continuation, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(continuation, "REQUEST_SHA256", digest)
    with pytest.raises(ValueError, match="authority differs"):
        continuation.validate_acceptance()


def test_production_run_rejects_alternate_transport_or_root(tmp_path: Path):
    with pytest.raises(ValueError, match="canonical transport and root"):
        continuation._run_source("aqr_commodities", get=lambda *_a, **_k: None, output_root=tmp_path)


def test_completed_continuation_receipt_recovers_without_network(tmp_path: Path):
    source_id = "aqr_commodities"
    source_root = tmp_path / source_id
    source_root.mkdir()
    (source_root / "continuation-attempt-consumed.json").write_text("{}")
    filename = continuation.CONTINUATION[source_id]["artifacts"][0][0]
    body = b"context"
    (source_root / filename).write_bytes(body)
    url = continuation.CONTINUATION[source_id]["artifacts"][0][1]
    record = {"filename": filename, "requested_url": url, "final_url": url, "redirect_chain": [], "retrieved_at": "2026-08-14T20:00:00+00:00", "http_status": 200, "headers": {}, "bytes": len(body), "sha256": continuation.predecessor.sha256_bytes(body), "validation": {"status": "passed"}}
    receipt = {"schema_version": "1.0", "artifact": "d4_source_continuation_private_receipt", "source_id": source_id, "status": "completed", "retained_validation": continuation._validate_retained(source_id), "records": [record], "failure": None}
    (source_root / "private-receipt.json").write_text(json.dumps(receipt, sort_keys=True) + "\n")
    result = continuation._recover_source_result(source_id, source_root)
    assert result["status"] == "completed"
    assert result["new_artifact_count"] == 1


class Response:
    def __init__(self, url, status=200, body=b"", headers=None):
        self.url = url
        self.status_code = status
        self.content = body
        self.headers = headers or {}


def test_redirect_to_predecessor_endpoint_is_rejected_before_contact():
    start = continuation.CONTINUATION["aqr_commodities"]["artifacts"][0][1]
    forbidden = continuation.predecessor.SOURCES["aqr_commodities"]["artifacts"][0][1]
    calls = []

    def get(url, **_kwargs):
        calls.append(url)
        return Response(url, status=302, headers={"Location": forbidden})

    with pytest.raises(ValueError, match="reserved D4 endpoint"):
        continuation._fetch(start, continuation.CONTINUATION["aqr_commodities"]["hosts"], get)
    assert calls == [start]


def test_marker_exists_before_first_continuation_request(tmp_path: Path):
    source_id = "aqr_commodities"
    url = continuation.CONTINUATION[source_id]["artifacts"][0][1]

    def get(_url, **_kwargs):
        assert (tmp_path / source_id / "continuation-attempt-consumed.json").exists()
        return Response(url, body=b"<!doctype html><html>data library simulated</html>")

    result = continuation._run_source(source_id, get=get, synthetic=True, output_root=tmp_path)
    assert result["status"] == "completed"


def pdf_bytes(text: str) -> bytes:
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(content)).encode("ascii") + b" >>\nstream\n" + content + b"\nendstream",
    ]
    body = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, value in enumerate(objects, 1):
        offsets.append(len(body))
        body.extend(f"{index} 0 obj\n".encode("ascii") + value + b"\nendobj\n")
    xref = len(body)
    body.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        body.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    body.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return bytes(body)


def test_compounding_pdf_requires_exact_document_identity():
    good = pdf_bytes("Compounded euro short-term rate calculation rules")
    assert continuation.validate_new_artifact("ecb_cash", "compounding-rules.pdf", "pdf", good)["file_type"] == "pdf"
    bad = pdf_bytes("Unrelated document")
    with pytest.raises(ValueError, match="PDF identity differs"):
        continuation.validate_new_artifact("ecb_cash", "compounding-rules.pdf", "pdf", bad)
