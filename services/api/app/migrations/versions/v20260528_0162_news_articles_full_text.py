from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    """Tier B3.c Phase 1 — add `full_text` column to news_articles_raw.

    Populated by the trafilatura-backed article_extractor_engine for rows
    where body_excerpt is too short (< 500 chars) to provide real
    context. The render pipeline (news_summarizer.py) prefers full_text
    over body_excerpt when both are present, so legacy rows continue to
    render via body_excerpt unchanged.

    Backward-compatible additive: NULL for legacy rows, no constraints,
    no index (full_text is read by symbol→article join through the
    existing url_hash + symbol_hint indexes).
    """
    is_sqlite = conn.engine.dialect.name == "sqlite"
    if is_sqlite:
        _safe(conn, "ALTER TABLE news_articles_raw ADD COLUMN full_text TEXT")
    else:
        _safe(
            conn,
            "ALTER TABLE news_articles_raw ADD COLUMN IF NOT EXISTS full_text TEXT",
        )
