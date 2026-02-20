from __future__ import annotations

from sqlalchemy import create_engine

from app.engines import phase1_sources, production_validation
from app.engines import research_factory_store
from app.migrations import runner as migration_runner


def _sqlite_engine(tmp_path):
    db_file = tmp_path / "phase1_validation.db"
    return create_engine(f"sqlite:///{db_file}", future=True, connect_args={"check_same_thread": False})


def _bootstrap_engine(monkeypatch, tmp_path):
    eng = _sqlite_engine(tmp_path)
    monkeypatch.setattr(migration_runner, "get_engine", lambda: eng)
    migration_runner.run_migrations(engine=eng)
    monkeypatch.setattr(phase1_sources, "get_engine", lambda: eng)
    monkeypatch.setattr(production_validation, "get_engine", lambda: eng)
    monkeypatch.setattr(research_factory_store, "get_engine", lambda: eng)
    return eng


def test_phase1_sources_refresh_persists_snapshots(monkeypatch, tmp_path):
    _bootstrap_engine(monkeypatch, tmp_path)

    def fake_collect(source_id: str, *, region: str, allow_external: bool):
        return {
            "source_id": source_id,
            "status": "ok_internal",
            "record_count": 7,
            "asof_ts": "2026-02-20T00:00:00+00:00",
            "payload": {"collector": "fake", "region": region, "allow_external": allow_external},
            "source_refs": [{"source": "test"}],
            "error": None,
        }

    monkeypatch.setattr(phase1_sources, "_collect_source", fake_collect)
    out = phase1_sources.run_phase1_sources_refresh(
        region="us",
        source_ids=["sec_ticker_map", "fed_h15"],
        allow_external=False,
        strict=True,
    )
    assert out["ok"] is True
    assert out["sources_processed"] == 2

    latest = phase1_sources.list_latest_phase1_snapshots(region="us")
    by_source = {str(r.get("source_id")): r for r in latest}
    assert "sec_ticker_map" in by_source
    assert "fed_h15" in by_source
    assert int(by_source["sec_ticker_map"]["record_count"]) == 7


def test_production_validation_run_and_latest(monkeypatch, tmp_path):
    _bootstrap_engine(monkeypatch, tmp_path)

    monkeypatch.setattr(
        production_validation,
        "_check_tenant_columns",
        lambda: {"check_name": "tenant_columns_present", "severity": "blocker", "passed": True, "details": {}},
    )
    monkeypatch.setattr(
        production_validation,
        "_check_tenant_value_integrity",
        lambda: {"check_name": "tenant_values_valid", "severity": "blocker", "passed": True, "details": {}},
    )
    monkeypatch.setattr(
        production_validation,
        "_check_tenant_constraints_present",
        lambda: {"check_name": "tenant_constraints_present", "severity": "blocker", "passed": True, "details": {}},
    )
    monkeypatch.setattr(
        production_validation,
        "_check_recommendation_gate_integrity",
        lambda: {"check_name": "recommendation_gate_integrity", "severity": "blocker", "passed": True, "details": {}},
    )
    monkeypatch.setattr(
        production_validation,
        "_check_phase1_source_freshness",
        lambda region: {"check_name": "phase1_source_freshness", "severity": "blocker", "passed": True, "details": {"region": region}},
    )
    monkeypatch.setattr(
        production_validation,
        "_check_running_job_staleness",
        lambda: {"check_name": "running_job_staleness", "severity": "warning", "passed": True, "details": {}},
    )

    out = production_validation.run_production_validation(region="us", strict=True, run_scope="ops")
    assert out["ok"] is True
    assert out["summary"]["passed"] is True

    latest = production_validation.get_latest_production_validation(region="us")
    assert latest is not None
    assert latest["validation_run_id"] == out["validation_run_id"]
    assert latest["summary_json"]["passed"] is True
    assert len(latest["findings"]) == 6
