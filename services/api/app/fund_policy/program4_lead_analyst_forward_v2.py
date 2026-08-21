"""Program 4 successor registry with explicit source health and score semantics."""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping


ACTIVATION = datetime(2026, 8, 19, 10, 30, tzinfo=timezone.utc)
MODEL_VERSION = "lead_analyst:v1"
ARCHITECTURE_ID = "direct_lead_analyst_baseline:v1"
EXPRESSION_MIN_RAW_CONVICTION = 70
MAX_PRICE_AGE = timedelta(hours=24)
SOURCE_STALE_AFTER = timedelta(days=7)
AUTHORITY = {
    "research_only": True,
    "model_calls": False,
    "historical_import": False,
    "outcome_access": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("ascii") + b"\n"


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def declaration(prereg_sha256: str) -> dict[str, Any]:
    return {
        "schema_version": "2.0",
        "artifact": "program4_lead_analyst_forward_declaration",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "activation": ACTIVATION.isoformat(),
        "source_model_version": MODEL_VERSION,
        "source_architecture_id": ARCHITECTURE_ID,
        "capture_rule": "all_otherwise_valid_positive_and_negative_rows",
        "raw_conviction_semantics": "uncalibrated_model_score_not_probability",
        "paper_expression_minimum_raw_conviction": EXPRESSION_MIN_RAW_CONVICTION,
        "maximum_price_age_hours": MAX_PRICE_AGE.total_seconds() / 3600,
        "stable_security_identifier": "sharadar_tickers.permaticker",
        "expressions": {
            "NEGATIVE": "future_exclusion_screen_input_only",
            "POSITIVE": "future_small_pick_input_only",
        },
        "preregistration_sha256": prereg_sha256,
        "authority": AUTHORITY,
    }


def _aware(value: Any, field: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field}_invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field}_not_timezone_aware")
    return parsed.astimezone(timezone.utc)


def source_health(
    *, now: datetime, total_rows: int, post_activation_rows: int,
    latest_run_ts: datetime | None,
) -> str:
    now = _aware(now, "now")
    if post_activation_rows == 0:
        return "SOURCE_EMPTY_AFTER_ACTIVATION"
    if latest_run_ts is None or now - _aware(latest_run_ts, "latest_run_ts") > SOURCE_STALE_AFTER:
        return "SOURCE_STALE"
    return "LIVE"


def classify_row(
    row: Mapping[str, Any], *, activation: datetime = ACTIVATION,
    model_version: str = MODEL_VERSION, architecture_id: str = ARCHITECTURE_ID,
    allowed_views: frozenset[str] = frozenset({"POSITIVE", "NEGATIVE"}),
) -> tuple[str, dict[str, Any]]:
    run_ts = _aware(row.get("run_ts"), "run_ts")
    decision_ts = _aware(row.get("created_at") or row.get("run_ts"), "decision_ts")
    if decision_ts < run_ts or decision_ts - run_ts > timedelta(hours=1):
        raise ValueError("decision_timestamp_invalid")
    if run_ts < activation:
        raise ValueError("historical_row")
    if row.get("model_version") != model_version:
        raise ValueError("model_version_ineligible")
    if str(row.get("region") or "").lower() != "us":
        raise ValueError("region_ineligible")
    try:
        row_id = int(row.get("id"))
        permaticker = int(row.get("permaticker"))
        conviction = int(row.get("conviction"))
    except (TypeError, ValueError) as exc:
        raise ValueError("identity_or_conviction_invalid") from exc
    if row_id <= 0 or permaticker <= 0:
        raise ValueError("stable_security_identity_missing")
    if not 0 <= conviction <= 100:
        raise ValueError("conviction_invalid")
    view = str(row.get("view") or "").upper()
    if view not in allowed_views:
        raise ValueError("directional_view_ineligible")
    cutoff = _aware(row.get("screener_run_ts"), "evidence_cutoff")
    if cutoff > run_ts:
        raise ValueError("evidence_cutoff_after_decision")
    evidence_ids = row.get("evidence_ids")
    if not isinstance(evidence_ids, list) or not evidence_ids:
        raise ValueError("evidence_ids_missing")
    try:
        evidence_ids = [int(value) for value in evidence_ids]
    except (TypeError, ValueError) as exc:
        raise ValueError("evidence_ids_invalid") from exc
    if any(value <= 0 for value in evidence_ids):
        raise ValueError("evidence_ids_invalid")
    price_snapshot = row.get("price_snapshot")
    if not isinstance(price_snapshot, Mapping):
        raise ValueError("price_snapshot_missing")
    try:
        price = float(price_snapshot.get("price"))
    except (TypeError, ValueError) as exc:
        raise ValueError("price_invalid") from exc
    if not math.isfinite(price) or price <= 0:
        raise ValueError("price_invalid")
    price_source = str(price_snapshot.get("source") or "").strip()
    if not price_source or price_source.lower() == "none":
        raise ValueError("price_source_missing")
    price_asof = _aware(price_snapshot.get("asof_ts"), "price_asof")
    if price_asof > decision_ts or decision_ts - price_asof > MAX_PRICE_AGE:
        raise ValueError("price_not_decision_time_fresh")
    checklist = row.get("checklist_json")
    if not isinstance(checklist, Mapping):
        raise ValueError("checklist_missing")
    normalized = {
        "row_id": row_id,
        "run_ts": run_ts.isoformat(),
        "decision_ts": decision_ts.isoformat(),
        "evidence_cutoff": cutoff.isoformat(),
        "security_id_type": "SHARADAR_PERMATICKER",
        "security_id": permaticker,
        "symbol": str(row.get("symbol") or "").upper(),
        "region": "us",
        "source_model_version": model_version,
        "source_architecture_id": architecture_id,
        "view": view,
        "raw_conviction": conviction,
        "raw_conviction_semantics": "uncalibrated_model_score_not_probability",
        "paper_expression_eligible": (
            view in {"POSITIVE", "NEGATIVE"}
            and conviction >= EXPRESSION_MIN_RAW_CONVICTION
        ),
        "price": price,
        "price_source": price_source,
        "price_asof": price_asof.isoformat(),
        "evidence_ids": sorted(set(evidence_ids)),
        "checklist_sha256": sha256_bytes(canonical_bytes(checklist)),
    }
    seal = sha256_bytes(canonical_bytes(normalized))
    expression = (
        "exclusion_screen" if view == "NEGATIVE"
        else "small_pick" if view == "POSITIVE"
        else "no_action"
    )
    return expression, {**normalized, "signal_sha256": seal}


def build_record(
    row: Mapping[str, Any], *, declaration_sha256: str,
    previous_record_sha256: str | None,
) -> dict[str, Any]:
    try:
        expression, signal = classify_row(row)
        status, reason = "ACCEPTED_CALIBRATION_SIGNAL", None
    except ValueError as exc:
        expression, signal = None, None
        status, reason = "REJECTED_SIGNAL", str(exc)
    return {
        "schema_version": "2.0",
        "artifact": "program4_lead_analyst_forward_record",
        "source_row_id": int(row["id"]),
        "source_run_ts": _aware(row["run_ts"], "run_ts").isoformat(),
        "status": status,
        "reason": reason,
        "expression": expression,
        "signal": signal,
        "declaration_sha256": declaration_sha256,
        "previous_record_sha256": previous_record_sha256,
        "authority": AUTHORITY,
    }


def exclusive_write(path: Path, body: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
