"""Build a private canonical-publication package from verified candidates."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from datetime import date
from pathlib import Path
from typing import Any, Mapping


def build_publication_rows(
    candidate_path: Path,
    lineage_path: Path,
    *,
    measurement_profile_id: str,
    series_id: str,
    source_provider: str,
    instrument_id: str,
    sleeve: str,
    policy_currency: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    lineage = json.loads(lineage_path.read_text(encoding="utf-8"))
    if hashlib.sha256(candidate_path.read_bytes()).hexdigest() != lineage.get("normalized_sha256"):
        raise ValueError("candidate hash does not match private lineage")
    controls = lineage.get("controls") or {}
    if controls.get("candidate_admitted") or controls.get("capital_deployment_authorized"):
        raise ValueError("research package cannot claim admission or deployment authority")
    expected_identity = {
        "instrument_id": instrument_id,
        "sleeve": sleeve,
        "policy_currency": policy_currency,
    }
    if {key: lineage.get(key) for key in expected_identity} != expected_identity:
        raise ValueError("candidate identity does not match publication mapping")
    with candidate_path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != ["date", "value"]:
            raise ValueError("candidate CSV schema must be exactly date,value")
        source_rows = list(reader)
    if len(source_rows) != lineage.get("row_count"):
        raise ValueError("candidate row count does not match lineage")
    dates = []
    for row in source_rows:
        raw_date = str(row.get("date") or "")
        parsed_date = date.fromisoformat(raw_date)
        if parsed_date.isoformat() != raw_date:
            raise ValueError("candidate dates must be canonical ISO calendar dates")
        dates.append(raw_date)
    if (
        dates != sorted(dates)
        or len(dates) != len(set(dates))
        or dates[0] != lineage.get("first_date")
        or dates[-1] != lineage.get("last_date")
    ):
        raise ValueError("candidate dates do not match lineage")
    available_at = lineage["generated_at"]
    source_vintage = "candidate:" + hashlib.sha256(lineage_path.read_bytes()).hexdigest()
    rows = []
    for row in source_rows:
        value = float(row["value"])
        if not math.isfinite(value) or value <= 0:
            raise ValueError("candidate values must be finite and positive")
        payload = {
            "measurement_profile_id": measurement_profile_id,
            "series_id": series_id,
            "observation_date": row["date"],
            "value": value,
            "value_type": "research_total_return_index_candidate",
            "currency": lineage["policy_currency"],
            "source_provider": source_provider,
            "source_vintage": source_vintage,
            "available_at": available_at,
            "methodology_version": lineage["methodology_version"],
        }
        payload["content_hash"] = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        rows.append(payload)
    return rows, lineage


def publication_summary(
    *, owner_profile_id: str, measurement_profile_id: str,
    series: list[Mapping[str, Any]], row_count: int,
) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": "stage2_canonical_publication_preflight",
        "owner_profile_id": owner_profile_id,
        "measurement_profile_id": measurement_profile_id,
        "series": list(series),
        "series_count": len(series),
        "private_row_count": row_count,
        "status": "package_built_admission_and_apply_blocked",
        "remaining_blockers": [
            "candidate_admission_decisions_not_accepted",
            "live_execution_cost_evidence_incomplete",
            "dutch_tax_specialist_confirmation_pending",
            "independent_review_of_publication_package_required",
            "explicit_live_database_apply_authorization_required",
        ],
        "deferred_or_excluded_scope": {
            "managed_futures": "owner_accepted_paper_only_zero_deployable_weight",
            "final_policy_benchmark": "selected_with_strategic_policy_not_required_for_research_series_publication",
        },
        "controls": {
            "public_artifact_contains_observations": False,
            "database_mutation_performed": False,
            "candidate_selection_authorized": False,
            "capital_deployment_authorized": False,
        },
    }
