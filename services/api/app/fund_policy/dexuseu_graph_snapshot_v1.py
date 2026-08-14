"""Minimal credential-free official FRED DEXUSEU snapshot foundation."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import secrets
import ssl
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener


REPO_ROOT = Path(__file__).resolve().parents[4]
CONTRACT_PATH = REPO_ROOT / "docs/fund/stage3-dexuseu-graph-snapshot-contract-v1-2026-08-08.json"
IMPLEMENTATION_PATH = REPO_ROOT / "services/api/app/fund_policy/dexuseu_graph_snapshot_v1.py"
TESTS_PATH = REPO_ROOT / "services/api/tests/test_dexuseu_graph_snapshot_v1.py"
REVIEW_PATH = REPO_ROOT / "docs/fund/stage3-dexuseu-graph-snapshot-v1-independent-review-2026-08-08.json"
OWNER_ACCEPTANCE_TEMPLATE = "docs/fund/stage3-dexuseu-graph-snapshot-v1-owner-acceptance-{owner}.json"
SOURCE_URL = (
    "https://fred.stlouisfed.org/graph/fredgraph.csv?"
    "coed=2026-07-31&cosd=1999-01-04&id=DEXUSEU"
)
SERIES_ID = "DEXUSEU"
OBSERVATION_START = "1999-01-04"
OBSERVATION_END = "2026-07-31"
MAX_BYTES = 2_000_000
HASH_KEYS = ("contract", "implementation", "tests", "independent_review")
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
        if not self.owner_profile_id or not all(
            character.islower() or character.isdigit() or character in "_-"
            for character in self.owner_profile_id
        ):
            raise ValueError("owner_profile_id is invalid")
        if not self.retrieval_batch_id.startswith("dexuseu-graph-20260731-"):
            raise ValueError("retrieval_batch_id must bind the frozen source end date")
        if (
            not self.private_truth_base.is_absolute()
            or self.private_truth_base.name != ".fund-account-truth"
            or ".." in self.private_truth_base.parts
        ):
            raise ValueError("private_truth_base is invalid")
        return self


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, "redirect prohibited", headers, fp)


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")


def _sha_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha_file(path: Path) -> str:
    return _sha_bytes(path.read_bytes())


def _package_hashes(repo_root: Path = REPO_ROOT) -> dict[str, str]:
    paths = {
        "contract": repo_root / CONTRACT_PATH.relative_to(REPO_ROOT),
        "implementation": repo_root / IMPLEMENTATION_PATH.relative_to(REPO_ROOT),
        "tests": repo_root / TESTS_PATH.relative_to(REPO_ROOT),
        "independent_review": repo_root / REVIEW_PATH.relative_to(REPO_ROOT),
    }
    if any(path.is_symlink() or not path.is_file() for path in paths.values()):
        raise PermissionError("exact reviewed package is incomplete")
    return {key: _sha_file(path) for key, path in paths.items()}


def load_contract(path: Path = CONTRACT_PATH) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="ascii"))
    if (
        payload.get("artifact") != "stage3_dexuseu_graph_snapshot_contract_v1"
        or payload.get("source", {}).get("exact_query")
        != "coed=2026-07-31&cosd=1999-01-04&id=DEXUSEU"
        or payload.get("source", {}).get("credential_required") is not False
        or payload.get("authority") != AUTHORITY
        or any(payload.get("authority", {}).values())
    ):
        raise ValueError("graph snapshot contract differs")
    return payload


def _load_accepted_review(repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    path = repo_root / REVIEW_PATH.relative_to(REPO_ROOT)
    payload = json.loads(path.read_text(encoding="ascii"))
    if (
        payload.get("artifact") != "stage3_dexuseu_graph_snapshot_v1_independent_review"
        or payload.get("verdict", {}).get("provider_retrieval_execution_accepted") is not True
        or payload.get("verdict", {}).get("downstream_date_use_accepted") is not False
    ):
        raise PermissionError("independent review does not accept retrieval execution")
    expected = {
        "contract": _sha_file(repo_root / CONTRACT_PATH.relative_to(REPO_ROOT)),
        "implementation": _sha_file(repo_root / IMPLEMENTATION_PATH.relative_to(REPO_ROOT)),
        "tests": _sha_file(repo_root / TESTS_PATH.relative_to(REPO_ROOT)),
    }
    bindings = payload.get("bindings", {})
    if any(bindings.get(key, {}).get("sha256") != digest for key, digest in expected.items()):
        raise PermissionError("independent review package bindings differ")
    return payload


def owner_acceptance_path(owner: str, repo_root: Path = REPO_ROOT) -> Path:
    return repo_root / OWNER_ACCEPTANCE_TEMPLATE.format(owner=owner)


def owner_acceptance_preflight(owner: str, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    _load_accepted_review(repo_root)
    hashes = _package_hashes(repo_root)
    return {
        "schema_version": "1.0",
        "artifact": "stage3_dexuseu_graph_snapshot_v1_owner_acceptance",
        "owner_profile_id": owner,
        "decision": "accept_one_credential_free_provider_retrieval_for_research_date_eligibility_only",
        "source_url": SOURCE_URL,
        "package_sha256s": hashes,
        "downstream_date_use_authorized": False,
        "allocation_orders_or_trades_authorized": False,
    }


def _validate_owner_acceptance(config: SnapshotConfig, repo_root: Path = REPO_ROOT) -> None:
    expected = owner_acceptance_preflight(config.owner_profile_id, repo_root)
    path = owner_acceptance_path(config.owner_profile_id, repo_root)
    raw = path.read_bytes()
    if raw != _canonical_bytes(expected) + b"\n":
        raise PermissionError("owner acceptance is absent or differs from exact preflight")


def _fetch_official_csv() -> tuple[bytes, Mapping[str, Any]]:
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    opener = build_opener(_NoRedirect(), HTTPSHandler(context=context))
    request = Request(SOURCE_URL, headers={"Accept": "text/csv", "User-Agent": "invest-copilot-research/1"})
    started = datetime.now(timezone.utc)
    with opener.open(request, timeout=60) as response:
        if response.status != 200 or response.geturl() != SOURCE_URL:
            raise ValueError("official FRED response status or final URL differs")
        content_type = response.headers.get_content_type()
        if content_type not in {"text/csv", "application/csv", "application/octet-stream"}:
            raise ValueError("official FRED response content type differs")
        payload = response.read(MAX_BYTES + 1)
        if len(payload) > MAX_BYTES:
            raise ValueError("official FRED response exceeds byte limit")
    return payload, {
        "source_url": SOURCE_URL,
        "HTTP_status": 200,
        "content_type": content_type,
        "retrieved_at": started.isoformat(timespec="microseconds").replace("+00:00", "Z"),
        "TLS_context": "python_default_CA_store_hostname_verification_TLSv1_2_minimum",
    }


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
    dates: list[str] = []
    missing = 0
    previous: date | None = None
    for number, row in enumerate(reader, start=2):
        if len(row) != 2:
            raise ValueError(f"CSV row {number} field count differs")
        try:
            observed = date.fromisoformat(row[0])
        except ValueError as exc:
            raise ValueError(f"CSV row {number} date differs") from exc
        if observed.isoformat() != row[0] or observed < date.fromisoformat(OBSERVATION_START):
            raise ValueError(f"CSV row {number} date is out of scope")
        if observed > date.fromisoformat(OBSERVATION_END):
            raise ValueError("CSV contains observation after frozen end")
        if previous is not None and observed <= previous:
            raise ValueError("CSV dates are duplicated or not ascending")
        previous = observed
        if row[1] == ".":
            missing += 1
            continue
        if not row[1] or row[1].strip() != row[1]:
            raise ValueError(f"CSV row {number} value is not a strict decimal")
        try:
            value = Decimal(row[1])
        except InvalidOperation as exc:
            raise ValueError(f"CSV row {number} value is not decimal") from exc
        if not value.is_finite() or not math.isfinite(float(value)) or value <= 0:
            raise ValueError(f"CSV row {number} value is not finite and positive")
        dates.append(observed.isoformat())
    if not dates:
        raise ValueError("CSV has no eligible observations")
    return {
        "eligible_dates": tuple(dates),
        "eligible_count": len(dates),
        "missing_count": missing,
        "first_eligible_date": dates[0],
        "last_eligible_date": dates[-1],
    }


def _date_csv(dates: tuple[str, ...]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(["observation_date"])
    writer.writerows((value,) for value in dates)
    return output.getvalue().encode("ascii")


def _open_dir(parent_fd: int, name: str, *, create: bool) -> int:
    if not name or name in {".", ".."} or "/" in name:
        raise ValueError("private path component is invalid")
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent_fd)
        except FileExistsError:
            pass
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    mode = os.fstat(fd).st_mode & 0o777
    if mode != 0o700:
        os.close(fd)
        raise PermissionError("private directory mode differs")
    return fd


def _write_file(directory_fd: int, name: str, payload: bytes) -> None:
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    try:
        view = memoryview(payload)
        while view:
            written = os.write(fd, view)
            if written <= 0:
                raise OSError("private file write made no progress")
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)


def _seal(config: SnapshotConfig, raw: bytes, transport: Mapping[str, Any]) -> Mapping[str, Any]:
    summary = parse_official_csv(raw)
    dates = _date_csv(summary["eligible_dates"])
    raw_hash = _sha_bytes(raw)
    attestation = {
        "schema_version": "1.0",
        "artifact": "stage3_dexuseu_graph_snapshot_v1_attestation",
        "owner_profile_id": config.owner_profile_id,
        "retrieval_batch_id": config.retrieval_batch_id,
        "source_url": SOURCE_URL,
        "transport": dict(transport),
        "raw_payload_sha256": raw_hash,
        "raw_payload_size": len(raw),
        "date_payload_sha256": _sha_bytes(dates),
        "eligible_observation_count": summary["eligible_count"],
        "missing_observation_count": summary["missing_count"],
        "first_eligible_observation_date": summary["first_eligible_date"],
        "last_eligible_observation_date": summary["last_eligible_date"],
        "FX_values_outward": False,
        "historical_vintage_claim": False,
        "authority": AUTHORITY,
    }
    attestation_bytes = _canonical_bytes(attestation) + b"\n"
    commit = {
        "raw_filename": f"raw-{raw_hash}.csv",
        "raw_sha256": raw_hash,
        "dates_sha256": _sha_bytes(dates),
        "attestation_sha256": _sha_bytes(attestation_bytes),
    }
    commit_bytes = _canonical_bytes(commit) + b"\n"

    base_fd = os.open(config.private_truth_base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    opened = [base_fd]
    stage = f"txn-{secrets.token_hex(16)}"
    try:
        current = base_fd
        for component in (config.owner_profile_id, "market-data", "dexuseu-graph-v1"):
            current = _open_dir(current, component, create=True)
            opened.append(current)
        product_fd = current
        if config.retrieval_batch_id in os.listdir(product_fd):
            raise FileExistsError("retrieval batch already exists; use a new reviewed batch id")
        os.mkdir(stage, 0o700, dir_fd=product_fd)
        stage_fd = _open_dir(product_fd, stage, create=False)
        try:
            _write_file(stage_fd, commit["raw_filename"], raw)
            _write_file(stage_fd, "eligible-observation-dates.csv", dates)
            _write_file(stage_fd, "attestation.json", attestation_bytes)
            _write_file(stage_fd, "COMMIT.json", commit_bytes)
            os.fsync(stage_fd)
        finally:
            os.close(stage_fd)
        os.rename(stage, config.retrieval_batch_id, src_dir_fd=product_fd, dst_dir_fd=product_fd)
        os.fsync(product_fd)
    finally:
        for fd in reversed(opened):
            os.close(fd)
    return {
        "retrieval_batch_id": config.retrieval_batch_id,
        "raw_payload_sha256": raw_hash,
        "eligible_observation_count": summary["eligible_count"],
        "first_eligible_observation_date": summary["first_eligible_date"],
        "last_eligible_observation_date": summary["last_eligible_date"],
        "date_payload_sha256": _sha_bytes(dates),
        "FX_values_outward": False,
        "authority": AUTHORITY,
    }


def execute(config: SnapshotConfig, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    config.validate()
    load_contract(repo_root / CONTRACT_PATH.relative_to(REPO_ROOT))
    _validate_owner_acceptance(config, repo_root)
    raw, transport = _fetch_official_csv()
    return _seal(config, raw, transport)
