"""Deterministic validation for the forward-compatible frontier-track catalog."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy.v22_idea_registry import ALL_STATES


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/frontier-track-catalog-v1-2026-08-22.json"
RISK_POINTS = ("R04", "R06", "R08", "R09", "R10", "R11", "R12", "R14", "R16")
LAYERS = {
    "BASE_SPINE", "CORE_CONSTRUCTION", "RETURN_SATELLITE", "STRATEGIC_DIVERSIFIER",
    "HEDGE", "TACTICAL_OVERLAY", "IMPLEMENTATION_TRANSFORM",
}
AUTHORITY = {
    "research_organization": True, "risk_point_selection": False, "allocation": False,
    "deployment": False, "orders": False, "trades": False,
}
TRACK_KEYS = {
    "track_id", "name", "portfolio_layer", "strategy_class", "asset_classes",
    "mechanism", "directionality", "cadence", "risk_point_scope", "dose_ladder",
    "baseline_family_id", "v22_idea_id", "evidence_state", "current_result",
    "next_gate", "blocked_by", "capital_authority",
}
CAPABILITY_KEYS = {
    "capability_id", "name", "evidence_state", "outputs_to", "portfolio_weight_permitted",
}


def validate_catalog(payload: Mapping[str, Any]) -> tuple[str, ...]:
    issues: list[str] = []
    if payload.get("schema_version") != "1.0":
        issues.append("invalid_schema_version")
    if payload.get("artifact") != "frontier_track_catalog_v1":
        issues.append("invalid_artifact")
    if payload.get("authority") != AUTHORITY:
        issues.append("authority_mismatch")
    axis = payload.get("risk_axis", {})
    if tuple(axis.get("canonical_points", [])) != RISK_POINTS:
        issues.append("risk_axis_mismatch")

    families = payload.get("base_families", [])
    family_ids = {item.get("family_id") for item in families if isinstance(item, Mapping)}
    if "F0_STATIC" not in family_ids or None in family_ids:
        issues.append("invalid_base_families")

    tracks = payload.get("tracks", [])
    track_ids: set[str] = set()
    for index, track in enumerate(tracks):
        prefix = f"track_{index}"
        if not isinstance(track, Mapping) or set(track) != TRACK_KEYS:
            issues.append(f"{prefix}_schema")
            continue
        track_id = track["track_id"]
        if not isinstance(track_id, str) or not track_id.startswith("T-") or track_id in track_ids:
            issues.append(f"{prefix}_id")
        track_ids.add(track_id)
        if track["portfolio_layer"] not in LAYERS:
            issues.append(f"{prefix}_layer")
        if track["evidence_state"] not in ALL_STATES:
            issues.append(f"{prefix}_evidence_state")
        if track["baseline_family_id"] not in family_ids:
            issues.append(f"{prefix}_baseline")
        scope = track["risk_point_scope"]
        if not scope or any(point not in RISK_POINTS for point in scope):
            issues.append(f"{prefix}_risk_scope")
        if not isinstance(track["asset_classes"], list) or not track["asset_classes"]:
            issues.append(f"{prefix}_asset_classes")
        if not isinstance(track["dose_ladder"], list) or not track["dose_ladder"]:
            issues.append(f"{prefix}_dose_ladder")
        if track["capital_authority"] is not False:
            issues.append(f"{prefix}_capital_authority")

    capabilities = payload.get("capability_tracks", [])
    capability_ids: set[str] = set()
    for index, capability in enumerate(capabilities):
        prefix = f"capability_{index}"
        if not isinstance(capability, Mapping) or set(capability) != CAPABILITY_KEYS:
            issues.append(f"{prefix}_schema")
            continue
        capability_id = capability["capability_id"]
        if not isinstance(capability_id, str) or not capability_id.startswith("C-") or capability_id in capability_ids:
            issues.append(f"{prefix}_id")
        capability_ids.add(capability_id)
        if capability["evidence_state"] not in ALL_STATES:
            issues.append(f"{prefix}_evidence_state")
        if capability["portfolio_weight_permitted"] is not False:
            issues.append(f"{prefix}_portfolio_weight")
        for target in capability["outputs_to"]:
            if target != "ALL_INVESTMENT_TRACKS" and target not in track_ids:
                issues.append(f"{prefix}_unknown_output")

    return tuple(issues)


def load_catalog(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="ascii"))
    issues = validate_catalog(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def summarize_catalog(payload: Mapping[str, Any]) -> dict[str, Any]:
    issues = validate_catalog(payload)
    tracks = payload.get("tracks", [])
    return {
        "valid": not issues,
        "issues": list(issues),
        "track_count": len(tracks),
        "capability_count": len(payload.get("capability_tracks", [])),
        "active_or_held_tracks": sum(
            track.get("evidence_state") not in {"RETIRED", "QUARANTINED"}
            for track in tracks if isinstance(track, Mapping)
        ),
        "capital_authority_present": any(
            track.get("capital_authority") is not False
            for track in tracks if isinstance(track, Mapping)
        ),
    }
