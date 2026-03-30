from __future__ import annotations

import pytest
from datetime import datetime, timezone, timedelta


def test_parse_ts_iso():
    from app.engines.eval_recommendation import _parse_ts

    dt = _parse_ts("2025-01-15T10:30:00+00:00")
    assert isinstance(dt, datetime)
    assert dt.tzinfo is not None

    assert _parse_ts(None) is None
    assert _parse_ts("") is None
    assert _parse_ts("garbage") is None


def test_parse_ts_datetime_passthrough():
    from app.engines.eval_recommendation import _parse_ts

    now = datetime.now(timezone.utc)
    assert _parse_ts(now) == now


def test_horizon_bucket():
    from app.engines.eval_recommendation import _horizon_bucket

    assert _horizon_bucket(1) == "short"
    assert _horizon_bucket(3) == "medium"
    assert _horizon_bucket(5) == "long"
    assert _horizon_bucket(10) == "long"
    # None → "unknown"
    result = _horizon_bucket(None)
    assert isinstance(result, str)


def test_horizon_days():
    from app.engines.eval_recommendation import _horizon_days

    assert _horizon_days(1) == 21
    assert isinstance(_horizon_days(None), int)


def test_segment_key():
    from app.engines.eval_recommendation import _segment_key

    key = _segment_key("conservative", 1)
    assert "conservative" in key
    assert isinstance(key, str)


def test_clamp_conf():
    from app.engines.eval_recommendation import _clamp_conf

    assert _clamp_conf(0.5) == 0.5
    assert _clamp_conf(1.0) == 0.99
    # 0.0 and None both map to default (0.5)
    assert _clamp_conf(None) == 0.5
    assert 0.01 <= _clamp_conf(0.0) <= 0.99


def test_unit_interval():
    from app.engines.eval_recommendation import _unit_interval

    assert _unit_interval(0.5) == 0.5
    assert _unit_interval(1.5) == 1.0
    assert _unit_interval(-0.5) == 0.0
    assert _unit_interval(None) == 0.5


def test_pct_or_unit():
    from app.engines.eval_recommendation import _pct_or_unit

    assert 0.0 <= _pct_or_unit(0.5) <= 1.0
    assert 0.0 <= _pct_or_unit(50) <= 1.0
    assert _pct_or_unit(None) == 0.5


def test_action_bucket():
    from app.engines.eval_recommendation import _action_bucket

    assert _action_bucket("buy") == "BUY"
    assert _action_bucket("SELL") == "SELL"
    assert _action_bucket("hold") == "HOLD"
    assert _action_bucket(None) == "HOLD"


def test_json_obj():
    from app.engines.eval_recommendation import _json_obj

    assert _json_obj('{"a": 1}') == {"a": 1}
    assert _json_obj({"b": 2}) == {"b": 2}
    assert _json_obj(None) == {}
    assert _json_obj("not json") == {}


def test_target_mid():
    from app.engines.eval_recommendation import _target_mid

    # Uses keys: mid, target, base, fair_value, price, value, or low+high
    assert _target_mid({"base": 150.0}) == 150.0
    assert _target_mid({"low": 100, "high": 200}) == 150.0
    assert _target_mid({"mid": 175.0}) == 175.0
    assert _target_mid(None) is None
    assert _target_mid({}) is None


def test_status_score():
    from app.engines.eval_recommendation import _status_score

    approved = _status_score("approved")
    draft = _status_score("draft")
    rejected = _status_score("rejected")
    assert approved >= draft >= rejected


def test_mean_ci_basic():
    from app.engines.eval_recommendation import _mean_ci

    vals = [1.0, 2.0, 3.0, 4.0, 5.0]
    result = _mean_ci(vals)
    assert result[0] is not None  # mean or lower bound
    assert result[1] is not None  # ci width
    assert result[1] > 0

    assert _mean_ci([]) == (None, None)


def test_wilson_ci():
    from app.engines.eval_recommendation import _wilson_ci

    low, high = _wilson_ci(7, 10)
    assert low is not None and high is not None
    assert 0 < low < high < 1

    assert _wilson_ci(0, 0) == (None, None)


def test_first_close_on_or_after():
    from app.engines.eval_recommendation import _first_close_on_or_after

    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    points = [
        (base - timedelta(days=1), 99.0),
        (base, 100.0),
        (base + timedelta(days=1), 101.0),
    ]
    result = _first_close_on_or_after(points, base)
    assert result is not None
    assert result[1] == 100.0

    future = base + timedelta(days=100)
    assert _first_close_on_or_after(points, future) is None


def test_last_close_on_or_before():
    from app.engines.eval_recommendation import _last_close_on_or_before

    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    points = [
        (base - timedelta(days=2), 98.0),
        (base - timedelta(days=1), 99.0),
        (base, 100.0),
        (base + timedelta(days=1), 101.0),
    ]
    result = _last_close_on_or_before(points, base)
    assert result is not None
    assert result[1] == 100.0


def test_decision_return():
    from app.engines.eval_recommendation import _decision_return

    # BUY with positive return → positive
    dr_buy = _decision_return("BUY", 0.15, hold_band=0.02)
    assert dr_buy is not None and dr_buy > 0

    # SELL with positive return → negative
    dr_sell = _decision_return("SELL", 0.15, hold_band=0.02)
    assert dr_sell is not None and dr_sell < 0

    assert _decision_return("BUY", None, hold_band=0.02) is None


def test_column_exists(db_engine):
    from app.engines.eval_recommendation import _column_exists

    with db_engine.connect() as conn:
        assert _column_exists(conn, "market_price_daily", "close") is True
        assert _column_exists(conn, "market_price_daily", "nonexistent_col") is False
        assert _column_exists(conn, "nonexistent_table", "col") is False


def test_risk_penalty():
    from app.engines.eval_recommendation import _risk_penalty

    # No data → default penalty
    penalty_none = _risk_penalty(None)
    assert isinstance(penalty_none, float)
    assert 0.0 <= penalty_none <= 1.0

    # Empty dict → same default
    penalty_empty = _risk_penalty("{}")
    assert penalty_empty == penalty_none
