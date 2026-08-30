"""A stale preferred row must not outrank a fresh one.

`mv_prefer_order` ranked by model_version ABSOLUTELY. That is correct only
while the engine batch keeps running. With ENABLE_SCHEDULER off it last ran
2026-07-30, so a July `expectations_engine:v1` row outranked a complete
August 30 `lead_analyst:v1` run — measured on 7 of the 8 See-it-live symbols,
each serving a ~30-day-old verdict with fresh analysis sitting beside it.
"""
from __future__ import annotations

import importlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text


def _rp(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    from app.engines.expectations import read_pref
    return importlib.reload(read_pref)


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'f.db'}")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE analyst_research "
                       "(symbol TEXT, model_version TEXT, run_ts TEXT, tag TEXT)"))
        now = datetime.now(timezone.utc)
        old = (now - timedelta(days=31)).strftime("%Y-%m-%d %H:%M:%S")
        new = (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
        # NVDA's real shape: a July engine row and a fresh LA run.
        c.execute(text("INSERT INTO analyst_research VALUES "
                       "('NVDA','expectations_engine:v1',:o,'stale-engine')"), {"o": old})
        c.execute(text("INSERT INTO analyst_research VALUES "
                       "('NVDA','lead_analyst:v1',:n,'fresh-LA')"), {"n": new})
    return eng


def _pick(eng, rp):
    with eng.connect() as c:
        return c.execute(text(
            "SELECT tag FROM analyst_research WHERE symbol='NVDA' "
            f"ORDER BY {rp.mv_prefer_order()}run_ts DESC LIMIT 1")).scalar()


def test_fresh_LA_beats_a_stale_engine_row(db, monkeypatch):
    rp = _rp(monkeypatch, XE_READ_PREFER_ENGINE="1", XE_READ_PREFER_HYBRID="0",
             XE_READ_FRESHNESS_DAYS="14")
    assert _pick(db, rp) == "fresh-LA"


def test_engine_still_wins_when_BOTH_are_fresh(db, monkeypatch):
    """The preference is unchanged inside a freshness bucket — this fixes
    staleness, it does not reverse the cutover."""
    with db.begin() as c:
        c.execute(text("DELETE FROM analyst_research"))
        now = datetime.now(timezone.utc)
        a = (now - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
        b = (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
        c.execute(text("INSERT INTO analyst_research VALUES "
                       "('NVDA','expectations_engine:v1',:a,'fresh-engine')"), {"a": a})
        c.execute(text("INSERT INTO analyst_research VALUES "
                       "('NVDA','lead_analyst:v1',:b,'fresher-LA')"), {"b": b})
    rp = _rp(monkeypatch, XE_READ_PREFER_ENGINE="1", XE_READ_PREFER_HYBRID="0",
             XE_READ_FRESHNESS_DAYS="14")
    assert _pick(db, rp) == "fresh-engine", (
        "the model preference must still apply among rows of similar age"
    )


def test_disabling_freshness_restores_the_absolute_preference(db, monkeypatch):
    rp = _rp(monkeypatch, XE_READ_PREFER_ENGINE="1", XE_READ_PREFER_HYBRID="0",
             XE_READ_FRESHNESS_DAYS="0")
    assert rp.freshness_first() == ""
    assert _pick(db, rp) == "stale-engine"


def test_fragment_carries_no_bind_params(monkeypatch):
    """Every fragment composes into an existing text(...) without touching its
    parameter dict — a bind param here would break every caller."""
    import re
    rp = _rp(monkeypatch, XE_READ_PREFER_ENGINE="1", XE_READ_FRESHNESS_DAYS="14")
    frag = rp.freshness_first()
    # A SQLAlchemy bind param is a colon followed by an identifier. The embedded
    # timestamp has colons too (16:56:48), so a bare ":" check is meaningless —
    # the first version of this assertion failed for exactly that reason.
    assert not re.search(r":[A-Za-z_]\w*", frag), f"bind param in fragment: {frag}"
