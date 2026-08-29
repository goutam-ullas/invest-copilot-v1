"""A judgement is an input to a recomputation, never an output.

The seat states notches; the same solve runs again against the same spot. So a
judged point is price-consistent by construction — the layer chooses WHICH
member of the price-consistent set to argue for, and cannot invent one off the
curve or move the curve.

Two things these tests pin down, both found by measuring rather than reasoning:

  * Membership is PRICE REPRODUCTION, not membership of the published range. A
    +4 notch on MSFT re-solves to 23.2% and reproduces $505.66 against a $505.43
    spot, yet sits outside the published 15.2-19.3% range because that range
    freezes lam and T at the prior-only solve. Testing against the range would
    file legitimate judgements as disagreements and contaminate R3.

  * The clip must BISECT. A single KAPPA/frac scaling left mstar at 0.87x span
    while reporting the cap had bound — displacement is not linear in notch
    magnitude, and a cap that reports success without binding is worse than no
    cap.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import resolve_expectations as rx


def _inv(cagr, *, spot=100.0, price_check=None, margin=0.30, ok=True,
         invertible=True, rng=(0.10, 0.20)):
    return {
        "ok": ok, "invertible": invertible, "symbol": "T", "spot": spot,
        "sector": "Technology",
        "implied": {"implied_5y_cagr": cagr, "terminal_margin": margin},
        "frontier": {"cagr_range": list(rng)},
        "solve": {"price_check": spot if price_check is None else price_check},
        "required_path": [{"year": 1, "revenue": 100.0}],
        "prior_notches_applied": {},
    }


def _patch(monkeypatch, seq):
    """`seq` is a list of results returned in call order."""
    calls = {"n": 0}

    class _M:
        @staticmethod
        def invert_expectations(*a, **k):
            i = min(calls["n"], len(seq) - 1)
            calls["n"] += 1
            r = seq[i]
            return r(k) if callable(r) else r

        @staticmethod
        def kernel_id(*a, **k):
            return "k1"

    import sys
    monkeypatch.setitem(
        sys.modules, "app.engines.expectations.expectations_inversion", _M)
    return calls


def test_no_notches_means_no_displacement(monkeypatch):
    _patch(monkeypatch, [_inv(0.15)])
    r = rx.resolve("T", None, conn=object())
    assert r["displacement_pp"] == 0.0
    assert r["displacement_frac_of_span"] == 0.0
    assert r["notches_applied"] == {}
    assert r["clipped_to_kappa"] is False


def test_a_judged_point_reports_its_distance_from_the_prior(monkeypatch):
    # span 10pp; judged 0.17 vs prior 0.15 -> 2pp -> 0.2x span (under kappa)
    _patch(monkeypatch, [_inv(0.15), _inv(0.17)])
    r = rx.resolve("T", {"g0": 2}, conn=object())
    assert r["displacement_pp"] == pytest.approx(2.0, abs=0.01)
    assert r["displacement_frac_of_span"] == pytest.approx(0.2, abs=0.001)
    assert r["clipped_to_kappa"] is False


def test_membership_is_price_reproduction_not_range_membership(monkeypatch):
    """The judged point sits OUTSIDE the published range and is still a valid
    price-consistent answer, because the range froze lam and T."""
    _patch(monkeypatch, [_inv(0.15), _inv(0.28, price_check=100.2)])
    r = rx.resolve("T", {"g0": 4}, position="off_frontier", conn=object())
    lo, hi = 0.10, 0.20
    assert not (lo <= r["judged_cagr"] <= hi), "fixture must sit outside the range"
    assert r["price_consistent"] is True


def test_a_point_that_stops_reproducing_the_price_is_flagged(monkeypatch):
    _patch(monkeypatch, [_inv(0.15), _inv(0.28, price_check=140.0)])
    r = rx.resolve("T", {"g0": 4}, position="off_frontier", conn=object())
    assert r["price_consistent"] is False


# --- the clip -------------------------------------------------------------

def test_an_on_frontier_selection_over_kappa_is_clipped_until_it_binds(monkeypatch):
    """The fixture is deliberately NON-LINEAR in the notch — sqrt-shaped, and
    saturating, which is what the real solve does (measured: g0 notches of -2,
    -3, -4 and -6 on MSFT all land on the same point).

    A LINEAR fixture makes this test vacuous: one KAPPA/frac pass lands exactly
    on target, so a single-pass clip passes too. That is the bug the bisection
    exists to fix, so the fixture has to be able to expose it."""
    import math
    prior = 0.15

    def by_scale(kwargs):
        n = (kwargs.get("prior_notches") or {}).get("g0", 0.0)
        # concave + saturating: halving the notch removes far less than half
        # the displacement, so a proportional single pass overshoots.
        return _inv(prior + 0.12 * math.sqrt(max(0.0, n) / 10.0))

    _patch(monkeypatch, [_inv(prior)] + [by_scale] * 60)
    r = rx.resolve("T", {"g0": 10}, conn=object())    # 10 -> +0.12 -> 1.2x span
    assert r["clipped_to_kappa"] is True
    assert r["displacement_frac_of_span"] <= rx.KAPPA + 1e-9, (
        "the cap reported success without binding — displacement is not linear "
        "in notch magnitude, so a single proportional pass overshoots")
    # and it should still be a real judgement, not collapsed to the prior
    assert r["displacement_frac_of_span"] > 0.2


def test_a_declared_disagreement_is_never_clipped(monkeypatch):
    """The magnitude IS the claim. AVGO at 1.08x span and ADBE at 8.3x publish
    as 1.08x and 8.3x — clipping them would delete the statement."""
    _patch(monkeypatch, [_inv(0.15), _inv(0.30)])
    r = rx.resolve("T", {"g0": 4}, position="off_frontier", conn=object())
    assert r["clipped_to_kappa"] is False
    assert r["displacement_frac_of_span"] == pytest.approx(1.5, abs=0.01)


def test_when_nothing_is_admissible_the_prior_only_point_stands(monkeypatch):
    """If even a vanishing notch overshoots, publish the prior-only point rather
    than an over-cap point wearing a `clipped` flag."""
    _patch(monkeypatch, [_inv(0.15)] + [_inv(0.40)] * 40)
    r = rx.resolve("T", {"g0": 4}, conn=object())
    assert r["clipped_to_kappa"] is True
    assert r["judged_cagr"] == pytest.approx(0.15)
    assert r["displacement_frac_of_span"] == 0.0


# --- position is recorded, never derived ----------------------------------

def test_position_and_disagreement_pass_through_untouched(monkeypatch):
    _patch(monkeypatch, [_inv(0.15), _inv(0.17)])
    dis = {"driver": "g0", "our_value": 0.20, "why_unreachable": "cohort p95"}
    r = rx.resolve("T", {"g0": 2}, position="off_frontier",
                   disagreement=dis, conn=object())
    assert r["position"] == "off_frontier"
    assert r["disagreement"] == dis


def test_resolve_never_infers_a_disagreement(monkeypatch):
    """The solve only ever returns price-consistent points, so it cannot
    discover a disagreement — only a displacement.

    The displacement here is deliberately NON-ZERO and under kappa. An earlier
    version of this test used a fixture that clipped back to the prior, leaving
    displacement at 0.0 — so a mutation that inferred `off_frontier` from a
    non-zero displacement had nothing to fire on and the test passed anyway."""
    _patch(monkeypatch, [_inv(0.15), _inv(0.17)])
    r = rx.resolve("T", {"g0": 2}, conn=object())
    assert r["displacement_pp"] != 0.0, "fixture must actually displace"
    assert r["clipped_to_kappa"] is False
    assert r["position"] is None
    assert r["disagreement"] is None


# --- contract -------------------------------------------------------------

def test_non_invertible_refuses_with_a_reason(monkeypatch):
    _patch(monkeypatch, [{"ok": True, "invertible": False,
                          "reason": "sector_routed"}])
    r = rx.resolve("JPM", {"g0": 2}, conn=object())
    assert r["ok"] is False and r["reason"] == "sector_routed"


def test_never_raises(monkeypatch):
    class _Boom:
        @staticmethod
        def invert_expectations(*a, **k):
            raise RuntimeError("db gone")
        @staticmethod
        def kernel_id(*a, **k):
            return "k1"
    import sys
    monkeypatch.setitem(
        sys.modules, "app.engines.expectations.expectations_inversion", _Boom)
    r = rx.resolve("T", {"g0": 2}, conn=object())
    assert r["ok"] is False and "db gone" in r["error"]


# ---------------------------------------------------------------------------
# The disagreement price — a consequence, not a forecast
# ---------------------------------------------------------------------------

class _FakeCtx:
    """Priced by a monotone toy: value rises with g0, falls with margin."""


def _patch_price(monkeypatch, *, kernel=True, market=None):
    market = market or {"g0": 0.457, "lam": 0.25, "mstar": 0.40, "T": 5.0}

    class _AF:
        @staticmethod
        def build_pit_kernel(sym, conn, anchor, region="us", apply_fix=False):
            if not kernel:
                return None
            return {"ctx": _FakeCtx(), "spot": 372.50,
                    "market_drivers": dict(market), "sector": "Technology"}

    class _XE:
        @staticmethod
        def implied_price(drivers, ctx):
            return 1000.0 * drivers["g0"] * (1.0 + drivers["mstar"])

        @staticmethod
        def _implied_5y_cagr(drivers, ctx):
            return drivers["g0"] * 0.8

        @staticmethod
        def required_path(drivers, ctx):
            return [{"year": 1, "revenue": 100.0 * (1 + drivers["g0"]),
                     "revenue_growth": drivers["g0"],
                     "ebitda_margin": drivers["mstar"]}]

        @staticmethod
        def kernel_id(*a, **k):
            return "k1"

    import sys
    monkeypatch.setitem(sys.modules, "app.evals.assumption_formation", _AF)
    monkeypatch.setitem(
        sys.modules, "app.engines.expectations.expectations_inversion", _XE)


def test_only_the_disputed_driver_changes(monkeypatch):
    """Same kernel, same WACC, same machinery — the number is a consequence of
    one disagreement, not a separate model."""
    _patch_price(monkeypatch)
    r = rx.disagreement_price("AVGO", "g0", 0.23, conn=object())
    assert r["ok"] is True
    assert r["market_value_of_driver"] == pytest.approx(0.457)
    assert r["our_value_of_driver"] == pytest.approx(0.23)
    # toy kernel: value scales with g0 only, margin untouched
    assert r["value_under_our_view"] == pytest.approx(1000 * 0.23 * 1.40, abs=0.01)


def test_the_market_vector_reprice_is_reported_for_sanity(monkeypatch):
    """If the market driver vector no longer reprices to roughly spot, the
    conditional is being computed off a kernel that does not reproduce the
    price and the number is not interpretable. Report it, do not hide it."""
    _patch_price(monkeypatch)
    r = rx.disagreement_price("AVGO", "g0", 0.23, conn=object())
    assert "market_vector_reprices_to" in r
    assert r["market_vector_reprices_to"] == pytest.approx(1000 * 0.457 * 1.40, abs=0.01)


def test_a_lower_growth_view_yields_a_lower_value(monkeypatch):
    _patch_price(monkeypatch)
    hi = rx.disagreement_price("AVGO", "g0", 0.40, conn=object())["value_under_our_view"]
    lo = rx.disagreement_price("AVGO", "g0", 0.20, conn=object())["value_under_our_view"]
    assert lo < hi


def test_the_path_under_our_view_is_published_too(monkeypatch):
    """The point is the trajectory, not the number — so the conditional carries
    the path our view implies, in the same business units."""
    _patch_price(monkeypatch)
    r = rx.disagreement_price("AVGO", "g0", 0.23, conn=object())
    path = r["required_path_under_our_view"]
    assert path and path[0]["revenue_growth"] == pytest.approx(0.23)


def test_it_is_labelled_a_conditional(monkeypatch):
    _patch_price(monkeypatch)
    r = rx.disagreement_price("AVGO", "g0", 0.23, conn=object())
    assert r["is_conditional_not_a_target"] is True
    assert "only the disputed driver differs" in r["basis"]


def test_a_driver_the_solve_does_not_carry_is_refused(monkeypatch):
    _patch_price(monkeypatch)
    r = rx.disagreement_price("AVGO", "wacc", 0.09, conn=object())
    assert r["ok"] is False and r["reason"] == "driver_not_solved:wacc"


def test_no_kernel_refuses_rather_than_guessing(monkeypatch):
    _patch_price(monkeypatch, kernel=False)
    r = rx.disagreement_price("AVGO", "g0", 0.23, conn=object())
    assert r["ok"] is False and r["reason"] == "no_kernel_at_anchor"


def test_disagreement_price_never_raises(monkeypatch):
    class _Boom:
        @staticmethod
        def build_pit_kernel(*a, **k):
            raise RuntimeError("kernel exploded")
    import sys
    monkeypatch.setitem(sys.modules, "app.evals.assumption_formation", _Boom)
    r = rx.disagreement_price("AVGO", "g0", 0.23, conn=object())
    assert r["ok"] is False and "kernel exploded" in r["error"]
