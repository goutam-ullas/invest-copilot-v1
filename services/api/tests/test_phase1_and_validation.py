from __future__ import annotations

from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine, text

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


def test_recommendation_gate_integrity_uses_row_level_gate_results(monkeypatch, tmp_path):
    eng = _bootstrap_engine(monkeypatch, tmp_path)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")

    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO user_recommendations (
                  recommendation_id, run_id, user_id, region, symbol, action,
                  confidence, status, created_at, updated_at
                ) VALUES
                  ('rec-pass', 'run-partial', 'user-1', 'us', 'AAPL', 'BUY', 0.8, 'approved', :now, :now),
                  ('rec-fail', 'run-partial', 'user-1', 'us', 'TSLA', 'BUY', 0.2, 'rejected', :now, :now)
                """
            ),
            {"now": now},
        )
        conn.execute(
            text(
                """
                INSERT INTO recommendation_gate_audit (
                  audit_id, run_id, user_id, region, passed,
                  reasons_json, thresholds_json, metrics_json, created_at
                ) VALUES (
                  'audit-partial', 'run-partial', 'user-1', 'us', :passed,
                  :reasons_json, :thresholds_json, :metrics_json, :now
                )
                """
            ),
            {
                "passed": False,
                "reasons_json": research_factory_store.dumps_json({"failed_symbols": ["TSLA"]}),
                "thresholds_json": research_factory_store.dumps_json({}),
                "metrics_json": research_factory_store.dumps_json(
                    {
                        "total": 2,
                        "passed_count": 1,
                        "failed_count": 1,
                        "checks": [
                            {"recommendation_id": "rec-pass", "symbol": "AAPL", "passed": True},
                            {"recommendation_id": "rec-fail", "symbol": "TSLA", "passed": False},
                        ],
                    }
                ),
                "now": now,
            },
        )

    check = production_validation._check_recommendation_gate_integrity()
    assert check["passed"] is True
    assert check["details"]["ungated_approved"] == 0


def test_production_validation_uses_latest_snapshot_by_update_time(monkeypatch, tmp_path):
    eng = _bootstrap_engine(monkeypatch, tmp_path)
    monkeypatch.setattr(production_validation, "PHASE1_SOURCE_IDS", ("fred_api",))

    # Use dynamic timestamps so the test doesn't become stale as time passes.
    # fred_api threshold is 21 days; use 2h ago for the "newer_ok" row so it's always fresh.
    _now = datetime.now(timezone.utc)
    _recent = (_now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    _older = (_now - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S+00:00")

    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO external_source_snapshots (
                  snapshot_id, source_id, region, asof_ts, status, record_count,
                  payload_json, source_refs_json, freshness_score, error, created_at, updated_at
                ) VALUES (
                  :snapshot_id, :source_id, :region, :asof_ts, :status, :record_count,
                  :payload_json, :source_refs_json, :freshness_score, :error, :created_at, :updated_at
                )
                """
            ),
            {
                "snapshot_id": "older_error",
                "source_id": "fred_api",
                "region": "us",
                "asof_ts": _older,
                "status": "error",
                "record_count": 0,
                "payload_json": "{}",
                "source_refs_json": "[]",
                "freshness_score": 0.0,
                "error": "old_error",
                "created_at": _older,
                "updated_at": _older,
            },
        )
        conn.execute(
            text(
                """
                INSERT INTO external_source_snapshots (
                  snapshot_id, source_id, region, asof_ts, status, record_count,
                  payload_json, source_refs_json, freshness_score, error, created_at, updated_at
                ) VALUES (
                  :snapshot_id, :source_id, :region, :asof_ts, :status, :record_count,
                  :payload_json, :source_refs_json, :freshness_score, :error, :created_at, :updated_at
                )
                """
            ),
            {
                "snapshot_id": "newer_ok",
                "source_id": "fred_api",
                "region": "us",
                "asof_ts": _recent,
                "status": "ok_internal",
                "record_count": 10,
                "payload_json": "{}",
                "source_refs_json": "[]",
                "freshness_score": 80.0,
                "error": None,
                "created_at": _recent,
                "updated_at": _recent,
            },
        )

    check = production_validation._check_phase1_source_freshness(region="us")
    assert check["passed"] is True
    assert check["details"]["errored_sources"] == []


def test_production_validation_failed_run_sends_slack_alert(monkeypatch, tmp_path):
    _bootstrap_engine(monkeypatch, tmp_path)
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://example.invalid/webhook")

    calls: list[dict] = []

    class _SlackResp:
        status_code = 200

        def raise_for_status(self):
            return None

    def fake_post(url, json=None, timeout=None):  # noqa: ANN001
        calls.append({"url": url, "json": json, "timeout": timeout})
        return _SlackResp()

    monkeypatch.setattr(production_validation.requests, "post", fake_post)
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
        lambda region: {"check_name": "phase1_source_freshness", "severity": "blocker", "passed": False, "details": {"region": region}},
    )
    monkeypatch.setattr(
        production_validation,
        "_check_running_job_staleness",
        lambda: {"check_name": "running_job_staleness", "severity": "warning", "passed": True, "details": {}},
    )

    out = production_validation.run_production_validation(region="us", strict=True, run_scope="ops")
    assert out["ok"] is False
    assert len(calls) == 1
    assert "Production Validation FAILED" in str((calls[0].get("json") or {}).get("text") or "")
