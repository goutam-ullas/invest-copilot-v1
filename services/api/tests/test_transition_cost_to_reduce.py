"""What trimming one holding costs — the tax path without a target.

The question that stops this customer acting is not "how do I get to my target",
it is "what would it cost me to cut this down". This answers that from the same
lot arithmetic the full path uses, so the two cannot disagree.

The failures worth catching: charging tax on a sale that raises nothing, drawing
lots in an order that is not tax-minimising, and — the quiet one — reporting a
cost while silently failing to raise the amount asked for.
"""

from __future__ import annotations

import asyncio

import pytest

from app.compliance.perimeter import assert_no_recommendation
from app.engines.transition import path as path_engine
from app.routes import transition as transition_route


def _lot(lot_id, value, gain, term="long"):
    return {
        "lot_id": lot_id, "symbol": "ACME", "account_id": "A",
        "quantity": value / 10.0, "market_value": value,
        "cost_basis": value - gain, "unrealised_gain": gain,
        "term": term, "acquired": "2020-01-01", "days_to_long_term": 0,
    }


@pytest.fixture
def wired(monkeypatch):
    """A 100k book, 40k of it in ACME across three lots of differing gain."""
    holdings = [
        {"symbol": "ACME", "market_value": 40000.0, "weight": 0.40, "quantity": 400.0},
        {"symbol": "VOO", "market_value": 60000.0, "weight": 0.60, "quantity": 120.0},
    ]
    lots = [
        _lot(1, 20000.0, 12000.0),   # 60% gain — expensive
        _lot(2, 10000.0, 1000.0),    # 10% gain — cheap
        _lot(3, 10000.0, -2000.0),   # a loss — cheapest of all
    ]
    import app.engines.transition.plan as plan_engine
    monkeypatch.setattr(plan_engine, "build_position_snapshot", lambda *a, **k: {
        "ok": True, "holdings": holdings, "total_value": 100000.0, "holding_count": 2,
    })
    monkeypatch.setattr(path_engine, "_open_lots",
                        lambda *a, **k: {"lots": lots, "unconvertible": []})
    monkeypatch.setattr(path_engine, "_tax_for_slice", lambda *a, **k: {
        "estimated_tax": max(0.0, sum(s["realised_gain"] for s in a[1]) * 0.2),
    })
    monkeypatch.setattr(path_engine, "_wash_sale_risks", lambda *a, **k: {"risks": []})
    monkeypatch.setattr(path_engine, "_recent_purchases", lambda *a, **k: {})
    return holdings


def test_it_sells_only_what_the_reduction_needs(wired):
    """40% down to 20% of a 100k book is 20k sold, not the whole position."""
    result = path_engine.cost_to_reduce("u1", "ACME", 0.20)
    assert result["ok"] is True
    assert result["sell_value"] == pytest.approx(20000.0)
    assert result["shortfall"] == 0.0


def test_lots_are_drawn_cheapest_gain_first(wired):
    """The loss lot and the low-gain lot cover the 20k, leaving the expensive
    one untouched — which is what makes this the tax-minimising order."""
    result = path_engine.cost_to_reduce("u1", "ACME", 0.20)
    # -2000 (loss lot) + 1000 (cheap lot) over the two 10k lots.
    assert result["realised_gain"] == pytest.approx(-1000.0)
    assert result["lots_used"] == 2


def test_a_bigger_cut_reaches_the_expensive_lot(wired):
    result = path_engine.cost_to_reduce("u1", "ACME", 0.05)
    assert result["sell_value"] == pytest.approx(35000.0)
    assert result["lots_used"] == 3
    assert result["realised_gain"] > 0


def test_asking_for_more_than_you_hold_does_nothing(wired):
    result = path_engine.cost_to_reduce("u1", "ACME", 0.50)
    assert result["ok"] is True
    assert result["nothing_to_do"] is True
    assert "at or above" in result["detail"]


def test_a_shortfall_is_reported_not_hidden(monkeypatch, wired):
    """The lots on file cover less than the position is worth. Reporting a
    tidy cost for a sale that cannot actually be completed is the failure —
    the gap has to travel with the number."""
    monkeypatch.setattr(path_engine, "_open_lots",
                        lambda *a, **k: {"lots": [_lot(1, 5000.0, 500.0)], "unconvertible": []})
    result = path_engine.cost_to_reduce("u1", "ACME", 0.20)
    assert result["sell_value"] == pytest.approx(5000.0)
    assert result["shortfall"] == pytest.approx(15000.0)


def test_no_lots_refuses_rather_than_guessing_the_tax(monkeypatch, wired):
    monkeypatch.setattr(path_engine, "_open_lots",
                        lambda *a, **k: {"lots": [], "unconvertible": []})
    result = path_engine.cost_to_reduce("u1", "ACME", 0.20)
    assert result["ok"] is False
    assert result["error"] == "no_lots"
    assert "Import your transactions" in result["detail"]


def test_a_symbol_not_held_is_refused(wired):
    assert path_engine.cost_to_reduce("u1", "NOTHELD", 0.10)["error"] == "not_held"


def test_a_nonsense_target_weight_is_refused(wired):
    assert path_engine.cost_to_reduce("u1", "ACME", 1.5)["error"] == "bad_target_weight"
    assert path_engine.cost_to_reduce("u1", "ACME", -0.1)["error"] == "bad_target_weight"


def test_uk_residence_pools_the_lots(monkeypatch, wired):
    """Section 104 pooling is not optional for a UK taxpayer, and a per-lot
    answer for one would be the wrong number, not a rounding difference."""
    called: list[bool] = []
    monkeypatch.setattr(path_engine, "_pool_section_104",
                        lambda lots: (called.append(True), lots)[1])
    path_engine.cost_to_reduce("u1", "ACME", 0.20, residence="uk")
    assert called == [True]
    called.clear()
    path_engine.cost_to_reduce("u1", "ACME", 0.20, residence="us")
    assert called == []


def test_trading_cost_is_charged_on_the_proceeds(wired):
    result = path_engine.cost_to_reduce("u1", "ACME", 0.20, cost_bps=25.0)
    assert result["trading_cost"] == pytest.approx(20000.0 * 0.0025)
    assert result["total_cost"] == pytest.approx(
        result["estimated_tax"] + result["trading_cost"]
    )


def test_it_never_raises(monkeypatch, wired):
    monkeypatch.setattr(path_engine, "_open_lots", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert path_engine.cost_to_reduce("u1", "ACME", 0.20)["ok"] is False


def test_it_does_not_read_as_a_recommendation(wired):
    assert_no_recommendation(path_engine.cost_to_reduce("u1", "ACME", 0.20))


def test_tax_cost_map_uses_the_same_math_as_the_point_calculator(wired):
    result = path_engine.tax_cost_map("u1", "ACME")
    assert result["ok"] is True
    assert result["map_version"] == "tax_cost_map:v1"
    assert result["current_weight"] == pytest.approx(0.40)
    assert result["data_quality"]["status"] == "pass"
    assert result["data_quality"]["lot_coverage"] == pytest.approx(1.0)

    weights = [row["to_weight"] for row in result["frontier"]]
    assert weights == pytest.approx([0.40, 0.25, 0.20, 0.15, 0.10, 0.05, 0.0])

    row_20 = next(row for row in result["frontier"] if row["to_weight"] == pytest.approx(0.20))
    point_20 = path_engine.cost_to_reduce("u1", "ACME", 0.20)
    assert row_20["sell_value"] == pytest.approx(point_20["sell_value"])
    assert row_20["realised_gain"] == pytest.approx(point_20["realised_gain"])
    assert row_20["estimated_tax"] == pytest.approx(point_20["estimated_tax"])
    assert row_20["total_cost"] == pytest.approx(point_20["total_cost"])

    sale_values = [row["sell_value"] for row in result["frontier"]]
    assert sale_values == sorted(sale_values)
    assert len(result["lot_waterfall"]) == 3
    assert_no_recommendation(result)


def test_tax_cost_map_reuses_snapshot_lots_and_recent_purchases_across_grid(monkeypatch, wired):
    import app.engines.transition.plan as plan_engine

    lots = [
        _lot(1, 20000.0, 12000.0),
        _lot(2, 10000.0, 1000.0),
        _lot(3, 10000.0, -2000.0),
    ]
    calls = {"snapshot": 0, "lots": 0, "recent": 0}

    def _snapshot(*_a, **_k):
        calls["snapshot"] += 1
        return {
            "ok": True,
            "holdings": [
                {"symbol": "ACME", "market_value": 40000.0, "weight": 0.40, "quantity": 400.0},
                {"symbol": "VOO", "market_value": 60000.0, "weight": 0.60, "quantity": 120.0},
            ],
            "total_value": 100000.0,
            "holding_count": 2,
        }

    def _open(*_a, **_k):
        calls["lots"] += 1
        return {"lots": lots, "unconvertible": []}

    def _recent(*_a, **_k):
        calls["recent"] += 1
        return {}

    monkeypatch.setattr(plan_engine, "build_position_snapshot", _snapshot)
    monkeypatch.setattr(path_engine, "_open_lots", _open)
    monkeypatch.setattr(path_engine, "_recent_purchases", _recent)
    result = path_engine.tax_cost_map("u1", "ACME", weights=[0.30, 0.20, 0.10, 0.0])
    assert result["ok"] is True
    assert len(result["frontier"]) >= 4
    assert calls == {"snapshot": 1, "lots": 1, "recent": 1}


def test_cost_to_reduce_passes_recent_purchases_as_symbol_mapping(wired, monkeypatch):
    """The forward-looking loss-sale guard expects purchases grouped by symbol.
    An empty list works in most stubs and then crashes in the live US/UK branch,
    which is exactly the wrong place to fail."""
    seen: dict[str, bool] = {}

    def _wash(_routes, recent, _residence):
        seen["mapping"] = isinstance(recent, dict)
        return {"applies": True, "losses_to_protect": []}

    monkeypatch.setattr(path_engine, "_wash_sale_risks", _wash)
    result = path_engine.cost_to_reduce("u1", "ACME", 0.20, residence="us")

    assert result["ok"] is True
    assert seen == {"mapping": True}


def test_tax_cost_map_reuses_tax_config_across_grid(monkeypatch):
    import app.engines.tax_engine as tax_engine
    import app.engines.transition.plan as plan_engine

    monkeypatch.setattr(plan_engine, "build_position_snapshot", lambda *a, **k: {
        "ok": True,
        "holdings": [
            {"symbol": "ACME", "market_value": 40000.0, "weight": 0.40, "quantity": 400.0},
            {"symbol": "VOO", "market_value": 60000.0, "weight": 0.60, "quantity": 120.0},
        ],
        "total_value": 100000.0,
        "holding_count": 2,
    })
    monkeypatch.setattr(path_engine, "_open_lots", lambda *a, **k: {
        "lots": [_lot(1, 20000.0, 12000.0), _lot(2, 10000.0, 1000.0), _lot(3, 10000.0, -2000.0)],
        "unconvertible": [],
    })
    monkeypatch.setattr(path_engine, "_recent_purchases", lambda *a, **k: [])
    monkeypatch.setattr(path_engine, "_wash_sale_risks", lambda *a, **k: {"risks": []})
    calls = {"tax_config": 0}

    def _tax_config(_user_id):
        calls["tax_config"] += 1
        return {
            "jurisdiction": "US",
            "tax_residence": "US",
            "citizenship": "US",
            "federal_bracket": 0.24,
            "state_rate": 0.0,
            "stcg_rate": None,
            "ltcg_rate": 0.15,
            "niit_applies": False,
        }

    monkeypatch.setattr(tax_engine, "get_tax_config", _tax_config)

    result = path_engine.tax_cost_map("u1", "ACME", weights=[0.30, 0.20, 0.10, 0.0])

    assert result["ok"] is True
    assert calls == {"tax_config": 1}


def test_tax_cost_map_names_missing_purchase_history(monkeypatch, wired):
    monkeypatch.setattr(path_engine, "_open_lots",
                        lambda *a, **k: {"lots": [], "unconvertible": []})
    result = path_engine.tax_cost_map("u1", "ACME")
    assert result["ok"] is False
    assert result["error"] == "no_lots"
    assert result["data_quality"]["status"] == "missing_lots"
    assert "purchase history" in result["detail"]


def test_open_lots_values_demo_lots_at_latest_market_price(db_engine, monkeypatch):
    """Demo and CSV positions can carry stale stored value. The tax map should
    still cover the full current holding when current market prices exist."""
    from sqlalchemy import text

    monkeypatch.setattr(path_engine, "get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO portfolio_positions
                (account_id, user_id, symbol, qty, avg_cost, mkt_value, mkt_price, currency, local_currency)
            VALUES
                ('A', 'u-price', 'ACME', 100, 50, 5000, NULL, 'USD', 'USD')
        """))
        conn.execute(text("""
            INSERT INTO portfolio_lots
                (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, remaining_qty)
            VALUES
                ('lot-1', 'u-price', 'A', 'ACME', 'buy', 100, 50, '2025-01-01', 100)
        """))
        conn.execute(text("""
            INSERT INTO market_price_daily (symbol, region, ts, close, source)
            VALUES ('ACME', 'us', '2026-09-18T00:00:00Z', 80, 'test')
        """))

    result = path_engine._open_lots("u-price", "A", ["ACME"])
    assert result["unconvertible"] == []
    assert len(result["lots"]) == 1
    lot = result["lots"][0]
    assert lot["market_price"] == pytest.approx(80.0)
    assert lot["market_value"] == pytest.approx(8000.0)


def test_tax_cost_map_route_calls_the_map_engine(monkeypatch):
    calls = []
    monkeypatch.setattr(transition_route, "_require_feature", lambda user_id, feature: calls.append(("feature", user_id, feature)))

    def _map(user_id, symbol, **kwargs):
        calls.append(("map", user_id, symbol, kwargs))
        return {
            "ok": True, "symbol": symbol, "currency": "USD",
            "current_weight": 0.4, "current_value": 40000.0,
            "points": [], "frontier": [], "data_quality": {"status": "pass"},
        }

    monkeypatch.setattr(transition_route.path_engine, "tax_cost_map", _map)
    payload = transition_route.TaxCostMapRequest(
        symbol="acme", weights=[0.2, 0.1], account_id="A", residence="us",
    )
    result = asyncio.run(transition_route.position_tax_cost_map(payload, user_id="u1"))
    assert result["ok"] is True
    assert result["authority"]["computation_only"] is True
    assert calls[0] == ("feature", "u1", "transition_path")
    assert calls[1][0:3] == ("map", "u1", "acme")
    assert calls[1][3]["weights"] == [0.2, 0.1]
    assert calls[1][3]["account_id"] == "A"
    assert calls[1][3]["residence"] == "us"


# ── The lots behind the figure, and the timing choice ────────────────────────

@pytest.fixture
def term_aware_tax(monkeypatch):
    """A tax stub that charges short-term gains at 35% and long-term at 20%,
    so a lot crossing into long-term treatment changes the number."""
    def _tax(_user, selected, *a, **k):
        due = 0.0
        for s in selected:
            if s["realised_gain"] > 0:
                due += s["realised_gain"] * (0.35 if s.get("term") == "short" else 0.20)
        return {"estimated_tax": round(due, 2)}
    monkeypatch.setattr(path_engine, "_tax_for_slice", _tax)


def test_the_lots_behind_the_figure_are_returned_in_draw_order(wired):
    result = path_engine.cost_to_reduce("u1", "ACME", 0.20)
    lots = result["lots"]
    assert [l["realised_gain"] for l in lots] == [-2000.0, 1000.0]
    assert all(l["acquired"] == "2020-01-01" and l["term"] == "long" for l in lots)
    assert "estimated_tax" not in lots[0]          # no per-lot split of a progressive estimate


def test_no_near_term_lot_means_no_wait_comparison(wired):
    result = path_engine.cost_to_reduce("u1", "ACME", 0.20)
    assert result["if_waited"] is None


def test_a_lot_about_to_turn_long_term_is_costed_both_ways(monkeypatch, wired, term_aware_tax):
    lots = [
        _lot(1, 20000.0, 12000.0),
        dict(_lot(2, 10000.0, 4000.0, term="short"), days_to_long_term=47),
        _lot(3, 10000.0, -2000.0),
    ]
    monkeypatch.setattr(path_engine, "_open_lots", lambda *a, **k: {"lots": lots, "unconvertible": []})
    result = path_engine.cost_to_reduce("u1", "ACME", 0.20)
    # Drawn: the loss lot, then the short lot. Today: 4000 × 35% = 1400.
    assert result["estimated_tax"] == pytest.approx(1400.0)
    w = result["if_waited"]
    assert w["days"] == 47 and w["lots_crossing"] == 1
    assert w["estimated_tax"] == pytest.approx(800.0)           # 4000 × 20%
    assert w["total_cost"] == pytest.approx(800.0 + result["trading_cost"])
    assert "47 days" in w["basis"]


def test_a_lot_too_far_from_long_term_does_not_count(monkeypatch, wired, term_aware_tax):
    lots = [dict(_lot(2, 10000.0, 4000.0, term="short"), days_to_long_term=200),
            _lot(3, 10000.0, -2000.0)]
    monkeypatch.setattr(path_engine, "_open_lots", lambda *a, **k: {"lots": lots, "unconvertible": []})
    result = path_engine.cost_to_reduce("u1", "ACME", 0.20)
    assert result["if_waited"] is None


def test_the_wait_comparison_never_reads_as_advice(monkeypatch, wired, term_aware_tax):
    lots = [dict(_lot(2, 10000.0, 4000.0, term="short"), days_to_long_term=30),
            _lot(3, 10000.0, -2000.0)]
    monkeypatch.setattr(path_engine, "_open_lots", lambda *a, **k: {"lots": lots, "unconvertible": []})
    result = path_engine.cost_to_reduce("u1", "ACME", 0.20)
    assert_no_recommendation(result["if_waited"]["basis"])
