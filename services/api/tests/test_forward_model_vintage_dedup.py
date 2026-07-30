"""Restatement-vintage de-duplication in forward_model._fetch_concept.

`company_facts` is append-only and stores each fiscal period 2-3 times: the
original filing plus the same period restated as a comparative in later filings.
`_fetch_concept` used `ORDER BY period_end DESC LIMIT n` with no de-duplication,
so a 6-row fetch could cover two fiscal years while callers treated consecutive
rows as consecutive years. Consequences, all silent:

  * `_extract_historical` annualises revenue over `len(values) - 1` "years", so a
    two-year change was annualised over a fake five-year span;
  * duplicate adjacent rows inject 0%-growth steps, which *deflates* `rev_std_dev`
    (the DCF reads it as a low-volatility name);
  * `ebitda_margins` iterates the revenue series, so a repeated period is counted
    more than once in the margin average;
  * operating income and D&A are consumed as dicts, so they de-duplicated
    nondeterministically — revenue and margin could come from *different vintages
    of the same fiscal year*.

The eval layer documents and fixes this (`v4_fundamental_anchor_validation._fact_series`);
production did not. These tests pin the production fix.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text


@pytest.fixture
def conn():
    """company_facts WITH a `filed` column (matches prod)."""
    eng = create_engine("sqlite:///:memory:")
    c = eng.connect()
    c.execute(text("""
        CREATE TABLE company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT, value REAL,
            period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT
        )
    """))
    return c


@pytest.fixture
def conn_no_filed():
    """Legacy shape with NO `filed` column — the fallback ordering must cope."""
    eng = create_engine("sqlite:///:memory:")
    c = eng.connect()
    c.execute(text("""
        CREATE TABLE company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT, value REAL,
            period_end TEXT, fy INTEGER, fp TEXT, form TEXT
        )
    """))
    return c


def _fact(c, *, concept="Revenues", period_end, value, filed=None, symbol="TEST"):
    cols = "symbol, concept, unit, value, period_end, fp"
    vals = ":s, :c, 'USD', :v, :pe, 'FY'"
    params = {"s": symbol, "c": concept, "v": value, "pe": period_end}
    if filed is not None:
        cols += ", filed"
        vals += ", :f"
        params["f"] = filed
    c.execute(text(f"INSERT INTO company_facts ({cols}) VALUES ({vals})"), params)


# ---------------------------------------------------------------------------
# the core defect
# ---------------------------------------------------------------------------

def test_returns_one_row_per_period_not_per_vintage(conn):
    """Three vintages of two periods must yield two rows, not six."""
    from app.engines.forward_model import _fetch_concept

    for pe, base in (("2025-12-31", 1000.0), ("2024-12-31", 900.0)):
        for i, filed in enumerate(("2026-02-01", "2027-02-01", "2028-02-01")):
            _fact(conn, period_end=pe, value=base + i, filed=filed)

    out = _fetch_concept("TEST", conn, ["Revenues"], limit=6)

    assert len(out) == 2, f"expected one row per period, got {out}"
    assert [pe for pe, _ in out] == ["2025-12-31", "2024-12-31"], "newest first"
    assert len({pe for pe, _ in out}) == len(out), "period_ends must be unique"


def test_keeps_the_latest_filed_vintage(conn):
    """When a period is restated, the most recently filed value wins."""
    from app.engines.forward_model import _fetch_concept

    _fact(conn, period_end="2025-12-31", value=1000.0, filed="2026-02-01")  # original
    _fact(conn, period_end="2025-12-31", value=1234.0, filed="2027-02-01")  # restated

    out = _fetch_concept("TEST", conn, ["Revenues"], limit=6)
    assert out == [("2025-12-31", 1234.0)]


def test_five_distinct_years_survive_the_dedup(conn):
    """The regression that mattered: five years of duplicated facts must still
    yield five DISTINCT years, so the CAGR span is real."""
    from app.engines.forward_model import _fetch_concept

    years = ["2021-12-31", "2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31"]
    for i, pe in enumerate(years):
        val = 1000.0 * (1.10 ** i)
        _fact(conn, period_end=pe, value=val, filed="2026-02-01")
        _fact(conn, period_end=pe, value=val, filed="2027-02-01")  # comparative

    out = _fetch_concept("TEST", conn, ["Revenues"], limit=5)

    assert len(out) == 5
    assert [pe for pe, _ in out] == list(reversed(years))


def test_period_end_is_normalised_so_concepts_join(conn):
    """Callers do `oi_values.get(pe)` keyed off the revenue series. A timestamp on
    one concept and a bare date on another must still match."""
    from app.engines.forward_model import _fetch_concept

    _fact(conn, concept="Revenues", period_end="2025-12-31", value=1000.0, filed="2026-02-01")
    _fact(conn, concept="OperatingIncomeLoss", period_end="2025-12-31 00:00:00",
          value=200.0, filed="2026-02-01")

    rev = _fetch_concept("TEST", conn, ["Revenues"], limit=5)
    oi = _fetch_concept("TEST", conn, ["OperatingIncomeLoss"], limit=5)
    oi_values = {pe: v for pe, v in oi}

    assert rev[0][0] == "2025-12-31"
    assert oi_values.get(rev[0][0]) == 200.0, "keys must join after normalisation"


# ---------------------------------------------------------------------------
# PIT semantics must be preserved
# ---------------------------------------------------------------------------

def test_anchor_excludes_later_filings_and_picks_latest_visible_vintage(conn):
    """With an anchor, only filings visible then count — and among those, the
    latest-filed vintage wins."""
    from app.engines.forward_model import _fetch_concept

    _fact(conn, period_end="2024-12-31", value=900.0, filed="2025-02-01")
    _fact(conn, period_end="2024-12-31", value=950.0, filed="2025-08-01")  # still visible
    _fact(conn, period_end="2024-12-31", value=999.0, filed="2027-02-01")  # future restatement

    out = _fetch_concept("TEST", conn, ["Revenues"], limit=5, anchor_date="2026-01-01")
    assert out == [("2024-12-31", 950.0)], "must not see the 2027 restatement"


def test_anchor_excludes_undated_rows(conn):
    """`filed IS NULL` can't be proven visible, so PIT reads must drop it."""
    from app.engines.forward_model import _fetch_concept

    _fact(conn, period_end="2024-12-31", value=900.0, filed=None)

    assert _fetch_concept("TEST", conn, ["Revenues"], limit=5, anchor_date="2026-01-01") == []
    # ...but the live path still sees it
    assert _fetch_concept("TEST", conn, ["Revenues"], limit=5) == [("2024-12-31", 900.0)]


def test_live_path_prefers_a_known_vintage_over_an_undated_row(conn):
    from app.engines.forward_model import _fetch_concept

    _fact(conn, period_end="2025-12-31", value=111.0, filed=None)
    _fact(conn, period_end="2025-12-31", value=222.0, filed="2026-02-01")

    out = _fetch_concept("TEST", conn, ["Revenues"], limit=5)
    assert out == [("2025-12-31", 222.0)], "a dated vintage beats an undated one"


# ---------------------------------------------------------------------------
# robustness
# ---------------------------------------------------------------------------

def test_falls_back_when_there_is_no_filed_column(conn_no_filed):
    """A schema without `filed` must still de-duplicate rather than returning []
    — silently emptying the live path is how this class of bug hides."""
    from app.engines.forward_model import _fetch_concept

    for pe in ("2025-12-31", "2024-12-31"):
        _fact(conn_no_filed, period_end=pe, value=1000.0)
        _fact(conn_no_filed, period_end=pe, value=1000.0)

    out = _fetch_concept("TEST", conn_no_filed, ["Revenues"], limit=6)
    assert len(out) == 2, f"dedup must still apply without `filed`, got {out}"
    assert [pe for pe, _ in out] == ["2025-12-31", "2024-12-31"]


def test_concept_fallback_order_is_preserved(conn):
    """The first concept with data wins; a missing one is skipped, not fatal."""
    from app.engines.forward_model import _fetch_concept

    _fact(conn, concept="RevenueFromContractWithCustomerExcludingAssessedTax",
          period_end="2025-12-31", value=777.0, filed="2026-02-01")

    out = _fetch_concept(
        "TEST", conn,
        ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"],
        limit=5,
    )
    assert out == [("2025-12-31", 777.0)]


def test_empty_and_limit_edges(conn):
    from app.engines.forward_model import _fetch_concept

    assert _fetch_concept("TEST", conn, ["Revenues"], limit=5) == []
    _fact(conn, period_end="2025-12-31", value=1.0, filed="2026-02-01")
    _fact(conn, period_end="2024-12-31", value=2.0, filed="2026-02-01")
    assert len(_fetch_concept("TEST", conn, ["Revenues"], limit=1)) == 1


# ---------------------------------------------------------------------------
# downstream impact: the DCF's growth and volatility priors
# ---------------------------------------------------------------------------

def test_extract_historical_cagr_spans_real_years_not_vintages(conn):
    """The defect that mattered in production.

    Seed 5 fiscal years growing at a true 10%/yr, each stored twice (original +
    comparative). Before the fix `_fetch_concept` returned 5 rows covering only
    ~3 distinct years, so `rev_cagr_5y` was annualised over a fake span and
    `rev_std_dev` was deflated by the 0%-growth steps between duplicate rows.
    """
    from app.engines.forward_model import _extract_historical

    years = ["2021-12-31", "2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31"]
    for i, pe in enumerate(years):
        rev = 1000.0 * (1.10 ** i)
        for filed in ("2026-02-01", "2027-02-01"):          # two vintages each
            _fact(conn, concept="Revenues", period_end=pe, value=rev, filed=filed)
            _fact(conn, concept="OperatingIncomeLoss", period_end=pe,
                  value=rev * 0.20, filed=filed)
            _fact(conn, concept="DepreciationDepletionAndAmortization",
                  period_end=pe, value=rev * 0.05, filed=filed)

    hist = _extract_historical("TEST", conn)
    assert hist is not None, "5 distinct years must be enough to extract"

    # True CAGR over the 4 intervals spanned by 5 annual points is 10%.
    assert hist["rev_cagr_5y"] == pytest.approx(0.10, abs=0.005), (
        f"CAGR must span real years, got {hist['rev_cagr_5y']}"
    )
    # Constant 10% growth => essentially zero dispersion. Duplicate rows used to
    # add 0% steps, which distorts this either way; assert it is sane and finite.
    assert 0.0 <= hist["rev_std_dev"] < 0.02, hist["rev_std_dev"]
    # EBITDA margin = (0.20 + 0.05) of revenue, counted once per period.
    assert hist["ebitda_margin_avg"] == pytest.approx(0.25, abs=0.005)
