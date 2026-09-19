from __future__ import annotations

import json

from sqlalchemy import create_engine, text

from app.engines.drivers import forecast_ledger as FL


def _read() -> dict:
    return {
        "ok": True,
        "symbol": "ACME",
        "structure": {"version": 3},
        "drivers": {
            "revenue_growth": {
                "label": "Revenue growth",
                "unit": "pct",
                "kind": "growth",
                "reported": {"value": 0.10, "period_end": "2026-06-30"},
                "trend": {"path": [0.12, 0.10], "basis": "faded from latest print"},
                "consensus": {"path": [0.11], "basis": "street revenue estimates"},
                "price_implied": {"value": 0.16, "price_at": 100.0, "basis": "single-driver solve"},
                "evidence_implied": {"lean": "higher", "n": 2},
            }
        },
        "sensitivities": [{"driver_id": "revenue_growth", "span_pct": 0.30}],
        "evidence": {
            "revenue_growth": {
                "lean": "higher",
                "basis": "2 claims",
                "for": 2,
                "against": 0,
                "claims": [{"claim_id": "c1", "source": "transcript", "tier": 1, "polarity": "higher"}],
            }
        },
        "audit": {
            "gate": {"status": "pass", "blockers": [], "warnings": []},
            "polish": {"grade": "showcase"},
            "checks": {
                "analysis_usefulness": {
                    "evaluated": True,
                    "top_driver_id": "revenue_growth",
                    "top_driver_share": 1.0,
                    "top_decision_driver": {
                        "front_surface": True,
                        "support_surface": True,
                        "evidence": True,
                        "scenario": True,
                        "watch": True,
                        "case": True,
                        "price_needs_summary": True,
                    },
                }
            },
            "flags": [],
        },
        "coverage": {"share_with_4_quarterly": 1.0},
    }


def _read_needing_operator_attention() -> dict:
    read = _read()
    read["symbol"] = "UBER"
    read["structure"]["version"] = 5
    read["audit"] = {
        "flags": [{"code": "kernel_gap", "severity": "high", "text": "x"}],
        "n_high": 1,
        "n_medium": 1,
        "audited_at": "2026-09-17T10:00:00+00:00",
        "gate": {
            "status": "degraded",
            "checked_at": "2026-09-17T10:00:00+00:00",
            "warnings": [{
                "code": "kernel_gap_unexplained",
                "text": "At trend the model price is far from spot while revenue is near consensus.",
                "root_cause": "valuation_kernel_discounting_or_cash_conversion_gap",
                "repair": "bridge WACC, terminal multiple, cash conversion, tax, dilution, and margin bridge inputs",
            }],
        },
        "repair": {
            "ok": True,
            "changed": False,
            "actions": [{
                "kind": "refresh_driver_kpis",
                "after": {
                    "transcript_stats": {"errors": [{
                        "provider": "Financial Modeling Prep",
                        "source": "transcript",
                        "status_code": 402,
                        "endpoint": "earning-call-transcript",
                        "message": "Premium Query Parameter; FMP Ultimate transcript access required.",
                    }]},
                },
            }],
            "unfixed": [{
                "code": "kernel_gap_unexplained",
                "repair_status": "kernel_reconciliation_required",
            }],
        },
    }
    return read


def test_forecast_ledger_records_idempotent_rows_and_benchmark_status(tmp_path):
    from app.migrations.runner import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        assert FL.record_read_forecasts(conn, _read(), issued_on="2026-09-17") == 4
        assert FL.record_read_forecasts(conn, _read(), issued_on="2026-09-17") == 0
        rows = conn.execute(text("""
            SELECT forecast_type, source, horizon_idx, value, status, evidence_json
            FROM analysis_forecast_ledger
            WHERE symbol = 'ACME'
            ORDER BY forecast_type, source, horizon_idx
        """)).fetchall()

    assert len(rows) == 4
    assert ("consensus_benchmark", "consensus", 1, 0.11, "benchmark") == rows[0][:5]
    price_row = [r for r in rows if r[0] == "price_requirement"][0]
    evidence = json.loads(price_row[5])
    assert evidence["lean"] == "higher"
    assert evidence["claims"][0]["claim_id"] == "c1"


def test_forecast_ledger_scores_next_print_only_after_prior_period(tmp_path):
    from app.migrations.runner import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        FL.record_read_forecasts(conn, _read(), issued_on="2026-09-17")
        with conn.begin_nested():
            conn.execute(text("""
                INSERT INTO driver_kpi_observations
                  (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                VALUES
                  ('ACME', 'us', 'revenue_growth', '2026-06-30', 'quarterly', 0.10, 'pct', 'filing', 'same', 'same print'),
                  ('ACME', 'us', 'revenue_growth', '2026-09-30', 'quarterly', 0.18, 'pct', 'filing', 'next', 'next print')
            """))
        conn.commit()
        assert FL.score_symbol_forecasts(conn, "ACME") == 2
        rows = conn.execute(text("""
            SELECT forecast_type, status, outcome, actual_value, actual_period, error_value
            FROM analysis_forecast_ledger
            WHERE symbol = 'ACME' AND source != 'consensus'
            ORDER BY forecast_type, horizon_idx
        """)).fetchall()

    resolved = {(r[0], r[1], r[2], r[3], r[4]) for r in rows if r[1] == "resolved"}
    assert ("driver_trend_forecast", "resolved", "above", 0.18, "2026-09-30") in resolved
    assert ("price_requirement", "resolved", "above", 0.18, "2026-09-30") in resolved
    assert any(r[0] == "driver_trend_forecast" and r[1] == "pending" for r in rows)


def test_score_pending_forecasts_sweeps_symbols_and_reports_accuracy(tmp_path):
    from app.migrations.runner import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        FL.record_read_forecasts(conn, _read(), issued_on="2026-09-17")
        other = _read()
        other["symbol"] = "BETA"
        other["drivers"]["revenue_growth"]["trend"]["path"] = [0.20]
        other["drivers"]["revenue_growth"]["price_implied"]["value"] = 0.19
        FL.record_read_forecasts(conn, other, issued_on="2026-09-17")
        with conn.begin_nested():
            conn.execute(text("""
                INSERT INTO driver_kpi_observations
                  (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                VALUES
                  ('ACME', 'us', 'revenue_growth', '2026-09-30', 'quarterly', 0.18, 'pct', 'filing', 'acme-q', 'next'),
                  ('BETA', 'us', 'revenue_growth', '2026-09-30', 'quarterly', 0.17, 'pct', 'filing', 'beta-q', 'next')
            """))
        conn.commit()

        out = FL.score_pending_forecasts(conn, region="us")
        report = FL.accuracy_report(conn, region="us", min_sample=1)

    assert out["ok"] is True
    assert out["symbols_checked"] == 2
    assert out["resolved"] == 4
    assert out["by_symbol"] == {"ACME": 2, "BETA": 2}
    assert report["ok"] is True
    assert report["resolved"] == 4
    trend = [r for r in report["by_forecast"] if r["forecast_type"] == "driver_trend_forecast"][0]
    assert trend["n"] == 2
    assert trend["sufficient_sample"] is True
    assert trend["mae"] == 0.045
    assert report["largest_driver_errors"][0]["driver_id"] == "revenue_growth"


def test_historical_replay_backfills_resolved_trend_rows(tmp_path):
    from app.migrations.runner import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        with conn.begin_nested():
            for pe, value in (
                ("2025-03-31", 0.10),
                ("2025-06-30", 0.12),
                ("2025-09-30", 0.13),
                ("2025-12-31", 0.14),
                ("2026-03-31", 0.16),
            ):
                conn.execute(text("""
                    INSERT INTO driver_kpi_observations
                      (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                    VALUES
                      ('ACME', 'us', 'revenue_growth', :pe, 'quarterly', :value, 'pct', 'filing', :pe, 'print')
                """), {"pe": pe, "value": value})
        conn.commit()

        dry = FL.run_historical_replay(conn, region="us", symbols=["ACME"], min_prior=3, persist=False)
        out = FL.run_historical_replay(conn, region="us", symbols=["ACME"], min_prior=3, persist=True, accuracy_min_sample=1)
        repeat = FL.run_historical_replay(conn, region="us", symbols=["ACME"], min_prior=3, persist=True, accuracy_min_sample=1)
        rows = conn.execute(text("""
            SELECT surface, status, forecast_type, source, COUNT(*)
            FROM analysis_forecast_ledger
            WHERE symbol = 'ACME'
            GROUP BY surface, status, forecast_type, source
        """)).fetchall()

    assert dry["generated"] == 2 and dry["inserted"] == 0
    assert out["generated"] == 2 and out["inserted"] == 2
    assert repeat["generated"] == 2 and repeat["inserted"] == 0
    assert rows == [("driver_history_replay", "resolved", "driver_trend_forecast", "trend", 2)]
    assert out["accuracy"]["resolved"] == 2


def test_provider_integrity_report_detects_same_period_conflicts(tmp_path):
    from app.migrations.runner import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        with conn.begin_nested():
            conn.execute(text("""
                INSERT INTO driver_kpi_observations
                  (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                VALUES
                  ('ACME', 'us', 'revenue_growth', '2026-03-31', 'quarterly', 0.10, 'pct', 'fmp', 'fmp-row', 'fmp'),
                  ('ACME', 'us', 'revenue_growth', '2026-03-31', 'quarterly', 0.20, 'pct', 'xbrl', 'xbrl-row', 'xbrl')
            """))
        conn.commit()
        out = FL.provider_integrity_report(conn, region="us", symbols=["ACME"])

    assert out["ok"] is False
    assert out["conflict_count"] == 1
    assert out["conflicts"][0]["driver_id"] == "revenue_growth"
    assert out["conflicts"][0]["low"]["source"] == "fmp"
    assert out["conflicts"][0]["high"]["source"] == "xbrl"


def test_quality_baseline_persists_snapshot(tmp_path):
    from app.migrations.runner import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    baseline = FL.build_quality_baseline([_read()], scope="demo_portfolio")
    with eng.connect() as conn:
        run_id = FL.persist_quality_baseline(conn, baseline)
        stored = conn.execute(text("SELECT run_id, metrics_json FROM analysis_quality_baselines")).fetchone()

    assert run_id
    assert stored[0] == run_id
    metrics = json.loads(stored[1])
    assert metrics["gate"]["pass"] == 1
    assert metrics["polish"]["showcase"] == 1


def test_quality_baseline_rolls_up_operator_attention():
    baseline = FL.build_quality_baseline([_read(), _read_needing_operator_attention()], scope="demo_portfolio")
    metrics = baseline["metrics"]
    rows = {r["symbol"]: r for r in baseline["rows"]}

    assert metrics["operator_attention"]["symbols"] == 1
    assert metrics["operator_attention"]["status"] == {"manual_repair_required": 1}
    assert metrics["operator_attention"]["severity"] == {"high": 1}
    assert metrics["operator_attention"]["repair_statuses"] == {"kernel_reconciliation_required": 1}
    assert metrics["operator_attention"]["task_providers"]["Financial Modeling Prep"] == 1
    assert metrics["operator_attention"]["task_providers"]["Dawo valuation kernel"] == 1
    assert rows["ACME"]["operator_attention"] is None
    assert rows["UBER"]["operator_attention"]["codes"] == ["kernel_gap_unexplained"]


def test_quality_baseline_rolls_up_analysis_usefulness():
    degraded = _read()
    degraded["symbol"] = "BETA"
    degraded["audit"]["gate"] = {
        "status": "degraded",
        "blockers": [],
        "warnings": [
            {
                "code": "usefulness_missing_scenario",
                "driver_id": "revenue_growth",
                "text": "Revenue growth lacks a scenario surface.",
            }
        ],
    }
    degraded["audit"]["checks"]["analysis_usefulness"]["top_decision_driver"]["scenario"] = False

    baseline = FL.build_quality_baseline([_read(), degraded], scope="demo_portfolio")
    usefulness = baseline["metrics"]["analysis_usefulness"]
    rows = {r["symbol"]: r for r in baseline["rows"]}

    assert usefulness["evaluated"] == 2
    assert usefulness["status"] == {"degraded": 1, "pass": 1}
    assert usefulness["warning_codes"] == {"usefulness_missing_scenario": 1}
    assert usefulness["top_driver_visible_rate"] == 1.0
    assert usefulness["top_driver_scenario_rate"] == 0.5
    assert rows["BETA"]["usefulness"]["top_driver_scenario"] is False


def test_operator_attention_has_tasks_without_repair_object():
    read = _read_needing_operator_attention()
    read["audit"].pop("repair", None)
    baseline = FL.build_quality_baseline([read], scope="demo_portfolio")
    attention = baseline["rows"][0]["operator_attention"]

    assert attention["status"] == "readiness_attention_required"
    assert any(t["provider"] == "Dawo valuation kernel" for t in attention["operator_tasks"])
    assert baseline["metrics"]["operator_attention"]["task_providers"]["Dawo valuation kernel"] == 1


def test_operator_health_report_rolls_up_baseline_messages_and_provider_checks(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    from app.engines.drivers import operator_messages as OM

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(OM, "_send_operator_notification", lambda payload: False)
    monkeypatch.setattr(OM, "_send_operator_slack", lambda payload, gate, repair, dedup_key: False)
    monkeypatch.setattr(OM, "_send_operator_email", lambda payload, gate, repair, dedup_key: False)
    baseline = FL.build_quality_baseline([_read_needing_operator_attention()], scope="demo_portfolio")
    with eng.connect() as conn:
        FL.persist_quality_baseline(conn, baseline)
        OM.record(conn, "UBER", "us", 5, _read_needing_operator_attention()["audit"])
        out = FL.operator_health_report(conn, region="us", scope="demo_portfolio")

    assert out["ok"] is True
    assert out["degraded"][0]["symbol"] == "UBER"
    assert out["open_messages"][0]["symbol"] == "UBER"
    assert out["ledger"]["ok"] is True
    assert out["provider_integrity"]["ok"] is True


def test_run_quality_baseline_uses_ui_consult_path_and_persists(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    import app.db as db
    from app.engines.drivers import consultation
    from app.engines.drivers import operator_messages as OM

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    calls: list[tuple[str, bool]] = []
    monkeypatch.setattr(OM, "_send_operator_notification", lambda payload: False)
    monkeypatch.setattr(OM, "_send_operator_slack", lambda payload, gate, repair, dedup_key: False)
    monkeypatch.setattr(OM, "_send_operator_email", lambda payload, gate, repair, dedup_key: False)

    def fake_consult(symbol, region, *, conn=None, persist=True, _sanitize_audit=True, **_kw):  # noqa: ANN001
        calls.append((symbol, persist))
        read = _read()
        read["symbol"] = symbol
        return read

    monkeypatch.setattr(db, "get_engine", lambda: eng)
    monkeypatch.setattr(consultation, "consult", fake_consult)

    with eng.connect() as conn:
        OM.record(conn, "ACME", "us", 5, _read_needing_operator_attention()["audit"])

    out = FL.run_quality_baseline(["ACME"], scope="demo_portfolio", persist=True)
    with eng.connect() as conn:
        snapshots = conn.execute(text("SELECT COUNT(*) FROM analysis_quality_baselines")).scalar()
        open_messages = conn.execute(text("""
            SELECT COUNT(*)
            FROM driver_integrity_messages
            WHERE symbol = 'ACME' AND resolved_at IS NULL
        """)).scalar()

    assert out["ok"] is True
    assert out["run_id"]
    assert out["symbols"] == ["ACME"]
    assert calls == [("ACME", True)]
    assert snapshots == 1
    assert open_messages == 0


def test_run_quality_baseline_no_persist_skips_snapshot(tmp_path, monkeypatch):
    from app.migrations.runner import run_migrations
    import app.db as db
    from app.engines.drivers import consultation

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)

    monkeypatch.setattr(db, "get_engine", lambda: eng)
    monkeypatch.setattr(consultation, "consult", lambda symbol, region, **_kw: {**_read(), "symbol": symbol})

    out = FL.run_quality_baseline(["ACME"], persist=False)
    with eng.connect() as conn:
        snapshots = conn.execute(text("SELECT COUNT(*) FROM analysis_quality_baselines")).scalar()

    assert out["ok"] is True
    assert "run_id" not in out
    assert snapshots == 0


def test_analysis_quality_baseline_job_is_scheduled():
    import inspect
    from app.workers import scheduler

    src = inspect.getsource(scheduler.start_scheduler)
    assert "job_analysis_quality_baseline" in src
    assert 'id="analysis_quality_baseline"' in src


def test_analysis_forecast_resolution_job_is_scheduled():
    import inspect
    from app.workers import scheduler

    src = inspect.getsource(scheduler.start_scheduler)
    assert "job_analysis_forecast_resolution" in src
    assert 'id="analysis_forecast_resolution"' in src


def test_analysis_replay_backfill_job_is_scheduled():
    import inspect
    from app.workers import scheduler

    src = inspect.getsource(scheduler.start_scheduler)
    assert "job_analysis_replay_backfill" in src
    assert 'id="analysis_replay_backfill"' in src


def test_analysis_forecast_resolution_job_calls_shared_runner(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from app.migrations.runner import run_migrations
    import app.db as db
    from app.workers import scheduler

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    calls: list[dict] = []

    monkeypatch.setattr(scheduler, "settings", SimpleNamespace(
        ANALYSIS_FORECAST_RESOLUTION_ENABLED=True,
        ANALYSIS_FORECAST_RESOLUTION_MAX_SYMBOLS=17,
        ANALYSIS_FORECAST_ACCURACY_MIN_SAMPLE=3,
    ))
    monkeypatch.setattr(db, "get_engine", lambda: eng)

    from app.engines.drivers import forecast_ledger as ledger

    def fake_score(conn, **kwargs):  # noqa: ANN001
        calls.append({"fn": "score", **kwargs})
        return {"ok": True, "resolved": 2, "symbols_checked": 1, "ledger": {"ok": True}}

    def fake_report(conn, **kwargs):  # noqa: ANN001
        calls.append({"fn": "report", **kwargs})
        return {"ok": True, "resolved": 2, "by_forecast": [], "largest_driver_errors": []}

    monkeypatch.setattr(ledger, "score_pending_forecasts", fake_score)
    monkeypatch.setattr(ledger, "accuracy_report", fake_report)

    out = scheduler.job_analysis_forecast_resolution()

    assert out["ok"] is True
    assert calls == [
        {"fn": "score", "region": "us", "limit_symbols": 17},
        {"fn": "report", "region": "us", "min_sample": 3},
    ]


def test_analysis_replay_backfill_job_calls_shared_runner(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from app.migrations.runner import run_migrations
    import app.db as db
    from app.workers import scheduler

    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    calls: list[dict] = []

    monkeypatch.setattr(scheduler, "settings", SimpleNamespace(
        ANALYSIS_REPLAY_BACKFILL_ENABLED=True,
        ANALYSIS_REPLAY_BACKFILL_MAX_ROWS=123,
        ANALYSIS_REPLAY_BACKFILL_MIN_PRIOR=3,
        ANALYSIS_FORECAST_ACCURACY_MIN_SAMPLE=2,
        ANALYSIS_QUALITY_BASELINE_SYMBOLS="NVDA,UBER",
    ))
    monkeypatch.setattr(db, "get_engine", lambda: eng)

    from app.engines.drivers import forecast_ledger as ledger

    def fake_replay(conn, **kwargs):  # noqa: ANN001
        calls.append(kwargs)
        return {"ok": True, "generated": 5, "inserted": 4, "by_symbol": {"NVDA": 4}, "ledger": {"ok": True}}

    monkeypatch.setattr(ledger, "run_historical_replay", fake_replay)

    out = scheduler.job_analysis_replay_backfill()

    assert out["ok"] is True
    assert calls == [{
        "region": "us",
        "symbols": ["NVDA", "UBER"],
        "min_prior": 3,
        "max_rows": 123,
        "persist": True,
        "accuracy_min_sample": 2,
    }]


def test_analysis_forecast_resolution_job_respects_gate(monkeypatch):
    from types import SimpleNamespace

    from app.workers import scheduler

    monkeypatch.setattr(scheduler, "settings", SimpleNamespace(
        ANALYSIS_FORECAST_RESOLUTION_ENABLED=False,
    ))
    out = scheduler.job_analysis_forecast_resolution()
    assert out == {"ok": True, "skipped": True, "reason": "analysis_forecast_resolution_disabled"}


def test_analysis_quality_baseline_job_calls_shared_runner(monkeypatch):
    from types import SimpleNamespace

    from app.workers import scheduler
    from app.engines.drivers import forecast_ledger as ledger

    calls: list[dict] = []

    monkeypatch.setattr(scheduler, "settings", SimpleNamespace(
        ANALYSIS_QUALITY_BASELINE_ENABLED=True,
        ANALYSIS_QUALITY_BASELINE_SYMBOLS="NVDA,UBER",
        ANALYSIS_QUALITY_BASELINE_SCOPE="demo_portfolio",
        ANALYSIS_QUALITY_BASELINE_INCLUDE_TSM=False,
    ))

    def fake_run(symbols, **kwargs):  # noqa: ANN001
        calls.append({"symbols": symbols, **kwargs})
        return {"ok": True, "metrics": {"symbols": len(symbols), "gate": {"pass": len(symbols)}}}

    monkeypatch.setattr(ledger, "run_quality_baseline", fake_run)

    out = scheduler.job_analysis_quality_baseline()

    assert out["ok"] is True
    assert calls == [{
        "symbols": ["NVDA", "UBER"],
        "region": "us",
        "scope": "demo_portfolio",
        "include_tsm": False,
        "persist": True,
    }]


def test_analysis_quality_baseline_job_respects_gate(monkeypatch):
    from types import SimpleNamespace

    from app.workers import scheduler

    monkeypatch.setattr(scheduler, "settings", SimpleNamespace(
        ANALYSIS_QUALITY_BASELINE_ENABLED=False,
    ))
    out = scheduler.job_analysis_quality_baseline()
    assert out == {"ok": True, "skipped": True, "reason": "analysis_quality_baseline_disabled"}
