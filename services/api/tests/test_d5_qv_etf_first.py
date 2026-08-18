from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.fund_policy import d5_qv_etf_first as etf


ROOT = Path(__file__).resolve().parents[3]


def test_real_assessment_separates_product_and_proxy_evidence():
    result = etf.build_assessment(ROOT)
    assert len(result["cells"]) == 70
    assert result["decision"] == {
        "implementation_feasibility": "PASSES_INITIAL_STRUCTURE_AND_FIRST_MARK_CHECK",
        "alpha_evidence": "PROMISING_US_PREMISE_NOT_PRODUCT_PROOF",
        "frontier_admission": "HELD_PENDING_PROSPECTIVE_AND_GEOGRAPHIC_EVIDENCE",
        "regional_pilot_decision_value": "HIGH_FOR_FACTOR_ATTRIBUTION_AND_GEOGRAPHIC_ROBUSTNESS",
    }
    assert result["premise_evidence"]["boundary"] == "NOT_AVWC_OR_GLOBAL_PERFORMANCE"
    assert not any(result["authority"][key] for key in (
        "candidate_admission", "dose_selection", "allocation", "deployment", "orders", "trades",
    ))


def test_contribution_and_crossing_cost_scale_only_with_nav_weight():
    cells = etf.build_assessment(ROOT)["cells"]
    low = next(cell for cell in cells if cell["cell_id"] == "qv_long_only|R04|D0500")
    high = next(cell for cell in cells if cell["cell_id"] == "qv_long_only|R16|D5000")
    ratio = high["satellite_nav_weight"] / low["satellite_nav_weight"]
    for field in (
        "annual_active_contribution_bps_of_nav",
        "annual_tracking_error_contribution_bps_of_nav",
        "maximum_active_drawdown_contribution_bps_of_nav",
    ):
        assert (
            high["us_factor_premise_translation_not_avwc_performance"][field]
            / low["us_factor_premise_translation_not_avwc_performance"][field]
        ) == pytest.approx(ratio)
    assert (
        high["first_mark_transition_crossing_cost_bps_of_nav_ex_commission"]
        / low["first_mark_transition_crossing_cost_bps_of_nav_ex_commission"]
    ) == pytest.approx(ratio)


def test_quote_and_claim_boundaries_fail_closed(tmp_path: Path, monkeypatch):
    copied = {}
    for name, reference in etf.SOURCES.items():
        target = tmp_path / f"{name}.json"
        target.write_bytes((ROOT / reference).read_bytes())
        copied[name] = target.name
    monkeypatch.setattr(etf, "SOURCES", copied)

    f3 = json.loads((tmp_path / copied["f3_mark"]).read_bytes())
    f3["marks"]["AVWC"]["mid"] = 1
    (tmp_path / copied["f3_mark"]).write_text(json.dumps(f3), encoding="ascii")
    with pytest.raises(ValueError, match="midpoint"):
        etf.build_assessment(tmp_path)


def test_missing_qv_cells_fail_closed(tmp_path: Path, monkeypatch):
    copied = {}
    for name, reference in etf.SOURCES.items():
        target = tmp_path / f"{name}.json"
        target.write_bytes((ROOT / reference).read_bytes())
        copied[name] = target.name
    inventory = json.loads((tmp_path / copied["inventory"]).read_bytes())
    key = next(key for key in inventory["candidate_cells"] if key.startswith("qv_long_only"))
    inventory["candidate_cells"].pop(key)
    (tmp_path / copied["inventory"]).write_text(json.dumps(inventory), encoding="ascii")
    monkeypatch.setattr(etf, "SOURCES", copied)
    with pytest.raises(ValueError, match="70-cell"):
        etf.build_assessment(tmp_path)
