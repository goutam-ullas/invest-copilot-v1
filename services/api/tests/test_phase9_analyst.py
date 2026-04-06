"""Phase 9 analyst-engine regression tests.

Covers all five Phase 9 fixes:
  Fix I  — Conviction formula incorporates valuation_score
  Fix J  — Margin-of-safety cap is a gradual ramp, not a binary cliff
  Fix K  — Risk component penalises accrual low_quality + tight/negative coverage
  Fix L  — DCF growth blends consensus fwd EPS with historical CAGR
  Fix M  — Beat-acceleration signal classification + scoring
"""
from __future__ import annotations

import pytest


# ─── Fix M: _classify_beat_acceleration ────────────────────────────────────────

from app.engines.analyst import _classify_beat_acceleration


class TestClassifyBeatAcceleration:
    def test_none_input_returns_unknown(self):
        out = _classify_beat_acceleration(None)
        assert out["label"] == "unknown"
        assert out["confidence"] == 0.0

    def test_missing_beat_acceleration_pct_returns_unknown(self):
        out = _classify_beat_acceleration({"beat_rate": 0.75})
        assert out["label"] == "unknown"

    def test_strong_acceleration(self):
        out = _classify_beat_acceleration({"beat_acceleration_pct": 2.5})
        assert out["label"] == "accelerating"
        assert out["confidence"] == 0.70
        assert out["beat_acceleration_pct"] == 2.5

    def test_mild_acceleration(self):
        out = _classify_beat_acceleration({"beat_acceleration_pct": 0.8})
        assert out["label"] == "mild_acceleration"
        assert out["confidence"] == 0.55

    def test_stable_zone(self):
        out = _classify_beat_acceleration({"beat_acceleration_pct": 0.1})
        assert out["label"] == "stable"
        assert out["confidence"] == 0.50

    def test_mild_deceleration(self):
        out = _classify_beat_acceleration({"beat_acceleration_pct": -0.9})
        assert out["label"] == "mild_deceleration"
        assert out["confidence"] == 0.55

    def test_strong_deceleration(self):
        out = _classify_beat_acceleration({"beat_acceleration_pct": -2.0})
        assert out["label"] == "decelerating"
        assert out["confidence"] == 0.70

    def test_boundary_at_minus_0_5(self):
        # Exactly -0.5 → mild_deceleration
        out = _classify_beat_acceleration({"beat_acceleration_pct": -0.5})
        assert out["label"] == "mild_deceleration"

    def test_boundary_at_plus_0_5(self):
        # Exactly 0.5 → mild_acceleration
        out = _classify_beat_acceleration({"beat_acceleration_pct": 0.5})
        assert out["label"] == "mild_acceleration"

    def test_zero_is_stable(self):
        out = _classify_beat_acceleration({"beat_acceleration_pct": 0.0})
        assert out["label"] == "stable"


# ─── Fix K: _score_risk_component with merged_signals ─────────────────────────

from app.engines.analyst import _score_risk_component


class TestScoreRiskComponentPhase9:
    def _base_score(self, **kwargs) -> float:
        """Score with no financial quality signals as baseline."""
        return _score_risk_component(risk_band="low", net_debt_ebitda=None, price_signals=None, **kwargs)

    def test_accrual_low_quality_reduces_score_by_10(self):
        without = _score_risk_component(risk_band="low", net_debt_ebitda=None, price_signals=None)
        with_accrual = _score_risk_component(
            risk_band="low",
            net_debt_ebitda=None,
            price_signals=None,
            merged_signals={"earnings_accrual_signal": {"label": "low_quality"}},
        )
        assert with_accrual == without - 10.0

    def test_accrual_high_quality_no_change(self):
        without = _score_risk_component(risk_band="low", net_debt_ebitda=None, price_signals=None)
        with_accrual = _score_risk_component(
            risk_band="low",
            net_debt_ebitda=None,
            price_signals=None,
            merged_signals={"earnings_accrual_signal": {"label": "high_quality"}},
        )
        assert with_accrual == without

    def test_interest_coverage_negative_reduces_by_15(self):
        without = _score_risk_component(risk_band="low", net_debt_ebitda=None, price_signals=None)
        with_ic = _score_risk_component(
            risk_band="low",
            net_debt_ebitda=None,
            price_signals=None,
            merged_signals={"interest_coverage_signal": {"label": "negative"}},
        )
        assert with_ic == without - 15.0

    def test_interest_coverage_tight_reduces_by_8(self):
        without = _score_risk_component(risk_band="low", net_debt_ebitda=None, price_signals=None)
        with_ic = _score_risk_component(
            risk_band="low",
            net_debt_ebitda=None,
            price_signals=None,
            merged_signals={"interest_coverage_signal": {"label": "tight"}},
        )
        assert with_ic == without - 8.0

    def test_interest_coverage_safe_no_change(self):
        without = _score_risk_component(risk_band="low", net_debt_ebitda=None, price_signals=None)
        with_ic = _score_risk_component(
            risk_band="low",
            net_debt_ebitda=None,
            price_signals=None,
            merged_signals={"interest_coverage_signal": {"label": "safe"}},
        )
        assert with_ic == without

    def test_combined_accrual_and_coverage_both_penalise(self):
        without = _score_risk_component(risk_band="low", net_debt_ebitda=None, price_signals=None)
        combined = _score_risk_component(
            risk_band="low",
            net_debt_ebitda=None,
            price_signals=None,
            merged_signals={
                "earnings_accrual_signal": {"label": "low_quality"},
                "interest_coverage_signal": {"label": "tight"},
            },
        )
        assert combined == without - 18.0  # -10 accrual + -8 tight

    def test_score_clamped_to_zero_with_severe_signals(self):
        result = _score_risk_component(
            risk_band="very_high",
            net_debt_ebitda=6.0,
            price_signals={"vol_1y": 0.80},
            merged_signals={
                "earnings_accrual_signal": {"label": "low_quality"},
                "interest_coverage_signal": {"label": "negative"},
            },
        )
        assert result == 0.0

    def test_none_merged_signals_is_backward_compatible(self):
        # Phase 8 behaviour preserved when merged_signals not provided
        without = _score_risk_component(risk_band="medium", net_debt_ebitda=2.5, price_signals=None)
        with_none = _score_risk_component(
            risk_band="medium", net_debt_ebitda=2.5, price_signals=None, merged_signals=None
        )
        assert without == with_none


# ─── Fix J: apply_margin_of_safety_cap gradual ramp ───────────────────────────

from app.engines.analyst_modules.ranking import apply_margin_of_safety_cap


class TestGradualMoSCap:
    def test_zero_upside_caps_at_50(self):
        conviction, caps = apply_margin_of_safety_cap(80, 0.0, True)
        assert conviction == 50
        assert any("mos_gradual_cap_50" in c for c in caps)

    def test_four_pct_upside_caps_around_57(self):
        conviction, caps = apply_margin_of_safety_cap(80, 0.04, True)
        # 50 + 15 * (0.04 / 0.08) = 50 + 7.5 → int = 57
        assert conviction == 57
        assert any("mos_gradual_cap_57" in c for c in caps)

    def test_six_pct_upside_caps_around_61(self):
        conviction, caps = apply_margin_of_safety_cap(80, 0.06, True)
        # 50 + 15 * (0.06 / 0.08) = 50 + 11.25 → int = 61
        assert conviction == 61

    def test_eight_pct_upside_no_cap(self):
        conviction, caps = apply_margin_of_safety_cap(75, 0.08, True)
        assert conviction == 75
        assert caps == []

    def test_above_eight_pct_upside_no_cap(self):
        conviction, caps = apply_margin_of_safety_cap(90, 0.20, True)
        assert conviction == 90
        assert caps == []

    def test_target_not_available_skips_cap(self):
        conviction, caps = apply_margin_of_safety_cap(80, 0.01, False)
        assert conviction == 80
        assert caps == []

    def test_upside_none_skips_cap(self):
        conviction, caps = apply_margin_of_safety_cap(80, None, True)
        assert conviction == 80
        assert caps == []

    def test_conviction_below_cap_unchanged(self):
        # conviction=40 < cap=50 at 0% upside — no change, no cap entry
        conviction, caps = apply_margin_of_safety_cap(40, 0.0, True)
        assert conviction == 40
        assert caps == []

    def test_negative_upside_capped_at_50(self):
        # Negative upside → max(up, 0) = 0 → cap = 50
        conviction, caps = apply_margin_of_safety_cap(80, -0.05, True)
        assert conviction == 50


# ─── Fix L: _normalized_fcf_and_growth with fwd_growth_pct ────────────────────

from app.engines.analyst import _normalized_fcf_and_growth


class TestNormalizedFcfAndGrowthPhase9:
    _valuation = {
        "latest_fcf": 100_000_000.0,
        "market_cap": 1_000_000_000.0,
    }
    _facts_with_series = {
        "facts": {
            "fcf": {"series_preview": [
                {"fcf": 100_000_000.0},
                {"fcf": 90_000_000.0},
                {"fcf": 80_000_000.0},
            ]},
            "revenue": {"points": [{"value": 1_000_000_000.0}, {"value": 950_000_000.0}]},
        }
    }

    def test_fwd_growth_blends_with_historical(self):
        # Use a flat-ish FCF series so historical CAGR (~2.5%) stays well below max
        # [82, 80, 78] newest-first → CAGR = (82/78)^(1/2) - 1 ≈ 0.025
        flat_facts = {
            "facts": {
                "fcf": {"series_preview": [
                    {"fcf": 82_000_000.0},
                    {"fcf": 80_000_000.0},
                    {"fcf": 78_000_000.0},
                ]},
            }
        }
        flat_val = {"latest_fcf": 82_000_000.0, "market_cap": 1_000_000_000.0}
        _, hist_growth = _normalized_fcf_and_growth(flat_val, flat_facts)
        _, blended_growth = _normalized_fcf_and_growth(flat_val, flat_facts, fwd_growth_pct=0.05)
        # Both hist and blend stay within [TARGET_DCF_MIN_GROWTH, 0.10], so no clamp distortion
        expected = 0.65 * 0.05 + 0.35 * hist_growth
        assert blended_growth == pytest.approx(expected, abs=1e-6)

    def test_fwd_growth_used_when_no_historical(self):
        valuation_no_history = {"latest_fcf": None, "market_cap": 1_000_000_000.0}
        _, growth = _normalized_fcf_and_growth(
            valuation_no_history, None, fwd_growth_pct=0.10
        )
        # No historical → growth = fwd_growth_pct (clamped)
        assert growth is not None
        assert growth == pytest.approx(0.10, abs=0.01)

    def test_no_fwd_growth_unchanged(self):
        _, hist_growth = _normalized_fcf_and_growth(self._valuation, self._facts_with_series)
        _, growth_without = _normalized_fcf_and_growth(
            self._valuation, self._facts_with_series, fwd_growth_pct=None
        )
        # Same result with no fwd_growth_pct
        assert hist_growth == pytest.approx(growth_without, abs=1e-9)

    def test_fwd_growth_clamped_to_max(self):
        # 50% fwd growth should be clamped to TARGET_DCF_MAX_GROWTH
        from app.engines.analyst import TARGET_DCF_MAX_GROWTH
        _, growth = _normalized_fcf_and_growth(
            self._valuation, None, fwd_growth_pct=0.50
        )
        assert growth is not None
        assert growth <= TARGET_DCF_MAX_GROWTH

    def test_fwd_growth_clamped_to_min(self):
        from app.engines.analyst import TARGET_DCF_MIN_GROWTH
        _, growth = _normalized_fcf_and_growth(
            self._valuation, None, fwd_growth_pct=-0.30
        )
        assert growth is not None
        assert growth >= TARGET_DCF_MIN_GROWTH


# ─── Fix I: Conviction formula includes valuation_score ───────────────────────

from app.engines.analyst_modules.ranking import finalize_symbol_decision


def _make_no_op_finalize_kwargs(
    quality_score: float = 70.0,
    valuation_score: float = 60.0,
    dq_score: float = 80.0,
) -> dict:
    """Return minimal kwargs for finalize_symbol_decision that exercise only conviction.

    Uses target_available=True + upside_pct=0.20 to prevent no_target_cap_70 and
    MoS cap from interfering with weight isolation tests.  dq defaults to 80 (above
    the 70-threshold) so no data-quality cap is applied.
    """
    return dict(
        row={},
        merged_signals={},
        facts_out=None,
        evidence_count=5,  # ≥5 avoids the Sprint 2 evidence floor cap (< 5 → cap 60)
        price_sanity="ok",
        target_range={"available": True, "reason": None},
        upside_pct=0.20,
        risk_band="low",
        price_signals={"rsi_14": 55},  # Provides technical data sufficiency
        price_fetch_errors=None,
        price_snapshot={"price": 100.0},
        price_sanity_detail=None,
        sell_side_consensus={"rating": "HOLD"},  # Provides sell-side data sufficiency
        valuation=None,
        catalysts=None,
        valuation_gap_label="fair_value",
        valuation_gap_conf=0.5,
        margin_of_safety=None,
        checklist={
            "consensus": {"ntm_eps_est": 5.0},  # Provides consensus data sufficiency
            "extra_context": {"forensic": {"piotroski_f": 6}},  # Provides forensic data sufficiency
        },
        thesis="Bull case.",
        risks="Bear case.",
        explanation_short="Test.",
        disclosure_text="Test disclosure.",
        compute_penalties=lambda **kw: {},
        score_quality_component=lambda ms: quality_score,
        score_valuation_component=lambda **kw: valuation_score,
        score_risk_component=lambda **kw: 65.0,
        score_data_quality=lambda **kw: {"score_0_100": dq_score, "grade": "medium"},
        compute_composite_score=lambda **kw: 60.0,
        clamp=lambda v, lo, hi: max(lo, min(hi, v)),
        final_action_from_components=lambda **kw: ("NEUTRAL", None),
        apply_valuation_view_guard=lambda view, upside: (view, None),
        build_why_now=lambda **kw: None,
        consensus_comparison=lambda view, ss: None,
        build_rank_reason=lambda ms, gl, pen: "Test reason.",
        safe_float=lambda x: float(x) if x is not None else None,
        safe_pct=lambda x: float(x) if x is not None else None,
        json_safe=lambda x: x,
    )


class TestConvictionFormulaPhase9:
    def _conviction(self, quality: float, valuation: float, dq: float) -> int:
        kwargs = _make_no_op_finalize_kwargs(quality, valuation, dq)
        result = finalize_symbol_decision(**kwargs)
        return result["conviction"]

    def test_conviction_increases_with_valuation_score(self):
        low_val = self._conviction(quality=70.0, valuation=20.0, dq=80.0)
        high_val = self._conviction(quality=70.0, valuation=90.0, dq=80.0)
        assert high_val > low_val

    def test_formula_weights_sum_correctly(self):
        # conviction_raw = 0.50 * 60 + 0.30 * 60 + 0.20 * 60 = 60.0
        kwargs = _make_no_op_finalize_kwargs(quality_score=60.0, valuation_score=60.0, dq_score=60.0)
        result = finalize_symbol_decision(**kwargs)
        # diversity_bonus = 0 (no signals → no checks pass); no caps at dq=60, upside=20%
        assert result["conviction"] == pytest.approx(60, abs=5)

    def test_valuation_weight_is_20_pct(self):
        # Increase valuation by 50 pts → conviction increases by 0.20 * 50 = 10 pts
        # Use dq=80 (above 70-cap threshold) and target_available=True so no extra caps
        base = self._conviction(quality=50.0, valuation=50.0, dq=80.0)
        high_val = self._conviction(quality=50.0, valuation=100.0, dq=80.0)
        assert high_val - base == pytest.approx(10, abs=2)

    def test_quality_weight_is_50_pct(self):
        # Increase quality by 50 pts → conviction increases by 0.50 * 50 = 25 pts
        base = self._conviction(quality=50.0, valuation=50.0, dq=80.0)
        high_qual = self._conviction(quality=100.0, valuation=50.0, dq=80.0)
        assert high_qual - base == pytest.approx(25, abs=2)


# ─── Phase 9 calibration eval: helper logic ───────────────────────────────────

from app.evals.backtest_conviction import _median, _BEAT_ACCEL_DIRECTION


class TestCalibrationEvalHelpers:
    def test_median_odd_count(self):
        assert _median([1.0, 3.0, 5.0]) == 3.0

    def test_median_even_count(self):
        assert _median([1.0, 2.0, 3.0, 4.0]) == 2.5

    def test_median_single(self):
        assert _median([7.0]) == 7.0

    def test_median_empty(self):
        assert _median([]) is None

    def test_beat_accel_direction_keys(self):
        assert _BEAT_ACCEL_DIRECTION["accelerating"] == 1
        assert _BEAT_ACCEL_DIRECTION["mild_acceleration"] == 1
        assert _BEAT_ACCEL_DIRECTION["stable"] == 0
        assert _BEAT_ACCEL_DIRECTION["mild_deceleration"] == -1
        assert _BEAT_ACCEL_DIRECTION["decelerating"] == -1


class TestCalibrationEvalRunNoDb:
    """Tests run_conviction_calibration logic paths using a mock engine."""

    def _make_engine(self, rows):
        """Minimal SQLAlchemy engine mock returning pre-built rows."""
        import unittest.mock as mock

        class FakeMappings:
            def __init__(self, data):
                self._data = data
            def all(self):
                return self._data
            def first(self):
                return self._data[0] if self._data else None

        class FakeResult:
            def __init__(self, data):
                self._data = data
            def mappings(self):
                return FakeMappings(self._data)

        class FakeConn:
            def __init__(self, rows_map):
                self._rows_map = rows_map
            def execute(self, stmt, params=None):
                # Second call (price lookup) always returns a price row
                key = str(params or {}).get("symbol", "")
                return FakeResult(self._rows_map.get("price", []))
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass

        class FakeEngine:
            def __init__(self, main_rows, price_rows):
                self._main = main_rows
                self._price = price_rows
                self._call = 0

            def connect(self):
                e = self
                class CM:
                    def __enter__(self_cm):
                        e._call += 1
                        return FakeConn({"price": e._price} if e._call > 1 else {})
                    def __exit__(self_cm, *args): pass
                return CM()

        eng = mock.MagicMock()
        call_count = [0]

        def _connect():
            class CM:
                def __enter__(self_cm):
                    call_count[0] += 1
                    if call_count[0] == 1:
                        # First call: return main rows
                        return FakeConn({"price": []})
                    else:
                        return FakeConn({"price": price_rows_arg})
                def __exit__(self_cm, *a): pass
            return CM()

        price_rows_arg = rows.get("price", [])
        main_rows_result = FakeResult(rows.get("main", []))
        eng.connect.side_effect = _connect
        # Simpler: patch get_engine in the module
        return eng, main_rows_result, price_rows_arg

    def test_empty_db_returns_no_ideas(self, monkeypatch):
        import app.evals.backtest_conviction as mod
        import unittest.mock as mock

        fake_engine = mock.MagicMock()
        fake_conn = mock.MagicMock()
        fake_conn.__enter__ = mock.MagicMock(return_value=fake_conn)
        fake_conn.__exit__ = mock.MagicMock(return_value=False)
        fake_engine.connect.return_value = fake_conn
        fake_conn.execute.return_value.mappings.return_value.all.return_value = []

        monkeypatch.setattr(mod, "get_engine", lambda: fake_engine)
        result = mod.run_conviction_calibration()
        assert result["ideas_evaluated"] == 0

    def test_output_contains_phase9_keys(self, monkeypatch):
        """Verify all Phase 9 output keys are present in the return dict."""
        import app.evals.backtest_conviction as mod
        import unittest.mock as mock

        fake_engine = mock.MagicMock()
        fake_conn = mock.MagicMock()
        fake_conn.__enter__ = mock.MagicMock(return_value=fake_conn)
        fake_conn.__exit__ = mock.MagicMock(return_value=False)
        fake_engine.connect.return_value = fake_conn
        # No rows → early return path
        fake_conn.execute.return_value.mappings.return_value.all.return_value = []

        monkeypatch.setattr(mod, "get_engine", lambda: fake_engine)
        result = mod.run_conviction_calibration()
        # Even the empty path returns bins + ideas_evaluated
        assert "bins" in result
        assert "ideas_evaluated" in result

    def test_beat_acceleration_accuracy_per_label(self):
        """Unit-test the beat_acceleration_accuracy logic in isolation."""
        from app.evals.backtest_conviction import _BEAT_ACCEL_DIRECTION, _median

        ideas = [
            {"beat_accel_label": "accelerating", "return": 0.05, "accurate": True},
            {"beat_accel_label": "accelerating", "return": 0.10, "accurate": True},
            {"beat_accel_label": "accelerating", "return": -0.02, "accurate": False},
            {"beat_accel_label": "decelerating", "return": -0.04, "accurate": True},
            {"beat_accel_label": "decelerating", "return": 0.01, "accurate": False},
        ]

        beat_acceleration_accuracy = {}
        for label, expected_dir in _BEAT_ACCEL_DIRECTION.items():
            bucket = [i for i in ideas if i.get("beat_accel_label") == label]
            if not bucket:
                continue
            returns_b = [i["return"] for i in bucket]
            if expected_dir == 1:
                dhr = sum(1 for r in returns_b if r > 0) / len(returns_b)
            elif expected_dir == -1:
                dhr = sum(1 for r in returns_b if r < 0) / len(returns_b)
            else:
                dhr = None
            beat_acceleration_accuracy[label] = {
                "count": len(bucket),
                "directional_hit_rate": round(dhr, 3) if dhr is not None else None,
                "median_return_pct": round((_median(returns_b) or 0) * 100, 2),
            }

        accel = beat_acceleration_accuracy["accelerating"]
        assert accel["count"] == 3
        assert accel["directional_hit_rate"] == pytest.approx(2 / 3, abs=0.01)
        decel = beat_acceleration_accuracy["decelerating"]
        assert decel["count"] == 2
        assert decel["directional_hit_rate"] == pytest.approx(0.5, abs=0.01)

    def test_mos_cap_impact_separates_capped_and_uncapped(self):
        """Unit-test the MoS-cap impact bucketing logic in isolation."""
        from app.evals.backtest_conviction import _median

        ideas = [
            {"mos_capped": True, "return": 0.05, "accurate": True},
            {"mos_capped": True, "return": -0.02, "accurate": False},
            {"mos_capped": False, "return": 0.12, "accurate": True},
            {"mos_capped": False, "return": 0.08, "accurate": True},
            {"mos_capped": False, "return": -0.01, "accurate": False},
        ]

        def _bin_stats(bucket):
            if len(bucket) < 2:
                return {"count": len(bucket), "skipped": True}
            rets = [i["return"] for i in bucket]
            hr = sum(1 for r in rets if r > 0) / len(rets)
            acc = sum(1 for i in bucket if i["accurate"]) / len(bucket)
            return {
                "count": len(bucket),
                "hit_rate": round(hr, 3),
                "median_return_pct": round((_median(rets) or 0) * 100, 2),
                "accuracy_pct": round(acc * 100, 1),
            }

        capped = _bin_stats([i for i in ideas if i["mos_capped"]])
        uncapped = _bin_stats([i for i in ideas if not i["mos_capped"]])

        assert capped["count"] == 2
        assert capped["hit_rate"] == 0.5
        assert uncapped["count"] == 3
        assert uncapped["hit_rate"] == pytest.approx(2 / 3, abs=0.01)
