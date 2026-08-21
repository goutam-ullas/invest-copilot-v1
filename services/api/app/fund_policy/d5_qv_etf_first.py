"""Pure ETF-first QV implementation assessment from already admitted evidence."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping


AUTHORITY = {
    "research_only": True,
    "candidate_admission": False,
    "dose_selection": False,
    "allocation": False,
    "automatic_portfolio_use": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

SOURCES = {
    "inventory": "docs/fund/d5-factor-satellite-dose-f0-inventory-v1-2026-08-16.json",
    "holdings": "docs/fund/d5-factor-satellite-f1-holdings-receipt-v4-2026-08-16.json",
    "us_qv": "docs/fund/d5-factor-satellite-f2a-us-pit-result-v4-2026-08-16.json",
    "f3_mark": (
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund/"
        "d5-factor-satellite-f3-ledger-v3/marks/2026-08-18.json"
    ),
}


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("ascii") + b"\n"


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _load_json(root: Path, reference: str) -> tuple[dict[str, Any], str]:
    path = (root / reference).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError(f"required source is unavailable: {reference}")
    raw = path.read_bytes()
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError(f"required source is not an object: {reference}")
    return payload, sha256_bytes(raw)


def _positive_finite(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be numeric")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{label} must be finite and positive")
    return number


def _spread(mark: Mapping[str, Any]) -> dict[str, float]:
    bid = _positive_finite(mark.get("bid"), "bid")
    ask = _positive_finite(mark.get("ask"), "ask")
    mid = _positive_finite(mark.get("mid"), "mid")
    if ask < bid or not math.isclose(mid, (bid + ask) / 2, abs_tol=1e-12):
        raise ValueError("quote ordering or midpoint differs")
    return {
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "full_spread_bps": (ask - bid) / mid * 10_000,
        "half_spread_bps": (ask - bid) / (2 * mid) * 10_000,
    }


def build_assessment(root: Path) -> dict[str, Any]:
    loaded = {name: _load_json(root, reference) for name, reference in SOURCES.items()}
    inventory, holdings, us_qv, f3 = (loaded[name][0] for name in SOURCES)
    source_bindings = {
        name: {"reference": SOURCES[name], "sha256": loaded[name][1]}
        for name in SOURCES
    }

    if inventory.get("artifact") != "d5_factor_satellite_dose_outcome_blind_inventory":
        raise ValueError("dose inventory identity differs")
    comparison = holdings.get("satellite_comparisons", {}).get("qv_long_only")
    if holdings.get("artifact") != "d5_factor_satellite_f1_structural_holdings_receipt" or not comparison:
        raise ValueError("holdings receipt identity differs")
    qv = us_qv.get("candidates", {}).get("qv_long_only")
    if (
        us_qv.get("claim_boundary")
        != "US_PIT_SECTOR_UNCONSTRAINED_FALSIFICATION_ONLY_NOT_AVWC_IS3R_OR_GLOBAL_PERFORMANCE"
        or not qv
        or qv.get("falsification_passed") is not True
    ):
        raise ValueError("US QV premise identity or boundary differs")
    if f3.get("artifact") != "d5_factor_satellite_f3_session_mark" or f3.get("session_date") != "2026-08-18":
        raise ValueError("first F3 mark identity differs")
    marks = f3.get("marks", {})
    if set(marks) != {"SPYI", "AVWC", "IS3R"}:
        raise ValueError("F3 mark set differs")
    avwc_spread, spyi_spread = _spread(marks["AVWC"]), _spread(marks["SPYI"])

    annual_alpha = float(qv["annualized_active_return"])
    annual_te = float(qv["annualized_tracking_error"])
    active_drawdown = float(qv["maximum_active_drawdown"])
    if annual_alpha <= 0 or annual_te <= 0 or active_drawdown >= 0:
        raise ValueError("US QV premise signs differ")
    active_bounds = comparison["full_fund_active_share_bound_percent"]
    lower_active = float(active_bounds["lower"]) / 100
    upper_active = float(active_bounds["upper"]) / 100
    if not 0 <= lower_active <= upper_active <= 1:
        raise ValueError("AVWC active-share bounds differ")

    cells = []
    for cell in inventory.get("candidate_cells", {}).values():
        if cell.get("factor_class") != "qv_long_only":
            continue
        nav_weight = float(cell["satellite_nav_weight"])
        if not 0 < nav_weight < 1:
            raise ValueError("QV satellite NAV weight differs")
        cells.append({
            "cell_id": cell["cell_id"],
            "point_id": cell["point_id"],
            "dose_bps_of_global_equity": int(cell["dose_bps_of_global_equity"]),
            "satellite_nav_weight": nav_weight,
            "structural_active_nav_weight_bound": {
                "lower": nav_weight * lower_active,
                "upper": nav_weight * upper_active,
            },
            "us_factor_premise_translation_not_avwc_performance": {
                "annual_active_contribution_bps_of_nav": nav_weight * annual_alpha * 10_000,
                "annual_tracking_error_contribution_bps_of_nav": nav_weight * annual_te * 10_000,
                "maximum_active_drawdown_contribution_bps_of_nav": nav_weight * active_drawdown * 10_000,
            },
            "first_mark_transition_crossing_cost_bps_of_nav_ex_commission": (
                nav_weight * (avwc_spread["half_spread_bps"] + spyi_spread["half_spread_bps"])
            ),
        })
    cells.sort(key=lambda item: (item["point_id"], item["dose_bps_of_global_equity"]))
    if len(cells) != 70:
        raise ValueError("exact 70-cell QV grid is required")

    avwc_source = next(source for source in holdings["sources"] if source["role"] == "qv_long_only")
    core_source = next(source for source in holdings["sources"] if source["role"] == "global_equity_core")
    payload = {
        "schema_version": "1.0",
        "artifact": "d5_qv_etf_first_implementation_assessment",
        "as_of": "2026-08-18",
        "instrument": {"ticker": "AVWC", "isin": "IE000RJECXS5", "venue": "IBIS2"},
        "comparator": {"ticker": "SPYI", "isin": "IE00B3YLTY66", "venue": "IBIS2"},
        "actual_product_evidence": {
            "avwc_security_count": avwc_source["concentration"]["security_count"],
            "spyi_security_count": core_source["concentration"]["security_count"],
            "avwc_top_10_weight_percent": avwc_source["concentration"]["top_10_normalized_weight_percent"],
            "spyi_top_10_weight_percent": core_source["concentration"]["top_10_normalized_weight_percent"],
            "avwc_hhi": avwc_source["concentration"]["normalized_hhi"],
            "spyi_hhi": core_source["concentration"]["normalized_hhi"],
            "active_share_bound_percent": active_bounds,
            "overlap_bound_percent": comparison["full_fund_overlap_bound_percent"],
            "unmeasured_weight_bound_percent": comparison["unmeasured_weight_bound_percent"],
            "annual_fund_charge_percent": 0.22,
            "country_sector_attribution_status": "UNRESOLVED_IN_OFFICIAL_AVWC_HOLDINGS",
            "first_valid_f3_mark": {
                "session_date": f3["session_date"],
                "avwc": avwc_spread,
                "spyi": spyi_spread,
                "repeatability": "ONE_SESSION_ONLY_NOT_LIQUIDITY_ESTIMATE",
            },
        },
        "premise_evidence": {
            "source": "US point-in-time factor-class falsification",
            "annualized_active_return": annual_alpha,
            "annualized_tracking_error": annual_te,
            "maximum_active_drawdown": active_drawdown,
            "information_ratio": float(qv["information_ratio"]),
            "boundary": "NOT_AVWC_OR_GLOBAL_PERFORMANCE",
        },
        "cells": cells,
        "decision": {
            "implementation_feasibility": "PASSES_INITIAL_STRUCTURE_AND_FIRST_MARK_CHECK",
            "alpha_evidence": "PROMISING_US_PREMISE_NOT_PRODUCT_PROOF",
            "frontier_admission": "HELD_PENDING_PROSPECTIVE_AND_GEOGRAPHIC_EVIDENCE",
            "regional_pilot_decision_value": "HIGH_FOR_FACTOR_ATTRIBUTION_AND_GEOGRAPHIC_ROBUSTNESS",
        },
        "source_bindings": source_bindings,
        "authority": AUTHORITY,
    }
    payload["content_sha256"] = sha256_bytes(canonical_bytes(payload))
    return payload
