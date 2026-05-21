"""Tests for T1-news upgrade: GDELT per-symbol fanout + Google News RSS.

Covers:
  - GDELT _domain_for: extracts domain from 'domain' field; falls back
    to urlparse on URL.
  - GDELT _row_from_article: preserves publisher_domain.
  - GDELT fetch_gdelt_for_symbol: builds the (NAME) (domain:X OR ...)
    query correctly, tags rows with related_symbols_hint=SYMBOL.
  - Google News RSS fetch_google_news_for_symbol: fans out one request
    per (symbol × domain), every row carries the asked-for domain.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.engines.news_sources.gdelt_client import (
    _domain_for,
    _row_from_article,
    fetch_gdelt_for_symbol,
)
from app.engines.news_sources.google_news_rss import fetch_google_news_for_symbol


# ---------------------------------------------------------------------------
# GDELT domain extraction
# ---------------------------------------------------------------------------

def test_gdelt_domain_from_explicit_field():
    art = {"domain": "Reuters.com", "url": "https://www.reuters.com/foo"}
    assert _domain_for(art, art["url"]) == "reuters.com"


def test_gdelt_domain_falls_back_to_url():
    art = {"url": "https://www.bloomberg.com/news/article-123"}
    assert _domain_for(art, art["url"]) == "bloomberg.com"


def test_gdelt_domain_strips_www():
    art = {"domain": "www.apnews.com"}
    assert _domain_for(art, "") == "apnews.com"


def test_gdelt_row_preserves_publisher_domain():
    """_row_from_article must carry publisher_domain through."""
    art = {
        "url": "https://www.reuters.com/business/aapl-tariff-cut-2026",
        "title": "Reuters: AAPL tariff cut to 30%",
        "domain": "reuters.com",
        "seendate": "20260212T120000Z",
        "excerpt": "The Section 232 tariff was reduced...",
    }
    row = _row_from_article(art)
    assert row is not None
    assert row["publisher_domain"] == "reuters.com"
    assert row["source"] == "gdelt"
    assert "AAPL" in row["headline"]
    assert row["body_excerpt"].startswith("The Section 232")


def test_gdelt_row_drops_when_no_title():
    art = {"url": "https://reuters.com/foo"}
    assert _row_from_article(art) is None


# ---------------------------------------------------------------------------
# GDELT per-symbol fanout — query construction
# ---------------------------------------------------------------------------

class _FakeResponse:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class _FakeRequests:
    """Captures the last call's URL + params so we can assert on the query."""
    def __init__(self, payload):
        self._payload = payload
        self.last_params = None

    def get(self, url, params=None, timeout=None):
        self.last_params = params
        return _FakeResponse(self._payload)


def test_gdelt_per_symbol_query_includes_ticker_and_domains():
    rq = _FakeRequests({"articles": [
        {"url": "https://www.reuters.com/x", "title": "X", "domain": "reuters.com"},
    ]})
    res = fetch_gdelt_for_symbol("AAPL", requests_module=rq)
    q = (rq.last_params or {}).get("query", "")
    assert "AAPL" in q
    assert "domain:reuters.com" in q
    assert "domain:bloomberg.com" in q
    assert "domain:wsj.com" in q


def test_gdelt_per_symbol_query_with_company_name():
    rq = _FakeRequests({"articles": []})
    fetch_gdelt_for_symbol("AAPL", company_name="Apple Inc", requests_module=rq)
    q = (rq.last_params or {}).get("query", "")
    assert '"Apple Inc"' in q
    assert "AAPL" in q


def test_gdelt_per_symbol_tags_rows_with_symbol():
    rq = _FakeRequests({"articles": [
        {"url": "https://www.bloomberg.com/a", "title": "Bloomberg AAPL piece",
         "domain": "bloomberg.com", "seendate": "20260520T120000Z"},
    ]})
    res = fetch_gdelt_for_symbol("AAPL", requests_module=rq)
    assert res["ok"]
    assert len(res["rows"]) == 1
    assert res["rows"][0]["related_symbols_hint"] == "AAPL"
    assert res["rows"][0]["publisher_domain"] == "bloomberg.com"


def test_gdelt_per_symbol_empty_symbol_returns_error():
    res = fetch_gdelt_for_symbol("")
    assert res["ok"] is False
    assert res["reason"] == "no_symbol"


# ---------------------------------------------------------------------------
# Google News RSS per-symbol fanout
# ---------------------------------------------------------------------------

class _FakeFeedparser:
    """Captures the URLs visited so we can assert on the site: clauses."""

    def __init__(self, entries_per_domain):
        # entries_per_domain: dict[domain, list[entry_dict]]
        self.entries_per_domain = entries_per_domain
        self.urls_visited: list[str] = []

    def parse(self, url):
        self.urls_visited.append(url)
        # Figure out which domain was queried (site:DOMAIN in URL)
        domain = None
        for d in self.entries_per_domain:
            if f"site%3A{d}" in url or f"site:{d}" in url:
                domain = d
                break
        entries = self.entries_per_domain.get(domain, []) if domain else []
        return SimpleNamespace(entries=entries)


def test_google_news_fanout_visits_each_domain():
    fp = _FakeFeedparser({"reuters.com": [], "bloomberg.com": []})
    res = fetch_google_news_for_symbol(
        "AAPL",
        domains=("reuters.com", "bloomberg.com"),
        feedparser_module=fp,
    )
    assert res["ok"]
    assert len(fp.urls_visited) == 2
    assert any("site%3Areuters.com" in u for u in fp.urls_visited)
    assert any("site%3Abloomberg.com" in u for u in fp.urls_visited)


def test_google_news_rows_carry_per_domain_publisher():
    entries = {
        "reuters.com": [
            {"title": "Reuters: AAPL tariff cut",
             "link": "https://www.reuters.com/foo",
             "published_parsed": (2026, 2, 12, 12, 0, 0, 0, 0, 0)},
        ],
        "bloomberg.com": [
            {"title": "Bloomberg: AAPL services growth",
             "link": "https://www.bloomberg.com/bar",
             "published_parsed": (2026, 5, 1, 9, 0, 0, 0, 0, 0)},
        ],
    }
    fp = _FakeFeedparser(entries)
    res = fetch_google_news_for_symbol(
        "AAPL",
        domains=("reuters.com", "bloomberg.com"),
        feedparser_module=fp,
    )
    assert len(res["rows"]) == 2
    by_domain = {r["publisher_domain"]: r for r in res["rows"]}
    assert by_domain["reuters.com"]["headline"].startswith("Reuters")
    assert by_domain["bloomberg.com"]["headline"].startswith("Bloomberg")
    for r in res["rows"]:
        assert r["related_symbols_hint"] == "AAPL"
        assert r["source"] == "google_news"


def test_google_news_respects_since_cutoff():
    """Articles older than `since` should be dropped."""
    entries = {
        "reuters.com": [
            {"title": "Old", "link": "u1",
             "published_parsed": (2020, 1, 1, 0, 0, 0, 0, 0, 0)},
            {"title": "Recent", "link": "u2",
             "published_parsed": (2026, 5, 1, 0, 0, 0, 0, 0, 0)},
        ],
    }
    fp = _FakeFeedparser(entries)
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)
    res = fetch_google_news_for_symbol(
        "AAPL",
        domains=("reuters.com",),
        since=since,
        feedparser_module=fp,
    )
    titles = [r["headline"] for r in res["rows"]]
    assert "Recent" in titles
    assert "Old" not in titles


def test_google_news_empty_symbol_returns_error():
    res = fetch_google_news_for_symbol("")
    assert res["ok"] is False
