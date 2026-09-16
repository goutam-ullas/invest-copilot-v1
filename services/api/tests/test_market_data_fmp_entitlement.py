from __future__ import annotations

from app.data import market_data


def test_international_snapshot_uses_store_without_fmp(monkeypatch):
    stored = market_data.PriceSnapshot(
        price=123.0,
        asof_ts="2026-09-16T12:00:00+00:00",
        source="market_price_daily",
        currency="EUR",
    )
    monkeypatch.setattr(market_data, "_quote_cache_get", lambda _key: None)
    monkeypatch.setattr(market_data, "_snapshot_from_store", lambda *_args: stored)
    monkeypatch.setattr(
        market_data,
        "_snapshot_from_fmp_quote",
        lambda *_args: (_ for _ in ()).throw(AssertionError("FMP must not be called")),
    )

    result = market_data.fetch_price_snapshot("SPYI.DE", max_stored_age_hours=24)

    assert result == stored


def test_international_history_skips_unentitled_fmp(monkeypatch):
    monkeypatch.setattr(market_data, "_cache_get", lambda _key: None)
    monkeypatch.setattr(market_data, "_history_from_store", lambda *_args: [])
    monkeypatch.setattr(market_data, "_provider_list", lambda **_kwargs: ["fmp"])
    monkeypatch.setattr(market_data, "fmp_supports_symbol", lambda _sym: False)
    monkeypatch.setattr(
        market_data,
        "_history_from_fmp",
        lambda *_args: (_ for _ in ()).throw(AssertionError("FMP must not be called")),
    )

    rows, source = market_data.fetch_daily_history_with_source(
        "SPYI.DE", lookback_days=30, region="eu"
    )

    assert rows == []
    assert source is None


def test_us_history_can_use_entitled_fmp(monkeypatch):
    expected = [{"ts": "2026-08-04T00:00:00+00:00", "close": 123.0}]
    monkeypatch.setattr(market_data, "_cache_get", lambda _key: None)
    monkeypatch.setattr(market_data, "_cache_set", lambda *_args: None)
    monkeypatch.setattr(market_data, "_history_from_store", lambda *_args: [])
    monkeypatch.setattr(market_data, "_provider_list", lambda **_kwargs: ["fmp"])
    monkeypatch.setattr(market_data, "_history_from_fmp", lambda *_args: expected)
    monkeypatch.setattr(market_data, "_upsert_history_rows", lambda *_args: None)

    rows, source = market_data.fetch_daily_history_with_source(
        "AAPL", lookback_days=30, region="us"
    )

    assert rows == expected
    assert source == "fmp"


def test_international_history_can_use_fmp_when_ultimate_entitled(monkeypatch):
    expected = [{"ts": "2026-08-04T00:00:00+00:00", "close": 123.0}]
    monkeypatch.setattr(market_data, "_cache_get", lambda _key: None)
    monkeypatch.setattr(market_data, "_cache_set", lambda *_args: None)
    monkeypatch.setattr(market_data, "_history_from_store", lambda *_args: [])
    monkeypatch.setattr(market_data, "_provider_list", lambda **_kwargs: ["fmp"])
    monkeypatch.setattr(market_data, "fmp_supports_symbol", lambda _sym: True)
    monkeypatch.setattr(market_data, "_history_from_fmp", lambda *_args: expected)
    monkeypatch.setattr(market_data, "_upsert_history_rows", lambda *_args: None)

    rows, source = market_data.fetch_daily_history_with_source(
        "SPYI.DE", lookback_days=30, region="eu"
    )

    assert rows == expected
    assert source == "fmp"


def test_international_sync_returns_stored_rows_without_fmp(monkeypatch):
    monkeypatch.setattr(
        market_data,
        "_history_from_store",
        lambda *_args: [{"ts": "2026-08-04T00:00:00+00:00", "close": 123.0}],
    )
    monkeypatch.setattr(
        market_data,
        "_snapshot_from_fmp_quote",
        lambda *_args: (_ for _ in ()).throw(AssertionError("FMP must not be called")),
    )
    monkeypatch.setattr(market_data, "fmp_supports_symbol", lambda _sym: False)

    result = market_data.sync_daily_history("SPYI.DE", region="eu")

    assert result["ok"] is True
    assert result["source"] == "market_price_daily"
    assert result["from_store"] is True
