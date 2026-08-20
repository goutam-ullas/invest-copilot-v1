"""Validation for V22 exact-overlap UCITS portfolio utility.

This receipt compares the frozen 60/25/10/5 UCITS expression with the SPYI
benchmark over the exact common private-history window only. It is a
research-triage result, not candidate admission or pilot authority.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-equity-architecture-exact-overlap-portfolio-utility-v2-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_equity_architecture_exact_overlap_portfolio_utility"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "exact_overlap_gross_utility_computed_no_candidate_admission"

AUTHORITY = {
    "exact_overlap_return_panel_construction": True,
    "gross_portfolio_utility_measurement": True,
    "benchmark_comparison": True,
    "research_triage_interpretation": True,
    "raw_ibkr_rows_publication": False,
    "long_horizon_claim": False,
    "forecast_skill_claim": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

POLICY = {
    "exact_overlap_only": True,
    "exus_bridge_not_used": True,
    "gross_of_cost_tax_and_withholding": True,
    "annual_calendar_rebalance": True,
    "raw_ibkr_rows_remain_private": True,
    "short_window_result_not_performance_proof": True,
    "candidate_admission_forbidden": True,
    "capital_authority_forbidden": True,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "generated_at",
    "owner_profile_id",
    "candidate_id",
    "registry_idea_id",
    "status",
    "authority",
    "policy",
    "input_references",
    "benchmark_binding",
    "methodology",
    "panel",
    "metrics",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
BENCHMARK_KEYS = {
    "instrument_id",
    "isin",
    "con_id",
    "symbol",
    "private_lineage_manifest",
    "adjusted_last_history",
}
HISTORY_KEYS = {"first_date", "last_date", "row_count", "private_csv_sha256"}
METHODOLOGY_KEYS = {
    "candidate_weights_percent",
    "rebalancing",
    "return_frequency",
    "cost_tax_withholding_treatment",
    "benchmark",
    "prohibited_interpretations",
}
PANEL_KEYS = {
    "first_common_date",
    "last_common_date",
    "common_level_observations",
    "common_return_intervals",
    "included_candidate_instrument_ids",
    "benchmark_instrument_id",
    "window_status",
}
METRIC_KEYS = {
    "candidate_cagr",
    "benchmark_cagr",
    "annualized_active_return",
    "annualized_tracking_error",
    "candidate_volatility",
    "benchmark_volatility",
    "candidate_max_drawdown",
    "benchmark_max_drawdown",
    "candidate_return_per_volatility",
    "benchmark_return_per_volatility",
    "worst_rolling_252d_candidate_return",
    "worst_rolling_252d_benchmark_return",
    "annual_rebalance_count",
    "average_one_way_turnover_at_rebalance",
}
INTERPRETATION_KEYS = {
    "result_label",
    "sample_sufficiency",
    "candidate_admission_granted",
    "learning_pilot_authorized",
    "long_horizon_claim_made",
    "capital_authority_present",
    "primary_caveats",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "private_history_hashes_verified_by_builder",
    "benchmark_hash_verified_by_builder",
    "all_series_common_dates_only",
    "exus_short_history_not_bridged",
    "gross_only_label_present",
    "no_raw_rows_publication",
    "no_candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "raw_ibkr_rows_publication",
    "long_horizon_claim",
    "forecast_skill_claim",
    "candidate_admission",
    "learning_pilot_authorization",
    "production_admission",
    "risk_point_selection",
    "allocation",
    "deployment",
    "orders",
    "trades",
}
REQUIRED_INPUT_REFERENCES = {
    "fitness_receipt_v1",
    "candidate_contract_history_binding_v1",
    "benchmark_private_lineage",
}

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _schema_issues(
    issues: list[str],
    *,
    label: str,
    actual: set[str],
    required: set[str],
) -> None:
    missing = sorted(required - actual)
    extra = sorted(actual - required)
    if missing:
        issues.append(f"{label}_missing_keys:{','.join(missing)}")
    if extra:
        issues.append(f"{label}_unexpected_keys:{','.join(extra)}")


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _validate_reference(issues: list[str], name: str, value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append(f"input_reference_{name}_object_required")
        return
    _schema_issues(
        issues,
        label=f"input_reference_{name}",
        actual=set(value),
        required=REFERENCE_KEYS,
    )
    if not _safe_relative_path(value.get("path")):
        issues.append(f"input_reference_{name}_path_invalid")
    if not isinstance(value.get("sha256"), str) or not SHA256_RE.fullmatch(value.get("sha256")):
        issues.append(f"input_reference_{name}_sha256_invalid")
    if not _is_nonempty_text(value.get("role")):
        issues.append(f"input_reference_{name}_role_required")


def _validate_authority(issues: list[str], payload: Mapping[str, Any]) -> None:
    if payload.get("authority") != AUTHORITY:
        issues.append("authority_widened_or_changed")
    authority = payload.get("authority") or {}
    if any(authority.get(key) is not False for key in CAPITAL_AUTHORITY_KEYS):
        issues.append("capital_or_external_authority_present")


def _validate_benchmark(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("benchmark_binding_object_required")
        return
    _schema_issues(
        issues,
        label="benchmark_binding",
        actual=set(value),
        required=BENCHMARK_KEYS,
    )
    if value.get("instrument_id") != "global-equity-spdr-acwi-imi-acc":
        issues.append("benchmark_instrument_id_invalid")
    manifest = value.get("private_lineage_manifest")
    if not isinstance(manifest, Mapping) or not _safe_relative_path(manifest.get("reference")):
        issues.append("benchmark_manifest_reference_invalid")
    elif not isinstance(manifest.get("sha256"), str) or not SHA256_RE.fullmatch(manifest.get("sha256")):
        issues.append("benchmark_manifest_sha256_invalid")
    history = value.get("adjusted_last_history")
    if not isinstance(history, Mapping):
        issues.append("benchmark_history_object_required")
    else:
        _schema_issues(
            issues,
            label="benchmark_history",
            actual=set(history),
            required=HISTORY_KEYS,
        )
        if not isinstance(history.get("private_csv_sha256"), str) or not SHA256_RE.fullmatch(history.get("private_csv_sha256")):
            issues.append("benchmark_private_csv_sha256_invalid")


def _validate_methodology(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("methodology_object_required")
        return
    _schema_issues(issues, label="methodology", actual=set(value), required=METHODOLOGY_KEYS)
    weights = value.get("candidate_weights_percent")
    if not isinstance(weights, Mapping) or round(sum(float(v) for v in weights.values()), 10) != 100.0:
        issues.append("candidate_weights_must_sum_to_100")
    if value.get("rebalancing") != "annual_calendar_year_first_common_return_interval":
        issues.append("rebalancing_method_invalid")
    if value.get("cost_tax_withholding_treatment") != "gross_of_cost_tax_and_withholding":
        issues.append("gross_label_missing")
    if not isinstance(value.get("prohibited_interpretations"), list) or not value.get("prohibited_interpretations"):
        issues.append("prohibited_interpretations_required")


def _validate_panel(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("panel_object_required")
        return
    _schema_issues(issues, label="panel", actual=set(value), required=PANEL_KEYS)
    if value.get("window_status") != "SHORT_EXACT_OVERLAP_ONLY_NOT_LONG_HORIZON":
        issues.append("panel_window_status_invalid")
    if not isinstance(value.get("common_return_intervals"), int) or value.get("common_return_intervals") < 252:
        issues.append("common_return_intervals_insufficient_or_invalid")
    if value.get("benchmark_instrument_id") != "global-equity-spdr-acwi-imi-acc":
        issues.append("panel_benchmark_instrument_invalid")


def _validate_metrics(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("metrics_object_required")
        return
    _schema_issues(issues, label="metrics", actual=set(value), required=METRIC_KEYS)
    for key in METRIC_KEYS:
        if key == "annual_rebalance_count":
            if not isinstance(value.get(key), int) or isinstance(value.get(key), bool):
                issues.append(f"metric_{key}_integer_required")
        elif not isinstance(value.get(key), (int, float)) or isinstance(value.get(key), bool):
            issues.append(f"metric_{key}_numeric_required")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(
        issues,
        label="interpretation",
        actual=set(value),
        required=INTERPRETATION_KEYS,
    )
    if value.get("result_label") != "SHORT_WINDOW_RESEARCH_TRIAGE_ONLY":
        issues.append("interpretation_result_label_invalid")
    for key in (
        "candidate_admission_granted",
        "learning_pilot_authorized",
        "long_horizon_claim_made",
        "capital_authority_present",
    ):
        if value.get(key) is not False:
            issues.append(f"interpretation_{key}_must_be_false")
    if not isinstance(value.get("primary_caveats"), list) or len(value.get("primary_caveats")) < 3:
        issues.append("interpretation_primary_caveats_insufficient")


def _validate_quality_controls(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(
        issues,
        label="quality_controls",
        actual=set(value),
        required=QUALITY_CONTROL_KEYS,
    )
    for key in QUALITY_CONTROL_KEYS:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_must_be_true")


def validate_overlap_utility(payload: Mapping[str, Any]) -> tuple[str, ...]:
    issues: list[str] = []
    _schema_issues(issues, label="top_level", actual=set(payload), required=TOP_LEVEL_KEYS)
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("schema_version_mismatch")
    if payload.get("artifact") != ARTIFACT:
        issues.append("artifact_mismatch")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_mismatch")
    if payload.get("status") != STATUS:
        issues.append("status_mismatch")
    if payload.get("policy") != POLICY:
        issues.append("policy_changed")
    _validate_authority(issues, payload)
    refs = payload.get("input_references")
    if not isinstance(refs, Mapping):
        issues.append("input_references_object_required")
    else:
        if set(refs) != REQUIRED_INPUT_REFERENCES:
            issues.append("input_references_set_mismatch")
        for name, value in refs.items():
            _validate_reference(issues, str(name), value)
    _validate_benchmark(issues, payload.get("benchmark_binding"))
    _validate_methodology(issues, payload.get("methodology"))
    _validate_panel(issues, payload.get("panel"))
    _validate_metrics(issues, payload.get("metrics"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality_controls(issues, payload.get("quality_controls"))
    if not isinstance(payload.get("next_actions"), list) or not payload.get("next_actions"):
        issues.append("next_actions_required")
    return tuple(sorted(set(issues)))


def load_overlap_utility(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("V22 overlap utility receipt must be a JSON object")
    return payload


def summarize_overlap_utility(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_overlap_utility(path)
    issues = validate_overlap_utility(payload)
    if issues:
        raise ValueError("; ".join(issues))
    metrics = payload["metrics"]
    panel = payload["panel"]
    interpretation = payload["interpretation"]
    return {
        "status": payload["status"],
        "first_common_date": panel["first_common_date"],
        "last_common_date": panel["last_common_date"],
        "common_return_intervals": panel["common_return_intervals"],
        "candidate_cagr": metrics["candidate_cagr"],
        "benchmark_cagr": metrics["benchmark_cagr"],
        "annualized_active_return": metrics["annualized_active_return"],
        "candidate_admission_granted": interpretation["candidate_admission_granted"],
        "capital_authority_present": interpretation["capital_authority_present"],
    }
