"""KPI observations with provenance (driver-model plan, Phase 2)."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import observations as O
from app.engines.drivers.store import store_structure
from tests.test_driver_model import _seed  # noqa: F401


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.forward_model.get_engine", lambda: eng)
    with eng.begin() as c:
        c.execute(text("""CREATE TABLE IF NOT EXISTS company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT,
            value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT, frame TEXT, accn TEXT)"""))
        c.execute(text("""CREATE TABLE IF NOT EXISTS earnings_transcript_signals (
            symbol TEXT, quarter_label TEXT, call_date TEXT)"""))
    return eng


def _facts(eng, symbol="ACME"):
    """FY2024 and FY2025 revenue/gross profit: three-month quarters with CY
    frames, a year-to-date duplicate for Q2/Q3 without a frame, and the FY."""
    rows = []
    for fy, base in (("2024", 100.0), ("2025", 120.0)):
        q = base / 4
        for i, (pe, fp) in enumerate(((f"{fy}-03-31", "Q1"), (f"{fy}-06-30", "Q2"), (f"{fy}-09-30", "Q3"))):
            rows.append(("Revenues", pe, fp, f"CY{fy}Q{i+1}", q * (1 + 0.1 * i)))
            rows.append(("GrossProfit", pe, fp, f"CY{fy}Q{i+1}", 0.6 * q * (1 + 0.1 * i)))
            if fp != "Q1":
                rows.append(("Revenues", pe, fp, None, q * (i + 1) * 1.05))       # YTD, no frame
        rev_fy = q * (1 + 1.1 + 1.2) + q * 1.3
        rows.append(("Revenues", f"{fy}-12-31", "FY", f"CY{fy}", rev_fy))
        rows.append(("GrossProfit", f"{fy}-12-31", "FY", f"CY{fy}", 0.6 * rev_fy))
    with eng.begin() as c:
        for concept, pe, fp, frame, v in rows:
            c.execute(text("INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form, filed, frame, accn) "
                           "VALUES (:s, :c, 'USD', :v, :pe, :fy, :fp, '10-Q', :filed, :fr, 'acc-1')"),
                      {"s": symbol, "c": concept, "v": v, "pe": pe, "fy": int(pe[:4]), "fp": fp, "filed": pe, "fr": frame})


def test_xbrl_series_keeps_three_month_quarters_and_derives_q4(db_engine):
    _facts(db_engine)
    with db_engine.connect() as c:
        s = O.xbrl_series("ACME", c, "revenue")
    assert sorted(s["annual"]) == ["2024-12-31", "2025-12-31"]
    assert sorted(s["quarterly"]) == ["2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31",
                                      "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
    assert s["quarterly"]["2025-06-30"]["value"] == pytest.approx(30 * 1.1)        # the framed 3-month row, not YTD
    assert s["quarterly"]["2025-12-31"]["value"] == pytest.approx(30 * 1.3)        # FY minus Q1..Q3
    assert s["quarterly"]["2025-12-31"].get("derived")


def test_xbrl_observations_carry_quotes_and_refs(db_engine):
    _facts(db_engine)
    with db_engine.connect() as c:
        rows = O.xbrl_observations("ACME", c, {"gross_margin", "revenue_growth", "iphone_units_growth"})
    gm = [r for r in rows if r["driver_id"] == "gross_margin"]
    assert all(abs(r["value"] - 0.6) < 1e-9 for r in gm) and len(gm) == 10       # 8 quarters + 2 years
    assert all(r["quote"] and r["source_ref"] and r["source"] == "xbrl" for r in rows)
    g = {r["period_end"]: r["value"] for r in rows if r["driver_id"] == "revenue_growth" and r["cadence"] == "quarterly"}
    assert g["2025-03-31"] == pytest.approx(0.2)                                  # 30 vs 25
    assert not [r for r in rows if r["driver_id"] == "iphone_units_growth"]        # not XBRL-derivable


def test_gaap_gross_margin_alias_uses_xbrl_gross_profit_over_revenue(db_engine):
    _facts(db_engine, "NVDA")
    with db_engine.connect() as c:
        rows = O.xbrl_observations("NVDA", c, {"gaap_gross_margin"})

    gm = [r for r in rows if r["driver_id"] == "gaap_gross_margin"]
    assert gm
    assert all(abs(r["value"] - 0.6) < 1e-9 for r in gm)
    assert all(r["source"] == "xbrl" for r in gm)


def test_fmp_statement_observations_cover_non_us_current_statements():
    annual = [
        {"date": "2025-12-31", "reportedCurrency": "TWD", "revenue": 384.0, "grossProfit": 230.4,
         "operatingIncome": 195.6, "operatingExpenses": 34.8, "filingDate": "2026-04-16"},
        {"date": "2024-12-31", "reportedCurrency": "TWD", "revenue": 288.0, "grossProfit": 144.0,
         "operatingIncome": 120.0, "operatingExpenses": 24.0, "filingDate": "2025-04-17"},
    ]
    quarterly = [
        {"date": "2026-06-30", "reportedCurrency": "TWD", "revenue": 120.0, "grossProfit": 84.0,
         "operatingIncome": 72.0, "operatingExpenses": 12.0, "filingDate": "2026-08-14"},
        {"date": "2025-06-30", "reportedCurrency": "TWD", "revenue": 100.0, "grossProfit": 60.0,
         "operatingIncome": 52.0, "operatingExpenses": 8.0, "filingDate": "2025-08-14"},
    ]

    rows = O._fmp_statement_observations_from_rows(
        "TSM",
        {"total_growth", "gross_margin", "opex_ratio"},
        annual_rows=annual,
        quarterly_rows=quarterly,
    )

    latest = {(r["driver_id"], r["period_end"], r["cadence"]): r for r in rows}
    assert latest[("total_growth", "2026-06-30", "quarterly")]["value"] == pytest.approx(0.20)
    assert latest[("gross_margin", "2026-06-30", "quarterly")]["value"] == pytest.approx(0.70)
    assert latest[("opex_ratio", "2026-06-30", "quarterly")]["value"] == pytest.approx(0.10)
    assert all(r["source"] == "fmp_statement" and "Financial Modeling Prep income statement" in r["quote"] for r in rows)


def test_gross_margin_derives_from_revenue_less_cost_when_gross_profit_missing(db_engine):
    with db_engine.begin() as c:
        for pe, fp, rev, cost in (
            ("2025-06-30", "Q2", 100.0, 24.0),
            ("2026-06-30", "Q2", 140.0, 35.0),
        ):
            c.execute(text("""INSERT INTO company_facts
                              (symbol, concept, unit, value, period_end, fy, fp, form, filed, frame, accn)
                              VALUES ('ACME', 'Revenues', 'USD', :rev, :pe, :fy, :fp, '10-Q', :pe, :frame, 'acc')"""),
                      {"rev": rev, "pe": pe, "fy": int(pe[:4]), "fp": fp, "frame": f"CY{pe[:4]}Q2"})
            c.execute(text("""INSERT INTO company_facts
                              (symbol, concept, unit, value, period_end, fy, fp, form, filed, frame, accn)
                              VALUES ('ACME', 'CostOfRevenue', 'USD', :cost, :pe, :fy, :fp, '10-Q', :pe, :frame, 'acc')"""),
                      {"cost": cost, "pe": pe, "fy": int(pe[:4]), "fp": fp, "frame": f"CY{pe[:4]}Q2"})
    with db_engine.connect() as c:
        rows = O.xbrl_observations("ACME", c, {"gross_margin"})
    gm = {r["period_end"]: r for r in rows if r["driver_id"] == "gross_margin"}
    assert gm["2026-06-30"]["value"] == pytest.approx(0.75)
    assert "Revenues-CostOfRevenue" in gm["2026-06-30"]["quote"]


def test_release_table_levels_deterministically_create_segment_growth(db_engine):
    with db_engine.begin() as c:
        c.execute(text("""INSERT INTO company_facts
                          (symbol, concept, unit, value, period_end, fy, fp, form, filed, frame, accn)
                          VALUES ('GOOGL', 'Revenues', 'USD', 119796, '2026-06-30', 2026, 'Q2', '10-Q', '2026-07-23', 'CY2026Q2', 'acc')"""))
        c.execute(text("""INSERT INTO company_facts
                          (symbol, concept, unit, value, period_end, fy, fp, form, filed, frame, accn)
                          VALUES ('GOOGL', 'Revenues', 'USD', 96428, '2025-06-30', 2025, 'Q2', '10-Q', '2025-07-24', 'CY2025Q2', 'acc')"""))
    structure = {
        "segments": [{"id": "other_bets", "label": "Other Bets", "drivers": [{
            "id": "other_bets_growth",
            "label": "Other Bets revenue growth",
            "unit": "pct",
            "kind": "growth",
            "history_source": "company_segments",
            "segment": "other_bets",
        }]}],
        "margin_drivers": [],
    }
    doc = {
        "date": "2026-07-22",
        "ref": "goog-q2",
        "content": (
            "Alphabet Announces Second Quarter Results\n"
            "Revenues, Traffic Acquisition Costs (TAC), and Number of Employees\n"
            "Quarter Ended June 30 | 2025 | 2026\n"
            "Other Bets | 373 | | | 382 | | |\n"
            "Segment Operating Results\n"
            "Operating income (loss):\n"
            "Other Bets | (1,246) | | | (1,799) | | |\n"
            + "filler " * 120
        ),
    }
    prior_doc = {
        "date": "2025-07-23",
        "ref": "goog-q2-prior",
        "content": (
            "Alphabet Announces Second Quarter Results\n"
            "Revenues, Traffic Acquisition Costs (TAC), and Number of Employees\n"
            "Other Bets | 365 | | | 373 | | |\n"
            + "filler " * 120
        ),
    }

    def fake_level_call(system, user, schema, model):
        if "382" in user:
            return {"observations": [{
                "driver_id": "other_bets_growth__level",
                "value": "382",
                "period": "quarter",
                "comparison": "none",
                "quote": "Other Bets | 373 | | | 382 | | |",
            }]}
        return {"observations": [{
            "driver_id": "other_bets_growth__level",
            "value": "365",
            "period": "quarter",
            "comparison": "none",
            "quote": "Other Bets | 365 | | | 373 | | |",
        }]}

    with db_engine.connect() as c:
        rows, stats = O.extract_from_documents("GOOGL", c, structure, [doc, prior_doc], source="press_release",
                                               call=fake_level_call, model="m")

    assert stats.get("deterministic_admitted") == 2
    assert stats["rejected"]["already captured deterministically"] == 1
    row = next(r for r in rows if r["driver_id"] == "other_bets_growth")
    assert row["period_end"] == "2026-06-30"
    assert row["value"] == pytest.approx(382 / 373 - 1)
    assert row["quote"].startswith("derived:")


def test_release_segment_sales_and_income_create_segment_margin(db_engine):
    with db_engine.begin() as c:
        c.execute(text("""INSERT INTO company_facts
                          (symbol, concept, unit, value, period_end, fy, fp, form, filed, frame, accn)
                          VALUES ('AMZN', 'Revenues', 'USD', 200606, '2026-06-30', 2026, 'Q2', '10-Q', '2026-07-31', 'CY2026Q2', 'acc')"""))
    structure = {
        "segments": [],
        "margin_drivers": [{
            "id": "north_america_operating_margin",
            "label": "North America segment operating income margin",
            "unit": "ratio",
            "kind": "rate",
            "history_source": "press_release",
        }],
    }
    doc = {
        "date": "2026-07-30",
        "ref": "amzn-q2",
        "content": (
            "AMAZON.COM ANNOUNCES SECOND QUARTER RESULTS\n"
            "North America segment sales increased 16% year-over-year to $116.2 billion.\n"
            "North America segment operating income was $9.1 billion, compared with $7.5 billion in second quarter 2025.\n"
            + "filler " * 120
        ),
    }

    with db_engine.connect() as c:
        rows, stats = O.extract_from_documents("AMZN", c, structure, [doc], source="press_release",
                                               call=lambda *a, **k: {"observations": []}, model="m")

    assert stats.get("deterministic_admitted") == 1
    row = next(r for r in rows if r["driver_id"] == "north_america_operating_margin")
    assert row["period_end"] == "2026-06-30"
    assert row["value"] == pytest.approx(9.1 / 116.2)
    assert row["quote"].startswith("derived:")


def test_segment_observations_from_the_segment_layer(db_engine):
    _seed(db_engine)
    from app.engines.drivers.model import fallback_structure
    with db_engine.connect() as c:
        structure, _, _ = fallback_structure("ACME", c)
        rows = O.segment_observations("ACME", c, structure)
    by = {}
    for r in rows:
        by.setdefault(r["driver_id"], []).append(r)
    assert set(by) == {"cloud_growth", "devices_growth"} and len(by["cloud_growth"]) == 3
    assert all(r["source"] == "company_segments" and r["quote"].startswith("segment revenue") for r in rows)


def test_validate_extraction_admits_only_verbatim_quotes_with_the_number():
    drivers = {"iphone_units_growth": {"unit": "pct"}, "gross_margin": {"unit": "ratio"}, "subs": {"unit": "count"}}
    txt = ("Good afternoon. iPhone units grew 22% year over year on strong demand. "
           "Gross margin was 74.6 percent in the quarter. We ended with 1.2 million paid subscribers.")
    ok = lambda item: O.validate_extraction(item, txt, drivers)
    assert ok({"driver_id": "iphone_units_growth", "value": 0.22, "quote": "iPhone units grew 22% year over year on strong demand."})[0]
    assert ok({"driver_id": "gross_margin", "value": 0.746, "quote": "Gross margin was 74.6 percent in the quarter."})[0]
    assert ok({"driver_id": "subs", "value": 1200000, "quote": "We ended with 1.2 million paid subscribers."})[0]
    # fabricated sentence
    r = ok({"driver_id": "iphone_units_growth", "value": 0.22, "quote": "iPhone units grew 22% in China."})
    assert r == (False, "quote is not verbatim in the transcript")
    # real sentence, wrong number
    r = ok({"driver_id": "iphone_units_growth", "value": 0.32, "quote": "iPhone units grew 22% year over year on strong demand."})
    assert r[0] is False and "does not contain" in r[1]
    assert ok({"driver_id": "not_a_driver", "value": 0.1, "quote": "iPhone units grew 22% year over year on strong demand."})[0] is False
    assert ok({"driver_id": "gross_margin", "value": 0.746, "quote": ""})[0] is False


def test_validate_extraction_rejects_broad_parent_sentence_for_stated_driver():
    drivers = {
        "server_products_and_cloud_services_growth": {
            "unit": "pct",
            "kind": "growth",
            "label": "Server products and cloud services revenue growth",
            "stated_as": "server products and cloud services revenue growth",
        }
    }
    txt = (
        "Revenue increased $50.1 billion or 18% driven by growth in Microsoft Cloud. "
        "Server products and cloud services revenue increased $31.0 billion or 31% driven by Azure and other cloud services."
    )

    broad = O.validate_extraction({
        "driver_id": "server_products_and_cloud_services_growth",
        "value": 0.18,
        "period": "year",
        "quote": "Revenue increased $50.1 billion or 18% driven by growth in Microsoft Cloud.",
    }, txt, drivers)
    exact = O.validate_extraction({
        "driver_id": "server_products_and_cloud_services_growth",
        "value": 0.31,
        "period": "year",
        "quote": "Server products and cloud services revenue increased $31.0 billion or 31% driven by Azure and other cloud services.",
    }, txt, drivers)

    assert broad == (False, "the sentence does not state a growth quantity for this driver")
    assert exact == (True, "ok")


def test_validate_extraction_normalizes_decreased_growth_sign():
    drivers = {
        "more_personal_computing_growth": {
            "unit": "pct",
            "kind": "growth",
            "label": "More Personal Computing revenue growth",
        }
    }
    txt = "Revenue in More Personal Computing was $12.9 billion and decreased 4% from a year ago."
    item = {
        "driver_id": "more_personal_computing_growth",
        "value": 0.04,
        "period": "quarter",
        "quote": txt,
    }

    assert O.validate_extraction(item, txt, drivers) == (True, "ok")
    assert item["value"] == pytest.approx(-0.04)


def test_deterministic_release_parser_captures_yoy_platform_revenue_growth(db_engine):
    _facts(db_engine, "NVDA")
    structure = {
        "segments": [{"id": "edge_computing", "label": "Edge Computing", "weight": 1.0,
                      "drivers": [{"id": "edge_computing_revenue_growth", "label": "Edge Computing revenue growth",
                                   "stated_as": "edge computing revenue", "unit": "pct", "kind": "growth",
                                   "history_source": "press_release", "segment": "edge_computing"}],
                      "growth_expr": "edge_computing_revenue_growth"}],
        "margin_drivers": [],
    }
    doc = {"date": "2025-07-25", "ref": "release-q2",
           "content": "Highlights\n• Second-quarter Edge Computing revenue was $7.2 billion, up 13% from the previous quarter and up 27% from a year ago.\n" + ("filler " * 100)}
    with db_engine.connect() as c:
        rows, stats = O.extract_from_documents("NVDA", c, structure, [doc], source="press_release",
                                               call=lambda *a, **k: {"observations": []}, model="m")
    got = [r for r in rows if r["driver_id"] == "edge_computing_revenue_growth"]
    assert len(got) == 1
    assert got[0]["value"] == pytest.approx(0.27)
    assert stats["deterministic_admitted"] == 1


def test_document_structure_uses_active_repair_when_target_missing_from_authored(db_engine):
    old = {"segments": [{"id": "graphics", "drivers": [{"id": "graphics_growth", "unit": "pct"}]}], "margin_drivers": []}
    repaired = {"segments": [{"id": "edge_computing", "drivers": [{"id": "edge_computing_revenue_growth", "unit": "pct"}]}],
                "margin_drivers": []}
    with db_engine.connect() as c:
        store_structure(c, "NVDA", "us", old, status="draft", identity={"ok": True}, authored_by="claude-opus-5")
        store_structure(c, "NVDA", "us", repaired, status="active", identity={"ok": True},
                        authored_by="integrity_repair:current_reporting_taxonomy")
        chosen = O._document_structure(c, "NVDA", "us", repaired, {"edge_computing_revenue_growth"})
    assert O._driver_ids_in_structure(chosen) == {"edge_computing_revenue_growth"}


def test_deterministic_release_parser_captures_split_revenue_table_row(db_engine):
    _facts(db_engine, "UBER")
    structure = {
        "segments": [{"id": "delivery", "label": "Delivery", "weight": 1.0,
                      "drivers": [{"id": "delivery_growth", "label": "Delivery revenue growth",
                                   "unit": "pct", "kind": "growth", "history_source": "company_segments",
                                   "segment": "delivery"}],
                      "growth_expr": "delivery_growth"}],
        "margin_drivers": [],
    }
    doc = {"date": "2025-07-25", "ref": "release-q2",
           "content": ("Results by Offering and Segment\nGross Bookings\nDelivery | | 21,734 | | | 27,463 | | | 26 | % | | 25 | % |\n"
                       "Revenue\nRevenue:\nDelivery\n| | 4,102 | | | 5,245 | | | 28 | % | | 26 | % |\n" + ("filler " * 100))}
    with db_engine.connect() as c:
        rows, stats = O.extract_from_documents("UBER", c, structure, [doc], source="press_release",
                                               call=lambda *a, **k: {"observations": []}, model="m")
    got = [r for r in rows if r["driver_id"] == "delivery_growth"]
    assert len(got) == 1
    assert got[0]["value"] == pytest.approx(0.28)
    assert "5,245" in got[0]["quote"]


def test_deterministic_release_parser_skips_ambiguous_quarter_and_ytd_level_row(db_engine):
    _facts(db_engine, "AAPL")
    structure = {
        "segments": [{"id": "iphone", "label": "iPhone", "weight": 1.0,
                      "drivers": [{"id": "iphone_growth", "label": "iPhone revenue growth",
                                   "unit": "pct", "kind": "growth", "history_source": "company_segments",
                                   "segment": "iphone"}],
                      "growth_expr": "iphone_growth"}],
        "margin_drivers": [],
    }
    doc = {"date": "2026-07-25", "ref": "release-q3",
           "content": ("Revenue by Category\n"
                       "iPhone $ | 54,252 | | | $ | 44,582 | | | $ | 196,515 | | | $ | 160,561\n"
                       + ("filler " * 100))}
    with db_engine.connect() as c:
        rows, stats = O.extract_from_documents("AAPL", c, structure, [doc], source="press_release",
                                               call=lambda *a, **k: {"observations": []}, model="m")

    assert [r for r in rows if r["driver_id"] == "iphone_growth"] == []
    assert stats.get("deterministic_admitted", 0) == 0


def test_deterministic_release_parser_captures_net_sales_table_rows(db_engine):
    _facts(db_engine, "AMZN")
    structure = {
        "segments": [
            {"id": "online_stores", "label": "Online stores", "weight": 0.4,
             "drivers": [{"id": "online_stores_growth", "label": "Online Stores net sales growth",
                          "unit": "pct", "kind": "growth", "history_source": "company_segments",
                          "segment": "online_stores"}], "growth_expr": "online_stores_growth"},
            {"id": "third_party_seller_services", "label": "Third-party seller services", "weight": 0.4,
             "drivers": [{"id": "third_party_seller_services_growth", "label": "Third-Party Seller Services net sales growth",
                          "unit": "pct", "kind": "growth", "history_source": "company_segments",
                          "segment": "third_party_seller_services"}], "growth_expr": "third_party_seller_services_growth"},
            {"id": "subscription_services", "label": "Subscription services", "weight": 0.2,
             "drivers": [{"id": "subscription_services_growth", "label": "Subscription Services net sales growth",
                          "unit": "pct", "kind": "growth", "history_source": "company_segments",
                          "segment": "subscription_services"}], "growth_expr": "subscription_services_growth"},
        ],
        "margin_drivers": [],
    }
    doc = {
        "date": "2025-07-25",
        "ref": "release-q2",
        "content": (
            "Supplemental Financial Information\n"
            "Net Sales\n"
            "Online stores (1) | $ | 57,407 | | $ | 61,485 | | 15 | %\n"
            "Online stores -- Y/Y growth, excluding F/X | 6 | % | 15 | % | N/A\n"
            "Third-party seller services (3) | $ | 36,512 | | $ | 46,780 | | 16 | %\n"
            "Subscription services (5) | $ | 11,715 | | $ | 13,730 | | 12 | %\n"
            + ("filler " * 100)
        ),
    }
    with db_engine.connect() as c:
        rows, stats = O.extract_from_documents("AMZN", c, structure, [doc], source="press_release",
                                               call=lambda *a, **k: {"observations": []}, model="m")

    by_driver = {r["driver_id"]: r for r in rows}
    assert by_driver["online_stores_growth"]["value"] == pytest.approx(0.15)
    assert by_driver["third_party_seller_services_growth"]["value"] == pytest.approx(0.16)
    assert by_driver["subscription_services_growth"]["value"] == pytest.approx(0.12)
    assert stats["deterministic_admitted"] == 3


def test_quarterly_table_row_rejects_ytd_percentage_when_multiple_rates_appear():
    drivers = {"semiconductor_solutions_growth": {"unit": "pct", "kind": "growth", "label": "Semiconductor solutions growth"}}
    quote = "Semiconductor solutions $ 15,009 $ 8,408 $ 6,601 79 % $ 27,524 $ 16,620 $ 10,904 66 %"
    txt = quote + " " + ("filler " * 100)
    accepted = O.validate_extraction({
        "driver_id": "semiconductor_solutions_growth",
        "value": 0.79,
        "period": "quarter",
        "comparison": "year_over_year",
        "quote": quote,
    }, txt, drivers)
    rejected = O.validate_extraction({
        "driver_id": "semiconductor_solutions_growth",
        "value": 0.66,
        "period": "quarter",
        "comparison": "year_over_year",
        "quote": quote,
    }, txt, drivers)
    assert accepted == (True, "ok")
    assert rejected == (False, "the quoted row contains multiple periods; not the stated period's rate")


def _structure():
    return {"archetype": "volume_price",
            "segments": [{"id": "iphone", "label": "iPhone", "weight": 1.0, "source": "company_segments",
                          "drivers": [{"id": "iphone_units_growth", "label": "iPhone units growth", "unit": "pct", "kind": "volume", "history_source": "transcript"},
                                      {"id": "iphone_asp_growth", "label": "iPhone ASP growth", "unit": "pct", "kind": "price", "history_source": "transcript"}],
                          "growth_expr": "(1 + iphone_units_growth) * (1 + iphone_asp_growth) - 1"}],
            "margin_drivers": [{"id": "gross_margin", "label": "GM", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
            "margin_expr": "gross_margin", "constants": {}}


def test_transcript_observations_map_to_the_period_before_the_call_and_reject_the_rest(db_engine):
    _facts(db_engine)
    with db_engine.begin() as c:
        for ql, d in (("2025Q3", "2025-10-30"), ("2025Q2", "2025-07-31")):
            c.execute(text("INSERT INTO earnings_transcript_signals (symbol, quarter_label, call_date) VALUES ('ACME', :q, :d)"), {"q": ql, "d": d})
    txt = "Thanks. iPhone units grew 22% year over year. ASP was up 3% on mix. We expect units to grow 30% next quarter. " * 20
    def fetch(sym, year, q):
        return {"transcript": txt, "date": {3: "2025-10-30", 2: "2025-07-31"}[q], "year": year, "quarter": q}
    calls = []
    def call(system, user, schema, model):
        calls.append(model)
        return {"observations": [
            {"driver_id": "iphone_units_growth", "value": 0.22, "period": "quarter", "quote": "iPhone units grew 22% year over year."},
            {"driver_id": "iphone_asp_growth", "value": 0.03, "period": "quarter", "quote": "ASP was up 3% on mix."},
            {"driver_id": "iphone_units_growth", "value": 0.30, "period": "guidance", "quote": "We expect units to grow 30% next quarter."},
            {"driver_id": "iphone_asp_growth", "value": 0.05, "period": "quarter", "quote": "ASP rose 5% on a richer mix."},
        ]}
    with db_engine.connect() as c:
        rows, stats = O.transcript_observations("ACME", c, _structure(), fetch=fetch, call=call, model="test-model")
    assert stats["calls"] == 2 and stats["reported"] == 8 and stats["admitted"] == 4
    assert stats["rejected"] == {"guidance, not a reported figure": 2, "quote is not verbatim in the transcript": 2}
    by = {(r["driver_id"], r["period_end"]): r for r in rows}
    assert ("iphone_units_growth", "2025-09-30") in by and ("iphone_units_growth", "2025-06-30") in by
    r = by[("iphone_units_growth", "2025-09-30")]
    assert r["source"] == "transcript" and r["source_ref"] == "transcript:2025Q3" and r["extraction_model"] == "test-model"
    assert r["quote"] == "iPhone units grew 22% year over year." and r["dated_at"] == "2025-10-30"


def test_refresh_persists_upserts_and_coverage_reads_the_gate(db_engine, monkeypatch):
    _facts(db_engine)
    with db_engine.connect() as c:
        store_structure(c, "ACME", "us", _structure(), status="draft", identity={"ok": True}, authored_by="test")
        monkeypatch.setattr(O, "transcript_observations", lambda *a, **k: ([], {"calls": 0}))
        r1 = O.refresh_driver_kpis("ACME", "us", conn=c)
        r2 = O.refresh_driver_kpis("ACME", "us", conn=c)                       # idempotent upsert
        n = c.execute(text("SELECT count(*) FROM driver_kpi_observations WHERE symbol='ACME'")).scalar()
    assert r1["ok"] and r1["xbrl"] == 10 and r2["xbrl"] == 10 and n == 10
    cov = r1["coverage"]["drivers"]
    assert cov["gross_margin"]["quarterly"] >= 4 and cov["gross_margin"]["meets_gate"] is True
    assert cov["iphone_units_growth"]["n"] == 0 and cov["iphone_units_growth"]["meets_gate"] is False
    assert r1["coverage"]["n_meeting"] == 1 and r1["coverage"]["n_drivers"] == 3


def test_targeted_refresh_reads_only_missing_driver_periods_and_prior_year_levels(db_engine, monkeypatch):
    from app.engines.drivers import press_releases as P

    structure = {
        "archetype": "retail",
        "segments": [
            {"id": "online_stores", "label": "Online Stores", "weight": 1.0, "source": "company_segments",
             "drivers": [{"id": "online_stores_growth", "label": "Online Stores revenue growth", "unit": "pct",
                          "kind": "growth", "history_source": "company_segments", "segment": "online_stores"}],
             "growth_expr": "online_stores_growth"},
            {"id": "ads", "label": "Ads", "weight": 0.0, "source": "company_segments",
             "drivers": [{"id": "ads_growth", "label": "Ads growth", "unit": "pct", "kind": "growth",
                          "history_source": "company_segments", "segment": "ads"}],
             "growth_expr": "ads_growth"},
        ],
        "margin_drivers": [],
        "constants": {},
    }
    with db_engine.connect() as c:
        store_structure(c, "SHOP", "us", structure, status="active", identity={"ok": True}, authored_by="test")
    with db_engine.begin() as c:
        for pe, fp in (("2025-03-31", "Q1"), ("2025-06-30", "Q2"), ("2025-12-31", "FY"),
                       ("2026-03-31", "Q1"), ("2026-06-30", "Q2")):
            c.execute(text("""INSERT INTO company_facts
                              (symbol, concept, unit, value, period_end, fy, fp, form, filed)
                              VALUES ('SHOP', 'Revenues', 'USD', 1, :pe, :fy, :fp, '10-Q', :pe)"""),
                      {"pe": pe, "fy": int(pe[:4]), "fp": fp})
        c.execute(text("""INSERT INTO driver_kpi_observations
                          (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                          VALUES ('SHOP', 'us', 'online_stores_growth', '2025-12-31', 'annual', 0.05, 'pct',
                                  'company_segments', 'company_segments:2025', 'stale annual print')"""))
        c.execute(text("""INSERT INTO driver_kpi_observations
                          (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                          VALUES ('SHOP', 'us', 'online_stores_growth', '2024-06-30', 'quarterly', 0.15, 'pct',
                                  'press_release', 'old-press', 'older press-release history')"""))
        docs = [
            ("old", "2024-04-25", "Online Stores revenue was $40.0 billion in the quarter."),
            ("q125", "2025-04-25", "Online Stores revenue was $50.0 billion in the quarter."),
            ("q225", "2025-07-25", "Online Stores revenue was $60.0 billion in the quarter."),
            ("q126", "2026-04-25", "Online Stores revenue was $55.0 billion in the quarter."),
            ("q226", "2026-07-25", "Online Stores revenue was $72.0 billion in the quarter."),
        ]
        for ref, published, sentence in docs:
            c.execute(text("""INSERT INTO driver_source_docs
                              (symbol, region, source, source_ref, published_at, title, content)
                              VALUES ('SHOP', 'us', 'edgar_8k_ex99', :ref, :published, :ref, :content)"""),
                      {"ref": ref, "published": published, "content": sentence + " " + ("filler " * 120)})
    monkeypatch.setattr(P, "refresh_press_releases", lambda *a, **k: {"ok": True, "fetched": 0, "cached": 0})

    seen: list[str] = []
    def fake_call(system, user, schema, model):  # noqa: ANN001
        import re
        m = re.search(r"Online Stores revenue was \$(\d+\.?\d*) billion in the quarter\.", user)
        assert m, user[:200]
        quote = f"Online Stores revenue was ${m.group(1)} billion in the quarter."
        seen.append(quote)
        return {"observations": [{
            "driver_id": "online_stores_growth__level",
            "value": f"{m.group(1)} billion",
            "period": "quarter",
            "comparison": "none",
            "quote": quote,
        }]}

    with db_engine.connect() as c:
        out = O.targeted_refresh_driver_kpis("SHOP", "us", conn=c, driver_ids=["online_stores_growth"],
                                             call=fake_call, model="m", filings=False, transcripts=False)
        rows = c.execute(text("""SELECT period_end, ROUND(value, 4), source_ref
                                 FROM driver_kpi_observations
                                 WHERE symbol = 'SHOP' AND driver_id = 'online_stores_growth'
                                   AND source = 'press_release'
                                 ORDER BY period_end""")).fetchall()

    assert out["strategy"] == "targeted"
    assert out["press_release_stats"]["calls"] == 4
    assert "Online Stores revenue was $40.0 billion in the quarter." not in seen
    assert [(r[0], r[1]) for r in rows] == [("2024-06-30", 0.15), ("2026-03-31", 0.1), ("2026-06-30", 0.2)]
    assert out["remaining_stale"] == []


def test_one_bad_row_does_not_lose_the_batch(db_engine):
    with db_engine.connect() as c:
        rows = [O._obs("ACME", "gross_margin", "2025-03-31", 0.6, "ratio", "xbrl", "ref", "q", None, "quarterly"),
                O._obs("ACME", "gross_margin", "2025-06-30", 0.6, "ratio", "xbrl", "ref", "q", None, "quarterly"),   # made bad below
                O._obs("ACME", "gross_margin", "2025-09-30", 0.6, "ratio", "xbrl", "ref", "q", None, "quarterly")]
        rows[1]["value"] = None
        n = O.persist(c, rows)
        kept = c.execute(text("SELECT count(*) FROM driver_kpi_observations WHERE symbol='ACME'")).scalar()
    assert n == 2 and kept == 2


def test_malformed_model_output_is_counted_not_raised(db_engine):
    _facts(db_engine)
    docs = [{"content": "x " * 300, "date": "2025-10-30", "ref": "r1", "label": "d"}]
    with db_engine.connect() as c:
        rows, stats = O.extract_from_documents("ACME", c, _structure(), docs, source="press_release",
                                               call=lambda *a, **k: "not a dict", model="m")
        assert rows == [] and stats["rejected"] == {"malformed model output": 1}
        rows, stats = O.extract_from_documents("ACME", c, _structure(), docs, source="press_release",
                                               call=lambda *a, **k: {"observations": ["a string", 3]}, model="m")
        assert rows == [] and stats["reported"] == 2 and stats["rejected"] == {"malformed item": 2}


def test_default_document_extractor_uses_fallback_capable_llm_router(db_engine, monkeypatch):
    _facts(db_engine)
    calls = []

    def fake_complete(use_case, system, user, schema_hint, *, model=None):  # noqa: ANN001
        calls.append({"use_case": use_case, "model": model, "user": user})
        return {"observations": []}

    monkeypatch.setattr("app.integrations.openai_llm.complete_json", fake_complete)
    docs = [{"content": "reported data " * 80, "date": "2025-10-30", "ref": "r1", "label": "earnings release"}]
    with db_engine.connect() as c:
        rows, stats = O.extract_from_documents("ACME", c, _structure(), docs, source="press_release")

    assert rows == []
    assert stats["calls"] == 1
    assert len(calls) == 1
    assert calls[0]["use_case"] == "driver_kpi_extraction"
    assert calls[0]["model"] == O.EXTRACT_MODEL
    assert "DRIVERS:" in calls[0]["user"]


def test_the_sentence_must_measure_the_drivers_kind():
    drivers = {"cloud_arpu_growth": {"unit": "pct", "kind": "price", "label": "Cloud revenue per customer growth"},
               "cloud_customer_growth": {"unit": "pct", "kind": "volume", "label": "Cloud customer growth"},
               "cloud_growth": {"unit": "pct", "kind": "growth", "label": "Google Cloud revenue growth"},
               "fam_dap_growth": {"unit": "pct", "kind": "volume", "label": "Family daily active people growth"}}
    txt = ("Google Cloud revenues increased 34% to $15.2 billion. DAP was 3.56 billion on average, an increase of 4% year-over-year. "
           "Average revenue per customer in Cloud rose 12% this quarter.")
    ok = lambda d, v, q: O.validate_extraction({"driver_id": d, "value": v, "quote": q}, txt, drivers)
    # a segment revenue sentence is not an ARPU or a customer-count figure
    r = ok("cloud_arpu_growth", 0.34, "Google Cloud revenues increased 34% to $15.2 billion.")
    assert r[0] is False and "price quantity" in r[1]
    r = ok("cloud_customer_growth", 0.34, "Google Cloud revenues increased 34% to $15.2 billion.")
    assert r[0] is False and "volume quantity" in r[1]
    # but it IS the segment's growth
    assert ok("cloud_growth", 0.34, "Google Cloud revenues increased 34% to $15.2 billion.")[0]
    assert ok("fam_dap_growth", 0.04, "DAP was 3.56 billion on average, an increase of 4% year-over-year.")[0]
    assert ok("cloud_arpu_growth", 0.12, "Average revenue per customer in Cloud rose 12% this quarter.")[0]


def test_numbers_as_text_and_table_quotes_are_admitted():
    drivers = {"units": {"unit": "pct", "kind": "volume", "label": "Units growth"}, "gm": {"unit": "ratio", "kind": "rate", "label": "Gross margin"},
               "rev": {"unit": "usd", "kind": "growth", "label": "Segment revenue"}}
    txt = "Units | grew | 22% | year over year. Gross margin | 46.9% | of revenue. Segment revenue was $15.2 billion in the quarter."
    ok = lambda d, v, q: O.validate_extraction({"driver_id": d, "value": v, "quote": q}, txt, drivers)
    r = ok("units", "22%", "Units grew 22% year over year.")          # text value, pipes dropped
    assert r[0] and r[1] == "ok"
    assert ok("gm", "46.9 percent", "Gross margin 46.9% of revenue")[0]
    assert ok("rev", "$15.2 billion", "Segment revenue was $15.2 billion in the quarter.")[0]
    assert O.coerce_number("22%", "pct") == pytest.approx(0.22) and O.coerce_number("22", "pct") == pytest.approx(0.22)
    assert O.coerce_number("$15.2 billion", "usd") == pytest.approx(15.2e9) and O.coerce_number("1,234", "count") == 1234
    assert O.coerce_number("twenty", "pct") is None and O.coerce_number(True, "pct") is None


def _marketplace():
    return {"archetype": "marketplace",
            "segments": [{"id": "mobility", "label": "Mobility", "weight": 1.0, "source": "company_segments",
                          "drivers": [{"id": "mobility_gross_bookings_growth", "label": "Mobility Gross Bookings growth", "unit": "pct", "kind": "volume",
                                       "history_source": "press_release", "stated_as": "mobility gross bookings"},
                                      {"id": "mobility_revenue_margin_change", "label": "Mobility revenue margin change", "unit": "pct", "kind": "price",
                                       "history_source": "press_release", "stated_as": "mobility revenue margin"}],
                          "growth_expr": "(1 + mobility_gross_bookings_growth) * (1 + mobility_revenue_margin_change) - 1"}],
            "margin_drivers": [{"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
            "margin_expr": "operating_margin", "constants": {}}


def test_a_take_rate_stated_as_a_level_becomes_a_year_on_year_change_and_gross_bookings_is_a_volume(db_engine):
    """Register 69 (UBER): the marketplace pair is observable from the releases."""
    _facts(db_engine)
    doc_a = ("Mobility Gross Bookings grew 18% year-over-year to $46.8 billion. " * 3 + "Mobility revenue margin was 31.2% in the quarter. " * 3
             + "Filler sentence about the quarter. " * 40)
    doc_b = ("Mobility Gross Bookings grew 21% year-over-year to $39.7 billion. " * 3 + "Mobility revenue margin was 30.6% in the quarter. " * 3
             + "Filler sentence about the quarter. " * 40)
    docs = [{"content": doc_a, "date": "2025-10-30", "ref": "rA", "label": "Q3 2025 release"},
            {"content": doc_b, "date": "2024-10-30", "ref": "rB", "label": "Q3 2024 release"}]
    def fake(system, user, schema, model):
        gb, rm = (0.18, 0.312) if "$46.8" in user else (0.21, 0.306)
        gbq = "Mobility Gross Bookings grew 18% year-over-year to $46.8 billion." if gb == 0.18 else "Mobility Gross Bookings grew 21% year-over-year to $39.7 billion."
        rmq = "Mobility revenue margin was 31.2% in the quarter." if rm == 0.312 else "Mobility revenue margin was 30.6% in the quarter."
        return {"observations": [{"driver_id": "mobility_gross_bookings_growth", "value": gb, "period": "quarter", "comparison": "year_over_year", "quote": gbq},
                                 {"driver_id": "mobility_revenue_margin_change", "value": rm, "period": "quarter", "comparison": "none", "quote": rmq}]}
    with db_engine.connect() as c:
        rows, stats = O.extract_from_documents("ACME", c, _marketplace(), docs, source="press_release", call=fake, model="m")
    by = {(r["driver_id"], r["period_end"]): r for r in rows}
    assert stats["rejected"] == {} and stats["levels"] == 2 and stats["derived_changes"] == 1
    assert by[("mobility_gross_bookings_growth", "2025-09-30")]["value"] == pytest.approx(0.18)       # the stated name proves the volume
    chg = by[("mobility_revenue_margin_change", "2025-09-30")]
    assert chg["value"] == pytest.approx(0.312 / 0.306 - 1) and "a year earlier: Mobility revenue margin was 30.6%" in chg["quote"]
    assert ("mobility_revenue_margin_change", "2024-09-30") not in by                                    # a level alone is not a change


def test_a_margin_driver_matches_the_margin_metric_not_the_revenue_line():
    from app.engines.drivers import stated_kpis as K
    kpis = {"mobility revenue": {"name": "Mobility revenue", "unit": "usd"},
            "mobility revenue margin": {"name": "Mobility revenue margin", "unit": "pct"},
            "mobility gross bookings": {"name": "Mobility Gross Bookings", "unit": "usd"}}
    assert K.matches_stated({"id": "mobility_revenue_margin_change", "label": "Mobility revenue margin change", "unit": "pct", "kind": "price"}, kpis) == "mobility revenue margin"
    assert K.matches_stated({"id": "mobility_gross_bookings_growth", "label": "Mobility Gross Bookings growth", "unit": "pct", "kind": "volume"}, kpis) == "mobility gross bookings"


def test_the_release_gives_a_quarterly_segment_print_and_the_identity_derives_the_take_rate(db_engine):
    """Register 71: segment carriers are in the copyist's vocabulary; the take rate follows by identity."""
    _facts(db_engine)
    st = _marketplace()
    st["segments"][0]["drivers"][1]["kind"] = "price"
    doc = ("Revenue: Mobility grew 1% year-over-year to $7,363 million. " * 3 + "Mobility Gross Bookings grew 22% year-over-year to $28,988 million. " * 3
           + "Filler sentence about the quarter. " * 40)
    docs = [{"content": doc, "date": "2025-10-30", "ref": "rA", "label": "Q3 2025 release"}]
    def fake(system, user, schema, model):
        assert "mobility_growth" in user                                                # the carrier is in the vocabulary
        return {"observations": [{"driver_id": "mobility_growth", "value": 0.01, "period": "quarter", "comparison": "year_over_year", "quote": "Revenue: Mobility grew 1% year-over-year to $7,363 million."},
                                 {"driver_id": "mobility_gross_bookings_growth", "value": 0.22, "period": "quarter", "comparison": "year_over_year", "quote": "Mobility Gross Bookings grew 22% year-over-year to $28,988 million."}]}
    with db_engine.connect() as c:
        rows, stats = O.extract_from_documents("ACME", c, st, docs, source="press_release", call=fake, model="m")
        assert stats["rejected"] == {} and {r["driver_id"] for r in rows} == {"mobility_growth", "mobility_gross_bookings_growth"}
        O.persist(c, rows)
        derived = O.derived_observations("ACME", c, st, "us")
    assert len(derived) == 1
    d = derived[0]
    assert d["driver_id"] == "mobility_revenue_margin_change" and d["source"] == "derived" and d["period_end"] == "2025-09-30"
    assert d["value"] == pytest.approx(1.01 / 1.22 - 1)
    assert "identity: Mobility revenue growth +1.0%" in d["quote"] and "+22.0%" in d["quote"]


def test_a_segment_stated_as_a_dollar_level_in_two_releases_gives_the_growth(db_engine):
    """Register 75: a release table states a segment's revenue as a level, not a growth; two
    levels a year apart give the growth, with both rows as provenance; mixed units are refused."""
    _facts(db_engine)
    st = _marketplace()
    this_doc = "Mobility | $ | 7,363 | $ | 6,467 | 14 %. " * 3 + "Filler sentence about the quarter. " * 40
    prior_doc = "Mobility | $ | 6,467 | $ | 5,633 | 15 %. " * 3 + "Filler sentence about the quarter. " * 40
    docs = [{"content": this_doc, "date": "2025-10-30", "ref": "rA", "label": "Q3 2025 release"},
            {"content": prior_doc, "date": "2024-10-31", "ref": "rB", "label": "Q3 2024 release"}]
    def fake(system, user, schema, model):
        assert "mobility_growth__level" in user and "dollar level" in user                # the twin is in the vocabulary
        v = "7,363" if "7,363" in user else "6,467"
        return {"observations": [{"driver_id": "mobility_growth__level", "value": v, "period": "quarter", "comparison": "none",
                                  "quote": f"Mobility | $ | {v} |"}]}
    with db_engine.connect() as c:
        rows, stats = O.extract_from_documents("ACME", c, st, docs, source="press_release", call=fake, model="m")
    assert stats["rejected"] == {} and stats["levels"] == 2 and stats.get("derived_changes") == 1
    assert [r["driver_id"] for r in rows] == ["mobility_growth"]                         # the growth lands on the carrier, not the twin
    r = rows[0]
    assert r["value"] == pytest.approx(7363 / 6467 - 1) and r["period_end"] == "2025-09-30" and r["unit"] == "pct"
    assert "7,363" in r["quote"] and "a year earlier" in r["quote"] and "6,467" in r["quote"]
    # a sentence that does not name the segment is not the segment's level
    drivers = {"mobility_growth__level": {"id": "mobility_growth__level", "label": "Mobility revenue, the dollar level", "unit": "usd", "kind": "level",
                                          "segment": "mobility", "_twin_of": "mobility_growth"}}
    ok, why = O.validate_extraction({"driver_id": "mobility_growth__level", "value": "7,363", "quote": "Total revenue | $ | 7,363 | up 14 %"},
                                    "Total revenue | $ | 7,363 | up 14 %. " * 3, drivers)
    assert not ok and "level quantity" in why
    # a level in millions against one in billions is not a growth
    docs2 = [{"content": this_doc, "date": "2025-10-30", "ref": "rA", "label": "Q3 2025 release"},
             {"content": "Mobility revenue was $6.5 billion. " * 3 + "Filler sentence about the quarter. " * 40, "date": "2024-10-31", "ref": "rB", "label": "Q3 2024 release"}]
    def fake2(system, user, schema, model):
        if "7,363" in user:
            return {"observations": [{"driver_id": "mobility_growth__level", "value": "7,363", "period": "quarter", "comparison": "none", "quote": "Mobility | $ | 7,363 |"}]}
        return {"observations": [{"driver_id": "mobility_growth__level", "value": "$6.5 billion", "period": "quarter", "comparison": "none", "quote": "Mobility revenue was $6.5 billion."}]}
    with db_engine.connect() as c:
        rows2, stats2 = O.extract_from_documents("ACME", c, st, docs2, source="press_release", call=fake2, model="m")
    assert rows2 == [] and stats2["rejected"] == {"the two levels are not in the same unit": 1}


def test_a_constant_currency_figure_is_not_the_reported_one():
    drivers = {"mobility_gross_bookings_growth": {"unit": "pct", "kind": "volume", "label": "Mobility Gross Bookings growth", "stated_as": "mobility gross bookings"}}
    q = "Mobility Gross Bookings of $21.0 billion (+17% YoY or +24% YoY constant currency)"
    txt = q + " " + "filler " * 200
    ok, why = O.validate_extraction({"driver_id": "mobility_gross_bookings_growth", "value": 0.24, "comparison": "year_over_year", "quote": q}, txt, drivers)
    assert not ok and "constant-currency" in why
    ok, why = O.validate_extraction({"driver_id": "mobility_gross_bookings_growth", "value": 0.17, "comparison": "year_over_year", "quote": q}, txt, drivers)
    assert ok, why


def test_the_shock_is_drawn_from_the_newest_twelve_quarterly_prints():
    from app.engines.drivers import sensitivity as S
    obs = [{"period_end": f"20{18 + i // 4}-{3 * (i % 4) + 3:02d}-28", "value": (-0.5 if i < 8 else 0.13 + 0.002 * (i % 3)), "cadence": "quarterly"} for i in range(24)]
    size, basis = S.shock_for({"unit": "ratio"}, obs)
    assert size < 0.01 and "newest 12 quarterly prints (of 24)" in basis                     # the loss years fall outside the window
    size_all, basis_all = S.shock_for({"unit": "ratio"}, obs[:8])
    assert size_all == S.DEFAULT_SHOCK["ratio"] and "archetype default" in basis_all          # eight identical prints: no spread, the default
