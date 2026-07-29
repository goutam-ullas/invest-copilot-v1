"""Tests for the productionized theme_engine (comprehension discovery surface).

Research-not-advice; never trades. Exercises the plumbing on SQLite with the LLM calls
monkeypatched: the verification gate (symbol-resolution + mechanism fact-check), the
surfaced/dropped bookkeeping, persistence round-trip, and the month-bucketed cache.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines import theme_engine as te


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    with eng.connect() as c:
        c.execute(text("CREATE TABLE sharadar_tickers (ticker TEXT, name TEXT, sector TEXT, industry TEXT, "
                       "isdelisted INTEGER, lastpricedate TEXT, scalemarketcap TEXT, exchange TEXT)"))
        c.execute(text("CREATE TABLE sharadar_sf1 (ticker TEXT, dimension TEXT, datekey TEXT, marketcap REAL, "
                       "revenue REAL)"))
        L = "5 - Large"
        rows = [
            ("NVDA", "NVIDIA Corporation", "Technology", "Semiconductors", 0, "2026-07-17", L, "NASDAQ"),
            ("AVGO", "Broadcom Inc", "Technology", "Semiconductors", 0, "2026-07-17", L, "NASDAQ"),
            ("PWR", "Quanta Services Inc", "Industrials", "Engineering & Construction", 0, "2026-07-17", L, "NYSE"),
            ("ETN", "Eaton Corporation plc", "Industrials", "Electrical Equipment", 0, "2026-07-17", L, "NYSE"),
            ("DCI", "Donaldson Company Inc", "Industrials", "Industrial Machinery", 0, "2026-07-17", L, "NYSE"),
            ("EME", "EMCOR Group Inc", "Industrials", "Engineering & Construction", 0, "2026-07-17", L, "NYSE"),
            ("MSFT", "Microsoft Corporation", "Technology", "Software", 0, "2026-07-17", L, "NASDAQ"),
            ("AMD", "Advanced Micro Devices Inc", "Technology", "Semiconductors", 0, "2026-07-17", L, "NASDAQ"),
        ]
        for r in rows:
            c.execute(text("INSERT INTO sharadar_tickers VALUES (:a,:b,:c,:d,:e,:f,:g,:h)"),
                      dict(zip("abcdefgh", r)))
        for tk in [r[0] for r in rows]:
            c.execute(text("INSERT INTO sharadar_sf1 VALUES (:t,'ART','2026-03-31',:m,:rev)"),
                      {"t": tk, "m": 1.0e12, "rev": 5.0e10})
        # the engine's own persistence table (via the migration's upgrade)
        from app.migrations.versions.v20260729_0229_theme_exposure import upgrade
        upgrade(c)
        c.commit()
    return eng


@pytest.fixture
def patched(db, monkeypatch):
    import app.db
    monkeypatch.setattr(app.db, "get_engine", lambda: db)

    def fake_score(theme, desc=None, model=None):
        return {
            "ok": True, "_theme": theme, "_model": model or "claude-haiku-4-5",
            "one_line_thesis": "accelerated compute demand",
            "pure_play": [
                {"ticker": "NVDA", "name": "NVIDIA", "revenue_exposure_pct": 95, "purity_band": "PURE", "mechanism": "GPUs"},
                {"ticker": "AVGO", "name": "Broadcom", "revenue_exposure_pct": 25, "purity_band": "HIGH", "mechanism": "custom silicon"},
            ],
            "second_order": [
                {"ticker": "PWR", "name": "Quanta Services", "hop": "infrastructure", "causal_chain": "grid buildout"},
                {"ticker": "EATON", "name": "Eaton Corporation", "hop": "infrastructure", "causal_chain": "electrical gear"},
                {"ticker": "DCI", "name": "Donaldson", "hop": "supplier", "causal_chain": "cooling/filtration"},
                {"ticker": "EME", "name": "EMCOR", "hop": "supplier", "causal_chain": "optical transceivers"},  # WRONG
            ],
            "already_crowded": ["MSFT", "AMD"],
            "falsifiers": ["inference efficiency cuts demand"],
        }

    import app.research.theme_exposure_scorer as scorer
    monkeypatch.setattr(scorer, "score_theme", fake_score)

    def fake_mech(items, theme, model=None):
        return {it["ticker"]: {"verdict": ("WRONG" if it["ticker"] == "EME" else "OK"), "reason": "test"}
                for it in items}
    import app.research.theme_forward_ledger as tfl
    monkeypatch.setattr(tfl, "_verify_mechanisms", fake_mech)
    return db


def test_slug():
    assert te._slug("GLP-1 / anti-obesity drugs") == "glp-1-anti-obesity-drugs"
    assert te._slug("AI compute infrastructure") == "ai-compute-infrastructure"


def test_run_verification_gate(patched):
    r = te.run_theme_analysis("AI compute infrastructure", "desc", force=True)
    assert r["ok"] is True and r["cached"] is False

    # EATON resolved by NAME -> ETN, surfaced
    etn = [x for x in r["second_order"] if x["resolved_ticker"] == "ETN"]
    assert etn and etn[0]["ticker_corrected"] is True and etn[0]["surfaced"] is True

    # EME mechanism WRONG -> present but NOT surfaced (never surface an unverified pick)
    eme = [x for x in r["second_order"] if x["input_ticker"] == "EME"]
    assert eme and eme[0]["mechanism_verdict"] == "WRONG" and eme[0]["surfaced"] is False

    # sizing attached from sharadar_sf1
    nvda = [x for x in r["pure_play"] if x["resolved_ticker"] == "NVDA"][0]
    assert nvda["marketcap_m"] == 1_000_000 and nvda["revenue_m"] == 50_000

    # crowded down-rank resolved
    assert {c["ticker"] for c in r["already_crowded"]} == {"MSFT", "AMD"}

    v = r["verification"]
    assert v["checked"] == 6 and v["mechanism_wrong"] == 1 and v["surfaced"] == 5
    assert r["falsifiers"] == ["inference efficiency cuts demand"]


def test_cache_roundtrip(patched):
    r1 = te.run_theme_analysis("AI compute infrastructure", "desc", force=True)
    assert r1["cached"] is False
    r2 = te.run_theme_analysis("AI compute infrastructure", "desc")  # not forced -> served from cache
    assert r2["ok"] is True and r2["cached"] is True
    got = te.get_theme_analysis("AI compute infrastructure")
    assert got is not None and got["_cached"] is True and got["theme"] == "AI compute infrastructure"


def test_list_themes(patched):
    r = te.list_themes()
    assert r["ok"] is True and len(r["themes"]) >= 2
    assert all("slug" in t and "description" in t for t in r["themes"])
    assert "advice" in r["disclaimer"].lower()


def test_feature_disabled(monkeypatch):
    monkeypatch.setattr(te, "THEME_ENGINE_ENABLED", False)
    r = te.run_theme_analysis("AI compute infrastructure")
    assert r["ok"] is True and r["skipped"] is True


def test_empty_theme(patched):
    assert te.run_theme_analysis("")["ok"] is False


def test_scorer_failure_no_cache(patched, monkeypatch):
    import app.research.theme_exposure_scorer as scorer
    monkeypatch.setattr(scorer, "score_theme", lambda *a, **k: {"ok": False, "error": "llm down"})
    r = te.run_theme_analysis("Some Uncached Theme", force=True)
    assert r["ok"] is False and "llm down" in r["error"]
