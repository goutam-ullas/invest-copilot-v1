from __future__ import annotations

from fractions import Fraction

import numpy as np
import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import v6_modern_seven_point as v6


def test_exact_point_weights_and_order():
    assert v6.POINT_IDS == ("R04", "R06", "R08", "R10", "R12", "R14", "R16")
    expected = {
        "R04": (Fraction(2, 13), Fraction(12, 65), Fraction(6, 65), Fraction(4, 65), Fraction(2, 65), Fraction(31, 65)),
        "R06": (Fraction(3, 13), Fraction(18, 65), Fraction(9, 65), Fraction(6, 65), Fraction(3, 65), Fraction(14, 65)),
        "R08": (Fraction(23, 60), Fraction(7, 30), Fraction(7, 60), Fraction(1, 10), Fraction(1, 20), Fraction(7, 60)),
        "R10": (Fraction(119, 220), Fraction(39, 220), Fraction(17, 220), Fraction(17, 220), Fraction(1, 20), Fraction(17, 220)),
        "R12": (Fraction(27, 40), Fraction(17, 120), Fraction(1, 24), Fraction(1, 20), Fraction(1, 24), Fraction(1, 20)),
        "R14": (Fraction(31, 40), Fraction(13, 120), Fraction(1, 120), Fraction(1, 20), Fraction(1, 120), Fraction(1, 20)),
        "R16": (Fraction(13, 15), Fraction(1, 15), Fraction(0), Fraction(1, 30), Fraction(0), Fraction(1, 30)),
    }
    for point, weights in expected.items():
        assert sum(weights) == 1
        assert v6.POINT_WEIGHTS[point] == tuple(float(value.numerator) / float(value.denominator) for value in weights)


def test_first_origin_has_zero_trade_and_applies_return():
    row = v6.execute_path("R08", "synthetic", v6.ORIGINS[:1], [[0.1, 0, 0, 0, 0, 0]])
    assert row["completed_origin_count"] == 1
    assert row["turnovers"] == ["0.000000000000"]
    assert row["trading_costs"] == ["0.000000000000"]
    assert float(row["fund_returns"][0]) == pytest.approx(v6.POINT_WEIGHTS["R08"][0] * 0.1)


def test_non_january_inside_band_retains_drifted_weights():
    target = v6.POINT_WEIGHTS["R04"]
    pretrade = list(target)
    pretrade[0] += 0.005
    pretrade[-1] -= 0.005
    decision = v6.target_decision(target, pretrade, "2012-10")
    assert decision.rebalance_required is False
    assert decision.trading_cost == 0
    assert decision.target_weights == pytest.approx(pretrade)


def test_january_rebalances_and_charges_inherited_cost():
    target = v6.POINT_WEIGHTS["R10"]
    pretrade = np.asarray(target)
    pretrade = pretrade * np.asarray([1.01, 0.99, 1, 1, 1, 1])
    pretrade = pretrade / pretrade.sum()
    decision = v6.target_decision(target, pretrade, "2013-01")
    assert decision.rebalance_required is True
    assert decision.trade_executed is True
    assert decision.turnover > 0
    assert decision.trading_cost == pytest.approx(runtime.trading_cost_fraction(target, pretrade))


def test_zero_target_sleeve_can_trigger_drift_rule():
    target = v6.POINT_WEIGHTS["R16"]
    pretrade = list(target)
    pretrade[2] = 0.021
    pretrade[0] -= 0.021
    decision = v6.target_decision(target, pretrade, "2012-10")
    assert decision.rebalance_required is True


def test_turnover_above_ceiling_is_visible_failure():
    target = v6.POINT_WEIGHTS["R16"]
    pretrade = (0.0, 0.0, 0.0, 0.0, 0.0, 1.0)
    decision = v6.target_decision(target, pretrade, "2013-01")
    assert decision.eligible is False
    assert decision.failure_reason == "static_per_rebalance_turnover_breach"


def test_path_failure_retains_ordered_empty_suffix():
    target = v6.POINT_WEIGHTS["R16"]
    first_return = [-0.99, -0.99, 0, -0.99, 0, 10.0]
    row = v6.execute_path("R16", "synthetic", v6.ORIGINS[:2], [first_return, [0] * 6])
    assert row["completed_origin_count"] == 1
    assert row["failure_origin"] == v6.ORIGINS[1]
    assert row["failure_reason"] == "static_per_rebalance_turnover_breach"
    assert len(row["fund_returns"]) == 1


def test_canonical_execution_rejects_mutable_or_synthetic_panel():
    values = np.zeros(runtime.CANONICAL_SHAPE, dtype=np.float64)
    panel = runtime.AdaptedPanel(
        "synthetic_fixture", "synthetic", runtime.CANONICAL_VARIANT_IDS,
        runtime.CANONICAL_MONTHS, runtime.POLICY_SLEEVES, values,
    )
    with pytest.raises(v6.V6ModernSevenPointError, match="panel kind"):
        v6.execute(panel)


def test_canonical_serialization_round_trip(monkeypatch):
    monkeypatch.setattr(v6.runtime, "CANONICAL_VARIANT_IDS", ("synthetic",))
    monkeypatch.setattr(v6.runtime, "CANONICAL_VARIANT_COUNT", 1)
    monkeypatch.setattr(v6, "EXPECTED_PATH_RECORDS", len(v6.POINT_IDS))
    records = tuple(
        v6.execute_path(point, "synthetic", v6.ORIGINS, [[0.0] * 6 for _ in v6.ORIGINS])
        for point in v6.POINT_IDS
    )
    ledger = v6.V6ModernLedger(
        {
            "artifact": "v6_modern_seven_point_ledger",
            "candidate_ids": list(v6.POINT_IDS),
            "expected_path_records": len(records),
            "input_hashes": {
                "lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256,
                "panel_sha256": runtime.PRIVATE_PANEL_SHA256,
            },
            "origins": list(v6.ORIGINS),
            "schema_version": "1.0",
            "sleeve_order": list(runtime.POLICY_SLEEVES),
            "variant_ids": ["synthetic"],
            "weight_fractions": {
                point: [f"{n}/{d}" for n, d in v6._RATIONAL_WEIGHTS[point]]
                for point in v6.POINT_IDS
            },
        },
        records,
    )
    raw = v6.canonical_ledger_bytes(ledger)
    assert v6.parse_ledger_bytes(raw) == ledger
