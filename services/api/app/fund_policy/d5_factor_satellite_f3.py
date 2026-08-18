"""Prospective-only paper ledger for the two surviving factor expressions."""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping
from zoneinfo import ZoneInfo

from app.fund_policy.execution_evidence import parse_ibkr_liquid_session


FIRST_ELIGIBLE_SESSION = date(2026, 8, 17)
DECLARATION_NAME = "d5-factor-satellite-f3-ledger-declaration-v3-2026-08-17.json"
TIMEZONE_ID = "Europe/Amsterdam"
MAX_FUTURE_COMMITMENT_DAYS = 7
WINDOW_TOLERANCE_SECONDS = 300
MAX_QUOTE_FUTURE_SKEW_SECONDS = 2
MAX_CROSS_INSTRUMENT_SKEW_SECONDS = 2
MAX_RECORD_WRITE_DELAY_SECONDS = 30
SOURCE = "IBKR_GATEWAY_LIVE_ONLY_TICK_BY_TICK_BID_ASK"
INSTRUMENTS = {
    "SPYI": {"isin": "IE00B3YLTY66", "con_id": 89384965, "exchange": "IBIS2", "symbol": "SPYI", "local_symbol": "SPYI", "primary_exchange": "IBIS2"},
    "AVWC": {"isin": "IE000RJECXS5", "con_id": 732963360, "exchange": "IBIS2", "symbol": "AVWC", "local_symbol": "AVWC", "primary_exchange": "IBIS2"},
    "IS3R": {"isin": "IE00BP3QZ825", "con_id": 183908189, "exchange": "IBIS2", "symbol": "IWMO", "local_symbol": "IS3R", "primary_exchange": "BVME.ETF"},
}
MARK_KEYS = set(next(iter(INSTRUMENTS.values()))) | {
    "currency", "source", "exchange_at", "received_at", "bid", "ask",
}
AUTHORITY = {
    "research_only": True,
    "allocation_authorized": False,
    "deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
    "automatic_portfolio_use": False,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def build_declaration(repo_root: Path) -> dict[str, Any]:
    evidence_paths = (
        "docs/fund/d5-factor-satellite-dose-f0-inventory-v1-2026-08-16.json",
        "docs/fund/d5-factor-satellite-f1-ibkr-contract-qualification-v1-2026-08-16.json",
        "docs/fund/d5-factor-satellite-f3-prospective-ledger-prereg-v1-2026-08-16.md",
    )
    evidence = []
    for reference in evidence_paths:
        path = (repo_root / reference).resolve()
        if not path.is_relative_to(repo_root.resolve()) or not path.is_file():
            raise ValueError("F3 evidence reference is unavailable")
        evidence.append({"reference": reference, "sha256": sha256_bytes(path.read_bytes())})
    return {
        "schema_version": "3.0",
        "artifact": "d5_factor_satellite_f3_ledger_declaration",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "first_eligible_session": FIRST_ELIGIBLE_SESSION.isoformat(),
        "candidate_classes": ["qv_long_only", "global_momentum"],
        "point_ids": ["R04", "R06", "R08", "R10", "R12", "R14", "R16"],
        "dose_bps_of_global_equity": list(range(0, 5001, 500)),
        "sampling": {
            "label": "session_50",
            "window_tolerance_seconds": WINDOW_TOLERANCE_SECONDS,
            "maximum_quote_future_skew_seconds": MAX_QUOTE_FUTURE_SKEW_SECONDS,
            "maximum_cross_instrument_receipt_skew_seconds": MAX_CROSS_INSTRUMENT_SKEW_SECONDS,
            "maximum_record_write_delay_seconds": MAX_RECORD_WRITE_DELAY_SECONDS,
            "exchange_timestamp_semantics": "last_bid_ask_state_change",
            "sampling_timestamp": "local_callback_receipt",
            "source": SOURCE,
        },
        "instruments": INSTRUMENTS,
        "evidence": evidence,
        "authority": AUTHORITY,
    }


def _load_declaration(repo_root: Path, declaration_path: Path) -> tuple[dict[str, Any], str]:
    expected_path = (repo_root / "docs/fund" / DECLARATION_NAME).resolve()
    if declaration_path.resolve() != expected_path or not expected_path.is_file():
        raise ValueError("exact canonical F3 declaration is required")
    raw = expected_path.read_bytes()
    expected = build_declaration(repo_root)
    if raw != canonical_bytes(expected):
        raise ValueError("F3 declaration or its evidence bindings differ")
    return expected, sha256_bytes(raw)


def _atomic_exclusive_write(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    descriptor, temporary = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


@contextmanager
def _ledger_lock(root: Path) -> Iterator[None]:
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    descriptor = os.open(root / ".ledger.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def write_session_commitment(
    root: Path, *, repo_root: Path, declaration_path: Path,
    session_date: str, liquid_hours_by_symbol: Mapping[str, str],
) -> tuple[Path, str]:
    declaration, declaration_sha256 = _load_declaration(repo_root, declaration_path)
    try:
        parsed_date = date.fromisoformat(session_date)
    except (TypeError, ValueError) as exc:
        raise ValueError("session date must be ISO calendar date") from exc
    now = _utc_now()
    local_today = now.astimezone(ZoneInfo(TIMEZONE_ID)).date()
    if parsed_date < FIRST_ELIGIBLE_SESSION or parsed_date < local_today:
        raise ValueError("historical commitment or backfill is prohibited")
    if parsed_date > local_today + timedelta(days=MAX_FUTURE_COMMITMENT_DAYS):
        raise ValueError("commitment date is outside the bounded horizon")
    if set(liquid_hours_by_symbol) != set(INSTRUMENTS):
        raise ValueError("exact three-instrument liquid-hours set required")
    sessions = [
        parse_ibkr_liquid_session(liquid_hours_by_symbol[symbol], TIMEZONE_ID, local_date=session_date)
        for symbol in INSTRUMENTS
    ]
    if len(set(sessions)) != 1:
        raise ValueError("candidate regular sessions differ")
    opened, closed = sessions[0]
    target = opened + (closed - opened) / 2
    window_open = target - timedelta(seconds=WINDOW_TOLERANCE_SECONDS)
    window_close = target + timedelta(seconds=WINDOW_TOLERANCE_SECONDS)
    if now >= window_open.astimezone(timezone.utc):
        raise ValueError("commitment must precede the sampling window")
    payload = {
        "schema_version": "1.0", "artifact": "d5_factor_satellite_f3_session_commitment",
        "session_date": session_date, "session_open": opened.isoformat(), "session_close": closed.isoformat(),
        "window_open": window_open.isoformat(), "window_close": window_close.isoformat(),
        "liquid_hours_sha256": {symbol: sha256_bytes(liquid_hours_by_symbol[symbol].encode("ascii")) for symbol in INSTRUMENTS},
        "declaration_sha256": declaration_sha256, "declaration_authority": declaration["authority"],
    }
    body = canonical_bytes(payload)
    target_path = root / "commitments" / f"{session_date}.json"
    with _ledger_lock(root):
        _atomic_exclusive_write(target_path, body)
    return target_path, sha256_bytes(body)


def _validate_marks(session_date: str, marks: Mapping[str, Any], commitment: Mapping[str, Any], now: datetime) -> dict[str, Any]:
    if not isinstance(marks, Mapping) or set(marks) != set(INSTRUMENTS):
        raise ValueError("marks must contain the exact three-instrument set")
    window_open = datetime.fromisoformat(commitment["window_open"])
    window_close = datetime.fromisoformat(commitment["window_close"])
    if not window_open.astimezone(timezone.utc) <= now <= window_close.astimezone(timezone.utc) + timedelta(seconds=MAX_RECORD_WRITE_DELAY_SECONDS):
        raise ValueError("outcome write is outside its committed window")
    normalized, receipts = {}, []
    for label, expected in INSTRUMENTS.items():
        raw = marks[label]
        if not isinstance(raw, Mapping) or set(raw) != MARK_KEYS:
            raise ValueError("mark schema differs")
        if any(raw[key] != expected[key] for key in expected) or raw["currency"] != "EUR" or raw["source"] != SOURCE:
            raise ValueError("mark contract identity or source differs")
        try:
            exchange_at = datetime.fromisoformat(str(raw["exchange_at"]))
            received_at = datetime.fromisoformat(str(raw["received_at"]))
        except ValueError as exc:
            raise ValueError("mark timestamps must be ISO datetimes") from exc
        if any(value.tzinfo is None or value.utcoffset() is None for value in (exchange_at, received_at)):
            raise ValueError("mark timestamps must be timezone-aware")
        if not window_open <= received_at.astimezone(window_open.tzinfo) <= window_close:
            raise ValueError("mark lies outside committed sampling window")
        age = (received_at.astimezone(timezone.utc) - exchange_at.astimezone(timezone.utc)).total_seconds()
        receipt_age = (now - received_at.astimezone(timezone.utc)).total_seconds()
        if (
            age < -MAX_QUOTE_FUTURE_SKEW_SECONDS
            or receipt_age < 0
            or receipt_age > MAX_RECORD_WRITE_DELAY_SECONDS
        ):
            raise ValueError("mark is stale or has invalid timestamp order")
        bid, ask = float(raw["bid"]), float(raw["ask"])
        if not all(math.isfinite(value) and value > 0 for value in (bid, ask)) or ask < bid:
            raise ValueError("bid and ask must be finite positive and ordered")
        receipts.append(received_at.astimezone(timezone.utc))
        normalized[label] = {**dict(raw), "bid": bid, "ask": ask, "mid": (bid + ask) / 2}
    if (max(receipts) - min(receipts)).total_seconds() > MAX_CROSS_INSTRUMENT_SKEW_SECONDS:
        raise ValueError("cross-instrument quote skew exceeds limit")
    return normalized


def _validated_chain(mark_root: Path, declaration_sha256: str) -> tuple[str | None, str | None]:
    previous_hash, previous_date = None, None
    for path in sorted(mark_root.glob("????-??-??.json")) if mark_root.exists() else []:
        raw = path.read_bytes()
        head_path = mark_root.parent / "heads" / f"{path.stem}.sha256"
        if not head_path.is_file() or head_path.read_text(encoding="ascii") != sha256_bytes(raw) + "\n":
            raise ValueError("existing ledger chain head differs")
        payload = json.loads(raw)
        if payload.get("artifact") != "d5_factor_satellite_f3_session_mark" or payload.get("session_date") != path.stem:
            raise ValueError("existing ledger record schema differs")
        if payload.get("declaration_sha256") != declaration_sha256 or payload.get("previous_record_sha256") != previous_hash:
            raise ValueError("existing ledger chain or declaration binding differs")
        if previous_date is not None and path.stem <= previous_date:
            raise ValueError("existing ledger chronology differs")
        previous_hash, previous_date = sha256_bytes(raw), path.stem
    return previous_hash, previous_date


def write_session_record(
    root: Path, *, repo_root: Path, declaration_path: Path,
    session_date: str, marks: Mapping[str, Any],
) -> tuple[Path, str]:
    _, declaration_sha256 = _load_declaration(repo_root, declaration_path)
    commitment_path = root / "commitments" / f"{session_date}.json"
    if not commitment_path.is_file():
        raise ValueError("pre-outcome session commitment is required")
    commitment_raw = commitment_path.read_bytes()
    commitment = json.loads(commitment_raw)
    if commitment.get("artifact") != "d5_factor_satellite_f3_session_commitment" or commitment.get("session_date") != session_date or commitment.get("declaration_sha256") != declaration_sha256:
        raise ValueError("session commitment binding differs")
    now = _utc_now()
    normalized = _validate_marks(session_date, marks, commitment, now)
    mark_root = root / "marks"
    with _ledger_lock(root):
        previous_hash, previous_date = _validated_chain(mark_root, declaration_sha256)
        if previous_date is not None and session_date <= previous_date:
            raise FileExistsError("session records are append-only and cannot backfill")
        payload = {
            "schema_version": "2.0", "artifact": "d5_factor_satellite_f3_session_mark",
            "session_date": session_date, "declaration_sha256": declaration_sha256,
            "commitment_sha256": sha256_bytes(commitment_raw),
            "previous_record_sha256": previous_hash, "marks": normalized, "authority": AUTHORITY,
        }
        body = canonical_bytes(payload)
        target = mark_root / f"{session_date}.json"
        _atomic_exclusive_write(target, body)
        _atomic_exclusive_write(
            root / "heads" / f"{session_date}.sha256",
            (sha256_bytes(body) + "\n").encode("ascii"),
        )
    return target, sha256_bytes(body)
