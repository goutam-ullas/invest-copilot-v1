from app.data import market_data


def _reset_policy(monkeypatch):
    monkeypatch.setattr(market_data, "_MARKET_DATA_POLICY", "primary_plus_thin_us")
    monkeypatch.setattr(market_data, "_MARKET_DATA_THIN_VENDOR", "finnhub")
    monkeypatch.setattr(market_data, "_MARKET_DATA_US_ONLY", True)
    monkeypatch.setattr(market_data, "_MARKET_DATA_ENABLE_DELAYED_FALLBACK", False)
    monkeypatch.setattr(market_data, "_MARKET_DATA_ENABLE_SELL_SIDE_CONSENSUS", False)


def test_active_source_config_primary_plus_thin_us_defaults(monkeypatch):
    _reset_policy(monkeypatch)
    cfg = market_data.active_source_config(region="us")
    assert cfg["policy"] == "primary_plus_thin_us"
    assert cfg["market_price"][:1] == ["finnhub"]
    assert "fmp" in cfg["market_price"]  # FMP always added as fallback
    assert cfg["consensus"] == []


def test_active_source_config_blocks_non_us_when_us_only(monkeypatch):
    _reset_policy(monkeypatch)
    cfg = market_data.active_source_config(region="india")
    assert cfg["market_price"] == []
    assert cfg["consensus"] == []


def test_fetch_sell_side_consensus_disabled_by_default(monkeypatch):
    _reset_policy(monkeypatch)

    def _boom(*args, **kwargs):
        raise AssertionError("should not call finnhub when consensus is disabled")

    monkeypatch.setattr(market_data.finnhub, "get_recommendation", _boom)
    monkeypatch.setattr(market_data.finnhub, "get_price_target", _boom)
    out = market_data.fetch_sell_side_consensus("AAPL", region="us")
    assert out is None


def test_search_symbols_uses_polygon_when_selected(monkeypatch):
    monkeypatch.setattr(market_data, "_MARKET_DATA_POLICY", "primary_plus_thin_us")
    monkeypatch.setattr(market_data, "_MARKET_DATA_THIN_VENDOR", "polygon")
    monkeypatch.setattr(market_data, "_MARKET_DATA_US_ONLY", True)
    monkeypatch.setattr(market_data, "_MARKET_DATA_ENABLE_DELAYED_FALLBACK", False)
    monkeypatch.setattr(market_data, "_MARKET_DATA_ENABLE_SELL_SIDE_CONSENSUS", False)
    monkeypatch.setattr(market_data, "_SEARCH_CACHE", {})

    monkeypatch.setattr(
        market_data.polygon,
        "search_tickers",
        lambda query, limit=8: [
            {"symbol": "AAPL", "description": "Apple Inc.", "source": "polygon"},
            {"symbol": "MSFT", "description": "Microsoft Corp.", "source": "polygon"},
        ][:limit],
    )

    rows = market_data.search_symbols("appl", limit=2, region="us")
    assert len(rows) == 2
    assert rows[0]["symbol"] == "AAPL"
    assert rows[0]["source"] == "polygon"
