"""Tests for the forward-only theme-selection ledger (research-not-advice; never trades).

Covers the pure/deterministic surface — name normalization, symbol resolution, basket construction with the
crowded down-rank, seeded within-theme random controls, the tamper-evident seal, persistence round-trip, and
the pending/matured scoring — all on SQLite with the LLM calls monkeypatched. No network, no prod.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.research import theme_forward_ledger as tfl


# ----------------------------------------------------------------------------------------------------
# a tiny sharadar-shaped SQLite fixture
# ----------------------------------------------------------------------------------------------------
@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    with eng.connect() as c:
        c.execute(text("CREATE TABLE sharadar_tickers (ticker TEXT, name TEXT, sector TEXT, industry TEXT, "
                       "isdelisted INTEGER, lastpricedate TEXT, scalemarketcap TEXT, exchange TEXT)"))
        c.execute(text("CREATE TABLE sharadar_sep (ticker TEXT, date TEXT, closeadj REAL)"))
        c.execute(text("CREATE TABLE sharadar_sf1 (ticker TEXT, dimension TEXT, datekey TEXT, marketcap REAL, "
                       "revenue REAL)"))
        # universe: pure/second-order/crowded + INDUSTRY PEERS (extra Semis/E&C names so the industry-peer
        # control pool is strictly larger than the selection). ETN reachable only by name (ticker 'EATON').
        # SHEL = a nano-cap in Semiconductors that the hygiene floor must EXCLUDE from the control pool.
        L, N = "5 - Large", "1 - Nano"
        rows = [
            ("NVDA", "NVIDIA Corporation", "Technology", "Semiconductors", 0, "2026-07-17", L, "NASDAQ"),
            ("AVGO", "Broadcom Inc", "Technology", "Semiconductors", 0, "2026-07-17", L, "NASDAQ"),
            ("MPWR", "Monolithic Power Systems Inc", "Technology", "Semiconductors", 0, "2026-07-17", L, "NASDAQ"),
            ("PWR", "Quanta Services Inc", "Industrials", "Engineering & Construction", 0, "2026-07-17", L, "NYSE"),
            ("ETN", "Eaton Corporation plc", "Industrials", "Electrical Equipment", 0, "2026-07-17", L, "NYSE"),
            ("DCI", "Donaldson Company Inc", "Industrials", "Industrial Machinery", 0, "2026-07-17", L, "NYSE"),
            ("EME", "EMCOR Group Inc", "Industrials", "Engineering & Construction", 0, "2026-07-17", L, "NYSE"),
            ("MSFT", "Microsoft Corporation", "Technology", "Software", 0, "2026-07-17", L, "NASDAQ"),
            ("GOOGL", "Alphabet Inc", "Communication Services", "Internet", 0, "2026-07-17", L, "NASDAQ"),
            ("AMD", "Advanced Micro Devices Inc", "Technology", "Semiconductors", 0, "2026-07-17", L, "NASDAQ"),
            # pure industry peers (NOT named by the scorer) — populate the control pool:
            ("TXN", "Texas Instruments Inc", "Technology", "Semiconductors", 0, "2026-07-17", L, "NASDAQ"),
            ("ADI", "Analog Devices Inc", "Technology", "Semiconductors", 0, "2026-07-17", L, "NASDAQ"),
            ("QCOM", "Qualcomm Inc", "Technology", "Semiconductors", 0, "2026-07-17", L, "NASDAQ"),
            ("FIX", "Comfort Systems USA Inc", "Industrials", "Engineering & Construction", 0, "2026-07-17", L, "NYSE"),
            ("SHEL", "Shell Micro Semi Inc", "Technology", "Semiconductors", 0, "2026-07-17", N, "NASDAQ"),
            ("SPY", "SPDR S&P 500 ETF", "ETF", "ETF", 0, "2026-07-17", L, "NYSE"),
            ("RSP", "Invesco S&P 500 Equal Weight ETF", "ETF", "ETF", 0, "2026-07-17", L, "NYSE"),
        ]
        for r in rows:
            c.execute(text("INSERT INTO sharadar_tickers VALUES (:a,:b,:c,:d,:e,:f,:g,:h)"),
                      dict(zip("abcdefgh", r)))
        # three price dates so both a PAST anchor (2024-01-01 -> 18mo already matured vs today) and TODAY's
        # anchor (all horizons pending) can be exercised. Every name +30% from the 2023 entry to +18mo.
        for tk in [r[0] for r in rows]:
            for d, p in (("2023-12-15", 100.0), ("2025-06-01", 130.0), ("2026-07-17", 150.0)):
                c.execute(text("INSERT INTO sharadar_sep VALUES (:t,:d,:p)"), {"t": tk, "d": d, "p": p})
        c.commit()
    return eng


@pytest.fixture
def patched(db, monkeypatch):
    # patch app.db.get_engine everywhere the module imports it lazily
    import app.db
    monkeypatch.setattr(app.db, "get_engine", lambda: db)

    # a fake scorer output (no network)
    def fake_score(theme, desc=None, model=None):
        return {
            "ok": True, "_theme": theme, "one_line_thesis": "test thesis",
            "pure_play": [
                {"ticker": "NVDA", "name": "NVIDIA", "revenue_exposure_pct": 95, "purity_band": "PURE", "mechanism": "GPUs"},
                {"ticker": "AVGO", "name": "Broadcom", "revenue_exposure_pct": 25, "purity_band": "HIGH", "mechanism": "custom silicon"},
            ],
            "second_order": [
                {"ticker": "PWR", "name": "Quanta Services", "hop": "infrastructure", "causal_chain": "grid buildout"},
                {"ticker": "EATON", "name": "Eaton Corporation", "hop": "infrastructure", "causal_chain": "electrical gear"},
                {"ticker": "DCI", "name": "Donaldson", "hop": "supplier", "causal_chain": "cooling/filtration"},
                {"ticker": "EME", "name": "EMCOR", "hop": "supplier", "causal_chain": "optical transceivers"},  # WRONG mechanism
            ],
            "already_crowded": ["MSFT", "GOOGL", "AMD"],
            "falsifiers": ["inference efficiency cuts demand"],
        }

    def fake_grounding(result):
        return {"ok": True, "checked": 0, "hallucinated": [], "resolved": {}}

    import app.research.theme_exposure_scorer as scorer
    monkeypatch.setattr(scorer, "score_theme", fake_score)
    monkeypatch.setattr(scorer, "grounding_check", fake_grounding)

    # mechanism check flags EME as WRONG (construction firm, not optics), keeps the rest OK
    def fake_mech(items, theme, model=None):
        return {it["ticker"]: {"verdict": ("WRONG" if it["ticker"] == "EME" else "OK"), "reason": "test"}
                for it in items}

    monkeypatch.setattr(tfl, "_verify_mechanisms", fake_mech)
    return db


# ----------------------------------------------------------------------------------------------------
def test_norm_name():
    assert tfl._norm_name("Eaton Corporation plc") == "EATON"
    assert tfl._norm_name("NVIDIA Corp.") == "NVIDIA"
    assert tfl._norm_name("Invesco S&P 500 Equal Weight ETF") == "INVESCO S P 500 EQUAL WEIGHT ETF"


def test_build_entry_baskets_and_downrank(patched):
    e = tfl.build_theme_entry("AI compute", "desc", "2026-07-17")
    assert e["ok"] is True
    b = e["baskets"]
    # EME dropped (mechanism WRONG); EATON resolved by name -> ETN
    assert "EME" not in b["second_order"]
    assert "ETN" in b["second_order"]
    assert any(d["ticker"] == "EME" for d in e["dropped"]["mechanism_wrong"])
    # llm_selected = pure + second, crowded EXCLUDED (down-ranked)
    assert set(b["llm_selected"]) == {"NVDA", "AVGO", "PWR", "ETN", "DCI"}
    for c in ("MSFT", "GOOGL", "AMD"):
        assert c not in b["llm_selected"]
        assert c in b["crowded"]
    # exposed universe (LLM-named) includes crowded
    assert set(b["exposed_universe"]) == set(b["llm_selected"]) | {"MSFT", "GOOGL", "AMD"}
    # INDEPENDENT control universe = industry peers of the selected names (Semis + E&C + Electrical + Machinery),
    # includes non-named peers (TXN/ADI/QCOM/FIX) and EXCLUDES the nano-cap SHEL (hygiene floor).
    cu = set(b["control_universe"])
    assert {"TXN", "ADI", "QCOM", "FIX"} <= cu
    assert "SHEL" not in cu  # nano/micro floor
    assert "MSFT" not in cu  # Software industry not among the selected names' industries
    # entry prices captured incl. benchmarks (latest close <= anchor 2026-07-17 -> 150.0)
    assert e["entry_prices"]["NVDA"]["px"] == 150.0
    assert e["benchmarks"]["SPY"]["px"] == 150.0


def test_downrank_subtracts_crowded_overlap(db, monkeypatch):
    """A name flagged BOTH pure_play AND already_crowded must be EXCLUDED from llm_selected (LLY/NVO-style)."""
    import app.db
    monkeypatch.setattr(app.db, "get_engine", lambda: db)
    import app.research.theme_exposure_scorer as scorer

    def fake_score(theme, desc=None, model=None):
        return {"ok": True, "one_line_thesis": "x",
                "pure_play": [{"ticker": "NVDA", "name": "NVIDIA", "mechanism": "gpu"},
                              {"ticker": "AVGO", "name": "Broadcom", "mechanism": "silicon"}],
                "second_order": [{"ticker": "MPWR", "name": "Monolithic", "causal_chain": "power"}],
                "already_crowded": ["AVGO"], "falsifiers": []}  # AVGO is BOTH pure and crowded
    monkeypatch.setattr(scorer, "score_theme", fake_score)
    monkeypatch.setattr(scorer, "grounding_check", lambda r: {"ok": True, "hallucinated": []})
    monkeypatch.setattr(tfl, "_verify_mechanisms", lambda items, theme, model=None: {})

    e = tfl.build_theme_entry("T", "d", "2026-07-17")
    assert "AVGO" not in e["baskets"]["llm_selected"]   # down-ranked despite being pure_play
    assert "AVGO" in e["baskets"]["crowded"]
    assert set(e["baskets"]["llm_selected"]) == {"NVDA", "MPWR"}


def test_random_control_reproducible(patched):
    e1 = tfl.build_theme_entry("AI compute", "desc", "2026-07-17")
    e2 = tfl.build_theme_entry("AI compute", "desc", "2026-07-17")
    rc1, rc2 = e1["random_control"], e2["random_control"]
    assert rc1["seed"] == rc2["seed"]
    assert rc1["baskets"] == rc2["baskets"]  # fixed seed -> identical draws
    assert rc1["n_draws"] == tfl.RANDOM_DRAWS
    assert rc1["draw_pool_kind"] == "industry_peers"  # independent pool, not the LLM's own list
    assert all(len(bk) == len(e1["baskets"]["llm_selected"]) for bk in rc1["baskets"])
    # every random pick is drawn from the independent industry-peer control universe
    pool = set(e1["baskets"]["control_universe"])
    for bk in rc1["baskets"]:
        assert set(bk) <= pool


def test_seal_digest_reproducible_and_sensitive(patched):
    e = tfl.build_theme_entry("AI compute", "desc", "2026-07-17")
    d1 = tfl._seal_digest(e)
    d2 = tfl._seal_digest(e)
    assert d1 == d2 and len(d1) == 64
    e["baskets"]["llm_selected"] = e["baskets"]["llm_selected"] + ["ZZZZ"]
    assert tfl._seal_digest(e) != d1  # tamper-evident


def test_persist_status_and_score_today_all_pending(patched):
    """Today's anchor: nothing has matured at any horizon — the honest real-world state at seal time."""
    anchor = "2026-07-17"
    e = tfl.build_theme_entry("AI compute", "desc", anchor)
    assert tfl._persist([e], anchor)["written"] == 1
    st = tfl.status()
    assert st["ok"] and st["n_rows"] == 1 and st["themes"][0]["theme"] == "AI compute"
    h = tfl.score()["themes"][0]["horizons"]
    assert h["18mo"]["status"] == "pending" and h["3y"]["status"] == "pending" and h["5y"]["status"] == "pending"


def test_score_matured_past_anchor(patched):
    """A PAST anchor (2024-01-01): 18mo has matured vs today, 3y/5y still pending. Exercises the metric math."""
    anchor = "2024-01-01"
    e = tfl.build_theme_entry("AI compute", "desc", anchor)  # entry px = 100 (2023-12-15)
    assert tfl._persist([e], anchor)["written"] == 1
    h = tfl.score()["themes"][0]["horizons"]
    assert h["18mo"]["status"] == "matured"
    assert h["18mo"]["llm_selected_ret"] == pytest.approx(0.30)  # 130/100 - 1 (2025-06-01 price)
    assert h["18mo"]["within_theme_random_ret"] == pytest.approx(0.30)
    assert h["18mo"]["PRIMARY_selection_edge"] == pytest.approx(0.0)  # all names +30% in the fixture
    assert h["18mo"]["benchmarks"]["SPY"] == pytest.approx(0.30)
    assert h["3y"]["status"] == "pending" and h["5y"]["status"] == "pending"


def test_reseal_from_stored_no_llm(patched, monkeypatch):
    """reseal re-derives entries from STORED scorer output + STORED gate verdicts with ZERO LLM calls."""
    anchor = "2026-07-17"
    e = tfl.build_theme_entry("AI compute", "desc", anchor)
    tfl._persist([e], anchor)
    orig_digest = tfl._seal_digest(e)

    # if reseal touches the LLM the test fails loudly:
    def boom(*a, **k):
        raise AssertionError("reseal must not call the LLM")
    monkeypatch.setattr(tfl, "_verify_mechanisms", boom)

    r = tfl.reseal_from_stored(anchor)
    assert r["ok"] and r["persist"]["written"] == 1
    re = r["themes"][0]
    # deterministic design is stable -> same baskets, same seal, and EME still dropped via stored verdict
    assert re["baskets"]["llm_selected"] == e["baskets"]["llm_selected"]
    assert "EME" not in re["baskets"]["second_order"]
    assert tfl._seal_digest(re) == orig_digest


def test_snapshot_smoke(patched):
    led = tfl.snapshot(anchor="2026-07-17", persist=False)
    assert led["ok"] and led["ledger_version"] == tfl.LEDGER_VERSION
    assert len(led["themes"]) == len(tfl.THEMES)
    assert led["pre_registration"]["kill_criterion"]
    ok_entries = [t for t in led["themes"] if t.get("ok")]
    assert ok_entries and all(t.get("seal_digest") for t in ok_entries)
