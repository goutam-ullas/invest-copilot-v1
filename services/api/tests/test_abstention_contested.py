"""The soft-abstention (CONTESTED) tier: IQR<=soft publishes, soft<IQR<=hard is
contested (publish + widen), IQR>hard hard-abstains."""
from __future__ import annotations

from app.engines.expectations import abstention
from app.engines.expectations import expectations_pipeline as xp

_PRIOR = {
    "invertible": True, "sector": "Technology", "cohort_key": "tech_large",
    "_detail": {"growth_2_5": {"n": 100, "cohort_level": "sector_size"}},
}


def _agg(max_iqr: float) -> dict:
    return {
        "invertible": True,
        "fair_value": {"quantiles": {"p10": 80.0, "p50": 100.0, "p90": 130.0},
                       "mean": 103.0},
        "n_seats_used": 6,
        "posteriors": {
            "margin": {"notch_iqr": max_iqr, "n_seats": 6, "mean": 0.2, "sd": 0.05},
            "growth_y1": {"notch_iqr": 1.0, "n_seats": 6, "mean": 0.1, "sd": 0.05},
        },
    }


def _evaluate(max_iqr: float) -> dict:
    return abstention.evaluate(
        symbol="X", region="us", prior=_PRIOR, aggregate_result=_agg(max_iqr),
        seats=[{} for _ in range(6)], cal_map={}, cell_skill=None,
        leak_check=None, integrity_flags=[])


def test_low_iqr_publishes():
    d = _evaluate(2.0)
    assert d["abstain"] is False
    assert d["contested"] is False
    assert d["soft_flags"] == []


def test_soft_band_is_contested_not_abstain():
    d = _evaluate(4.0)          # 3 < 4 <= 5
    assert d["abstain"] is False
    assert d["contested"] is True
    assert "seats_contested" in d["soft_flags"]
    assert "seats_disagree" not in d["reasons"]
    det = d["triggers"]["seats_contested"]
    assert det["iqr"] == 4.0 and det["soft_threshold"] == 3.0 and det["hard_threshold"] == 5.0


def test_hard_band_abstains():
    d = _evaluate(6.0)          # > 5
    assert d["abstain"] is True
    assert d["contested"] is False
    assert "seats_disagree" in d["reasons"]


def test_boundary_at_soft_threshold_publishes():
    # exactly 3.0 is NOT > 3.0 → not even contested
    d = _evaluate(3.0)
    assert d["abstain"] is False and d["contested"] is False


def test_hard_abstain_wins_over_contested():
    # a hard reason (degenerate p50) co-occurring with a soft flag → abstain wins
    agg = _agg(4.0)
    agg["fair_value"]["quantiles"]["p50"] = 0.0   # degenerate → hard reason
    d = abstention.evaluate(symbol="X", region="us", prior=_PRIOR,
                            aggregate_result=agg, seats=[{} for _ in range(6)],
                            cal_map={}, cell_skill=None, leak_check=None,
                            integrity_flags=[])
    assert d["abstain"] is True
    assert d["contested"] is False   # contested is only meaningful when not abstaining


def test_contested_widen_widens_around_fixed_p50():
    q = {"p10": 80.0, "p50": 100.0, "p90": 130.0}
    dec = {"contested": True, "triggers": {"seats_contested": {
        "iqr": 4.0, "soft_threshold": 3.0, "hard_threshold": 5.0}}}
    w = xp._apply_contested_widen(q, dec)
    assert w["p50"] == 100.0                 # p50 fixed
    assert w["p10"] < 80.0 and w["p90"] > 130.0   # both tails widened
    # frac=0.5, factor=1.175 → p10=76.5, p90=135.25
    assert abs(w["p10"] - 76.5) < 0.01
    assert abs(w["p90"] - 135.25) < 0.01


def test_contested_widen_scales_with_iqr():
    q = {"p10": 80.0, "p50": 100.0, "p90": 130.0}
    def widen(iqr):
        dec = {"triggers": {"seats_contested": {"iqr": iqr, "soft_threshold": 3.0,
                                                "hard_threshold": 5.0}}}
        return xp._apply_contested_widen(q, dec)["p90"]
    # more disagreement → wider
    assert widen(3.5) < widen(4.5) < widen(5.0)


def test_cohort_label_readable():
    assert xp._cohort_label({"cohort_key": "Technology|sd9|gq1"}) == "large-cap Technology names"
    assert xp._cohort_label({"cohort_key": "Healthcare|sd4|gq3"}) == "mid-cap Healthcare names"
    assert xp._cohort_label({"cohort_key": "Energy|sd2"}) == "small-cap Energy names"
    assert xp._cohort_label({"cohort_key": "Consumer Electronics"}) == "comparable Consumer Electronics names"
    assert xp._cohort_label({"cohort_key": "GLOBAL|sd5"}) == "its cohort"
    assert xp._cohort_label({}) == "its cohort"
    assert xp._cohort_label(None) == "its cohort"


def test_variant_perception_never_leaks_raw_cohort_key():
    prior = {"cohort_key": "Technology|sd9|gq1"}
    # spot below the base-rate fair value → the "richer than {cohort}" branch
    prose = xp._variant_perception("AAPL", spot=300.0, p50=230.0, prior=prior, prior_dist={})
    assert "|" not in prose and "sd9" not in prose and "gq1" not in prose
    assert "large-cap Technology names" in prose
