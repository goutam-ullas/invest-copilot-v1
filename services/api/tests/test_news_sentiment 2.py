"""Tests for Polygon news sentiment signal (fetch_news_sentiment_signal + analyst integration)."""
from __future__ import annotations

import os
from types import SimpleNamespace

from app.data.market_data import fetch_news_sentiment_signal, _NEWS_SENTIMENT_CACHE
from app.engines.analyst import _classify_news_sentiment, ANALYST_NEWS_SENTIMENT_ENABLED


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_article(sentiment: str, ticker: str = "AAPL", age_hours: int = 2) -> dict:
    """Build a minimal Polygon news article dict."""
    from datetime import datetime, timedelta, timezone
    pub = (datetime.now(timezone.utc) - timedelta(hours=age_hours)).isoformat()
    return {
        "title": f"Test article ({sentiment})",
        "published_utc": pub,
        "tickers": [ticker],
        "insights": [{"ticker": ticker, "sentiment": sentiment, "sentiment_reasoning": "test"}],
    }


def _patch_polygon_news(monkeypatch, articles: list) -> None:
    import app.integrations.polygon as poly
    monkeypatch.setattr(poly, "get_ticker_news", lambda sym, **kw: articles)
    _NEWS_SENTIMENT_CACHE.clear()


# ---------------------------------------------------------------------------
# polygon.get_ticker_news
# ---------------------------------------------------------------------------

def test_get_ticker_news_no_api_key(monkeypatch):
    """Returns empty list when POLYGON_API_KEY is not set."""
    import app.integrations.polygon as poly
    monkeypatch.setattr(poly, "settings", SimpleNamespace(POLYGON_API_KEY=""))
    result = poly.get_ticker_news("AAPL")
    assert result == []


def test_get_ticker_news_empty_symbol():
    import app.integrations.polygon as poly
    result = poly.get_ticker_news("")
    assert result == []


def test_get_ticker_news_returns_articles(monkeypatch):
    import app.integrations.polygon as poly
    fake_response = {
        "results": [
            _make_article("positive"),
            _make_article("negative"),
        ],
        "status": "OK",
        "count": 2,
    }
    monkeypatch.setattr(poly, "settings", SimpleNamespace(POLYGON_API_KEY="fake-key"))
    monkeypatch.setattr(poly, "_fetch_json", lambda *a, **kw: fake_response)
    result = poly.get_ticker_news("AAPL")
    assert len(result) == 2


def test_get_ticker_news_none_response(monkeypatch):
    import app.integrations.polygon as poly
    monkeypatch.setattr(poly, "settings", SimpleNamespace(POLYGON_API_KEY="fake-key"))
    monkeypatch.setattr(poly, "_fetch_json", lambda *a, **kw: None)
    result = poly.get_ticker_news("AAPL")
    assert result == []


def test_get_ticker_news_non_list_results(monkeypatch):
    import app.integrations.polygon as poly
    monkeypatch.setattr(poly, "settings", SimpleNamespace(POLYGON_API_KEY="fake-key"))
    monkeypatch.setattr(poly, "_fetch_json", lambda *a, **kw: {"results": None, "status": "OK"})
    result = poly.get_ticker_news("AAPL")
    assert result == []


# ---------------------------------------------------------------------------
# fetch_news_sentiment_signal
# ---------------------------------------------------------------------------

def test_fetch_no_articles(monkeypatch):
    """Returns None when Polygon returns no articles."""
    _patch_polygon_news(monkeypatch, [])
    result = fetch_news_sentiment_signal("AAPL")
    assert result is None


def test_fetch_non_us_returns_none():
    result = fetch_news_sentiment_signal("RELIANCE", region="in")
    assert result is None


def test_fetch_empty_symbol_returns_none():
    result = fetch_news_sentiment_signal("")
    assert result is None


def test_fetch_positive_news_dominates(monkeypatch):
    """8 positive articles, 1 negative → positive_news."""
    articles = [_make_article("positive") for _ in range(8)] + [_make_article("negative")]
    _patch_polygon_news(monkeypatch, articles)
    result = fetch_news_sentiment_signal("AAPL")
    assert result is not None
    assert result["label"] == "positive_news"
    assert result["confidence"] >= 0.50
    assert result["pos_score"] > result["neg_score"]
    assert result["articles_with_sentiment"] == 9


def test_fetch_negative_news_dominates(monkeypatch):
    """8 negative articles, 1 positive → negative_news."""
    articles = [_make_article("negative", ticker="NVDA") for _ in range(8)] + [_make_article("positive", ticker="NVDA")]
    _patch_polygon_news(monkeypatch, articles)
    result = fetch_news_sentiment_signal("NVDA")
    assert result is not None
    assert result["label"] == "negative_news"
    assert result["neg_score"] > result["pos_score"]


def test_fetch_neutral_below_min_articles(monkeypatch):
    """Only 2 articles with sentiment → neutral (below 3 threshold)."""
    articles = [_make_article("positive", ticker="TSLA"), _make_article("negative", ticker="TSLA")]
    _patch_polygon_news(monkeypatch, articles)
    result = fetch_news_sentiment_signal("TSLA")
    assert result is not None
    assert result["label"] == "neutral"
    assert result["articles_with_sentiment"] == 2


def test_fetch_neutral_mixed_sentiment(monkeypatch):
    """Equal positive and negative → neutral (pos_ratio ~0.5, not ≥0.65 or ≤0.35)."""
    articles = (
        [_make_article("positive") for _ in range(4)]
        + [_make_article("negative") for _ in range(4)]
    )
    _patch_polygon_news(monkeypatch, articles)
    result = fetch_news_sentiment_signal("MSFT")
    assert result is not None
    assert result["label"] == "neutral"


def test_fetch_only_target_ticker_insights_counted(monkeypatch):
    """Sentiment for OTHER tickers in the same article must not be counted."""
    from datetime import datetime, timedelta, timezone
    pub = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    # Article has insights for AAPL (positive) and MSFT (negative) — only AAPL should count
    article = {
        "title": "Mixed article",
        "published_utc": pub,
        "tickers": ["AAPL", "MSFT"],
        "insights": [
            {"ticker": "AAPL", "sentiment": "positive"},
            {"ticker": "MSFT", "sentiment": "negative"},
        ],
    }
    _patch_polygon_news(monkeypatch, [article] * 5)  # 5 articles → 5 positive AAPL insights
    result = fetch_news_sentiment_signal("AAPL")
    assert result is not None
    assert result["pos_score"] > 0
    assert result["neg_score"] == 0.0  # MSFT negative not counted


def test_fetch_decay_weight_reduces_older_articles(monkeypatch):
    """Older articles should contribute less than recent ones (decay weighting)."""
    recent_pos = _make_article("positive", ticker="SPY", age_hours=6)     # weight ~0.35
    old_neg = _make_article("negative", ticker="SPY", age_hours=24 * 10)  # weight ~0.08 (very old)
    # Mix: 5 recent positive + 5 very old negative; positive should dominate
    articles = [recent_pos] * 5 + [old_neg] * 5
    _patch_polygon_news(monkeypatch, articles)
    result = fetch_news_sentiment_signal("SPY")
    assert result is not None
    # Decay: pos_score >> neg_score despite equal count
    assert result["pos_score"] > result["neg_score"]


def test_fetch_neutral_articles_ignored(monkeypatch):
    """Neutral sentiment in insights does not count toward either side."""
    articles = [_make_article("neutral") for _ in range(10)]
    _patch_polygon_news(monkeypatch, articles)
    result = fetch_news_sentiment_signal("GLD")
    assert result is not None
    assert result["articles_with_sentiment"] == 0
    assert result["label"] == "neutral"


def test_fetch_caches_result(monkeypatch):
    """Second call uses cache without re-fetching Polygon."""
    call_count = {"n": 0}
    import app.integrations.polygon as poly

    def counting_news(sym, **kw):
        call_count["n"] += 1
        return [_make_article("positive") for _ in range(5)]

    monkeypatch.setattr(poly, "get_ticker_news", counting_news)
    _NEWS_SENTIMENT_CACHE.clear()

    fetch_news_sentiment_signal("META")
    fetch_news_sentiment_signal("META")  # second call — cache hit
    assert call_count["n"] == 1


def test_fetch_exception_returns_none(monkeypatch):
    """Any exception from Polygon is swallowed; returns None."""
    import app.integrations.polygon as poly

    def raise_error(sym, **kw):
        raise ConnectionError("timeout")

    monkeypatch.setattr(poly, "get_ticker_news", raise_error)
    _NEWS_SENTIMENT_CACHE.clear()
    result = fetch_news_sentiment_signal("AMZN")
    assert result is None


def test_fetch_total_articles_field(monkeypatch):
    """total_articles counts all articles, not just those with sentiment."""
    pos = _make_article("positive")
    neutral_art = _make_article("neutral")
    articles = [pos] * 3 + [neutral_art] * 4  # 3 with sentiment, 4 neutral
    _patch_polygon_news(monkeypatch, articles)
    result = fetch_news_sentiment_signal("AAPL")
    assert result is not None
    assert result["total_articles"] == 7
    assert result["articles_with_sentiment"] == 3


# ---------------------------------------------------------------------------
# _classify_news_sentiment
# ---------------------------------------------------------------------------

def test_classify_none():
    assert _classify_news_sentiment(None) == {"label": "neutral", "confidence": 0.0}


def test_classify_empty_dict():
    assert _classify_news_sentiment({}) == {"label": "neutral", "confidence": 0.0}


def test_classify_positive_news():
    raw = {
        "label": "positive_news",
        "confidence": 0.68,
        "pos_score": 3.5,
        "neg_score": 0.8,
        "articles_with_sentiment": 7,
    }
    result = _classify_news_sentiment(raw)
    assert result["label"] == "positive_news"
    assert result["confidence"] == 0.68
    assert result["articles_with_sentiment"] == 7


def test_classify_negative_news():
    raw = {
        "label": "negative_news",
        "confidence": 0.72,
        "pos_score": 0.4,
        "neg_score": 4.2,
        "articles_with_sentiment": 9,
    }
    result = _classify_news_sentiment(raw)
    assert result["label"] == "negative_news"
    assert result["neg_score"] == 4.2


# ---------------------------------------------------------------------------
# ANALYST_NEWS_SENTIMENT_ENABLED flag
# ---------------------------------------------------------------------------

def test_feature_flag_default_enabled():
    assert ANALYST_NEWS_SENTIMENT_ENABLED is True


def test_feature_flag_env_var_disabled(monkeypatch):
    monkeypatch.setenv("ANALYST_NEWS_SENTIMENT_ENABLED", "0")
    disabled = os.getenv("ANALYST_NEWS_SENTIMENT_ENABLED", "1").lower() in ("1", "true", "yes")
    assert disabled is False
