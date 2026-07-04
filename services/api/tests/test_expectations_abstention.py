# tests/test_expectations_abstention.py
"""PR-3.4 — the first-class abstention gate (abstention.evaluate).

Asserts each trigger fires on its condition and a clean case publishes:
  1. sparse cohort (n<30 / global fallback)
  2. seats disagree wildly (notch IQR over threshold)
  3. sector not FCF-invertible (prior not invertible)
  4. trailing per-cell skill < naive (mature cell below floor)
  5. integrity flag (leak-check abstain / degenerate distribution)
"""
from __future__ import annotations

from app.engines.expectations import abstention as AB


def _good_prior():
    return {"ok": True, "invertible": True, "symbol": "T",
            "sector": "Technology", "cohort_key": "Technology|d5|q4",
            "no_cohort": False,
            "_detail": {"growth_2_5": {"cohort_level": "sector_size", "n": 120}}}


def _good_agg(iqr=0.0):
    return {"ok": True, "invertible": True,
            "fair_value": {"quantiles": {"p10": 80, "p50": 100, "p90": 130}},
            "n_seats_used": 4,
            "posteriors": {"growth_2_5": {"notch_iqr": iqr, "n_seats": 3}}}


# ── clean case publishes ────────────────────────────────────────────────────

def test_clean_case_publishes():
    d = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                    aggregate_result=_good_agg(), seats=[{}]*4)
    assert d["abstain"] is False
    assert d["reasons"] == []


# ── 3. sector not invertible ────────────────────────────────────────────────

def test_prior_not_invertible_abstains():
    d = AB.evaluate(symbol="JPM", region="us",
                    prior={"invertible": False,
                           "reason": "sector_not_fcf_invertible"},
                    aggregate_result={})
    assert d["abstain"] is True
    assert any("sector_not_fcf_invertible" in r for r in d["reasons"])
    assert "sector_not_invertible" in d["triggers"]


# ── 1. sparse cohort ────────────────────────────────────────────────────────

def test_sparse_cohort_global_fallback_abstains():
    prior = _good_prior()
    prior["_detail"]["growth_2_5"]["cohort_level"] = "global"
    d = AB.evaluate(symbol="T", region="us", prior=prior,
                    aggregate_result=_good_agg(), seats=[{}]*4)
    assert d["abstain"] is True
    assert "sparse_cohort" in d["reasons"]


def test_no_cohort_abstains():
    prior = _good_prior()
    prior["no_cohort"] = True
    d = AB.evaluate(symbol="T", region="us", prior=prior,
                    aggregate_result=_good_agg(), seats=[{}]*4)
    assert d["abstain"] is True
    assert d["triggers"]["sparse_cohort"]["reason"] == "no_cohort"


def test_cohort_n_below_floor_abstains():
    prior = _good_prior()
    prior["_detail"]["growth_2_5"]["n"] = 12  # < 30
    d = AB.evaluate(symbol="T", region="us", prior=prior,
                    aggregate_result=_good_agg(), seats=[{}]*4)
    assert d["abstain"] is True
    assert "sparse_cohort" in d["reasons"]


def test_cohort_low_confidence_publishes_by_default(monkeypatch):
    """A cohort that merely FLAGGED low_confidence (fell back one level) but still
    clears the n floor is a valid, wider base rate — it must PUBLISH by default,
    not abstain. Abstaining on every fallback abstained on ~100% of names (every
    mega-cap falls back at least one level) and starved the burn-in ledger."""
    monkeypatch.delenv("XE_ABSTAIN_ON_LOW_CONFIDENCE", raising=False)
    prior = _good_prior()  # n=120, comfortably above the floor
    prior["_detail"]["growth_2_5"]["low_confidence"] = True
    prior["_detail"]["growth_2_5"]["fell_back"] = True
    d = AB.evaluate(symbol="T", region="us", prior=prior,
                    aggregate_result=_good_agg(), seats=[{}]*4)
    assert d["abstain"] is False
    assert d["reasons"] == []


def test_cohort_low_confidence_abstains_when_flag_on(monkeypatch):
    """The low_confidence trigger is retained as a tunable — with
    XE_ABSTAIN_ON_LOW_CONFIDENCE=1 it fires on a fallback cohort (finding-B
    mechanism, off by default)."""
    monkeypatch.setenv("XE_ABSTAIN_ON_LOW_CONFIDENCE", "1")
    prior = _good_prior()
    prior["_detail"]["growth_2_5"]["low_confidence"] = True
    prior["_detail"]["growth_2_5"]["fell_back"] = True
    d = AB.evaluate(symbol="T", region="us", prior=prior,
                    aggregate_result=_good_agg(), seats=[{}]*4)
    assert d["abstain"] is True
    assert "sparse_cohort" in d["reasons"]
    assert d["triggers"]["sparse_cohort"]["reason"] == "cohort_low_confidence"


# ── 2. seats disagree wildly ────────────────────────────────────────────────

def test_seats_disagree_abstains():
    # Soft band (3 < IQR <= 5) is now CONTESTED — publish a widened, low-conviction
    # read rather than a blank abstention. Only IQR > hard threshold (5) abstains.
    d = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                    aggregate_result=_good_agg(iqr=4.0), seats=[{}]*4)
    assert d["abstain"] is False
    assert d["contested"] is True
    assert "seats_contested" in d["soft_flags"]

    d_hard = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                         aggregate_result=_good_agg(iqr=6.0), seats=[{}]*4)
    assert d_hard["abstain"] is True
    assert "seats_disagree" in d_hard["reasons"]


def test_low_iqr_does_not_trigger_disagreement():
    d = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                    aggregate_result=_good_agg(iqr=1.0), seats=[{}]*4)
    assert "seats_disagree" not in d["reasons"]


# ── too few seats ───────────────────────────────────────────────────────────

def test_too_few_seats_abstains():
    agg = _good_agg()
    agg["n_seats_used"] = 1
    d = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                    aggregate_result=agg, seats=[{}])
    assert d["abstain"] is True
    assert "too_few_seats" in d["reasons"]


# ── 4. below-naive skill ────────────────────────────────────────────────────

def test_below_naive_skill_abstains():
    cell_skill = {"expectations_engine:v1": {"skill": 0.42, "n_resolved": 60}}
    d = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                    aggregate_result=_good_agg(), seats=[{}]*4,
                    cell_skill=cell_skill)
    assert d["abstain"] is True
    assert "below_naive_skill" in d["reasons"]


def test_below_naive_skill_immature_does_not_trigger():
    cell_skill = {"expectations_engine:v1": {"skill": 0.42, "n_resolved": 5}}
    d = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                    aggregate_result=_good_agg(), seats=[{}]*4,
                    cell_skill=cell_skill)
    assert "below_naive_skill" not in d["reasons"]  # n<30 → don't trust it


# ── 5. integrity flags ──────────────────────────────────────────────────────

def test_leak_check_abstain_flag():
    d = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                    aggregate_result=_good_agg(), seats=[{}]*4,
                    leak_check={"abstain_recommended": True})
    assert d["abstain"] is True
    assert any("pack_leak_abstain" in r for r in d["reasons"])


def test_degenerate_distribution_abstains():
    agg = _good_agg()
    agg["fair_value"]["quantiles"] = {"p10": 100, "p50": 100, "p90": 100.05}
    d = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                    aggregate_result=agg, seats=[{}]*4)
    assert d["abstain"] is True
    assert any("collapsed_band" in r for r in d["reasons"])


def test_integrity_flag_passthrough():
    d = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                    aggregate_result=_good_agg(), seats=[{}]*4,
                    integrity_flags=["anchor_collapse"])
    assert d["abstain"] is True
    assert any("anchor_collapse" in r for r in d["reasons"])


def test_regret_key_present():
    d = AB.evaluate(symbol="NVDA", region="us", prior=_good_prior(),
                    aggregate_result=_good_agg(), seats=[{}]*4)
    assert d["regret_key"].startswith("NVDA|us|Technology")


def test_clean_case_gate_error_false():
    d = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                    aggregate_result=_good_agg(), seats=[{}]*4)
    assert d["gate_error"] is False


def test_gate_error_flagged_distinctly(monkeypatch):
    """An exception inside evaluate must abstain AND set gate_error=True so a
    code bug doesn't hide as a legitimate calibrated abstention."""
    # force _cohort_is_sparse to raise by passing a prior whose _detail is a
    # non-dict (the helper will still run; instead monkeypatch it to raise)
    def _boom(prior):
        raise RuntimeError("boom")
    monkeypatch.setattr(AB, "_cohort_is_sparse", _boom)
    d = AB.evaluate(symbol="T", region="us", prior=_good_prior(),
                    aggregate_result=_good_agg(), seats=[{}]*4)
    assert d["abstain"] is True
    assert d["gate_error"] is True
    assert "evaluate_error" in d["reasons"]
