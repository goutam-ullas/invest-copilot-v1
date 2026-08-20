"""V22 Layer 1 global data-bed validation.

The data bed is the quantitative foundation for mechanism priors. This module
validates source roles, data-family coverage and authority boundaries before the
manifest feeds candidate origination.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_MANIFEST_PATH = (
    REPO_ROOT
    / "docs/fund/mechanism-atlas/"
    / "v22-layer1-global-data-bed-manifest-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_global_data_bed_manifest"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
MANIFEST_STATUS = "layer_1_data_bed_seed_manifest_installed"

DATA_BED_AUTHORITY = {
    "source_census": True,
    "research_data_design": True,
    "mechanism_test_design": True,
    "mechanism_scorecard_design": True,
    "candidate_origination_input": True,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

DATA_BED_POLICY = {
    "narrative_only_mechanisms_remain_seed_priors": True,
    "current_vintage_data_cannot_prove_forecast_skill": True,
    "point_in_time_data_required_for_real_time_decision_rules": True,
    "missing_series_must_be_unresolved_not_zero": True,
    "proxy_substitution_requires_explicit_preregistration": True,
    "source_roles_are_binding": True,
    "mechanism_scores_cannot_grant_capital_authority": True,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "status",
    "authority",
    "policy",
    "design_reference",
    "scorecard_template",
    "source_catalog",
    "data_families",
    "regime_labels",
    "mechanism_test_packs",
    "acquisition_phases",
}

SOURCE_KEYS = {
    "source_id",
    "tier",
    "provider",
    "status",
    "primary_grain",
    "coverage_note",
    "data_families",
    "admitted_role",
    "prohibited_use",
    "local_reference",
    "external_reference",
    "requires_acquisition",
}

DATA_FAMILY_KEYS = {
    "family_id",
    "description",
    "minimum_grain",
    "mechanisms",
}

TEST_PACK_KEYS = {
    "mechanism_id",
    "test_goal",
    "required_data_families",
    "minimum_evidence_scope",
}

ACQUISITION_PHASE_KEYS = {"phase_id", "goal", "status"}

SOURCE_TIERS = {
    "tier_0_local_admitted",
    "tier_1_open_global",
    "tier_2_specialist_paid",
}

SOURCE_STATUSES = {
    "acquired_and_role_admitted",
    "target_source_census",
    "partly_supported_locally_target_expansion",
    "decision_deferred",
}

ACQUISITION_STATUSES = {"installed", "next", "planned", "blocked", "complete"}

MINIMUM_SOURCES = {
    "jst_macrohistory_r6",
    "world_bank_wdi",
    "imf_weo_sdmx",
    "imf_ifs_sdmx_and_datamapper_rates",
    "bis_data_portal",
}

MINIMUM_DATA_FAMILIES = {
    "asset_returns",
    "macro_growth",
    "demographics_productivity",
    "inflation",
    "rates",
    "credit_and_leverage",
    "fiscal",
    "external_balance",
    "real_assets",
    "valuation",
    "liquidity_and_structure",
}

MINIMUM_TEST_PACKS = {
    "mech-global-equity-risk-premium",
    "mech-duration-real-rate",
    "mech-inflation-real-assets",
    "mech-quality-value-profitability",
    "mech-trend-following-managed-futures",
    "mech-liquidity-forced-selling-crowding",
}

CAPITAL_AUTHORITY_KEYS = {
    "candidate_admission",
    "learning_pilot_authorization",
    "production_admission",
    "risk_point_selection",
    "allocation",
    "deployment",
    "orders",
    "trades",
}

ID_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")
MECHANISM_ID_RE = re.compile(r"^mech-[a-z0-9]+(?:-[a-z0-9]+)*$")


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_nonempty_text_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(
        _is_nonempty_text(item) for item in value
    )


def _validate_relative_reference(value: Any, *, allow_empty: bool = False) -> bool:
    if allow_empty and value == "":
        return True
    if not isinstance(value, str):
        return False
    if not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _validate_url(value: Any, *, allow_empty: bool = False) -> bool:
    if allow_empty and value == "":
        return True
    return isinstance(value, str) and value.startswith(("https://", "http://"))


def _append_schema_issues(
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


def validate_layer1_data_bed_manifest(
    payload: Mapping[str, Any],
) -> tuple[str, ...]:
    """Return structural and authority issues for the Layer 1 data-bed manifest."""
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("manifest_object_required",)

    _append_schema_issues(
        issues, label="manifest", actual=set(payload), required=TOP_LEVEL_KEYS
    )
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("unsupported_schema_version")
    if payload.get("artifact") != ARTIFACT:
        issues.append("artifact_identity_differs")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_differs")
    if payload.get("status") != MANIFEST_STATUS:
        issues.append("manifest_status_must_remain_layer_1_data_bed_seed")
    if payload.get("authority") != DATA_BED_AUTHORITY:
        issues.append("data_bed_authority_widened_or_changed")
    if payload.get("policy") != DATA_BED_POLICY:
        issues.append("data_bed_policy_widened_or_changed")

    for ref_field in ("design_reference", "scorecard_template"):
        ref = payload.get(ref_field)
        if not _validate_relative_reference(ref):
            issues.append(f"{ref_field}_must_be_safe_relative_path")
        elif not (REPO_ROOT / str(ref)).exists():
            issues.append(f"{ref_field}_missing")

    source_catalog = payload.get("source_catalog")
    source_ids: set[str] = set()
    source_families: set[str] = set()
    if not isinstance(source_catalog, list) or not source_catalog:
        issues.append("source_catalog_nonempty_list_required")
    else:
        for index, source in enumerate(source_catalog):
            prefix = f"source_{index}"
            if not isinstance(source, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(source), required=SOURCE_KEYS
            )
            source_id = source.get("source_id")
            if not ID_RE.fullmatch(str(source_id or "")):
                issues.append(f"{prefix}_invalid_source_id")
            elif source_id in source_ids:
                issues.append(f"duplicate_source_id:{source_id}")
            else:
                source_ids.add(str(source_id))

            if source.get("tier") not in SOURCE_TIERS:
                issues.append(f"{prefix}_invalid_tier")
            if source.get("status") not in SOURCE_STATUSES:
                issues.append(f"{prefix}_invalid_status")
            for field in (
                "provider",
                "primary_grain",
                "coverage_note",
                "admitted_role",
                "prohibited_use",
            ):
                if not _is_nonempty_text(source.get(field)):
                    issues.append(f"{prefix}_{field}_required")
            if not isinstance(source.get("requires_acquisition"), bool):
                issues.append(f"{prefix}_requires_acquisition_must_be_bool")
            if not _validate_relative_reference(
                source.get("local_reference"), allow_empty=True
            ):
                issues.append(f"{prefix}_local_reference_must_be_safe_relative_path")
            if not _validate_url(source.get("external_reference"), allow_empty=True):
                issues.append(f"{prefix}_external_reference_must_be_url_or_empty")
            families = source.get("data_families")
            if not _is_nonempty_text_list(families):
                issues.append(f"{prefix}_data_families_nonempty_list_required")
            else:
                source_families.update(str(item) for item in families)

    data_families = payload.get("data_families")
    family_ids: set[str] = set()
    if not isinstance(data_families, list) or not data_families:
        issues.append("data_families_nonempty_list_required")
    else:
        for index, family in enumerate(data_families):
            prefix = f"family_{index}"
            if not isinstance(family, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(family), required=DATA_FAMILY_KEYS
            )
            family_id = family.get("family_id")
            if not ID_RE.fullmatch(str(family_id or "")):
                issues.append(f"{prefix}_invalid_family_id")
            elif family_id in family_ids:
                issues.append(f"duplicate_family_id:{family_id}")
            else:
                family_ids.add(str(family_id))
            for field in ("description", "minimum_grain"):
                if not _is_nonempty_text(family.get(field)):
                    issues.append(f"{prefix}_{field}_required")
            mechanisms = family.get("mechanisms")
            if not _is_nonempty_text_list(mechanisms):
                issues.append(f"{prefix}_mechanisms_nonempty_list_required")
            elif any(not MECHANISM_ID_RE.fullmatch(item) for item in mechanisms):
                issues.append(f"{prefix}_mechanisms_invalid_id")

    missing_sources = sorted(MINIMUM_SOURCES - source_ids)
    if missing_sources:
        issues.append(f"minimum_sources_missing:{','.join(missing_sources)}")
    missing_families = sorted(MINIMUM_DATA_FAMILIES - family_ids)
    if missing_families:
        issues.append(f"minimum_data_families_missing:{','.join(missing_families)}")
    unknown_source_families = sorted(source_families - family_ids)
    if unknown_source_families:
        issues.append(f"source_catalog_unknown_data_families:{','.join(unknown_source_families)}")

    regime_labels = payload.get("regime_labels")
    if not _is_nonempty_text_list(regime_labels):
        issues.append("regime_labels_nonempty_list_required")

    mechanism_test_packs = payload.get("mechanism_test_packs")
    test_pack_ids: set[str] = set()
    if not isinstance(mechanism_test_packs, list) or not mechanism_test_packs:
        issues.append("mechanism_test_packs_nonempty_list_required")
    else:
        for index, pack in enumerate(mechanism_test_packs):
            prefix = f"test_pack_{index}"
            if not isinstance(pack, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues, label=prefix, actual=set(pack), required=TEST_PACK_KEYS
            )
            mechanism_id = pack.get("mechanism_id")
            if not MECHANISM_ID_RE.fullmatch(str(mechanism_id or "")):
                issues.append(f"{prefix}_invalid_mechanism_id")
            else:
                test_pack_ids.add(str(mechanism_id))
            for field in ("test_goal", "minimum_evidence_scope"):
                if not _is_nonempty_text(pack.get(field)):
                    issues.append(f"{prefix}_{field}_required")
            required_families = pack.get("required_data_families")
            if not _is_nonempty_text_list(required_families):
                issues.append(f"{prefix}_required_data_families_nonempty_list_required")
            else:
                unknown = sorted(set(required_families) - family_ids)
                if unknown:
                    issues.append(
                        f"{prefix}_unknown_required_data_families:{','.join(unknown)}"
                    )
    missing_test_packs = sorted(MINIMUM_TEST_PACKS - test_pack_ids)
    if missing_test_packs:
        issues.append(f"minimum_test_packs_missing:{','.join(missing_test_packs)}")

    phases = payload.get("acquisition_phases")
    if not isinstance(phases, list) or not phases:
        issues.append("acquisition_phases_nonempty_list_required")
    else:
        phase_ids: set[str] = set()
        for index, phase in enumerate(phases):
            prefix = f"phase_{index}"
            if not isinstance(phase, Mapping):
                issues.append(f"{prefix}_object_required")
                continue
            _append_schema_issues(
                issues,
                label=prefix,
                actual=set(phase),
                required=ACQUISITION_PHASE_KEYS,
            )
            phase_id = phase.get("phase_id")
            if not _is_nonempty_text(phase_id):
                issues.append(f"{prefix}_phase_id_required")
            elif phase_id in phase_ids:
                issues.append(f"duplicate_phase_id:{phase_id}")
            else:
                phase_ids.add(str(phase_id))
            if not _is_nonempty_text(phase.get("goal")):
                issues.append(f"{prefix}_goal_required")
            if phase.get("status") not in ACQUISITION_STATUSES:
                issues.append(f"{prefix}_invalid_status")

    return tuple(issues)


def manifest_from_payload(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """Validate and return a data-bed manifest payload, raising on any issue."""
    issues = validate_layer1_data_bed_manifest(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def load_layer1_data_bed_manifest(
    path: Path = DEFAULT_MANIFEST_PATH,
) -> Mapping[str, Any]:
    raw = path.read_text(encoding="utf-8")
    payload = json.loads(raw)
    return manifest_from_payload(payload)


def summarize_layer1_data_bed(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """Summarize data-bed readiness without granting authority."""
    issues = validate_layer1_data_bed_manifest(payload)
    sources = payload.get("source_catalog") if isinstance(payload, Mapping) else []
    if not isinstance(sources, list):
        sources = []
    families = payload.get("data_families") if isinstance(payload, Mapping) else []
    if not isinstance(families, list):
        families = []
    phases = payload.get("acquisition_phases") if isinstance(payload, Mapping) else []
    if not isinstance(phases, list):
        phases = []

    source_status_counts = Counter(
        source.get("status")
        for source in sources
        if isinstance(source, Mapping) and source.get("status") in SOURCE_STATUSES
    )
    source_tier_counts = Counter(
        source.get("tier")
        for source in sources
        if isinstance(source, Mapping) and source.get("tier") in SOURCE_TIERS
    )
    phase_status_counts = Counter(
        phase.get("status")
        for phase in phases
        if isinstance(phase, Mapping) and phase.get("status") in ACQUISITION_STATUSES
    )
    any_capital_authority = any(
        bool(payload.get("authority", {}).get(key)) for key in CAPITAL_AUTHORITY_KEYS
    )
    return {
        "valid": not issues,
        "issues": list(issues),
        "source_count": len(sources),
        "data_family_count": len(families),
        "regime_label_count": len(payload.get("regime_labels", []) or []),
        "mechanism_test_pack_count": len(
            payload.get("mechanism_test_packs", []) or []
        ),
        "source_status_counts": dict(sorted(source_status_counts.items())),
        "source_tier_counts": dict(sorted(source_tier_counts.items())),
        "phase_status_counts": dict(sorted(phase_status_counts.items())),
        "capital_authority_present": any_capital_authority,
    }


__all__ = [
    "ARTIFACT",
    "DATA_BED_AUTHORITY",
    "DATA_BED_POLICY",
    "DEFAULT_MANIFEST_PATH",
    "MANIFEST_STATUS",
    "MINIMUM_DATA_FAMILIES",
    "MINIMUM_SOURCES",
    "MINIMUM_TEST_PACKS",
    "OWNER_PROFILE_ID",
    "load_layer1_data_bed_manifest",
    "manifest_from_payload",
    "summarize_layer1_data_bed",
    "validate_layer1_data_bed_manifest",
]
