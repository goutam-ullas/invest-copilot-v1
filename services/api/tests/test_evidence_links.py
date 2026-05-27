from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.scenario_provenance import enrich_evidence_links
from app.engines.scenario_prior import _plain_prior_rationale


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO sell_side_ratings (symbol, region, source, target_mean, fetched_at) "
            "VALUES ('NVDA','us','finnhub', 200.0, '2026-05-12T00:00:00Z')"
        ))
        c.execute(text(
            "INSERT INTO consensus_estimates (symbol, region, period_end, rev_est_mean, num_analysts, fetched_at) "
            "VALUES ('NVDA','us','2031-01-01', 1.0, 42, '2026-05-10T00:00:00Z')"
        ))
        c.execute(text(
            "INSERT INTO news_articles_raw (url_hash, url, source, headline, published_at, related_symbols_hint) "
            "VALUES ('h1','https://example.com/a','Reuters','NVDA up','2026-05-09','NVDA,AMD')"
        ))
    return eng


def test_sell_side_gets_provider_and_asof(db):
    with db.connect() as conn:
        items = [{"provenance": "independent", "source_line": "Sell-side analyst PT / ratings", "source_url": None}]
        enrich_evidence_links("NVDA", items, conn)
    assert items[0]["provider"] == "Finnhub"
    assert items[0]["as_of"] == "2026-05-12"
    # No per-analyst URL exists and we deliberately attach NO homepage link —
    # the provider + as-of is the honest verifiable identifier.
    assert not items[0].get("source_url")
    assert not items[0].get("provider_url")


def test_consensus_names_analyst_count(db):
    with db.connect() as conn:
        items = [{"provenance": "independent", "source_line": "Consensus estimates (sell-side)", "source_url": None}]
        enrich_evidence_links("NVDA", items, conn)
    assert "42 analysts" in (items[0]["provider"] or "")
    assert items[0]["as_of"] == "2026-05-10"


def test_news_gets_real_url(db):
    with db.connect() as conn:
        items = [{"provenance": "independent", "source_line": "Recent news (independent media)", "source_url": None}]
        enrich_evidence_links("NVDA", items, conn)
    assert items[0]["source_url"] == "https://example.com/a"
    assert items[0]["as_of"] == "2026-05-09"


def test_existing_url_not_overwritten(db):
    with db.connect() as conn:
        items = [{"provenance": "self_reported", "source_line": "10-K Item 1A risk factors",
                  "source_url": "https://www.sec.gov/x"}]
        enrich_evidence_links("NVDA", items, conn)
    assert items[0]["source_url"] == "https://www.sec.gov/x"


def test_market_derived_friendly_provider(db):
    with db.begin() as c:
        c.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close, source) "
            "VALUES ('NVDA','us','2026-05-22', 200.0, 'stooq_delayed')"
        ))
    with db.connect() as conn:
        items = [{"provenance": "market_derived", "source_line": "Technical signals", "source_url": None}]
        enrich_evidence_links("NVDA", items, conn)
    # Friendly name, not "Stooq_Delayed"; and no homepage link.
    assert items[0]["provider"] == "Stooq (delayed quotes)"
    assert not items[0].get("provider_url")


def test_plain_rationale_is_a_sentence():
    s = _plain_prior_rationale(0.31, 0.47, {"growth": 0.114, "momentum": -0.033, "guidance": 0.10}, {})
    assert s.startswith("The historical base rate leans bullish")
    assert "revenue growth" in s
    assert "=>" not in s and "z=" not in s
