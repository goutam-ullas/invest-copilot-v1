from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path

import pytest

from app.fund_policy import d5_factor_satellite_dose as factor


pytestmark = pytest.mark.unit

BASE_BINDING = {
    "path": factor.BASE_WEIGHT_SOURCE_PATH,
    "sha256": factor.BASE_WEIGHT_SOURCE_SHA256,
    "field": "RATIONAL_WEIGHT_STRINGS",
}
REPO_ROOT = Path(__file__).resolve().parents[3]


def _base():
    rows = {
        "R04": (2/13, 12/65, 6/65, 4/65, 2/65, 31/65),
        "R06": (3/13, 18/65, 9/65, 6/65, 3/65, 14/65),
        "R08": (23/60, 7/30, 7/60, 1/10, 1/20, 7/60),
        "R10": (119/220, 39/220, 17/220, 17/220, 1/20, 17/220),
        "R12": (27/40, 17/120, 1/24, 1/20, 1/24, 1/20),
        "R14": (31/40, 13/120, 1/120, 1/20, 1/120, 1/20),
        "R16": (13/15, 1/15, 0, 1/30, 0, 1/30),
    }
    return {
        point: dict(zip(factor.SLEEVE_IDS, values, strict=True))
        for point, values in rows.items()
    }


def test_ladder_extends_to_fifty_percent_in_five_point_steps():
    assert factor.DOSE_BPS == tuple(range(0, 5001, 500))
    assert factor.NONZERO_DOSE_BPS[-1] == 5000
    assert len(factor.NONZERO_DOSE_BPS) == 10


@pytest.mark.parametrize("point", factor.POINT_IDS)
@pytest.mark.parametrize("candidate", factor.FACTOR_CLASSES)
@pytest.mark.parametrize("dose", factor.NONZERO_DOSE_BPS)
def test_every_cell_preserves_total_equity_other_sleeves_and_nav(point, candidate, dose):
    base = _base()[point]
    shifted = factor.apply_equity_factor_dose(base, factor_class=candidate, dose_bps=dose)
    assert shifted[candidate] == pytest.approx(base["global_equity"] * dose / 10_000)
    assert shifted["global_equity"] + shifted[candidate] == pytest.approx(base["global_equity"])
    assert sum(shifted.values()) == pytest.approx(1.0)
    assert all(value >= 0 for value in shifted.values())
    for sleeve in factor.SLEEVE_IDS[1:]:
        assert shifted[sleeve] == base[sleeve]


def test_fifty_percent_is_half_core_half_satellite_not_half_nav():
    shifted = factor.apply_equity_factor_dose(
        _base()["R10"], factor_class="qv_long_only", dose_bps=5000
    )
    assert shifted["global_equity"] == pytest.approx((119 / 220) / 2)
    assert shifted["qv_long_only"] == pytest.approx((119 / 220) / 2)


def test_inventory_has_one_common_baseline_and_280_held_candidate_cells():
    result = factor.build_outcome_blind_inventory(repo_root=REPO_ROOT)
    assert result["baseline_cell_count"] == 7
    assert result["candidate_cell_count"] == 280
    assert result["total_cell_count"] == 287
    assert len(result["candidate_cells"]) == 280
    assert len(set(result["candidate_cells"])) == 280
    assert all(cell["status"] == "HELD_NO_OUTCOME_ACCESS" for cell in result["candidate_cells"].values())
    assert all(status == "CLASS_ONLY_NOT_SELECTED" for status in result["candidate_class_status"].values())
    assert result["authority"] and not any(result["authority"].values())
    assert len(result["content_sha256"]) == 64
    claimed = result.pop("content_sha256")
    actual = hashlib.sha256(
        json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    ).hexdigest()
    assert claimed == actual


@pytest.mark.parametrize(
    "mutation,match",
    [
        (lambda value: value.pop("R04"), "seven points"),
        (lambda value: value["R04"].pop("cash"), "six-sleeve"),
        (lambda value: value["R04"].__setitem__("cash", math.nan), "finite"),
        (lambda value: value["R04"].__setitem__("cash", -0.1), "long-only"),
        (lambda value: value["R04"].__setitem__("cash", 0.5), "sum to one"),
    ],
)
def test_malformed_frontier_fails_closed(mutation, match):
    base = _base()
    mutation(base)
    with pytest.raises(ValueError, match=match):
        factor.validate_base_frontier(base)


def test_candidate_and_dose_family_cannot_be_substituted_or_reordered():
    with pytest.raises(ValueError, match="frozen ordered family"):
        factor.build_outcome_blind_inventory(
            repo_root=REPO_ROOT,
            factor_classes=tuple(reversed(factor.FACTOR_CLASSES))
        )
    with pytest.raises(ValueError, match="0 through 50"):
        factor.build_outcome_blind_inventory(
            repo_root=REPO_ROOT,
            dose_bps=(*factor.DOSE_BPS[:-1], 5500)
        )


def test_inventory_api_rejects_sum_preserving_weight_substitution():
    substituted = _base()
    substituted["R04"]["global_equity"] += 0.01
    substituted["R04"]["cash"] -= 0.01
    with pytest.raises(TypeError, match="base_weights"):
        factor.build_outcome_blind_inventory(repo_root=REPO_ROOT, base_weights=substituted)


def test_weight_loader_binds_source_bytes_and_exact_rational_conversion(tmp_path):
    loaded, binding = factor.load_frozen_base_frontier(REPO_ROOT)
    assert binding == BASE_BINDING
    assert loaded == _base()

    target = tmp_path / factor.BASE_WEIGHT_SOURCE_PATH
    target.parent.mkdir(parents=True)
    target.write_bytes((REPO_ROOT / factor.BASE_WEIGHT_SOURCE_PATH).read_bytes() + b"\n")
    with pytest.raises(ValueError, match="hash differs"):
        factor.load_frozen_base_frontier(tmp_path)


@pytest.mark.parametrize("dose", [0, 1, 499, 5001, True, 10.0])
def test_cell_constructor_rejects_noncandidate_doses(dose):
    with pytest.raises(ValueError, match="candidate dose"):
        factor.apply_equity_factor_dose(
            _base()["R04"], factor_class="qv_long_only", dose_bps=dose
        )


def test_inventory_is_deterministic_and_input_is_not_mutated():
    base = _base()
    before = copy.deepcopy(base)
    first = factor.build_outcome_blind_inventory(repo_root=REPO_ROOT)
    second = factor.build_outcome_blind_inventory(repo_root=REPO_ROOT)
    assert first == second
    assert base == before
