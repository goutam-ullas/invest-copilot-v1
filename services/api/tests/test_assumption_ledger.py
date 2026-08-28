"""A DCF is marked on what it forecast, not on where the price went.

Scoring a present value against price at any horizon is a category error, and
it is most of why the DCF read worst in production (MAPE 0.544) while the
sell-side price target read best (0.261) — the PT being the only method whose
output IS the quantity measured. What a DCF claims is revenue compounding and a
year-5 margin, and those are checkable against realised fundamentals with no
reference to price at all.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations

PSA = {
    "base": {"growth_cagr": 0.138, "margin_y5": 0.5703,
             "terminal_growth": 0.035, "wacc_risk_premium_bps": 40},
    "bull": {"growth_cagr": 0.186, "margin_y5": 0.5956},
    "bear": {"growth_cagr": 0.085, "margin_y5": 0.515},
}


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'al.db'}")
    run_migrations(engine=eng)
    return eng


def _record(monkeypatch, eng, **kw):
    import app.engines.assumption_ledger as al
    monkeypatch.setattr(al, "get_engine", lambda: eng)
    args = dict(symbol="MSFT", run_ts="2026-08-26T19:07:34+00:00",
                per_scenario_assumptions=PSA,
                historical={"latest_revenue": 281_700_000_000.0,
                            "ebitda_margin_latest": 0.456,
                            "latest_period_end": "2025-06-30"})
    args.update(kw)
    return al.record_forecast_assumptions(**args)


def test_records_every_scenario(db_engine, monkeypatch):
    r = _record(monkeypatch, db_engine)
    assert r["ok"] and r["written"] == 3
    with db_engine.connect() as c:
        rows = dict(c.execute(text(
            "SELECT scenario, growth_cagr FROM forecast_assumptions")).fetchall())
    assert rows["base"] == pytest.approx(0.138)
    assert rows["bull"] == pytest.approx(0.186)
    assert rows["bear"] == pytest.approx(0.085)


def test_records_the_starting_point_not_just_the_forecast(db_engine, monkeypatch):
    """Without a base revenue and period, 'growth since we said it' is not
    computable after the fact — the row would be unresolvable forever."""
    _record(monkeypatch, db_engine)
    with db_engine.connect() as c:
        rev, pe = c.execute(text(
            "SELECT base_revenue, base_period_end FROM forecast_assumptions "
            "WHERE scenario='base'")).fetchone()
    assert rev == pytest.approx(281_700_000_000.0)
    assert pe == "2025-06-30"


def test_a_scenario_with_nothing_forecastable_is_not_written(db_engine, monkeypatch):
    """An unscoreable row only dilutes the denominator."""
    r = _record(monkeypatch, db_engine, per_scenario_assumptions={
        "base": {"catalyst": "words, no numbers"},
        "bull": {"growth_cagr": 0.20},
    })
    assert r["written"] == 1


def test_re_persisting_the_same_run_does_not_duplicate(db_engine, monkeypatch):
    _record(monkeypatch, db_engine)
    _record(monkeypatch, db_engine)
    with db_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM forecast_assumptions")).scalar()
    assert n == 3, "a re-persist of the same run created duplicate forecasts"


def test_a_new_run_is_a_new_forecast(db_engine, monkeypatch):
    """Re-running a symbol makes a fresh claim; the old one stays as its own
    observation rather than being overwritten."""
    _record(monkeypatch, db_engine)
    _record(monkeypatch, db_engine, run_ts="2026-11-01T00:00:00+00:00")
    with db_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM forecast_assumptions")).scalar()
    assert n == 6


def test_never_raises_on_a_bad_payload(db_engine, monkeypatch):
    assert _record(monkeypatch, db_engine, per_scenario_assumptions=None)["ok"] is True
    assert _record(monkeypatch, db_engine, per_scenario_assumptions={"base": "not a dict"})["written"] == 0


def test_disabled_flag_is_a_no_op(db_engine, monkeypatch):
    import app.engines.assumption_ledger as al
    monkeypatch.setattr(al, "ASSUMPTION_LEDGER_ENABLED", False)
    monkeypatch.setattr(al, "get_engine", lambda: db_engine)
    r = al.record_forecast_assumptions("MSFT", "2026-08-26T00:00:00+00:00", PSA)
    assert r["skipped"] is True
    with db_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM forecast_assumptions")).scalar() == 0


def test_accuracy_refuses_to_report_a_mean_it_has_not_earned(db_engine, monkeypatch):
    """The whole point of replacing an asserted conviction score: a figure below
    the sample floor must read 'not yet measured', not a confident number."""
    import app.engines.assumption_ledger as al
    monkeypatch.setattr(al, "get_engine", lambda: db_engine)
    _record(monkeypatch, db_engine)
    with db_engine.connect() as c:
        c.execute(text("UPDATE forecast_assumptions SET realised_growth_1y = 0.131, "
                       "realised_margin_1y = 0.554 WHERE scenario='base'"))
        c.commit()
    out = al.forecast_accuracy(min_sample=5)
    assert out["ok"]
    assert out["by_scenario"]["base"]["sufficient_sample"] is False
    assert out["by_scenario"]["base"]["note"] == "not yet measured"
    assert "mae_growth_1y" not in out["by_scenario"]["base"]


def test_accuracy_reports_once_the_sample_is_there(db_engine, monkeypatch):
    import app.engines.assumption_ledger as al
    monkeypatch.setattr(al, "get_engine", lambda: db_engine)
    with db_engine.connect() as c:
        for i in range(6):
            c.execute(text(
                "INSERT INTO forecast_assumptions "
                "(symbol, region, run_ts, scenario, growth_cagr, margin_y5, "
                " base_revenue, base_period_end, realised_growth_1y, realised_margin_1y) "
                "VALUES (:s,'us',:t,'base',0.140,0.570,1e9,'2025-06-30',0.130,0.560)"
            ), {"s": f"SYM{i}", "t": f"2026-0{i+1}-01T00:00:00+00:00"})
        c.commit()
    out = al.forecast_accuracy(min_sample=5)["by_scenario"]["base"]
    assert out["sufficient_sample"] is True
    assert out["n"] == 6
    # forecast 14.0% vs realised 13.0% -> 1.0pp absolute error, -1.0pp signed
    assert out["mae_growth_1y"] == pytest.approx(0.010, abs=1e-4)
    assert out["bias_growth_1y"] == pytest.approx(-0.010, abs=1e-4)


def test_margin_is_not_marked_against_a_year_one_actual(db_engine, monkeypatch):
    """`margin_y5` is a LEVEL AT YEAR FIVE. Differencing it against a year-one
    actual is a horizon mismatch, and it produced a spurious -11.85pp "margin
    bias" the first time this ledger reported: CMCSA was forecast to reach 31%
    BY year five and marked against the 18.8% it posted after one. That is the
    same category error this ledger exists to remove from price scoring."""
    import app.engines.assumption_ledger as al
    monkeypatch.setattr(al, "get_engine", lambda: db_engine)
    with db_engine.connect() as c:
        for i in range(6):
            c.execute(text(
                "INSERT INTO forecast_assumptions "
                "(symbol, region, run_ts, scenario, growth_cagr, margin_y5, "
                " base_revenue, base_period_end, realised_growth_1y, realised_margin_1y) "
                "VALUES (:s,'us',:t,'base',0.140,0.310,1e9,'2024-12-31',0.130,0.188)"
            ), {"s": f"MSYM{i}", "t": f"2026-0{i+1}-01T00:00:00+00:00"})
        c.commit()
    base = al.forecast_accuracy(min_sample=5)["by_scenario"]["base"]
    assert "mae_margin_1y" not in base, "margin marked at a horizon it does not claim"
    assert base["margin"]["checkable"] is False
    assert base["margin"]["checkable_from_year"] == 5


def test_growth_is_a_rate_so_it_stays_checkable_early(db_engine, monkeypatch):
    """The distinction that makes the above correct rather than merely cautious:
    `growth_cagr` claims a RATE, so realised compounding over any elapsed span
    is a fair mark on it."""
    from app.engines.assumption_ledger import _FIELD_CHECKABLE_AT_YEARS
    assert 1 in _FIELD_CHECKABLE_AT_YEARS["growth_cagr"]
    assert _FIELD_CHECKABLE_AT_YEARS["margin_y5"] == (5,)


def test_resolver_skips_forecasts_whose_year_has_not_closed(db_engine, monkeypatch):
    """Fiscal data lands months late; resolving early would mark a forecast
    against a year that has not finished."""
    import app.engines.assumption_ledger as al
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(al, "get_engine", lambda: db_engine)
    recent = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
    _record(monkeypatch, db_engine, historical={
        "latest_revenue": 1e9, "ebitda_margin_latest": 0.3, "latest_period_end": recent})
    assert al.resolve_forecast_assumptions()["candidates"] == 0


def test_readiness_is_measured_from_the_base_period_not_the_run_date(db_engine, monkeypatch):
    """The bug this replaced: the gate waited N days from `run_ts`, so a run
    published today on a fiscal year that closed 14 months ago was treated as
    unresolvable for another year — measuring the wait from the wrong anchor and
    then waiting a second time. Readiness is a property of the base period."""
    import app.engines.assumption_ledger as al
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(al, "get_engine", lambda: db_engine)
    old_period = (datetime.now(timezone.utc) - timedelta(days=560)).strftime("%Y-%m-%d")
    _record(monkeypatch, db_engine,
            run_ts=datetime.now(timezone.utc).isoformat(),   # published TODAY
            historical={"latest_revenue": 1e9, "ebitda_margin_latest": 0.3,
                        "latest_period_end": old_period})    # on an OLD fiscal year
    r = al.resolve_forecast_assumptions()
    assert r["ok"]
    assert r["candidates"] >= 1, (
        "a forecast whose base year closed long ago is checkable now, "
        "however recently it was published"
    )


def test_lead_analyst_actually_calls_the_ledger():
    """The engine working is not the same as it being wired. The verdict sealer
    worked for four weeks with no caller and nobody noticed, so assert the call
    site exists rather than trusting that it does."""
    import inspect
    from app.engines import lead_analyst
    src = inspect.getsource(lead_analyst)
    assert "record_forecast_assumptions" in src, \
        "lead_analyst never records what it forecast — the ledger will stay empty"
    assert "from .assumption_ledger import record_forecast_assumptions" in src


def test_the_hook_passes_a_real_timestamp_and_scenarios():
    import inspect
    from app.engines import lead_analyst
    src = inspect.getsource(lead_analyst)
    i = src.find("record_forecast_assumptions(")
    block = src[max(0, i - 400):i + 900]
    assert "per_scenario_assumptions=" in block
    assert "datetime.now(timezone.utc).isoformat()" in block, \
        "run_ts must be a real timestamp — a forecast without one cannot be resolved"


def test_both_ledger_rows_share_one_timestamp():
    """The authored point and the prior-only point are joined on
    (symbol, run_ts) to answer R2 — does judgment beat the prior. Two
    `datetime.now()` calls a few milliseconds apart write rows that can never be
    paired, and the failure is silent: both rows exist, the join returns nothing,
    and the measurement quietly reports no data rather than an error.
    """
    import ast
    import inspect
    from app.engines import lead_analyst

    tree = ast.parse(inspect.getsource(lead_analyst))
    ts_args = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = getattr(fn, "id", None) or getattr(fn, "attr", None)
        if name not in ("record_forecast_assumptions", "record_prior_only_baseline"):
            continue
        for kw in node.keywords:
            if kw.arg == "run_ts":
                ts_args[name] = ast.dump(kw.value)

    assert set(ts_args) == {"record_forecast_assumptions",
                            "record_prior_only_baseline"}, \
        f"both ledger writes must be wired; found {sorted(ts_args)}"
    assert len(set(ts_args.values())) == 1, \
        ("the two ledger writes pass different run_ts expressions — the rows "
         "cannot be paired and R2 will silently measure nothing")


def test_reads_the_concept_that_carries_the_newest_data(db_engine, monkeypatch):
    """`_fetch_concept` is FIRST-MATCH-WINS across the concept list, so it
    returns the first tag with any rows and never looks at the rest. Production
    case: CMCSA has `Revenues` running to 2023-12-31 at position 0 and
    `RevenueFromContractWithCustomerExcludingAssessedTax` running to 2025-12-31
    at position 1. Reading the first match makes two years of actuals invisible
    and the resolver concludes there is nothing to mark."""
    import app.engines.assumption_ledger as al

    with db_engine.connect() as c:
        # company_facts is a Postgres-only migration, so the runner does not
        # create it on sqlite (same as analyst_rankings).
        c.execute(text("""
            CREATE TABLE IF NOT EXISTS company_facts (
              id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, concept TEXT,
              unit TEXT, value REAL, period_end TEXT, fy INTEGER, fp TEXT,
              form TEXT, filed TEXT
            )"""))
        for pe, v in [("2022-12-31", 1.0e11), ("2023-12-31", 1.1e11)]:
            c.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form, filed) "
                "VALUES ('CMCSA','Revenues','USD',:v,:pe,2023,'FY','10-K',:pe)"), {"v": v, "pe": pe})
        for pe, v in [("2024-12-31", 1.2e11), ("2025-12-31", 1.3e11)]:
            c.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form, filed) "
                "VALUES ('CMCSA','RevenueFromContractWithCustomerExcludingAssessedTax','USD',:v,:pe,2025,'FY','10-K',:pe)"),
                {"v": v, "pe": pe})
        c.commit()
        series = al._revenue_series(c, "CMCSA")

    newest = max(str(pe)[:10] for pe, _ in series)
    assert newest == "2025-12-31", (
        f"read a series ending {newest} while a fresher one exists — "
        "first-match-wins hid two years of actuals"
    )


def test_realised_returns_a_margin_not_just_growth(db_engine, monkeypatch):
    """Growth resolving while margin silently returns None is what a swallowed
    NameError looks like from the outside: 15 rows updated, every margin null.
    `_realised` must produce both when both series are present."""
    import app.engines.assumption_ledger as al

    with db_engine.connect() as c:
        c.execute(text("""
            CREATE TABLE IF NOT EXISTS company_facts (
              id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, concept TEXT,
              unit TEXT, value REAL, period_end TEXT, fy INTEGER, fp TEXT,
              form TEXT, filed TEXT)"""))
        for pe, rev, oi in [("2023-12-31", 100e9, 15e9), ("2024-12-31", 110e9, 18e9)]:
            c.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form, filed) "
                "VALUES ('MRG','Revenues','USD',:v,:pe,2024,'FY','10-K',:pe)"), {"v": rev, "pe": pe})
            c.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form, filed) "
                "VALUES ('MRG','OperatingIncomeLoss','USD',:v,:pe,2024,'FY','10-K',:pe)"), {"v": oi, "pe": pe})
        c.commit()
        g, m = al._realised(c, "MRG", "2023-12-31", 1)

    assert g == pytest.approx(0.10, abs=0.01), "revenue growth 100B -> 110B is ~10%"
    assert m is not None, "margin came back None while growth resolved — a swallowed error"
    assert m == pytest.approx(18e9 / 110e9, abs=1e-4)
