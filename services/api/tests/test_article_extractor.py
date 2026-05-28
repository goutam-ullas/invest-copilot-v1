"""Tests for the trafilatura article-text extractor (Tier B3.c Phase 1).

Two test files in one — first the integration (article_extract.py)
focusing on the HTML/URL parse paths, then the engine
(article_extractor_engine.py) focusing on the sweep + persist flow.

CI never hits the live web; all `requests.get` calls are monkeypatched.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine, text

# Force-enable for engine tests; the module reads this at import time
os.environ["ARTICLE_EXTRACT_ENABLED"] = "1"

from app.engines import article_extractor_engine as aee  # noqa: E402
from app.integrations import article_extract  # noqa: E402
from app.migrations.runner import run_migrations  # noqa: E402


# ── article_extract.extract_from_html ───────────────────────────────────


def test_extract_from_html_returns_none_for_empty_input():
    assert article_extract.extract_from_html("") is None
    assert article_extract.extract_from_html(None) is None
    assert article_extract.extract_from_html("   ") is None


def test_extract_from_html_parses_real_article_body():
    """trafilatura should pull out the body of an article-tagged HTML
    document, stripping nav / header / footer / boilerplate."""
    html = """
    <html><head><title>Story</title></head><body>
      <nav>Home / Markets / Tech</nav>
      <header><h1>Sample T1 article headline</h1></header>
      <article>
        <p>Apple reported quarterly earnings that materially exceeded the
        consensus estimate, driven by stronger-than-expected Services
        revenue growth and a steady iPhone unit number despite tariff
        headwinds on Chinese imports.</p>
        <p>Management guided to continued Services-margin expansion into
        FY26, suggesting a structural offset to the hardware-side margin
        compression the company has telegraphed since the spring. CEO Tim
        Cook emphasized on the call that the new chip architecture would
        not require pricing concessions in 2026, contradicting at least
        two sell-side notes published earlier in the week.</p>
        <p>Several analysts pressed management on the magnitude of the
        Services contribution to the upside. The CFO responded that
        Services now accounts for roughly 28% of revenue, up from 22%
        three years ago, and that the segment's margin profile is more
        than double that of hardware.</p>
      </article>
      <footer>© 2026 Sample Publisher · Privacy · Subscribe</footer>
    </body></html>
    """
    out = article_extract.extract_from_html(html)
    assert out is not None
    assert out["char_count"] >= 500
    assert "Apple reported quarterly earnings" in out["full_text"]
    # Boilerplate should NOT appear in the extract
    assert "Home / Markets / Tech" not in out["full_text"]
    assert "Privacy · Subscribe" not in out["full_text"]
    # Either trafilatura or bs4_fallback claimed it
    assert out["extractor"] in ("trafilatura", "bs4_fallback")


def test_extract_from_html_returns_none_when_too_short():
    """Below the 500-char floor, return None so the engine doesn't
    persist garbage."""
    html = "<html><body><article><p>Tiny stub article.</p></article></body></html>"
    out = article_extract.extract_from_html(html)
    assert out is None


def test_extract_from_html_returns_none_for_paywall_wall():
    """Login-wall HTML (typical of WSJ / FT / Bloomberg) should be
    recognized as insufficient and return None instead of returning the
    paywall text as if it were the article."""
    html = """
    <html><body>
      <div class="wsj-paywall">
        <h2>Subscribe to read this article</h2>
        <p>You've reached your monthly free article limit.</p>
        <a href="/subscribe">Subscribe now</a>
      </div>
    </body></html>
    """
    out = article_extract.extract_from_html(html)
    assert out is None


# ── article_extract.extract_from_url ────────────────────────────────────


class _FakeStreamResp:
    """Mimic the streaming `requests.Response` we use in
    extract_from_url. Supports status_code + iter_content."""

    def __init__(self, status_code: int, body: bytes, encoding: str = "utf-8"):
        self.status_code = status_code
        self._body = body
        self.encoding = encoding

    def iter_content(self, chunk_size: int = 16 * 1024):
        # Yield the body in one chunk for simplicity
        yield self._body


def test_extract_from_url_returns_none_on_non_200(monkeypatch):
    monkeypatch.setattr(
        article_extract.requests, "get",
        lambda *a, **kw: _FakeStreamResp(404, b"<html><body>Not Found</body></html>"),
    )
    assert article_extract.extract_from_url("https://example.com/missing") is None


def test_extract_from_url_returns_none_on_transport_failure(monkeypatch):
    def _raise(*a, **kw):
        raise ConnectionError("DNS failure")
    monkeypatch.setattr(article_extract.requests, "get", _raise)
    assert article_extract.extract_from_url("https://invalid.test/whatever") is None


def test_extract_from_url_succeeds_on_real_html(monkeypatch):
    html = b"""<html><body><article>
        <p>This is a fully working sample article body with enough text
        content to push past the 500-character extraction floor that the
        engine enforces before persisting to the database. The article
        discusses several substantive topics in journalism-style prose to
        ensure trafilatura recognizes it as a real piece of content.</p>
        <p>The second paragraph extends that further with additional
        sentences. The fox jumped over the lazy dog and then continued
        across the field into the village where it found shelter under
        an old oak tree near the river.</p>
    </article></body></html>"""
    monkeypatch.setattr(
        article_extract.requests, "get",
        lambda *a, **kw: _FakeStreamResp(200, html),
    )
    out = article_extract.extract_from_url("https://example.com/article")
    assert out is not None
    assert out["full_text"]
    assert out["source_url"] == "https://example.com/article"
    assert out["char_count"] >= 500


def test_extract_from_url_caps_oversized_response(monkeypatch):
    """Responses over ARTICLE_EXTRACT_MAX_BYTES should return None
    rather than load the whole payload into memory."""
    # 10 MB of bytes (over the 5 MB default cap)
    huge = b"<html><body><article>" + (b"x" * (10 * 1024 * 1024)) + b"</article></body></html>"

    class _Resp:
        status_code = 200
        encoding = "utf-8"
        def iter_content(self, chunk_size=16 * 1024):
            for i in range(0, len(huge), chunk_size):
                yield huge[i:i + chunk_size]

    monkeypatch.setattr(
        article_extract.requests, "get",
        lambda *a, **kw: _Resp(),
    )
    out = article_extract.extract_from_url("https://example.com/huge")
    assert out is None


# ── article_extractor_engine: sweep + persist ──────────────────────────


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'ae.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(
        "app.engines.article_extractor_engine.get_engine", lambda: eng,
    )
    return eng


def _insert_article(
    eng,
    *,
    url: str,
    source: str,
    headline: str,
    published_at: datetime,
    body_excerpt: str | None,
    full_text: str | None = None,
):
    import hashlib
    url_hash = hashlib.sha256(url.encode()).hexdigest()
    with eng.connect() as conn:
        if full_text is not None:
            conn.execute(
                text(
                    """
                    INSERT INTO news_articles_raw
                        (url_hash, url, source, headline, body_excerpt,
                         published_at, related_symbols_hint, full_text)
                    VALUES (:url_hash, :url, :source, :headline, :body_excerpt,
                            :published_at, :hint, :full_text)
                    """
                ),
                {
                    "url_hash": url_hash, "url": url, "source": source,
                    "headline": headline, "body_excerpt": body_excerpt,
                    "published_at": published_at.isoformat(),
                    "hint": "AAPL", "full_text": full_text,
                },
            )
        else:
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
                    "headline": headline, "body_excerpt": body_excerpt,
                    "published_at": published_at.isoformat(), "hint": "AAPL",
                },
            )
        conn.commit()


def test_engine_noop_when_flag_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(aee, "ARTICLE_EXTRACT_ENABLED", False)
    result = aee.run_article_extract_refresh()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_engine_skips_rows_with_long_body(db_engine, monkeypatch):
    """Rows whose body_excerpt is already >= 500 chars should not be
    re-fetched."""
    now = datetime.now(timezone.utc)
    long_body = "A" * 800
    _insert_article(
        db_engine,
        url="https://example.com/long",
        source="Reuters",
        headline="Article with long body excerpt",
        published_at=now - timedelta(days=1),
        body_excerpt=long_body,
    )
    called: list[str] = []

    def _patched_extract(url):
        called.append(url)
        return None

    monkeypatch.setattr(
        "app.integrations.article_extract.extract_from_url",
        _patched_extract,
    )
    result = aee.run_article_extract_refresh()
    assert result["ok"] is True
    assert result["seen"] == 0
    assert called == []


def test_engine_skips_rows_already_extracted(db_engine, monkeypatch):
    """Rows where full_text is already populated should be idempotent
    no-ops on subsequent runs."""
    now = datetime.now(timezone.utc)
    _insert_article(
        db_engine,
        url="https://example.com/done",
        source="Reuters",
        headline="Already extracted article",
        published_at=now - timedelta(days=1),
        body_excerpt="short",
        full_text="X" * 600,
    )
    called: list[str] = []
    monkeypatch.setattr(
        "app.integrations.article_extract.extract_from_url",
        lambda url: called.append(url) or None,
    )
    result = aee.run_article_extract_refresh()
    assert result["ok"] is True
    assert result["seen"] == 0


def test_engine_extracts_and_persists(db_engine, monkeypatch):
    now = datetime.now(timezone.utc)
    _insert_article(
        db_engine,
        url="https://example.com/needs-extract",
        source="Reuters",
        headline="Article needing extraction",
        published_at=now - timedelta(days=1),
        body_excerpt="too short",  # < 500ch threshold
    )
    extracted_body = "The full extracted body. " * 60  # ~1500 chars
    monkeypatch.setattr(
        "app.integrations.article_extract.extract_from_url",
        lambda url: {
            "full_text": extracted_body,
            "char_count": len(extracted_body),
            "extractor": "trafilatura",
            "source_url": url,
        },
    )
    monkeypatch.setattr(aee, "_REQUEST_SLEEP_SECS", 0.0)  # speed test up
    result = aee.run_article_extract_refresh()
    assert result["ok"] is True
    assert result["seen"] == 1
    assert result["extracted"] == 1

    # Confirm full_text persisted
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT full_text FROM news_articles_raw WHERE url = :u"
        ), {"u": "https://example.com/needs-extract"}).fetchone()
    assert row is not None
    assert row[0] and len(row[0]) >= 500


def test_engine_counts_short_returns_correctly(db_engine, monkeypatch):
    """When extract_from_url returns None (paywall, parse fail, etc.),
    that should bump the `short` counter, not `extracted`."""
    now = datetime.now(timezone.utc)
    _insert_article(
        db_engine,
        url="https://wsj.com/paywalled",
        source="WSJ",
        headline="A paywalled article body unreachable",
        published_at=now - timedelta(days=1),
        body_excerpt="brief",
    )
    monkeypatch.setattr(
        "app.integrations.article_extract.extract_from_url",
        lambda url: None,
    )
    monkeypatch.setattr(aee, "_REQUEST_SLEEP_SECS", 0.0)
    result = aee.run_article_extract_refresh()
    assert result["ok"] is True
    assert result["seen"] == 1
    assert result["extracted"] == 0
    assert result["short"] == 1


def test_engine_caps_max_per_run(db_engine, monkeypatch):
    """If `max_per_run` is set lower than the candidate count, the
    engine processes only up to the cap."""
    now = datetime.now(timezone.utc)
    for i in range(5):
        _insert_article(
            db_engine,
            url=f"https://example.com/short-{i}",
            source="Reuters",
            headline=f"Article {i} needing extraction now please",
            published_at=now - timedelta(days=1),
            body_excerpt="short",
        )
    monkeypatch.setattr(
        "app.integrations.article_extract.extract_from_url",
        lambda url: None,
    )
    monkeypatch.setattr(aee, "_REQUEST_SLEEP_SECS", 0.0)
    result = aee.run_article_extract_refresh(max_per_run=2)
    assert result["ok"] is True
    assert result["seen"] == 2  # capped
