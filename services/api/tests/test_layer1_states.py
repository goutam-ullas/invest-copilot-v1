"""Tests for the Layer-1 T3 state reader.

Every guard gets a SABOTAGE test — a guard that has never been shown to fire is
false assurance, which this repo has been bitten by (ftd_pod's "mandatory"
tradability guard excluded 0.0000% of names).
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.evals.layer1_states import (
    PIT_QUARANTINE, PROJECTION_SERIES, T3_SERIES, audit_pit, build_states,
    load_series, state_z,
)


@pytest.fixture
def conn():
    eng = create_engine("sqlite://")
    with eng.connect() as c:
        c.execute(text("""
            CREATE TABLE macro_country_series (
              id INTEGER PRIMARY KEY AUTOINCREMENT, region TEXT, source TEXT,
              series_id TEXT, date TEXT, value REAL, published_at TEXT)"""))
        c.commit()
        yield c


def _ins(c, sid, date, val, pub, source="treasurydirect", region="us"):
    c.execute(text("""INSERT INTO macro_country_series
        (region, source, series_id, date, value, published_at)
        VALUES (:r,:s,:sid,:d,:v,:p)"""),
        {"r": region, "s": source, "sid": sid, "d": date, "v": val, "p": pub})
    c.commit()


# --- PIT filtering --------------------------------------------------------

def test_rows_published_after_the_anchor_are_excluded(conn):
    _ins(conn, "auction_btc_notes", "2020-01-31", 2.5, "2020-02-01")
    _ins(conn, "auction_btc_notes", "2020-02-29", 2.7, "2020-03-01")
    got = load_series(conn, "auction_btc_notes", "2020-02-15")
    assert got == {"2020-01-31": 2.5}          # the March-published row is invisible


def test_null_published_at_is_excluded(conn):
    conn.execute(text("""INSERT INTO macro_country_series
        (region,source,series_id,date,value,published_at)
        VALUES ('us','treasurydirect','auction_btc_notes','2020-01-31',2.5,NULL)"""))
    conn.commit()
    assert load_series(conn, "auction_btc_notes", "2026-01-01") == {}


def test_min_lag_days_drops_insufficiently_lagged_rows(conn):
    _ins(conn, "auction_btc_notes", "2020-01-31", 2.5, "2020-02-05")   # 5d
    _ins(conn, "auction_btc_notes", "2020-02-29", 2.7, "2020-03-01")   # 1d
    got = load_series(conn, "auction_btc_notes", "2026-01-01", min_lag_days=3)
    assert got == {"2020-01-31": 2.5}


def test_bad_query_returns_empty_not_raise(conn):
    conn.execute(text("DROP TABLE macro_country_series"))
    conn.commit()
    assert load_series(conn, "auction_btc_notes", "2026-01-01") == {}


# --- quarantine: SABOTAGE -------------------------------------------------

def test_quarantined_series_returns_empty_even_with_valid_rows(conn):
    """SABOTAGE: valid, well-lagged rows for a quarantined series must still
    return nothing. Enforced in the reader, not left to the caller.

    The quarantine is empty now that gdp_potential is release-dated, so this
    exercises the mechanism against a synthetic entry — a guard with no members
    is a guard nobody has watched fire.
    """
    _ins(conn, "some_untrusted_series", "2020-01-31", 100.0, "2020-06-01", source="fred")
    assert load_series(conn, "some_untrusted_series", "2026-01-01") == {"2020-01-31": 100.0}
    PIT_QUARANTINE["some_untrusted_series"] = "test"
    try:
        assert load_series(conn, "some_untrusted_series", "2026-01-01") == {}
    finally:
        PIT_QUARANTINE.pop("some_untrusted_series")


def test_gdp_potential_is_readable_again(conn):
    """It was quarantined for published_at == date; it is now release-dated."""
    assert "gdp_potential" not in PIT_QUARANTINE
    assert "gdp_potential" in PROJECTION_SERIES
    # A real row: CBO's 2010 release projecting 2020Q1 potential.
    _ins(conn, "gdp_potential", "2020-03-31", 100.0, "2010-01-26", source="fred")
    assert load_series(conn, "gdp_potential", "2015-01-01") == {"2020-03-31": 100.0}
    # ...and invisible before that release existed.
    assert load_series(conn, "gdp_potential", "2009-01-01") == {}


# --- audit: must be able to FAIL -----------------------------------------

def test_audit_is_clean_when_all_lags_are_positive(conn):
    _ins(conn, "auction_btc_notes", "2020-01-31", 2.5, "2020-02-05")
    a = audit_pit(conn)
    assert a["ok"] is True
    assert a["unguarded_violations"] == []


def test_audit_FLAGS_an_unguarded_zero_lag_series(conn):
    """SABOTAGE: inject the exact defect found in prod, on a series that is NOT
    quarantined. The audit must fail."""
    _ins(conn, "some_new_series", "2020-01-31", 2.5, "2020-01-31")   # zero lag
    a = audit_pit(conn)
    assert a["ok"] is False
    assert a["unguarded_violations"] == ["some_new_series"]
    assert a["series_with_violations"]["some_new_series"]["violations"] == 1


def test_audit_does_not_flag_a_quarantined_series(conn):
    """A quarantined series may violate without failing the audit."""
    _ins(conn, "some_untrusted_series", "2020-01-31", 100.0, "2020-01-31", source="fred")
    PIT_QUARANTINE["some_untrusted_series"] = "test"
    try:
        a = audit_pit(conn)
        assert "some_untrusted_series" in a["series_with_violations"]
        assert a["unguarded_violations"] == []
        assert a["ok"] is True
    finally:
        PIT_QUARANTINE.pop("some_untrusted_series")


# --- projection series: the rule that replaced the quarantine -------------

def test_audit_allows_a_projection_published_before_its_period(conn):
    """CBO stamps 2020Q1 potential with its 2010 release date. published_at is
    ten years BEFORE date, and that is correct, not a missing lag."""
    _ins(conn, "gdp_potential", "2020-03-31", 100.0, "2010-01-26", source="fred")
    a = audit_pit(conn)
    assert a["series_with_violations"] == {}
    assert a["ok"] is True


def test_audit_STILL_FLAGS_the_original_defect_on_the_projection_series(conn):
    """SABOTAGE: re-inject the exact prod defect — published_at == date — on
    gdp_potential now that it is OUT of quarantine. Relaxing the rule for
    projections must not have relaxed it for the thing that was actually wrong."""
    _ins(conn, "gdp_potential", "2020-03-31", 100.0, "2020-03-31", source="fred")
    a = audit_pit(conn)
    assert a["series_with_violations"]["gdp_potential"]["violations"] == 1
    assert a["series_with_violations"]["gdp_potential"]["rule"] == "published_at == date"
    assert a["unguarded_violations"] == ["gdp_potential"]
    assert a["ok"] is False


def test_projection_rule_is_not_applied_to_measurement_series(conn):
    """The relaxation is per-series. A measurement published one day BEFORE its
    period is still a violation, even though a projection may be."""
    _ins(conn, "auction_btc_notes", "2020-01-31", 2.5, "2020-01-30")
    a = audit_pit(conn)
    assert a["series_with_violations"]["auction_btc_notes"]["rule"] == "published_at <= date"
    assert a["ok"] is False


# --- state construction ---------------------------------------------------

def test_state_z_returns_none_below_min_obs():
    s = {f"2020-{m:02d}-01": float(m) for m in range(1, 13)}
    assert state_z(s, "2020-12-31", min_obs=24) is None


def test_state_z_returns_none_on_zero_variance():
    s = {f"20{y:02d}-01-01": 5.0 for y in range(0, 30)}
    assert state_z(s, "2030-01-01", min_obs=24) is None


def test_state_z_ignores_observations_after_the_anchor():
    s = {f"20{y:02d}-01-01": float(y) for y in range(0, 40)}
    early = state_z(s, "2025-01-01")
    late = state_z(s, "2039-01-01")
    assert early is not None and late is not None and early != late


def test_build_states_reports_missing_rather_than_zero_filling(conn):
    """A state that cannot be computed must be ABSENT. Zero-filling would make
    'no data' read as 'neutral', which is the opposite of what it means."""
    out = build_states(conn, "2026-01-01")
    assert out["states"] == {}
    assert sorted(out["missing"]) == sorted(T3_SERIES)
    assert out["coverage"] == f"0/{len(T3_SERIES)}"
    assert 0.0 not in out["states"].values()


def test_build_states_groups_by_role(conn):
    for i in range(30):
        _ins(conn, "auction_btc_notes", f"20{i:02d}-01-31", float(i), f"20{i:02d}-02-05")
    out = build_states(conn, "2030-01-01")
    assert "auction_btc_notes" in out["states"]
    assert "auction_cover" in out["role_means"]
