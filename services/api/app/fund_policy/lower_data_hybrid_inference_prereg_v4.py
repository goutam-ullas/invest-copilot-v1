"""Metadata-only validator for the narrowed lower-data v4 method."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-lower-data-hybrid-inference-prereg-v4-2026-08-08.json"
ARTIFACT_SHA256 = "a9d8b443ff4424ea0f8a76bc3e14f8e32f98d6876c211d5e1e27054ecf222553"


def load_and_validate(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("v4 exact bytes differ")
    payload = json.loads(raw.decode("ascii"))
    if (payload.get("schema_version"), payload.get("artifact")) != (
        "4.0", "stage4_lower_data_hybrid_inference_prereg_v4"
    ):
        raise ValueError("v4 identity differs")
    for binding in payload["bindings"].values():
        if hashlib.sha256((repo_root / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("v4 binding differs")
    gate = payload["static_turnover_gate"]
    if gate["ceiling"] != 0.25 or gate["above_ceiling"] != "do_not_trade_record_turnover_breach_and_mark_entire_static_candidate_path_ineligible":
        raise ValueError("static turnover failure rule differs")
    if gate["partial_rebalance_staged_transition_constraint_waiver_or_delayed_retry"] is not False:
        raise ValueError("static turnover relaxation opened")
    active = payload["active_scope"]
    if active["active_candidates_executed_by_v4"] != 0 or active["active_returns_signals_state_risk_matching_or_costs_computed"] is not False:
        raise ValueError("unreviewed active runtime opened")
    if payload["comparison_scope"]["winner_selection"] is not False or payload["comparison_scope"]["Pareto_execution"] is not False:
        raise ValueError("selection authority opened")
    if any(value is not False for key, value in payload["authority"].items() if key != "v4_method_preregistered"):
        raise ValueError("v4 runtime or capital authority opened")
    return {
        "valid": True,
        "runtime_candidate_count": 10,
        "static_turnover_breach_fails_candidate": True,
        "active_candidates_executed": 0,
        "runtime_authorized": False,
        "winner_selection_authorized": False,
        "trades_authorized": False,
    }
