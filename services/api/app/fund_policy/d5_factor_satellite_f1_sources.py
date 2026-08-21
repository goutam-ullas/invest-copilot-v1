"""Bounded official-document registry for surviving F1 expressions."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Mapping


MAX_DOCUMENT_BYTES = 12_000_000
SOURCE_REGISTRY = (
    {
        "source_id": "avwc_prospectus",
        "factor_class": "qv_long_only",
        "isin": "IE000RJECXS5",
        "document_type": "prospectus",
        "filename": "avwc-prospectus.pdf",
        "url": "https://res.avantisinvestors.com/avantis/ucits-etfs/American-Century-ICAV-Consolidated-Prospectus-EN-Germany.pdf",
    },
    {
        "source_id": "avwc_kid_nl",
        "factor_class": "qv_long_only",
        "isin": "IE000RJECXS5",
        "document_type": "priips_kid_nl",
        "filename": "avwc-kid-nl.pdf",
        "url": "https://res.avantisinvestors.com/avantis/ucits-etfs/PRIIP-Avantis-Global-Equity-UCITS-ETF-NL.pdf",
    },
    {
        "source_id": "is3r_prospectus",
        "factor_class": "global_momentum",
        "isin": "IE00BP3QZ825",
        "document_type": "prospectus",
        "filename": "is3r-prospectus.pdf",
        "url": "https://www.ishares.com/de/privatanleger/de/literature/prospectus/ishares-iv-plc-prospectus-en.pdf?siteEntryPassthrough=true&switchLocale=y",
    },
    {
        "source_id": "is3r_kid_en",
        "factor_class": "global_momentum",
        "isin": "IE00BP3QZ825",
        "document_type": "priips_kid_en",
        "filename": "is3r-kid-en.pdf",
        "url": "https://www.ishares.com/de/privatanleger/de/literature/kiid/eu-priips-ishares-edge-msci-world-momentum-factor-ucits-etf-usd-acc-ie00bp3qz825-en.pdf?siteEntryPassthrough=true&switchLocale=y",
    },
)
AUTHORITY = {
    "historical_outcome_access": False,
    "candidate_admission": False,
    "allocation": False,
    "automatic_portfolio_use": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}
ENTRY_KEYS = (
    "source_id",
    "factor_class",
    "isin",
    "document_type",
    "filename",
    "url",
    "content_type",
    "byte_count",
    "sha256",
    "pdf_structure_verified",
    "consumer_boundary",
)
MANIFEST_KEYS = (
    "schema_version",
    "artifact",
    "program_id",
    "retrieved_at_utc",
    "entries",
    "consumer_boundary",
    "manifest_sha256",
)
SHA256_RE = re.compile(r"[0-9a-f]{64}")


def validate_pdf_response(source: Mapping[str, Any], body: bytes, content_type: str) -> dict[str, Any]:
    if source not in SOURCE_REGISTRY:
        raise ValueError("source is outside the exact registry")
    if not isinstance(body, bytes) or not body.startswith(b"%PDF-"):
        raise ValueError("official source response is not a PDF")
    if not body or len(body) > MAX_DOCUMENT_BYTES:
        raise ValueError("official source response size is outside bounds")
    if not isinstance(content_type, str) or not content_type.lower().startswith("application/pdf"):
        raise ValueError("official source media type is not PDF")
    tail = body[-4096:]
    if (
        b"/Type" not in body
        or b"/Catalog" not in body
        or b"startxref" not in tail
        or not tail.rstrip().endswith(b"%%EOF")
    ):
        raise ValueError("official source PDF structure is incomplete")
    return {
        "source_id": source["source_id"],
        "factor_class": source["factor_class"],
        "isin": source["isin"],
        "document_type": source["document_type"],
        "filename": source["filename"],
        "url": source["url"],
        "content_type": content_type,
        "byte_count": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
        "pdf_structure_verified": True,
        "consumer_boundary": "REGULATORY_METADATA_ONLY_NO_PERFORMANCE_EXTRACTION",
    }


def build_public_receipt(manifest: Mapping[str, Any]) -> dict[str, Any]:
    if set(manifest) != set(MANIFEST_KEYS):
        raise ValueError("private manifest schema differs")
    if (
        manifest.get("schema_version") != "1.0"
        or manifest.get("artifact") != "d5_factor_satellite_f1_private_official_source_manifest"
        or manifest.get("program_id") != "d5_factor_satellite_dose:f1:sources:v1"
        or manifest.get("consumer_boundary") != "REGULATORY_METADATA_ONLY_NO_PERFORMANCE_EXTRACTION"
    ):
        raise ValueError("private manifest identity differs")
    entries = manifest.get("entries")
    if not isinstance(entries, list) or len(entries) != len(SOURCE_REGISTRY):
        raise ValueError("private manifest must contain the exact source count")
    expected_ids = [item["source_id"] for item in SOURCE_REGISTRY]
    if [item.get("source_id") for item in entries] != expected_ids:
        raise ValueError("private manifest source order differs")
    for expected, actual in zip(SOURCE_REGISTRY, entries, strict=True):
        if set(actual) != set(ENTRY_KEYS):
            raise ValueError("private manifest entry schema differs")
        for key in ("factor_class", "isin", "document_type", "filename", "url"):
            if actual.get(key) != expected[key]:
                raise ValueError("private manifest source identity differs")
        if actual.get("pdf_structure_verified") is not True:
            raise ValueError("private manifest lacks PDF structural verification")
        if actual.get("consumer_boundary") != "REGULATORY_METADATA_ONLY_NO_PERFORMANCE_EXTRACTION":
            raise ValueError("private manifest consumer boundary differs")
        if (
            not isinstance(actual.get("content_type"), str)
            or not actual["content_type"].lower().startswith("application/pdf")
            or isinstance(actual.get("byte_count"), bool)
            or not isinstance(actual.get("byte_count"), int)
            or not 5 <= actual["byte_count"] <= MAX_DOCUMENT_BYTES
        ):
            raise ValueError("private manifest response metadata differs")
        sha = actual.get("sha256")
        if not isinstance(sha, str) or SHA256_RE.fullmatch(sha) is None:
            raise ValueError("private manifest hash differs")
    private_manifest_sha256 = manifest.get("manifest_sha256")
    if not isinstance(private_manifest_sha256, str) or SHA256_RE.fullmatch(private_manifest_sha256) is None:
        raise ValueError("private manifest binding differs")
    preimage = dict(manifest)
    preimage.pop("manifest_sha256")
    actual_manifest_sha256 = hashlib.sha256(
        json.dumps(preimage, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    ).hexdigest()
    if private_manifest_sha256 != actual_manifest_sha256:
        raise ValueError("private manifest self-binding differs")
    payload = {
        "schema_version": "1.0",
        "artifact": "d5_factor_satellite_f1_official_source_receipt",
        "program_id": "d5_factor_satellite_dose:f1:sources:v1",
        "private_manifest_sha256": private_manifest_sha256,
        "source_count": len(entries),
        "source_bindings": [
            {
                "source_id": item["source_id"],
                "factor_class": item["factor_class"],
                "isin": item["isin"],
                "document_type": item["document_type"],
                "byte_count": item["byte_count"],
                "sha256": item["sha256"],
            }
            for item in entries
        ],
        "authority": dict(AUTHORITY),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    payload["content_sha256"] = hashlib.sha256(encoded).hexdigest()
    return payload
