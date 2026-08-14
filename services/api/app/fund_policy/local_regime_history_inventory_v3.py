"""Remediate v2 provenance and authority labels without opening value access."""

from __future__ import annotations

import hashlib
from typing import Any, Mapping, Sequence

from app.fund_policy.local_regime_history_inventory_v2 import (
    build_inventory as build_v2_inventory,
    canonical_bytes,
)


FISCAL_DENIED_REGISTRY_HASH = "ec37b3375ce2eddaa807d6e10faa31fc927667ee5f61c34570d69f4b94c5d289"
FISCAL_DENIED_SERIES = {
    "A091RC1Q027SBEA",
    "GDP",
    "GFDEBTN",
    "MTSDS133FMS",
    "MTSR133FMS",
}


def build_inventory(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    output = build_v2_inventory(rows)
    for series in output["series"]:
        registry_hashes = set(series["source_registry_hashes"])
        if FISCAL_DENIED_REGISTRY_HASH in registry_hashes:
            series["source_authority_disposition"] = "explicit_historical_pit_denial_by_registry_package"
        metadata_description = series.pop("descriptive_regime_context_eligible")
        series["metadata_descriptive_coverage_candidate"] = metadata_description
        series["economic_values_may_be_used_for_descriptive_context"] = False

    output["schema_version"] = "3.0"
    output["artifact"] = "stage4_local_regime_history_inventory_v3"
    output["status"] = "value_blind_metadata_coverage_only_authority_labels_remediated"
    output["summary"]["metadata_descriptive_coverage_candidate_count"] = output["summary"].pop(
        "descriptive_context_candidate_count"
    )
    output["source_authority_evidence"]["fiscal_denial"].update(
        {
            "source_registry_hash": FISCAL_DENIED_REGISTRY_HASH,
            "series": sorted(FISCAL_DENIED_SERIES),
            "assignment_rule": "any_series_row_bound_to_denied_registry_package",
        }
    )
    output["use_disposition"].pop("descriptive_regime_context")
    output["use_disposition"]["metadata_coverage_description"] = "permitted_by_series_flag"
    output["use_disposition"]["economic_value_descriptive_context"] = "blocked_not_authorized_by_metadata_inventory"
    output["residual_limitations"] = [
        "frequency_aware_ten_year_coverage_is_not_assessed_for_quarterly_series",
        "derived_real_yield_common_decision_timestamp_is_not_retained",
        "no_series_has_reviewed_historical_publication_authority",
    ]
    return output


def inventory_sha256(inventory: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(inventory)).hexdigest()
