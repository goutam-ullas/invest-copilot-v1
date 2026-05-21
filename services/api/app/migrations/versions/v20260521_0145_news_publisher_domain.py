"""news_publisher_domain — store the underlying publisher domain for each
news article.

T1-news-coverage upgrade (2026-05-21). The GDELT and Google News pipelines
both produce articles where the canonical credibility signal is the
publisher domain (reuters.com, bloomberg.com, apnews.com, wsj.com, ft.com)
rather than the aggregator name. The existing schema bucketed everything
under `source` (= 'gdelt' / 'polygon' / 'google_news') which collapsed Tier
1 signal into Tier 0 unknown.

Adds a single column:
  publisher_domain TEXT — canonical lower-case domain (e.g. 'reuters.com')
  extracted from the article URL or the upstream API's `domain` field.
  NULL for legacy rows; the GDELT + Google News ingesters populate it
  going forward, and `publisher_credibility.classify_article()` reads it
  first when present.

Plus a covering index on (publisher_domain, published_at DESC) so the
news_summarizer's T1-only-last-90d query stays cheap.
"""

from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE news_articles_raw ADD COLUMN publisher_domain TEXT")
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS idx_news_domain_published "
        "ON news_articles_raw(publisher_domain, published_at DESC)"
    )
