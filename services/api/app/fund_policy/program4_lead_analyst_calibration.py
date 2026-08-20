"""All-output Lead Analyst calibration lane, including neutral/no-action views."""

from __future__ import annotations

from typing import Any, Mapping

from app.fund_policy.program4_lead_analyst_forward_v2 import (
    AUTHORITY, build_record, canonical_bytes, classify_row, sha256_bytes,
)


def classify_calibration_row(row: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    view = str(row.get("view") or "").upper()
    if view != "NEUTRAL":
        return classify_row(row)
    _, signal = classify_row({**dict(row), "view": "POSITIVE"})
    signal = {key: value for key, value in signal.items() if key != "signal_sha256"}
    signal.update({"view": "NEUTRAL", "paper_expression_eligible": False})
    signal["signal_sha256"] = sha256_bytes(canonical_bytes(signal))
    return "no_action", signal


def build_calibration_record(
    row: Mapping[str, Any], *, contract_sha256: str,
    previous_record_sha256: str | None,
) -> dict[str, Any]:
    view = str(row.get("view") or "").upper()
    if view != "NEUTRAL":
        base = build_record(
            row, declaration_sha256=contract_sha256,
            previous_record_sha256=previous_record_sha256,
        )
        return {**base, "artifact": "program4_lead_analyst_calibration_record"}
    try:
        expression, signal = classify_calibration_row(row)
        status, reason = "ACCEPTED_CALIBRATION_OBSERVATION", None
    except ValueError as exc:
        expression, signal = None, None
        status, reason = "REJECTED_OBSERVATION", str(exc)
    return {
        "schema_version": "1.0",
        "artifact": "program4_lead_analyst_calibration_record",
        "source_row_id": int(row["id"]),
        "source_run_ts": str(row["run_ts"]),
        "status": status,
        "reason": reason,
        "expression": expression,
        "signal": signal,
        "contract_sha256": contract_sha256,
        "previous_record_sha256": previous_record_sha256,
        "authority": AUTHORITY,
    }


__all__ = ("build_calibration_record", "classify_calibration_row")
