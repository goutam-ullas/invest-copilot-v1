import pytest

from app.fund_policy.forward_decision_kit_v1 import validate_kit
from app.fund_policy.forward_regime_foundation_v1 import FRONTIER_POINTS


def _rows():
    return [
        {
            "point_id": point,
            "selection_status": "NOT_SELECTED",
            "provisional_entry_cost": {"formal_D3_admission": False},
        }
        for point in FRONTIER_POINTS
    ]


def test_preview_validation_preserves_no_selection_and_no_D3_admission():
    validate_kit(_rows(), decision_armed=False)


def test_preview_cannot_arm_owner_decision():
    with pytest.raises(ValueError, match="cannot arm"):
        validate_kit(_rows(), decision_armed=True)


def test_preview_rejects_reordered_points():
    rows = _rows()
    rows.reverse()
    with pytest.raises(ValueError, match="order"):
        validate_kit(rows, decision_armed=False)
