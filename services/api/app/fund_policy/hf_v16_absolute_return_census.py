"""Value-blind feasibility checks for the frozen V15 absolute-return contract."""
from __future__ import annotations

from typing import Any, Mapping


REQUIRED_GATES = (
    "pit_price_outcome_panel",
    "dividend_and_corporate_action_lineage",
    "pit_eur_fx",
    "pit_forecast_inputs",
    "pit_sector_membership",
    "all_frozen_origins_mature",
)


def assess_feasibility(coverage: Mapping[str, Any]) -> dict[str, Any]:
    """Return a deterministic verdict from availability metadata only."""
    gates = {
        "pit_price_outcome_panel": coverage.get("price_panel_status") == "verified",
        "dividend_and_corporate_action_lineage": coverage.get("corporate_action_status") == "verified",
        "pit_eur_fx": coverage.get("eur_fx_status") == "verified",
        "pit_forecast_inputs": coverage.get("forecast_input_status") == "verified",
        "pit_sector_membership": coverage.get("sector_membership_status") == "verified",
        "all_frozen_origins_mature": (
            type(coverage.get("frozen_origin_count")) is int
            and coverage.get("frozen_origin_count") == 79
            and type(coverage.get("origins_with_eligible_names")) is int
            and coverage.get("origins_with_eligible_names") == 79
            and coverage.get("missing_eligible_origins") == []
        ),
    }
    blockers = [gate for gate in REQUIRED_GATES if not gates[gate]]
    return {
        "gates": gates,
        "blockers": blockers,
        "verdict": "FEASIBLE_FOR_FROZEN_CONSTRUCTION" if not blockers else "DATA_BLOCKED_STOP",
        "outcome_values_opened": False,
        "forecast_values_opened": False,
    }
