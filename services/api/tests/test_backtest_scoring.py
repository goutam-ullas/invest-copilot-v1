"""Unit tests for the walk-forward backtest scoring primitives + a tiny
walk_forward integration test with run_engine_pit monkeypatched."""
from __future__ import annotations

import math

import pytest

from app.evals import backtest_scoring as bs


# ---------------------------------------------------------------------------
# pinball_loss — hand-computed both sides
# ---------------------------------------------------------------------------
def test_pinball_realized_above_pred():
    # tau=0.9, pred=100, realized=110 -> (110-100)*0.9 = 9.0
    assert bs.pinball_loss(0.9, 100.0, 110.0) == pytest.approx(9.0)


def test_pinball_realized_below_pred():
    # tau=0.9, pred=100, realized=90 -> (100-90)*(1-0.9) = 1.0
    assert bs.pinball_loss(0.9, 100.0, 90.0) == pytest.approx(1.0)


def test_pinball_low_tau_penalizes_over_prediction():
    # tau=0.1, pred=100, realized=90 -> (100-90)*(0.9) = 9.0
    assert bs.pinball_loss(0.1, 100.0, 90.0) == pytest.approx(9.0)
    # tau=0.1, pred=100, realized=110 -> (110-100)*0.1 = 1.0
    assert bs.pinball_loss(0.1, 100.0, 110.0) == pytest.approx(1.0)


def test_pinball_median_is_half_abs_error():
    # tau=0.5 -> loss is 0.5*|error| either side
    assert bs.pinball_loss(0.5, 100.0, 120.0) == pytest.approx(10.0)
    assert bs.pinball_loss(0.5, 100.0, 80.0) == pytest.approx(10.0)


def test_pinball_none_safe():
    assert bs.pinball_loss(None, 100.0, 110.0) is None
    assert bs.pinball_loss(0.9, None, 110.0) is None
    assert bs.pinball_loss(0.9, 100.0, None) is None


def test_avg_pinball():
    q = {"p10": 90.0, "p50": 100.0, "p90": 110.0}
    # realized 100: p10 loss=(100-90)*.1=1.0; p50=(100-100)*.5=0; p90=(110-100)*.1=1.0
    # mean = (1.0 + 0.0 + 1.0)/3
    assert bs.avg_pinball(q, 100.0) == pytest.approx(2.0 / 3.0)


def test_avg_pinball_none_safe():
    assert bs.avg_pinball(None, 100.0) is None
    assert bs.avg_pinball({"p50": 100.0}, None) is None


# ---------------------------------------------------------------------------
# piecewise_cdf — construction + flat tail rule
# ---------------------------------------------------------------------------
def test_cdf_at_quantile_points():
    cdf = bs.piecewise_cdf({"p10": 90.0, "p50": 100.0, "p90": 110.0})
    assert cdf is not None
    assert cdf(90.0) == pytest.approx(0.10)
    assert cdf(100.0) == pytest.approx(0.50)
    assert cdf(110.0) == pytest.approx(0.90)


def test_cdf_linear_between_points():
    cdf = bs.piecewise_cdf({"p10": 90.0, "p50": 100.0, "p90": 110.0})
    # midway between p10(90,.10) and p50(100,.50) at x=95 -> .30
    assert cdf(95.0) == pytest.approx(0.30)


def test_cdf_flat_tails():
    cdf = bs.piecewise_cdf({"p10": 90.0, "p50": 100.0, "p90": 110.0})
    # below smallest value -> prob of smallest point (0.10), flat
    assert cdf(50.0) == pytest.approx(0.10)
    assert cdf(-1000.0) == pytest.approx(0.10)
    # above largest value -> prob of largest point (0.90), flat
    assert cdf(200.0) == pytest.approx(0.90)
    assert cdf(1e9) == pytest.approx(0.90)


def test_cdf_degenerate_spike():
    cdf = bs.piecewise_cdf({"p10": 100.0, "p50": 100.0, "p90": 100.0})
    assert cdf is not None
    assert cdf(99.0) == 0.0
    assert cdf(100.0) == 1.0
    assert cdf(101.0) == 1.0


def test_cdf_none_on_empty():
    assert bs.piecewise_cdf(None) is None
    assert bs.piecewise_cdf({}) is None


# ---------------------------------------------------------------------------
# crps_numeric — simple + monotonicity
# ---------------------------------------------------------------------------
def test_crps_near_deterministic_small_at_median():
    # A tight (near-spike) distribution scored AT its center -> ~0 CRPS.
    q = {"p10": 99.99, "p50": 100.0, "p90": 100.01}
    crps_at = bs.crps_numeric(q, 100.0)
    assert crps_at is not None
    assert crps_at == pytest.approx(0.0, abs=0.1)


def test_crps_flat_tail_penalty_is_scaled_by_tail_prob():
    # With the documented FLAT tail rule, a p10..p90 grid has F=0.90 above p90,
    # so a realized value far above p90 accrues (0.90)^2 per unit distance in the
    # extrapolated region plus the p50->p90 ramp — deterministically LESS than the
    # raw |error| a true 0/1 step would give. Pin the exact numeric behavior so a
    # change to the tail rule is caught.
    q = {"p10": 99.99, "p50": 100.0, "p90": 100.01}
    # realized 105 -> hand/num-verified ~4.07 with the flat-tail (0.10/0.90) CDF.
    crps = bs.crps_numeric(q, 105.0)
    assert crps == pytest.approx(4.07, abs=0.1)
    assert crps < 5.0  # strictly less than a true-step |error| of 5.0


def test_crps_symmetric_on_median_is_small():
    q = {"p10": 90.0, "p50": 100.0, "p90": 110.0}
    on = bs.crps_numeric(q, 100.0)
    off = bs.crps_numeric(q, 130.0)
    assert on is not None and off is not None
    assert on >= 0.0
    assert on < off  # realized at median scores better than far away


def test_crps_monotone_in_distance_from_median():
    q = {"p10": 90.0, "p50": 100.0, "p90": 110.0}
    d0 = bs.crps_numeric(q, 100.0)
    d1 = bs.crps_numeric(q, 115.0)
    d2 = bs.crps_numeric(q, 140.0)
    assert d0 < d1 < d2


def test_crps_none_when_fewer_than_two_distinct_points():
    # single point
    assert bs.crps_numeric({"p50": 100.0}, 100.0) is None
    # all equal -> not >= 2 distinct
    assert bs.crps_numeric({"p10": 100.0, "p50": 100.0, "p90": 100.0}, 100.0) is None


def test_crps_none_when_realized_missing():
    assert bs.crps_numeric({"p10": 90.0, "p90": 110.0}, None) is None


# ---------------------------------------------------------------------------
# coverage_hit
# ---------------------------------------------------------------------------
def test_coverage_hit_inside_and_boundaries():
    assert bs.coverage_hit(90.0, 110.0, 100.0) is True
    assert bs.coverage_hit(90.0, 110.0, 90.0) is True   # lower boundary inclusive
    assert bs.coverage_hit(90.0, 110.0, 110.0) is True  # upper boundary inclusive


def test_coverage_hit_outside():
    assert bs.coverage_hit(90.0, 110.0, 89.9) is False
    assert bs.coverage_hit(90.0, 110.0, 110.1) is False


def test_coverage_hit_none_safe():
    assert bs.coverage_hit(None, 110.0, 100.0) is None
    assert bs.coverage_hit(90.0, 110.0, None) is None


# ---------------------------------------------------------------------------
# interval_score — width only inside, penalty outside
# ---------------------------------------------------------------------------
def test_interval_score_inside_is_width():
    # [90,110], realized 100, alpha 0.2 -> just width 20
    assert bs.interval_score(90.0, 110.0, 100.0, alpha=0.2) == pytest.approx(20.0)


def test_interval_score_above_adds_penalty():
    # realized 120: 20 + (2/0.2)*max(0,120-110) = 20 + 10*10 = 120
    assert bs.interval_score(90.0, 110.0, 120.0, alpha=0.2) == pytest.approx(120.0)


def test_interval_score_below_adds_penalty():
    # realized 80: 20 + (2/0.2)*max(0,90-80) = 20 + 10*10 = 120
    assert bs.interval_score(90.0, 110.0, 80.0, alpha=0.2) == pytest.approx(120.0)


def test_interval_score_none_safe():
    assert bs.interval_score(None, 110.0, 100.0) is None
    assert bs.interval_score(90.0, 110.0, None) is None


# ---------------------------------------------------------------------------
# directional_hit + signed_error_pct
# ---------------------------------------------------------------------------
def test_directional_hit_both_up():
    # median 110 > spot 100 -> implied +; realized +0.05 -> hit
    assert bs.directional_hit(110.0, 100.0, 0.05) is True


def test_directional_hit_both_down():
    assert bs.directional_hit(90.0, 100.0, -0.05) is True


def test_directional_hit_mismatch():
    assert bs.directional_hit(110.0, 100.0, -0.05) is False
    assert bs.directional_hit(90.0, 100.0, 0.05) is False


def test_directional_hit_none_safe():
    assert bs.directional_hit(None, 100.0, 0.05) is None
    assert bs.directional_hit(110.0, 0.0, 0.05) is None  # spot <= 0


def test_signed_error_pct():
    # median 110, spot 100 -> implied +0.10; realized +0.04 -> error +0.06
    assert bs.signed_error_pct(110.0, 100.0, 0.04) == pytest.approx(0.06)
    # implied -0.10; realized -0.02 -> error -0.08
    assert bs.signed_error_pct(90.0, 100.0, -0.02) == pytest.approx(-0.08)


def test_signed_error_pct_none_safe():
    assert bs.signed_error_pct(None, 100.0, 0.05) is None
    assert bs.signed_error_pct(110.0, 0.0, 0.05) is None


# ---------------------------------------------------------------------------
# walk_forward integration — run_engine_pit monkeypatched to a fixed forecast
# ---------------------------------------------------------------------------
def test_walk_forward_split_and_metrics(monkeypatch):
    from app.evals import walk_forward as wf

    # Two anchors straddling the split date; fixed invertible forecast.
    def fake_pit(symbol, anchor_date, region="us", conn=None, run_llm=False, **kw):
        return {
            "ok": True, "invertible": True, "abstained": False,
            "spot_at_anchor": 100.0,
            "fair_value": {"p10": 90.0, "p50": 105.0, "p90": 120.0},
            "realized_365d_return": 0.08,  # realized price 108
            "leakage_report": {"anchored": ["x"], "leaked": []},
        }

    monkeypatch.setattr(wf, "run_engine_pit", fake_pit)
    # neutralize DB-backed helpers so no real connection is needed
    monkeypatch.setattr(wf, "get_engine", lambda: _FakeEngine())
    monkeypatch.setattr(wf, "_trailing_12m_return", lambda *a, **k: 0.10)
    monkeypatch.setattr(wf, "_consensus_target_asof", lambda *a, **k: None)
    monkeypatch.setattr(wf, "_analyst_panel_asof", lambda *a, **k: None)
    monkeypatch.setattr(wf, "_regime_label", lambda *a, **k: None)

    report = wf.run_walk_forward(
        universe=["AAPL"],
        anchors=["2014-01-02", "2020-01-02"],  # one train, one test
        split_date="2016-01-01",
    )

    assert report["n_records"] == 2
    assert report["folds"]["train"]["n"] == 1  # 2014 anchor
    assert report["folds"]["test"]["n"] == 1   # 2020 anchor

    test_eng = report["folds"]["test"]["engine"]
    # realized price = 100*(1+0.08)=108, inside [90,120] -> coverage hit
    assert test_eng["coverage"] == pytest.approx(1.0)
    # median 105 > spot 100 -> implied up; realized +0.08 up -> dir hit
    assert test_eng["dir_hit"] == pytest.approx(1.0)
    # CRPS present and finite
    assert test_eng["crps_mean"] is not None and math.isfinite(test_eng["crps_mean"])
    # bias: implied +5% vs realized +8% -> -3pp
    assert test_eng["bias_pp"] == pytest.approx(-3.0, abs=0.01)

    # naive baseline computed on the test fold (implied 0% vs realized +8% -> up? no,
    # 0 sign vs + sign -> miss; but coverage_n counts the record)
    naive = report["folds"]["test"]["baselines"]["naive"]
    assert naive["coverage_n"] == 1
    # momentum baseline present (trailing 0.10 stubbed)
    mom = report["folds"]["test"]["baselines"]["momentum"]
    assert mom["coverage_n"] == 1


class _FakeEngine:
    """Minimal stand-in so run_walk_forward's `conn is None` path can .connect()."""
    def connect(self):
        return _FakeConn()


class _FakeConn:
    def close(self):
        pass


# ---------------------------------------------------------------------------
# PAIRED A/B — run_engine_pit forecast DEPENDS on the conditioner env flag, so
# the toggle must flow through to distinct per-arm scores.
# ---------------------------------------------------------------------------
def test_walk_forward_ab_paired(monkeypatch):
    import os
    from app.evals import walk_forward as wf

    # Fixture engine: spot 100, realized +8% -> realized price 108. When the
    # regime conditioner is ON, the median shifts from 105 toward the realized
    # (108) -> a tighter, better-centered forecast -> LOWER CRPS. When OFF, the
    # median is 105. Spot & realized are IDENTICAL across arms (a true pair).
    def fake_pit(symbol, anchor_date, region="us", conn=None, run_llm=False, **kw):
        on = os.getenv("XE_REGIME_CONDITIONER_ENABLED", "0") in ("1", "true", "yes")
        median = 108.0 if on else 105.0
        return {
            "ok": True, "invertible": True, "abstained": False,
            "spot_at_anchor": 100.0,
            "fair_value": {"p10": 95.0 if on else 90.0,
                           "p50": median,
                           "p90": 118.0 if on else 120.0},
            "realized_365d_return": 0.08,
        }

    monkeypatch.setattr(wf, "run_engine_pit", fake_pit)
    monkeypatch.setattr(wf, "get_engine", lambda: _FakeEngine())

    # (iv) env-restore probes: a pre-existing key must keep its value; a key set
    # ONLY inside an arm must be gone afterward.
    monkeypatch.setenv("XE_SECTOR_CONDITIONER_ENABLED", "preexisting_value")
    assert "XE_REGIME_CONDITIONER_ENABLED" not in os.environ
    os.environ.pop("XE_REGIME_CONDITIONER_ENABLED", None)

    report = wf.run_walk_forward_ab(
        universe=["AAPL"],
        anchors=["2014-01-02", "2020-01-02"],  # one train, one test
        split_date="2016-01-01",
    )

    # (v) train/test split still works
    assert report["n_pairs"] == 2
    assert report["folds"]["train"]["n"] == 1
    assert report["folds"]["test"]["n"] == 1

    test_fold = report["folds"]["test"]
    arm_a = test_fold["arm_a"]
    arm_b = test_fold["arm_b"]
    paired = test_fold["paired"]

    # (i) the two arms actually DIFFER (the toggle flows through)
    assert arm_a["crps_mean"] is not None and arm_b["crps_mean"] is not None
    assert arm_a["crps_mean"] != arm_b["crps_mean"]
    # arm B median (108) == realized (108) -> lower CRPS than arm A (median 105)
    assert arm_b["crps_mean"] < arm_a["crps_mean"]

    # (ii) paired ΔCRPS computed and NEGATIVE (B better)
    assert paired["mean_delta_crps"] is not None
    assert paired["mean_delta_crps"] < 0

    # (iii) n_improved / sign counts correct: 1 test pair, B strictly better
    assert paired["n_improved"] == 1
    assert paired["n_scored_crps"] == 1
    assert paired["frac_improved"] == pytest.approx(1.0)
    assert paired["sign"] == {"n_better": 1, "n_worse": 0, "n_equal": 0}

    # (iv) os.environ RESTORED after the call
    #   - the arm-only key (regime) was absent before -> absent after
    assert "XE_REGIME_CONDITIONER_ENABLED" not in os.environ
    #   - the pre-existing key kept its ORIGINAL value (not "0"/"1" from an arm)
    assert os.environ["XE_SECTOR_CONDITIONER_ENABLED"] == "preexisting_value"


def test_walk_forward_ab_env_snapshot_restore_deletes_absent_key():
    """Directly exercise the snapshot/restore helpers: a key absent before must
    be DELETED on restore even if an arm set it; a present key is restored."""
    import os
    from app.evals import walk_forward as wf

    os.environ.pop("XE_AB_PROBE_ABSENT", None)
    os.environ["XE_AB_PROBE_PRESENT"] = "orig"

    snap = wf._snapshot_env(["XE_AB_PROBE_ABSENT", "XE_AB_PROBE_PRESENT"])
    # simulate an arm mutating both
    os.environ["XE_AB_PROBE_ABSENT"] = "1"
    os.environ["XE_AB_PROBE_PRESENT"] = "mutated"

    wf._restore_env(snap)
    assert "XE_AB_PROBE_ABSENT" not in os.environ      # absent-before -> deleted
    assert os.environ["XE_AB_PROBE_PRESENT"] == "orig"  # present-before -> restored

    os.environ.pop("XE_AB_PROBE_PRESENT", None)


def test_walk_forward_ab_skips_unpaired(monkeypatch):
    """If the two arms disagree on spot/realized (not a genuine pair), the record
    is skipped and counted — never scored as a paired delta."""
    import os
    from app.evals import walk_forward as wf

    def fake_pit(symbol, anchor_date, region="us", conn=None, run_llm=False, **kw):
        on = os.getenv("XE_REGIME_CONDITIONER_ENABLED", "0") in ("1", "true", "yes")
        return {
            "ok": True, "invertible": True, "abstained": False,
            "spot_at_anchor": 110.0 if on else 100.0,  # DIFFERENT spot -> unpaired
            "fair_value": {"p10": 90.0, "p50": 105.0, "p90": 120.0},
            "realized_365d_return": 0.08,
        }

    monkeypatch.setattr(wf, "run_engine_pit", fake_pit)
    monkeypatch.setattr(wf, "get_engine", lambda: _FakeEngine())

    report = wf.run_walk_forward_ab(
        universe=["AAPL"], anchors=["2020-01-02"], split_date="2016-01-01")

    assert report["n_pairs"] == 0
    assert report["skip_reasons"].get("unpaired_spot_or_realized") == 1


# ---------------------------------------------------------------------------
# momentum_distribution — a scorable normal band (CRPS comparable to engine)
# ---------------------------------------------------------------------------
def test_momentum_distribution_has_crps():
    # spot 100, trailing +10% -> median 110; daily vol 0.02 over 365d.
    mdist = bs.momentum_distribution(100.0, 0.10, 0.02, horizon_days=365)
    assert isinstance(mdist, dict)
    assert set(mdist.keys()) == {"p10", "p50", "p90"}
    assert mdist["p50"] == pytest.approx(110.0)
    # symmetric band around the median
    assert mdist["p10"] < mdist["p50"] < mdist["p90"]
    assert (mdist["p50"] - mdist["p10"]) == pytest.approx(mdist["p90"] - mdist["p50"])

    # CRPS on it is finite + nonneg (a scorable distribution, not point-only)
    realized = 112.0
    crps = bs.crps_numeric(mdist, realized)
    assert crps is not None and math.isfinite(crps) and crps >= 0.0

    # wider trailing vol -> wider band
    narrow = bs.momentum_distribution(100.0, 0.10, 0.01, horizon_days=365)
    wide = bs.momentum_distribution(100.0, 0.10, 0.04, horizon_days=365)
    narrow_w = narrow["p90"] - narrow["p10"]
    wide_w = wide["p90"] - wide["p10"]
    assert wide_w > narrow_w

    # degenerate / missing inputs -> None (never raises)
    assert bs.momentum_distribution(None, 0.10, 0.02) is None
    assert bs.momentum_distribution(100.0, None, 0.02) is None
    assert bs.momentum_distribution(100.0, 0.10, None) is None
    assert bs.momentum_distribution(0.0, 0.10, 0.02) is None      # spot<=0
    assert bs.momentum_distribution(100.0, 0.10, -0.02) is None   # neg vol


# ---------------------------------------------------------------------------
# TUNE mode — three-way split; SELECT by validation, CONFIRM on test.
# ---------------------------------------------------------------------------
def test_run_walk_forward_tune_selects_by_validation(monkeypatch):
    """The tuner must SELECT the setting that is best on the VALIDATION fold, NOT
    the setting that looks best on TEST. We engineer a fixture where a SPECIFIC
    swept value is best on validation but a DIFFERENT value is best on test, then
    assert the validation-winner is selected and confirmed on the (untouched)
    test fold."""
    import os
    from app.evals import walk_forward as wf

    SWEEP = "XE_FV_REVERSION_WEIGHT"

    # Fold boundaries: train<2017, 2017<=val<2020, test>=2020.
    # Anchors: 2015 (train), 2018 (val), 2021 (test).
    #
    # The fixture makes the engine MEDIAN depend on BOTH the swept value AND the
    # fold, so that:
    #   * on VALIDATION (2018), value "0.2" lands the median exactly on realized
    #     (best val CRPS),
    #   * on TEST (2021), a DIFFERENT value "0.8" lands the median on realized
    #     (best test CRPS).
    # A correct tuner picks "0.2" (validation-best) and its confirmed test number
    # is "0.2"'s test score — NOT "0.8"'s better test score.
    #
    # realized is +0% (realized price == spot == 100) in every fold, so the
    # median that best fits is exactly 100.
    def fake_pit(symbol, anchor_date, region="us", conn=None, run_llm=False, **kw):
        w = float(os.getenv(SWEEP, "0.35"))
        year = anchor_date[:4]
        spot = 100.0
        if year == "2018":  # VALIDATION — w=0.2 => median 100 (perfect)
            median = 100.0 + (w - 0.2) * 200.0
        elif year == "2021":  # TEST — w=0.8 => median 100 (perfect)
            median = 100.0 + (w - 0.8) * 200.0
        else:  # TRAIN (2015) — flat, does not drive selection
            median = 100.0 + (w - 0.5) * 40.0
        return {
            "ok": True, "invertible": True, "abstained": False,
            "spot_at_anchor": spot,
            "fair_value": {"p10": median - 10.0, "p50": median, "p90": median + 10.0},
            "realized_365d_return": 0.0,  # realized price == 100
        }

    monkeypatch.setattr(wf, "run_engine_pit", fake_pit)
    monkeypatch.setattr(wf, "get_engine", lambda: _FakeEngine())
    # neutralize the as-of baseline DB reads attached on the selected test fold
    monkeypatch.setattr(wf, "_trailing_12m_return", lambda *a, **k: 0.05)
    monkeypatch.setattr(wf, "_trailing_daily_vol", lambda *a, **k: 0.02)
    monkeypatch.setattr(wf, "_consensus_target_asof", lambda *a, **k: None)
    monkeypatch.setattr(wf, "_analyst_panel_asof", lambda *a, **k: None)

    # env-restore probe: swept key absent before the call.
    os.environ.pop(SWEEP, None)

    param_grid = [{"label": f"{SWEEP}={v}", "env": {SWEEP: v}}
                  for v in ("0.2", "0.5", "0.8")]

    report = wf.run_walk_forward_tune(
        universe=["AAPL"],
        anchors=["2015-01-02", "2018-01-02", "2021-01-04"],
        param_grid=param_grid,
        train_end="2017-01-01", val_end="2020-01-01",
        objective="crps")

    # per_setting has ALL settings
    assert len(report["per_setting"]) == 3
    labels = {r["label"] for r in report["per_setting"]}
    assert labels == {f"{SWEEP}=0.2", f"{SWEEP}=0.5", f"{SWEEP}=0.8"}

    # 3-fold split boundaries: each setting has exactly 1 rec per fold
    for row in report["per_setting"]:
        assert row["n_train"] == 1  # 2015
        assert row["n_val"] == 1    # 2018
        assert row["n_test"] == 1   # 2021

    # SELECTION is by validation: w=0.2 is validation-best (median==realized)
    assert report["selected"]["label"] == f"{SWEEP}=0.2"

    # The DIAGNOSTIC test_obj shows w=0.8 is actually best on TEST — but it must
    # NOT have been selected. Confirm the confirmed number is 0.2's test score,
    # which is WORSE than 0.8's test score.
    by_label = {r["label"]: r for r in report["per_setting"]}
    test_obj_02 = by_label[f"{SWEEP}=0.2"]["test_obj"]
    test_obj_08 = by_label[f"{SWEEP}=0.8"]["test_obj"]
    assert test_obj_08 < test_obj_02  # 0.8 genuinely better on test
    # confirmed == the SELECTED (0.2) setting's test metrics, NOT 0.8's
    assert report["confirmed"]["crps_mean"] == pytest.approx(test_obj_02)
    assert report["confirmed"]["n"] == 1

    # baselines scored on the selected setting's test fold (momentum_dist present)
    assert report["baselines"] is not None
    assert "momentum_dist" in report["baselines"]
    assert report["baselines"]["momentum_dist"]["coverage_n"] == 1

    # env restored: swept key absent before -> absent after
    assert SWEEP not in os.environ


# ---------------------------------------------------------------------------
# CONVERGENCE transform + convergence tuner (the fair-value -> return re-center)
# ---------------------------------------------------------------------------
def test_converge_quantiles_identity_at_1():
    from app.evals.backtest_scoring import converge_quantiles
    q = {"p10": 140.0, "p50": 170.0, "p90": 200.0}
    assert converge_quantiles(q, 100.0, 1.0) == q          # exact identity
    # None-safe / degenerate inputs return the input unchanged
    assert converge_quantiles(q, None, 0.2) == q
    assert converge_quantiles(q, 0.0, 0.2) == q
    assert converge_quantiles(q, 100.0, None) == q
    assert converge_quantiles(None, 100.0, 0.2) is None


def test_converge_quantiles_recenters_preserving_width():
    from app.evals.backtest_scoring import converge_quantiles
    q = {"p10": 140.0, "p50": 170.0, "p90": 200.0}   # spot 100, gap +70%
    out = converge_quantiles(q, 100.0, 0.2)
    # new median = spot*(1+kappa*gap) = 100*(1+0.2*0.7) = 114
    assert out["p50"] == pytest.approx(114.0)
    # width (p90-p10) preserved (uniform shift): was 60, still 60
    assert (out["p90"] - out["p10"]) == pytest.approx(60.0)
    # every quantile shifted by the same -56
    assert out["p10"] == pytest.approx(84.0)
    assert out["p90"] == pytest.approx(144.0)
    # strong downshift clamps the low tail positive without breaking sort order
    deep = converge_quantiles({"p10": 5.0, "p50": 8.0, "p90": 300.0}, 100.0, 0.0)
    vals = [deep["p10"], deep["p50"], deep["p90"]]
    assert vals == sorted(vals)                # monotone preserved
    assert all(v > 0 for v in vals)            # positivity


def test_run_walk_forward_tune_convergence_selects_by_validation(monkeypatch):
    """Val-best kappa (0.2) differs from test-best (0.7); the tuner MUST select
    the validation-best, and call run_engine_pit ONCE per (symbol,anchor)."""
    from app.evals import walk_forward as wf

    calls = {"n": 0}

    def fake_pit(symbol, anchor_date, region="us", conn=None, run_llm=False, **kw):
        calls["n"] += 1
        # realized differs by fold: val ~ +15% price 115, test ~ +50% price 150
        if anchor_date >= "2020":
            realized = 0.50           # TEST fold -> favors kappa~0.7 (median 149)
        else:
            realized = 0.15           # TRAIN + VAL -> favors kappa~0.2 (median 114)
        return {
            "ok": True, "invertible": True, "abstained": False,
            "spot_at_anchor": 100.0,
            "fair_value": {"p10": 140.0, "p50": 170.0, "p90": 200.0},  # gap +70%
            "realized_365d_return": realized,
            "leakage_report": {"anchored": ["x"], "leaked": []},
        }

    monkeypatch.setattr(wf, "run_engine_pit", fake_pit)
    monkeypatch.setattr(wf, "get_engine", lambda: _FakeEngine())
    monkeypatch.setattr(wf, "_trailing_12m_return", lambda *a, **k: 0.10)
    monkeypatch.setattr(wf, "_trailing_daily_vol", lambda *a, **k: 0.02)
    monkeypatch.setattr(wf, "_consensus_target_asof", lambda *a, **k: None)
    monkeypatch.setattr(wf, "_analyst_panel_asof", lambda *a, **k: None)
    monkeypatch.setattr(wf, "_regime_label", lambda *a, **k: None)

    grid = [{"label": f"kappa={k}", "kappa": k} for k in (0.2, 0.5, 0.7, 1.0)]
    report = wf.run_walk_forward_tune(
        universe=["AAPL"],
        anchors=["2015-06-01", "2018-06-01", "2021-06-01"],  # train / val / test
        param_grid=grid, train_end="2017-01-01", val_end="2020-01-01",
        objective="crps", harness_param="convergence")

    # ONE engine call per (symbol, anchor) — raw quantiles reused across kappas
    assert calls["n"] == 3
    assert report["mode"] == "tune-convergence"
    # validation-best is kappa=0.2 (median 114 vs realized-price 115); the tuner
    # must pick it EVEN THOUGH kappa=0.7 is best on the test fold.
    assert report["selected"]["label"] == "kappa=0.2"
    # confirmed is the SELECTED kappa on the untouched test fold
    assert report["confirmed"] is not None and report["confirmed"]["n"] == 1
    # sanity: per_setting shows all 4 kappas
    assert len(report["per_setting"]) == 4
