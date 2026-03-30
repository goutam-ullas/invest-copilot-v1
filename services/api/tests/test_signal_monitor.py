"""Tests for the signal degradation monitor engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.signal_monitor import (
    run_signal_monitor,
    fetch_recent_alerts,
    _compute_engine_metrics,
    _load_baselines,
    _save_baselines,
    _record_alert,
    MONITORED_ENGINES,
)


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.signal_monitor.get_engine", lambda: eng)
    return eng


def _seed_forensic_signals(conn, count=10, beneish_base=-2.5):
    """Seed forensic_signals with known data."""
    for i in range(count):
        conn.execute(text("""
            INSERT INTO forensic_signals (symbol, region, run_ts, beneish_m, piotroski_f, accruals_ratio)
            VALUES (:sym, 'us', datetime('now', :offset), :bm, :pf, :ar)
        """), {
            "sym": f"SYM{i:03d}",
            "offset": f"-{i} days",
            "bm": beneish_base + (i * 0.1),
            "pf": 5 + (i % 5),
            "ar": 0.03 + (i * 0.005),
        })
    conn.commit()


# ---------- Unit tests ----------

def test_monitored_engines_config():
    """All monitored engines have required config keys."""
    for name, config in MONITORED_ENGINES.items():
        assert "table" in config, f"{name} missing 'table'"
        assert "value_columns" in config, f"{name} missing 'value_columns'"
        assert "freshness_window_days" in config, f"{name} missing 'freshness_window_days'"
        assert len(config["value_columns"]) > 0, f"{name} has empty value_columns"


def test_compute_metrics_empty_table(db_engine):
    """Metrics on empty table should return coverage 0."""
    with db_engine.connect() as conn:
        metrics = _compute_engine_metrics(conn, "forensic_signals",
                                          MONITORED_ENGINES["forensic_signals"])
    # Empty table → all zeros
    for k, v in metrics.items():
        assert v == 0.0, f"{k} should be 0.0 for empty table"


def test_compute_metrics_with_data(db_engine):
    """Metrics should be populated when data exists."""
    with db_engine.connect() as conn:
        _seed_forensic_signals(conn)
        metrics = _compute_engine_metrics(conn, "forensic_signals",
                                          MONITORED_ENGINES["forensic_signals"])

    assert "beneish_m_coverage_rate" in metrics
    assert metrics["beneish_m_coverage_rate"] == 1.0  # All rows have beneish_m
    assert "beneish_m_mean" in metrics
    assert "beneish_m_std" in metrics
    assert metrics["beneish_m_std"] > 0  # Should have variance


def test_save_and_load_baselines(db_engine):
    """Baselines round-trip correctly."""
    with db_engine.connect() as conn:
        metrics = {"beneish_m_mean": -2.5, "beneish_m_std": 0.3}
        _save_baselines(conn, "forensic_signals", metrics)
        conn.commit()

        loaded = _load_baselines(conn, "forensic_signals")
        assert loaded["beneish_m_mean"] == -2.5
        assert loaded["beneish_m_std"] == 0.3


def test_save_baselines_upsert(db_engine):
    """Saving baselines twice should update, not duplicate."""
    with db_engine.connect() as conn:
        _save_baselines(conn, "forensic_signals", {"metric_a": 1.0})
        conn.commit()
        _save_baselines(conn, "forensic_signals", {"metric_a": 2.0})
        conn.commit()

        loaded = _load_baselines(conn, "forensic_signals")
        assert loaded["metric_a"] == 2.0


def test_record_and_fetch_alerts(db_engine):
    """Alerts can be recorded and fetched."""
    with db_engine.connect() as conn:
        _record_alert(conn, "forensic_signals", "beneish_m_mean",
                       expected=-2.5, actual=-1.0, deviation_std=3.5)
        conn.commit()

    alerts = fetch_recent_alerts(limit=10)
    assert len(alerts) == 1
    assert alerts[0]["engine_name"] == "forensic_signals"
    assert alerts[0]["deviation_std"] == 3.5


# ---------- Integration tests ----------

def test_run_signal_monitor_first_run(db_engine):
    """First run should initialize baselines, no alerts."""
    with db_engine.connect() as conn:
        _seed_forensic_signals(conn)

    result = run_signal_monitor()
    assert result["ok"] is True
    assert result["alerts"] == []
    assert result["engines_checked"] >= 1


def test_run_signal_monitor_stable_data(db_engine):
    """Stable data across runs should produce no alerts."""
    with db_engine.connect() as conn:
        _seed_forensic_signals(conn)

    # First run: initialize baselines
    result1 = run_signal_monitor()
    assert result1["ok"] is True

    # Second run: same data, should be stable
    result2 = run_signal_monitor()
    assert result2["ok"] is True
    assert result2["alerts"] == []


def test_run_signal_monitor_disabled(db_engine, monkeypatch):
    """Monitor should skip gracefully when disabled."""
    monkeypatch.setattr("app.engines.signal_monitor.SIGNAL_MONITOR_ENABLED", False)
    result = run_signal_monitor()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_run_signal_monitor_empty_tables(db_engine):
    """Should handle empty tables without crashing."""
    result = run_signal_monitor()
    assert result["ok"] is True


def test_fetch_recent_alerts_empty(db_engine):
    """Should return empty list when no alerts."""
    alerts = fetch_recent_alerts()
    assert alerts == []
