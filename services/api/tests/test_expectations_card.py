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


# ---------------------------------------------------------------------------
# The judgment pack is price-blind
# ---------------------------------------------------------------------------

def _full_card():
    return {
        "ok": True, "symbol": "MSFT", "region": "us", "card_id": "c1",
        "kernel_id": "k1", "cohort_snapshot_id": "xbrl@2025-06-02",
        "invertible": True, "sector": "Technology",
        "spot": 505.43, "spot_source": "stored_market_data", "wacc": 0.0912,
        "dual": {"consensus_growth": 0.14, "implied_wacc": 0.135,
                 "implied_erp": 0.067},
        "solve": {"price_check": 505.43, "residual": 1e-9, "converged": True},
        "kernel_config": {"apply_fix": True},
        "required_path": [{"year": 1, "revenue": 359.3e9,
                           "revenue_growth": 0.275, "ebitda_margin": 0.524}],
        "frontier": {"cagr_range": [0.152, 0.193],
                     "frozen": {"lam": 0.22, "T": 5.0}},
        "prior_point": {"implied_5y_cagr": 0.193,
                        "percentiles": {"growth_5y": 0.92}},
        "prior": {"growth_5y": {"mean": 0.012, "sd": 0.171, "n": 52}},
        "cohort_key": "tech|d9|q4", "decomposition": {"ok": False},
        "claims": [],
    }


def test_the_pack_carries_the_trajectory():
    """The question is whether this growth and margin path is reachable, so the
    path and the reference class must both survive the projection."""
    p = ec.judgment_pack(_full_card())
    assert p["required_path"][0]["revenue"] == 359.3e9
    assert p["required_path"][0]["ebitda_margin"] == 0.524
    assert p["frontier"]["cagr_range"] == [0.152, 0.193]
    assert p["prior_point"]["percentiles"]["growth_5y"] == 0.92
    assert p["prior"]["growth_5y"]["n"] == 52
    assert p["cohort_key"] == "tech|d9|q4"


def test_the_pack_never_carries_the_price():
    """`forecast_seats` proves in production that a model which never RECEIVES a
    price cannot anchor on one. The price generated the trajectory; it is not an
    input to judging it."""
    p = ec.judgment_pack(_full_card())
    for k in ("spot", "spot_source", "wacc", "dual", "solve", "kernel_config"):
        assert k not in p, f"{k} leaked into the judgment pack"


def test_the_spot_value_appears_nowhere_in_the_pack():
    """Key-level absence is not enough — the number must not survive inside a
    nested block either."""
    import json
    blob = json.dumps(ec.judgment_pack(_full_card()), default=str)
    assert "505.43" not in blob
    assert "0.0912" not in blob   # wacc
    assert "0.067" not in blob    # implied ERP


def test_a_new_card_field_stays_out_of_the_pack_until_admitted():
    """The projection is an ALLOWLIST. A denylist would leak every field added
    later until someone noticed — which is exactly how a price gets back in."""
    c = _full_card()
    c["target_price_next_year"] = 620.0
    c["some_future_diagnostic"] = {"x": 1}
    p = ec.judgment_pack(c)
    assert "target_price_next_year" not in p
    assert "some_future_diagnostic" not in p


def test_pack_of_a_non_invertible_card_still_says_why():
    p = ec.judgment_pack({
        "ok": True, "symbol": "JPM", "card_id": "c2", "invertible": False,
        "not_invertible_reason": "sector_routed", "sector_methods": ["p_tbv"],
        "spot": 210.0,
    })
    assert p["invertible"] is False
    assert p["not_invertible_reason"] == "sector_routed"
    assert p["sector_methods"] == ["p_tbv"]
    assert "spot" not in p


def test_pack_of_garbage_is_empty_not_an_exception():
    assert ec.judgment_pack(None) == {}
    assert ec.judgment_pack("nope") == {}
