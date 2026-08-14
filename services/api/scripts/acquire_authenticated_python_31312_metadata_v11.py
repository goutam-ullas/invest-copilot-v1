"""Direct-TLS, metadata-only acquisition for CPython 3.13.12 sources."""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
import hashlib
import http.client
import json
import os
import socket
import ssl
import stat
import time
from typing import Any
from urllib.parse import urlsplit


URLS = (
    "https://www.python.org/downloads/release/python-31312/",
    "https://www.python.org/ftp/python/3.13.12/",
    "https://api.github.com/repos/astral-sh/python-build-standalone/releases?per_page=20",
    "https://formulae.brew.sh/api/formula/contact@example.com",
)
ALLOWED_HOSTS = ("www.python.org", "api.github.com", "formulae.brew.sh")
RUN_ID = "pilot-project_owner-python-31312-metadata-v11-001"
NONCE = "e29d1d765aaab95568aa75ca01df4c2cad317c158147a7855af5634ec0e1928b"
WORKSPACE_ROOT = "${PROJECT_ROOT}"
OUTPUT_CHILD = "authenticated-python-31312-metadata-v11"
PRIVATE_LEAF = "source-metadata.json"
TERMINAL_LEAF = "terminal-receipt.json"
PUBLIC_PATH = "docs/fund/fund-authenticated-python-31312-acquisition-metadata-v11-result-2026-08-10.json"
PER_LIMIT = 2 * 1024 * 1024
AGGREGATE_LIMIT = 6 * 1024 * 1024
DEADLINE_SECONDS = 10.0
USER_AGENT = "invest-copilot-fund-runtime-metadata-v11/1.0"

REQUEST_PATH = "docs/fund/fund-authenticated-python-31312-acquisition-metadata-v11-owner-decision-request-2026-08-10.json"
REQUEST_SHA256 = "b071f6482389b51ef9b48bef6a202bc313e33500891788b9d3d4a4c70bf24f1c"
REQUEST_REVIEW_PATH = "docs/fund/fund-authenticated-python-31312-acquisition-metadata-v11-owner-decision-request-independent-review-2026-08-10.json"
REQUEST_REVIEW_SHA256 = "6f2ee9ca32e90d7e40cfb5ef3b289daae21419116e593829b81b7a611ae32b62"
ACCEPTANCE_PATH = "docs/fund/fund-authenticated-python-31312-acquisition-metadata-v11-owner-acceptance-2026-08-10.json"
ACCEPTANCE_SHA256 = "424376be93125a2d99a0b83e840a60748edd19ed4e9ed386aa1fede9cb8940de"
STANDING_PATH = "docs/fund/pilot-project_owner-standing-research-and-construction-authorization-2026-08-10.json"
STANDING_SHA256 = "b962883fb9cbf17ab5172778f112428277bb0b2605198be55651869a39b1b1cf"
V9_RESULT_PATH = "docs/fund/fund-authenticated-python-runtime-identity-v9-result-2026-08-10.json"
V9_RESULT_SHA256 = "d2a38a5fd6089ba070e844edfd1a663684c302bec2233477f6e08e759d9f1d21"
V9_REVIEW_PATH = "docs/fund/fund-authenticated-python-runtime-identity-v9-result-independent-review-2026-08-10.json"
V9_REVIEW_SHA256 = "647b06595fe9221d7a33f155adb6f3f8df0a4d30a46065352bd231fc3eca48be"
V10_PATH = "docs/fund/fund-authenticated-python-31312-acquisition-metadata-v10-owner-decision-request-2026-08-10.json"
V10_SHA256 = "5b587a4b05815010f80c5dfa34e976b685ee0a46e6207ba7095f0dee7a193665"
SCRIPT_PATH = "services/api/scripts/acquire_authenticated_python_31312_metadata_v11.py"
TEST_PATH = "services/api/tests/test_authenticated_python_31312_metadata_v11.py"
TEST_SHA256 = "42f98ae37fca288f9e29eb452ac9c1af7e508db9bf75a3ef2177e534bc2ae4b9"
IMPLEMENTATION_REVIEW_PATH = "docs/fund/fund-authenticated-python-31312-acquisition-metadata-v11-implementation-independent-review-2026-08-10.json"


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


class MetadataError(Exception):
    code = "METADATA_ERROR"

    def __init__(self, detail: str):
        self.detail = detail
        super().__init__(f"{self.code}: {detail}")


class GovernanceError(MetadataError):
    code = "GOVERNANCE_INVALID"


class TransportError(MetadataError):
    code = "TRANSPORT_INVALID"


class PublicationError(MetadataError):
    code = "PUBLICATION_FAILED"


class AuthorityExhausted(MetadataError):
    code = "AUTHORITY_EXHAUSTED"


def _identity(value: Any) -> tuple[int, int, int, int, int, int]:
    return (value.st_mode, value.st_size, value.st_dev, value.st_ino, value.st_mtime_ns, value.st_ctime_ns)


def _read_file(path: str, expected_hash: str | None = None) -> bytes:
    before = os.lstat(path)
    if not stat.S_ISREG(before.st_mode) or before.st_size > 1024 * 1024:
        raise GovernanceError(path)
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        opened = os.fstat(descriptor)
        if _identity(opened) != _identity(before):
            raise GovernanceError(path)
        chunks = []
        count = 0
        while count < opened.st_size:
            raw = os.read(descriptor, min(65536, opened.st_size - count))
            if not raw:
                break
            chunks.append(raw)
            count += len(raw)
        result = b"".join(chunks)
        if count != opened.st_size or _identity(os.fstat(descriptor)) != _identity(opened) or _identity(os.lstat(path)) != _identity(opened):
            raise GovernanceError(path)
    finally:
        os.close(descriptor)
    if expected_hash is not None and hashlib.sha256(result).hexdigest() != expected_hash:
        raise GovernanceError(path)
    return result


@dataclass(frozen=True)
class ResponseRecord:
    url: str
    status: int
    content_type: str
    content_encoding: str
    body: bytes


class DirectTlsFetcher:
    def fetch(self, url: str) -> ResponseRecord:
        if url not in URLS:
            raise TransportError("URL is not compiled")
        split = urlsplit(url)
        if split.scheme != "https" or split.hostname not in ALLOWED_HOSTS or split.port not in (None, 443):
            raise TransportError("URL authority differs")
        deadline = time.monotonic() + DEADLINE_SECONDS
        context = ssl.create_default_context()
        context.check_hostname = True
        context.verify_mode = ssl.CERT_REQUIRED
        connection = http.client.HTTPSConnection(split.hostname, 443, timeout=DEADLINE_SECONDS, context=context)
        path = split.path + (f"?{split.query}" if split.query else "")
        try:
            connection.request("GET", path, headers={
                "Accept": "text/html,application/json,text/plain",
                "Accept-Encoding": "identity",
                "Connection": "close",
                "User-Agent": USER_AGENT,
            })
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TransportError("wall-clock deadline exceeded")
            if connection.sock is not None:
                connection.sock.settimeout(remaining)
            response = connection.getresponse()
            if 300 <= response.status < 400:
                raise TransportError("redirect rejected")
            if response.status != 200:
                raise TransportError(f"HTTP status {response.status}")
            content_encoding = (response.getheader("Content-Encoding") or "identity").lower().strip()
            if content_encoding != "identity":
                raise TransportError("content encoding rejected")
            content_type = (response.getheader("Content-Type") or "").split(";", 1)[0].lower().strip()
            if content_type not in {"text/html", "application/json", "text/plain"}:
                raise TransportError("content type rejected")
            declared = response.getheader("Content-Length")
            if declared is not None and (not declared.isdigit() or int(declared) > PER_LIMIT):
                raise TransportError("declared size rejected")
            chunks = []
            count = 0
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TransportError("wall-clock deadline exceeded")
                if connection.sock is not None:
                    connection.sock.settimeout(remaining)
                raw = response.read(min(65536, PER_LIMIT + 1 - count))
                if not raw:
                    break
                chunks.append(raw)
                count += len(raw)
                if count > PER_LIMIT:
                    raise TransportError("response size rejected")
            return ResponseRecord(url, response.status, content_type, content_encoding, b"".join(chunks))
        except (MetadataError, socket.timeout, ssl.SSLError, OSError, http.client.HTTPException) as exc:
            if isinstance(exc, MetadataError):
                raise
            raise TransportError(type(exc).__name__) from exc
        finally:
            connection.close()


class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            values = {key.lower(): value for key, value in attrs if value is not None}
            if "href" in values:
                self.links.append({"href": values["href"]})


def _parse_record(record: ResponseRecord) -> dict[str, Any]:
    base = {
        "body_sha256": hashlib.sha256(record.body).hexdigest(),
        "byte_count": len(record.body),
        "content_encoding": record.content_encoding,
        "content_type": record.content_type,
        "status": record.status,
        "url": record.url,
    }
    if record.content_type == "application/json":
        value = json.loads(record.body)
        if record.url.startswith("https://formulae.brew.sh/"):
            base["homebrew"] = {
                "dependencies": value.get("dependencies", []),
                "license": value.get("license"),
                "stable_url": (value.get("urls", {}).get("stable", {}) or {}).get("url"),
                "stable_version": (value.get("versions", {}) or {}).get("stable"),
            }
        else:
            assets = []
            for release in value if isinstance(value, list) else []:
                for asset in release.get("assets", []):
                    name = asset.get("name", "")
                    lowered = name.lower()
                    if "3.13.12" in lowered and ("aarch64-apple-darwin" in lowered or "universal2" in lowered or "apple-darwin" in lowered):
                        assets.append({"name": name, "size": asset.get("size"), "url": asset.get("browser_download_url"), "digest": asset.get("digest")})
            base["standalone_assets"] = assets
    else:
        parser = LinkParser()
        parser.feed(record.body.decode("utf-8", errors="strict"))
        base["python_links"] = [
            link for link in parser.links
            if "3.13.12" in link["href"].lower()
            or any(token in link["href"].lower() for token in ("macos", "universal2", ".pkg", ".sig", ".asc", "sigstore"))
        ]
    return base


def _open_owned_path(parts: tuple[str, ...], create_leaf: bool = False) -> int:
    descriptors = []
    try:
        current = os.open(WORKSPACE_ROOT, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
        descriptors.append(current)
        root_details = os.fstat(current)
        if not stat.S_ISDIR(root_details.st_mode) or root_details.st_uid != os.geteuid() or root_details.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise PublicationError("workspace ownership rejected")
        for index, leaf in enumerate(parts):
            try:
                child = os.open(leaf, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=current)
            except FileNotFoundError:
                if not create_leaf or index != len(parts) - 1:
                    raise
                os.mkdir(leaf, 0o700, dir_fd=current)
                os.fsync(current)
                child = os.open(leaf, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=current)
            details = os.fstat(child)
            if not stat.S_ISDIR(details.st_mode) or details.st_uid != os.geteuid() or details.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                os.close(child)
                raise PublicationError("directory ownership rejected")
            descriptors.append(child)
            current = child
        result = descriptors.pop()
        return result
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _atomic_publish(directory: int, leaf: str, raw: bytes) -> None:
    stage = f".{leaf}.stage"
    descriptor = None
    stage_created = False
    try:
        descriptor = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        stage_created = True
        offset = 0
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            if written <= 0:
                raise PublicationError("short write")
            offset += written
        os.fsync(descriptor)
        os.close(descriptor)
        descriptor = None
        os.link(stage, leaf, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        os.unlink(stage, dir_fd=directory)
        stage_created = False
        os.fsync(directory)
    except BaseException:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except BaseException:
                pass
        if stage_created:
            try:
                os.unlink(stage, dir_fd=directory)
                os.fsync(directory)
            except BaseException:
                pass
        raise


def _validate_governance() -> None:
    bindings = {
        REQUEST_PATH: REQUEST_SHA256, REQUEST_REVIEW_PATH: REQUEST_REVIEW_SHA256,
        ACCEPTANCE_PATH: ACCEPTANCE_SHA256, STANDING_PATH: STANDING_SHA256,
        V9_RESULT_PATH: V9_RESULT_SHA256, V9_REVIEW_PATH: V9_REVIEW_SHA256,
        V10_PATH: V10_SHA256, TEST_PATH: TEST_SHA256,
    }
    for path, expected in bindings.items():
        _read_file(path, expected)
    source_hash = hashlib.sha256(_read_file(SCRIPT_PATH)).hexdigest()
    review = json.loads(_read_file(IMPLEMENTATION_REVIEW_PATH))
    if not all((
        review.get("verdict") == "pass",
        review.get("severity_counts") == {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        review.get("owner_acceptance") == {"path": ACCEPTANCE_PATH, "sha256": ACCEPTANCE_SHA256},
        review.get("reviewed_files") == {SCRIPT_PATH: source_hash, TEST_PATH: TEST_SHA256},
    )):
        raise GovernanceError("implementation review rejected")


def run_once() -> dict[str, Any]:
    _validate_governance()
    private_dir = _open_owned_path(("docs", "fund", "private", OUTPUT_CHILD), create_leaf=True)
    try:
        authority_leaf = f"authority-{hashlib.sha256(RUN_ID.encode()).hexdigest()}.json"
        try:
            _atomic_publish(private_dir, authority_leaf, canonical_bytes({"artifact": "fund_authenticated_python_31312_metadata_v11_authority", "nonce_sha256": hashlib.sha256(NONCE.encode()).hexdigest(), "run_id": RUN_ID, "status": "CONSUMED"}))
        except FileExistsError as exc:
            raise AuthorityExhausted("v11 authority consumed") from exc
        try:
            records = []
            aggregate = 0
            fetcher = DirectTlsFetcher()
            for url in URLS:
                response = fetcher.fetch(url)
                aggregate += len(response.body)
                if aggregate > AGGREGATE_LIMIT:
                    raise TransportError("aggregate size rejected")
                records.append(_parse_record(response))
            private_value = {"artifact": "fund_authenticated_python_31312_metadata_v11_private", "records": records, "run_id": RUN_ID, "status": "COMPLETE"}
            private_raw = canonical_bytes(private_value)
            _atomic_publish(private_dir, PRIVATE_LEAF, private_raw)
            source_count = sum(bool(record.get("standalone_assets") or record.get("python_links") or record.get("homebrew")) for record in records)
            public = {"artifact": "fund_authenticated_python_31312_metadata_v11_result", "metadata_source_count": len(records), "relevant_source_count": source_count, "private_metadata_sha256": hashlib.sha256(private_raw).hexdigest(), "run_id": RUN_ID, "status": "PUBLISHED_PENDING_TERMINAL"}
            public_raw = canonical_bytes(public)
            public_dir = _open_owned_path(("docs", "fund"))
            try:
                _atomic_publish(public_dir, os.path.basename(PUBLIC_PATH), public_raw)
            finally:
                os.close(public_dir)
            terminal = {"artifact": "fund_authenticated_python_31312_metadata_v11_terminal_receipt", "error": None, "private_metadata_sha256": hashlib.sha256(private_raw).hexdigest(), "public_result_sha256": hashlib.sha256(public_raw).hexdigest(), "run_id": RUN_ID, "status": "COMPLETE"}
            _atomic_publish(private_dir, TERMINAL_LEAF, canonical_bytes(terminal))
            return public
        except BaseException as original:
            error = {"code": original.code if isinstance(original, MetadataError) else "UNEXPECTED_TYPED_FAILURE", "detail": original.detail if isinstance(original, MetadataError) else type(original).__name__}
            try:
                _atomic_publish(private_dir, TERMINAL_LEAF, canonical_bytes({"artifact": "fund_authenticated_python_31312_metadata_v11_terminal_receipt", "error": error, "private_metadata_sha256": None, "public_result_sha256": None, "run_id": RUN_ID, "status": "FAILED"}))
            except BaseException:
                pass
            raise
    finally:
        os.close(private_dir)


def main() -> int:
    run_once()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
