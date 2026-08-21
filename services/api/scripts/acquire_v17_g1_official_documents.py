#!/usr/bin/env python3
"""Acquire the exact official documents for the two IBKR-resolved G1 candidates."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[3]
PRIVATE = ROOT / "services/api/.fund-runtime/v17-g1-official-documents"
PUBLIC = ROOT / "docs/fund/v17-g1-official-document-receipt-v1-2026-08-18.json"
MAX_BYTES = 30_000_000

SOURCES = (
    ("man_factsheet", "LU0424370004", "https://www.man.com/document?doc-type=TAR&instrument=rs9786&locale=en"),
    ("man_kid", "LU0424370004", "https://www.man.com/document?doc-type=KEY&instrument=se422050&locale=de-de&pdf="),
    ("bnp_kid", "LU3307218399", "https://docfinder.bnpparibas-am.com/api/files/82926640-ec67-4560-9f20-4288cdb43604/1024"),
    ("bnp_kid_nl", "LU3307218399", "https://docfinder.bnpparibas-am.com/api/files/b53d733d-0cfa-40cf-8f0b-77209da40cf2/512"),
)


def _write(path: Path, body: bytes) -> None:
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    except BaseException:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass
        raise


def main() -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(PRIVATE, 0o700)
    rows = []
    for name, isin, url in SOURCES:
        request = Request(url, headers={"User-Agent": "Mozilla/5.0 personal-fund-research/1.0"})
        with urlopen(request, timeout=45) as response:
            final = response.geturl()
            requested_host = urlsplit(url).hostname
            final_host = urlsplit(final).hostname
            if urlsplit(final).scheme != "https" or final_host != requested_host:
                raise RuntimeError(f"{name} escaped exact HTTPS host")
            body = response.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise RuntimeError(f"{name} exceeds size limit")
            content_type = response.headers.get_content_type()
        suffix = ".pdf" if body.startswith(b"%PDF-") else ".html"
        path = PRIVATE / f"{name}{suffix}"
        _write(path, body)
        rows.append({
            "source_id": name,
            "isin": isin,
            "requested_url": url,
            "final_url": final,
            "content_type": content_type,
            "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
            "private_filename": path.name,
        })
    artifact = {
        "artifact": "v17_g1_official_document_receipt_v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "sources": rows,
        "private_root": "services/api/.fund-runtime/v17-g1-official-documents",
        "raw_documents_redistributed": False,
        "authority": {"research": True, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    raw = json.dumps(artifact, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    _write(PUBLIC, raw)
    print(json.dumps({"path": str(PUBLIC), "sha256": hashlib.sha256(raw).hexdigest(), "source_count": len(rows)}, sort_keys=True))


if __name__ == "__main__":
    main()
