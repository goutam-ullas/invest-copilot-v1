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
            "flags": [],
        },
        "coverage": {"share_with_4_quarterly": 1.0},
    }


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
