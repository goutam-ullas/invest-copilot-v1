from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import d5_factor_satellite_f1_sources as sources


pytestmark = pytest.mark.unit


def _pdf(label=b"synthetic"):
    return b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Label (" + label + b") >>\nendobj\nstartxref\n0\n%%EOF\n"


def _manifest():
    entries = [sources.validate_pdf_response(item, _pdf(), "application/pdf") for item in sources.SOURCE_REGISTRY]
    value = {
        "schema_version": "1.0",
        "artifact": "d5_factor_satellite_f1_private_official_source_manifest",
        "program_id": "d5_factor_satellite_dose:f1:sources:v1",
        "retrieved_at_utc": "2026-08-16T00:00:00Z",
        "entries": entries,
        "consumer_boundary": "REGULATORY_METADATA_ONLY_NO_PERFORMANCE_EXTRACTION",
    }
    value["manifest_sha256"] = hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    ).hexdigest()
    return value


def test_registry_contains_only_surviving_two_expressions_and_four_documents():
    assert len(sources.SOURCE_REGISTRY) == 4
    assert {item["isin"] for item in sources.SOURCE_REGISTRY} == {"IE000RJECXS5", "IE00BP3QZ825"}
    assert {item["document_type"] for item in sources.SOURCE_REGISTRY} == {
        "prospectus", "priips_kid_nl", "priips_kid_en"
    }


@pytest.mark.parametrize(
    "body,content_type,match",
    [
        (b"html", "application/pdf", "not a PDF"),
        (b"%PDF-valid", "text/html", "media type"),
        (b"%PDF-valid", "application/pdf", "structure"),
        (b"%PDF-" + b"x" * sources.MAX_DOCUMENT_BYTES, "application/pdf", "size"),
    ],
)
def test_pdf_response_fails_closed(body, content_type, match):
    with pytest.raises(ValueError, match=match):
        sources.validate_pdf_response(sources.SOURCE_REGISTRY[0], body, content_type)


def test_public_receipt_is_deterministic_and_has_no_document_body_or_outcome_authority():
    first = sources.build_public_receipt(_manifest())
    second = sources.build_public_receipt(_manifest())
    assert first == second
    assert first["source_count"] == 4
    assert not any(first["authority"].values())
    encoded = json.dumps(first, sort_keys=True)
    assert "%PDF" not in encoded and "return" not in encoded.lower()


@pytest.mark.parametrize(
    "mutation,match",
    [
        (lambda x: x["entries"].reverse(), "order differs"),
        (lambda x: x["entries"][0].__setitem__("isin", "SUBSTITUTE"), "identity differs"),
        (lambda x: x["entries"][0].__setitem__("pdf_structure_verified", False), "PDF structural verification"),
        (lambda x: x["entries"][0].__setitem__("consumer_boundary", "PERFORMANCE"), "consumer boundary"),
        (lambda x: x.__setitem__("manifest_sha256", "bad"), "binding differs"),
        (lambda x: x.__setitem__("manifest_sha256", "0" * 64), "self-binding differs"),
        (lambda x: x["entries"][0].__setitem__("byte_count", 0), "response metadata"),
        (lambda x: x["entries"][0].__setitem__("extra", False), "entry schema"),
    ],
)
def test_manifest_substitutions_fail_closed(mutation, match):
    value = copy.deepcopy(_manifest())
    mutation(value)
    with pytest.raises(ValueError, match=match):
        sources.build_public_receipt(value)
