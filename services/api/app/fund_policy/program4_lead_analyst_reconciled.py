"""Forward ledger contract for server-reconciled Lead Analyst observations."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from app.fund_policy.program4_lead_analyst_forward_v2 import (
    AUTHORITY, EXPRESSION_MIN_RAW_CONVICTION, MAX_PRICE_AGE,
    _aware, classify_row,
)


ACTIVATION = datetime(2026, 8, 19, 14, 40, 10, tzinfo=timezone.utc)
MODEL_VERSION = "lead_analyst:reconciled-v1"
ARCHITECTURE_ID = "direct_lead_analyst_server_reconciled:v1"
ALLOWED_VIEWS = frozenset({"POSITIVE", "NEGATIVE", "NEUTRAL"})


def declaration(prereg_sha256: str) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": "program4_lead_analyst_reconciled_declaration",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "activation": ACTIVATION.isoformat(),
        "source_model_version": MODEL_VERSION,
        "source_architecture_id": ARCHITECTURE_ID,
        "view_rule": "server_derived_probability_weighted_expected_price_fixed_10pct_band",
        "capture_rule": "all_otherwise_valid_positive_negative_and_neutral_rows",
        "raw_conviction_semantics": "uncalibrated_model_score_not_probability",
        "paper_expression_minimum_raw_conviction": EXPRESSION_MIN_RAW_CONVICTION,
        "maximum_price_age_hours": MAX_PRICE_AGE.total_seconds() / 3600,
        "expressions": {
            "NEGATIVE": "future_exclusion_screen_input_only",
            "POSITIVE": "future_small_pick_input_only",
            "NEUTRAL": "calibration_no_action",
        },
        "preregistration_sha256": prereg_sha256,
        "authority": dict(AUTHORITY),
    }


def classify_reconciled_row(row: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    return classify_row(
        row, activation=ACTIVATION, model_version=MODEL_VERSION,
        architecture_id=ARCHITECTURE_ID, allowed_views=ALLOWED_VIEWS,
    )


def build_record(
    row: Mapping[str, Any], *, declaration_sha256: str,
    previous_record_sha256: str | None,
) -> dict[str, Any]:
    try:
        expression, signal = classify_reconciled_row(row)
        status, reason = "ACCEPTED_CALIBRATION_OBSERVATION", None
    except ValueError as exc:
        expression, signal = None, None
        status, reason = "REJECTED_OBSERVATION", str(exc)
    return {
        "schema_version": "1.0",
        "artifact": "program4_lead_analyst_reconciled_record",
        "source_row_id": int(row["id"]),
        "source_run_ts": _aware(row["run_ts"], "run_ts").isoformat(),
        "status": status,
        "reason": reason,
        "expression": expression,
        "signal": signal,
        "declaration_sha256": declaration_sha256,
        "previous_record_sha256": previous_record_sha256,
        "authority": dict(AUTHORITY),
    }


__all__ = (
    "ACTIVATION", "ALLOWED_VIEWS", "ARCHITECTURE_ID", "MODEL_VERSION",
    "build_record", "classify_reconciled_row", "declaration",
)
