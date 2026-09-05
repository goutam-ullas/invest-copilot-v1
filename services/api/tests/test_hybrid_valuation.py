"""Hybrid research — pure valuation glue (no DB/LLM)."""
import json
import os

import pytest

from app.engines import hybrid_valuation as hv


def _engine_row(**over):
    row = {
        "symbol": "NVDA", "region": "us", "run_ts": "2026-07-24T00:00:00+00:00",
        "model_version": "expectations_engine:v1", "view": "POSITIVE", "conviction": 62,
        "thesis": "market underprices networking attach",
        "price_snapshot": json.dumps({"price": 100.0}),
        "target_range": json.dumps({"low": 90.0, "base": 120.0, "high": 160.0}),
        "checklist_json": json.dumps({
            "variant_perception": "Street underrates the attach rate.",
            "p_beat_sector_pct": 70.0,
            "stress_summary": {"fair_value_p10": 90.0, "fair_value_p50": 120.0, "fair_value_p90": 160.0},
            "driver_posteriors": {"g0": 0.18, "mstar": 0.32, "wacc": 0.09},
        }),
    }
    row.update(over)
    return row


# ── anchor extraction ────────────────────────────────────────────────────────

def test_anchor_from_row_full():
    a = hv.engine_anchor_from_row(_engine_row())
    assert a["p10"] == 90.0 and a["p50"] == 120.0 and a["p90"] == 160.0
    assert a["p_beat_sector_pct"] == 70.0
    assert a["relative_view"] == "POSITIVE" and a["relative_conviction"] == 62.0
    assert a["absolute_view"] is None and a["absolute_return"] is None
    assert a["fair_value_gap"] == pytest.approx(0.2)
    assert a["implied_growth"] == 0.18 and a["terminal_margin"] == 0.32 and a["wacc"] == 0.09
    assert a["variant_perception"].startswith("Street")


def test_anchor_from_row_reads_dict_columns():
    row = _engine_row()
    row["target_range"] = json.loads(row["target_range"])       # PG JSONB dict
    row["checklist_json"] = json.loads(row["checklist_json"])
    a = hv.engine_anchor_from_row(row)
    assert a["p50"] == 120.0 and a["p_beat_sector_pct"] == 70.0


def test_explicit_absolute_total_return_distribution_can_set_view():
    row = _engine_row()
    checklist = json.loads(row["checklist_json"])
    checklist["absolute_return_distribution"] = {
        "convention": "annual_total_return", "horizon_years": 1,
        "p10": -0.10, "p50": 0.08, "p90": 0.25,
    }
    row["checklist_json"] = json.dumps(checklist)
    a = hv.engine_anchor_from_row(row)
    assert a["absolute_view"] == "POSITIVE"
    assert a["absolute_return"] == pytest.approx(0.08)
    out = hv.hard_anchor_verdict({"view": "NEGATIVE", "conviction_score": 40}, a)
    assert out["view"] == "POSITIVE"
    assert out["target_base"] == 120.0
    assert "_hybrid_semantic_abstain" not in out


def test_absolute_return_distribution_rejects_unsupported_horizon():
    row = _engine_row()
    checklist = json.loads(row["checklist_json"])
    checklist["absolute_return_distribution"] = {
        "convention": "annual_total_return", "horizon_years": 5,
        "p10": -0.10, "p50": 0.08, "p90": 0.25,
    }
    row["checklist_json"] = json.dumps(checklist)
    anchor = hv.engine_anchor_from_row(row)
    assert anchor["absolute_return_distribution_valid"] is False
    assert hv.anchor_supports_hybrid(anchor) is False


def test_anchor_falls_back_to_stress_summary_when_no_target_range():
    row = _engine_row(target_range=None)
    a = hv.engine_anchor_from_row(row)
    assert a["p50"] == 120.0 and a["p10"] == 90.0     # from stress_summary


def test_anchor_none_without_central_fair_value():
    row = _engine_row(target_range=json.dumps({}), checklist_json=json.dumps({}))
    assert hv.engine_anchor_from_row(row) is None


# ── p_beat -> probs ──────────────────────────────────────────────────────────

def test_scenario_probs_sum_to_one_and_lean_bull_when_pbeat_high():
    p = hv.p_beat_to_scenario_probs(70.0)
    assert abs(p["bull"] + p["base"] + p["bear"] - 1.0) < 1e-6
    assert p["bull"] > p["bear"]


def test_scenario_probs_symmetric_on_none():
    p = hv.p_beat_to_scenario_probs(None)
    assert p["bull"] == p["bear"]
    assert abs(sum(p.values()) - 1.0) < 1e-6


def test_scenario_probs_clamped():
    p = hv.p_beat_to_scenario_probs(200.0)   # out of range -> clamped, still valid
    assert abs(sum(p.values()) - 1.0) < 1e-6 and p["bull"] > p["bear"]


# ── quantiles -> target_range (the key-shape fix) ────────────────────────────

def test_target_range_has_frontend_keys():
    a = hv.engine_anchor_from_row(_engine_row())
    tr = hv.quantiles_to_target_range(a)
    assert set(tr) == {"target_base", "target_low", "target_high", "expected"}
    assert tr["target_base"] == 120.0 and tr["target_low"] == 90.0 and tr["target_high"] == 160.0
    # expected is the prob-weighted blend of the ladder, between low and high.
    assert 90.0 <= tr["expected"] <= 160.0
    assert tr["expected"] == 120.0


def test_expected_is_median_not_relative_probability_blend():
    a = hv.engine_anchor_from_row(_engine_row())
    tr = hv.quantiles_to_target_range(a)
    assert tr["expected"] == 120.0


# ── overrides for the LA loop ────────────────────────────────────────────────

def test_anchor_to_overrides_shape():
    a = hv.engine_anchor_from_row(_engine_row())
    ov = hv.anchor_to_overrides(a)
    assert ov["growth_base"]["value"] == 0.18
    assert ov["margin_y5"]["value"] == 0.32
    assert "scenario_probabilities" not in ov
    assert ov["growth_base"]["source"] == "engine_anchor"


def test_anchor_prompt_section_locks_valuation():
    a = hv.engine_anchor_from_row(_engine_row())
    s = hv.anchor_prompt_section(a)
    assert "FIXED BY THE EXPECTATIONS ENGINE" in s
    assert "$120.00" in s and "$90.00" in s and "$160.00" in s
    assert "Street underrates" in s


def test_anchor_prompt_empty_without_p50():
    assert hv.anchor_prompt_section({"p50": None}) == ""


# ── hard-anchor the verdict ──────────────────────────────────────────────────

def test_hard_anchor_abstains_without_absolute_return_distribution():
    a = hv.engine_anchor_from_row(_engine_row())
    verdict = {
        "view": "NEGATIVE", "conviction_score": 30,          # LA drifted — must be overwritten
        "target_base": 80.0, "target_low": 60.0, "target_high": 100.0,
        "expected_price": 82.0,
        "bull_cases": ["a"], "scorecard": {"valuation": "NEGATIVE"},  # narrative survives
    }
    out = hv.hard_anchor_verdict(verdict, a)
    assert out["target_base"] is None and out["target_low"] is None and out["target_high"] is None
    assert out["engine_fair_value_ladder"]["target_base"] == 120.0
    assert out["view"] == "NEUTRAL" and out["analyst_view"] == "NEUTRAL"
    assert out["conviction_score"] == 0 and out["conviction"] == 0
    assert out["_hybrid_semantic_abstain"] == "missing_valid_absolute_return_distribution"
    assert out["relative_view"] == "POSITIVE" and out["relative_conviction"] == 62.0
    assert out["p_beat_sector_pct"] == 70.0
    assert out["bull_cases"] == ["a"] and out["scorecard"] == {"valuation": "NEGATIVE"}  # untouched
    assert out["_hybrid"] is True
    assert out["_hybrid_engine_anchor_run_ts"] == a["run_ts"]
    assert out["expected_price"] is None


def test_relative_view_cannot_overwrite_conflicting_absolute_view():
    a = hv.engine_anchor_from_row(_engine_row(view="NEGATIVE", conviction=25))
    out = hv.hard_anchor_verdict({"view": "NEUTRAL", "conviction_score": 71}, a)
    assert out["relative_view"] == "NEGATIVE"
    assert a["absolute_view"] is None
    assert out["view"] == "NEUTRAL"
    assert out["conviction_score"] == 0


def test_missing_spot_preserves_analyst_absolute_view():
    a = hv.engine_anchor_from_row(_engine_row(price_snapshot=None))
    out = hv.hard_anchor_verdict({"view": "NEGATIVE", "conviction_score": 44}, a)
    assert a["absolute_view"] is None
    assert out["view"] == "NEUTRAL"
    assert out["relative_view"] == "POSITIVE"


@pytest.mark.parametrize("dist", [
    {"convention": "annual_total_return", "horizon_years": 0, "p10": -0.1, "p50": 0.1, "p90": 0.2},
    {"convention": "annual_total_return", "horizon_years": 5, "p10": 0.2, "p50": 0.1, "p90": -0.1},
    {"convention": "annual_total_return", "horizon_years": 5, "p50": 0.1},
])
def test_malformed_absolute_distribution_fails_closed(dist):
    row = _engine_row()
    checklist = json.loads(row["checklist_json"])
    checklist["absolute_return_distribution"] = dist
    row["checklist_json"] = json.dumps(checklist)
    a = hv.engine_anchor_from_row(row)
    assert a["absolute_return_distribution_valid"] is False
    assert a["absolute_view"] is None


def test_semantic_abstention_zero_conviction_survives_mapping_and_blend():
    from app.engines.lead_analyst import map_verdict_to_debate_format
    from app.engines.analyst_modules.evidence import blend_analyst_verdict

    verdict = {
        "view": "NEGATIVE", "conviction_score": 80, "thesis": "Draft.",
        "risks": [], "bull_cases": [], "bear_cases": [],
    }
    anchored = hv.hard_anchor_verdict(verdict, hv.engine_anchor_from_row(_engine_row()))
    mapped = map_verdict_to_debate_format(anchored)
    blended = blend_analyst_verdict(
        verdict=mapped,
        quant_briefing=None,
        facts_out={},
        checklist={},
        merged_signals={},
        score_from_signals=lambda signals: (75.0, "POSITIVE"),
        heuristic_fallback=lambda **kwargs: {},
        filter_quotes=lambda quotes: [],
        json_safe=lambda value: value,
        symbol="NVDA",
    )
    assert mapped["conviction_score"] == 0
    assert blended["score"] == 0
    assert blended["view"] == "NEUTRAL"


def test_hard_anchor_noop_without_anchor():
    v = {"target_base": 80.0}
    assert hv.hard_anchor_verdict(v, None) == {"target_base": 80.0}


# ── read_pref ordering (foundational) ────────────────────────────────────────

def test_read_pref_off_is_byte_identical(monkeypatch):
    """OFF must now be set explicitly: the default flipped to ON in Phase 0 of
    the driver-model plan (2026-09-05). The OFF shape is unchanged."""
    from app.engines.expectations import read_pref as rp
    monkeypatch.setenv("XE_READ_PREFER_ENGINE", "0")
    monkeypatch.delenv("XE_READ_PREFER_HYBRID", raising=False)
    assert rp.mv_filter() == "model_version = 'lead_analyst:v1'"
    assert rp.mv_prefer_order() == ""


def test_read_pref_hybrid_ranks_top(monkeypatch):
    from app.engines.expectations import read_pref as rp
    monkeypatch.setenv("XE_READ_PREFER_ENGINE", "1")
    monkeypatch.setenv("XE_READ_PREFER_HYBRID", "1")
    assert "hybrid:v1" in rp.mv_filter()
    order = rp.mv_prefer_order()
    assert "WHEN 'hybrid:v1' THEN 2" in order and "WHEN 'expectations_engine:v1' THEN 1" in order
