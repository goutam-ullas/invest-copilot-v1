# tests/test_theme_branch_ledger.py
"""Tests for the T1 branch/milestone/claims machinery (prereg 074cdc47)."""
from __future__ import annotations

import gzip
import json

import pytest
from sqlalchemy import create_engine, text

from app.research import theme_branch_ledger as tbl
from tests.test_sector_trajectory import _synthetic_panel


@pytest.fixture
def db(tmp_path):
    return create_engine(f"sqlite:///{tmp_path/'t.db'}")


def _write_gz(path, obj):
    with gzip.open(path, "wt") as f:
        json.dump(obj, f)
    return str(path)


def _hyperscaler_panels(tmp_path, capex_growth=0.20):
    """Minimal s1-format + ext-format panels for the deterministic resolvers."""
    cols = ["ticker", "datekey", "reportperiod", "revenue", "opinc", "ebitda"]
    rows = []
    ecols = ["ticker", "datekey", "reportperiod", "capex", "ncfo", "fcf",
             "marketcap", "ev", "ps"]
    erows = []
    for t in list(tbl.HYPERSCALERS) + ["NVDA"]:
        for fy, rev, cap in ((2025, 100e9, -50e9),
                            (2026, 118e9, -50e9 * (1 + capex_growth)),
                            (2027, 130e9, -52e9)):
            rows.append([t, f"{fy+1}-02-15", f"{fy}-06-30", rev, 30e9, None])
            erows.append([t, f"{fy+1}-02-15", f"{fy}-06-30", cap, 90e9,
                          40e9, 2e12, 2.1e12, 8.0])
    s1 = _write_gz(tmp_path / "s1.json.gz",
                   {"sf1_ary": {"cols": cols, "rows": rows},
                    "tickers": {"cols": ["ticker", "sector", "industry",
                                         "currency", "isdelisted"],
                                "rows": [[t, "Tech", "Semiconductors", "USD",
                                          False] for t in
                                         list(tbl.HYPERSCALERS) + ["NVDA"]]},
                    "base_rate_cohorts": {"cols": [], "rows": []}})
    ext = _write_gz(tmp_path / "ext.json.gz", {"sf1_ary_ext":
                                               {"cols": ecols, "rows": erows}})
    return s1, ext


def test_seal_milestones_write_once(db):
    with db.connect() as conn:
        out = tbl.seal_milestones(conn, today="2026-08-09")
        assert out["sealed"] == 7 and out["already_sealed"] == 0
        again = tbl.seal_milestones(conn, today="2026-08-10")
        assert again["sealed"] == 0 and again["already_sealed"] == 7


def test_deterministic_resolution_and_due_gating(db, tmp_path):
    s1, ext = _hyperscaler_panels(tmp_path, capex_growth=0.20)
    with db.connect() as conn:
        tbl.seal_milestones(conn, today="2026-08-09")
        # before due: nothing resolves
        out = tbl.resolve_milestones(conn, s1, ext, today="2026-12-31")
        assert out["resolved"] == 0
        # after m1's due (2027-03-31): capex growth +20% >= 15% -> TRUE
        out = tbl.resolve_milestones(conn, s1, ext, today="2027-04-15")
        assert out["resolved"] == 1
        r = conn.execute(text(
            "SELECT outcome, brier, evidence FROM theme_branch_milestones "
            "WHERE milestone_id='ai_m1_capex_fy26'")).fetchone()
        assert r[0] == 1
        assert r[1] == pytest.approx((0.80 - 1.0) ** 2)
        assert r[2].startswith("deterministic:")
        probs = tbl.branch_probs(conn, "ai-compute-infrastructure")
        assert probs["odds_h1_over_h2"] == pytest.approx(2.0)   # LR 2.0 TRUE
        assert probs["p_h1"] == pytest.approx(2 / 3)
        # manual milestone resolves only via the manual dict
        out = tbl.resolve_milestones(
            conn, s1, ext, today="2028-01-15",
            manual={"ai_m6_ai_revenue_disclosure": (False, "only MSFT disclosed")})
        rows = conn.execute(text(
            "SELECT milestone_id, outcome FROM theme_branch_milestones "
            "WHERE status='resolved' ORDER BY milestone_id")).fetchall()
        ids = {r[0]: r[1] for r in rows}
        assert ids["ai_m6_ai_revenue_disclosure"] == 0
        # FALSE divides the odds by its LR (1.8)
        probs2 = tbl.branch_probs(conn, "ai-compute-infrastructure")
        assert probs2["odds_h1_over_h2"] == pytest.approx(2.0 / 1.8)


def test_fund_claims_seal_and_score(db, tmp_path, monkeypatch):
    monkeypatch.setattr(tbl, "BASE_FY", 2018)   # synthetic panel spans ..2025
    raw = _synthetic_panel(n_ind=3, n_firms=30)
    s1 = _write_gz(tmp_path / "p.json.gz", raw)
    basket = [f"T00F{f:02d}" for f in range(6)]  # 6 IND00 members
    art = tmp_path / "art.json"
    art.write_text(json.dumps(
        {"themes": [{"theme": "Test Theme",
                     "baskets": {"llm_selected": basket}}]}))
    with db.connect() as conn:
        out = tbl.seal_fund_claims(conn, str(art), s1, today="2026-08-09")
        assert out["sealed"] == 3               # 1 theme x 3 horizons
        assert tbl.seal_fund_claims(conn, str(art), s1)["sealed"] == 0
        res = tbl.score_fund_claims(conn, s1, today="2026-08-09")
        assert res["claims_scored"] == 3        # all horizons matured
        rows = conn.execute(text(
            "SELECT horizon_years, status, basket_growth, control_growth, "
            "hit FROM theme_fundamental_claims ORDER BY horizon_years"
        )).fetchall()
        for h, status, bg, cg, hit in rows:
            assert status == "resolved"
            assert bg is not None and cg is not None
            assert hit == int(bg > cg)


def test_states_smoke(tmp_path):
    s1, ext = _hyperscaler_panels(tmp_path)
    art = tmp_path / "art.json"
    art.write_text(json.dumps(
        {"themes": [{"theme": "AI compute infrastructure",
                     "baskets": {"llm_selected": list(tbl.HYPERSCALERS)}}]}))
    out = tbl.compute_states(s1, ext, str(art), fy=2026)
    e = out["themes"]["ai-compute-infrastructure"]
    assert e["capex_growth"] == pytest.approx(0.20, abs=1e-9)
    assert e["capex_to_ocf"] == pytest.approx(60e9 * 5 / (90e9 * 5), rel=1e-6)
    assert out["grade"] == "monitor_only_never_gates"
