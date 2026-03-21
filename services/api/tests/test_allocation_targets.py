import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.engines.allocation_targets import (
    set_allocation_target,
    get_allocation_targets,
    delete_allocation_target,
    set_allocation_targets_bulk,
    compute_drift,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def test_set_and_get_target(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.allocation_targets.get_engine", lambda: db_engine)
    result = set_allocation_target("user1", "sector", "Technology", 30.0)
    assert result["ok"] is True

    targets = get_allocation_targets("user1")
    assert len(targets) == 1
    assert targets[0]["target_type"] == "sector"
    assert targets[0]["target_key"] == "Technology"
    assert targets[0]["target_pct"] == 30.0


def test_upsert_target(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.allocation_targets.get_engine", lambda: db_engine)
    set_allocation_target("user1", "sector", "Technology", 30.0)
    set_allocation_target("user1", "sector", "Technology", 25.0)

    targets = get_allocation_targets("user1")
    assert len(targets) == 1
    assert targets[0]["target_pct"] == 25.0


def test_invalid_target_type(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.allocation_targets.get_engine", lambda: db_engine)
    result = set_allocation_target("user1", "invalid", "foo", 10.0)
    assert result["ok"] is False
    assert "Invalid" in result["error"]


def test_invalid_pct(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.allocation_targets.get_engine", lambda: db_engine)
    result = set_allocation_target("user1", "sector", "Tech", 150.0)
    assert result["ok"] is False


def test_delete_target(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.allocation_targets.get_engine", lambda: db_engine)
    set_allocation_target("user1", "sector", "Technology", 30.0)
    result = delete_allocation_target("user1", "sector", "Technology")
    assert result["ok"] is True
    assert len(get_allocation_targets("user1")) == 0


def test_bulk_set(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.allocation_targets.get_engine", lambda: db_engine)
    targets = [
        {"target_type": "sector", "target_key": "Technology", "target_pct": 30},
        {"target_type": "sector", "target_key": "Healthcare", "target_pct": 20},
        {"target_type": "asset_class", "target_key": "Equities", "target_pct": 80},
    ]
    result = set_allocation_targets_bulk("user1", targets)
    assert result["ok"] is True
    assert result["set_count"] == 3
    assert len(get_allocation_targets("user1")) == 3


def test_compute_drift_no_targets(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.allocation_targets.get_engine", lambda: db_engine)
    result = compute_drift("user1")
    assert result["ok"] is True
    assert result["drifts"] == []


def test_compute_drift_with_targets(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.allocation_targets.get_engine", lambda: db_engine)
    set_allocation_target("user1", "sector", "Technology", 30.0)

    # Mock _get_current_weights to return known values
    monkeypatch.setattr(
        "app.engines.allocation_targets._get_current_weights",
        lambda uid, aid=None: {"sector": {"Technology": 45.0}, "asset_class": {}, "geography": {}},
    )

    result = compute_drift("user1")
    assert result["ok"] is True
    assert len(result["drifts"]) == 1
    d = result["drifts"][0]
    assert d["target_key"] == "Technology"
    assert d["drift_pp"] == 15.0
    assert d["status"] == "significantly_drifted"


def test_compute_drift_on_target(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.allocation_targets.get_engine", lambda: db_engine)
    set_allocation_target("user1", "sector", "Technology", 30.0)

    monkeypatch.setattr(
        "app.engines.allocation_targets._get_current_weights",
        lambda uid, aid=None: {"sector": {"Technology": 31.0}, "asset_class": {}, "geography": {}},
    )

    result = compute_drift("user1")
    assert result["ok"] is True
    assert len(result["drifts"]) == 1
    assert result["drifts"][0]["status"] == "on_target"


def test_compute_drift_drifted(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.allocation_targets.get_engine", lambda: db_engine)
    set_allocation_target("user1", "sector", "Technology", 30.0)

    monkeypatch.setattr(
        "app.engines.allocation_targets._get_current_weights",
        lambda uid, aid=None: {"sector": {"Technology": 33.5}, "asset_class": {}, "geography": {}},
    )

    result = compute_drift("user1")
    assert result["ok"] is True
    assert result["drifts"][0]["status"] == "drifted"


def test_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.allocation_targets.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.allocation_targets.ALLOCATION_TARGETS_ENABLED", False)
    result = set_allocation_target("user1", "sector", "Tech", 10)
    assert result.get("skipped") is True
