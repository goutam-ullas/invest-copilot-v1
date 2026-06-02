"""Tests for HTML stripping in the news pipeline.

Covers:
  - _textutil.strip_html: tags → space, entity decode, whitespace collapse,
    None/empty handling, numeric-entity drop, idempotency, never-raises.
  - Each news_sources/*.py _row_from_entry/_row_from_article strips HTML
    from headline + body_excerpt before returning the row.
  - Read-path defensive strip in news_summarizer.get_recent_news.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text

from app.engines.news_sources._textutil import clean_or_none, strip_html
from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# strip_html unit tests
# ---------------------------------------------------------------------------

def test_strip_html_none_and_empty():
    assert strip_html(None) == ""
    assert strip_html("") == ""
    assert strip_html("   ") == ""


def test_strip_html_drops_anchor_tag():
    # The canonical Google News RSS description shape.
    raw = '<a href="https://news.google.com/rss/articles/CBM123">LULU.CA | lululemon athletica inc.</a>'
    assert strip_html(raw) == "LULU.CA | lululemon athletica inc."


def test_strip_html_globenewswire_paragraphs():
    raw = "<p>Company X reports record revenue.</p><p>CEO comments follow.</p>"
    assert strip_html(raw) == "Company X reports record revenue. CEO comments follow."


def test_strip_html_decodes_named_entities():
    assert strip_html("AT&amp;T &amp; Verizon") == "AT&T & Verizon"
    assert strip_html("rev &gt; cost &lt; debt") == "rev > cost < debt"
    assert strip_html("she said &quot;hi&quot;") == 'she said "hi"'
    assert strip_html("Apple&#39;s quarter") == "Apple's quarter"
    assert strip_html("a&nbsp;b") == "a b"


def test_strip_html_drops_truncated_trailing_anchor():
    # A Google News `<a href="…base64…">` truncated at the excerpt-length cap,
    # i.e. NO closing `>`. The complete-tag rule can't match it; the
    # trailing-open-tag rule must drop the dangling anchor.
    raw = 'Lululemon ends proxy battle <a href="https://news.google.com/rss/articles/CBMixAFBVV95cUx'
    assert strip_html(raw) == "Lululemon ends proxy battle"
    # A leading-only `<p` with no close at end of a short field.
    assert strip_html("Headline text <p") == "Headline text"
    # A bare comparison "<" must NOT be eaten (first char is not tag-like).
    assert strip_html("revenue < cost next year") == "revenue < cost next year"
    assert strip_html("trial result P<0.05 significant") == "trial result P<0.05 significant"


def test_strip_html_drops_remaining_numeric_entities():
    # Matches the frontend's conservative behavior (only common named set
    # decoded; other numeric entities dropped).
    assert strip_html("smart&#8217;quote") == "smartquote"
    assert strip_html("x&#x2019;y") == "xy"


def test_strip_html_collapses_whitespace():
    assert strip_html("a   b\n\tc") == "a b c"
    assert strip_html("<p>a</p>\n<p>b</p>") == "a b"


def test_strip_html_plain_text_unchanged_and_idempotent():
    plain = "Lululemon shares rally after Q1 beat"
    assert strip_html(plain) == plain
    # Ampersand without an entity terminator must NOT be mangled.
    assert strip_html("Tom & Jerry") == "Tom & Jerry"
    # Idempotent — stripping cleaned text is a no-op.
    once = strip_html('<a href="x">A&amp;B</a>')
    assert strip_html(once) == once == "A&B"


def test_strip_html_never_raises_on_weird_input():
    class Boom:
        def __str__(self):
            raise ValueError("nope")

    # str() blows up internally; helper must degrade, not propagate.
    assert strip_html(Boom()) == ""


def test_clean_or_none():
    assert clean_or_none(None) is None
    assert clean_or_none("<p></p>") is None
    assert clean_or_none("<p>x</p>") == "x"


# ---------------------------------------------------------------------------
# Source-module ingestion strips
# ---------------------------------------------------------------------------

def test_google_news_row_strips_html():
    from app.engines.news_sources.google_news_rss import _row_from_entry

    entry = SimpleNamespace(
        title="<a href='http://news.google.com/x'>Lululemon Q1 beat</a>",
        link="https://example.com/article",
        summary='<a href="http://news.google.com/y">LULU | lululemon athletica</a>&nbsp;',
        published="Mon, 01 Jun 2026 12:00:00 GMT",
    )
    row = _row_from_entry(entry, "LULU", "reuters.com")
    assert row is not None
    assert row["headline"] == "Lululemon Q1 beat"
    assert row["body_excerpt"] == "LULU | lululemon athletica"
    assert "<" not in row["headline"] and "<" not in (row["body_excerpt"] or "")


def test_yahoo_row_strips_html():
    from app.engines.news_sources.yahoo_rss import _row_from_entry

    entry = {
        "title": "Apple &amp; Co. raise guidance",
        "link": "https://example.com/a",
        "summary": "<p>Strong iPhone demand.</p>",
        "published": "Mon, 01 Jun 2026 12:00:00 GMT",
    }
    row = _row_from_entry(entry, "AAPL")
    assert row["headline"] == "Apple & Co. raise guidance"
    assert row["body_excerpt"] == "Strong iPhone demand."


def test_prwire_row_strips_html_and_still_extracts_tickers():
    from app.engines.news_sources.prwire_rss import _row_from_entry

    entry = {
        "title": "<p>Acme Corp (NASDAQ: ACME) reports results</p>",
        "link": "https://example.com/pr",
        "summary": "<p>Revenue up &amp; margins expand.</p>",
        "published": "Mon, 01 Jun 2026 12:00:00 GMT",
    }
    row = _row_from_entry(entry, "prnewswire")
    assert row["headline"] == "Acme Corp (NASDAQ: ACME) reports results"
    assert row["body_excerpt"] == "Revenue up & margins expand."
    # Ticker extraction still works on the stripped text.
    assert row["related_symbols_hint"] == "ACME"


def test_specialist_row_strips_html():
    from app.engines.news_sources.specialist_rss import _row_from_entry

    entry = {
        "title": "<b>Endpoints:</b> FDA accepts BLA",
        "link": "https://example.com/e",
        "summary": "<p>Filing &gt; expectations.</p>",
        "published": "Mon, 01 Jun 2026 12:00:00 GMT",
    }
    row = _row_from_entry(entry, "endpoints_news")
    assert row["headline"] == "Endpoints: FDA accepts BLA"
    assert row["body_excerpt"] == "Filing > expectations."


def test_gdelt_row_strips_html():
    from app.engines.news_sources.gdelt_client import _row_from_article

    art = {
        "url": "https://www.reuters.com/x",
        "title": "Reuters: AAPL &amp; peers rally",
        "domain": "reuters.com",
        "seendate": "20260601T120000Z",
        "excerpt": "<p>Section 232 resolved.</p>",
    }
    row = _row_from_article(art)
    assert row["headline"] == "Reuters: AAPL & peers rally"
    assert row["body_excerpt"] == "Section 232 resolved."


def test_polygon_row_strips_html():
    from app.engines.news_sources.polygon_news import _row_from_article

    art = {
        "article_url": "https://example.com/p",
        "title": "MSFT &amp; cloud growth",
        "description": "<p>Azure up 30%.</p>",
        "tickers": ["MSFT"],
        "published_utc": "2026-06-01T12:00:00Z",
    }
    row = _row_from_article(art)
    assert row["headline"] == "MSFT & cloud growth"
    assert row["body_excerpt"] == "Azure up 30%."


# ---------------------------------------------------------------------------
# Read-path defensive strip
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def test_get_recent_news_strips_stored_html(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.news_summarizer.get_engine", lambda: db_engine)
    # Insert a dirty row directly (simulating a pre-strip ingestion).
    with db_engine.connect() as conn:
        conn.execute(
            text(
                """
                INSERT INTO news_articles_raw
                    (url_hash, url, source, headline, body_excerpt,
                     published_at, related_symbols_hint, classification_status)
                VALUES (:h, :u, :s, :hl, :be, :p, :hint, 'pending')
                """
            ),
            {
                "h": "hash1",
                "u": "https://example.com/lulu",
                "s": "google_news",
                "hl": "<a href='http://news.google.com/x'>Lululemon raises guidance after Q1 beat</a>",
                "be": '<a href="http://x">LULU | lululemon athletica inc.</a>&nbsp;more',
                "p": "2099-01-01T00:00:00+00:00",
                "hint": "LULU",
            },
        )
        conn.commit()

    from app.engines.news_summarizer import get_recent_news

    articles = get_recent_news("LULU", include_pr_wires=True)
    assert len(articles) == 1
    a = articles[0]
    assert "<" not in a["headline"]
    assert a["headline"] == "Lululemon raises guidance after Q1 beat"
    assert "<" not in (a["body_excerpt"] or "")
    assert a["body_excerpt"] == "LULU | lululemon athletica inc. more"
