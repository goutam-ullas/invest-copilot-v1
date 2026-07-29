"""Tests for the deterministic, cutoff-safe theme-emergence detector.

Research-not-advice; no LLM in the loop. Seeds a small company_docs on SQLite and checks the
corpus-NORMALIZED mention fraction (the load-bearing fix vs raw counts), the emergence slope, and the
point-in-time `until` cut.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines import theme_emergence_detector as ted


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    with eng.connect() as c:
        c.execute(text("CREATE TABLE company_docs (symbol TEXT, section TEXT, content TEXT, published_at TEXT)"))
        # Corpus GROWS each year (5 -> 10 -> 20 filers) AND the AI share also grows.
        # 2022: 5 filers, 1 mentions -> fraction 0.20
        # 2023: 10 filers, 3 mention  -> fraction 0.30
        # 2024: 20 filers, 8 mention  -> fraction 0.40  (rising fraction, NOT just rising raw count)
        plan = {"2022": (5, 1), "2023": (10, 3), "2024": (20, 8)}
        for yr, (filers, ai) in plan.items():
            for i in range(filers):
                content = ("we invest in artificial intelligence and machine learning" if i < ai
                           else "we manufacture industrial widgets")
                c.execute(text("INSERT INTO company_docs VALUES (:s,'ITEM_1_BUSINESS',:c,:d)"),
                          {"s": f"S{yr}_{i}", "c": content, "d": f"{yr}-03-15"})
        c.commit()
    import app.db
    monkeypatch.setattr(app.db, "get_engine", lambda: eng)
    return eng


def test_mention_fraction_normalizes_for_corpus_growth(db):
    r = ted.mention_fraction_series(["artificial intelligence", "machine learning"], since_year=2020)
    assert r["ok"] is True
    by_year = {p["year"]: p for p in r["series"]}
    assert by_year[2022]["filers"] == 5 and by_year[2022]["mentioning"] == 1
    assert by_year[2022]["fraction"] == pytest.approx(0.20)
    assert by_year[2023]["fraction"] == pytest.approx(0.30)
    assert by_year[2024]["fraction"] == pytest.approx(0.40)


def test_emergence_score_rising(db):
    r = ted.mention_fraction_series(["artificial intelligence", "machine learning"], since_year=2020)
    score = ted.emergence_score(r["series"], min_filers=1)
    assert score["rising"] is True
    assert score["slope"] > 0
    assert score["latest_fraction"] == pytest.approx(0.40)


def test_min_filers_floor_excludes_thin_years(db):
    r = ted.mention_fraction_series(["artificial intelligence"], since_year=2020)
    # floor above 2022's 5 filers -> only 2023 (10) + 2024 (20) count
    score = ted.emergence_score(r["series"], min_filers=8)
    assert score["n_years"] == 2


def test_pit_until_cut(db):
    # cutting at end of 2023 must exclude the 2024 rows entirely (point-in-time)
    r = ted.mention_fraction_series(["artificial intelligence"], since_year=2020, until="2023-12-31")
    years = {p["year"] for p in r["series"]}
    assert 2024 not in years and 2023 in years


def test_detect_contract_and_ranking(db):
    r = ted.detect({"AI": ["artificial intelligence", "machine learning"],
                    "NoiseTheme": ["nonexistent zzz term"]}, since_year=2020, min_filers=1)
    assert r["ok"] is True and len(r["themes"]) == 2
    # AI (rising) should outrank the empty NoiseTheme by slope
    assert r["themes"][0]["theme"] == "AI"


def test_feature_disabled(monkeypatch):
    monkeypatch.setattr(ted, "THEME_EMERGENCE_ENABLED", False)
    r = ted.detect()
    assert r["ok"] is True and r["skipped"] is True


def test_empty_terms(db):
    assert ted.mention_fraction_series([])["ok"] is False
