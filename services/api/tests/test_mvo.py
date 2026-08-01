# tests/test_mvo.py
"""Guards for the mean-variance construction.

The load-bearing property is not "the optimiser optimises" — it is that the MVO book and the
heuristic book satisfy the SAME constraint set. The whole Phase-2 claim is a comparison between the
two, and two constructions that quietly disagree about their own caps would make that comparison
meaningless while looking perfectly healthy.
"""
from __future__ import annotations

import numpy as np
import pytest

from app.evals import book_construction as bc
from app.evals import mvo
from app.evals.risk_model import RiskModel

pytestmark = pytest.mark.unit


def _rm(n=200, k=4, seed=5):
    rng = np.random.default_rng(seed)
    syms = [f"S{i:04d}" for i in range(n)]
    B = rng.normal(0, 1, size=(n, k))
    F = np.diag(rng.uniform(0.5, 1.5, size=k) * 1e-4)
    d = rng.uniform(0.8, 1.2, size=n) * 4e-4
    return syms, RiskModel(syms, B, F, d, [f"f{i}" for i in range(k)], n_obs=400)


def test_vectorised_waterfill_matches_the_dict_waterfill():
    """`_waterfill_np` must be the SAME operator as `book_construction._waterfill`.

    It exists only because the dict version is too slow inside a gradient loop (N~3,400 x 300 steps
    x a lambda bisection). If the two ever diverge, the MVO book is being projected onto a different
    constraint set than the heuristic book, and every TC/Sharpe comparison between them silently
    stops being like-for-like. Includes the infeasible case (cap*n <= total), where the dict version
    falls back to equal weights.
    """
    rng = np.random.default_rng(0)
    for trial in range(60):
        n = int(rng.integers(5, 120))
        s = np.abs(rng.normal(0, 1, size=n)) + 1e-6
        total = float(rng.uniform(0.1, 1.0))
        # Sample the cap RELATIVE to the largest proportional weight, so the binding region is hit
        # deliberately instead of by luck. Drawing cap ~ U(total/2n, total) as the first version did
        # left the cap slack in most trials: a water-fill with the cap DELETED passed it.
        w_max = total * s.max() / s.sum()
        cap = float(w_max * rng.uniform(0.2, 2.0)) if trial % 3 else float(total / n * 0.6)
        got = mvo._waterfill_np(s, total, cap)
        want_d = bc._waterfill({f"S{i}": float(s[i]) for i in range(n)}, total, cap)
        want = np.array([want_d.get(f"S{i}", 0.0) for i in range(n)])
        assert np.allclose(got, want, atol=1e-9), (
            f"trial {trial}: vectorised water-fill diverged (n={n}, cap={cap:.4f}, total={total:.4f}); "
            f"max diff {np.abs(got - want).max():.3e}"
        )


def test_mvo_book_satisfies_the_same_invariants_as_the_heuristic():
    """Net 0, gross 1, |w| <= name_cap — the invariants `_project_ls` guarantees."""
    syms, rm = _rm()
    rng = np.random.default_rng(2)
    scores = {s: float(v) for s, v in zip(syms, rng.normal(0, 1, size=len(syms)))}
    sectors = {s: f"SEC{i % 6}" for i, s in enumerate(syms)}

    # cap 0.008 against an average |w| of 1/200 = 0.005 -> feasible but genuinely BINDING. The first
    # version used the production 0.05, which at 200 names is ~10x the average weight and never
    # binds: deleting the cap from the water-fill left this test green.
    CAP = 0.008
    w, d = mvo.book_weights_mvo(scores, sectors, rm, name_cap=CAP, return_diagnostics=True)
    assert d["ok"], d
    vals = np.array(list(w.values()))
    assert abs(vals.sum()) < 1e-8, f"book is not dollar-neutral: net {vals.sum():.2e}"
    assert abs(np.abs(vals).sum() - 1.0) < 1e-6, f"gross is {np.abs(vals).sum():.6f}, not 1"
    assert np.abs(vals).max() <= CAP + 1e-9, f"name cap breached: {np.abs(vals).max():.6f}"
    assert (np.abs(vals) > CAP - 1e-9).sum() >= 5, "cap never bound — this test proves nothing"


def test_long_only_respects_the_sector_cap():
    syms, rm = _rm()
    rng = np.random.default_rng(4)
    scores = {s: float(v) for s, v in zip(syms, rng.normal(0, 1, size=len(syms)))}
    # 3 sectors so a 0.25 sector cap is genuinely binding (it cannot be met by 3 sectors summing to 1,
    # so this also exercises the water-fill's infeasible branch on the sector level).
    sectors = {s: f"SEC{i % 4}" for i, s in enumerate(syms)}
    w, d = mvo.book_weights_mvo(scores, sectors, rm, book_type="long_only",
                                name_cap=0.05, sector_cap=0.30, return_diagnostics=True)
    assert d["ok"], d
    vals = np.array(list(w.values()))
    assert vals.min() >= -1e-12, "long-only book has a short"
    assert abs(vals.sum() - 1.0) < 1e-6
    tot: dict = {}
    for s, x in w.items():
        tot[sectors[s]] = tot.get(sectors[s], 0.0) + x
    assert max(tot.values()) <= 0.30 + 1e-6, f"sector cap breached: {max(tot.values()):.4f}"


def test_mvo_transfers_more_alpha_than_a_tercile_sort():
    """The reason the module exists, stated as a test.

    A tercile sort discards score MAGNITUDE and zeroes the middle third; MVO keeps both, subject to
    the same caps. If this ever fails the optimiser is misconfigured — and per the plan, TC (not
    Sharpe) is the diagnostic that says so, because Sharpe can move for a dozen unrelated reasons.
    """
    syms, rm = _rm(n=300)
    rng = np.random.default_rng(6)
    scores = {s: float(v) for s, v in zip(syms, rng.normal(0, 1, size=len(syms)))}
    sectors = {s: f"SEC{i % 5}" for i, s in enumerate(syms)}

    _, d = mvo.book_weights_mvo(scores, sectors, rm, name_cap=0.05, return_diagnostics=True)
    assert d["ok"], d
    # Full MVO must reduce risk against the risk-blind book on the SAME alpha. This is the assertion
    # that catches a solver which is not solving: the earlier projected-gradient version raised vol
    # 0.039 -> 0.230 while nominally minimising it.
    assert d["vol_ann"] < d["vol_alpha_only"], (
        f"MVO vol {d['vol_ann']} did not beat risk-blind {d['vol_alpha_only']}")

    # the production construction, on the identical cross-section
    from collections import defaultdict
    bysec = defaultdict(list)
    for s, v in scores.items():
        bysec[sectors[s]].append((v, s))
    w_terc = {}
    for _s, arr in bysec.items():
        arr.sort(key=lambda x: x[0])
        k = max(1, int(len(arr) * 0.33))
        for v, sym in arr:
            w_terc[sym] = 0.0
        for v, sym in arr[-k:]:
            w_terc[sym] = 1.0 / k
        for v, sym in arr[:k]:
            w_terc[sym] = -1.0 / k
    tc_terc = RiskModel.transfer_coefficient(scores, w_terc)

    assert d["tc"] > tc_terc, f"MVO TC {d['tc']} did not beat the tercile sort's {tc_terc:.3f}"


def test_risk_weight_trades_transfer_against_volatility():
    """theta is the only dial that moves the answer, and it must move it MONOTONICALLY.

    Under a gross-1 constraint the MVO direction is Sigma^-1 alpha independently of lambda, so lambda
    is inert and a vol TARGET is not a thing this problem has. The real control is how far to lean on
    the covariance estimate: theta=0 is risk-blind (w ∝ alpha, TC ~1), theta=1 is full MVO. Raising
    theta must lower vol and lower TC — if it does not, the Woodbury solve is not being applied.

    The predecessor of this test bisected lambda against a vol target and asserted the target was
    hit. It passed on a diverging solver because the target never bound.
    """
    syms, rm = _rm(n=250)
    rng = np.random.default_rng(8)
    scores = {s: float(v) for s, v in zip(syms, rng.normal(0, 1, size=len(syms)))}
    sectors = {s: f"SEC{i % 5}" for i, s in enumerate(syms)}

    out = []
    for theta in (0.0, 0.5, 1.0):
        _, d = mvo.book_weights_mvo(scores, sectors, rm, risk_weight=theta,
                                    return_diagnostics=True)
        assert d["ok"], d
        out.append((theta, d["vol_ann"], d["tc"]))

    vols = [v for _, v, _ in out]
    tcs = [t for _, _, t in out]
    assert vols[0] > vols[1] > vols[2], f"vol not monotone in theta: {out}"
    assert tcs[0] > tcs[2], f"TC did not fall as risk aversion rose: {out}"
    assert tcs[0] > 0.99, f"theta=0 should be ~pure alpha, TC was {tcs[0]}"


def test_woodbury_matches_an_explicit_inverse():
    """The O(NK^2) identity must equal the dense solve it replaces.

    Same class of anchor as the risk model's `variance` guard: the whole point is avoiding the N x N
    matrix, so the identity that licenses that has to be checked against the thing it stands in for.
    Uses the form that never inverts F, since the risk model PSD-clips F and a zero eigenvalue is a
    legitimate output.
    """
    _, rm = _rm(n=120, k=5, seed=13)
    rng = np.random.default_rng(21)
    a = rng.normal(0, 1, size=len(rm.symbols))
    idx = np.arange(len(rm.symbols))

    for theta in (0.25, 1.0):
        d_eff = theta * rm.d + (1 - theta) * float(np.mean(rm.d))
        Sigma = theta * (rm.B @ rm.F @ rm.B.T) + np.diag(d_eff)
        want = np.linalg.solve(Sigma, a)
        got = mvo._sigma_inv_alpha(a, rm.B, rm.F, rm.d, theta)
        assert np.allclose(got, want, rtol=1e-7, atol=1e-10), (
            f"theta={theta}: Woodbury diverged from the explicit inverse, "
            f"max rel diff {np.abs(got - want).max() / np.abs(want).max():.2e}")

    # And it must survive a SINGULAR F, which the risk model's PSD clip produces routinely.
    F_sing = rm.F.copy(); F_sing[0, 0] = 0.0; F_sing[:, 0] = 0.0; F_sing[0, :] = 0.0
    got = mvo._sigma_inv_alpha(a, rm.B, F_sing, rm.d, 1.0)
    assert np.isfinite(got).all(), "singular F produced non-finite weights"


def test_universe_is_intersected_before_weighting():
    """Scoring on names the risk model cannot price leaves a net bet in a 'neutral' book.

    Measured at +0.16 to +0.55 net market exposure on the live panel before this was handled, on a
    construction that is dollar-neutral BY ARITHMETIC. The optimiser must intersect first and report
    what it dropped.
    """
    syms, rm = _rm(n=150)
    rng = np.random.default_rng(9)
    scores = {s: float(v) for s, v in zip(syms, rng.normal(0, 1, size=len(syms)))}
    scores.update({f"GHOST{i}": 5.0 for i in range(25)})     # unpriceable, all strongly positive
    sectors = {s: "SEC0" for s in scores}

    w, d = mvo.book_weights_mvo(scores, sectors, rm, return_diagnostics=True)
    assert d["n_uncovered"] == 25 and d["n_priced"] == 150
    assert not any(k.startswith("GHOST") for k in w), "unpriceable name received a weight"
    assert abs(sum(w.values())) < 1e-8, "book left with a net bet after dropping uncovered names"


def test_ls_book_is_sector_neutral():
    """Each sector must net to ~0, as `book_construction._ls_book` guarantees for the heuristic.

    The water-fill projection is not a Euclidean projection, so a single pass can leave the book off
    neutrality; the optimiser alternates demean and project. Without this guard a sector BET could
    show up as a construction gain in the TC/Sharpe comparison, which is precisely the confound the
    comparison exists to avoid.
    """
    syms, rm = _rm(n=300)
    rng = np.random.default_rng(31)
    # a score that is deliberately sector-tilted, so an un-neutralised book would net hard by sector
    sectors = {s: f"SEC{i % 5}" for i, s in enumerate(syms)}
    scores = {s: float(rng.normal(0, 1) + 2.0 * (i % 5)) for i, s in enumerate(syms)}

    w, d = mvo.book_weights_mvo(scores, sectors, rm, return_diagnostics=True)
    assert d["ok"], d
    tot: dict = {}
    for s, x in w.items():
        tot[sectors[s]] = tot.get(sectors[s], 0.0) + x
    worst = max(abs(v) for v in tot.values())
    # 1e-6, not 0.02. The demean<->project loop drives this to EXACTLY zero; a single projection pass
    # leaves 0.006-0.013 depending on sector balance and cap tightness. A 0.02 threshold passed with
    # the loop deleted, i.e. it measured nothing.
    assert worst < 1e-6, f"sector net exposure {worst:.6f} — book is not sector-neutral: {tot}"


def test_turnover_budget_is_enforced():
    """The MVO book must be charged the SAME transition rule as the heuristic one.

    `book_weights` blends linearly toward the previous book at `turnover_budget`. If MVO were allowed
    to rebalance freely, its extra TC would be bought with turnover the comparison never charges it
    for — a cost-model difference wearing a construction-gain costume.
    """
    syms, rm = _rm(n=250)
    rng = np.random.default_rng(33)
    sectors = {s: f"SEC{i % 5}" for i, s in enumerate(syms)}
    prev, _ = mvo.book_weights_mvo(
        {s: float(v) for s, v in zip(syms, rng.normal(0, 1, size=len(syms)))},
        sectors, rm, return_diagnostics=True)
    # a fully independent score draw, so the unconstrained rebalance is large
    scores = {s: float(v) for s, v in zip(syms, rng.normal(0, 1, size=len(syms)))}

    BUDGET = 0.10
    w, d = mvo.book_weights_mvo(scores, sectors, rm, prev=prev, turnover_budget=BUDGET,
                                return_diagnostics=True)
    assert d["ok"] and d.get("turnover_pre_blend") is not None
    assert d["turnover_pre_blend"] > BUDGET, (
        f"unconstrained turnover {d['turnover_pre_blend']} did not exceed the budget — "
        "this test proves nothing")
    realised = 0.5 * sum(abs(w.get(s, 0.0) - prev.get(s, 0.0)) for s in set(w) | set(prev))
    # the re-projection after blending can nudge it, so allow a small overshoot but not a free pass
    assert realised <= BUDGET * 1.35, f"realised turnover {realised:.4f} vs budget {BUDGET}"
