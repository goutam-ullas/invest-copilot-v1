"""Acquire six fixed issuer documents for SP2a metadata research only."""

from __future__ import annotations

import hashlib
import html
import http.client
import json
import os
import platform
import re
import signal
import socket
import ssl
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parents[3]
RUN_ID = "SP2a_metadata_acquisition_v15_2026_08_10_run_1"
PRIVATE_ROOT = REPO_ROOT / "docs/fund/private/strategic-metadata-acquisition-v15"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v15-public-receipt-2026-08-10.json"
TERMINAL_STATE = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v15-terminal-state-2026-08-10.json"
MAX_BODY = 25_000_000
MAX_EXTRACTED_TEXT = 2_000_000
MAX_PDF_PAGES = 100
PARSE_TIMEOUT_SECONDS = 20
MAX_REDIRECTS = 3
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
EXPECTED_RUNTIME = ("cpython", "3.13.12", "Darwin", "arm64")
EXPECTED_EXECUTABLE_SHA256 = "acb9914e9834d6b97c2883689da32bc33fa0820c48d704193001671f2abb52b6"
EXPECTED_EXECUTABLE_PATH = str(
    REPO_ROOT / "services/api/private/runtimes/python-3.13.12-20260203/python/bin/python3.13"
)
LIBPYTHON = REPO_ROOT / "services/api/private/runtimes/python-3.13.12-20260203/python/lib/libpython3.13.dylib"
LIBPYTHON_SHA256 = "f309093c918a873ef11428e7098ccd74d0f317f49217fa8e4741cfbc3d2fc85a"
BOUND_TARGET_REGISTRY = REPO_ROOT / "services/api/app/fund_policy/strategic_metadata_acquisition_runtime_v4.py"
BOUND_TARGET_REGISTRY_SHA256 = "164ffb0d13ae7967e4acdf72ac0310b8a9a923a9f7dff163996916ccb15cc3e3"
CA_FILE = Path("/etc/ssl/cert.pem")
CA_FILE_SHA256 = "9dae8d76e55cb08991f2b672d58999ea15560d910759c16b544f843bdffbb994"
OPENSSL_VERSION = "OpenSSL 3.5.5 27 Jan 2026"
BOUND_STDLIB_HASHES = {
    "ssl": "6deea04be4d1a5070e25f2f1523a417474cff6c28128b28dd944fb3ec3d01140",
    "urllib.request": "32b65aa137d4c6d8b4bee2d2e794bd205a925d4f69109aacd648e3fe24f2a6af",
    "urllib.response": "7e6c3b6d7a95f0d74f5968f51a87adae8a51bf42390cdfec98c7a99203e7bb76",
    "urllib.error": "d12b3cc66af3f42a8ebe63e1c91d24f92c6237b6a93a3702938dffabd812d77b",
    "urllib.parse": "e6af7f475262f1de335bb2e41e26adb94d6103977cf5fe1ddc430dc6a3b1623f",
    "html": "923d82d821e75e8d235392c10c145ab8587927b3faf9c952bbd48081eebd8522",
    "html.parser": "9e905368ac7fdc15d335aa7678655ee397c955107fb3b8424f66d02824632c10",
    "http.client": "9a1c011d11aaea22df4b5e837274a25ac16f7d2f91759244feafdecce3ad22a1",
    "socket": "6d5e10b5bcd75b7a6a883a1819e3b47dda3f00621e8e7db365b96782fcf59ac3",
}
AUTHORITY = {
    "metadata_research_completed": True,
    "economic_return_values_used": False,
    "SP2b_admission": False,
    "calibration": False,
    "selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}
TARGETS = {
    "cash_EUR_overnight": {"ordinal": 1, "instrument_id": "cash-xtrackers-eur-overnight-1c", "ISIN": "LU0290358497", "benchmark": "Solactive_ESTR_plus_8_5_Daily_Total_Return", "URL": "https://etf.dws.com/en-gb/AssetDownload/Index/42e11275-ddf0-45d2-8319-ad55635c3a08/LU0290358497-GBB-FS-EN-2020-12-31.pdf", "content_type": "application/pdf", "provider": "DWS|LU0290358497", "return_allowed": True},
    "global_equity": {"ordinal": 2, "instrument_id": "global-equity-spdr-acwi-imi-acc", "ISIN": "IE00B3YLTY66", "benchmark": "MSCI_ACWI_IMI_Index", "URL": "https://www.ssga.com/uk/en_gb/institutional/etfs/state-street-spdr-msci-all-country-world-investable-market-ucits-etf-acc-spyi-gy", "content_type": "text/html", "provider": "State_Street|IE00B3YLTY66", "return_allowed": False},
    "nominal_EUR_government_bonds": {"ordinal": 3, "instrument_id": "nominal-government-bonds-ishares-core-eur", "ISIN": "IE00B4WXJJ64", "benchmark": "Bloomberg_Euro_Treasury_Bond_Index", "URL": "https://www.ishares.com/uk/individual/en/products/251740/ishares-core-govt-bond-ucits-etf", "content_type": "text/html", "provider": "BlackRock_iShares|IE00B4WXJJ64", "return_allowed": False},
    "EUR_inflation_linked_bonds": {"ordinal": 4, "instrument_id": "inflation-bonds-ishares-eur-linked", "ISIN": "IE00B0M62X26", "benchmark": "BBG_Euro_Government_Inflation_Linked_Bond_Index_EUR", "URL": "https://www.ishares.com/uk/professional/en/products/251739/ishares-inflation-linked-govt-bond-ucits-etf", "content_type": "text/html", "provider": "BlackRock_iShares|IE00B0M62X26", "return_allowed": False},
    "physical_gold": {"ordinal": 5, "instrument_id": "gold-ishares-physical-gold-etc", "ISIN": "IE00B4ND3602", "benchmark": "LBMA_Gold_Price", "URL": "https://www.ishares.com/uk/individual/en/products/258441/ishares-physical-gold-etc-fund", "content_type": "text/html", "provider": "BlackRock_iShares|IE00B4ND3602", "return_allowed": False},
    "broad_commodities": {"ordinal": 6, "instrument_id": "commodities-ishares-diversified-swap-de", "ISIN": "DE000A0H0728", "benchmark": "Bloomberg_Commodity_Euro_Total_Return_Index", "URL": "https://www.ishares.com/uk/professionals/en/products/251772/ishares-dow-jonesubs-commodity-swap-ucits-etf-de-fund", "content_type": "text/html", "provider": "BlackRock_iShares|DE000A0H0728", "return_allowed": True},
}

BENCHMARK_PATTERNS = {
    "cash_EUR_overnight": ("solactive", "estr", "daily total return"),
    "global_equity": ("msci acwi imi",),
    "nominal_EUR_government_bonds": ("bloomberg euro treasury bond",),
    "EUR_inflation_linked_bonds": ("bloomberg euro government inflation linked bond",),
    "physical_gold": ("lbma gold price",),
    "broad_commodities": ("bloomberg commodity", "total return"),
}
ALLOWED_REDIRECTS = {
    "cash_EUR_overnight": {
        TARGETS["cash_EUR_overnight"]["URL"],
        "https://etf.dws.com/download/asset/42e11275-ddf0-45d2-8319-ad55635c3a08",
    },
    "global_equity": {TARGETS["global_equity"]["URL"]},
    "nominal_EUR_government_bonds": {TARGETS["nominal_EUR_government_bonds"]["URL"]},
    "EUR_inflation_linked_bonds": {
        TARGETS["EUR_inflation_linked_bonds"]["URL"],
        "https://www.ishares.com/uk/professionals/en/products/251739/ishares-inflation-linked-govt-bond-ucits-etf",
    },
    "physical_gold": {TARGETS["physical_gold"]["URL"]},
    "broad_commodities": {TARGETS["broad_commodities"]["URL"]},
}


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def verify_runtime_and_sources(*, require_isolated: bool = False) -> dict[str, Any]:
    identity = (sys.implementation.name, platform.python_version(), platform.system(), platform.machine())
    executable = Path(sys.executable).resolve(strict=True)
    if (
        identity != EXPECTED_RUNTIME
        or str(executable) != EXPECTED_EXECUTABLE_PATH
        or sha256_bytes(executable.read_bytes()) != EXPECTED_EXECUTABLE_SHA256
    ):
        raise ValueError("runtime identity differs")
    if require_isolated and sys.flags.isolated != 1:
        raise ValueError("isolated Python mode is required")
    source_hash = sha256_bytes(BOUND_TARGET_REGISTRY.read_bytes())
    if source_hash != BOUND_TARGET_REGISTRY_SHA256:
        raise ValueError("target registry bytes differ")
    if ssl.OPENSSL_VERSION != OPENSSL_VERSION or sha256_bytes(CA_FILE.read_bytes()) != CA_FILE_SHA256:
        raise ValueError("TLS runtime or trust store differs")
    modules = {
        "ssl": ssl,
        "urllib.request": urllib.request,
        "urllib.response": __import__("urllib.response", fromlist=["response"]),
        "urllib.error": urllib.error,
        "urllib.parse": __import__("urllib.parse", fromlist=["parse"]),
        "html": html,
        "html.parser": __import__("html.parser", fromlist=["parser"]),
        "http.client": http.client,
        "socket": socket,
    }
    stdlib_hashes = {
        name: sha256_bytes(Path(module.__file__).resolve(strict=True).read_bytes())
        for name, module in modules.items()
    }
    if stdlib_hashes != BOUND_STDLIB_HASHES:
        raise ValueError("network or parser standard-library bytes differ")
    libpython_hash = sha256_bytes(LIBPYTHON.read_bytes())
    if libpython_hash != LIBPYTHON_SHA256 or not {"_ssl", "_socket"} <= set(sys.builtin_module_names):
        raise ValueError("built-in TLS or socket runtime differs")
    return {
        "runtime": identity,
        "executable_sha256": EXPECTED_EXECUTABLE_SHA256,
        "target_registry_sha256": source_hash,
        "CA_file_sha256": CA_FILE_SHA256,
        "OpenSSL_version": OPENSSL_VERSION,
        "stdlib_hashes": stdlib_hashes,
        "libpython_sha256": libpython_hash,
        "isolated_mode": bool(sys.flags.isolated),
    }
class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden_depth = 0
        self.text_bytes = 0

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag.casefold() in {"script", "style", "svg", "canvas", "iframe", "template", "noscript"}:
            self.hidden_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() in {"script", "style", "svg", "canvas", "iframe", "template", "noscript"}:
            self.hidden_depth = max(0, self.hidden_depth - 1)

    def handle_data(self, data: str) -> None:
        if self.hidden_depth == 0:
            self.text_bytes += len(data.encode("utf-8"))
            if self.text_bytes > MAX_EXTRACTED_TEXT:
                raise ValueError("extracted text limit exceeded")
            self.parts.append(data)


class BoundedRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_urls: set[str]) -> None:
        self.count = 0
        self.allowed_urls = allowed_urls

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        self.count += 1
        if self.count > MAX_REDIRECTS:
            raise ValueError("redirect limit exceeded")
        if urlsplit(newurl).scheme != "https" or newurl not in self.allowed_urls:
            raise ValueError("redirect target rejected")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def normalized_text(raw: bytes, content_type: str) -> str:
    if content_type == "application/pdf":
        raise ValueError("PDF parsing is outside this acquisition run")
    elif content_type == "text/html":
        parser = TextExtractor()
        parser.feed(raw.decode("utf-8", errors="strict"))
        text = " ".join(parser.parts)
    else:
        raise ValueError("content type differs")
    normalized = re.sub(r"\s+", " ", html.unescape(text)).strip()
    if len(normalized.encode("utf-8")) > MAX_EXTRACTED_TEXT:
        raise ValueError("extracted text limit exceeded")
    return normalized


def parse_with_timeout(raw: bytes, content_type: str) -> str:
    def timed_out(_signum, _frame):  # noqa: ANN001
        raise TimeoutError("document parsing timed out")

    previous = signal.signal(signal.SIGALRM, timed_out)
    signal.setitimer(signal.ITIMER_REAL, PARSE_TIMEOUT_SECONDS)
    try:
        return normalized_text(raw, content_type)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def network_with_deadline(operation):  # noqa: ANN001
    def timed_out(_signum, _frame):  # noqa: ANN001
        raise TimeoutError("network deadline exceeded")

    previous = signal.signal(signal.SIGALRM, timed_out)
    signal.setitimer(signal.ITIMER_REAL, 45)
    try:
        return operation()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def identity_and_fields(target_id: str, text: str) -> tuple[bool, list[dict[str, Any]]]:
    target = TARGETS[target_id]
    normalize = lambda value: re.sub(r"\s+", " ", value.casefold().replace("€", "euro ").replace("-", " "))
    folded = normalize(text)
    identity_tokens = [target["ISIN"].casefold(), *(normalize(token) for token in BENCHMARK_PATTERNS[target_id])]
    offsets = [folded.find(token) for token in identity_tokens]
    identity = all(offset >= 0 for offset in offsets) and max(offsets) - min(offsets) <= 10_000
    if not identity:
        return False, []
    source_locator = {
        "document_text_sha256": sha256_bytes(text.encode("utf-8")),
        "normalized_match_offsets": offsets,
        "maximum_span": max(offsets) - min(offsets),
    }
    fields = [
        {
            "field_name": "provider_and_identifier",
            "state": "SOURCE_BOUND_candidate",
            "normalized_string": target["provider"],
            "source_locator": source_locator,
        },
    ]
    return_type = None
    if target["return_allowed"] and target_id == "cash_EUR_overnight" and "capitalizing" in folded:
        return_type = "unresolved"
    elif target["return_allowed"] and "total return" in folded:
        return_type = "total_return"
    if return_type:
        fields.append(
            {
                "field_name": "return_type_and_distribution_reinvestment",
                "state": "SOURCE_BOUND_candidate",
                "normalized_string": return_type,
                "source_locator": source_locator,
            }
        )
    return True, sorted(fields, key=lambda item: item["field_name"])


def fetch_target(target_id: str) -> tuple[bytes, dict[str, Any], str]:
    target = TARGETS[target_id]
    allowed_urls = ALLOWED_REDIRECTS[target_id]
    redirect = BoundedRedirect(allowed_urls)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(CA_FILE))),
        redirect,
    )
    request = urllib.request.Request(
        target["URL"], headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
    )
    started = datetime.now(timezone.utc).isoformat()
    def acquire():
        with opener.open(request, timeout=30) as response:
            if response.status != 200:
                raise ValueError("HTTP status differs")
            raw_body = response.read(MAX_BODY + 1)
            if len(raw_body) > MAX_BODY:
                raise ValueError("body limit exceeded")
            observed_media_type = response.headers.get_content_type().lower()
            if observed_media_type != target["content_type"]:
                raise ValueError("content type differs")
            if response.headers.get("Content-Encoding", "identity").casefold() != "identity":
                raise ValueError("content encoding differs")
            observed_final_url = response.geturl()
            if observed_final_url not in allowed_urls or urlsplit(observed_final_url).scheme != "https":
                raise ValueError("final URL differs")
            return raw_body, observed_media_type, observed_final_url

    raw, media_type, final_url = network_with_deadline(acquire)
    if target["content_type"] == "application/pdf":
        text = ""
        identity, fields = False, []
    else:
        text = parse_with_timeout(raw, target["content_type"])
        identity, fields = identity_and_fields(target_id, text)
    record = {
        "target_id": target_id,
        "ordinal": target["ordinal"],
        "requested_url_sha256": sha256_bytes(target["URL"].encode("ascii")),
        "final_url_sha256": sha256_bytes(final_url.encode("ascii")),
        "redirect_count": redirect.count,
        "retrieval_started_at": started,
        "retrieval_completed_at": datetime.now(timezone.utc).isoformat(),
        "HTTP_status": 200,
        "content_type": media_type,
        "raw_sha256": sha256_bytes(raw),
        "raw_bytes": len(raw),
        "text_sha256": sha256_bytes(text.encode("utf-8")),
        "identity_gate_passed": identity,
        "fields": fields,
        "status": (
            "DOCUMENT_ACQUIRED_UNPARSED"
            if target["content_type"] == "application/pdf"
            else "SUCCESS_SOURCE_CANDIDATES" if identity and fields else "IDENTITY_OR_FIELD_GAP"
        ),
    }
    return raw, record, text


def write_exclusive(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())


def fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def main() -> None:
    runtime_evidence = verify_runtime_and_sources(require_isolated=True)
    private_staging = PRIVATE_ROOT.with_name(f".{PRIVATE_ROOT.name}.staging")
    if any(path.exists() for path in (PRIVATE_ROOT, private_staging, PUBLIC_RECEIPT, TERMINAL_STATE)):
        raise RuntimeError("metadata v15 one-shot output is occupied")
    write_exclusive(
        TERMINAL_STATE,
        canonical_bytes({"artifact": "strategic_metadata_v15_terminal_state", "run_id": RUN_ID, "state": "RUNNING"}),
    )
    fsync_directory(TERMINAL_STATE.parent)
    private_staging.mkdir(parents=True, mode=0o700)
    fsync_directory(private_staging.parent)
    records = []
    raw_hashes = {}
    try:
        for target_id in sorted(TARGETS, key=lambda key: TARGETS[key]["ordinal"]):
            raw, record, text = fetch_target(target_id)
            basename = f"target-{record['ordinal']:02d}-{target_id}"
            write_exclusive(private_staging / f"{basename}.raw", raw)
            write_exclusive(private_staging / f"{basename}.txt", text.encode("utf-8"))
            records.append(record)
            raw_hashes[target_id] = record["raw_sha256"]
        private_result = {
            "schema_version": "1.0",
            "artifact": "strategic_policy_metadata_acquisition_v15_private_result",
            "run_id": RUN_ID,
            "targets": records,
            "runtime_evidence": runtime_evidence,
            "authority": AUTHORITY,
        }
        private_bytes = canonical_bytes(private_result)
        write_exclusive(private_staging / "result.json", private_bytes)
        fsync_directory(private_staging)
        os.replace(private_staging, PRIVATE_ROOT)
        fsync_directory(PRIVATE_ROOT.parent)
        receipt = {
            "schema_version": "1.0",
            "artifact": "strategic_policy_metadata_acquisition_v15_public_receipt",
            "as_of_date": "2026-08-10",
            "run_id": RUN_ID,
            "target_count": len(records),
            "status_counts": {
                status: sum(record["status"] == status for record in records)
                for status in sorted({record["status"] for record in records})
            },
            "field_names_by_target": {
                record["target_id"]: [field["field_name"] for field in record["fields"]]
                for record in records
            },
            "raw_document_tree_sha256": sha256_bytes(canonical_bytes(raw_hashes)),
            "private_result_sha256": sha256_bytes(private_bytes),
            "commit_status": "PENDING_TERMINAL_STATE",
            "authority": AUTHORITY,
        }
        receipt_bytes = canonical_bytes(receipt)
        receipt_staging = PUBLIC_RECEIPT.with_name(PUBLIC_RECEIPT.name + ".next")
        write_exclusive(receipt_staging, receipt_bytes)
        terminal = {
            "schema_version": "1.0",
            "artifact": "strategic_metadata_v15_terminal_state",
            "run_id": RUN_ID,
            "state": "COMPLETED",
            "private_result_sha256": sha256_bytes(private_bytes),
            "public_receipt_sha256": sha256_bytes(receipt_bytes),
            "authority": AUTHORITY,
        }
        staging = TERMINAL_STATE.with_name(TERMINAL_STATE.name + ".next")
        write_exclusive(staging, canonical_bytes(terminal))
        os.replace(receipt_staging, PUBLIC_RECEIPT)
        fsync_directory(PUBLIC_RECEIPT.parent)
        os.replace(staging, TERMINAL_STATE)
        fsync_directory(TERMINAL_STATE.parent)
    except BaseException as exc:
        failed = {
            "schema_version": "1.0",
            "artifact": "strategic_metadata_v15_terminal_state",
            "run_id": RUN_ID,
            "state": "FAILED_TERMINAL",
            "failure_class": type(exc).__name__,
            "completed_target_count": len(records),
            "private_root_published": PRIVATE_ROOT.is_dir(),
            "private_result_sha256": (
                sha256_bytes((PRIVATE_ROOT / "result.json").read_bytes())
                if (PRIVATE_ROOT / "result.json").is_file()
                else None
            ),
            "public_receipt_published": PUBLIC_RECEIPT.is_file(),
            "public_receipt_sha256": (
                sha256_bytes(PUBLIC_RECEIPT.read_bytes()) if PUBLIC_RECEIPT.is_file() else None
            ),
            "authority": {**AUTHORITY, "metadata_research_completed": False},
        }
        staging = TERMINAL_STATE.with_name(TERMINAL_STATE.name + ".next")
        staging.unlink(missing_ok=True)
        write_exclusive(staging, canonical_bytes(failed))
        os.replace(staging, TERMINAL_STATE)
        fsync_directory(TERMINAL_STATE.parent)
        raise


if __name__ == "__main__":
    main()
