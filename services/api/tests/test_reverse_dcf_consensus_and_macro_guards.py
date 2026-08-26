"""Guards that a missing check is visible, and a stale macro source is flagged.

Both were recorded-but-never-acted-on: consensus_growth_ntm came back null from
a bare `except: pass`, nulling implied_minus_consensus_bps — the one check that
would catch an implausible implied-growth bar — while reading downstream as a
check that passed. And macro_source_as_of was stamped and stored but never
compared to the run date, so a five-month-old regime read tilted a 12-month
forward distribution.
"""
from __future__ import annotations

from app.engines.analyst_tools import MACRO_SOURCE_MAX_AGE_DAYS, _macro_source_is_stale


def test_stale_macro_source_is_flagged():
    assert _macro_source_is_stale("2026-03-18") is True   # the audited run's source


def test_fresh_macro_source_is_not_flagged():
    from datetime import datetime, timezone, timedelta
    recent = (datetime.now(timezone.utc) - timedelta(days=5)).strftime("%Y-%m-%d")
    assert _macro_source_is_stale(recent) is False


def test_boundary_is_the_declared_threshold():
    from datetime import datetime, timezone, timedelta
    inside = (datetime.now(timezone.utc) - timedelta(days=MACRO_SOURCE_MAX_AGE_DAYS - 1)).strftime("%Y-%m-%d")
    outside = (datetime.now(timezone.utc) - timedelta(days=MACRO_SOURCE_MAX_AGE_DAYS + 1)).strftime("%Y-%m-%d")
    assert _macro_source_is_stale(inside) is False
    assert _macro_source_is_stale(outside) is True


def test_unknowable_age_is_none_not_false():
    """None must be distinguishable from 'fresh' — an unparseable date is not
    evidence of freshness."""
    assert _macro_source_is_stale(None) is None
    assert _macro_source_is_stale("") is None
    assert _macro_source_is_stale("not-a-date") is None
    assert _macro_source_is_stale(12345) is None


def test_timestamps_with_a_time_component_still_parse():
    assert _macro_source_is_stale("2026-03-18T09:30:00+00:00") is True


def test_the_dcf_is_no_longer_zero_weighted_for_disagreeing():
    """The market-proximity gate: our DCF's weight went to 0.0 exactly when it
    sat outside 0.4x-2.5x of price — i.e. it counted for nothing in the one
    case a second opinion exists for."""
    import inspect
    from app.engines import analyst_tools
    src = inspect.getsource(analyst_tools)
    assert "0.4 <= (_dcf_ratio or 1.0) <= 2.5" not in src, \
        "the market-proximity DCF gate is back"
