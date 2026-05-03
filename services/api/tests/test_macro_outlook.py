# services/api/tests/test_macro_outlook.py
"""Phase 1 (top-down) — macro_outlook engine tests.

Covers:
- FRED client missing-key short-circuit
- Idempotent rerun via composite-PK upsert
- Yield-curve recession-probability estimation (range + monotonicity)
- FOMC SEP text parser on a synthetic SEP-shaped block
- Optional FOMC SEP PDF fixture parse (skipped when fixture absent)
- Disabled-flag short-circuit
- Migration creates expected schema and indexes
"""
from __future__ import annotations

import importlib
import os
import pathlib
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.engines.macro_sources import (
    cbo_parser,
    fomc_sep_parser,
    fred_client,
    gdpnow_scraper,
    spf_parser,
)
from app.migrations.runner import run_migrations


@pytest.fixture
def eng(tmp_path):
    """Fresh SQLite with all migrations applied."""
    db = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db}")
    run_migrations(engine=engine)
    return engine


def _reload_macro_outlook(monkeypatch, *, enabled: bool, eng):
    """Reload macro_outlook with the given env state and pointed at `eng`."""
    monkeypatch.setenv("MACRO_OUTLOOK_ENABLED", "1" if enabled else "0")
    import app.engines.macro_outlook as mo
    importlib.reload(mo)
    monkeypatch.setattr(mo, "MACRO_OUTLOOK_ENABLED", enabled)
    # Repoint the persist path at the test engine.
    import app.db as db
    monkeypatch.setattr(db, "get_engine", lambda: eng)
    return mo


# ---------------------------------------------------------------------------
# FRED client
# ---------------------------------------------------------------------------

def test_fred_client_handles_missing_key(monkeypatch):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    out = fred_client.fetch_series("UNRATE")
    assert out["ok"] is False
    assert out["reason"] == "fred_api_key_missing"
    assert out["observations"] == []


def test_fred_client_filters_missing_sentinels(monkeypatch):
    """FRED uses '.' for missing observations — must be filtered, not crashed on."""
    class _StubResponse:
        status_code = 200
        text = ""

        def json(self):
            return {
                "observations": [
                    {"date": "2026-01-01", "value": "5.1"},
                    {"date": "2026-02-01", "value": "."},
                    {"date": "2026-03-01", "value": "5.3"},
                    {"date": "2026-04-01", "value": ""},
                    {"date": "2026-05-01", "value": "not-a-number"},
                ],
            }

    def _fake_get(*args, **kwargs):
        return _StubResponse()

    import requests
    monkeypatch.setattr(requests, "get", _fake_get)

    out = fred_client.fetch_series("UNRATE", api_key="dummy")
    assert out["ok"] is True
    dates = [o["date"] for o in out["observations"]]
    assert dates == ["2026-01-01", "2026-03-01"]


# ---------------------------------------------------------------------------
# refresh + persistence
# ---------------------------------------------------------------------------

def test_refresh_persists_rows_idempotent(monkeypatch, eng):
    """Mock FRED + run refresh twice; row count must stay constant."""
    mo = _reload_macro_outlook(monkeypatch, enabled=True, eng=eng)

    today_minus = lambda d: (date.today() - timedelta(days=d)).isoformat()
    fake_obs = [
        {"date": today_minus(370), "value": 100.0},
        {"date": today_minus(5), "value": 105.0},
    ]

    def _fake_fetch_series(series_id, *, start_date=None, api_key=None):
        return {
            "ok": True,
            "series_id": series_id,
            "observations": fake_obs,
        }

    monkeypatch.setattr(
        "app.engines.macro_sources.fred_client.fetch_series",
        _fake_fetch_series,
    )

    # GDPNow off — no internet.
    monkeypatch.setattr(
        "app.engines.macro_sources.gdpnow_scraper.fetch_gdpnow",
        lambda **_kw: {"ok": False, "reason": "stubbed_off"},
    )

    res1 = mo.refresh_macro_outlook(monthly=True, api_key="dummy")
    assert res1["ok"] is True
    assert res1["rows_written"] >= 1  # at least one indicator row
    pre_count = _row_count(eng)
    assert pre_count == res1["rows_written"]

    res2 = mo.refresh_macro_outlook(monthly=True, api_key="dummy")
    assert res2["ok"] is True
    post_count = _row_count(eng)
    # Idempotent: the second run must NOT add new rows for the same PK.
    assert post_count == pre_count


def _row_count(engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT COUNT(*) FROM macro_outlook")).scalar() or 0)


# ---------------------------------------------------------------------------
# Derived signals
# ---------------------------------------------------------------------------

def test_yield_curve_recession_prob_estimation():
    """Verify range [0, 1] and that the probability decreases as the curve steepens."""
    from app.engines.macro_outlook import compute_yield_curve_recession_prob

    def _series(spreads_to_3m: list[tuple[str, float, float]]):
        t10 = [{"date": d, "value": v10} for d, v10, _ in spreads_to_3m]
        t3 = [{"date": d, "value": v3} for d, _, v3 in spreads_to_3m]
        return t10, t3

    # Inverted: 10Y < 3M  → very high recession probability.
    t10, t3 = _series([("2026-04-01", 4.0, 5.5)])
    inv = compute_yield_curve_recession_prob(t10, t3)
    assert inv["ok"] is True
    assert 0.0 <= inv["probability"] <= 1.0

    # Flat: spread = 0
    t10, t3 = _series([("2026-04-01", 5.0, 5.0)])
    flat = compute_yield_curve_recession_prob(t10, t3)
    assert 0.0 <= flat["probability"] <= 1.0

    # Steep: 10Y >> 3M → very low recession probability.
    t10, t3 = _series([("2026-04-01", 6.0, 1.0)])
    steep = compute_yield_curve_recession_prob(t10, t3)
    assert 0.0 <= steep["probability"] <= 1.0

    # Monotonicity: steeper curve → lower probability.
    assert steep["probability"] < flat["probability"] < inv["probability"]


def test_yield_curve_handles_empty_or_unaligned_series():
    from app.engines.macro_outlook import compute_yield_curve_recession_prob

    assert compute_yield_curve_recession_prob([], []) == {"ok": False, "reason": "empty_series"}

    t10 = [{"date": "2026-01-01", "value": 4.0}]
    t3 = [{"date": "2026-02-01", "value": 5.0}]
    out = compute_yield_curve_recession_prob(t10, t3)
    assert out["ok"] is False


def test_financial_stress_index_returns_latest_observation():
    from app.engines.macro_outlook import compute_financial_stress_index

    # STLFSI4 is normalized around 0; positive = above-average stress.
    obs = [
        {"date": "2026-03-07", "value": -0.42},
        {"date": "2026-03-14", "value": -0.31},
    ]
    out = compute_financial_stress_index(obs)
    assert out["ok"] is True
    assert out["as_of_date"] == "2026-03-14"
    assert out["value"] == pytest.approx(-0.31)

    assert compute_financial_stress_index([]) == {"ok": False, "reason": "empty_series"}


# ---------------------------------------------------------------------------
# FOMC SEP parser
# ---------------------------------------------------------------------------

_SYNTHETIC_SEP_TEXT = """\
Table 1. Economic projections of Federal Reserve Board members and
Federal Reserve Bank presidents

Change in real GDP
                       2026     2027     2028     Longer run
Median                 2.1      2.0      1.9      1.8
Central tendency       1.9-2.3  1.8-2.2  1.7-2.1  1.7-2.0
Range                  1.5-2.6  1.4-2.5  1.3-2.4  1.5-2.2

Unemployment rate
                       2026     2027     2028     Longer run
Median                 4.1      4.0      4.0      4.2
Central tendency       4.0-4.2  3.9-4.2  3.9-4.2  4.0-4.4
Range                  3.8-4.4  3.8-4.4  3.7-4.4  3.8-4.5

PCE inflation
                       2026     2027     2028     Longer run
Median                 2.4      2.2      2.1      2.0
Central tendency       2.3-2.5  2.1-2.3  2.0-2.2  2.0-2.0
Range                  2.1-2.7  2.0-2.5  1.9-2.4  2.0-2.0

Federal funds rate
                       2026     2027     2028     Longer run
Median                 3.9      3.4      3.1      2.9
Central tendency       3.6-4.1  3.1-3.6  2.9-3.4  2.5-3.2
Range                  3.4-4.4  2.9-4.1  2.4-3.6  2.4-3.6
"""


def test_fomc_sep_text_parser_central_tendency():
    """The text parser should produce one row per indicator × horizon
    with the median + central-tendency low/high pulled correctly."""
    parsed = fomc_sep_parser._parse_sep_text(_SYNTHETIC_SEP_TEXT)
    assert parsed["ok"] is True

    rows = parsed["rows"]
    assert rows, "expected at least one parsed row"

    # Index by (indicator, horizon) for assertions.
    by_key = {(r["indicator"], r["horizon"]): r for r in rows}

    gdp_y1 = by_key.get(("real_gdp_yoy", "fy1"))
    assert gdp_y1 is not None, f"missing GDP fy1; keys: {sorted(by_key)}"
    assert gdp_y1["median"] == pytest.approx(2.1)
    assert gdp_y1["central_tendency_low"] == pytest.approx(1.9)
    assert gdp_y1["central_tendency_high"] == pytest.approx(2.3)

    unemp_y1 = by_key.get(("unemployment", "fy1"))
    assert unemp_y1 is not None
    assert unemp_y1["median"] == pytest.approx(4.1)

    pce_lr = by_key.get(("pce_yoy", "longer_run"))
    assert pce_lr is not None
    assert pce_lr["median"] == pytest.approx(2.0)


def test_fomc_sep_discover_latest_url_picks_newest_link():
    """Calendar-page discovery picks the newest fomcprojtabl<YYYYMMDD>.pdf
    href and assembles the full URL. Regression for the hardcoded-URL 404
    issue (SEP day-of-month varies and a guessed date frequently 404s)."""
    fake_calendar = """
    <html><body>
      <a href="/monetarypolicy/files/fomcprojtabl20240612.pdf">June 2024</a>
      <a href="/monetarypolicy/files/fomcprojtabl20250319.pdf">Mar 2025</a>
      <a href="/monetarypolicy/files/fomcprojtabl20250917.pdf">Sep 2025</a>
      <a href="/monetarypolicy/files/fomcprojtabl20251210.pdf">Dec 2025</a>
      <a href="/somewhere/else/fomcminutes20260101.pdf">unrelated</a>
    </body></html>
    """
    out = fomc_sep_parser.discover_latest_sep_url(calendar_html=fake_calendar)
    assert out["ok"] is True
    assert out["date_str"] == "20251210"
    assert out["url"].endswith("fomcprojtabl20251210.pdf")


def test_fomc_sep_discover_no_links_returns_clear_reason():
    out = fomc_sep_parser.discover_latest_sep_url(calendar_html="<html>nothing here</html>")
    assert out["ok"] is False
    assert out["reason"] == "no_sep_links_found"


def test_fomc_sep_pdf_fixture_when_present():
    """If a real SEP PDF is dropped at tests/fixtures/fomcprojtabl_2026.pdf,
    parse it and verify we get rows for at least one canonical indicator."""
    here = pathlib.Path(__file__).parent
    fixture = here / "fixtures" / "fomcprojtabl_2026.pdf"
    if not fixture.exists():
        pytest.skip(f"SEP PDF fixture missing at {fixture}")

    parsed = fomc_sep_parser.parse_sep_pdf(fixture.read_bytes())
    assert parsed["ok"] is True
    assert parsed["rows"], "expected at least one row from real SEP fixture"
    indicators = {r["indicator"] for r in parsed["rows"]}
    assert indicators & {
        "real_gdp_yoy",
        "unemployment",
        "pce_yoy",
        "fed_funds",
    }, f"no canonical indicators recognized: {indicators}"


# ---------------------------------------------------------------------------
# Disabled-flag short-circuit
# ---------------------------------------------------------------------------

def test_disabled_flag_short_circuits(monkeypatch, eng):
    mo = _reload_macro_outlook(monkeypatch, enabled=False, eng=eng)
    res = mo.refresh_macro_outlook(monthly=True)
    assert res["ok"] is True
    assert res["skipped"] is True
    assert res["reason"] == "feature_disabled"
    assert res["rows_written"] == 0
    # Confirm no rows landed.
    assert _row_count(eng) == 0


def test_refresh_macro_outlook_notes_spf_unavailable_cbo_deferred(monkeypatch, eng):
    """When the SPF auto-fetch returns 0 rows (e.g. Phila Fed temporarily
    unreachable) and CBO has no curated rows, the response surfaces
    `notes` entries explaining each rather than silently emitting 0
    rows. CBO's note must reference the standing deferral; SPF's note
    explains the transient zero-row case."""
    mo = _reload_macro_outlook(monkeypatch, enabled=True, eng=eng)

    # Stub the SPF auto-fetch path to return 0 rows so the test is
    # offline-safe and deterministic.
    monkeypatch.setattr(
        "app.engines.macro_sources.spf_parser.fetch_spf_latest_medians",
        lambda **_kw: {"ok": True, "rows": [], "growth_url": "stub", "level_url": "stub", "as_of_date": None},
    )

    res = mo.refresh_macro_outlook(quarterly_sep=True, sep_url_override="http://invalid.local/none.pdf")
    assert res["ok"] is True
    notes = res.get("notes") or {}
    assert "spf" in notes
    assert "0 rows" in notes["spf"]
    assert "cbo" in notes and "deferred" in notes["cbo"]


# ---------------------------------------------------------------------------
# GDPNow RSS path (Part 1)
# ---------------------------------------------------------------------------

_GDPNOW_RSS_FIXTURE = """\
<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>subscribeGDPNow</title>
    <item>
      <title></title>
      <link>https://www.atlantafed.org/research-and-data/data/gdpnow</link>
      <pubDate>Thu, 30 Apr 2026 10:26:00 EST</pubDate>
      <description>The initial GDPNow model estimate for real GDP growth (seasonally adjusted annual rate) in the second quarter of 2026 is 3.7 percent on April 30. The first estimate of first-quarter real GDP growth released by the US Bureau of Economic Analysis was 2.0 percent, 0.8 percentage points above the final GDPNow nowcast.</description>
    </item>
    <item>
      <title></title>
      <link>https://www.atlantafed.org/research-and-data/data/gdpnow</link>
      <pubDate>Wed, 29 Apr 2026 10:53:00 EST</pubDate>
      <description>The GDPNow model estimate for real GDP growth (seasonally adjusted annual rate) in the first quarter of 2026 is 1.2 percent on April 29, unchanged from April 21.</description>
    </item>
  </channel>
</rss>
"""


def test_gdpnow_rss_parser_extracts_current_and_prior_quarter():
    """Headline regex must pull the percent and the ordinal-quarter label
    from the most recent item, and surface the prior quarter's reading
    from the next item as `next_quarter_value`."""
    out = gdpnow_scraper.parse_gdpnow_rss(_GDPNOW_RSS_FIXTURE, url="stub")
    assert out["ok"] is True
    assert out["source"] == "rss"
    assert out["current_quarter_value"] == pytest.approx(3.7)
    assert out["current_quarter_label"] == "2026 Q2"
    assert out["next_quarter_value"] == pytest.approx(1.2)
    assert out["next_quarter_label"] == "2026 Q1"
    assert out["as_of_date"] == "2026-04-30"


def test_gdpnow_rss_handles_empty_feed():
    out = gdpnow_scraper.parse_gdpnow_rss("", url="stub")
    assert out["ok"] is False
    assert out["reason"] == "empty_content"

    no_items = "<rss><channel><title>x</title></channel></rss>"
    out2 = gdpnow_scraper.parse_gdpnow_rss(no_items, url="stub")
    assert out2["ok"] is False
    assert out2["reason"] == "no_items"


def test_gdpnow_falls_back_to_pdf_when_rss_fails(monkeypatch):
    """When the RSS path returns ok=False, fetch_gdpnow must attempt the
    PDF path. We stub both fetchers to confirm the fall-through."""
    monkeypatch.setattr(
        gdpnow_scraper, "fetch_gdpnow_rss",
        lambda **_kw: {"ok": False, "url": "stub", "source": "rss", "reason": "stubbed"},
    )

    pdf_called = {"count": 0}

    def _fake_pdf_fetch(**_kw):
        pdf_called["count"] += 1
        return {
            "ok": True, "as_of_date": "2026-04-30",
            "current_quarter_value": 2.5, "current_quarter_label": "2026 Q2",
            "next_quarter_value": None, "next_quarter_label": None,
            "url": "stub-pdf", "source": "pdf",
        }

    monkeypatch.setattr(gdpnow_scraper, "_fetch_gdpnow_pdf", _fake_pdf_fetch)

    out = gdpnow_scraper.fetch_gdpnow()
    assert pdf_called["count"] == 1
    assert out["source"] == "pdf"
    assert out["current_quarter_value"] == pytest.approx(2.5)


# ---------------------------------------------------------------------------
# FOMC SEP single-line layout (Part 2 — real PDF format)
# ---------------------------------------------------------------------------

_REAL_SEP_TEXT = """\
For release at 2:00 p.m., EDT, March 18, 2026
Table 1. Economic projections of Federal Reserve Board members
Median1 CentralTendency2 Range3
Variable
2026 2027 2028 Longer 2026 2027 2028 Longer 2026 2027 2028 Longer
run run run
ChangeinrealGDP 2.4 2.3 2.1 2.0 2.2-2.5 2.0-2.4 2.0-2.3 1.8-2.0 2.1-2.7 2.0-2.7 1.8-2.7 1.7-2.5
Decemberprojection 2.3 2.0 1.9 1.8 2.1-2.5 1.9-2.3 1.8-2.1 1.8-2.0 2.0-2.6 1.8-2.6 1.7-2.6 1.7-2.5
Unemploymentrate 4.4 4.3 4.2 4.2 4.3-4.5 4.2-4.4 4.0-4.4 4.0-4.3 4.3-4.6 4.0-4.5 4.0-4.5 3.8-4.5
PCEinflation 2.7 2.2 2.0 2.0 2.6-3.1 2.0-2.3 2.0 2.0 2.3-3.3 1.8-2.4 1.9-2.2 2.0
CorePCEinflation4 2.7 2.2 2.0 2.5-2.8 2.0-2.4 2.0 2.2-3.0 2.0-2.5 2.0-2.2
Federalfundsrate 3.4 3.1 3.1 3.1 3.1-3.6 2.9-3.6 2.9-3.6 2.9-3.5 2.6-3.6 2.4-3.9 2.6-3.9 2.6-3.9
"""


def test_fomc_sep_single_line_layout_parses_real_pdf_shape():
    """Real Fed SEP PDFs emit one row per indicator with all medians and
    central-tendency ranges concatenated. The single-line parser must
    extract correct medians + CT bands for each canonical indicator
    across fy1/fy2/fy3/longer_run."""
    parsed = fomc_sep_parser._parse_sep_text(_REAL_SEP_TEXT)
    assert parsed["ok"] is True
    rows = parsed["rows"]
    by_key = {(r["indicator"], r["horizon"]): r for r in rows}

    gdp_y1 = by_key.get(("real_gdp_yoy", "fy1"))
    assert gdp_y1 is not None
    assert gdp_y1["median"] == pytest.approx(2.4)
    assert gdp_y1["central_tendency_low"] == pytest.approx(2.2)
    assert gdp_y1["central_tendency_high"] == pytest.approx(2.5)

    unemp_lr = by_key.get(("unemployment", "longer_run"))
    assert unemp_lr is not None
    assert unemp_lr["median"] == pytest.approx(4.2)

    # PCE longer_run CT collapses to a single value (2.0) — must surface
    # as both low and high without shifting the index of the range row.
    pce_lr = by_key.get(("pce_yoy", "longer_run"))
    assert pce_lr is not None
    assert pce_lr["median"] == pytest.approx(2.0)
    assert pce_lr["central_tendency_low"] == pytest.approx(2.0)
    assert pce_lr["central_tendency_high"] == pytest.approx(2.0)

    fed_y1 = by_key.get(("fed_funds", "fy1"))
    assert fed_y1 is not None
    assert fed_y1["median"] == pytest.approx(3.4)


def test_fomc_sep_calendar_fixture_picks_latest():
    """Discovery must extract the newest fomcprojtabl<YYYYMMDD>.pdf href
    from a calendar-page snapshot mirroring the live Fed page."""
    fixture = """
    <!DOCTYPE html><html><body>
    <table><tr>
      <td>Sep 16-17, 2025</td>
      <td><a href="/monetarypolicy/files/fomcprojtabl20250917.pdf">SEP</a></td>
    </tr><tr>
      <td>Dec 9-10, 2025</td>
      <td><a href="/monetarypolicy/files/fomcprojtabl20251210.pdf">SEP</a></td>
    </tr><tr>
      <td>Mar 17-18, 2026</td>
      <td><a href="/monetarypolicy/files/fomcprojtabl20260318.pdf">SEP</a></td>
    </tr></table>
    </body></html>
    """
    out = fomc_sep_parser.discover_latest_sep_url(calendar_html=fixture)
    assert out["ok"] is True
    assert out["date_str"] == "20260318"
    assert out["url"].endswith("fomcprojtabl20260318.pdf")


# ---------------------------------------------------------------------------
# SPF auto-fetch (Part 3)
# ---------------------------------------------------------------------------

def test_spf_index_discovery_extracts_canonical_xlsx_urls():
    """A snapshot of the Phila Fed median-forecasts page must yield
    absolute URLs for both medianGrowth.xlsx and medianLevel.xlsx."""
    fixture = """
    <html><body>
      <a href="/-/media/FRBP/Assets/Surveys-And-Data/survey-of-professional-forecasters/historical-data/medianGrowth.xlsx?sc_lang=en&amp;hash=ABC">growth</a>
      <a href="/-/media/FRBP/Assets/Surveys-And-Data/survey-of-professional-forecasters/historical-data/medianLevel.xlsx?sc_lang=en&amp;hash=DEF">level</a>
    </body></html>
    """
    out = spf_parser.discover_spf_xlsx_urls(index_html=fixture)
    assert out["ok"] is True
    assert out["source"] == "discovered"
    assert out["growth_url"].startswith("https://www.philadelphiafed.org/")
    assert "medianGrowth.xlsx" in out["growth_url"]
    assert "&" in out["growth_url"]  # html-unescaped
    assert out["level_url"].endswith("DEF") or "medianLevel.xlsx" in out["level_url"]


def test_spf_index_discovery_falls_back_when_links_missing():
    out = spf_parser.discover_spf_xlsx_urls(index_html="<html>nothing here</html>")
    assert out["ok"] is True
    assert out["source"] == "fallback"
    assert "medianGrowth.xlsx" in out["growth_url"]
    assert "medianLevel.xlsx" in out["level_url"]


def test_spf_extracts_medians_from_synthetic_workbooks(monkeypatch, tmp_path):
    """Build mini RGDP/CPI/UNEMP sheets in-memory and assert the orchestrator
    helper returns the three indicators mapped to the right horizons."""
    from openpyxl import Workbook

    growth = Workbook()
    rgdp = growth.active
    rgdp.title = "RGDP"
    rgdp.append(["YEAR", "QUARTER", "drgdp2", "drgdp3", "drgdp4", "drgdp5", "drgdp6"])
    rgdp.append([2025, 4, 1.5, 1.7, 1.9, 2.1, 2.2])
    rgdp.append([2026, 1, 1.6, 1.8, 2.0, 2.2, 2.3])
    growth_path = tmp_path / "growth.xlsx"
    growth.save(growth_path)

    level = Workbook()
    # First sheet must exist before adding more.
    cpi = level.active
    cpi.title = "CPI"
    cpi.append(["YEAR", "QUARTER", "CPI1", "CPI2", "CPI3", "CPI4", "CPI5", "CPI6", "CPIA", "CPIB"])
    cpi.append([2026, 1, 2.4, 2.6, 2.7, 2.5, 2.5, 2.4, 2.6, 2.4])
    unemp = level.create_sheet("UNEMP")
    unemp.append(["YEAR", "QUARTER", "UNEMP1", "UNEMP2", "UNEMP3", "UNEMP4", "UNEMP5", "UNEMP6", "UNEMPA", "UNEMPB"])
    unemp.append([2026, 1, 4.5, 4.4, 4.5, 4.5, 4.5, 4.4, 4.5, 4.4])
    level_path = tmp_path / "level.xlsx"
    level.save(level_path)

    def _fake_fetch(url):
        from openpyxl import load_workbook
        if url.endswith("growth.xlsx"):
            return {"ok": True, "url": url, "workbook": load_workbook(growth_path, read_only=True, data_only=True)}
        if url.endswith("level.xlsx"):
            return {"ok": True, "url": url, "workbook": load_workbook(level_path, read_only=True, data_only=True)}
        return {"ok": False, "url": url, "reason": "unknown"}

    monkeypatch.setattr(spf_parser, "_fetch_workbook", _fake_fetch)
    monkeypatch.setattr(
        spf_parser, "discover_spf_xlsx_urls",
        lambda **_kw: {"ok": True, "growth_url": "stub/growth.xlsx", "level_url": "stub/level.xlsx", "source": "fallback"},
    )

    out = spf_parser.fetch_spf_latest_medians()
    assert out["ok"] is True
    rows = out["rows"]
    by_key = {(r["indicator"], r["horizon"]): r["value"] for r in rows}

    # Real GDP comes from the latest RGDP row's drgdp4 (4-quarter forward).
    assert by_key[("real_gdp_yoy", "fy1")] == pytest.approx(2.0)
    # CPI A/B annual medians.
    assert by_key[("cpi_yoy", "fy1")] == pytest.approx(2.6)
    assert by_key[("cpi_yoy", "fy2")] == pytest.approx(2.4)
    # Unemployment A/B annual medians.
    assert by_key[("unemployment", "fy1")] == pytest.approx(4.5)
    assert by_key[("unemployment", "fy2")] == pytest.approx(4.4)
    # All rows tagged with the latest survey quarter (2026 Q1 → mid-Feb).
    assert all(r["as_of_date"] == "2026-02-15" for r in rows)


# ---------------------------------------------------------------------------
# CBO deferred default (Part 4)
# ---------------------------------------------------------------------------

def test_cbo_default_returns_deferred_note_with_no_rows():
    out = cbo_parser.fetch_cbo_outlook_default()
    assert out["ok"] is True
    assert out["rows"] == []
    assert "deferred" in out["note"].lower()
    assert "fred" in out["note"].lower() or "fomc" in out["note"].lower()


def test_no_cadence_flag_short_circuits(monkeypatch, eng):
    mo = _reload_macro_outlook(monkeypatch, enabled=True, eng=eng)
    res = mo.refresh_macro_outlook()
    assert res["ok"] is True
    assert res.get("skipped") is True
    assert res["rows_written"] == 0


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

def test_macro_outlook_table_schema(eng):
    with eng.connect() as conn:
        # Table exists.
        row = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='macro_outlook'"
        )).first()
        assert row is not None, "macro_outlook table missing"

        # Columns present.
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(macro_outlook)")).fetchall()}
        expected = {
            "as_of_date",
            "indicator",
            "horizon",
            "value",
            "central_tendency_low",
            "central_tendency_high",
            "source",
            "ingested_at",
        }
        missing = expected - cols
        assert not missing, f"missing columns: {missing}"

        # Indexes present.
        idx_rows = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='macro_outlook'"
        )).fetchall()
        idx_names = {r[0] for r in idx_rows}
        assert "idx_macro_indicator_horizon" in idx_names
        assert "idx_macro_source" in idx_names
