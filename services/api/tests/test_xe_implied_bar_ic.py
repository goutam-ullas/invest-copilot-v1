"""The implied-bar IC audit — the properties that make its verdict believable.

Not "does the function return a dict". The things worth pinning are the ones a
later reader has to trust: that the pre-declared decision thresholds have not been
quietly re-cut, that the null control is the SAME hash the rest of the repo calls
"no signal", that the orth-IC really removes a planted factor exposure, and that
the bootstrap resamples whole anchor cohorts rather than rows (effective n = 9,
not 736 — the entire reason the intervals are as wide as they are).
"""
from __future__ import annotations

import pytest

from app.evals import assumption_formation as af
from app.evals import xe_implied_bar_ic as X


# ---------------------------------------------------------------------------
# the pre-registration must not drift
# ---------------------------------------------------------------------------

def test_decision_thresholds_are_the_pre_declared_ones():
    """These are quoted in implied-bar-ic-prereg.md §7. If they move, the verdict
    in implied-bar-ic-results.md was decided under a different rule."""
    assert X.STYLE_MAX == 0.08
    assert X.SURVIVES_MIN == 0.11
    assert X.T7_FAITHFULNESS_MIN == 0.30
    assert X.BOOT_SEED == 20260801
    assert X.N_BOOT == 10000


def test_null_control_is_the_repos_null_control():
    """A private null would let this study grade itself against a floor nothing
    else uses. It must be byte-identical to the ledger/eval hash."""
    for sym, anchor in (("AAPL", "2017-01-03"), ("NVDA", "2022-01-03"), ("T", "2025-01-02")):
        assert X._rand_for(sym, anchor) == af._rand_for(sym, anchor)
        assert -1.0 <= X._rand_for(sym, anchor) <= 1.0


# ---------------------------------------------------------------------------
# the statistic
# ---------------------------------------------------------------------------

def _panel(n_anchors=4, n=40, beta=1.0, noise=0.0):
    """A synthetic panel where the signal is EXACTLY a factor exposure: the
    outcome is driven only by the control, and the signal is a noisy copy of it.
    Raw IC should be strongly positive; orth-IC should collapse."""
    rows = []
    for a in range(n_anchors):
        for i in range(n):
            f = (i - n / 2) / n                      # the factor
            rows.append({
                "anchor": f"20{17+a}-01-02", "sym": f"S{i}",
                "val": f, "qual": f, "mom": 0.0, "logmcap": 0.0, "sector": "X",
                "sig": beta * f + noise * ((i * 37) % 11 - 5) / 10.0,
                "realized": f,                        # outcome IS the factor
            })
    return rows


def test_orth_ic_removes_a_planted_factor_exposure():
    rows = _panel()
    raw = X.ic_ladder(rows, "sig", "C0")["pooled_ic"]
    orth = X.ic_ladder(rows, "sig", "C1")["pooled_ic"]
    assert raw > 0.9, raw
    assert abs(orth) < 0.15, orth   # residual of a pure exposure is ~nothing


def test_orth_ic_keeps_a_genuinely_orthogonal_signal():
    """The control must not destroy signal that is independent of it — otherwise
    a collapse would prove nothing."""
    rows = _panel()
    for r in rows:
        r["sig"] = r["realized"]      # perfectly predictive
        r["val"] = r["qual"] = ((hash(r["sym"]) % 97) - 48) / 48.0   # unrelated control
    assert X.ic_ladder(rows, "sig", "C1")["pooled_ic"] > 0.8


def test_spearman_and_z_match_the_repo_helpers():
    from app.evals import alpha_phase_a as pa
    xs = [3.0, 1.0, 4.0, 1.0, 5.0, 9.0, 2.0, 6.0]
    ys = [2.0, 7.0, 1.0, 8.0, 2.0, 8.0, 1.0, 8.0]
    assert X._spearman(xs, ys) == pytest.approx(pa._spearman(xs, ys))
    assert X._z(xs) == pytest.approx(pa._z(xs))
    assert X._spearman([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) is None   # n < 6 -> None


# ---------------------------------------------------------------------------
# effective n
# ---------------------------------------------------------------------------

def test_bootstrap_resamples_whole_cohorts_not_rows():
    """The unit of independence is the anchor. A row bootstrap would report an
    interval roughly sqrt(n_per_anchor) too narrow and manufacture significance."""
    rows = _panel(n_anchors=6, n=30)
    b = X.bootstrap(rows, "sig", "C0", by="anchor", n_boot=200)
    assert b["n_units"] == 6            # 6 anchors, NOT 180 rows
    assert b["unit"] == "anchor"
    assert b["p5"] <= b["p50"] <= b["p95"]


def test_bootstrap_is_deterministic():
    rows = _panel(n_anchors=5, n=25)
    a = X.bootstrap(rows, "sig", "C0", n_boot=150)
    b = X.bootstrap(rows, "sig", "C0", n_boot=150)
    assert a == b


def test_sign_test_cannot_detect_a_weak_effect_at_n9():
    """Declared in the pre-registration: at n=9 the smallest attainable two-sided
    p is 0.0039 and 8-of-9 gives 0.039. Pinned so a null is never read as a
    refutation of something this test could not have detected."""
    allpos = {f"a{i}": {"n": 10, "ic": 0.1} for i in range(9)}
    assert X.sign_test(allpos)["p_two_sided"] == pytest.approx(0.0039, abs=1e-4)
    eight = dict(allpos)
    eight["a0"] = {"n": 10, "ic": -0.1}
    assert X.sign_test(eight)["p_two_sided"] == pytest.approx(0.0391, abs=1e-4)
    six = dict(allpos)
    for k in ("a0", "a1", "a2"):
        six[k] = {"n": 10, "ic": -0.1}
    assert X.sign_test(six)["p_two_sided"] > 0.4     # 6/9 proves nothing


# ---------------------------------------------------------------------------
# the verdict is mechanical
# ---------------------------------------------------------------------------

def _ic(pooled, npos=6):
    return {"C2": {"pooled_ic": pooled, "n_positive": npos, "n_anchors": 9}}


_NO_T7 = ({}, {"passes": False})


def test_verdict_style_exposure_requires_both_conditions():
    t7, faith = _NO_T7
    wide = {"p5": -0.01, "p95": 0.15}
    assert X.verdict(_ic(0.05), wide, t7, faith)["label"] == "a_style_exposure"
    # same point estimate but a CI excluding 0 is NOT (a)
    tight = {"p5": 0.02, "p95": 0.08}
    assert X.verdict(_ic(0.05), tight, t7, faith)["label"] != "a_style_exposure"


def test_verdict_positive_point_estimate_with_straddling_ci_is_not_evidence():
    """The pre-registration says this in as many words. It is the single most
    important line in the rule, so it is pinned."""
    t7, faith = _NO_T7
    straddles = {"p5": -0.02, "p95": 0.30}
    assert X.verdict(_ic(0.14, npos=8), straddles, t7, faith)["label"] != "b_logic_is_backwards"


def test_verdict_backwards_needs_magnitude_ci_and_breadth():
    t7, faith = _NO_T7
    tight = {"p5": 0.04, "p95": 0.20}
    assert X.verdict(_ic(0.14, npos=8), tight, t7, faith)["label"] == "b_logic_is_backwards"
    # breadth alone can veto it
    assert X.verdict(_ic(0.14, npos=5), tight, t7, faith)["label"] == "c_unresolved"


def test_verdict_selection_overrides_but_only_when_faithfulness_passes():
    tight = {"p5": 0.04, "p95": 0.20}
    t7 = {"panel_96": {"mean_ic": 0.13}, "survivorship_free": {"mean_ic": -0.01}}
    assert X.verdict(_ic(0.14, npos=8), tight, t7, {"passes": True})["label"] == "d_selection_artifact"
    # an unfaithful proxy carries no weight — pre-registration §6
    assert X.verdict(_ic(0.14, npos=8), tight, t7, {"passes": False})["label"] == "b_logic_is_backwards"


def test_verdict_unresolved_is_the_default_not_a_fallthrough_to_a_claim():
    t7, faith = _NO_T7
    assert X.verdict(_ic(0.095), {"p5": -0.05, "p95": 0.24}, t7, faith)["label"] == "c_unresolved"
    assert X.verdict(_ic(None), {"p5": None}, t7, faith)["label"] == "c_unresolved"


# ---------------------------------------------------------------------------
# T7
# ---------------------------------------------------------------------------

def test_bar_proxy_is_higher_for_more_expensive_names():
    recs = [{"ps": 1.0, "pe": 5.0, "evebitda": 3.0}, {"ps": 5.0, "pe": 40.0, "evebitda": 25.0},
            {"ps": 3.0, "pe": 20.0, "evebitda": 12.0}, {"ps": 0.5, "pe": 3.0, "evebitda": 2.0}]
    X._bar_proxy(recs)
    assert recs[1]["bar_proxy"] > recs[2]["bar_proxy"] > recs[0]["bar_proxy"] > recs[3]["bar_proxy"]


def test_bar_proxy_ignores_non_positive_multiples():
    """A loss-making name has a negative PE; treating it as 'cheap' would invert
    the proxy for exactly the names most likely to be expensive."""
    recs = [{"ps": 2.0, "pe": -10.0, "evebitda": 8.0}] + [
        {"ps": 1.0 + i, "pe": 10.0 + i, "evebitda": 5.0 + i} for i in range(5)]
    X._bar_proxy(recs)
    assert all(r["bar_proxy"] == r["bar_proxy"] for r in recs)   # no NaN
