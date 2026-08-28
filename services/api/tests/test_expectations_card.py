"""The card is the replicate key, so its identity has to behave.

The variance eval (section 3.3) runs the judgment layer K times against ONE
frozen `card_id` and reads the dispersion as the layer's noise floor. That is
only meaningful if the same price and the same kernel produce the same card, and
a different kernel produces a different one. Both directions are asserted here:
a card_id that drifts run-to-run makes the eval impossible, and a card_id that
ignores the kernel makes it a lie -- the implied 5y CAGR for MSFT is 31.2% with
every channel off and 19.3% in production, so two cards that share an id while
pricing 12pp apart would silently pool two populations.
"""
from __future__ import annotations

from app.engines.expectations import expectations_card as ec


def _card(**over):
    c = {"ok": True, "as_of": "2026-08-28T00:00:00Z", "symbol": "T",
         "kernel_id": "k1", "spot": 100.0,
         "prior_point": {"implied_5y_cagr": 0.19}}
    c.update(over)
    return c


def test_digest_ignores_as_of():
    """Otherwise every replicate gets its own card_id and K runs against one
    frozen card is not expressible."""
    a = _card(as_of="2026-08-28T00:00:00Z")
    b = _card(as_of="2026-08-29T13:22:07Z")
    assert ec._digest(a) == ec._digest(b)


def test_digest_ignores_a_previously_stamped_card_id():
    """The id is derived from the body; including it would make the digest
    depend on itself and never reproduce."""
    a = _card()
    b = _card(card_id="whatever")
    assert ec._digest(a) == ec._digest(b)


def test_digest_moves_with_the_kernel():
    assert ec._digest(_card(kernel_id="k1")) != ec._digest(_card(kernel_id="k2"))


def test_digest_moves_with_the_price():
    assert ec._digest(_card(spot=100.0)) != ec._digest(_card(spot=101.0))


def test_digest_moves_with_the_solved_point():
    a = _card(prior_point={"implied_5y_cagr": 0.19})
    b = _card(prior_point={"implied_5y_cagr": 0.24})
    assert ec._digest(a) != ec._digest(b)


def test_digest_is_order_independent():
    """Dict ordering must not change identity -- json.dumps(sort_keys=True)."""
    a = {"ok": True, "b": 2, "a": 1, "as_of": "x"}
    b = {"a": 1, "as_of": "y", "ok": True, "b": 2}
    assert ec._digest(a) == ec._digest(b)


def test_disabled_returns_a_reason_not_a_partial_card(monkeypatch):
    monkeypatch.setattr(ec, "EXPECTATIONS_CARD_ENABLED", False)
    r = ec.build_card("MSFT")
    assert r["ok"] is False and r["reason"] == "feature_disabled"


def test_non_invertible_gets_an_honest_absence_not_a_number(monkeypatch):
    """A name routed out by sector must not receive a fallback point. The
    frontier guard exists precisely to stop a point being published without the
    curve it sits on."""
    class _Inv:
        @staticmethod
        def invert_expectations(*a, **k):
            return {"ok": True, "invertible": False, "reason": "sector_routed",
                    "sector_methods": ["p_tbv"], "sector": "Financials"}
        @staticmethod
        def kernel_config(*a, **k):
            return {"apply_fix": True}
        @staticmethod
        def kernel_id(*a, **k):
            return "k1"

    import sys
    monkeypatch.setitem(
        sys.modules, "app.engines.expectations.expectations_inversion", _Inv)

    class _Bre:
        @staticmethod
        def resolve_vintage_tag(*a, **k):
            return "xbrl@2025-06-02"
    monkeypatch.setitem(
        sys.modules, "app.engines.expectations.base_rate_engine", _Bre)

    c = ec.build_card("JPM", conn=object())
    assert c["ok"] is True
    assert c["invertible"] is False
    assert c["not_invertible_reason"] == "sector_routed"
    assert c["sector_methods"] == ["p_tbv"]
    # No point, no frontier, no path — the absence is the answer.
    assert "prior_point" not in c and "frontier" not in c
    assert c["card_id"]


def test_build_failure_never_raises(monkeypatch):
    class _Boom:
        @staticmethod
        def invert_expectations(*a, **k):
            raise RuntimeError("db gone")
        @staticmethod
        def kernel_config(*a, **k):
            return {}
        @staticmethod
        def kernel_id(*a, **k):
            return "k1"
    import sys
    monkeypatch.setitem(
        sys.modules, "app.engines.expectations.expectations_inversion", _Boom)
    r = ec.build_card("MSFT", conn=object())
    assert r["ok"] is False and "db gone" in r["error"]
