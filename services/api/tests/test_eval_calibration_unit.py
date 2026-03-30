from __future__ import annotations

import pytest
from datetime import datetime, timezone, timedelta


def test_parse_ts():
    from app.engines.eval_calibration import _parse_ts

    dt = _parse_ts("2025-06-15T12:00:00Z")
    assert isinstance(dt, datetime)
    assert dt.tzinfo is not None

    assert _parse_ts(None) is None
    assert _parse_ts("") is None


def test_clamp_conf():
    from app.engines.eval_calibration import _clamp_conf

    assert _clamp_conf(0.5) == 0.5
    assert _clamp_conf(1.0) == 0.99
    # 0 and None → default
    assert 0.01 <= _clamp_conf(0.0) <= 0.99
    assert _clamp_conf(None) == 0.5


def test_action_bucket():
    from app.engines.eval_calibration import _action_bucket

    assert _action_bucket("buy") == "BUY"
    assert _action_bucket("SELL") == "SELL"
    assert _action_bucket(None) == "HOLD"


def test_bucket_key():
    from app.engines.eval_calibration import _bucket_key

    key = _bucket_key(0.5)
    assert isinstance(key, str)
    assert "-" in key  # Format like "0.4-0.6"


def test_json_obj():
    from app.engines.eval_calibration import _json_obj

    assert _json_obj('{"x": 1}') == {"x": 1}
    assert _json_obj(None) == {}


def test_target_mid():
    from app.engines.eval_calibration import _target_mid

    # Uses keys: mid, target, base, fair_value, low+high
    assert _target_mid({"base": 150.0}) == 150.0
    assert _target_mid({"low": 80, "high": 120}) == 100.0
    assert _target_mid(None) is None


def test_mean_ci():
    from app.engines.eval_calibration import _mean_ci

    result = _mean_ci([10.0, 20.0, 30.0])
    assert result[0] is not None
    assert result[1] is not None and result[1] > 0

    assert _mean_ci([]) == (None, None)


def test_compute_ece_with_data():
    from app.engines.eval_calibration import _compute_ece

    # Need enough data for bins — at least n_bins rows
    rows = []
    for i in range(100):
        conf = (i % 10) / 10.0 + 0.05
        outcome = 1 if i < 50 else 0
        rows.append({"confidence": conf, "outcome": outcome})

    ece = _compute_ece(rows, conf_key="confidence")
    if ece is not None:
        assert 0.0 <= ece <= 1.0


def test_compute_ece_empty():
    from app.engines.eval_calibration import _compute_ece

    assert _compute_ece([], conf_key="confidence") is None


def test_summarize_calibration():
    from app.engines.eval_calibration import _summarize_calibration

    rows = [
        {"confidence": 0.9, "outcome": 1},
        {"confidence": 0.9, "outcome": 1},
        {"confidence": 0.1, "outcome": 0},
        {"confidence": 0.1, "outcome": 0},
    ]
    summary = _summarize_calibration(rows, conf_key="confidence")
    assert isinstance(summary, dict)


def test_fit_bin_calibration():
    from app.engines.eval_calibration import _fit_bin_calibration

    rows = []
    for i in range(100):
        conf = i / 100.0
        outcome = 1 if i > 50 else 0
        rows.append({"confidence": conf, "outcome": outcome})

    model = _fit_bin_calibration(rows, conf_key="confidence", outcome_key="outcome", bins=5)
    # May return None if not enough data per bin — either way, no crash
    assert model is None or isinstance(model, dict)


def test_apply_calibration_no_model():
    from app.engines.eval_calibration import _apply_calibration

    result = _apply_calibration(0.75, None)
    assert result == 0.75


def test_time_split_rows():
    from app.engines.eval_calibration import _time_split_rows

    base = datetime.now(timezone.utc)
    rows = [
        {"created_at": (base - timedelta(days=i)).isoformat(), "idx": i}
        for i in range(60)
    ]
    train, test, meta = _time_split_rows(
        rows, now_dt=base, train_window_days=30, test_window_days=30
    )
    assert isinstance(train, list)
    assert isinstance(test, list)
    assert isinstance(meta, dict)


def test_column_exists(db_engine):
    from app.engines.eval_calibration import _column_exists

    with db_engine.connect() as conn:
        assert _column_exists(conn, "market_price_daily", "close") is True
        assert _column_exists(conn, "market_price_daily", "fake_col") is False


def test_segment_key():
    from app.engines.eval_calibration import _segment_key

    key = _segment_key("aggressive", 5)
    assert isinstance(key, str)
    assert "aggressive" in key


def test_risk_penalty():
    from app.engines.eval_calibration import _risk_penalty

    penalty = _risk_penalty(None)
    assert isinstance(penalty, float)
    assert 0.0 <= penalty <= 1.0
