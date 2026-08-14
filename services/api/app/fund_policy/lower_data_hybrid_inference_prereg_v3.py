"""Metadata-only validator for lower-data hybrid inference v3."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-lower-data-hybrid-inference-prereg-v3-2026-08-08.json"
ARTIFACT_SHA256 = "cf1690c54e434cc8cf3d78e69fcb2da84962ba000c5d0affefbc77307532dd68"


def load_and_validate(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("v3 exact bytes differ")
    payload = json.loads(raw.decode("ascii"))
    if (payload.get("schema_version"), payload.get("artifact")) != (
        "3.0", "stage4_lower_data_hybrid_inference_prereg_v3"
    ):
        raise ValueError("v3 identity differs")
    for binding in payload["bindings"].values():
        if hashlib.sha256((repo_root / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("v3 binding differs")
    optimizer = payload["optimizer_v3_successor"]
    if not optimizer["do_not_call_optimizer_v2_runtime"] or optimizer["annual_product_cost"] != 0:
        raise ValueError("v3 optimizer remediation differs")
    if optimizer["turnover_constraint"] != "actual_one_way_turnover_less_than_or_equal_to_0.25_before_objective_evaluation":
        raise ValueError("actual turnover gate differs")
    recurrence = payload["monthly_recurrence"]
    for key in ("gross_factor", "net_return", "wealth", "next_pretrade_holdings"):
        if not recurrence[key]:
            raise ValueError("v3 recurrence incomplete")
    if any(value is not False for key, value in payload["authority"].items() if key != "v3_method_preregistered"):
        raise ValueError("v3 authority opened")
    return {
        "valid": True,
        "actual_turnover_ceiling_frozen": True,
        "product_fee_double_count_removed": True,
        "monthly_recurrence_frozen": True,
        "runtime_authorized": False,
        "Pareto_owner_options_authorized": False,
        "trades_authorized": False,
    }
