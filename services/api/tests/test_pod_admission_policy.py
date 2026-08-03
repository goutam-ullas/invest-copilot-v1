"""Role-aware admission must govern the live roster while controls accrue."""
from __future__ import annotations

import pytest

from app.evals import combined_book as cb
from app.evals.pod_admission_policy import (
    POD_ADMISSION_EVIDENCE,
    filter_registered_pod_specs,
)

pytestmark = pytest.mark.unit


def test_diversifier_requires_risk_reduction_and_stress_evidence():
    result = cb.pod_admission_routed(
        role="diversifier",
        corr_to_book=0.01,
        uncond_corr=0.01,
        tail_corr=0.02,
        stress={},
        leave_one_out_risk_reduction=None,
    )

    assert result["admit"] is False
    assert "crisis_stress_coverage" in [c["check"] for c in result["checks"]]
    assert "leave_one_out_risk_reduction" in [c["check"] for c in result["checks"]]
    assert "INCOMPLETE" in result["reason"]


def test_live_roster_keeps_core_and_verified_hedge_only():
    specs = [
        ("core:v1", "qv_factor"),
        ("hedge:v1", "long_vol_tail_mt"),
        ("alpha:v1", "fx_carry"),
        ("event:v1", "merger_arb"),
        ("trend:v1", "futures_trend"),
        ("unknown:v1", "new_candidate"),
    ]

    kept = filter_registered_pod_specs(specs, gate=cb.pod_admission_routed, who="test")

    assert kept == [
        ("core:v1", "qv_factor"),
        ("hedge:v1", "long_vol_tail_mt"),
    ]


def test_frozen_evidence_is_shared_with_audit_surface():
    assert POD_ADMISSION_EVIDENCE["fx_carry"]["tail_corr"] == pytest.approx(0.246)
    assert POD_ADMISSION_EVIDENCE["long_vol_tail_mt"]["role"] == "hedge"
    assert POD_ADMISSION_EVIDENCE["futures_trend"]["role"] == "diversifier"


def test_production_spec_builders_apply_role_gate():
    assert [bt for _, bt in cb.default_multistrat_specs()] == [
        "neutral_ls", "long_vol_tail_mt"
    ]
    assert [bt for _, bt in cb.deterministic_multistrat_specs()] == [
        "qv_factor", "long_vol_tail_mt"
    ]
