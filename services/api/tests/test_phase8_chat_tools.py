# tests/test_phase8_chat_tools.py
"""The Phase-8 capabilities are now chat-callable copilot tools.

Verifies registration (auto-exposed to the chat LLM via get_anthropic_tool_definitions)
and each handler's shape with the underlying engine read fns mocked.
"""
from __future__ import annotations

import pytest

import app.engines.copilot_tools as ct


def _no_etf(monkeypatch):
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)


def test_new_tools_registered_and_exposed():
    names = {t["name"] for t in ct.get_anthropic_tool_definitions()}
    for n in ("advanced_technicals", "supply_chain_map", "superinvestor_holdings", "get_sector_flows"):
        assert n in names, f"{n} not exposed to the chat LLM"
    # run_tool can dispatch them
    assert any(t["name"] == "advanced_technicals" for t in ct.TOOLS)


def test_advanced_technicals_shape(monkeypatch):
    _no_etf(monkeypatch)
    monkeypatch.setattr("app.data.market_data.fetch_daily_history", lambda *a, **k: [{"close": 1}] * 60)
    monkeypatch.setattr("app.data.market_data.compute_price_signals", lambda hist: {
        "available": True, "rsi_14": 72.0, "ma_cross": "golden_cross", "macd_signal_str": "bullish_cross",
        "stoch_signal": "overbought", "price_momentum_3m": 0.12,
    })
    out = ct._advanced_technicals({"symbol": "NVDA"})
    assert out["available"] is True and out["symbol"] == "NVDA"
    assert out["rsi_14"] == 72.0 and out["ma_cross"] == "golden_cross"
    assert "interpretation_guidance" in out


def test_advanced_technicals_etf_rejected(monkeypatch):
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: True)
    out = ct._advanced_technicals({"symbol": "SPY"})
    assert out.get("is_etf") is True


def test_supply_chain_map_shape(monkeypatch):
    _no_etf(monkeypatch)
    monkeypatch.setattr("app.engines.supply_chain_engine.get_concentration_summary",
                        lambda s: {"concentration_risk": "MEDIUM", "top3_customer_pct": 42.0,
                                   "top_customer_name": "Distributors", "customer_count": 7,
                                   "supplier_count": 1, "single_source_count": 0})
    monkeypatch.setattr("app.engines.supply_chain_engine.get_latest_supply_chain",
                        lambda s: [{"counterparty_name": "Distributors", "counterparty_symbol": None,
                                    "relation_type": "customer", "concentration_pct": 42.0, "as_of": "2026-06-17"},
                                   {"counterparty_name": "Seagate", "counterparty_symbol": "STX",
                                    "relation_type": "supplier", "concentration_pct": None, "as_of": "2026-06-17"}])
    out = ct._supply_chain_map({"symbol": "AVGO"})
    assert out["available"] is True and out["concentration_risk"] == "MEDIUM"
    assert len(out["customers"]) == 1 and out["customers"][0]["name"] == "Distributors"
    assert len(out["suppliers"]) == 1 and out["suppliers"][0]["symbol"] == "STX"


def test_supply_chain_map_no_data(monkeypatch):
    _no_etf(monkeypatch)
    monkeypatch.setattr("app.engines.supply_chain_engine.get_concentration_summary", lambda s: None)
    monkeypatch.setattr("app.engines.supply_chain_engine.get_latest_supply_chain", lambda s: None)
    out = ct._supply_chain_map({"symbol": "ZZZZ"})
    assert out["available"] is False


def test_superinvestor_forward(monkeypatch):
    monkeypatch.setattr("app.engines.superinvestor_engine.fetch_superinvestor_signal",
                        lambda s: {"has_known_holders": True, "investor_count": 4, "recent_change": "added",
                                   "names": ["Berkshire"]})
    out = ct._superinvestor_holdings({"symbol": "AAPL"})
    assert out["available"] is True and out["direction"] == "holders_of_symbol"
    assert out["investor_count"] == 4


def test_superinvestor_missing_args():
    out = ct._superinvestor_holdings({})
    assert "error" in out


def test_get_sector_flows_shape(monkeypatch):
    monkeypatch.setattr("app.engines.fund_flow_engine.FUND_FLOW_ENABLED", True)
    monkeypatch.setattr("app.engines.fund_flow_engine.get_sector_flows",
                        lambda region="us": [{"sector": "Technology", "flow_direction": "inflow",
                                              "flow_score": 17.5, "sector_rotation_rank": 1, "asof_date": "2026-06-17"}])
    out = ct._get_sector_flows({})
    assert out["available"] is True and out["flows"][0]["sector"] == "Technology"
    assert "momentum" in out["note"].lower()  # differentiates from market_pulse


def test_get_sector_flows_disabled(monkeypatch):
    monkeypatch.setattr("app.engines.fund_flow_engine.FUND_FLOW_ENABLED", False)
    out = ct._get_sector_flows({})
    assert out["available"] is False


def test_compact_consensus_surfaces_dispersion():
    raw = {"buy_count": 10, "hold_count": 2, "sell_count": 1, "num_analysts": 13,
           "eps_dispersion": 0.08, "dispersion_signal": "low", "consensus_conviction": "high"}
    out = ct._compact_consensus(raw)
    assert out["eps_dispersion"] == 0.08
    assert out["dispersion_signal"] == "low"
    assert out["consensus_conviction"] == "high"
