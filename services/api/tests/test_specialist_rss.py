"""Tests for B1.b — specialist trade-pub RSS fetcher + tier promotion."""
from __future__ import annotations

from datetime import datetime, timezone

from app.engines.news_sources import specialist_rss


# ── Feed fetcher (mocked feedparser) ──────────────────────────────────


class _FakeEntry:
    def __init__(self, title, link, summary="", published="2026-05-20T10:00:00+00:00"):
        self.title = title
        self.link = link
        self.summary = summary
        self.published = published
        self.published_parsed = (2026, 5, 20, 10, 0, 0, 0, 0, 0)


class _FakeFeed:
    def __init__(self, entries):
        self.entries = entries


class _FakeFeedparser:
    """Maps feed URL -> entries list. Useful for per-URL responses."""
    def __init__(self, url_to_entries):
        self.url_to_entries = url_to_entries

    def parse(self, url):
        return _FakeFeed(self.url_to_entries.get(url, []))


def test_fetch_specialist_returns_normalized_rows():
    feeds = [
        ("endpoints_news", "https://endpts.com/feed/"),
        ("stat_news", "https://www.statnews.com/feed/"),
    ]
    url_to_entries = {
        "https://endpts.com/feed/": [
            _FakeEntry(
                title="Moderna sets PDUFA target date for next-gen flu vaccine",
                link="https://endpts.com/moderna-flu/",
                summary="Endpoints biotech roundup mentions $MRNA filing accepted.",
            ),
        ],
        "https://www.statnews.com/feed/": [
            _FakeEntry(
                title="FDA AdCom split on Alzheimer's drug",
                link="https://www.statnews.com/2026/05/20/adcom-alz/",
                summary="STAT analysis of the vote.",
            ),
        ],
    }
    out = specialist_rss.fetch_specialist(
        feedparser_module=_FakeFeedparser(url_to_entries),
        feeds=feeds,
    )
    assert out["ok"] is True
    assert len(out["rows"]) == 2
    rows_by_source = {r["source"]: r for r in out["rows"]}
    assert "endpoints_news" in rows_by_source
    assert "stat_news" in rows_by_source
    # Body excerpt should be set; URL preserved
    assert rows_by_source["endpoints_news"]["url"] == "https://endpts.com/moderna-flu/"
    # NYSE/NASDAQ-style ticker mention extracted from body (cashtag isn't
    # the trigger here — the body uses $MRNA which isn't NYSE-form. So
    # related_symbols_hint will be None for THIS specific summary.)


def test_fetch_specialist_extracts_nyse_style_ticker():
    feeds = [("modern_healthcare", "https://www.modernhealthcare.com/feed")]
    entries = [
        _FakeEntry(
            title="Big Pharma deal hits regulators",
            link="https://www.modernhealthcare.com/article/12345",
            summary="Pfizer (NYSE: PFE) announced an acquisition of XYZ.",
        ),
    ]
    out = specialist_rss.fetch_specialist(
        feedparser_module=_FakeFeedparser(
            {"https://www.modernhealthcare.com/feed": entries}
        ),
        feeds=feeds,
    )
    assert out["rows"][0]["related_symbols_hint"] == "PFE"


def test_fetch_specialist_per_feed_error_is_swallowed():
    """One feed failing must not stop the rest."""
    feeds = [
        ("dead_feed", "https://invalid.example.com/feed"),
        ("good_feed", "https://endpts.com/feed/"),
    ]

    class _Mixed:
        def parse(self, url):
            if "invalid" in url:
                raise RuntimeError("DNS lookup failed")
            return _FakeFeed([
                _FakeEntry("Working entry", "https://endpts.com/x", "Body")
            ])

    out = specialist_rss.fetch_specialist(
        feedparser_module=_Mixed(),
        feeds=feeds,
    )
    assert out["ok"] is True
    assert len(out["rows"]) == 1
    assert "dead_feed" in out["feed_errors"]
    assert "parse_error" in out["feed_errors"]["dead_feed"]


def test_fetch_specialist_skips_entries_without_title_or_link():
    feeds = [("ep", "https://x.example.com/")]
    entries = [
        _FakeEntry(title="", link="https://x.example.com/no-title"),  # bad
        _FakeEntry(title="Real title", link=""),                        # bad
        _FakeEntry(title="Good", link="https://x.example.com/good"),    # good
    ]
    out = specialist_rss.fetch_specialist(
        feedparser_module=_FakeFeedparser({"https://x.example.com/": entries}),
        feeds=feeds,
    )
    assert len(out["rows"]) == 1
    assert out["rows"][0]["url"].endswith("/good")


def test_extra_feeds_env_var(monkeypatch):
    """`NEWS_INGESTION_SPECIALIST_EXTRA_FEEDS` adds feeds without code change.
    Entries missing a `|` separator are silently dropped; valid pairs append
    to the default registry."""
    monkeypatch.setenv(
        "NEWS_INGESTION_SPECIALIST_EXTRA_FEEDS",
        "my_pub|https://my.example.com/rss,broken_feed_no_pipe,another|https://b.example.com/feed",
    )
    resolved = specialist_rss._resolve_feeds()
    # Default feeds plus the two well-formed overrides
    assert ("my_pub", "https://my.example.com/rss") in resolved
    assert ("another", "https://b.example.com/feed") in resolved
    # The pipe-less entry is dropped
    assert not any(name == "broken_feed_no_pipe" for name, _ in resolved)


# ── publisher_credibility — Tier 1 promotion ──────────────────────────


def test_publisher_credibility_promotes_specialist_pubs_to_tier_1():
    from app.engines.publisher_credibility import TIER_1, DOMAIN_TIER_MAP
    # Name-based (matches how specialist_rss tags source)
    assert "endpoints_news" in TIER_1
    assert "stat_news" in TIER_1
    assert "fierce_biotech" in TIER_1
    assert "modern_healthcare" in TIER_1
    # Domain-based (catches GDELT-syndicated specialist articles)
    assert DOMAIN_TIER_MAP.get("endpts.com") == 1
    assert DOMAIN_TIER_MAP.get("statnews.com") == 1
    assert DOMAIN_TIER_MAP.get("fiercebiotech.com") == 1
    assert DOMAIN_TIER_MAP.get("modernhealthcare.com") == 1
