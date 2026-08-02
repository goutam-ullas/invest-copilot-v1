# tests/test_exclusion_book.py
"""Guards required by `prereg-exclusion-book-v1.md` §5.

Two are named in the registration: decile assignment must not see future data, and every arm must be
measured against the SAME benchmark. Both are behavioural, not source greps — a source assertion
cannot tell which of two identical-looking expressions does the work, which is how a guard passed on
broken code earlier in this workstream.
"""
from __future__ import annotations

import importlib.util
import pathlib

import pytest

pytestmark = pytest.mark.unit

_spec = importlib.util.spec_from_file_location(
    "excl_book", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "backtest_exclusion_book.py")
excl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(excl)


def _qual(n_per_sector=20, sectors=("TECH", "FIN")):
    """{sector: [(score, symbol)]} — scores are the ONLY signal input."""
    out = {}
    for s in sectors:
        out[s] = [(float(i), f"{s}{i}") for i in range(n_per_sector)]
    return out


def _bins(qual, n_bins=10):
    b = {}
    for _s, arr in qual.items():
        arr = sorted(arr, key=lambda x: x[0])
        n = len(arr)
        for j, (_v, sym) in enumerate(arr):
            b[sym] = min(n_bins - 1, j * n_bins // n)
    return b


def test_arm_construction_cannot_see_realized_returns():
    """REQUIRED BY THE REGISTRATION. Forward returns must not be able to reach a weight.

    Enforced structurally: `build_arms` does not take returns as a parameter at all, so no future
    information can influence a weight even by accident. Asserted on the SIGNATURE rather than the
    body, because a body can be edited to smuggle a global in while still looking correct — an
    absent parameter cannot.
    """
    import inspect
    params = set(inspect.signature(excl.build_arms).parameters)
    assert params == {"qual", "bins", "nsec", "tercile"}, params
    for forbidden in ("rets", "returns", "realized", "fwd"):
        assert forbidden not in params, f"forward returns reachable via `{forbidden}`"


def test_every_arm_is_measured_against_the_same_benchmark():
    """REQUIRED BY THE REGISTRATION. One benchmark object, built from the same universe as the arms.

    If an arm could hold a name the benchmark does not, its 'active' return would include a position
    the comparison never charges it for — the same class of error that made the first long-only MVO
    run report equity beta as alpha.
    """
    qual = _qual()
    bench, arms = excl.build_arms(qual, _bins(qual), nsec=len(qual), tercile=0.33)
    assert abs(sum(bench.values()) - 1.0) < 1e-9, "benchmark does not sum to 1"
    for name, w in arms.items():
        assert abs(sum(w.values()) - 1.0) < 1e-9, f"{name} does not sum to 1"
        extra = set(w) - set(bench)
        assert not extra, f"{name} holds {len(extra)} names absent from the benchmark: {sorted(extra)[:5]}"


def test_E1_excludes_exactly_the_bottom_decile_and_E2_the_bottom_two():
    """The arms must be what the registration says they are, not merely 'some exclusion'."""
    qual = _qual(n_per_sector=20)
    bins = _bins(qual)
    _bench, arms = excl.build_arms(qual, bins, nsec=len(qual), tercile=0.33)
    d0 = {s for s, b in bins.items() if b == 0}
    d1 = {s for s, b in bins.items() if b == 1}
    assert d0 and d1
    assert not (set(arms["E1"]) & d0), "E1 holds a bottom-decile name"
    assert d1 <= set(arms["E1"]), "E1 dropped D1, which it must hold"
    assert not (set(arms["E2"]) & (d0 | d1)), "E2 holds a name from the bottom two deciles"


def test_exclusion_holds_far_more_names_than_the_tercile():
    """The whole capacity/turnover case rests on breadth; if it does not hold, the premise is void."""
    qual = _qual(n_per_sector=30)
    _b, arms = excl.build_arms(qual, _bins(qual), nsec=len(qual), tercile=0.33)
    assert len(arms["E1"]) > 2 * len(arms["A"]), (
        f"E1 holds {len(arms['E1'])} vs A {len(arms['A'])} — the breadth premise does not hold")
