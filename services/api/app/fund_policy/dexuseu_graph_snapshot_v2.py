"""Credential-free DEXUSEU graph snapshot v2, closed until strict review."""

from __future__ import annotations

import csv
import ctypes
import errno
import hashlib
import http.client
import importlib.util
import io
import json
import math
import os
import re
import secrets
import ssl
import stat
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit


REPO_ROOT = Path(__file__).resolve().parents[4]
CONTRACT_REL = Path("docs/fund/stage3-dexuseu-graph-snapshot-contract-v2-2026-08-08.json")
IMPLEMENTATION_REL = Path("services/api/app/fund_policy/dexuseu_graph_snapshot_v2.py")
TESTS_REL = Path("services/api/tests/test_dexuseu_graph_snapshot_v2.py")
REVIEW_REL = Path("docs/fund/stage3-dexuseu-graph-snapshot-v2-independent-review-2026-08-08.json")
REVIEW_VALIDATOR_REL = Path("services/api/app/fund_policy/dexuseu_graph_snapshot_v2_review.py")
V1_REVIEW_REL = Path("docs/fund/stage3-dexuseu-graph-snapshot-v1-independent-review-2026-08-08.json")
V1_REVIEW_SHA256 = "d15886229e1c429183d7dc130a8c777bc340ca4a01564fca2509d201b5b3d507"
OWNER_ACCEPTANCE_TEMPLATE = "docs/fund/stage3-dexuseu-graph-snapshot-v2-owner-acceptance-{owner}.json"
SOURCE_URL = (
    "https://fred.stlouisfed.org/graph/fredgraph.csv?"
    "coed=2026-07-31&cosd=1999-01-04&fam=avg&fgst=lin&fq=Daily&"
    "id=DEXUSEU&transformation=lin"
)
SERIES_ID = "DEXUSEU"
START = date(1999, 1, 4)
END = date(2026, 7, 31)
LAST_FLOOR = date(2026, 7, 24)
MIN_ELIGIBLE = 6500
MAX_ELIGIBLE_GAP_DAYS = 7
MAX_BYTES = 2_000_000
BATCH_RE = re.compile(r"dexuseu-graph-20260731-[a-z0-9]{1,32}\Z", re.ASCII)
OWNER_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z", re.ASCII)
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

    def validate(self) -> "SnapshotConfig":
        if not OWNER_RE.fullmatch(self.owner_profile_id):
            raise ValueError("owner_profile_id is invalid")
        if not BATCH_RE.fullmatch(self.retrieval_batch_id):
            raise ValueError("retrieval_batch_id is invalid")
        if (
            not self.private_truth_base.is_absolute()
            or self.private_truth_base.name != ".fund-account-truth"
            or ".." in self.private_truth_base.parts
            or self.private_truth_base.is_symlink()
        ):
            raise ValueError("private_truth_base is invalid")
        return self


def _canonical(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _file_sha(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise PermissionError(f"required regular file missing: {path}")
    return _sha(path.read_bytes())


def load_contract(path: Path | None = None) -> Mapping[str, Any]:
    target = path or REPO_ROOT / CONTRACT_REL
    payload = json.loads(target.read_text(encoding="ascii"))
    if (
        set(payload) != {"schema_version", "artifact", "contract_version", "as_of_date", "status", "purpose", "predecessor_review", "source", "response", "authorization", "storage", "transport_receipt", "authority"}
        or payload["artifact"] != "stage3_dexuseu_graph_snapshot_contract_v2"
        or payload["source"]["exact_url"] != SOURCE_URL
        or payload["predecessor_review"] != {"path": str(V1_REVIEW_REL), "sha256": V1_REVIEW_SHA256, "all_findings_required_closed": True}
        or payload["response"]["minimum_eligible_dates"] != MIN_ELIGIBLE
        or payload["response"]["maximum_calendar_days_between_eligible_dates"] != MAX_ELIGIBLE_GAP_DAYS
        or payload["authority"] != AUTHORITY
        or any(payload["authority"].values())
    ):
        raise ValueError("graph snapshot v2 contract differs")
    return payload


def _base_hashes(repo_root: Path) -> dict[str, str]:
    if _file_sha(repo_root / V1_REVIEW_REL) != V1_REVIEW_SHA256:
        raise PermissionError("exact v1 review binding differs")
    return {
        "contract": _file_sha(repo_root / CONTRACT_REL),
        "implementation": _file_sha(repo_root / IMPLEMENTATION_REL),
        "tests": _file_sha(repo_root / TESTS_REL),
        "v1_independent_review": V1_REVIEW_SHA256,
    }


def _load_validated_review(repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    review_path = repo_root / REVIEW_REL
    validator_path = repo_root / REVIEW_VALIDATOR_REL
    review_bytes = review_path.read_bytes()
    validator_sha = _file_sha(validator_path)
    spec = importlib.util.spec_from_file_location("_dexuseu_graph_snapshot_v2_strict_review", validator_path)
    if spec is None or spec.loader is None:
        raise PermissionError("strict v2 review validator cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    validator = getattr(module, "validate_review", None)
    if not callable(validator):
        raise PermissionError("strict v2 review validator API is absent")
    payload = json.loads(review_bytes.decode("ascii"))
    result = validator(payload, repo_root=repo_root)
    expected_hashes = _base_hashes(repo_root)
    required = {
        "valid": True,
        "provider_retrieval_execution_accepted": True,
        "owner_acceptance_creation_accepted": True,
        "downstream_use_accepted": False,
        "open_P0_findings": 0,
        "open_P1_findings": 0,
        "package_sha256s": expected_hashes,
    }
    if type(result) is not dict or result != required:
        raise PermissionError("strict v2 review verdict does not authorize retrieval")
    return {
        "review_sha256": _sha(review_bytes),
        "review_validator_sha256": validator_sha,
        "package_sha256s": expected_hashes,
    }


def owner_acceptance_path(owner: str, repo_root: Path = REPO_ROOT) -> Path:
    if not OWNER_RE.fullmatch(owner):
        raise ValueError("owner_profile_id is invalid")
    return repo_root / OWNER_ACCEPTANCE_TEMPLATE.format(owner=owner)


def owner_acceptance_preflight(owner: str, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    review = _load_validated_review(repo_root)
    return {
        "schema_version": "1.0",
        "artifact": "stage3_dexuseu_graph_snapshot_v2_owner_acceptance",
        "owner_profile_id": owner,
        "decision": "accept_one_credential_free_GET_for_research_date_eligibility_only",
        "source_url": SOURCE_URL,
        "validated_review": review,
        "downstream_date_use_authorized": False,
        "allocation_orders_or_trades_authorized": False,
    }


def _validated_owner_acceptance(config: SnapshotConfig, repo_root: Path) -> tuple[Mapping[str, Any], str]:
    expected = owner_acceptance_preflight(config.owner_profile_id, repo_root)
    raw = owner_acceptance_path(config.owner_profile_id, repo_root).read_bytes()
    if raw != _canonical(expected) + b"\n":
        raise PermissionError("owner acceptance is absent or differs from exact preflight")
    return expected, _sha(raw)


def parse_official_csv(payload: bytes) -> Mapping[str, Any]:
    if not isinstance(payload, bytes) or not payload or len(payload) > MAX_BYTES:
        raise ValueError("CSV payload bytes are invalid")
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV payload is not UTF-8") from exc
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = next(reader)
    except StopIteration as exc:
        raise ValueError("CSV payload is empty") from exc
    if header != ["observation_date", SERIES_ID]:
        raise ValueError("CSV header differs")
    eligible: list[str] = []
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
        if observed.isoformat() != row[0] or not START <= observed <= END:
            raise ValueError(f"CSV row {number} date is out of frozen scope")
        if previous_row is not None and observed <= previous_row:
            raise ValueError("CSV dates are duplicated or not ascending")
        previous_row = observed
        if row[1] == ".":
            missing += 1
            continue
        if not row[1] or row[1].strip() != row[1]:
            raise ValueError(f"CSV row {number} value differs")
        try:
            value = Decimal(row[1])
        except InvalidOperation as exc:
            raise ValueError(f"CSV row {number} value differs") from exc
        if not value.is_finite() or not math.isfinite(float(value)) or value <= 0:
            raise ValueError(f"CSV row {number} value differs")
        if previous_eligible is not None and (observed - previous_eligible).days > MAX_ELIGIBLE_GAP_DAYS:
            raise ValueError("eligible observation calendar gap exceeds bound")
        previous_eligible = observed
        eligible.append(observed.isoformat())
    if len(eligible) < MIN_ELIGIBLE:
        raise ValueError("eligible observation count is below completeness floor")
    if eligible[0] != START.isoformat():
        raise ValueError("first eligible date differs")
    last = date.fromisoformat(eligible[-1])
    if not LAST_FLOOR <= last <= END:
        raise ValueError("last eligible date differs")
    return {"eligible_dates": tuple(eligible), "eligible_count": len(eligible), "missing_count": missing, "row_count": rows, "first_eligible_date": eligible[0], "last_eligible_date": eligible[-1]}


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
    started = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    try:
        connection.request("GET", target, headers={"Accept": "text/csv, application/csv", "User-Agent": "invest-copilot-research/2", "Connection": "close"})
        response = connection.getresponse()
        sock = connection.sock
        if sock is None:
            raise ValueError("verified TLS socket evidence unavailable")
        tls_version = sock.version()
        cipher = sock.cipher()
        certificate = sock.getpeercert(binary_form=True)
        if tls_version not in {"TLSv1.2", "TLSv1.3"} or not cipher or not certificate:
            raise ValueError("verified TLS evidence differs")
        content_type = response.headers.get_content_type().lower()
        if response.status != 200 or content_type not in ALLOWED_CONTENT_TYPES:
            raise ValueError("official response status or content type differs")
        payload = response.read(MAX_BYTES + 1)
        if len(payload) > MAX_BYTES:
            raise ValueError("official response exceeds byte limit")
        if response.length not in {None, 0}:
            raise ValueError("official response body was not completely consumed")
        headers = {name: response.headers.get(name) for name in SELECTED_HEADERS}
        receipt = {
            "request": {"method": "GET", "scheme": "https", "host": parsed.hostname, "port": 443, "target": target, "final_url": SOURCE_URL},
            "response": {"status": response.status, "reason": response.reason, "selected_headers": headers, "body_size": len(payload), "body_sha256": _sha(payload), "read_complete": True},
            "TLS": {"version": tls_version, "cipher": cipher[0], "peer_certificate_sha256": _sha(certificate), "hostname_verified_by_default_context": True},
            "attempt_started_at": started,
            "evidence_scope": "secret_free_local_attempt_evidence_not_remote_nonrepudiation",
        }
        return payload, receipt
    finally:
        connection.close()


def _check_private_directory(fd: int) -> None:
    info = os.fstat(fd)
    if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.geteuid():
        raise PermissionError("private directory owner or mode differs")


def _open_dir(parent_fd: int, name: str, *, create: bool) -> tuple[int, bool]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,127}", name, re.ASCII):
        raise ValueError("private path component is invalid")
    created = False
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent_fd)
            os.fsync(parent_fd)
            created = True
        except FileExistsError:
            pass
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    _check_private_directory(fd)
    return fd, created


def _write_file(fd: int, name: str, payload: bytes) -> None:
    handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    try:
        view = memoryview(payload)
        while view:
            written = os.write(handle, view)
            if written <= 0:
                raise OSError("private write made no progress")
            view = view[written:]
        os.fsync(handle)
    finally:
        os.close(handle)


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


def _rename_noreplace(parent_fd: int, source: str, destination: str) -> None:
    """Atomically publish a directory without replacing an existing name."""
    libc = ctypes.CDLL(None, use_errno=True)
    source_bytes = os.fsencode(source)
    destination_bytes = os.fsencode(destination)
    renameatx = getattr(libc, "renameatx_np", None)
    if renameatx is not None:
        result = renameatx(parent_fd, source_bytes, parent_fd, destination_bytes, 0x00000004)
    else:
        renameat2 = getattr(libc, "renameat2", None)
        if renameat2 is None:
            raise OSError(errno.ENOTSUP, "atomic no-replace rename is unavailable")
        result = renameat2(parent_fd, source_bytes, parent_fd, destination_bytes, 0x00000001)
    if result != 0:
        error = ctypes.get_errno()
        if error == errno.EEXIST:
            raise FileExistsError(error, os.strerror(error), destination)
        raise OSError(error, os.strerror(error), destination)


def _validate_transport_receipt(transport: Mapping[str, Any], raw: bytes) -> None:
    expected_fields = {"request", "response", "TLS", "attempt_started_at", "evidence_scope"}
    if not isinstance(transport, Mapping) or set(transport) != expected_fields:
        raise ValueError("transport receipt fields differ")
    parsed = urlsplit(SOURCE_URL)
    expected_request = {
        "method": "GET", "scheme": "https", "host": parsed.hostname, "port": 443,
        "target": parsed.path + "?" + parsed.query, "final_url": SOURCE_URL,
    }
    if transport["request"] != expected_request:
        raise ValueError("transport request evidence differs")
    response = transport["response"]
    response_fields = {"status", "reason", "selected_headers", "body_size", "body_sha256", "read_complete"}
    if not isinstance(response, Mapping) or set(response) != response_fields:
        raise ValueError("transport response evidence differs")
    headers = response["selected_headers"]
    if not isinstance(headers, Mapping) or set(headers) != set(SELECTED_HEADERS):
        raise ValueError("transport selected headers differ")
    content_type = headers["content-type"]
    if not isinstance(content_type, str) or content_type.split(";", 1)[0].strip().lower() not in ALLOWED_CONTENT_TYPES:
        raise ValueError("transport content type differs")
    if response["status"] != 200 or response["body_size"] != len(raw) or response["body_sha256"] != _sha(raw) or response["read_complete"] is not True:
        raise ValueError("transport response body evidence differs")
    tls = transport["TLS"]
    if (
        not isinstance(tls, Mapping)
        or set(tls) != {"version", "cipher", "peer_certificate_sha256", "hostname_verified_by_default_context"}
        or tls["version"] not in {"TLSv1.2", "TLSv1.3"}
        or not isinstance(tls["cipher"], str)
        or not tls["cipher"]
        or not re.fullmatch(r"[0-9a-f]{64}", tls["peer_certificate_sha256"], re.ASCII)
        or tls["hostname_verified_by_default_context"] is not True
    ):
        raise ValueError("transport TLS evidence differs")
    if not isinstance(transport["attempt_started_at"], str) or not transport["attempt_started_at"].endswith("Z"):
        raise ValueError("transport attempt timestamp differs")
    if transport["evidence_scope"] != "secret_free_local_attempt_evidence_not_remote_nonrepudiation":
        raise ValueError("transport evidence scope differs")


def _build_objects(config: SnapshotConfig, raw: bytes, transport: Mapping[str, Any], governance: Mapping[str, Any], acceptance_sha: str) -> tuple[dict[str, bytes], str]:
    summary = parse_official_csv(raw)
    _validate_transport_receipt(transport, raw)
    dates = _date_csv(summary["eligible_dates"])
    attestation = {
        "schema_version": "2.0", "artifact": "stage3_dexuseu_graph_snapshot_v2_attestation",
        "owner_profile_id": config.owner_profile_id, "retrieval_batch_id": config.retrieval_batch_id,
        "source_url": SOURCE_URL, "series_id": SERIES_ID, "snapshot_semantics": "current_daily_linear",
        "transport": dict(transport), "raw_payload_sha256": _sha(raw), "raw_payload_size": len(raw),
        "date_payload_sha256": _sha(dates), "eligible_observation_count": summary["eligible_count"],
        "missing_observation_count": summary["missing_count"], "source_row_count": summary["row_count"],
        "first_eligible_observation_date": summary["first_eligible_date"], "last_eligible_observation_date": summary["last_eligible_date"],
        "governance": dict(governance), "owner_acceptance_sha256": acceptance_sha,
        "FX_values_outward": False, "historical_vintage_claim": False, "authority": AUTHORITY,
    }
    attestation_bytes = _canonical(attestation) + b"\n"
    raw_name = f"raw-{_sha(raw)}.csv"
    commit = {
        "schema_version": "2.0", "artifact": "stage3_dexuseu_graph_snapshot_v2_commit",
        "files": {raw_name: _sha(raw), "eligible-observation-dates.csv": _sha(dates), "attestation.json": _sha(attestation_bytes)},
        "required_files": [raw_name, "eligible-observation-dates.csv", "attestation.json", "COMMIT.json", "ROOT.json"],
        "verification": "recompute_raw_projection_attestation_governance_commit_and_directory_root",
    }
    commit_bytes = _canonical(commit) + b"\n"
    root_digest = _sha(commit_bytes)
    root = {"schema_version": "2.0", "artifact": "stage3_dexuseu_graph_snapshot_v2_root", "root_digest": root_digest, "commit_sha256": _sha(commit_bytes), "directory_name": f"sha256-{root_digest}"}
    return {raw_name: raw, "eligible-observation-dates.csv": dates, "attestation.json": attestation_bytes, "COMMIT.json": commit_bytes, "ROOT.json": _canonical(root) + b"\n"}, root_digest


def _seal(config: SnapshotConfig, raw: bytes, transport: Mapping[str, Any], governance: Mapping[str, Any], acceptance_sha: str) -> Mapping[str, Any]:
    objects, root_digest = _build_objects(config, raw, transport, governance, acceptance_sha)
    final_name = f"sha256-{root_digest}"
    base_fd = os.open(config.private_truth_base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    opened = [base_fd]
    stage = f"txn-{secrets.token_hex(16)}"
    product_fd: int | None = None
    published = False
    try:
        _check_private_directory(base_fd)
        current = base_fd
        for component in (config.owner_profile_id, "market-data", "dexuseu-graph-v2"):
            current, _ = _open_dir(current, component, create=True)
            opened.append(current)
        product_fd = current
        if final_name in os.listdir(product_fd):
            raise FileExistsError("content root already exists")
        os.mkdir(stage, 0o700, dir_fd=product_fd)
        os.fsync(product_fd)
        stage_fd, _ = _open_dir(product_fd, stage, create=False)
        try:
            for name, payload in objects.items():
                _write_file(stage_fd, name, payload)
            os.fsync(stage_fd)
        finally:
            os.close(stage_fd)
        if final_name in os.listdir(product_fd):
            raise FileExistsError("content root appeared before publication")
        _rename_noreplace(product_fd, stage, final_name)
        published = True
        os.fsync(product_fd)
    except Exception:
        if product_fd is not None and not published:
            _remove_tree_at(product_fd, stage)
        raise
    finally:
        for fd in reversed(opened):
            os.close(fd)
    final_path = config.private_truth_base / config.owner_profile_id / "market-data" / "dexuseu-graph-v2" / final_name
    verified = verify_published(final_path, expected_root_digest=root_digest, expected_owner=config.owner_profile_id, expected_batch=config.retrieval_batch_id, expected_governance=governance, expected_acceptance_sha=acceptance_sha)
    return {"root_digest": root_digest, "directory_name": final_name, "eligible_observation_count": verified["eligible_observation_count"], "first_eligible_observation_date": verified["first_eligible_observation_date"], "last_eligible_observation_date": verified["last_eligible_observation_date"], "FX_values_outward": False, "authority": AUTHORITY}


def verify_published(path: Path, *, expected_root_digest: str, expected_owner: str, expected_batch: str, expected_governance: Mapping[str, Any], expected_acceptance_sha: str) -> Mapping[str, Any]:
    if path.is_symlink() or not path.is_dir() or path.name != f"sha256-{expected_root_digest}" or stat.S_IMODE(path.stat().st_mode) != 0o700:
        raise ValueError("published root identity differs")
    files = {item.name for item in path.iterdir()}
    if any(item.is_symlink() or not item.is_file() or stat.S_IMODE(item.stat().st_mode) != 0o600 for item in path.iterdir()):
        raise ValueError("published file identity differs")
    commit_bytes = (path / "COMMIT.json").read_bytes()
    if _sha(commit_bytes) != expected_root_digest:
        raise ValueError("published root digest differs")
    commit = json.loads(commit_bytes.decode("ascii"))
    if files != set(commit["required_files"]) or set(commit["files"]) != files - {"COMMIT.json", "ROOT.json"}:
        raise ValueError("published file inventory differs")
    for name, digest in commit["files"].items():
        if _file_sha(path / name) != digest:
            raise ValueError("published file digest differs")
    root = json.loads((path / "ROOT.json").read_text(encoding="ascii"))
    expected_root = {"schema_version": "2.0", "artifact": "stage3_dexuseu_graph_snapshot_v2_root", "root_digest": expected_root_digest, "commit_sha256": expected_root_digest, "directory_name": path.name}
    if root != expected_root or (path / "ROOT.json").read_bytes() != _canonical(expected_root) + b"\n":
        raise ValueError("published root marker differs")
    raw_names = [name for name in commit["files"] if name.startswith("raw-")]
    if len(raw_names) != 1:
        raise ValueError("published raw inventory differs")
    raw = (path / raw_names[0]).read_bytes()
    summary = parse_official_csv(raw)
    dates = _date_csv(summary["eligible_dates"])
    if (path / "eligible-observation-dates.csv").read_bytes() != dates:
        raise ValueError("published date projection differs")
    attestation_bytes = (path / "attestation.json").read_bytes()
    attestation = json.loads(attestation_bytes.decode("ascii"))
    expected_objects, rebuilt_root = _build_objects(SnapshotConfig(expected_owner, path.parents[3], expected_batch), raw, attestation["transport"], expected_governance, expected_acceptance_sha)
    if rebuilt_root != expected_root_digest or attestation_bytes != expected_objects["attestation.json"] or commit_bytes != expected_objects["COMMIT.json"]:
        raise ValueError("published semantics differ")
    return {"valid": True, "root_digest": expected_root_digest, "eligible_observation_count": summary["eligible_count"], "first_eligible_observation_date": summary["first_eligible_date"], "last_eligible_observation_date": summary["last_eligible_date"], "downstream_date_use_authorized": False, "trades_authorized": False}


def execute(config: SnapshotConfig, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    config.validate()
    load_contract(repo_root / CONTRACT_REL)
    acceptance, acceptance_sha = _validated_owner_acceptance(config, repo_root)
    raw, receipt = _fetch_official_csv()
    return _seal(config, raw, receipt, acceptance["validated_review"], acceptance_sha)
