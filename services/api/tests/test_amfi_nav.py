"""Tests for AMFI ingestion.

The AMFI dump is not a flat CSV — it interleaves data rows with unmarked AMC
and scheme-type context lines, and a row's classification depends on which
context line preceded it. Most of what follows pins that statefulness against a
fixture, because that is where a silent parse regression would live.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import create_engine, text

from app.engines import amfi_nav
from app.engines.amfi_nav import (
    backfill_nav_history,
    fetch_nav_series,
    fetch_scheme,
    fetch_scheme_by_slug,
    parse_nav_dump,
    refresh_scheme_list,
    search_schemes,
    slugify_scheme,
)
from app.migrations.runner import run_migrations


# A faithful slice of the real feed: header, blank lines, a scheme-type line,
# two AMC blocks, an N.A. NAV, and a trailing malformed row.
DUMP = """Scheme Code;ISIN Div Payout/ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Large Cap Fund)
Aditya Birla Sun Life Mutual Fund
119551;INF209KA12Z1;INF209KA13Z9;Aditya Birla Sun Life Frontline Equity Fund - Growth;487.2100;22-Aug-2026
119552;INF209KA14Z7;;Aditya Birla Sun Life Frontline Equity Fund - IDCW;120.5000;22-Aug-2026

HDFC Mutual Fund
118989;INF179K01YV8;INF179K01YW6;HDFC Top 100 Fund - Growth;1042.3450;22-Aug-2026
118990;INF179K01YX4;;HDFC Top 100 Fund - Direct - Growth;N.A.;22-Aug-2026

Open Ended Schemes(Debt Scheme - Liquid Fund)
HDFC Mutual Fund
118991;INF179K01ZZ9;;HDFC Liquid Fund - Growth;4650.1200;22-Aug-2026
this line is malformed;only;three
"""


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(amfi_nav, "get_engine", lambda: eng)
    return eng


# ------------------------------------------------------------------ parsing


def test_parses_only_well_formed_data_rows() -> None:
    rows = parse_nav_dump(DUMP)
    assert [r["scheme_code"] for r in rows] == [
        "119551", "119552", "118989", "118990", "118991",
    ]


def test_context_lines_classify_the_rows_beneath_them() -> None:
    rows = {r["scheme_code"]: r for r in parse_nav_dump(DUMP)}
    assert rows["119551"]["amc_name"] == "Aditya Birla Sun Life Mutual Fund"
    assert "Large Cap" in rows["119551"]["scheme_type"]
    # AMC changes but the scheme type carries forward until a new type line
    assert rows["118989"]["amc_name"] == "HDFC Mutual Fund"
    assert "Large Cap" in rows["118989"]["scheme_type"]
    # ...and now the type line changes
    assert "Liquid" in rows["118991"]["scheme_type"]


def test_na_nav_registers_the_scheme_without_a_price() -> None:
    rows = {r["scheme_code"]: r for r in parse_nav_dump(DUMP)}
    assert rows["118990"]["nav"] is None
    assert rows["118990"]["scheme_name"].startswith("HDFC Top 100")


def test_values_and_dates_parse() -> None:
    rows = {r["scheme_code"]: r for r in parse_nav_dump(DUMP)}
    assert rows["118989"]["nav"] == pytest.approx(1042.3450)
    assert rows["118989"]["nav_date"] == date(2026, 8, 22)


def test_header_row_is_not_data() -> None:
    assert all(r["scheme_code"].isdigit() for r in parse_nav_dump(DUMP))


@pytest.mark.parametrize("payload", ["", None, "   \n\n  ", "no semicolons here"])
def test_parse_is_total_on_junk(payload) -> None:
    assert parse_nav_dump(payload) == []


@pytest.mark.parametrize(
    "raw,expected",
    [("1,042.34", 1042.34), ("N.A.", None), ("-", None), ("0", None), ("-5", None), ("abc", None)],
)
def test_nav_value_edge_cases(raw: str, expected) -> None:
    line = f"Scheme Code;a;b;c;d;e\n999999;X;Y;Some Fund;{raw};22-Aug-2026"
    rows = parse_nav_dump(line)
    assert rows[0]["nav"] == (pytest.approx(expected) if expected is not None else None)


# ------------------------------------------------------------------ slugs


def test_slug_disambiguates_near_identical_scheme_names() -> None:
    a = slugify_scheme("HDFC Top 100 Fund - Growth", "118989")
    b = slugify_scheme("HDFC Top 100 Fund - Growth", "118990")
    assert a != b
    assert a.startswith("hdfc-top-100-fund-growth")


def test_slug_is_url_safe_and_deterministic() -> None:
    slug = slugify_scheme("ICICI Pru & Co. (Direct) — Growth!", "1")
    assert slug == slugify_scheme("ICICI Pru & Co. (Direct) — Growth!", "1")
    assert all(c.isalnum() or c == "-" for c in slug)
    assert "--" not in slug


# ------------------------------------------------------------------ ingest


def test_refresh_persists_schemes_and_navs(db_engine) -> None:
    result = refresh_scheme_list(payload=DUMP)
    assert result["ok"] is True
    assert result["schemes_written"] == 5
    # The N.A. row contributes no NAV.
    assert result["navs_written"] == 4

    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM amfi_scheme")).scalar() == 5
        assert conn.execute(text("SELECT COUNT(*) FROM amfi_nav_daily")).scalar() == 4


def test_refresh_is_idempotent(db_engine) -> None:
    refresh_scheme_list(payload=DUMP)
    refresh_scheme_list(payload=DUMP)
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM amfi_scheme")).scalar() == 5
        assert conn.execute(text("SELECT COUNT(*) FROM amfi_nav_daily")).scalar() == 4


def test_refresh_updates_a_corrected_nav(db_engine) -> None:
    refresh_scheme_list(payload=DUMP)
    corrected = DUMP.replace("1042.3450", "1099.0000")
    refresh_scheme_list(payload=corrected)
    series = fetch_nav_series("118989")
    assert series[-1]["nav"] == pytest.approx(1099.0)


def test_date_bounds_are_maintained(db_engine) -> None:
    refresh_scheme_list(payload=DUMP)
    older = DUMP.replace("22-Aug-2026", "01-Aug-2026")
    refresh_scheme_list(payload=older)
    scheme = fetch_scheme("118989")
    assert scheme["first_nav_date"] == "2026-08-01"
    assert scheme["last_nav_date"] == "2026-08-22"


def test_parsing_nothing_is_reported_as_failure_not_a_quiet_day(db_engine) -> None:
    """A feed whose shape changed must not look like a successful no-op."""
    result = refresh_scheme_list(payload="totally unparseable content")
    assert result["ok"] is False
    assert result["error"] == "no_rows_parsed"


def test_empty_payload_is_a_failure(db_engine) -> None:
    assert refresh_scheme_list(payload="")["ok"] is False


def test_feature_flag_disables_ingest(db_engine, monkeypatch) -> None:
    monkeypatch.setattr(amfi_nav, "AMFI_INGEST_ENABLED", False)
    result = refresh_scheme_list(payload=DUMP)
    assert result == {"ok": True, "skipped": True, "reason": "feature_disabled"}
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM amfi_scheme")).scalar() == 0


def test_entry_points_never_raise_on_db_failure(monkeypatch) -> None:
    def boom():
        raise RuntimeError("db is gone")

    monkeypatch.setattr(amfi_nav, "get_engine", boom)
    result = refresh_scheme_list(payload=DUMP)
    assert result["ok"] is False and "db is gone" in result["error"]


# ------------------------------------------------------------------ history


def test_backfill_rejects_a_window_wider_than_the_endpoint_allows(db_engine) -> None:
    result = backfill_nav_history(date(2026, 1, 1), date(2026, 12, 31), payload=DUMP)
    assert result["ok"] is False
    assert result["error"] == "window_too_wide"


def test_backfill_rejects_reversed_window(db_engine) -> None:
    result = backfill_nav_history(date(2026, 8, 22), date(2026, 8, 1), payload=DUMP)
    assert result["ok"] is False and result["error"] == "end_before_start"


def test_backfill_persists_within_a_valid_window(db_engine) -> None:
    result = backfill_nav_history(date(2026, 8, 1), date(2026, 8, 22), payload=DUMP)
    assert result["ok"] is True and result["navs_written"] == 4


# ------------------------------------------------------------------ reads


def test_fetch_scheme_missing_returns_none(db_engine) -> None:
    assert fetch_scheme("000000") is None


def test_nav_series_is_ordered_and_filterable(db_engine) -> None:
    refresh_scheme_list(payload=DUMP)
    refresh_scheme_list(payload=DUMP.replace("22-Aug-2026", "01-Aug-2026"))
    series = fetch_nav_series("118989")
    assert [row["nav_date"] for row in series] == ["2026-08-01", "2026-08-22"]
    windowed = fetch_nav_series("118989", start=date(2026, 8, 10))
    assert [row["nav_date"] for row in windowed] == ["2026-08-22"]


def test_search_finds_schemes_by_partial_name(db_engine) -> None:
    refresh_scheme_list(payload=DUMP)
    hits = search_schemes("top 100")
    assert hits and all("Top 100" in h["scheme_name"] for h in hits)


def test_search_ignores_too_short_a_query(db_engine) -> None:
    refresh_scheme_list(payload=DUMP)
    assert search_schemes("h") == []


def test_reads_return_empty_not_raise_on_failure(monkeypatch) -> None:
    def boom():
        raise RuntimeError("db is gone")

    monkeypatch.setattr(amfi_nav, "get_engine", boom)
    assert fetch_scheme("118989") is None
    assert fetch_nav_series("118989") == []
    assert search_schemes("hdfc") == []


def test_fetch_scheme_by_slug_returns_the_real_name(db_engine) -> None:
    """The per-scheme page titles depend on this, so the name must be exact."""
    refresh_scheme_list(payload=DUMP)
    scheme = fetch_scheme_by_slug("hdfc-top-100-fund-growth-118989")
    assert scheme is not None
    assert scheme["scheme_name"] == "HDFC Top 100 Fund - Growth"


def test_fetch_scheme_by_slug_is_case_insensitive(db_engine) -> None:
    refresh_scheme_list(payload=DUMP)
    assert fetch_scheme_by_slug("HDFC-Top-100-Fund-Growth-118989") is not None


def test_fetch_scheme_by_slug_missing_returns_none(db_engine) -> None:
    assert fetch_scheme_by_slug("no-such-fund-1") is None
