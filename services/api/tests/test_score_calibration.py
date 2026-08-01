# tests/test_score_calibration.py
"""Guards for the walk-forward score→expected-return calibrator.

Two of these are REQUIRED BY THE PRE-REGISTRATION (`prereg-score-calibration-v1.md` §5): a guard that
fails if the calibrator can see its own anchor, and a guard that fails if the minimum prior-anchor
floor is removed. Lookahead here would not produce a subtly optimistic backtest — it would produce an
arbitrarily good one, because the calibrator would be fitting the very returns it is about to be
scored on.

Every guard is sabotage-tested. In 2A/2B, 7 of 15 guards initially passed on deliberately broken code
because the fixture never made the constraint binding, so each test below is built to put the
estimator somewhere the property it asserts is actually load-bearing.
"""
from __future__ import annotations

import numpy as np
import pytest

from app.evals import score_calibration as sc
from app.evals.score_calibration import Calibrator, assign_bins, bin_excess_returns

pytestmark = pytest.mark.unit


def _anchors(n, start=2005):
    return [f"{start + i // 12}-{i % 12 + 1:02d}-02" for i in range(n)]


def test_calibrator_cannot_see_its_own_anchor():
    """PIT: `a < anchor`, never `<=`. Required by the pre-registration.

    Constructed so lookahead is UNMISSABLE: every prior anchor says the bin is worth -1.0, and the
    anchor itself says +99.0. A calibrator obeying the PIT rule returns ~-1.0. One that includes its
    own anchor returns something dragged toward +99. There is no tolerance band in which both pass.
    """
    c = Calibrator(min_prior=10)
    ancs = _anchors(40)
    for a in ancs[:-1]:
        c.observe(a, {0: -1.0, 9: -1.0})
    target = ancs[-1]
    c.observe(target, {0: 99.0, 9: 99.0})

    ev = c.fit_walk_forward(target)
    assert ev is not None
    assert ev[0] < 0.0, f"calibrator saw its own anchor: bin 0 fitted at {ev[0]:.3f}, expected ~-1"
    assert ev[9] < 0.0, f"calibrator saw its own anchor: bin 9 fitted at {ev[9]:.3f}, expected ~-1"

    # and the source must not contain the permissive comparison at all
    import inspect
    src = inspect.getsource(Calibrator.fit_walk_forward)
    assert "a < anchor" in src, "PIT filter missing"
    assert "a <= anchor" not in src, "calibrator admits its own anchor — lookahead"


def test_minimum_prior_anchor_floor_is_enforced():
    """Required by the pre-registration. Below the floor the calibrator must REFUSE, not guess.

    Returning None forces the caller to fall back to the raw score explicitly. A weak map returned
    silently would let three anchors of noise size a book — and it would look like a working
    calibration, because a bin mean always returns a number.
    """
    c = Calibrator(min_prior=36)
    ancs = _anchors(40)
    for a in ancs[:35]:
        c.observe(a, {0: -0.01, 9: 0.01})
    assert c.fit_walk_forward(ancs[35]) is None, "calibrated on 35 anchors with a floor of 36"
    c.observe(ancs[35], {0: -0.01, 9: 0.01})
    assert c.fit_walk_forward(ancs[36]) is not None, "refused at exactly the floor"


def test_thin_bins_are_shrunk_toward_the_pooled_mean():
    """A bin seen twice must not be trusted like a bin seen 200 times.

    Without shrinkage the optimiser sizes positions on a two-observation mean. The guard checks the
    thin bin lands strictly BETWEEN its own raw mean and the pooled mean — i.e. that shrinkage both
    happened and did not overshoot into ignoring the bin entirely.
    """
    c = Calibrator(min_prior=10, shrink_k=24)
    ancs = _anchors(120)
    for a in ancs:
        c.observe(a, {0: -0.01, 9: 0.01})
    for a in ancs[:2]:                      # bin 5 observed only twice, at an extreme value
        c.observe(a, {0: -0.01, 9: 0.01, 5: 0.50})

    ev = c.fit_walk_forward(ancs[-1])
    assert ev is not None
    pooled = np.mean([-0.01] * 119 + [0.01] * 119 + [0.50] * 2)
    assert min(pooled, 0.50) < ev[5] < max(pooled, 0.50), (
        f"thin bin not shrunk: raw 0.50, pooled {pooled:.4f}, fitted {ev[5]:.4f}")
    assert ev[5] < 0.30, f"shrinkage too weak: {ev[5]:.4f} still near the raw 0.50"


def test_bins_are_within_sector_and_thin_sectors_dropped():
    """The book is sector-neutral, so the calibration must be too.

    A sector with fewer names than bins is dropped rather than collapsed: spreading 4 names over 10
    bins yields bin means from single observations, which the shrinkage would then propagate as if
    they were estimates.
    """
    scores = {f"BIG{i}": float(i) for i in range(50)}
    scores.update({f"TINY{i}": float(i) for i in range(4)})
    sectors = {s: ("TINY" if s.startswith("TINY") else "BIG") for s in scores}

    bins = assign_bins(scores, sectors, n_bins=10)
    assert not any(k.startswith("TINY") for k in bins), "4-name sector was binned into 10 buckets"
    assert len(bins) == 50
    assert bins["BIG49"] == 9 and bins["BIG0"] == 0

    # within-sector: two sectors with opposite raw score ranges must both span all bins
    sc2 = {f"A{i}": float(i) for i in range(20)}
    sc2.update({f"B{i}": float(i) + 1000.0 for i in range(20)})
    se2 = {s: s[0] for s in sc2}
    b2 = assign_bins(sc2, se2, n_bins=10)
    assert {b2[f"A{i}"] for i in range(20)} == set(range(10)), "sector A did not span the bins"
    assert {b2[f"B{i}"] for i in range(20)} == set(range(10)), "sector B did not span the bins"


def test_bin_excess_returns_are_sector_demeaned():
    """Otherwise the calibrator learns SECTOR ROTATION, not the score's own information.

    Built so the confound dominates: sector HOT returns +10% across the board and COLD -10%, with the
    score carrying NO information inside either. Sector-demeaned bin means must be ~0. Raw means would
    inherit whichever sector happened to populate each bin.

    The sectors are deliberately UNEQUAL in size (30 vs 20). An equal-sized fixture puts one HOT and
    one COLD name in every bin, so the confound cancels to zero on its own and the test passes with
    the demean DELETED — which is what the first version of this test did.
    """
    scores, sectors, rets = {}, {}, {}
    for i in range(30):
        scores[f"H{i}"] = float(i); sectors[f"H{i}"] = "HOT"; rets[f"H{i}"] = 0.10
    for i in range(20):
        scores[f"C{i}"] = float(i); sectors[f"C{i}"] = "COLD"; rets[f"C{i}"] = -0.10
    bins = assign_bins(scores, sectors, n_bins=10)
    out = bin_excess_returns(bins, rets, sectors)
    assert out, "no bins produced"
    worst = max(abs(v) for v in out.values())
    assert worst < 1e-9, f"bin means carry the sector effect (max |mean| = {worst:.4f}): {out}"
    # confirm the fixture is actually unbalanced, i.e. the raw (undemeaned) means would NOT be zero
    raw = {}
    for sym, b in bins.items():
        raw.setdefault(b, []).append(rets[sym])
    assert max(abs(sum(v) / len(v)) for v in raw.values()) > 0.01, (
        "fixture is balanced — the sector effect cancels and this test proves nothing")


def test_shape_stability_detects_a_sign_flip():
    """A calibrator whose fitted shape flips between halves is tracking noise, not a mapping.

    Pre-registered as a distrust condition for a PASS, so the detector itself has to work. Reported
    rather than gated — the gate is the registration's declared bar.
    """
    c = Calibrator(min_prior=10)
    ancs = _anchors(80)
    up = {0: -0.02, 3: -0.01, 6: +0.01, 9: +0.02}
    down = {b: -v for b, v in up.items()}
    for a in ancs[:40]:
        c.observe(a, up)
    for a in ancs[40:]:
        c.observe(a, down)                          # shape inverts in the second half
    st = c.shape_stability()
    assert st["ok"], st
    assert st["corr_first_vs_second_half"] < -0.9, f"sign flip not detected: {st}"
    assert st["sign_flips"] == 4, f"expected every bin to flip: {st}"

    # and a STABLE calibrator must not trip it
    c2 = Calibrator(min_prior=10)
    for a in ancs:
        c2.observe(a, up)
    st2 = c2.shape_stability()
    assert st2["corr_first_vs_second_half"] > 0.9 and st2["sign_flips"] == 0, st2
