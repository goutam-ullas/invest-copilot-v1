"""Tests for the comparative ranking analyst (pure parts + prompt shape)."""
from __future__ import annotations

import json
import pytest

from app.evals import v4_comparative_ranking as cr


def _peers(n=5):
    return [{"symbol": f"S{i}", "industry": "x", "business_summary": "b",
             "financials": {"revenue": 100 + i}, "guidance": None,
             "segment_mix": []} for i in range(n)]


def test_system_prompt_is_price_blind_and_comparative():
    s = cr._system_prompt()
    low = s.lower()
    assert "price-blind" in low
    assert "rank" in low
    # explicitly prohibits price/target/market-cap inputs
    assert "no price" in low
    assert "no analyst target" in low
    assert "no market cap" in low
    # comparative framing
    assert "relative" in low and "peers" in low


def test_user_prompt_carries_sector_peers_no_price():
    u = cr._user_prompt(sector="Technology", anchor="2024-01-02",
                        peers=_peers(4), horizons=[180, 365])
    d = json.loads(u)
    assert d["sector"] == "Technology"
    assert len(d["peers"]) == 4
    assert d["task"] == "rank_sector_peers_by_forward_return"
    # no price/target fields leaked into peer context
    assert "target_mean" not in u and "spot" not in u


def test_stub_rankings_are_complete_and_spread():
    peers = _peers(6)
    out = cr._stub_rankings(peers, "2024-01-02")
    assert len(out["rankings"]) == 6
    ers = [r["expected_return_365d"] for r in out["rankings"]]
    assert max(ers) > min(ers)                    # real spread
    assert sorted({r["symbol"] for r in out["rankings"]}) == sorted(p["symbol"] for p in peers)
    assert [r["rank"] for r in out["rankings"]] == list(range(1, 7))


def test_ranking_metric_rows_join_realized_and_sector():
    rankings = {"rankings": [
        {"symbol": "S0", "rank": 1, "expected_return_180d": 0.1, "expected_return_365d": 0.2},
        {"symbol": "S1", "rank": 2, "expected_return_180d": -0.1, "expected_return_365d": -0.2},
    ]}
    context = {
        ("S0", "2024-01-02"): {"sector": "Tech", "realized_180d": 0.15, "realized_365d": 0.30},
        ("S1", "2024-01-02"): {"sector": "Tech", "realized_180d": -0.05, "realized_365d": -0.10},
    }
    rows = cr._ranking_metric_rows(rankings, sector="Tech", anchor="2024-01-02",
                                   context=context, horizons=[180, 365])
    assert len(rows) == 4
    r365 = [r for r in rows if r["horizon"] == 365]
    assert {r["symbol"]: r["implied_return"] for r in r365} == {"S0": 0.2, "S1": -0.2}
    assert all(r["sector"] == "Tech" for r in rows)


def test_price_language_scrub():
    assert cr._price_tainted({"text": "Broadcom's shares surged after earnings"})
    assert cr._price_tainted({"text": "analysts lowered their price targets"})
    assert cr._price_tainted({"title": "Stock downgrade", "text": "cut to hold"})
    assert cr._price_tainted({"text": "shares fell 12% lower on the news"})
    # clean operating news survives
    assert not cr._price_tainted(
        {"text": "The company raised full-year revenue guidance on cloud demand"})


def test_recent_snippets_filters_stale_and_tainted():
    snips = [
        {"published_at": "2024-11-01", "title": "guidance raised", "text": "cloud demand strong"},
        {"published_at": "2017-01-01", "title": "old", "text": "ancient but clean"},
        {"published_at": "2024-12-01", "title": "surge", "text": "shares surged 10% higher"},
    ]
    out = cr._recent_snippets(snips, "2025-01-02", max_age_days=730, limit=6)
    texts = " ".join(s.get("text", "") for s in out)
    assert "cloud demand strong" in texts   # recent + clean kept
    assert "ancient" not in texts           # too old dropped
    assert "surged" not in texts            # price-tainted dropped


def test_ranking_metric_rows_skip_unknown_symbol():
    rankings = {"rankings": [{"symbol": "ZZZ", "expected_return_365d": 0.1}]}
    rows = cr._ranking_metric_rows(rankings, sector="Tech", anchor="2024-01-02",
                                   context={}, horizons=[365])
    assert rows == []


def test_anonymized_labels_map_back_to_symbols():
    # model returns anonymized labels; harness maps them back to real tickers
    rankings = {"rankings": [
        {"symbol": "Company_A", "expected_return_365d": 0.2},
        {"symbol": "Company_B", "expected_return_365d": -0.1},
    ]}
    label2sym = {"Company_A": "NVDA", "Company_B": "INTC"}
    context = {
        ("NVDA", "2024-01-02"): {"sector": "Tech", "realized_365d": 0.5},
        ("INTC", "2024-01-02"): {"sector": "Tech", "realized_365d": -0.2},
    }
    rows = cr._ranking_metric_rows(rankings, sector="Tech", anchor="2024-01-02",
                                   context=context, horizons=[365], label2sym=label2sym)
    got = {r["symbol"]: r["implied_return"] for r in rows}
    assert got == {"NVDA": 0.2, "INTC": -0.1}


def test_anonymized_peer_strips_identity(monkeypatch):
    # _compact_peer with a label must not leak ticker/name/period and drops news
    monkeypatch.setattr(
        "app.engines.quant_briefing.build_pack",
        lambda *a, **k: {"ok": True, "evidence": {
            "sector": "Technology",
            "snippets": [{"published_at": "2024-11-01", "text": "raised guidance"}]}})
    monkeypatch.setattr(
        cr, "_recent_snippets", lambda *a, **k: [{"text": "raised guidance"}])
    import app.evals.pit_fundamentals as pitf
    monkeypatch.setattr(pitf, "pit_fundamentals", lambda conn, *, symbol, anchor: {
        "symbol": symbol, "anchor": anchor, "latest_period": "2024-12-31",
        "operating_margin_latest": 0.3, "revenue_cagr": 0.2})
    peer = cr._compact_peer(None, symbol="NVDA", anchor="2025-01-02", region="us",
                            label="Company_A")
    assert peer["company"] == "Company_A"
    assert "symbol" not in peer and "news_filings" not in peer
    # identity hints stripped from the fundamentals block
    f = peer["pit_fundamentals"]
    assert "symbol" not in f and "latest_period" not in f and "anchor" not in f
    assert f["operating_margin_latest"] == 0.3

    # named arm keeps ticker
    named = cr._compact_peer(None, symbol="NVDA", anchor="2025-01-02", region="us")
    assert named["symbol"] == "NVDA"


def test_infer_provider_routes_openrouter_and_others():
    assert cr._infer_provider("deepseek/deepseek-r1", None) == "openrouter"
    assert cr._infer_provider("meta-llama/llama-3.1-405b-instruct", None) == "openrouter"
    assert cr._infer_provider("gpt-4o", None) == "openai"
    assert cr._infer_provider("claude-sonnet-4", None) == "anthropic"
    assert cr._infer_provider("gpt-4o", "openrouter") == "openrouter"  # explicit override wins


def test_extract_json_handles_reasoning_and_fences():
    # <think> block stripped
    assert cr._extract_json('<think>let me reason {a:1}</think>{"rankings": [1]}') == {"rankings": [1]}
    # ```json fence
    assert cr._extract_json('here you go:\n```json\n{"rankings": []}\n```') == {"rankings": []}
    # prose then balanced object (with nested braces)
    assert cr._extract_json('Answer: {"a": {"b": 2}} done')["a"]["b"] == 2
    # plain
    assert cr._extract_json('{"x": 1}') == {"x": 1}
