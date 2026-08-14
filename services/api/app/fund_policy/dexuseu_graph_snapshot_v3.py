"""Final bounded DEXUSEU graph snapshot v3; live retrieval is review-gated."""

from __future__ import annotations

import csv
import ctypes
import errno
import hashlib
import http.client
import io
import json
import math
import os
import re
import ssl
import stat
import types
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit


REPO_ROOT = Path(__file__).resolve().parents[4]
CONTRACT_REL = Path("docs/fund/stage3-dexuseu-graph-snapshot-contract-v3-2026-08-08.json")
IMPLEMENTATION_REL = Path("services/api/app/fund_policy/dexuseu_graph_snapshot_v3.py")
TESTS_REL = Path("services/api/tests/test_dexuseu_graph_snapshot_v3.py")
REVIEW_REL = Path("docs/fund/stage3-dexuseu-graph-snapshot-v3-independent-review-2026-08-08.json")
REVIEW_VALIDATOR_REL = Path("services/api/app/fund_policy/dexuseu_graph_snapshot_v3_review.py")
V2_REVIEW_REL = Path("docs/fund/stage3-dexuseu-graph-snapshot-v2-independent-review-2026-08-08.json")
V2_REVIEW_SHA256 = "84e7c2dd4dc6c02854d7d1f5e3b05cabf1c5bff74f077fe8f8872840b93222c2"
V2_REVIEW_VALIDATOR_REL = Path("services/api/app/fund_policy/dexuseu_graph_snapshot_v2_review.py")
V2_REVIEW_VALIDATOR_SHA256 = "ef0149a4b0e4ab80fd4c6a295e25405e11f1789dd7184057f0d3f327066946bd"
OWNER_ACCEPTANCE_TEMPLATE = "docs/fund/stage3-dexuseu-graph-snapshot-v3-owner-acceptance-{owner}.json"
SOURCE_URL = (
    "https://fred.stlouisfed.org/graph/fredgraph.csv?coed=2026-07-31&cosd=1999-01-04&"
    "fam=avg&fgst=lin&fq=Daily&id=DEXUSEU&revision_date=2026-08-07&"
    "transformation=lin&vintage_date=2026-08-07"
)
SERIES_ID = "DEXUSEU"
START = date(1999, 1, 4)
END = date(2026, 7, 31)
LAST_FLOOR = date(2026, 7, 24)
MIN_ELIGIBLE = 6900
MAX_ABSENT_WEEKDAYS = 450
MIN_INTERIOR_MONTH = 17
MAX_GAP_DAYS = 7
MAX_BYTES = 2_000_000
BATCH_RE = re.compile(r"dexuseu-graph-20260731-[a-z0-9]{1,32}\Z", re.ASCII)
ATTEMPT_RE = re.compile(r"attempt-[a-z0-9]{16,64}\Z", re.ASCII)
OWNER_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z", re.ASCII)
HEX64_RE = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
ALLOWED_CONTENT_TYPES = {"text/csv", "application/csv"}
SELECTED_HEADERS = ("content-type", "content-length", "content-disposition", "etag", "last-modified", "date")
AUTHORITY = {
    "provider_retrieval_authorized_by_contract_alone": False,
    "downstream_date_use_authorized": False,
    "historical_PIT_authorized": False,
    "macro_feature_authorized": False,
    "outcome_translation_authorized": False,
    "return_computation_authorized": False,
    "model_or_calibration_authorized": False,
    "holdout_access_authorized": False,
    "winner_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


@dataclass(frozen=True)
class SnapshotConfig:
    owner_profile_id: str
    private_truth_base: Path
    retrieval_batch_id: str
    attempt_id: str

    def validate(self) -> "SnapshotConfig":
        if not OWNER_RE.fullmatch(self.owner_profile_id):
            raise ValueError("owner_profile_id is invalid")
        if not BATCH_RE.fullmatch(self.retrieval_batch_id):
            raise ValueError("retrieval_batch_id is invalid")
        if not ATTEMPT_RE.fullmatch(self.attempt_id):
            raise ValueError("attempt_id is invalid")
        if not self.private_truth_base.is_absolute() or self.private_truth_base.name != ".fund-account-truth" or ".." in self.private_truth_base.parts or self.private_truth_base.is_symlink():
            raise ValueError("private_truth_base is invalid")
        return self


class PublicationStateError(RuntimeError):
    """Publication may exist; recovery may verify it but must never fetch again."""

    def __init__(self, root_digest: str):
        super().__init__("publication completed but durability confirmation failed")
        self.root_digest = root_digest


def _canonical(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _read_fd_all(fd: int, limit: int = MAX_BYTES) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = os.read(fd, min(65536, limit + 1 - total))
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        total += len(chunk)
        if total > limit:
            raise ValueError("regular file exceeds byte bound")


def _read_regular_nofollow(path: Path, limit: int = MAX_BYTES) -> tuple[bytes, os.stat_result]:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise PermissionError("required path is not a regular file")
        return _read_fd_all(fd, limit), info
    finally:
        os.close(fd)


def _package_hashes(repo_root: Path) -> dict[str, str]:
    values = {}
    for key, relative in {"contract": CONTRACT_REL, "implementation": IMPLEMENTATION_REL, "tests": TESTS_REL}.items():
        raw, _ = _read_regular_nofollow(repo_root / relative)
        values[key] = _sha(raw)
    v2_raw, _ = _read_regular_nofollow(repo_root / V2_REVIEW_REL)
    validator_raw, _ = _read_regular_nofollow(repo_root / V2_REVIEW_VALIDATOR_REL)
    if _sha(v2_raw) != V2_REVIEW_SHA256 or _sha(validator_raw) != V2_REVIEW_VALIDATOR_SHA256:
        raise PermissionError("exact v2 review foundation differs")
    values["v2_independent_review"] = V2_REVIEW_SHA256
    values["v2_review_validator"] = V2_REVIEW_VALIDATOR_SHA256
    return values


def load_contract(path: Path | None = None) -> Mapping[str, Any]:
    raw, _ = _read_regular_nofollow(path or REPO_ROOT / CONTRACT_REL)
    payload = json.loads(raw.decode("ascii"))
    if (
        payload.get("artifact") != "stage3_dexuseu_graph_snapshot_contract_v3"
        or payload.get("source", {}).get("exact_url") != SOURCE_URL
        or payload.get("predecessor_review", {}).get("sha256") != V2_REVIEW_SHA256
        or payload.get("predecessor_review", {}).get("validator_sha256") != V2_REVIEW_VALIDATOR_SHA256
        or payload.get("completeness", {}).get("minimum_eligible_dates") != MIN_ELIGIBLE
        or payload.get("authority") != AUTHORITY
        or any(payload.get("authority", {}).values())
    ):
        raise ValueError("graph snapshot v3 contract differs")
    return payload


def _execute_authenticated_validator(raw: bytes, source_path: Path, payload: Mapping[str, Any], repo_root: Path) -> Mapping[str, Any]:
    module = types.ModuleType("_authenticated_dexuseu_graph_snapshot_v3_review")
    module.__file__ = str(source_path)
    exec(compile(raw, str(source_path), "exec"), module.__dict__)
    validator = getattr(module, "validate_review", None)
    if not callable(validator):
        raise PermissionError("strict review validator API is absent")
    return validator(payload, repo_root=repo_root)


def _load_acceptance_data(config: SnapshotConfig, repo_root: Path, now: datetime) -> tuple[Mapping[str, Any], bytes]:
    path = repo_root / OWNER_ACCEPTANCE_TEMPLATE.format(owner=config.owner_profile_id)
    raw, _ = _read_regular_nofollow(path)
    payload = json.loads(raw.decode("ascii"))
    required = {"schema_version", "artifact", "owner_profile_id", "retrieval_batch_id", "attempt_id", "decision", "source_url", "accepted_review_sha256", "review_validator_sha256", "package_sha256s", "expires_at", "downstream_date_use_authorized", "allocation_orders_or_trades_authorized"}
    if not isinstance(payload, Mapping) or set(payload) != required or raw != _canonical(payload) + b"\n":
        raise PermissionError("owner acceptance bytes or fields differ")
    if payload["artifact"] != "stage3_dexuseu_graph_snapshot_v3_owner_acceptance" or payload["owner_profile_id"] != config.owner_profile_id or payload["retrieval_batch_id"] != config.retrieval_batch_id or payload["attempt_id"] != config.attempt_id or payload["source_url"] != SOURCE_URL:
        raise PermissionError("owner acceptance identity differs")
    if payload["decision"] != "accept_one_exact_credential_free_attempt_for_date_eligibility_research_only" or payload["downstream_date_use_authorized"] is not False or payload["allocation_orders_or_trades_authorized"] is not False:
        raise PermissionError("owner acceptance authority differs")
    try:
        expiry = datetime.fromisoformat(payload["expires_at"].replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise PermissionError("owner acceptance expiry differs") from exc
    if expiry.tzinfo is None or now >= expiry:
        raise PermissionError("owner acceptance is expired")
    if payload["package_sha256s"] != _package_hashes(repo_root) or not HEX64_RE.fullmatch(payload["accepted_review_sha256"]) or not HEX64_RE.fullmatch(payload["review_validator_sha256"]):
        raise PermissionError("owner acceptance package binding differs")
    return payload, raw


def _authenticate_and_validate_review(acceptance: Mapping[str, Any], repo_root: Path) -> Mapping[str, Any]:
    review_raw, _ = _read_regular_nofollow(repo_root / REVIEW_REL)
    validator_raw, before = _read_regular_nofollow(repo_root / REVIEW_VALIDATOR_REL)
    if _sha(review_raw) != acceptance["accepted_review_sha256"] or _sha(validator_raw) != acceptance["review_validator_sha256"]:
        raise PermissionError("review or validator exact bytes differ")
    payload = json.loads(review_raw.decode("ascii"))
    result = _execute_authenticated_validator(validator_raw, repo_root / REVIEW_VALIDATOR_REL, payload, repo_root)
    _, after = _read_regular_nofollow(repo_root / REVIEW_VALIDATOR_REL)
    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
        raise PermissionError("review validator changed during validation")
    expected = {"valid": True, "provider_retrieval_execution_accepted": True, "owner_acceptance_creation_accepted": True, "downstream_use_accepted": False, "open_P0_findings": 0, "open_P1_findings": 0, "package_sha256s": acceptance["package_sha256s"]}
    if type(result) is not dict or result != expected:
        raise PermissionError("strict v3 review verdict does not authorize retrieval")
    return {"accepted_review_sha256": acceptance["accepted_review_sha256"], "review_validator_sha256": acceptance["review_validator_sha256"], "package_sha256s": acceptance["package_sha256s"]}


def owner_acceptance_preflight(owner: str, batch_id: str, attempt_id: str, expires_at: str, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    config = SnapshotConfig(owner, Path("/.fund-account-truth"), batch_id, attempt_id).validate()
    review_raw, _ = _read_regular_nofollow(repo_root / REVIEW_REL)
    validator_raw, _ = _read_regular_nofollow(repo_root / REVIEW_VALIDATOR_REL)
    provisional = {"accepted_review_sha256": _sha(review_raw), "review_validator_sha256": _sha(validator_raw), "package_sha256s": _package_hashes(repo_root)}
    _authenticate_and_validate_review(provisional, repo_root)
    return {"schema_version": "1.0", "artifact": "stage3_dexuseu_graph_snapshot_v3_owner_acceptance", "owner_profile_id": config.owner_profile_id, "retrieval_batch_id": batch_id, "attempt_id": attempt_id, "decision": "accept_one_exact_credential_free_attempt_for_date_eligibility_research_only", "source_url": SOURCE_URL, **provisional, "expires_at": expires_at, "downstream_date_use_authorized": False, "allocation_orders_or_trades_authorized": False}


def private_token_preflight(config: SnapshotConfig, acceptance_raw: bytes) -> Mapping[str, Any]:
    return {"schema_version": "1.0", "artifact": "stage3_dexuseu_graph_snapshot_v3_one_shot_token", "owner_profile_id": config.owner_profile_id, "retrieval_batch_id": config.retrieval_batch_id, "attempt_id": config.attempt_id, "owner_acceptance_sha256": _sha(acceptance_raw), "single_use": True, "retry_after_any_failure": False}


def _expected_weekdays() -> set[date]:
    result: set[date] = set()
    cursor = START
    while cursor <= END:
        if cursor.weekday() < 5:
            result.add(cursor)
        cursor = date.fromordinal(cursor.toordinal() + 1)
    return result


def parse_official_csv(payload: bytes) -> Mapping[str, Any]:
    if not isinstance(payload, bytes) or not payload or len(payload) > MAX_BYTES:
        raise ValueError("CSV payload bytes are invalid")
    try:
        reader = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
        header = next(reader)
    except (UnicodeDecodeError, StopIteration, csv.Error) as exc:
        raise ValueError("CSV encoding or header differs") from exc
    if header != ["observation_date", SERIES_ID]:
        raise ValueError("CSV header differs")
    eligible: list[date] = []
    previous_row: date | None = None
    previous_eligible: date | None = None
    missing = 0
    rows = 0
    for number, row in enumerate(reader, 2):
        rows += 1
        if len(row) != 2:
            raise ValueError(f"CSV row {number} field count differs")
        try:
            observed = date.fromisoformat(row[0])
        except ValueError as exc:
            raise ValueError(f"CSV row {number} date differs") from exc
        if observed.isoformat() != row[0] or not START <= observed <= END or observed.weekday() >= 5:
            raise ValueError(f"CSV row {number} date is outside expected weekday calendar")
        if previous_row is not None and observed <= previous_row:
            raise ValueError("CSV dates are duplicated or not ascending")
        previous_row = observed
        if row[1] == ".":
            missing += 1
            continue
        try:
            value = Decimal(row[1])
        except InvalidOperation as exc:
            raise ValueError(f"CSV row {number} value differs") from exc
        if not row[1] or row[1].strip() != row[1] or not value.is_finite() or not math.isfinite(float(value)) or value <= 0:
            raise ValueError(f"CSV row {number} value differs")
        if previous_eligible is not None and (observed - previous_eligible).days > MAX_GAP_DAYS:
            raise ValueError("eligible observation calendar gap exceeds bound")
        eligible.append(observed)
        previous_eligible = observed
    if len(eligible) < MIN_ELIGIBLE:
        raise ValueError("eligible observation count is below 6900 completeness floor")
    if not eligible or eligible[0] != START:
        raise ValueError("first eligible date differs")
    if not LAST_FLOOR <= eligible[-1] <= END:
        raise ValueError("last eligible date differs")
    absent = len(_expected_weekdays() - set(eligible))
    if absent > MAX_ABSENT_WEEKDAYS:
        raise ValueError("absent expected weekday count exceeds bound")
    monthly: dict[tuple[int, int], int] = {}
    for item in eligible:
        monthly[(item.year, item.month)] = monthly.get((item.year, item.month), 0) + 1
    cursor_year, cursor_month = 1999, 2
    while (cursor_year, cursor_month) < (2026, 7):
        if monthly.get((cursor_year, cursor_month), 0) < MIN_INTERIOR_MONTH:
            raise ValueError("full interior month has too few eligible observations")
        if cursor_month == 12:
            cursor_year, cursor_month = cursor_year + 1, 1
        else:
            cursor_month += 1
    return {"eligible_dates": tuple(item.isoformat() for item in eligible), "eligible_count": len(eligible), "missing_count": missing, "row_count": rows, "expected_weekday_count": len(_expected_weekdays()), "absent_expected_weekday_count": absent, "first_eligible_date": eligible[0].isoformat(), "last_eligible_date": eligible[-1].isoformat()}


def _date_csv(dates: tuple[str, ...]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(["observation_date"])
    writer.writerows((item,) for item in dates)
    return output.getvalue().encode("ascii")


def _fetch_official_csv() -> tuple[bytes, Mapping[str, Any]]:
    parsed = urlsplit(SOURCE_URL)
    target = parsed.path + "?" + parsed.query
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    connection = http.client.HTTPSConnection(parsed.hostname, 443, timeout=60, context=context)
    started = datetime.now(timezone.utc)
    try:
        connection.connect()
        sock = connection.sock
        if sock is None:
            raise ValueError("verified TLS socket evidence unavailable after explicit connect")
        tls_version, cipher, certificate = sock.version(), sock.cipher(), sock.getpeercert(binary_form=True)
        tls_captured = datetime.now(timezone.utc)
        if tls_version not in {"TLSv1.2", "TLSv1.3"} or not cipher or not certificate:
            raise ValueError("verified TLS evidence differs")
        request_headers = {"Accept": "text/csv, application/csv", "User-Agent": "invest-copilot-research/3"}
        connection.request("GET", target, headers=request_headers)
        response = connection.getresponse()
        response_at = datetime.now(timezone.utc)
        content_type = response.headers.get_content_type().lower()
        if response.status != 200 or content_type not in ALLOWED_CONTENT_TYPES:
            raise ValueError("official response status or content type differs")
        payload = response.read(MAX_BYTES + 1)
        completed = datetime.now(timezone.utc)
        if len(payload) > MAX_BYTES or response.length not in {None, 0}:
            raise ValueError("official response body is oversized or incomplete")
        header_items = [[name, value] for name, value in response.headers.raw_items()]
        selected = [[name, response.headers.get(name)] for name in SELECTED_HEADERS]
        selected_bytes = _canonical(selected)
        receipt = {
            "request": {"method": "GET", "scheme": "https", "host": parsed.hostname, "port": 443, "target": target, "final_url": SOURCE_URL, "headers": request_headers},
            "response": {"status": response.status, "reason": response.reason, "header_items": header_items, "header_items_sha256": _sha(_canonical(header_items)), "selected_headers": selected, "selected_headers_sha256": _sha(selected_bytes), "body_size": len(payload), "body_sha256": _sha(payload), "read_complete": True},
            "TLS": {"version": tls_version, "cipher": cipher[0], "peer_certificate_sha256": _sha(certificate), "peer_certificate_DER_size": len(certificate), "hostname_verified_by_default_context": True},
            "timestamps": {"attempt_started_at": started.isoformat(timespec="microseconds").replace("+00:00", "Z"), "TLS_evidence_captured_at": tls_captured.isoformat(timespec="microseconds").replace("+00:00", "Z"), "response_headers_received_at": response_at.isoformat(timespec="microseconds").replace("+00:00", "Z"), "body_completed_at": completed.isoformat(timespec="microseconds").replace("+00:00", "Z")},
            "evidence_scope": "local_verified_transport_evidence_not_remote_nonrepudiation",
        }
        return payload, receipt
    finally:
        connection.close()


def _check_private_dir(fd: int) -> None:
    info = os.fstat(fd)
    if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.geteuid():
        raise PermissionError("private directory owner or mode differs")


def _open_dir(parent_fd: int, name: str, create: bool = False) -> int:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,127}", name, re.ASCII) or name in {".", ".."}:
        raise ValueError("private path component differs")
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent_fd)
            os.fsync(parent_fd)
        except FileExistsError:
            pass
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    _check_private_dir(fd)
    return fd


def _open_chain(config: SnapshotConfig, components: tuple[str, ...], create: bool = False) -> tuple[int, list[int]]:
    base = os.open(config.private_truth_base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    _check_private_dir(base)
    opened = [base]
    current = base
    try:
        for component in components:
            current = _open_dir(current, component, create)
            opened.append(current)
        return current, opened
    except Exception:
        for fd in reversed(opened):
            os.close(fd)
        raise


def _write_file(fd: int, name: str, payload: bytes) -> None:
    handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    try:
        view = memoryview(payload)
        while view:
            count = os.write(handle, view)
            if count <= 0:
                raise OSError("private write made no progress")
            view = view[count:]
        os.fsync(handle)
    finally:
        os.close(handle)


def _read_file_at(fd: int, name: str) -> bytes:
    handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
    try:
        info = os.fstat(handle)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
            raise PermissionError("private file identity differs")
        return _read_fd_all(handle)
    finally:
        os.close(handle)


def _rename_noreplace(fd: int, source: str, destination: str) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    renameatx = getattr(libc, "renameatx_np", None)
    if renameatx is not None:
        result = renameatx(fd, os.fsencode(source), fd, os.fsencode(destination), 0x4)
    else:
        renameat2 = getattr(libc, "renameat2", None)
        if renameat2 is None:
            raise OSError(errno.ENOTSUP, "atomic no-replace rename unavailable")
        result = renameat2(fd, os.fsencode(source), fd, os.fsencode(destination), 0x1)
    if result:
        code = ctypes.get_errno()
        if code == errno.EEXIST:
            raise FileExistsError(code, os.strerror(code), destination)
        raise OSError(code, os.strerror(code), destination)


def _remove_tree_at(parent_fd: int, name: str) -> None:
    try:
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(info.st_mode):
        os.unlink(name, dir_fd=parent_fd)
        os.fsync(parent_fd)
        return
    child_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    try:
        for child in os.listdir(child_fd):
            _remove_tree_at(child_fd, child)
        os.fsync(child_fd)
    finally:
        os.close(child_fd)
    os.rmdir(name, dir_fd=parent_fd)
    os.fsync(parent_fd)


def _consume_one_shot(config: SnapshotConfig, acceptance_raw: bytes) -> int:
    auth_fd, opened = _open_chain(config, (config.owner_profile_id, "authorizations", "dexuseu-graph-v3"), create=True)
    try:
        pending = f"pending-{config.attempt_id}.token"
        consumed = f"consumed-{config.attempt_id}.token"
        _rename_noreplace(auth_fd, pending, consumed)
        os.fsync(auth_fd)
        expected = _canonical(private_token_preflight(config, acceptance_raw)) + b"\n"
        if _read_file_at(auth_fd, consumed) != expected:
            raise PermissionError("consumed one-shot token bytes differ")
        try:
            os.mkdir(config.attempt_id, 0o700, dir_fd=auth_fd)
            os.fsync(auth_fd)
        except FileExistsError as exc:
            raise PermissionError("attempt state already exists; retry prohibited") from exc
        attempt_fd = _open_dir(auth_fd, config.attempt_id)
        _write_file(attempt_fd, "000-reserved.json", _canonical({"state": "reserved", "attempt_id": config.attempt_id, "acceptance_sha256": _sha(acceptance_raw), "network_started": False}) + b"\n")
        os.fsync(attempt_fd)
        return attempt_fd
    finally:
        for fd in reversed(opened):
            os.close(fd)


def _record_state(attempt_fd: int, filename: str, payload: Mapping[str, Any]) -> None:
    _write_file(attempt_fd, filename, _canonical(payload) + b"\n")
    os.fsync(attempt_fd)


def _validate_receipt(receipt: Mapping[str, Any], raw: bytes) -> None:
    if receipt.get("request", {}).get("final_url") != SOURCE_URL or "Connection" in receipt.get("request", {}).get("headers", {}):
        raise ValueError("transport request differs")
    response = receipt.get("response", {})
    header_items = response.get("header_items")
    if (
        not isinstance(header_items, list)
        or any(not isinstance(item, list) or len(item) != 2 or not all(isinstance(value, str) for value in item) for item in header_items)
        or response.get("header_items_sha256") != _sha(_canonical(header_items))
    ):
        raise ValueError("transport exact response header hash differs")
    selected = response.get("selected_headers")
    if not isinstance(selected, list) or selected != [[name, value] for name, value in selected] or [item[0] for item in selected] != list(SELECTED_HEADERS):
        raise ValueError("transport response headers differ")
    if response.get("selected_headers_sha256") != _sha(_canonical(selected)) or response.get("body_sha256") != _sha(raw) or response.get("body_size") != len(raw) or response.get("status") != 200 or response.get("read_complete") is not True:
        raise ValueError("transport response hashes differ")
    content_type = selected[0][1]
    if not isinstance(content_type, str) or content_type.split(";", 1)[0].lower() not in ALLOWED_CONTENT_TYPES:
        raise ValueError("transport content type differs")
    normalized_headers: dict[str, list[str]] = {}
    for name, value in header_items:
        normalized_headers.setdefault(name.lower(), []).append(value)
    for name, value in selected:
        values = normalized_headers.get(name, [])
        if value != (", ".join(values) if values else None):
            raise ValueError("selected response header projection differs")
    content_length = selected[1][1]
    if content_length is not None and (not content_length.isdigit() or int(content_length) != len(raw)):
        raise ValueError("transport Content-Length differs")
    tls = receipt.get("TLS", {})
    if tls.get("version") not in {"TLSv1.2", "TLSv1.3"} or not HEX64_RE.fullmatch(str(tls.get("peer_certificate_sha256", ""))) or tls.get("hostname_verified_by_default_context") is not True:
        raise ValueError("transport TLS evidence differs")


def _build_objects(config: SnapshotConfig, raw: bytes, receipt: Mapping[str, Any], governance: Mapping[str, Any], acceptance_sha: str) -> tuple[dict[str, bytes], str]:
    summary = parse_official_csv(raw)
    _validate_receipt(receipt, raw)
    dates = _date_csv(summary["eligible_dates"])
    attestation = {"schema_version": "3.0", "artifact": "stage3_dexuseu_graph_snapshot_v3_attestation", "owner_profile_id": config.owner_profile_id, "retrieval_batch_id": config.retrieval_batch_id, "attempt_id": config.attempt_id, "source_url": SOURCE_URL, "series_id": SERIES_ID, "graph_semantics": "provisional_frozen_revision_daily_linear", "transport": receipt, "raw_payload_sha256": _sha(raw), "raw_payload_size": len(raw), "date_payload_sha256": _sha(dates), **{key: summary[key] for key in summary if key != "eligible_dates"}, "governance": governance, "owner_acceptance_sha256": acceptance_sha, "FX_values_outward": False, "authority": AUTHORITY}
    attestation_bytes = _canonical(attestation) + b"\n"
    raw_name = f"raw-{_sha(raw)}.csv"
    files = {raw_name: raw, "eligible-observation-dates.csv": dates, "attestation.json": attestation_bytes}
    commit = {"schema_version": "3.0", "artifact": "stage3_dexuseu_graph_snapshot_v3_commit", "file_sha256s": {name: _sha(value) for name, value in files.items()}, "required_files": sorted([*files, "COMMIT.json", "ROOT.json"]), "verification": "descriptor_relative_reconstruction_required"}
    commit_bytes = _canonical(commit) + b"\n"
    digest = _sha(commit_bytes)
    root = {"schema_version": "3.0", "artifact": "stage3_dexuseu_graph_snapshot_v3_root", "root_digest": digest, "commit_sha256": digest, "directory_name": f"sha256-{digest}"}
    return {**files, "COMMIT.json": commit_bytes, "ROOT.json": _canonical(root) + b"\n"}, digest


def _seal(config: SnapshotConfig, raw: bytes, receipt: Mapping[str, Any], governance: Mapping[str, Any], acceptance_sha: str) -> str:
    objects, digest = _build_objects(config, raw, receipt, governance, acceptance_sha)
    product_fd, opened = _open_chain(config, (config.owner_profile_id, "market-data", "dexuseu-graph-v3"), create=True)
    stage = f"txn-{config.attempt_id}"
    final = f"sha256-{digest}"
    published = False
    try:
        os.mkdir(stage, 0o700, dir_fd=product_fd)
        os.fsync(product_fd)
        stage_fd = _open_dir(product_fd, stage)
        try:
            for name, payload in objects.items():
                _write_file(stage_fd, name, payload)
            os.fsync(stage_fd)
        finally:
            os.close(stage_fd)
        _rename_noreplace(product_fd, stage, final)
        published = True
        os.fsync(product_fd)
        return digest
    except Exception as exc:
        if not published:
            _remove_tree_at(product_fd, stage)
            raise
        raise PublicationStateError(digest) from exc
    finally:
        for fd in reversed(opened):
            os.close(fd)


def _verify_fd(root_fd: int, config: SnapshotConfig, digest: str, governance: Mapping[str, Any], acceptance_sha: str) -> Mapping[str, Any]:
    names = set(os.listdir(root_fd))
    commit_bytes = _read_file_at(root_fd, "COMMIT.json")
    if _sha(commit_bytes) != digest:
        raise ValueError("root digest differs")
    commit = json.loads(commit_bytes)
    if names != set(commit["required_files"]):
        raise ValueError("root inventory differs")
    root_expected = {"schema_version": "3.0", "artifact": "stage3_dexuseu_graph_snapshot_v3_root", "root_digest": digest, "commit_sha256": digest, "directory_name": f"sha256-{digest}"}
    if _read_file_at(root_fd, "ROOT.json") != _canonical(root_expected) + b"\n":
        raise ValueError("root marker differs")
    for name, expected in commit["file_sha256s"].items():
        if _sha(_read_file_at(root_fd, name)) != expected:
            raise ValueError("content digest differs")
    raw_names = [name for name in commit["file_sha256s"] if name.startswith("raw-")]
    if len(raw_names) != 1:
        raise ValueError("raw inventory differs")
    raw = _read_file_at(root_fd, raw_names[0])
    attestation = json.loads(_read_file_at(root_fd, "attestation.json"))
    rebuilt, rebuilt_digest = _build_objects(config, raw, attestation["transport"], governance, acceptance_sha)
    if rebuilt_digest != digest or any(_read_file_at(root_fd, name) != payload for name, payload in rebuilt.items()):
        raise ValueError("root semantics differ")
    summary = parse_official_csv(raw)
    return {"valid": True, "root_digest": digest, "eligible_observation_count": summary["eligible_count"], "first_eligible_observation_date": summary["first_eligible_date"], "last_eligible_observation_date": summary["last_eligible_date"], "downstream_date_use_authorized": False, "trades_authorized": False}


def verify_published(config: SnapshotConfig, digest: str, governance: Mapping[str, Any], acceptance_sha: str) -> Mapping[str, Any]:
    product_fd, opened = _open_chain(config, (config.owner_profile_id, "market-data", "dexuseu-graph-v3"))
    try:
        root_fd = _open_dir(product_fd, f"sha256-{digest}")
        try:
            return _verify_fd(root_fd, config, digest, governance, acceptance_sha)
        finally:
            os.close(root_fd)
    finally:
        for fd in reversed(opened):
            os.close(fd)


def recover_published(config: SnapshotConfig, digest: str, governance: Mapping[str, Any], acceptance_sha: str) -> Mapping[str, Any]:
    """Reconcile append-only attempt state and verify without performing a GET."""
    config.validate()
    attempt_fd, opened = _open_chain(config, (config.owner_profile_id, "authorizations", "dexuseu-graph-v3", config.attempt_id))
    try:
        inventory = set(os.listdir(attempt_fd))
        if "030-published.json" in inventory:
            published = json.loads(_read_file_at(attempt_fd, "030-published.json"))
            expected = {"state": "published", "root_digest": digest}
        elif "030-publication-uncertain.json" in inventory:
            published = json.loads(_read_file_at(attempt_fd, "030-publication-uncertain.json"))
            expected = {"state": "publication_uncertain_verify_only", "root_digest": digest, "network_retry_authorized": False}
        else:
            raise ValueError("attempt has no recoverable publication state")
        if published != expected:
            raise ValueError("attempt publication state differs")
    finally:
        for fd in reversed(opened):
            os.close(fd)
    return verify_published(config, digest, governance, acceptance_sha)


def execute(config: SnapshotConfig, *, repo_root: Path = REPO_ROOT, now: datetime | None = None) -> Mapping[str, Any]:
    config.validate()
    load_contract(repo_root / CONTRACT_REL)
    current = now or datetime.now(timezone.utc)
    acceptance, acceptance_raw = _load_acceptance_data(config, repo_root, current)
    governance = _authenticate_and_validate_review(acceptance, repo_root)
    acceptance_sha = _sha(acceptance_raw)
    attempt_fd = _consume_one_shot(config, acceptance_raw)
    try:
        try:
            _record_state(attempt_fd, "010-network-started.json", {"state": "network_started", "attempt_id": config.attempt_id})
            raw, receipt = _fetch_official_csv()
            _record_state(attempt_fd, "020-fetch-complete.json", {"state": "fetch_complete", "body_sha256": _sha(raw), "receipt_sha256": _sha(_canonical(receipt))})
            digest = _seal(config, raw, receipt, governance, acceptance_sha)
            _record_state(attempt_fd, "030-published.json", {"state": "published", "root_digest": digest})
            result = verify_published(config, digest, governance, acceptance_sha)
            _record_state(attempt_fd, "040-verified.json", {"state": "verified", "root_digest": digest})
            return result
        except Exception as exc:
            try:
                if isinstance(exc, PublicationStateError):
                    _record_state(attempt_fd, "030-publication-uncertain.json", {"state": "publication_uncertain_verify_only", "root_digest": exc.root_digest, "network_retry_authorized": False})
                _record_state(attempt_fd, "999-failed.json", {"state": "failed_no_retry", "error_type": type(exc).__name__, "network_retry_authorized": False})
            except Exception:
                pass
            raise
    finally:
        os.close(attempt_fd)
