"""event_study — per-symbol reaction priors (SQLite + mocked price series)."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.event_study as es


# ── trading-day series with controlled idiosyncratic reactions ──
# 40 sequential calendar days as a stand-in trading calendar; r_idio is ~0
# except on the event dates we seed below.
_DATES = [f"2025-03-{d:02d}" for d in range(1, 29)] + [f"2025-04-{d:02d}" for d in range(1, 13)]
_DROVE_DAYS = {"2025-03-10", "2025-03-20", "2025-04-05"}   # +7% idio → "drove"
_MUTED_DAYS = {"2025-03-12", "2025-03-22", "2025-04-07"}   # +0.4% idio → "muted"


def _fake_series(symbol, region, lookback):
    r_idio = []
    for d in _DATES:
        if d in _DROVE_DAYS:
            r_idio.append(0.07)
        elif d in _MUTED_DAYS:
            r_idio.append(0.004)
        else:
            r_idio.append(0.0)
    return {"dates": list(_DATES), "prices": [100.0] * len(_DATES), "r_idio": r_idio}


@pytest.fixture
def eng(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=engine)
    return engine


def _seed_earnings(eng, sym, dates):
    with eng.connect() as c:
        for i, d in enumerate(dates):
            c.execute(text("""
                INSERT INTO earnings_actuals (symbol, period_end, reported_at, surprise_dir)
                VALUES (:s, :pe, :ra, 'beat')
            """), {"s": sym, "pe": d, "ra": d})
        c.commit()


def _seed_news(eng, sym, dated_types, start_id=1):
    """dated_types: list of (published_at, event_type)."""
    with eng.connect() as c:
        aid = start_id
        for d, et in dated_types:
            c.execute(text("""
                INSERT INTO news_articles_raw
                  (id, url_hash, url, source, headline, published_at,
                   related_symbols_hint, classification_status)
                VALUES (:id,:h,:u,'polygon:Reuters','H',:d,:sym,'classified')
            """), {"id": aid, "h": f"h{aid}", "u": f"http://x/{aid}", "d": d, "sym": sym})
            c.execute(text("""
                INSERT INTO news_events (article_id, is_material, event_type, severity)
                VALUES (:id, 1, :et, 'high')
            """), {"id": aid, "et": et})
            c.execute(text("""
                INSERT INTO news_event_symbol_link (article_id, symbol, relevance)
                VALUES (:id, :sym, 'direct')
            """), {"id": aid, "sym": sym})
            aid += 1
        c.commit()


def test_priors_bucket_by_type_and_classify(eng, monkeypatch):
    monkeypatch.setattr(es, "get_engine", lambda: eng)
    monkeypatch.setattr(es, "_series", _fake_series)
    _seed_earnings(eng, "AAPL", sorted(_DROVE_DAYS))                  # 3 earnings → drove
    _seed_news(eng, "AAPL", [(d, "regulatory_action") for d in sorted(_MUTED_DAYS)])  # 3 reg → muted

    res = es.compute_reaction_priors("AAPL")
    assert res["ok"] is True
    priors = res["priors"]
    assert "earnings" in priors and "regulatory_action" in priors
    assert priors["earnings"]["n"] == 3
    assert priors["earnings"]["drove_rate"] == 1.0           # all 3 drove
    assert priors["earnings"]["median_abs_idio_pct"] >= 5.0
    assert priors["regulatory_action"]["muted_rate"] == 1.0  # all 3 muted
    assert priors["regulatory_action"]["median_abs_idio_pct"] < 1.5


def test_rare_news_types_collapse_into_other(eng, monkeypatch):
    monkeypatch.setattr(es, "get_engine", lambda: eng)
    monkeypatch.setattr(es, "_series", _fake_series)
    # three DISTINCT rare news types on muted days → collapse to other_news (n=3)
    _seed_news(eng, "NVDA", [
        ("2025-03-12", "litigation"),
        ("2025-03-22", "supply_disruption"),
        ("2025-04-07", "cyber_incident"),
    ])
    res = es.compute_reaction_priors("NVDA")
    priors = res["priors"]
    assert "other_news" in priors
    assert priors["other_news"]["n"] == 3
    # each individual rare type is below MIN_SAMPLES → not reported alone
    assert "litigation" not in priors


def test_empty_history_returns_ok_empty(eng, monkeypatch):
    monkeypatch.setattr(es, "get_engine", lambda: eng)
    monkeypatch.setattr(es, "_series", _fake_series)
    res = es.compute_reaction_priors("ZZZZ")
    assert res["ok"] is True and res["priors"] == {}


def test_no_series_degrades_gracefully(eng, monkeypatch):
    monkeypatch.setattr(es, "get_engine", lambda: eng)
    monkeypatch.setattr(es, "_series", lambda *a, **k: None)
    res = es.compute_reaction_priors("AAPL")
    assert res["ok"] is True and res["priors"] == {}


def test_run_persists_and_fetch_reads_back(eng, monkeypatch):
    monkeypatch.setattr(es, "get_engine", lambda: eng)
    monkeypatch.setattr(es, "_series", _fake_series)
    monkeypatch.setattr(es, "EVENT_STUDY_ENABLED", True)
    _seed_earnings(eng, "AAPL", sorted(_DROVE_DAYS))
    out = es.run_reaction_priors(["AAPL"])
    assert out["ok"] is True and out["count"] == 1

    got = es.fetch_reaction_priors("AAPL")
    assert got is not None and "earnings" in got
    assert got["earnings"]["drove_rate"] == 1.0
    # re-run replaces rows (no duplicate key blowup)
    out2 = es.run_reaction_priors(["AAPL"])
    assert out2["ok"] is True


def test_run_disabled_is_noop(eng, monkeypatch):
    monkeypatch.setattr(es, "EVENT_STUDY_ENABLED", False)
    out = es.run_reaction_priors(["AAPL"])
    assert out["ok"] is True and out.get("skipped") is True
