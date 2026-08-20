#!/usr/bin/env python3
"""Acquire exact public BNP operational documents without reading outcomes."""

from __future__ import annotations

import hashlib
import json
import urllib.request
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PRIVATE_ROOT = ROOT / "services" / "api" / ".fund-runtime" / "v17-g1-bnp-operational-documents"
OUTPUT = ROOT / "docs" / "fund" / "v17-g1-bnp-operational-document-receipt-v1-2026-08-18.json"
PRODUCT_PAGE_URL = (
    "https://www.bnpparibas-am.com/en-nl/fundsheet/o/"
    "bnp-paribas-easy-managed-futures-ucits-etf-c-lu3307218399"
)
PRODUCT_PAGE_FILENAME = "bnp-managed-futures-netherlands-product-page.html"
PRODUCT_PAGE_MARKERS = (
    'data-isincode="lu3307218399"',
    '"PV_NL-FSE;ENG;NLD"',
    '"IP_NL-FAD;ENG;NLD"',
)

DOCUMENTS = (
    {
        "role": "prospectus_notice_not_full_prospectus",
        "publication_date": "2026-08-04",
        "url": "https://docfinder.bnpparibas-am.com/api/files/f8821977-0c94-4bb8-89e0-ab3d4b51edd4/512",
        "filename": "bnp-managed-futures-prospectus-notice-2026-08-04.pdf",
    },
    {
        "role": "umbrella_annual_report",
        "publication_date": "2025-12-31",
        "url": "https://docfinder.bnpparibas-am.com/api/files/36d56fba-91d0-42e1-9f4e-d6b7e3bbf21e/512",
        "filename": "bnp-paribas-easy-annual-report-2025-12-31.pdf",
    },
    {
        "role": "umbrella_semiannual_report",
        "publication_date": "2025-06-30",
        "url": "https://docfinder.bnpparibas-am.com/api/files/9d7bd59b-6b2e-498d-a6e0-dc1ec88cfd0d/1024",
        "filename": "bnp-paribas-easy-semiannual-report-2025-06-30.pdf",
    },
)


def _download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "invest-copilot-research/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        content_type = response.headers.get_content_type()
        raw = response.read()
    if content_type != "application/pdf" or not raw.startswith(b"%PDF-"):
        raise RuntimeError(f"official document was not a PDF: {url}")
    return raw


def _download_product_page(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "invest-copilot-research/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        content_type = response.headers.get_content_type()
        raw = response.read()
    if content_type != "text/html":
        raise RuntimeError("official product page was not HTML")
    text = raw.decode("utf-8")
    missing = [marker for marker in PRODUCT_PAGE_MARKERS if marker not in text]
    if missing:
        raise RuntimeError(f"official product page markers missing: {missing}")
    return raw


def main() -> int:
    PRIVATE_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    product_page_raw = _download_product_page(PRODUCT_PAGE_URL)
    product_page_path = PRIVATE_ROOT / PRODUCT_PAGE_FILENAME
    product_page_path.write_bytes(product_page_raw)
    product_page_path.chmod(0o600)
    records = []
    for document in DOCUMENTS:
        raw = _download(document["url"])
        path = PRIVATE_ROOT / document["filename"]
        path.write_bytes(raw)
        path.chmod(0o600)
        records.append({
            "role": document["role"],
            "publication_date": document["publication_date"],
            "official_url": document["url"],
            "private_filename": document["filename"],
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        })
    payload = {
        "artifact": "v17_g1_bnp_operational_document_receipt_v1",
        "as_of": date.today().isoformat(),
        "exact_product_isin": "LU3307218399",
        "official_netherlands_product_page": {
            "official_url": PRODUCT_PAGE_URL,
            "private_filename": PRODUCT_PAGE_FILENAME,
            "bytes": len(product_page_raw),
            "sha256": hashlib.sha256(product_page_raw).hexdigest(),
            "verified_markers": list(PRODUCT_PAGE_MARKERS),
            "interpretation": (
                "The official Netherlands-locale page identifies the exact ISIN and "
                "NLD financial-intermediary/adviser profiles. This proves page availability "
                "only, not legal registration, retail distribution, or owner eligibility."
            ),
        },
        "records": records,
        "source_context": (
            "Official BNP Paribas Asset Management docfinder URLs discovered during bounded "
            "public-document diligence. The separately bound Netherlands product page proves "
            "only exact-ISIN page availability and NLD profile markers; this receipt does not "
            "claim that the static page itself exposes each document URL. The prospectus item "
            "is explicitly a notice, not the full prospectus. The reports are umbrella "
            "reports dated before the exact product's 2026 launch and cannot provide its history."
        ),
        "outcome_boundary": (
            "Files were acquired and hash-bound for operational diligence. No performance, "
            "return, NAV, holdings, or frontier value was extracted or consumed."
        ),
        "authority": {
            "public_document_acquisition": True,
            "outcome_use": False,
            "account_or_portfolio_requests": False,
            "account_data_retained": False,
            "orders": False,
            "trades": False,
        },
    }
    raw = json.dumps(payload, indent=2, sort_keys=True).encode() + b"\n"
    OUTPUT.write_bytes(raw)
    print(json.dumps({
        "path": str(OUTPUT),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "documents": len(records),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
