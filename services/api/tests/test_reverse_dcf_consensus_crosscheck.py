"""The reverse-DCF consensus cross-check had never once executed.

It failed three times over. `text` is not a module-level name in
`analyst_tools`, and this function had two call sites that never imported it,
so both raised NameError on every run — the price lookup swallowed by a bare
`except`, the cross-check by the same until it was un-silenced. With that
fixed the query still could not run: `consensus_estimates` has no
`ntm_rev_est` column and no `as_of` column. And the comparison itself was a
category error, differencing a ONE-year consensus growth against a FIVE-year
implied CAGR.

This is the single guard that would catch an implausible implied-growth bar.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import analyst_tools


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    return eng


def _seed(eng, symbol="TEST", latest_rev=100.0, five_yr_rev=200.0):
    """One annual estimate ~5y out: 100 -> 200 is a 14.9% CAGR."""
    pe = (date.today() + timedelta(days=int(365.25 * 5))).isoformat()
    with eng.connect() as c:
        c.execute(text(
            "INSERT INTO consensus_estimates (symbol, region, period_type, "
            "period_end, rev_est_mean, num_analysts) "
            "VALUES (:s,'us','annual',:pe,:r,12)"),
            {"s": symbol, "pe": pe, "r": five_yr_rev})
        c.commit()


# Shaped like a real `_extract_historical` result so the reverse DCF actually
# solves; a thin stub makes it bail and the test then skips, proving nothing.
HIST = {
    "latest_revenue": 100.0, "rev_cagr_5y": 0.14,
    "ebitda_margin_avg": 0.50, "ebitda_margin_latest": 0.53,
    "ebitda_margin_trend": 0.06, "capex_pct_rev_avg": 0.157,
    "nwc_delta_approx": 0.055, "hist_roic": 0.297, "invested_capital": 120.0,
    "da_pct_rev": 0.078, "sector": "Technology", "effective_tax_rate": 0.176,
    "share_growth_annual": -0.0005, "rev_std_dev": 0.042,
    "shares_outstanding": 10.0, "total_debt": 15.0,
}


def _run(eng, monkeypatch, hist):
    # imported inside the handler from forward_model, so patch it there
    from app.engines import forward_model
    monkeypatch.setattr(forward_model, "_extract_historical", lambda s, conn: hist)
    with eng.connect() as conn:
        return analyst_tools._handle_run_reverse_dcf(
            {"symbol": "TEST", "current_price": 100.0},
            symbol="TEST", conn=conn)


def test_the_cross_check_actually_runs(db, monkeypatch):
    """Before the import fix this returned NameError into
    `consensus_unavailable` on every symbol."""
    _seed(db)
    out = _run(db, monkeypatch, HIST)
    reason = str(out.get("consensus_check_reason"))
    assert "NameError" not in reason and "not defined" not in reason, reason
    assert out.get("implied_growth_5y") is not None


def test_consensus_growth_is_annualised_over_its_own_horizon(db, monkeypatch):
    """100 -> 200 across five years is ~14.9% a year, not the ~100% a
    one-year reading would have produced."""
    _seed(db)
    out = _run(db, monkeypatch, HIST)
    if out.get("consensus_growth_cagr") is None:
        pytest.skip(f"reverse DCF unavailable: {out.get('error')}")
    assert out["consensus_growth_cagr"] == pytest.approx(0.149, abs=0.01)
    assert 4.5 <= out["consensus_growth_horizon_years"] <= 5.5


def test_a_symbol_with_no_estimate_says_so_rather_than_reading_as_a_pass(db, monkeypatch):
    """A null delta downstream is indistinguishable from a check that passed,
    which is why the reason has to be recorded."""
    out = _run(db, monkeypatch, HIST)
    if out.get("error"):
        pytest.skip(f"reverse DCF unavailable: {out.get('error')}")
    assert out.get("consensus_growth_cagr") is None
    assert out.get("consensus_check") == "unavailable"
    assert "no annual revenue estimate" in str(out.get("consensus_check_reason"))
