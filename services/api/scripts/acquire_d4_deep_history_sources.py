"""Acquire the two exact public D4 sources and record transport provenance."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import tempfile
from datetime import datetime, timezone

import requests


SOURCES = {
    "jst": (
        "JSTdatasetR6.dta",
        "https://www.macrohistory.net/app/download/9834512469/JSTdatasetR6.dta",
    ),
    "ken_french": (
        "F-F_Research_Data_Factors_CSV.zip",
        "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip",
    ),
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-root", type=pathlib.Path, required=True)
    parser.add_argument("--receipt", type=pathlib.Path, required=True)
    args = parser.parse_args()
    root = args.output_root.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    records = {}
    for source_id, (filename, url) in SOURCES.items():
        response = requests.get(
            url, timeout=180, headers={"User-Agent": "invest-copilot-research/1.0"},
        )
        response.raise_for_status()
        body = response.content
        if len(body) < 10_000:
            raise RuntimeError(f"{source_id} response is unexpectedly small")
        descriptor, temporary = tempfile.mkstemp(prefix=f".{filename}.", dir=root)
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(body)
                handle.flush()
                os.fsync(handle.fileno())
            target = root / filename
            os.replace(temporary, target)
            os.chmod(target, 0o600)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        records[source_id] = {
            "requested_url": url,
            "final_url": response.url,
            "http_status": response.status_code,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "tls_verified": True,
            "etag": response.headers.get("ETag"),
            "last_modified": response.headers.get("Last-Modified"),
            "response_date": response.headers.get("Date"),
            "content_type": response.headers.get("Content-Type"),
            "content_length_header": response.headers.get("Content-Length"),
            "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
            "official_provider_checksum_captured": None,
        }
    receipt = {
        "schema_version": "1.0",
        "artifact": "d4_deep_history_transport_acquisition_receipt",
        "provenance_level": "provider_URL_TLS_transport_checksum_not_captured",
        "sources": records,
        "controls": {
            "portfolio_outcomes_computed": False,
            "allocation_authorized": False,
            "deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }
    args.receipt.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
