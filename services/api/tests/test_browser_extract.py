"""Tests for the Playwright-based subscriber-cookie body extractor
(Tier B3.c Phase 3a).

We do NOT install Playwright in CI; instead the tests exercise the
pure-Python helpers (domain_from_url, publisher_for_url, load_cookies,
is_paywall_html) directly, and mock the `fetch` function at the
public-API boundary for integration tests of the
article_extractor_engine fall-through.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

os.environ["ARTICLE_EXTRACT_ENABLED"] = "1"
os.environ["BROWSER_EXTRACT_ENABLED"] = "1"

from app.engines import article_extractor_engine as aee  # noqa: E402
from app.integrations import browser_extract as be  # noqa: E402
from app.migrations.runner import run_migrations  # noqa: E402


# ── Pure helpers ───────────────────────────────────────────────────────


def test_domain_from_url_handles_typical_inputs():
    assert be.domain_from_url("https://www.wsj.com/articles/abc") == "wsj.com"
    assert be.domain_from_url("https://bloomberg.com/news/articles/xyz") == "bloomberg.com"
    assert be.domain_from_url("http://www.WSJ.com/A") == "wsj.com"


def test_domain_from_url_handles_invalid_input():
    assert be.domain_from_url("") is None
    assert be.domain_from_url(None) is None
    assert be.domain_from_url("not a url") is None


def test_publisher_for_url_recognizes_supported_domains():
    assert be.publisher_for_url("https://www.wsj.com/articles/foo") == "wsj.com"
    assert be.publisher_for_url("https://bloomberg.com/news/xyz") == "bloomberg.com"
    # subdomain still matches
    assert be.publisher_for_url("https://markets.bloomberg.com/x") == "bloomberg.com"


def test_publisher_for_url_recognizes_dow_jones_siblings():
    """Barrons + MarketWatch are Dow Jones SSO siblings of WSJ; the
    same WSJ Digital sub authenticates all three so they share the
    cookie env var."""
    assert be.publisher_for_url("https://www.barrons.com/articles/foo") == "barrons.com"
    assert be.publisher_for_url("https://barrons.com/news/xyz") == "barrons.com"
    assert be.publisher_for_url("https://www.marketwatch.com/story/foo") == "marketwatch.com"
    assert be.publisher_for_url("https://marketwatch.com/story/xyz") == "marketwatch.com"


def test_publisher_for_url_returns_none_for_unsupported():
    assert be.publisher_for_url("https://reuters.com/x") is None
    assert be.publisher_for_url("https://ft.com/x") is None
    assert be.publisher_for_url("https://example.com/x") is None


def test_barrons_and_marketwatch_share_wsj_cookie(monkeypatch):
    """Single WSJ_COOKIE_JSON Fly secret should authenticate all three
    Dow Jones properties (wsj.com / barrons.com / marketwatch.com).
    Verified by reading the env name from _PUBLISHER_COOKIE_ENV."""
    payload = {"cookies": [{"name": "djcs", "value": "x", "domain": ".dowjones.com", "path": "/"}], "origins": []}
    monkeypatch.setenv("WSJ_COOKIE_JSON", json.dumps(payload))
    # All three should resolve to the same cookie set
    assert be.load_cookies("wsj.com") is not None
    assert be.load_cookies("barrons.com") is not None
    assert be.load_cookies("marketwatch.com") is not None
    # Bloomberg's distinct env var is unaffected
    monkeypatch.delenv("BLOOMBERG_COOKIE_JSON", raising=False)
    assert be.load_cookies("bloomberg.com") is None


def test_load_cookies_returns_none_when_env_unset(monkeypatch):
    monkeypatch.delenv("BLOOMBERG_COOKIE_JSON", raising=False)
    assert be.load_cookies("bloomberg.com") is None


def test_load_cookies_returns_none_on_invalid_publisher():
    assert be.load_cookies("nytimes.com") is None
    assert be.load_cookies("") is None


def test_load_cookies_parses_storage_state_format(monkeypatch):
    payload = {
        "cookies": [
            {"name": "blp_session", "value": "abc", "domain": ".bloomberg.com", "path": "/"},
        ],
        "origins": [],
    }
    monkeypatch.setenv("BLOOMBERG_COOKIE_JSON", json.dumps(payload))
    out = be.load_cookies("bloomberg.com")
    assert out is not None
    assert out["cookies"][0]["name"] == "blp_session"
    assert out["origins"] == []


def test_load_cookies_rejects_invalid_json(monkeypatch):
    monkeypatch.setenv("BLOOMBERG_COOKIE_JSON", "{not json}")
    assert be.load_cookies("bloomberg.com") is None


def test_load_cookies_rejects_missing_cookies_array(monkeypatch):
    monkeypatch.setenv("BLOOMBERG_COOKIE_JSON", json.dumps({"foo": "bar"}))
    assert be.load_cookies("bloomberg.com") is None


# ── Paywall heuristic ──────────────────────────────────────────────────


def test_is_paywall_html_detects_common_walls():
    walls = [
        "<html><body><h2>Subscribe to read this article</h2></body></html>",
        "<html><body>You've reached your article limit for this month.</body></html>",
        "<html><body><p>This content is for subscribers only.</p></body></html>",
        "<html><body><p>Already a subscriber? Sign in to continue.</p></body></html>",
    ]
    for w in walls:
        assert be.is_paywall_html(w), w


def test_is_paywall_html_passes_real_article_html():
    html = (
        "<html><body><article>"
        "<p>This is a real article body about market dynamics with several "
        "paragraphs of substantive analytical content discussing the Federal "
        "Reserve's recent policy actions and their implications for corporate "
        "earnings across multiple sectors.</p>"
        "</article></body></html>"
    )
    assert be.is_paywall_html(html) is False


def test_is_paywall_html_handles_empty_input():
    assert be.is_paywall_html("") is True
    assert be.is_paywall_html(None) is True


# ── fetch() short-circuits ──────────────────────────────────────────────


def test_fetch_returns_none_for_unsupported_publisher():
    """Reuters / FT / NYT URLs have no cookies in our env, so fetch
    should bail before trying to start playwright."""
    assert be.fetch("https://reuters.com/x") is None
    assert be.fetch("https://example.com/x") is None


def test_fetch_returns_none_when_cookie_missing(monkeypatch):
    """WSJ URL is supported but env var unset → fetch returns None
    without attempting browser launch."""
    monkeypatch.delenv("WSJ_COOKIE_JSON", raising=False)
    assert be.fetch("https://www.wsj.com/articles/foo") is None


# ── Engine fall-through to browser path ────────────────────────────────


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'aebe.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(
        "app.engines.article_extractor_engine.get_engine", lambda: eng,
    )
    return eng


def _insert(eng, *, url, source):
    import hashlib
    url_hash = hashlib.sha256(url.encode()).hexdigest()
    with eng.connect() as conn:
        conn.execute(
            text(
                """
                INSERT INTO news_articles_raw
                    (url_hash, url, source, headline, body_excerpt,
                     published_at, related_symbols_hint)
                VALUES (:url_hash, :url, :source, :headline, :body_excerpt,
                        :published_at, :hint)
                """
            ),
            {
                "url_hash": url_hash, "url": url, "source": source,
                "headline": f"Headline for {source} article quite long now",
                "body_excerpt": "short",  # below the 500-char gate
                "published_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
                "hint": "AAPL",
            },
        )
        conn.commit()


def test_engine_falls_through_to_browser_for_wsj(db_engine, monkeypatch):
    """When the HTTP path returns None on a wsj.com URL AND
    BROWSER_EXTRACT_ENABLED + cookie env present, the engine should
    invoke browser_extract.fetch and persist the resulting body."""
    _insert(
        db_engine,
        url="https://www.wsj.com/articles/aapl-earnings-deep-dive",
        source="WSJ",
    )
    # Force HTTP path to return None (paywall)
    monkeypatch.setattr(
        "app.integrations.article_extract.extract_from_url",
        lambda url: None,
    )
    # Force browser path to return a full body
    big_body = "A" * 1500
    captured: list[str] = []

    def _fake_browser_fetch(url):
        captured.append(url)
        return {
            "full_text": big_body,
            "char_count": len(big_body),
            "extractor": "browser+trafilatura",
            "source_url": url,
        }
    monkeypatch.setattr(
        "app.integrations.browser_extract.fetch",
        _fake_browser_fetch,
    )
    monkeypatch.setattr(
        "app.integrations.browser_extract.publisher_for_url",
        lambda url: "wsj.com",
    )
    monkeypatch.setattr(aee, "_REQUEST_SLEEP_SECS", 0.0)
    monkeypatch.setattr(aee, "BROWSER_EXTRACT_ENABLED", True)

    result = aee.run_article_extract_refresh()
    assert result["ok"] is True
    assert result["seen"] == 1
    assert result["extracted"] == 0
    assert result["extracted_browser"] == 1
    assert captured == ["https://www.wsj.com/articles/aapl-earnings-deep-dive"]

    # Confirm full_text persisted
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT full_text FROM news_articles_raw "
            "WHERE url = :u"
        ), {"u": "https://www.wsj.com/articles/aapl-earnings-deep-dive"}).fetchone()
    assert row is not None
    assert row[0] and len(row[0]) >= 1000


def test_engine_does_not_use_browser_for_unsupported_publisher(db_engine, monkeypatch):
    """A reuters.com URL whose HTTP path failed should NOT fall through
    to browser_extract (Reuters isn't paywalled — browser path would
    waste a Chromium spawn)."""
    _insert(
        db_engine,
        url="https://reuters.com/world/asia/aapl-supply-chain-update",
        source="Reuters",
    )
    monkeypatch.setattr(
        "app.integrations.article_extract.extract_from_url",
        lambda url: None,
    )
    call_log: list[str] = []
    monkeypatch.setattr(
        "app.integrations.browser_extract.fetch",
        lambda url: call_log.append(url) or None,
    )
    # publisher_for_url returns None for Reuters, so the engine should
    # never even reach the browser call.
    monkeypatch.setattr(aee, "_REQUEST_SLEEP_SECS", 0.0)
    monkeypatch.setattr(aee, "BROWSER_EXTRACT_ENABLED", True)

    result = aee.run_article_extract_refresh()
    assert result["ok"] is True
    assert result["extracted_browser"] == 0
    assert call_log == []


def test_engine_respects_browser_cap(db_engine, monkeypatch):
    """Even if 10 paywalled URLs come back from the HTTP path, the
    engine should call browser_extract at most BROWSER_EXTRACT_MAX_PER_RUN
    times within a single run."""
    for i in range(5):
        _insert(
            db_engine,
            url=f"https://www.wsj.com/articles/test-{i}",
            source="WSJ",
        )
    monkeypatch.setattr(
        "app.integrations.article_extract.extract_from_url",
        lambda url: None,
    )
    call_log: list[str] = []

    def _stub_browser(url):
        call_log.append(url)
        return {
            "full_text": "B" * 600,
            "char_count": 600,
            "extractor": "browser+trafilatura",
            "source_url": url,
        }
    monkeypatch.setattr(
        "app.integrations.browser_extract.fetch", _stub_browser,
    )
    monkeypatch.setattr(
        "app.integrations.browser_extract.publisher_for_url",
        lambda url: "wsj.com",
    )
    monkeypatch.setattr(aee, "_REQUEST_SLEEP_SECS", 0.0)
    monkeypatch.setattr(aee, "BROWSER_EXTRACT_ENABLED", True)
    monkeypatch.setattr(aee, "BROWSER_EXTRACT_MAX_PER_RUN", 3)

    result = aee.run_article_extract_refresh()
    assert result["ok"] is True
    assert result["extracted_browser"] == 3
    assert len(call_log) == 3
    assert result["short"] == 2  # other 2 fell through without browser fix
