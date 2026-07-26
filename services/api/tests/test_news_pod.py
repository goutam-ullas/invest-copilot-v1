"""News-attention pod scoring — low-attention ranks high (-z abnormal attention). SQLite. See news_pod.py."""
import pytest
from sqlalchemy import create_engine, text

from app.evals import news_pod as np


@pytest.fixture
def conn():
    np._PANEL_CACHE.clear()
    eng = create_engine("sqlite:///:memory:")
    c = eng.connect()
    c.execute(text("CREATE TABLE news_articles_raw (id INTEGER, published_at TEXT)"))
    c.execute(text("CREATE TABLE news_events (article_id INTEGER)"))          # the bridge
    c.execute(text("CREATE TABLE news_event_symbol_link (article_id INTEGER, symbol TEXT, relevance REAL)"))
    aid = [0]

    def add(sym, ym, n, rel=1.0):
        for _ in range(n):
            aid[0] += 1
            c.execute(text("INSERT INTO news_articles_raw VALUES (:i,:p)"), {"i": aid[0], "p": f"{ym}-10"})
            c.execute(text("INSERT INTO news_events VALUES (:i)"), {"i": aid[0]})
            c.execute(text("INSERT INTO news_event_symbol_link VALUES (:i,:s,:r)"),
                      {"i": aid[0], "s": sym, "r": rel})
    # baseline months: all names steady at 2/mo for 2025-01..06
    for ym in [f"2025-{m:02d}" for m in range(1, 7)]:
        for s in ("SPIKE", "QUIET", "MID"):
            add(s, ym, 2)
    # 2025-07: SPIKE gets a big attention burst, QUIET drops, MID steady
    add("SPIKE", "2025-07", 20)
    add("QUIET", "2025-07", 1)
    add("MID", "2025-07", 2)
    c.commit()
    return c


def test_low_attention_ranks_high(conn):
    sc = np.news_scores(conn, "2025-07-15")
    assert set(sc) == {"SPIKE", "QUIET", "MID"}
    # -z(abnormal attention): QUIET (attention dropped) highest, SPIKE (burst) lowest
    assert sc["QUIET"] > sc["MID"] > sc["SPIKE"]


def test_pit_only_past_months(conn):
    # anchor before the spike -> steady state, scores ~flat (no strong ranking)
    sc = np.news_scores(conn, "2025-03-15")
    assert sc  # produces scores from the baseline months


def test_too_few_names_empty(conn):
    conn.execute(text("DELETE FROM news_event_symbol_link WHERE symbol IN ('QUIET','MID')"))
    conn.commit()
    np._PANEL_CACHE.clear()
    assert np.news_scores(conn, "2025-07-15") == {}
