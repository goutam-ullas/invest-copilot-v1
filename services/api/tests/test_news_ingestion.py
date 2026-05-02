"""Phase A (news pipeline) — news_ingestion engine tests.

Covers:
- URL canonicalization + hashing
- Idempotent persistence (ON CONFLICT DO NOTHING)
- Per-source failure isolation
- Yahoo RSS / GDELT / PR-wire / Polygon source clients
- Master + per-source kill switches
- Migration creates expected schema and indexes
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text

from app.engines import news_ingestion
from app.engines.news_sources import (
    gdelt_client,
    polygon_news,
    prwire_rss,
    yahoo_rss,
)
from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def eng(tmp_path):
    """Fresh SQLite with all migrations applied."""
    db = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db}")
    run_migrations(engine=engine)
    return engine


def _settings_stub(**overrides):
    """Build a settings-shaped stand-in. Frozen dataclass can't be mutated
    in place, so we replace the module-level `settings` reference."""
    base = dict(
        NEWS_INGESTION_ENABLED=True,
        NEWS_INGESTION_YAHOO_ENABLED=True,
        NEWS_INGESTION_GDELT_ENABLED=True,
        NEWS_INGESTION_PRWIRE_ENABLED=True,
        NEWS_INGESTION_POLYGON_ENABLED=True,
        NEWS_INGESTION_RETENTION_DAYS=30,
        POLYGON_API_KEY="dummy_polygon_key",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _row_count(eng) -> int:
    with eng.connect() as conn:
        return int(conn.execute(text("SELECT COUNT(*) FROM news_articles_raw")).scalar() or 0)


# ---------------------------------------------------------------------------
# 1. URL hashing
# ---------------------------------------------------------------------------

def test_url_hash_deterministic():
    canonical = news_ingestion._canonicalize_url(
        "https://example.com/news/article-123"
    )
    assert news_ingestion._url_hash(canonical) == news_ingestion._url_hash(canonical)
    assert len(news_ingestion._url_hash(canonical)) == 64  # SHA-256 hex
    # Different URLs hash differently.
    other = news_ingestion._url_hash(news_ingestion._canonicalize_url(
        "https://example.com/news/article-456"
    ))
    assert news_ingestion._url_hash(canonical) != other


# ---------------------------------------------------------------------------
# 2. Canonicalization
# ---------------------------------------------------------------------------

def test_canonicalize_url_strips_tracking_params():
    raw = (
        "HTTPS://Example.COM/news/article/?utm_source=twitter"
        "&utm_campaign=spring&id=123&fbclid=abc&ref=feed"
    )
    canonical = news_ingestion._canonicalize_url(raw)
    # Lowercased host.
    assert canonical.startswith("https://example.com/")
    # Trailing slash removed (path != root).
    assert "/news/article?" in canonical or canonical.endswith("/news/article?id=123")
    # Tracking params stripped, meaningful one preserved.
    assert "utm_source" not in canonical
    assert "utm_campaign" not in canonical
    assert "fbclid" not in canonical
    assert "ref=" not in canonical
    assert "id=123" in canonical


def test_canonicalize_url_preserves_root_slash():
    canonical = news_ingestion._canonicalize_url("https://example.com/")
    assert canonical == "https://example.com/"


def test_canonicalize_url_drops_fragment():
    canonical = news_ingestion._canonicalize_url("https://example.com/x#section-2")
    assert "#" not in canonical


# ---------------------------------------------------------------------------
# 3. Persistence idempotency
# ---------------------------------------------------------------------------

def test_persist_articles_idempotent(eng):
    row = {
        "url": "https://example.com/news/123",
        "source": "yahoo",
        "headline": "Foo Corp beats earnings",
        "body_excerpt": "Foo Corp (NYSE: FOO) reported...",
        "published_at": "2026-05-01T12:00:00+00:00",
        "related_symbols_hint": "FOO",
    }
    with eng.connect() as conn:
        first = news_ingestion._persist_with_conn([row], conn)
    assert first["written"] == 1
    assert first["duplicates"] == 0
    assert _row_count(eng) == 1

    with eng.connect() as conn:
        second = news_ingestion._persist_with_conn([row], conn)
    assert second["written"] == 0
    assert second["duplicates"] == 1
    assert _row_count(eng) == 1


def test_persist_articles_dedupes_across_canonical_variants(eng):
    """Two URLs that differ only in tracking params must dedupe to one row."""
    base = {
        "source": "yahoo",
        "headline": "Same article, two URLs",
        "body_excerpt": "...",
        "published_at": "2026-05-01T12:00:00+00:00",
        "related_symbols_hint": None,
    }
    row_a = {**base, "url": "https://example.com/a?utm_source=x"}
    row_b = {**base, "url": "https://example.com/a?utm_source=y"}
    with eng.connect() as conn:
        result = news_ingestion._persist_with_conn([row_a, row_b], conn)
    assert _row_count(eng) == 1
    assert result["written"] + result["duplicates"] == 2


# ---------------------------------------------------------------------------
# 4. Per-source failure isolation
# ---------------------------------------------------------------------------

def test_per_source_failure_does_not_kill_run(eng, monkeypatch, caplog):
    """If one source raises, the others still ingest + persist."""
    monkeypatch.setattr(news_ingestion, "settings", _settings_stub())

    def _yahoo_blowup(*_a, **_kw):
        raise RuntimeError("yahoo_simulated_outage")

    def _gdelt_ok(*_a, **_kw):
        return {
            "ok": True,
            "rows": [{
                "url": "https://example.com/gdelt-1",
                "source": "gdelt",
                "headline": "Gdelt headline 1",
                "body_excerpt": "x",
                "published_at": "2026-05-01T12:00:00+00:00",
                "related_symbols_hint": None,
            }],
        }

    def _prwire_ok(*_a, **_kw):
        return {
            "ok": True,
            "rows": [{
                "url": "https://prnewswire.com/release/abc",
                "source": "prnewswire",
                "headline": "Foo Corp announces dividend",
                "body_excerpt": "Foo Corp (NASDAQ: FOO)",
                "published_at": "2026-05-01T13:00:00+00:00",
                "related_symbols_hint": "FOO",
            }],
        }

    def _polygon_ok(*_a, **_kw):
        return {
            "ok": True,
            "rows": [{
                "url": "https://polygon.io/news/zzz",
                "source": "polygon",
                "headline": "Polygon headline",
                "body_excerpt": "...",
                "published_at": "2026-05-01T14:00:00+00:00",
                "related_symbols_hint": "BAR",
            }],
        }

    from app.engines.news_sources import gdelt_client as gd
    from app.engines.news_sources import polygon_news as pn
    from app.engines.news_sources import prwire_rss as pr
    from app.engines.news_sources import yahoo_rss as yh

    monkeypatch.setattr(yh, "fetch_yahoo_rss", _yahoo_blowup)
    monkeypatch.setattr(gd, "fetch_gdelt", _gdelt_ok)
    monkeypatch.setattr(pr, "fetch_prwire", _prwire_ok)
    monkeypatch.setattr(pn, "fetch_polygon_news", _polygon_ok)

    with eng.connect() as conn:
        out = news_ingestion._fetch_all_with_conn(conn, since=None, symbols=["AAPL"])

    assert out["ok"] is True
    assert out["per_source"]["yahoo"]["ok"] is False
    assert "yahoo_simulated_outage" in str(out["per_source"]["yahoo"]["reason"])
    assert out["per_source"]["gdelt"]["written"] == 1
    assert out["per_source"]["prwire"]["written"] == 1
    assert out["per_source"]["polygon"]["written"] == 1
    assert _row_count(eng) == 3


# ---------------------------------------------------------------------------
# 5. Yahoo RSS parser
# ---------------------------------------------------------------------------

class _StubFeedparser:
    """Stand-in for the `feedparser` module — controls per-URL responses."""

    def __init__(self, by_url):
        self._by_url = by_url

    def parse(self, url):
        if url in self._by_url:
            return SimpleNamespace(entries=self._by_url[url])
        return SimpleNamespace(entries=[])


def test_yahoo_rss_parses_per_symbol():
    aapl_feed = "https://feeds.finance.yahoo.com/rss/2.0/headline?s=AAPL&region=US&lang=en-US"
    fake = _StubFeedparser({
        aapl_feed: [
            {
                "title": "Apple unveils new product",
                "link": "https://finance.yahoo.com/news/apple-product-123",
                "summary": "Apple Inc announced...",
                "published_parsed": (2026, 5, 1, 12, 0, 0, 0, 0, 0),
            },
        ],
    })

    out = yahoo_rss.fetch_yahoo_rss(["AAPL"], feedparser_module=fake)
    assert out["ok"] is True
    assert len(out["rows"]) == 1
    row = out["rows"][0]
    assert row["headline"] == "Apple unveils new product"
    assert row["url"] == "https://finance.yahoo.com/news/apple-product-123"
    assert row["related_symbols_hint"] == "AAPL"
    assert row["source"] == "yahoo"
    assert row["published_at"].startswith("2026-05-01T12:00:00")


def test_yahoo_rss_empty_symbols_returns_ok():
    out = yahoo_rss.fetch_yahoo_rss([], feedparser_module=_StubFeedparser({}))
    assert out == {"ok": True, "rows": [], "symbol_errors": {}}


# ---------------------------------------------------------------------------
# 6. GDELT client
# ---------------------------------------------------------------------------

def test_gdelt_client_query_format():
    captured = {}

    class _StubResp:
        status_code = 200

        def json(self):
            return {"articles": [
                {
                    "url": "https://news.example/gdelt-1",
                    "title": "Macro headline",
                    "seendate": "20260501T100000Z",
                    "excerpt": "...",
                },
            ]}

    class _StubRequests:
        def get(self, url, params=None, timeout=None):
            captured["url"] = url
            captured["params"] = params
            captured["timeout"] = timeout
            return _StubResp()

    out = gdelt_client.fetch_gdelt(requests_module=_StubRequests())
    assert out["ok"] is True
    assert len(out["rows"]) == 1
    assert captured["url"].endswith("/api/v2/doc/doc")
    assert captured["params"]["mode"] == "ArtList"
    assert captured["params"]["format"] == "json"
    assert "query" in captured["params"]
    assert "timespan" in captured["params"]
    assert out["rows"][0]["source"] == "gdelt"
    assert out["rows"][0]["related_symbols_hint"] is None


def test_gdelt_client_handles_non_200():
    class _StubResp:
        status_code = 503

        def json(self):  # pragma: no cover — never reached
            return {}

    class _StubRequests:
        def get(self, *_a, **_kw):
            return _StubResp()

    out = gdelt_client.fetch_gdelt(requests_module=_StubRequests())
    assert out["ok"] is False
    assert "503" in out["reason"]
    assert out["rows"] == []


# ---------------------------------------------------------------------------
# 7. PR-wire ticker extraction
# ---------------------------------------------------------------------------

def test_prwire_extracts_ticker_from_body():
    fake = _StubFeedparser({
        "https://prnewswire.com/feed": [
            {
                "title": "Acme Corp announces Q1 results",
                "link": "https://prnewswire.com/release/acme-q1",
                "summary": "Acme Corp (NASDAQ: ACME) today reported strong Q1.",
                "published_parsed": (2026, 5, 1, 13, 0, 0, 0, 0, 0),
            },
        ],
    })
    out = prwire_rss.fetch_prwire(
        feedparser_module=fake,
        feeds=[("prnewswire", "https://prnewswire.com/feed")],
    )
    assert out["ok"] is True
    assert len(out["rows"]) == 1
    assert out["rows"][0]["related_symbols_hint"] == "ACME"
    assert out["rows"][0]["source"] == "prnewswire"


def test_prwire_extracts_multiple_tickers_dedup():
    fake = _StubFeedparser({
        "https://x/feed": [
            {
                "title": "Joint venture: Foo and Bar",
                "link": "https://x/release/jv",
                "summary": "Foo Inc (NYSE: FOO) and Bar Corp (NASDAQ: BAR) announce JV. (NYSE: FOO) again.",
                "published_parsed": (2026, 5, 1, 13, 0, 0, 0, 0, 0),
            },
        ],
    })
    out = prwire_rss.fetch_prwire(
        feedparser_module=fake,
        feeds=[("test", "https://x/feed")],
    )
    hint = out["rows"][0]["related_symbols_hint"]
    syms = hint.split(",") if hint else []
    assert "FOO" in syms
    assert "BAR" in syms
    assert syms.count("FOO") == 1  # deduped


# ---------------------------------------------------------------------------
# 8. Polygon credential reuse
# ---------------------------------------------------------------------------

def test_polygon_news_uses_existing_credentials(monkeypatch):
    """Polygon source must read POLYGON_API_KEY from settings, not require its own env."""
    captured_paths: list[str] = []
    captured_params: list[dict] = []

    def _fake_fetch(path, params):
        captured_paths.append(path)
        captured_params.append(params)
        return {
            "results": [
                {
                    "id": "abc123",
                    "article_url": "https://polygon.io/news/abc123",
                    "title": "AAPL price target raised",
                    "description": "Analyst raises target...",
                    "published_utc": "2026-05-01T15:00:00Z",
                    "tickers": ["AAPL"],
                },
            ],
        }

    out = polygon_news.fetch_polygon_news(symbols=["AAPL"], fetch_fn=_fake_fetch)
    assert out["ok"] is True
    assert len(out["rows"]) == 1
    assert out["rows"][0]["related_symbols_hint"] == "AAPL"
    assert out["rows"][0]["source"] == "polygon"
    assert captured_paths == ["/v2/reference/news"]
    assert "ticker" in captured_params[0]
    assert captured_params[0]["ticker"] == "AAPL"


def test_polygon_news_missing_key_short_circuits(monkeypatch):
    """No api key, no fetch_fn injection → returns ok=False."""
    monkeypatch.setattr(
        polygon_news, "settings", SimpleNamespace(POLYGON_API_KEY="")
    )
    out = polygon_news.fetch_polygon_news()
    assert out["ok"] is False
    assert out["reason"] == "polygon_api_key_missing"


# ---------------------------------------------------------------------------
# 9. Master kill switch
# ---------------------------------------------------------------------------

def test_disabled_flag_short_circuits(eng, monkeypatch):
    monkeypatch.setattr(
        news_ingestion, "settings", _settings_stub(NEWS_INGESTION_ENABLED=False)
    )
    res = news_ingestion.run_news_ingestion(market_hours=True)
    assert res["ok"] is True
    assert res["skipped"] is True
    assert res["reason"] == "feature_disabled"
    assert res["totals"]["written"] == 0
    assert _row_count(eng) == 0


# ---------------------------------------------------------------------------
# 10. Per-source kill switch
# ---------------------------------------------------------------------------

def test_per_source_kill_switch_respected(eng, monkeypatch):
    monkeypatch.setattr(
        news_ingestion,
        "settings",
        _settings_stub(NEWS_INGESTION_YAHOO_ENABLED=False),
    )
    yahoo_called = {"n": 0}

    def _yahoo_should_not_run(*_a, **_kw):  # pragma: no cover
        yahoo_called["n"] += 1
        return {"ok": True, "rows": []}

    def _other_ok(*_a, **_kw):
        return {"ok": True, "rows": []}

    from app.engines.news_sources import gdelt_client as gd
    from app.engines.news_sources import polygon_news as pn
    from app.engines.news_sources import prwire_rss as pr
    from app.engines.news_sources import yahoo_rss as yh

    monkeypatch.setattr(yh, "fetch_yahoo_rss", _yahoo_should_not_run)
    monkeypatch.setattr(gd, "fetch_gdelt", _other_ok)
    monkeypatch.setattr(pr, "fetch_prwire", _other_ok)
    monkeypatch.setattr(pn, "fetch_polygon_news", _other_ok)

    with eng.connect() as conn:
        out = news_ingestion._fetch_all_with_conn(conn, since=None, symbols=["AAPL"])

    assert yahoo_called["n"] == 0
    assert out["per_source"]["yahoo"].get("skipped") is True
    assert out["per_source"]["yahoo"]["reason"] == "source_disabled"
    # Other sources still ran (success, but 0 rows).
    assert out["per_source"]["gdelt"]["ok"] is True
    assert out["per_source"]["prwire"]["ok"] is True
    assert out["per_source"]["polygon"]["ok"] is True


# ---------------------------------------------------------------------------
# 11. Schema
# ---------------------------------------------------------------------------

def test_news_articles_raw_schema(eng):
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='news_articles_raw'"
        )).first()
        assert row is not None, "news_articles_raw table missing"

        cols = {r[1] for r in conn.execute(text(
            "PRAGMA table_info(news_articles_raw)"
        )).fetchall()}
        expected = {
            "id",
            "url_hash",
            "url",
            "source",
            "headline",
            "body_excerpt",
            "published_at",
            "fetched_at",
            "related_symbols_hint",
            "classification_status",
        }
        missing = expected - cols
        assert not missing, f"missing columns: {missing}"

        idx_rows = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='news_articles_raw'"
        )).fetchall()
        idx_names = {r[0] for r in idx_rows}
        assert "idx_news_published" in idx_names
        assert "idx_news_status" in idx_names
        assert "idx_news_source" in idx_names
