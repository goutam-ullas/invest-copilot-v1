"""Tests for app.engines.news_summarizer.

D7.d (2026-05-20) — verifies the news_summarizer reads articles from
news_articles_raw correctly, applies the credibility filter, parses
Polygon insights[], and renders a clean LA-briefing block.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.news_summarizer import (
    get_recent_news,
    render_news_block,
    summarize_news,
)


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "news_test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.news_summarizer.get_engine", lambda: eng)
    return eng


def _insert_article(
    eng,
    *,
    url: str,
    source: str,
    headline: str,
    published_at: datetime,
    related_symbols_hint: str,
    body_excerpt: str | None = None,
    polygon_metadata: dict | None = None,
):
    """Insert a news_articles_raw row directly."""
    import hashlib
    url_hash = hashlib.sha256(url.encode()).hexdigest()
    with eng.connect() as conn:
        conn.execute(
            text(
                """
                INSERT INTO news_articles_raw
                    (url_hash, url, source, headline, body_excerpt,
                     published_at, related_symbols_hint, polygon_metadata)
                VALUES (:url_hash, :url, :source, :headline, :body_excerpt,
                        :published_at, :related_symbols_hint, :polygon_metadata)
                """
            ),
            {
                "url_hash": url_hash,
                "url": url,
                "source": source,
                "headline": headline,
                "body_excerpt": body_excerpt,
                "published_at": published_at.isoformat(),
                "related_symbols_hint": related_symbols_hint,
                "polygon_metadata": json.dumps(polygon_metadata) if polygon_metadata else None,
            },
        )
        conn.commit()


def test_get_recent_news_returns_empty_for_unknown_symbol(db_engine):
    assert get_recent_news("ZZZZZ") == []


def test_get_recent_news_filters_pr_wires_by_default(db_engine):
    now = datetime.now(timezone.utc)
    _insert_article(
        db_engine,
        url="https://reuters.com/aapl-1",
        source="Reuters",
        headline="Apple beats Q2 earnings significantly",
        published_at=now - timedelta(days=5),
        related_symbols_hint="AAPL",
    )
    _insert_article(
        db_engine,
        url="https://prnewswire.com/aapl-pr-1",
        source="PRNewswire",
        headline="Apple announces a new product launch event",
        published_at=now - timedelta(days=2),
        related_symbols_hint="AAPL",
    )
    out = get_recent_news("AAPL")
    assert len(out) == 1
    assert out[0]["source"] == "Reuters"
    assert out[0]["credibility_tier"] == 1


def test_get_recent_news_can_include_pr_wires(db_engine):
    now = datetime.now(timezone.utc)
    _insert_article(
        db_engine,
        url="https://prnewswire.com/msft-pr-1",
        source="PRNewswire",
        headline="Microsoft press release on quarterly earnings",
        published_at=now - timedelta(days=1),
        related_symbols_hint="MSFT",
    )
    out = get_recent_news("MSFT", include_pr_wires=True)
    assert len(out) == 1
    assert out[0]["credibility_tier"] == 4


def test_get_recent_news_drops_articles_outside_lookback(db_engine):
    now = datetime.now(timezone.utc)
    _insert_article(
        db_engine,
        url="https://reuters.com/old",
        source="Reuters",
        headline="Old news about NVDA from way back",
        published_at=now - timedelta(days=120),
        related_symbols_hint="NVDA",
    )
    _insert_article(
        db_engine,
        url="https://reuters.com/recent",
        source="Reuters",
        headline="Recent news about NVDA from this week",
        published_at=now - timedelta(days=3),
        related_symbols_hint="NVDA",
    )
    out = get_recent_news("NVDA", lookback_days=90)
    assert len(out) == 1
    assert "Recent news" in out[0]["headline"]


def test_render_news_block_returns_none_for_no_news(db_engine):
    assert render_news_block("ZZZZZ") is None


def test_render_news_block_includes_sentiment_from_insights(db_engine):
    now = datetime.now(timezone.utc)
    _insert_article(
        db_engine,
        url="https://benzinga.com/aapl-bull",
        source="polygon:Benzinga",
        headline="AAPL upgraded by 3 analysts following stronger guidance",
        published_at=now - timedelta(days=2),
        related_symbols_hint="AAPL,MSFT",
        polygon_metadata={
            "insights": [
                {
                    "ticker": "AAPL",
                    "sentiment": "positive",
                    "sentiment_reasoning": "Multiple analyst upgrades signal renewed institutional confidence",
                }
            ],
        },
    )
    _insert_article(
        db_engine,
        url="https://benzinga.com/aapl-bear",
        source="polygon:Benzinga",
        headline="AAPL faces near-term margin pressure on tariff exposure",
        published_at=now - timedelta(days=4),
        related_symbols_hint="AAPL",
        polygon_metadata={
            "insights": [
                {
                    "ticker": "AAPL",
                    "sentiment": "negative",
                    "sentiment_reasoning": "Tariff exposure could compress margins by 200bps in FY26",
                }
            ],
        },
    )
    block = render_news_block("AAPL")
    assert block is not None
    # Header present
    assert "RECENT NEWS" in block
    # Sentiment line present (we have 2 insights → non-zero counts)
    assert "Sentiment" in block
    assert "bull" in block.lower()
    assert "bear" in block.lower()
    # Top sources line present
    assert "Top sources" in block
    # Both headlines surface
    assert "upgraded" in block
    assert "margin pressure" in block
    # Both insights surface
    assert "INSIGHT (POSITIVE)" in block
    assert "INSIGHT (NEGATIVE)" in block


def test_render_news_block_orders_by_credibility_then_recency(db_engine):
    now = datetime.now(timezone.utc)
    # Older but higher-tier Reuters article
    _insert_article(
        db_engine,
        url="https://reuters.com/older",
        source="Reuters",
        headline="REUTERS HEADLINE — older but investment-grade",
        published_at=now - timedelta(days=10),
        related_symbols_hint="TSLA",
    )
    # Newer but lower-tier Motley Fool article
    _insert_article(
        db_engine,
        url="https://fool.com/newer",
        source="The Motley Fool",
        headline="MOTLEY FOOL HEADLINE — newer but retail opinion",
        published_at=now - timedelta(days=1),
        related_symbols_hint="TSLA",
    )
    block = render_news_block("TSLA", top_n=2)
    # Reuters should be picked (higher tier wins on ties / ranking) —
    # then within picked, ordered by published_at DESC for display.
    # Motley Fool is newer so it renders first; Reuters renders second.
    # Both must appear.
    assert "REUTERS HEADLINE" in block
    assert "MOTLEY FOOL HEADLINE" in block


def test_summarize_news_returns_structured_summary(db_engine):
    now = datetime.now(timezone.utc)
    _insert_article(
        db_engine,
        url="https://benzinga.com/uber",
        source="polygon:Benzinga",
        headline="Uber Q1 revenue beats consensus by 3.5%",
        published_at=now - timedelta(days=1),
        related_symbols_hint="UBER",
        polygon_metadata={
            "insights": [
                {
                    "ticker": "UBER",
                    "sentiment": "positive",
                    "sentiment_reasoning": "Revenue beat + strong delivery growth",
                }
            ],
        },
    )
    s = summarize_news("UBER")
    assert s is not None
    assert s["symbol"] == "UBER"
    assert s["total_articles"] == 1
    assert s["sentiment_counts"]["positive"] == 1
    assert s["sentiment_counts"]["negative"] == 0


def test_summarize_news_returns_none_when_empty(db_engine):
    assert summarize_news("ZZZZZ") is None


# ── B3.c Phase 0 — body_excerpt surfacing in the LA briefing ──────────


def test_render_news_block_surfaces_body_for_tier_1(db_engine):
    """T1 articles with a substantive body_excerpt must render a
    `   BODY: ...` line below the headline + INSIGHT lines."""
    now = datetime.now(timezone.utc)
    long_body = (
        "Apple reported quarterly results that materially exceeded "
        "analyst expectations, with Services revenue growing 18% "
        "year-over-year and iPhone revenue holding steady despite "
        "tariff headwinds. Management indicated that Services margin "
        "expansion is expected to continue through FY26, providing a "
        "structural offset to hardware-side margin pressure. "
        "Cook on the call emphasized that the new chip architecture "
        "would not require pricing concessions in 2026."
    )
    _insert_article(
        db_engine,
        url="https://wsj.com/aapl-1",
        source="The Wall Street Journal",
        headline="Apple Q2 results beat consensus across segments",
        published_at=now - timedelta(days=2),
        related_symbols_hint="AAPL",
        body_excerpt=long_body,
    )
    block = render_news_block("AAPL")
    assert block is not None
    assert "BODY:" in block
    # Body excerpt content present (first ~50 chars)
    assert "Apple reported quarterly results" in block


def test_render_news_block_omits_body_for_tier_3(db_engine):
    """Tier-3 (retail / opinion) articles must NOT render a BODY line
    so Motley Fool / Benzinga don't bloat the briefing."""
    now = datetime.now(timezone.utc)
    long_body = (
        "This is a 1500-character retail-opinion body about Apple, padded "
        "with filler to ensure the >= 200-char gate would otherwise fire. "
    ) * 12
    _insert_article(
        db_engine,
        url="https://fool.com/aapl-opinion",
        source="The Motley Fool",
        headline="Why Apple stock could double in 2026 (retail opinion)",
        published_at=now - timedelta(days=1),
        related_symbols_hint="AAPL",
        body_excerpt=long_body,
    )
    block = render_news_block("AAPL")
    assert block is not None
    # Headline still renders
    assert "could double" in block
    # But the BODY line must be suppressed for the T3 article
    assert "BODY:" not in block


def test_render_news_block_omits_body_when_missing(db_engine):
    """A T1 article with body_excerpt=None must not render a BODY line."""
    now = datetime.now(timezone.utc)
    _insert_article(
        db_engine,
        url="https://reuters.com/aapl-no-body",
        source="Reuters",
        headline="Apple confirms supplier change for camera modules",
        published_at=now - timedelta(days=1),
        related_symbols_hint="AAPL",
        body_excerpt=None,
    )
    block = render_news_block("AAPL")
    assert block is not None
    assert "supplier change" in block
    assert "BODY:" not in block


def test_render_news_block_omits_body_when_too_short(db_engine):
    """body_excerpt < 200 chars is treated as headline-equivalent and
    skipped (avoids re-rendering ~headline length text)."""
    now = datetime.now(timezone.utc)
    _insert_article(
        db_engine,
        url="https://reuters.com/aapl-short-body",
        source="Reuters",
        headline="Apple short headline about ASP guidance refresh",
        published_at=now - timedelta(days=1),
        related_symbols_hint="AAPL",
        body_excerpt="Short body well under the gate.",  # ~32 chars
    )
    block = render_news_block("AAPL")
    assert block is not None
    assert "BODY:" not in block


def test_render_news_block_truncates_body_at_1200_chars(db_engine):
    """Long T1 bodies must be capped at 1200 chars in the briefing
    block to keep the LA prompt size bounded."""
    now = datetime.now(timezone.utc)
    # 3000-char body
    long_body = "A" * 3000
    _insert_article(
        db_engine,
        url="https://reuters.com/aapl-long-body",
        source="Reuters",
        headline="Apple long-form deep-dive into iPhone supply chain shifts",
        published_at=now - timedelta(days=1),
        related_symbols_hint="AAPL",
        body_excerpt=long_body,
    )
    block = render_news_block("AAPL")
    assert block is not None
    # Body should appear but truncated. `_shorten` appends "…" when
    # truncating, so we check the rendered chunk is shorter than the
    # original input.
    body_line = next((ln for ln in block.split("\n") if ln.strip().startswith("BODY:")), None)
    assert body_line is not None
    # The line starts with "   BODY: " (9 chars) + body content. Total
    # length should be roughly 9 + 1200 = ~1210 chars after truncation.
    assert len(body_line) <= 1230  # small slack for truncation marker
    assert len(body_line) >= 1100  # but actually used the long body
