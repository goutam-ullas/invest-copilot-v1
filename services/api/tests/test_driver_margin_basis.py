"""Register 76: the margin a company steers by, bridged to the cash margin the kernel prices."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import margin_basis as MB
from app.engines.drivers import observations as O
from app.engines.drivers import values as V
from app.engines.drivers.store import latest_structure, store_structure

RATIOS = {"d_and_a": 0.10, "amortization": 0.04, "sbc": 0.05, "restructuring": 0.01, "fy": "2025-12-31"}


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS company_facts (symbol TEXT, concept TEXT, unit TEXT, value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT, frame TEXT, accn TEXT, filed TEXT)"))
        # FY2025: revenue 100, OI 30, depreciation 6 (bare tag), intangibles amortization 4, SBC 5, restructuring 1
        for concept, v in (("Revenues", 100.0), ("OperatingIncomeLoss", 30.0), ("Depreciation", 6.0), ("AmortizationOfIntangibleAssets", 4.0),
                           ("ShareBasedCompensation", 5.0), ("RestructuringCharges", 1.0)):
            c.execute(text("INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form, frame, accn, filed) "
                           "VALUES ('ACME', :c, 'USD', :v, '2025-12-31', 2025, 'FY', '10-K', 'CY2025', 'a1', '2026-02-01')"), {"c": concept, "v": v})
    return eng


def test_every_basis_bridges_to_the_same_cash_margin():
    om = 0.30
    non_gaap_om = om + RATIOS["sbc"] + RATIOS["amortization"] + RATIOS["restructuring"]      # what the company reports
    adj_ebitda = om + RATIOS["d_and_a"] + RATIOS["sbc"] + RATIOS["restructuring"]
    ebitda = om + RATIOS["d_and_a"]
    for basis, stated in (("operating_margin", om), ("non_gaap_operating_margin", non_gaap_om), ("adjusted_ebitda_margin", adj_ebitda), ("ebitda_margin", ebitda)):
        assert MB.to_kernel(stated, basis, RATIOS) == pytest.approx(0.40), basis                 # OI + D&A, stock compensation still a cost
    assert MB.bridge_path([0.30, None, 0.32], "operating_margin", RATIOS) == [pytest.approx(0.40), None, pytest.approx(0.42)]
    assert MB.normalise("Adjusted_EBITDA_margin") == "adjusted_ebitda_margin" and MB.normalise("nonsense") == "operating_margin"
    assert "stock compensation stays a cost" in MB.describe("adjusted_ebitda_margin", RATIOS)


def test_the_stated_margins_are_derived_from_the_filed_reconciliation_items(db_engine):
    with db_engine.connect() as c:
        rows = O.xbrl_observations("ACME", c, {"non_gaap_operating_margin", "adjusted_ebitda_margin", "ebitda_margin", "d_and_a_ratio", "sbc_ratio", "operating_margin"})
        got = {r["driver_id"]: r for r in rows if r["cadence"] == "annual"}
        assert got["operating_margin"]["value"] == pytest.approx(0.30)
        assert got["non_gaap_operating_margin"]["value"] == pytest.approx(0.40)                # 30 + 5 + 4 + 1
        assert got["adjusted_ebitda_margin"]["value"] == pytest.approx(0.46)                   # 30 + (6 + 4) + 5 + 1
        assert got["ebitda_margin"]["value"] == pytest.approx(0.40)
        assert got["d_and_a_ratio"]["value"] == pytest.approx(0.10)                            # bare Depreciation + intangibles amortization
        assert "ShareBasedCompensation 5" in got["non_gaap_operating_margin"]["quote"] and "AmortizationOfIntangibleAssets 4" in got["non_gaap_operating_margin"]["quote"]
        ratios = MB.bridge_ratios("ACME", c)
    assert ratios["d_and_a"] == pytest.approx(0.10) and ratios["sbc"] == pytest.approx(0.05) and ratios["amortization"] == pytest.approx(0.04)
    assert ratios["source"]["d_and_a"] == "Depreciation+AmortizationOfIntangibleAssets at FY2025"


def test_the_kernel_prices_the_bridged_margin(monkeypatch):
    seen = {}
    monkeypatch.setattr(V, "price_paths", lambda ctx, g, m: seen.setdefault("margin", m) and 1.0)
    st = {"segments": [{"id": "total", "weight": 1.0, "drivers": [{"id": "revenue_growth"}], "growth_expr": "revenue_growth"}],
          "margin_drivers": [{"id": "adjusted_ebitda_margin"}], "margin_expr": "adjusted_ebitda_margin", "constants": {}}
    ctx = {"margin_bridge": {"basis": "adjusted_ebitda_margin", "ratios": RATIOS}}
    V.price_drivers(ctx, st, {"revenue_growth": [0.1] * V.HORIZON, "adjusted_ebitda_margin": [0.46] * V.HORIZON})
    assert seen["margin"][0] == pytest.approx(0.40)
    seen.clear()
    V.price_drivers({}, st, {"revenue_growth": [0.1] * V.HORIZON, "adjusted_ebitda_margin": [0.46] * V.HORIZON})
    assert seen["margin"][0] == pytest.approx(0.46)                                            # no bridge in the context: unchanged


def test_the_basis_is_detected_from_the_release_and_applied_with_tags_carried(db_engine):
    from app.engines.drivers.press_releases import SOURCE
    st = {"archetype": "marketplace", "segments": [{"id": "total", "weight": 1.0, "drivers": [{"id": "revenue_growth", "unit": "pct", "kind": "growth"}], "growth_expr": "revenue_growth"}],
          "margin_drivers": [{"id": "operating_margin", "label": "GAAP operating margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
          "margin_expr": "operating_margin", "constants": {}}
    with db_engine.connect() as c:
        v1 = store_structure(c, "ACME", "us", st, status="active", identity={}, authored_by="test")
        c.execute(text("INSERT INTO driver_claim_tags (symbol, region, claim_id, structure_version, driver_id, polarity, confidence, scope, source, model, reason, claim_text) "
                       "VALUES ('ACME', 'us', 'c1', :v, 'operating_margin', 'higher', 0.9, NULL, 'model:sonnet', 'm', 'r', 'margins widen')"), {"v": v1})
        c.execute(text("INSERT INTO driver_source_docs (symbol, region, source, source_ref, published_at, content) VALUES ('ACME', 'us', :src, 'acc1', '2026-08-01', :t)"),
                  {"src": SOURCE, "t": "Adjusted EBITDA grew 30% to $2.5 billion. Adjusted EBITDA margin was 16%. A reconciliation of Adjusted EBITDA to net income follows. " * 2})
        c.commit()
        assert MB.detect_basis("ACME", c) == ("adjusted_ebitda_margin", "the release names adjusted EBITDA margin 6 times")
        assert MB.basis_of(st) == "operating_margin"
        out = MB.apply_basis("ACME", c)
        assert out["ok"] and out["basis"] == "adjusted_ebitda_margin" and out["version"] == v1 + 1 and out["replaced"] == ["operating_margin"]
        cur = latest_structure(c, "ACME", "us")
        assert cur["version"] == v1 + 1 and cur["status"] == "active"
        s2 = cur["structure"]
        assert s2["margin_expr"] == "adjusted_ebitda_margin" and s2["margin_basis"] == "adjusted_ebitda_margin"
        assert s2["margin_drivers"][0]["label"] == "Adjusted EBITDA margin" and s2["margin_drivers"][0]["history_source"] == "xbrl"
        assert MB.basis_of(s2) == "adjusted_ebitda_margin"
        tags = c.execute(text("SELECT driver_id, source FROM driver_claim_tags WHERE symbol='ACME' AND structure_version = :v"), {"v": v1 + 1}).fetchall()
        assert [tuple(t) for t in tags] == [("adjusted_ebitda_margin", "model:carried")]                   # the tag followed the renamed line
        again = MB.apply_basis("ACME", c)
        assert again["ok"] and again.get("unchanged")                                                     # idempotent


def test_a_decomposed_margin_keeps_its_gaap_lines(db_engine):
    from app.engines.drivers.press_releases import SOURCE
    st = {"archetype": "general_total", "segments": [{"id": "total", "weight": 1.0, "drivers": [{"id": "revenue_growth", "unit": "pct", "kind": "growth"}], "growth_expr": "revenue_growth"}],
          "margin_drivers": [{"id": "gross_margin", "unit": "ratio", "kind": "rate"}, {"id": "opex_ratio", "unit": "ratio", "kind": "cost"}],
          "margin_expr": "gross_margin - opex_ratio", "constants": {}}
    with db_engine.connect() as c:
        v1 = store_structure(c, "ACME", "us", st, status="active", identity={}, authored_by="test")
        c.execute(text("INSERT INTO driver_source_docs (symbol, region, source, source_ref, published_at, content) VALUES ('ACME', 'us', :src, 'acc2', '2026-08-01', :t)"),
                  {"src": SOURCE, "t": "Non-GAAP operating income was $1 billion; non-GAAP operating margin 40%. Non-GAAP operating income excludes stock compensation. " * 2})
        c.commit()
        out = MB.apply_basis("ACME", c)
        assert out["ok"] and out.get("unchanged") and out["basis"] == "operating_margin" and "decomposed margin kept" in out["why"]
        assert latest_structure(c, "ACME", "us")["version"] == v1


def test_a_quarterly_stated_margin_uses_the_years_ratios_where_the_quarter_is_not_tagged_and_bridges_back_exactly(db_engine):
    """UBER: stock compensation is a year-to-date cash-flow line, no quarterly value; the quarter's
    adjusted EBITDA margin takes the FY ratio, and the bridge subtracts the same ratio."""
    with db_engine.begin() as c:
        # Q1 2026: revenue 30, OI 12, depreciation 1.8 (quarterly frame); no quarterly SBC or amortization
        for concept, v in (("Revenues", 30.0), ("OperatingIncomeLoss", 12.0), ("Depreciation", 1.8)):
            c.execute(text("INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form, frame, accn, filed) "
                           "VALUES ('ACME', :c, 'USD', :v, '2026-03-31', 2026, 'Q1', '10-Q', 'CY2026Q1', 'a2', '2026-05-01')"), {"c": concept, "v": v})
    with db_engine.connect() as c:
        rows = O.xbrl_observations("ACME", c, {"adjusted_ebitda_margin", "operating_margin"})
        q = {r["driver_id"]: r for r in rows if r["cadence"] == "quarterly" and r["period_end"] == "2026-03-31"}
        assert q["operating_margin"]["value"] == pytest.approx(0.40)
        # 0.40 + D&A 1.8/30 (the quarter's, depreciation only: no quarterly amortization tagged) + SBC 5% (FY) + restructuring 1% (FY)
        assert q["adjusted_ebitda_margin"]["value"] == pytest.approx(0.40 + 0.06 + 0.05 + 0.01)
        assert "ShareBasedCompensation at FY2025" in q["adjusted_ebitda_margin"]["quote"] and "for the quarter" in q["adjusted_ebitda_margin"]["quote"]
        ratios = MB.bridge_ratios("ACME", c)
    assert ratios["period_end"] == "2026-03-31" and ratios["sbc"] == pytest.approx(0.05) and ratios["d_and_a"] == pytest.approx(0.06)
    assert MB.to_kernel(q["adjusted_ebitda_margin"]["value"], "adjusted_ebitda_margin", ratios) == pytest.approx(0.40 + 0.06)
    assert MB.to_kernel(q["operating_margin"]["value"], "operating_margin", ratios) == pytest.approx(0.40 + 0.06)   # the same cash margin from either basis


def test_apply_basis_does_not_version_a_structure_already_on_gaap(db_engine):
    st = {"archetype": "general_total", "segments": [{"id": "total", "weight": 1.0, "drivers": [{"id": "revenue_growth", "unit": "pct", "kind": "growth"}], "growth_expr": "revenue_growth"}],
          "margin_drivers": [{"id": "gross_margin", "unit": "ratio", "kind": "rate"}, {"id": "opex_ratio", "unit": "ratio", "kind": "cost"}],
          "margin_expr": "gross_margin - opex_ratio", "constants": {}}
    with db_engine.connect() as c:
        v1 = store_structure(c, "ACME", "us", st, status="active", identity={}, authored_by="test")
        out = MB.apply_basis("ACME", c)                                     # no release cached -> GAAP -> already there
        assert out["ok"] and out.get("unchanged") and out["version"] == v1
        assert latest_structure(c, "ACME", "us")["structure"]["margin_expr"] == "gross_margin - opex_ratio"


def test_d_and_a_merges_concepts_per_period_and_adds_amortization_only_beside_bare_depreciation(db_engine):
    """AVGO tags the combined D&A line in its 10-Qs and bare Depreciation in the 10-K; the first
    concept with any rows must not shadow the others' periods (the first prod pass read D&A as zero)."""
    with db_engine.begin() as c:
        c.execute(text("INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form, frame, accn, filed) "
                       "VALUES ('ACME', 'DepreciationDepletionAndAmortization', 'USD', 3.0, '2026-03-31', 2026, 'Q1', '10-Q', 'CY2026Q1', 'a2', '2026-05-01')"))
    with db_engine.connect() as c:
        da = O.d_and_a_series("ACME", c)
    assert da["annual"]["2025-12-31"]["value"] == pytest.approx(10.0) and da["annual"]["2025-12-31"]["concept"] == "Depreciation+AmortizationOfIntangibleAssets"
    assert da["quarterly"]["2026-03-31"]["value"] == pytest.approx(3.0) and da["quarterly"]["2026-03-31"]["concept"] == "DepreciationDepletionAndAmortization"
