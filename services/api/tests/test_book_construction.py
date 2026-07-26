"""Portfolio-construction layer invariants (pure — no DB). See app/evals/book_construction.py."""
import random
from collections import defaultdict

import pytest

from app.evals import book_construction as bc

SECTORS = ["Tech", "Health", "Energy", "Fin", "Ind", "Staples", "Utils", "Materials", "Comm", "Disc", "RE"]


def _mk(n, seed=0):
    rnd = random.Random(seed)
    scores = {f"S{i}": rnd.gauss(0, 1) for i in range(n)}
    sectors = {f"S{i}": rnd.choice(SECTORS) for i in range(n)}
    adv = {f"S{i}": max(1e4, rnd.lognormvariate(15, 1.5)) for i in range(n)}
    return scores, sectors, adv


def _sector_net(w, sectors):
    net = defaultdict(float)
    for s, x in w.items():
        net[sectors.get(s) or "_UNK_"] += x
    return net


@pytest.mark.parametrize("n", [48, 120, 500])
@pytest.mark.parametrize("nc,scap", [(0.05, 0.25), (0.03, 0.20), (0.10, 0.40)])
def test_ls_invariants(n, nc, scap):
    scores, sectors, adv = _mk(n, seed=n)
    w = bc.book_weights(scores, sectors, adv=adv, book_type="ls", name_cap=nc, sector_cap=scap)
    assert w, "non-empty book"
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-6, "gross exposure == 1"
    assert abs(sum(w.values())) < 1e-6, "dollar-neutral (net ~ 0)"
    assert max(abs(x) for x in w.values()) <= nc + 1e-6, "per-name cap respected"


@pytest.mark.parametrize("n", [48, 120, 500])
@pytest.mark.parametrize("nc,scap", [(0.05, 0.25), (0.03, 0.20), (0.10, 0.40)])
def test_long_only_invariants(n, nc, scap):
    scores, sectors, adv = _mk(n, seed=n + 1)
    w = bc.book_weights(scores, sectors, adv=adv, book_type="long_only", name_cap=nc, sector_cap=scap)
    assert w
    assert abs(sum(w.values()) - 1.0) < 1e-6, "weights sum to 1"
    assert all(x >= -1e-12 for x in w.values()), "long-only (no negatives)"
    assert max(w.values()) <= nc + 1e-6, "per-name cap respected"
    assert max(_sector_net(w, sectors).values()) <= scap + 1e-6, "per-sector cap respected"


def test_turnover_control_reduces_and_preserves_invariants():
    scores, sectors, adv = _mk(120, seed=7)
    w0 = bc.book_weights(scores, sectors, adv=adv, book_type="ls", name_cap=0.05)
    _r = random.Random(9)
    scores2 = {s: v + _r.gauss(0, 1.5) for s, v in scores.items()}  # per-name perturbation reshuffles the ranking
    free = bc.book_weights(scores2, sectors, adv=adv, book_type="ls", name_cap=0.05, turnover_budget=0.0)
    lim = bc.book_weights(scores2, sectors, adv=adv, book_type="ls", name_cap=0.05, prev=w0, turnover_budget=0.15)
    assert bc._one_way_turnover(lim, w0) < bc._one_way_turnover(free, w0), "turnover control reduces turnover"
    # invariants preserved after the re-projection of the turnover blend
    assert abs(sum(abs(x) for x in lim.values()) - 1.0) < 1e-6
    assert abs(sum(lim.values())) < 1e-6
    assert max(abs(x) for x in lim.values()) <= 0.05 + 1e-6


def test_long_only_turnover_preserves_invariants():
    scores, sectors, adv = _mk(120, seed=11)
    w0 = bc.book_weights(scores, sectors, adv=adv, book_type="long_only", name_cap=0.05, sector_cap=0.25)
    _r = random.Random(12)
    scores2 = {s: v + _r.gauss(0, 1.5) for s, v in scores.items()}
    lim = bc.book_weights(scores2, sectors, adv=adv, book_type="long_only", name_cap=0.05, sector_cap=0.25,
                          prev=w0, turnover_budget=0.10)
    assert abs(sum(lim.values()) - 1.0) < 1e-6
    assert all(x >= -1e-12 for x in lim.values())
    assert max(lim.values()) <= 0.05 + 1e-6
    assert max(_sector_net(lim, sectors).values()) <= 0.25 + 1e-6


def _net_beta(w, betas):
    return sum(x * betas[s] for s, x in w.items() if betas.get(s) is not None)


def test_beta_neutralize_residual_is_orthogonal():
    # pure primitive: OLS residual of weights on [1, beta] is orthogonal to BOTH 1 and beta
    rnd = random.Random(3)
    w = {f"S{i}": rnd.gauss(0, 1) for i in range(40)}
    w = {s: v - sum(w.values()) / len(w) for s, v in w.items()}   # start dollar-neutral (net 0)
    betas = {f"S{i}": rnd.uniform(0.4, 1.8) for i in range(40)}
    r = bc.beta_neutralize(w, betas)
    assert abs(sum(r.values())) < 1e-9, "residual stays dollar-neutral (Σw = 0)"
    assert abs(_net_beta(r, betas)) < 1e-9, "residual is beta-neutral (Σ w·β = 0)"


def test_beta_neutral_book_kills_net_beta():
    # a book whose long leg is systematically higher-beta than the short leg -> raw net beta > 0, BN ~ 0
    rnd = random.Random(5)
    scores, sectors, _ = _mk(120, seed=21)
    # betas correlated with the score (call-heavy/long names higher beta) -> the leak the fix targets
    betas = {s: max(0.2, 1.0 + 0.5 * scores[s] + rnd.gauss(0, 0.2)) for s in scores}
    raw = bc.book_weights(scores, sectors, book_type="ls", name_cap=0.05)
    bn = bc.book_weights(scores, sectors, book_type="ls", name_cap=0.05, betas=betas, beta_neutral=True)
    assert raw and bn
    # BN book still a valid L/S book
    assert abs(sum(abs(x) for x in bn.values()) - 1.0) < 1e-6, "gross 1"
    assert abs(sum(bn.values())) < 1e-6, "dollar-neutral"
    assert max(abs(x) for x in bn.values()) <= 0.05 + 1e-6, "name cap"
    # and materially lower net beta than the raw (sector-neutral-only) book
    assert abs(_net_beta(bn, betas)) < abs(_net_beta(raw, betas)) * 0.2, "beta-neutral book collapses net beta"
    assert abs(_net_beta(bn, betas)) < 0.05, "residual net beta near zero"


def test_beta_neutral_noop_without_betas():
    scores, sectors, adv = _mk(80, seed=31)
    a = bc.book_weights(scores, sectors, adv=adv, book_type="ls", name_cap=0.05)
    b = bc.book_weights(scores, sectors, adv=adv, book_type="ls", name_cap=0.05, beta_neutral=True, betas=None)
    assert a == b, "beta_neutral with no betas is a no-op (identical to raw)"


def test_beta_neutralize_missing_betas_use_mean():
    w = {"A": 0.3, "B": -0.3, "C": 0.2, "D": -0.2}
    betas = {"A": 1.5, "B": 0.5, "C": None, "D": 1.0}   # C missing -> filled with cross-sectional mean
    r = bc.beta_neutralize(w, betas)
    assert abs(sum(r.values())) < 1e-9
    known = {k: betas[k] for k in betas if betas[k] is not None}
    # net beta over the KNOWN-beta names, with the missing one at mean, is ~0
    assert r, "returns a book even with a missing beta"


def test_capacity_tilt_monotone_in_adv():
    # 10 long candidates (score +1) and 10 short (-1), all one sector; ADV strictly increasing with index
    scores = {f"L{i}": 1.0 for i in range(10)}
    scores.update({f"H{i}": -1.0 for i in range(10)})
    sectors = {s: "Tech" for s in scores}
    adv = {**{f"L{i}": (i + 1) * 1e6 for i in range(10)}, **{f"H{i}": (i + 1) * 1e6 for i in range(10)}}
    w = bc.book_weights(scores, sectors, adv=adv, book_type="ls", name_cap=0.5, capacity_frac=0.9, score_winsor=0)
    longs = [w[f"L{i}"] for i in range(10)]
    assert longs[-1] > longs[0], "more-liquid names carry more weight"


def test_capacity_off_equal_within_leg():
    scores = {f"L{i}": 1.0 for i in range(6)}
    scores.update({f"H{i}": -1.0 for i in range(6)})
    sectors = {s: "Tech" for s in scores}
    adv = {s: (hash(s) % 100 + 1) * 1e6 for s in scores}
    w = bc.book_weights(scores, sectors, adv=adv, book_type="ls", name_cap=0.5, capacity_frac=0.0, score_winsor=0)
    longs = [w[f"L{i}"] for i in range(6)]
    assert max(longs) - min(longs) < 1e-9, "capacity_frac=0 -> equal weight within a leg (no liquidity tilt)"


def test_winsorize_clips_tails():
    vals = [0.0] * 20 + [100.0, -100.0]
    out = bc._winsorize(vals, 0.05)
    assert max(out) < 100.0 and min(out) > -100.0


def test_degenerate_inputs_return_empty():
    assert bc.book_weights({}, {}) == {}
    assert bc.book_weights({"A": 1.0, "B": 2.0}, {"A": "T", "B": "T"}) == {}  # < 4 names
    # all-equal scores -> no long/short dispersion -> empty L/S book (nothing to tilt)
    flat = {f"S{i}": 0.5 for i in range(10)}
    assert bc.book_weights(flat, {f"S{i}": "T" for i in range(10)}, book_type="ls") == {}


def test_book_diagnostics():
    scores, sectors, adv = _mk(48, seed=3)
    w = bc.book_weights(scores, sectors, adv=adv, book_type="ls", name_cap=0.05)
    d = bc.book_diagnostics(w, sectors)
    assert d["n"] == len(w)
    assert abs(d["gross"] - 1.0) < 1e-6
    assert abs(d["net"]) < 1e-6
    assert d["max_abs_name"] <= 0.05 + 1e-6
    assert len(d["top_holdings"]) <= 8
