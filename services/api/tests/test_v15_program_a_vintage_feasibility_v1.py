from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.fund_policy.v15_program_a_vintage_feasibility_v1 import (
    assess_frozen_gate,
    joint_exact_history_start,
    two_sided_sign_test_minimum_p,
)
from app.fund_policy.v14_prospective_ledger_v1 import validate_entry


ROOT = Path(__file__).resolve().parents[3]


DATES = {
    "global_equity": "2011-05-16",
    "nominal_bonds": "2009-04-17",
    "inflation_linked_bonds": "2005-11-18",
    "gold": "2011-04-08",
    "broad_commodities": "2007-08-07",
    "cash": "2007-05-25",
}


def test_joint_history_starts_at_latest_exact_sleeve():
    assert joint_exact_history_start(DATES).isoformat() == "2011-05-16"


def test_frozen_origins_are_structurally_infeasible():
    result = assess_frozen_gate((2002, 2007, 2012, 2017, 2022), DATES)
    assert result["origins_without_exact_successor_outcomes"] == [2002, 2007]
    assert result["two_sided_sign_test_minimum_attainable_p"] == 0.0625
    assert result["nonparametric_five_percent_rejection_attainable"] is False
    assert result["frozen_full_gate_feasible"] is False


def test_sign_test_and_input_validation_fail_closed():
    assert two_sided_sign_test_minimum_p(6) == 0.03125
    with pytest.raises(ValueError):
        assess_frozen_gate((2002, 2002), DATES)
    with pytest.raises(ValueError):
        joint_exact_history_start({})


def test_terminal_handoff_is_valid_prospective_ledger_entry():
    path = ROOT / "docs/fund/f11-prospective-ledger/2026-08-21-v15-program-a-terminal-handoff-v1.json"
    entry = json.loads(path.read_text())
    validate_entry(entry)
    assert entry["method_dispositions"]["historical_outcomes_opened"] is False
    assert entry["method_dispositions"]["adaptive_policy_authority"] == "NONE"
