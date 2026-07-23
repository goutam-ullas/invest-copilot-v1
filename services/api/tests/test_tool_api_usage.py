import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import tool_api_usage as tau


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    return eng


@pytest.fixture
def wired(db_engine, monkeypatch):
    """Telemetry ON + engine pointed at the temp DB."""
    monkeypatch.setattr(tau, "get_engine", lambda: db_engine)
    monkeypatch.setattr(tau, "TELEMETRY_ENABLED", True)
    return db_engine


def test_table_exists(db_engine):
    with db_engine.connect() as conn:
        conn.execute(text("SELECT COUNT(*) FROM tool_api_usage")).scalar()


def test_record_call_noop_when_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(tau, "get_engine", lambda: db_engine)
    monkeypatch.setattr(tau, "TELEMETRY_ENABLED", False)
    r = tau.record_call("u1", "get_verdict")
    assert r["ok"] is True and r["skipped"] is True
    assert tau.day_count("u1") == 0


def test_record_call_upserts_and_accumulates(wired):
    tau.record_call("u1", "get_verdict", ok=True, duration_ms=100, auth_mode="api_key")
    tau.record_call("u1", "get_verdict", ok=False, duration_ms=300, auth_mode="api_key")
    tau.record_call("u1", "screen", ok=True, duration_ms=50, auth_mode="api_key")

    assert tau.day_count("u1") == 3

    with wired.connect() as conn:
        row = conn.execute(text(
            "SELECT call_count, error_count, duration_ms_total FROM tool_api_usage "
            "WHERE user_id='u1' AND tool='get_verdict'"
        )).fetchone()
    # Two calls collapsed onto ONE rollup row (the bounded-growth property).
    assert row[0] == 2
    assert row[1] == 1
    assert row[2] == 400


def test_day_count_is_per_user(wired):
    tau.record_call("u1", "screen")
    tau.record_call("u2", "screen")
    tau.record_call("u2", "screen")
    assert tau.day_count("u1") == 1
    assert tau.day_count("u2") == 2


def test_check_quota_pro_unlimited_by_default(wired, monkeypatch):
    monkeypatch.setattr(tau, "PRO_DAILY_LIMIT", 0)
    for _ in range(5):
        tau.record_call("pro1", "screen")
    q = tau.check_quota("pro1", is_pro=True)
    assert q["allowed"] is True and q["limit"] == 0 and q["tier"] == "pro"


def test_check_quota_dev_tier_caps(wired, monkeypatch):
    monkeypatch.setattr(tau, "DEV_DAILY_LIMIT", 3)
    for _ in range(2):
        tau.record_call("dev1", "screen")
    q = tau.check_quota("dev1", is_pro=False)
    assert q["allowed"] is True and q["count"] == 2 and q["limit"] == 3

    tau.record_call("dev1", "screen")
    q = tau.check_quota("dev1", is_pro=False)
    assert q["allowed"] is False and q["count"] == 3 and q["tier"] == "dev"


def test_check_quota_fails_open_on_db_error(monkeypatch):
    def boom():
        raise RuntimeError("db down")
    monkeypatch.setattr(tau, "get_engine", boom)
    monkeypatch.setattr(tau, "DEV_DAILY_LIMIT", 1)
    # day_count swallows the error and returns 0 → caller is admitted.
    assert tau.check_quota("dev1", is_pro=False)["allowed"] is True


def test_record_call_never_raises_on_db_error(monkeypatch):
    def boom():
        raise RuntimeError("db down")
    monkeypatch.setattr(tau, "get_engine", boom)
    monkeypatch.setattr(tau, "TELEMETRY_ENABLED", True)
    r = tau.record_call("u1", "screen")
    assert r["ok"] is False


def test_usage_summary_shape(wired):
    tau.record_call("u1", "get_verdict", ok=True, duration_ms=100)
    tau.record_call("u1", "get_verdict", ok=True, duration_ms=200)
    tau.record_call("u1", "screen", ok=False, duration_ms=60)

    s = tau.usage_summary("u1", days=7)
    assert s["ok"] is True
    assert s["total_calls"] == 3
    assert s["total_errors"] == 1
    assert s["avg_duration_ms"] == 120.0
    assert s["active_days"] == 1
    assert s["by_tool"][0]["tool"] == "get_verdict"   # sorted by call volume
    assert s["by_tool"][0]["calls"] == 2
    assert s["by_day"][0]["calls"] == 3


def test_usage_summary_empty_user(wired):
    s = tau.usage_summary("nobody", days=30)
    assert s["ok"] is True and s["total_calls"] == 0 and s["avg_duration_ms"] is None


def test_platform_summary(wired):
    tau.record_call("u1", "screen")
    tau.record_call("u2", "screen")
    tau.record_call("u2", "get_verdict")

    p = tau.platform_summary(days=30)
    assert p["ok"] is True
    assert p["total_calls"] == 3
    assert p["unique_callers"] == 2
    assert p["top_tools"][0]["tool"] == "screen"
    assert p["top_tools"][0]["callers"] == 2
