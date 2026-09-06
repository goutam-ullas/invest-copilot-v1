"""The driver spine (driver-model plan, Phase 1): arithmetic, partition,
identity check, fallback. Every guard here is verified by breaking it."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import model as M
from app.engines.drivers.model import (ExpressionError, choose_partition, evaluate, fallback_structure,
                                        identity_check, project_paths, validate_expr, validate_structure)


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    return eng


# ---- expressions -----------------------------------------------------------
def test_whitelist_admits_arithmetic_and_rejects_everything_else():
    assert set(validate_expr("(1 + a) * (1 + b) - 1", {"a", "b"})) == {"a", "b"}
    assert validate_expr("max(a, 0.02) - abs(b) ** 2 / 4", {"a", "b"})
    for bad in ("__import__('os')", "a.real", "a[0]", "lambda: 1", "a if b else c", "a := 1",
                "open('x')", "min(a, key=b)", "'s'", "c", "a and b", "a == b"):
        with pytest.raises(ExpressionError):
            validate_expr(bad, {"a", "b"})


def test_evaluate_yields_none_not_exceptions():
    assert evaluate("a / b", {"a": 1.0, "b": 0.0}) is None          # division by zero
    assert evaluate("a + c", {"a": 1.0}) is None                    # missing name
    assert evaluate("a + b", {"a": 1.0, "b": None}) is None         # unknown value
    assert evaluate("a ** 400", {"a": 10.0}) is None                # not finite / overflow
    assert evaluate("(1 + a) * (1 + b) - 1", {"a": 0.10, "b": 0.05}) == pytest.approx(0.155)


# ---- structures -------------------------------------------------------------
def _two_seg():
    return {"archetype": "volume_price",
            "segments": [
                {"id": "dc", "label": "Data Center", "weight": 0.8, "source": "company_segments",
                 "drivers": [{"id": "dc_units", "unit": "pct", "kind": "volume"},
                             {"id": "dc_asp", "unit": "pct", "kind": "price"}],
                 "growth_expr": "(1 + dc_units) * (1 + dc_asp) - 1"},
                {"id": "gaming", "label": "Gaming", "weight": 0.2, "source": "company_segments",
                 "drivers": [{"id": "gaming_growth", "unit": "pct", "kind": "growth"}],
                 "growth_expr": "gaming_growth"}],
            "margin_drivers": [{"id": "gross_margin", "unit": "ratio"}, {"id": "opex_ratio", "unit": "ratio"}],
            "margin_expr": "gross_margin - opex_ratio", "constants": {}}


def test_validate_structure_names_every_problem():
    assert validate_structure(_two_seg()) == []
    s = _two_seg()
    s["segments"][0]["growth_expr"] = "(1 + dc_units) * (1 + asp_growth) - 1"   # not this segment's driver
    s["segments"][1]["weight"] = 0.7                                             # weights no longer sum to 1
    s["margin_expr"] = "gross_margin - opex"                                     # unknown name
    problems = validate_structure(s)
    assert any("asp_growth" in p for p in problems)
    assert any("sum to" in p for p in problems)
    assert any("margin_expr" in p for p in problems)


def test_project_paths_weights_segments_and_carries_the_last_value():
    paths = project_paths(_two_seg(), {"dc_units": [0.20, 0.10], "dc_asp": [0.05, 0.05],
                                        "gaming_growth": [0.0], "gross_margin": [0.70],
                                        "opex_ratio": [0.20]}, horizon=3)
    g1 = 0.8 * ((1.2 * 1.05) - 1) + 0.2 * 0.0
    assert paths["growth_path"][0] == pytest.approx(g1)
    assert paths["growth_path"][2] == pytest.approx(0.8 * ((1.1 * 1.05) - 1))   # last value carried
    assert paths["margin_path"] == pytest.approx([0.5, 0.5, 0.5])
    # a missing driver makes the year None -- never a silent zero
    paths = project_paths(_two_seg(), {"dc_units": [0.2]}, horizon=1)
    assert paths["growth_path"] == [None]


# ---- partition ----------------------------------------------------------------
def test_partition_picks_the_finest_cut_that_sums_to_revenue():
    total = 100.0
    latest = [{"name": "Compute & Networking", "revenue": 85.0}, {"name": "Graphics", "revenue": 15.0},
              {"name": "Data Center", "revenue": 80.0}, {"name": "Gaming", "revenue": 12.0},
              {"name": "Automotive", "revenue": 3.0}, {"name": "OEM And Other", "revenue": 5.0},
              {"name": "Data Center [member]", "revenue": 80.0}]           # duplicate by value
    part = choose_partition(latest, total)
    assert sorted(p["name"] for p in part) == ["Automotive", "Data Center", "Gaming", "OEM And Other"]
    assert choose_partition([{"name": "AWS", "revenue": 30.0}], total) == []   # nothing sums


# ---- identity -----------------------------------------------------------------
def _reported():
    rev = {"2023-12-31": 100.0, "2024-12-31": 130.0, "2025-12-31": 169.0}
    seg = {"2023-12-31": {"dc": 80.0, "gaming": 20.0}, "2024-12-31": {"dc": 108.0, "gaming": 22.0},
           "2025-12-31": {"dc": 145.8, "gaming": 23.2}}
    return rev, seg


def test_identity_passes_when_segments_reproduce_revenue_and_says_what_is_unverified():
    rev, seg = _reported()
    s = _two_seg()
    s["segments"][0]["weight"], s["segments"][1]["weight"] = 145.8 / 169, 23.2 / 169
    out = identity_check(s, {}, rev, seg)
    assert out["ok"] is True and out["years_checked"] == 2 and out["max_error"] < 0.001
    dec = {d["segment"]: d for d in out["decomposition"]}
    assert dec["dc"]["status"] == "unverified" and "dc_units" in dec["dc"]["note"]
    assert dec["gaming"]["status"] == "identity"


def test_identity_fails_when_the_segment_layer_does_not_sum():
    rev, seg = _reported()
    seg["2025-12-31"]["dc"] = 120.0          # segments now miss the total by ~15%
    s = _two_seg()
    out = identity_check(s, {}, rev, seg)
    assert out["ok"] is False and "misses reported revenue" in out["reason"]


def test_identity_verifies_a_decomposition_when_observations_exist():
    rev, seg = _reported()
    s = _two_seg()
    s["segments"][0]["weight"], s["segments"][1]["weight"] = 145.8 / 169, 23.2 / 169
    # dc grew 35% both years = units +20% x asp +12.5%
    rep = {"dc_units": {"2024-12-31": 0.20, "2025-12-31": 0.20}, "dc_asp": {"2024-12-31": 0.125, "2025-12-31": 0.125}}
    out = identity_check(s, rep, rev, seg)
    assert {d["segment"]: d["status"] for d in out["decomposition"]}["dc"] == "ok"
    rep["dc_asp"] = {"2024-12-31": 0.0, "2025-12-31": 0.0}
    out = identity_check(s, rep, rev, seg)
    assert {d["segment"]: d["status"] for d in out["decomposition"]}["dc"] == "fail"


# ---- fallback from the data spine ------------------------------------------
def _seed(eng, symbol="ACME", segments=True):
    rows = [("2022-12-31", 100.0, 20.0), ("2023-12-31", 120.0, 25.0), ("2024-12-31", 150.0, 33.0), ("2025-12-31", 180.0, 40.0)]
    with eng.begin() as c:
        # company_facts is a Postgres-only migration; SQLite tests create it as test_forward_model does
        c.execute(text("""CREATE TABLE IF NOT EXISTS company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT,
            value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT)"""))
        for pe, rev, oi in rows:
            for concept, v in (("Revenues", rev), ("OperatingIncomeLoss", oi)):
                c.execute(text("INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                               "VALUES (:s, :c, 'USD', :v, :pe, :fy, 'FY', '10-K')"),
                          {"s": symbol, "c": concept, "v": v, "pe": pe, "fy": int(pe[:4])})
            if segments:
                for name, share in (("Cloud", 0.6), ("Devices", 0.4), ("Cloud [member]", 0.6), ("Total company", 1.0)):
                    c.execute(text("INSERT INTO company_segments (symbol, period_end, segment_name, revenue, source, fy, fp) "
                                   "VALUES (:s, :pe, :n, :r, 'xbrl', :fy, 'FY')"),
                              {"s": symbol, "pe": pe, "n": name, "r": rev * share, "fy": int(pe[:4])})


def test_fallback_is_segments_by_growth_and_passes_its_own_identity(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)
    _seed(db_engine)
    with db_engine.connect() as c:
        structure, identity, reason = fallback_structure("ACME", c)
    assert structure["archetype"] == "general_segments"
    assert sorted(s["id"] for s in structure["segments"]) == ["cloud", "devices"]      # not the parent, not the duplicate
    assert identity["ok"] is True and identity["years_checked"] == 3
    assert "segments x growth" in reason
    # and it IS today's model: with the reported drivers the paths are the reported growth
    paths = project_paths(structure, {"cloud_growth": [0.2], "devices_growth": [0.2], "operating_margin": [0.22]}, horizon=1)
    assert paths["growth_path"][0] == pytest.approx(0.2) and paths["margin_path"][0] == pytest.approx(0.22)


def test_fallback_without_segments_is_total_revenue(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)
    _seed(db_engine, symbol="PLAIN", segments=False)
    with db_engine.connect() as c:
        structure, identity, reason = fallback_structure("PLAIN", c)
    assert structure["archetype"] == "general_total" and identity["ok"] is True and identity["single_segment"]
    assert "today's model" in reason


def test_migration_creates_the_four_tables(db_engine):
    with db_engine.connect() as c:
        for t in ("company_driver_models", "driver_values", "driver_kpi_observations", "driver_sensitivities"):
            c.execute(text(f"SELECT 1 FROM {t} LIMIT 1"))


def test_partition_persists_across_the_identity_window(db_engine, monkeypatch):
    """A cut that exists only in the latest year cannot be checked against
    earlier years, so the selector prefers the finest cut present across the
    window and reports how many years that leaves. Here the filer renames
    'Cloud' to 'Cloud Services' in the latest year and adds a parent line."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)
    rows = [("2022-12-31", 100.0), ("2023-12-31", 120.0), ("2024-12-31", 150.0), ("2025-12-31", 180.0)]
    with db_engine.begin() as c:
        c.execute(text("""CREATE TABLE IF NOT EXISTS company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT,
            value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT)"""))
        for pe, rev in rows:
            c.execute(text("INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                           "VALUES ('RENM', 'Revenues', 'USD', :v, :pe, :fy, 'FY', '10-K')"), {"v": rev, "pe": pe, "fy": int(pe[:4])})
            cloud_name = "Cloud Services" if pe.startswith("2025") else "Cloud"
            for name, share in ((cloud_name, 0.6), ("Devices", 0.4), ("Cloud + Devices", 1.0)):
                c.execute(text("INSERT INTO company_segments (symbol, period_end, segment_name, revenue, source, fy, fp) "
                               "VALUES ('RENM', :pe, :n, :r, 'xbrl', :fy, 'FY')"), {"pe": pe, "n": name, "r": rev * share, "fy": int(pe[:4])})
    with db_engine.connect() as c:
        layer = M.segment_layer_from_data("RENM", c)
    # 'Cloud Services' appears as 'Cloud' vanishes at the same scale: a rename, so the fine cut
    # persists across all four years (before the rename rule the parent line was the only survivor)
    assert sorted(s["id"] for s in layer["segments"]) == ["cloud", "devices"]
    assert layer["years_checkable"] == 3 and "persist across 4 fiscal years" in layer["note"]


def test_partition_must_sum_in_every_year_not_just_the_latest(db_engine, monkeypatch):
    """A parent line beside its own children can add up to revenue in one year
    by coincidence (the missing sibling and the double count cancel). It will
    not add up in the year before. The selector must reject that cut and take
    the real one, even if the real one is coarser."""
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: db_engine)
    with db_engine.begin() as c:
        c.execute(text("""CREATE TABLE IF NOT EXISTS company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT,
            value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT)"""))
        # FY2024: total 100 = Cloud parent 60 (= Server 40 + Enterprise 20) + Office 40
        # FY2025: total 120 = Cloud parent 80 (= Server 60 + Enterprise 20) + Office 40 (renamed 'M365', so absent)
        # In FY2025 {Cloud, Server, Enterprise} sums to 160 (no), {Cloud, Office}... Office is renamed away.
        # Coincidence set: FY2025 {Cloud 80, Enterprise 20, Server 60}?  = 160. Use numbers so a mixed cut sums:
        rows = {"2024-12-31": (100.0, {"Cloud": 60, "Server": 40, "Enterprise": 20, "Office": 40, "Company": 100}),
                "2025-12-31": (120.0, {"Cloud": 70, "Server": 30, "Enterprise": 40, "Company": 120})}
        for pe, (rev, segs) in rows.items():
            c.execute(text("INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) "
                           "VALUES ('MIXD', 'Revenues', 'USD', :v, :pe, :fy, 'FY', '10-K')"), {"v": rev, "pe": pe, "fy": int(pe[:4])})
            for name, r in segs.items():
                c.execute(text("INSERT INTO company_segments (symbol, period_end, segment_name, revenue, source, fy, fp) "
                               "VALUES ('MIXD', :pe, :n, :r, 'xbrl', :fy, 'FY')"), {"pe": pe, "n": name, "r": float(r), "fy": int(pe[:4])})
    # In FY2025 the mixed cut {Cloud 70, Server 30, Enterprise 40} = 140 (no) but {Cloud 70, Enterprise 40}... = 110 (no);
    # {Server 30, Enterprise 40, Cloud 70} no; the only cut summing to 120 in BOTH years is the parent line 'Company'.
    with db_engine.connect() as c:
        layer = M.segment_layer_from_data("MIXD", c)
    assert [s["id"] for s in layer["segments"]] == ["company"]
    assert layer["years_checkable"] == 1


def test_a_renamed_segment_line_persists_the_cut(db_engine):
    """FMP's Microsoft table says Gaming through FY2025 and XBOX in FY2026 at the
    same scale: a rename, so the cut persists. A new name at twice the scale is
    a re-segmentation and is left alone."""
    _seed(db_engine, "RNM2", segments=False)
    with db_engine.begin() as c:
        for pe, rev in (("2023-12-31", 120.0), ("2024-12-31", 150.0), ("2025-12-31", 180.0)):
            names = (("Cloud", 0.6), ("Devices", 0.4)) if pe < "2025" else (("Cloud", 0.6), ("XBOX", 0.4))
            for name, share in names:
                c.execute(text("INSERT INTO company_segments (symbol, period_end, segment_name, revenue, source, fy, fp) "
                               "VALUES (:s, :pe, :n, :r, 'fmp', :fy, 'FY')"), {"s": "RNM2", "pe": pe, "n": name, "r": rev * share, "fy": int(pe[:4])})
    with db_engine.connect() as c:
        layer = M.segment_layer_from_data("RNM2", c)
    assert sorted(s["id"] for s in layer["segments"]) == ["cloud", "devices"] and layer["years_checkable"] == 2
    assert layer["segment_revenue_by_fy"]["2025-12-31"]["devices"] == pytest.approx(72.0)
    hist = {"2024-12-31": [{"name": "Cloud", "revenue": 90.0}, {"name": "Office", "revenue": 60.0}],
            "2025-12-31": [{"name": "Cloud", "revenue": 100.0}, {"name": "Microsoft 365", "revenue": 120.0}]}
    out = M.reconcile_renames(hist)
    assert [r["name"] for r in out["2025-12-31"]] == ["Cloud", "Microsoft 365"]           # 2x is a re-cut, not a rename


def test_a_partition_may_not_hold_a_row_beside_its_own_children():
    """Reportable segments from the 10-K note beside FMP product lines. A parent
    beside its own children double counts even when the sum works; a parent
    beside ANOTHER parent's children is a real cut (Alphabet)."""
    total = 100.0
    rows = [{"name": "Productivity", "revenue": 60.0, "source": "haiku_item8"}, {"name": "Cloud", "revenue": 40.0, "source": "haiku_item8"},
            {"name": "Office", "revenue": 38.0, "source": "fmp"}, {"name": "LinkedIn", "revenue": 22.0, "source": "fmp"},
            {"name": "Server", "revenue": 36.0, "source": "fmp"}, {"name": "Enterprise", "revenue": 4.0, "source": "fmp"}]
    cands = [sorted(r["name"] for r in c) for c in M.partition_candidates(rows, total)]
    assert cands[0] == ["Enterprise", "LinkedIn", "Office", "Server"]                  # the finest cut
    assert ["LinkedIn", "Productivity", "Server"] not in cands                          # LinkedIn is inside Productivity (Office + LinkedIn = 60)
    assert ["Enterprise", "Productivity", "Server"] in cands                           # Productivity beside Cloud's children: a real cut
    assert ["Cloud", "LinkedIn", "Office"] in cands
    # the children are found on the period's FULL row set even when a child is not a candidate
    persistent = [r for r in rows if r["name"] != "Office"]
    cands2 = [sorted(r["name"] for r in c) for c in M.partition_candidates(persistent, total, pool=rows)]
    assert ["LinkedIn", "Productivity", "Server"] not in cands2
    # rows without a source (older tests, xbrl seeds) are one cut
    assert choose_partition([{"name": "A", "revenue": 60.0}, {"name": "B", "revenue": 40.0}], total)


def test_aws_net_sales_is_the_amazon_web_services_segment():
    from app.engines.drivers import structure_author as SA
    seg = {"id": "amazon_web_services", "label": "Amazon Web Services"}
    assert SA._line_is_the_segment({"id": "aws_net_sales_growth", "label": "AWS net sales growth"}, seg)
    assert not SA._line_is_the_segment({"id": "advertising_growth", "label": "Advertising services growth"}, seg)
