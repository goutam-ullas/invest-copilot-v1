"""news_backfill — historical Polygon news backfill (DB-free, mocked Polygon)."""
from __future__ import annotations

import app.engines.news_backfill as nb


def _patch(monkeypatch, *, fresh=False, rows_per_window=2):
    calls = {"fetch": 0, "persist": 0, "marked": []}

    def _fetch(*, since=None, until=None, symbols=None, limit=None):
        calls["fetch"] += 1
        return {"ok": True, "rows": [{"url": f"http://x/{calls['fetch']}/{i}",
                                      "headline": "h", "source": "Reuters"}
                                     for i in range(rows_per_window)]}

    def _persist(rows, *, conn=None):
        calls["persist"] += 1
        return {"ok": True, "written": len(rows)}

    monkeypatch.setattr(nb, "fetch_polygon_news", _fetch)
    monkeypatch.setattr(nb, "_persist_articles", _persist)
    monkeypatch.setattr(nb, "is_fresh", lambda *a, **k: fresh)
    monkeypatch.setattr(nb, "mark_refreshed", lambda sym, src, region="us": calls["marked"].append(sym))
    return calls


def test_backfill_windows_and_persists(monkeypatch):
    calls = _patch(monkeypatch)
    r = nb.ensure_symbol_news("AAPL", years=1, classify=False, force=True)
    assert r["ok"] is True and r["symbol"] == "AAPL"
    assert calls["fetch"] >= 10            # ~1 window per 30 days over a year
    assert r["written"] == r["fetched"] > 0
    assert calls["marked"] == ["AAPL"]     # freshness marker stamped


def test_skips_when_fresh(monkeypatch):
    calls = _patch(monkeypatch, fresh=True)
    r = nb.ensure_symbol_news("AAPL", years=1)
    assert r["ok"] is True and r.get("skipped") == "fresh"
    assert calls["fetch"] == 0             # no work when already backfilled


def test_force_overrides_freshness(monkeypatch):
    calls = _patch(monkeypatch, fresh=True)
    r = nb.ensure_symbol_news("AAPL", years=1, force=True)
    assert r["ok"] is True and calls["fetch"] > 0


def test_disabled_flag(monkeypatch):
    monkeypatch.setattr(nb, "NEWS_BACKFILL_ENABLED", False)
    r = nb.ensure_symbol_news("AAPL")
    assert r["ok"] is True and r.get("skipped") == "disabled"


def test_classify_drains_when_written(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setattr(nb, "drain_classification", lambda *a, **k: {"ok": True, "classified": 17})
    r = nb.ensure_symbol_news("AAPL", years=1, classify=True, force=True)
    assert r["classified"] == 17


def test_drain_classification_loops_until_empty(monkeypatch):
    seq = [{"processed": 50}, {"processed": 50}, {"processed": 0}]
    it = iter(seq)
    import app.engines.news_classifier as nc
    monkeypatch.setattr(nc, "run_news_classification", lambda *a, **k: next(it, {"processed": 0}))
    r = nb.drain_classification()
    assert r["classified"] == 100          # stops at the empty batch
