"""Register 78 phase 3: the multiple against the name's own history, its peers and its themes."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import relative as R


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS company_facts (symbol TEXT, concept TEXT, unit TEXT, value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT, frame TEXT, accn TEXT, filed TEXT)"))
        def facts(sym, pe, rev, oi, da, shares, debt, cash):
            for concept, v in (("Revenues", rev), ("OperatingIncomeLoss", oi), ("DepreciationDepletionAndAmortization", da),
                               ("CommonStockSharesOutstanding", shares), ("LongTermDebt", debt), ("CashAndCashEquivalentsAtCarryingValue", cash)):
                c.execute(text("INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form, frame, accn, filed) "
                               "VALUES (:s, :c, 'USD', :v, :pe, :fy, 'FY', '10-K', :fr, 'a', :pe)"),
                          {"s": sym, "c": concept, "v": v, "pe": pe, "fy": int(pe[:4]), "fr": f"CY{pe[:4]}"})
        # ACME: EBITDA 10, 12, 15 over three years; one share; no debt or cash; closes 120, 180, 300 -> 12x, 15x, 20x
        for pe, oi, da, px in (("2023-12-31", 8.0, 2.0, 120.0), ("2024-12-31", 10.0, 2.0, 180.0), ("2025-12-31", 12.0, 3.0, 300.0)):
            facts("ACME", pe, 100.0, oi, da, 1.0, 0.0, 0.0)
            c.execute(text("INSERT INTO market_price_daily (symbol, region, ts, close) VALUES ('ACME', 'us', :ts, :px)"), {"ts": pe + " 00:00:00", "px": px})
        # a peer at 10x and a theme mate at 30x, each on one year
        facts("PEER", "2025-12-31", 100.0, 8.0, 2.0, 1.0, 0.0, 0.0)
        c.execute(text("INSERT INTO market_price_daily (symbol, region, ts, close) VALUES ('PEER', 'us', '2025-12-31 00:00:00', 100.0)"))
        facts("MATE", "2025-12-31", 100.0, 8.0, 2.0, 1.0, 0.0, 0.0)
        c.execute(text("INSERT INTO market_price_daily (symbol, region, ts, close) VALUES ('MATE', 'us', '2025-12-31 00:00:00', 300.0)"))
        payload = {"pure_play": [{"ticker": "ACME", "resolved_ticker": "ACME"}, {"ticker": "MATE", "resolved_ticker": "MATE"}], "second_order": []}
        c.execute(text("INSERT INTO theme_exposure_analyses (theme_slug, theme, as_of, payload_json) VALUES ('ai-infra', 'AI infrastructure', '2026-09', :p)"), {"p": json.dumps(payload)})
    return eng


def test_the_multiple_against_own_history_peers_and_themes(db_engine, monkeypatch):
    import app.engines.comps_engine as CE
    monkeypatch.setattr(CE, "build_peer_group", lambda symbol, conn, max_peers=12: ["PEER", "ACME"])
    with db_engine.connect() as c:
        own = R.multiple_history(c, "ACME", "us", spot=450.0)
        assert [y["multiple"] for y in own["years"]] == [20.0, 15.0, 12.0] and own["median"] == 15.0 and own["n"] == 3
        assert own["current"] == 30.0 and "FY2025" in own["current_basis"]                       # 450 / 15
        rel = R.relative(c, "ACME", "us", spot=450.0)
    by = {l["context"]: l for l in rel["lines"]}
    assert by["own_history"]["state"] == "above" and "30.0x trailing EV/EBITDA today against a 15.0x median over 3 fiscal year-ends" in by["own_history"]["detail"]
    assert by["peers"]["reference"] == 10.0 and by["peers"]["state"] == "above" and "PEER" in by["peers"]["detail"]
    assert by["theme"]["label"] == "Theme: AI infrastructure" and by["theme"]["reference"] == 30.0 and by["theme"]["state"] == "at"
    assert "pure play" in by["theme"]["detail"]
    assert rel["text"].startswith("The multiple sits above the name's own history and at or below its theme basket")
    assert "no verdict" in rel["basis"]


def test_relative_never_raises_without_data(db_engine):
    with db_engine.connect() as c:
        rel = R.relative(c, "NONE", "us", spot=10.0)
    assert rel["lines"] == [] and rel["text"] is None


def test_uber_uses_curated_platform_peers_not_broad_sector_padding(db_engine, monkeypatch):
    import app.engines.comps_engine as CE
    monkeypatch.setattr(CE, "build_peer_group", lambda *a, **k: (_ for _ in ()).throw(AssertionError("fallback should not run")))
    mults = {"DASH": 22.0, "LYFT": 12.0, "ABNB": 18.0, "BKNG": 14.0, "NOW": 80.0, "AMD": 45.0}
    monkeypatch.setattr(R, "_current_multiple", lambda conn, sym, region: mults.get(sym))
    with db_engine.connect() as c:
        peers = R.peer_multiples(c, "UBER", "us", max_peers=12)
    names = [p["symbol"] for p in peers["names"]]
    assert peers["label"] == "Platform peers"
    assert names == ["DASH", "LYFT", "ABNB", "BKNG"]
    assert "NOW" not in names and "AMD" not in names
    assert peers["median"] == pytest.approx(16.0)


def test_share_counts_are_put_on_todays_basis_across_splits():
    # a 10:1 in 2024 and a 4:1 in 2021, neither restated; buybacks in between
    shares = {"2025-12-31": 24.5e9, "2024-12-31": 24.9e9, "2023-12-31": 2.50e9, "2022-12-31": 2.52e9, "2021-12-31": 2.55e9, "2020-12-31": 0.64e9}
    adj = R.split_adjusted(shares)
    assert adj["2025-12-31"] == 24.5e9 and adj["2023-12-31"] == pytest.approx(25.0e9) and adj["2020-12-31"] == pytest.approx(25.6e9)
