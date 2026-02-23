from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, text

from app.engines import eval_calibration, eval_recommendation, research_factory_store
from app.migrations import runner as migration_runner


def _sqlite_engine(tmp_path):
    db_file = tmp_path / "eval_priority2.db"
    return create_engine(f"sqlite:///{db_file}", future=True, connect_args={"check_same_thread": False})


def _bootstrap(monkeypatch, tmp_path):
    eng = _sqlite_engine(tmp_path)
    monkeypatch.setattr(migration_runner, "get_engine", lambda: eng)
    migration_runner.run_migrations(engine=eng)
    monkeypatch.setattr(eval_recommendation, "get_engine", lambda: eng)
    monkeypatch.setattr(eval_calibration, "get_engine", lambda: eng)
    monkeypatch.setattr(research_factory_store, "get_engine", lambda: eng)
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS market_price_daily (
                  symbol TEXT NOT NULL,
                  region TEXT NOT NULL,
                  ts TEXT NOT NULL,
                  close DOUBLE PRECISION NOT NULL,
                  volume DOUBLE PRECISION,
                  source TEXT,
                  created_at TEXT,
                  updated_at TEXT,
                  PRIMARY KEY (symbol, region, ts)
                )
                """
            )
        )
    return eng


def _seed_eval_data(eng):
    now = datetime.now(timezone.utc)
    d60 = (now - timedelta(days=60)).isoformat()
    d40 = (now - timedelta(days=40)).isoformat()
    d20 = (now - timedelta(days=20)).isoformat()
    d10 = (now - timedelta(days=10)).isoformat()

    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO user_investment_policy (
                  user_id, region, risk_profile, horizon_years, goals_json, constraints_json, ips_json,
                  source, version, created_at, updated_at
                ) VALUES
                  ('u1','us','aggressive',5,'{}','{}','{}','test',1,:now,:now),
                  ('u2','us','moderate',1,'{}','{}','{}','test',1,:now,:now)
                """
            ),
            {"now": now.isoformat()},
        )

        rec_rows = [
            ("rec1", "run1", "u1", "AAA", "BUY", 0.75, 0.30, "approved", d40),
            ("rec2", "run1", "u1", "BBB", "SELL", 0.66, 0.20, "approved", d40),
            ("rec3", "run2", "u1", "AAA", "BUY", 0.72, 0.35, "approved", d10),
            ("rec4", "run2", "u1", "BBB", "SELL", 0.70, 0.15, "rejected", d10),
            ("rec5", "run3", "u2", "AAA", "HOLD", 0.55, 0.10, "draft", d20),
            ("rec6", "run3", "u2", "BBB", "BUY", 0.61, 0.12, "approved", d40),
            ("rec7", "run4", "u2", "AAA", "HOLD", 0.58, 0.11, "draft", d60),
        ]
        for rec_id, run_id, user_id, symbol, action, conf, pos, status, created_at in rec_rows:
            conn.execute(
                text(
                    """
                    INSERT INTO user_recommendations (
                      recommendation_id, run_id, user_id, region, symbol, action, confidence,
                      position_size_pct, target_json, risk_json, thesis, industry_context_json, management_context_json,
                      evidence_refs_json, data_quality_score, freshness_score, status, created_at, updated_at
                    ) VALUES (
                      :recommendation_id, :run_id, :user_id, 'us', :symbol, :action, :confidence,
                      :position_size_pct, '{}', '{}', 'thesis', '{}', '{}', '[]', 80.0, 85.0, :status, :created_at, :created_at
                    )
                    """
                ),
                {
                    "recommendation_id": rec_id,
                    "run_id": run_id,
                    "user_id": user_id,
                    "symbol": symbol,
                    "action": action,
                    "confidence": conf,
                    "position_size_pct": pos,
                    "status": status,
                    "created_at": created_at,
                },
            )

        conn.execute(
            text(
                """
                INSERT INTO recommendation_gate_audit (
                  audit_id, run_id, user_id, region, passed, reasons_json, thresholds_json, metrics_json, created_at
                ) VALUES
                  ('a1','run1','u1','us',1,'{"reason_codes":[]}','{}','{}',:d40),
                  ('a2','run2','u1','us',0,'{"reason_codes":["low_confidence"]}','{}','{}',:d10),
                  ('a3','run3','u2','us',1,'{"reason_codes":[]}','{}','{}',:d20)
                """
            ),
            {"d40": d40, "d10": d10, "d20": d20},
        )

        px_rows = []
        for i in range(90):
            ts = (now - timedelta(days=90 - i)).isoformat()
            px_rows.append(("AAA", ts, 100.0 + i * 0.5))
            px_rows.append(("BBB", ts, 80.0 - i * 0.3))
        for symbol, ts, close in px_rows:
            conn.execute(
                text(
                    """
                    INSERT INTO market_price_daily (symbol, region, ts, close, volume, source, created_at, updated_at)
                    VALUES (:symbol, 'us', :ts, :close, 1000, 'test', :ts, :ts)
                    """
                ),
                {"symbol": symbol, "ts": ts, "close": close},
            )


def test_recommendation_eval_offline_and_shadow(monkeypatch, tmp_path):
    eng = _bootstrap(monkeypatch, tmp_path)
    _seed_eval_data(eng)

    with eng.connect() as conn:
        before = conn.execute(
            text("SELECT recommendation_id, status FROM user_recommendations ORDER BY recommendation_id")
        ).mappings().all()
        before_status = {str(r["recommendation_id"]): str(r["status"]) for r in before}

    out_off = eval_recommendation.run_recommendation_eval(
        region="us",
        max_rows=200,
        mode="offline",
        rolling_windows_days=[120],
        min_outcomes=1,
    )
    assert out_off["ok"] is True
    assert out_off["summary"]["mode"] == "offline"
    assert out_off["summary"]["overall"]["hit_rate"] is not None
    assert out_off["summary"]["overall"]["hit_rate_ci_low"] is not None
    assert out_off["summary"]["overall"]["calibration_error_ci_high"] is not None
    assert out_off["summary"]["overall"]["alpha_vs_hold"] is not None
    assert "warmup_remaining" in (out_off["summary"]["stability"] or {})
    assert out_off["summary"].get("stability_key")
    assert out_off["summary"].get("eval_schema_version")
    assert "consecutive_pass_gate_effective" in (out_off["summary"]["exit_criteria"] or {})
    assert isinstance(out_off["summary"]["segment_readiness"]["failing_active_segments"], list)
    assert isinstance(out_off["summary"]["segment_readiness"]["active_segments_all"], list)
    assert "required_active_segments_effective" in (out_off["summary"]["segment_readiness"] or {})
    assert out_off["summary"]["time_split"]["symbol_embargo_applied"] is True
    assert isinstance(out_off["summary"]["segments"], dict)
    assert "exit_criteria" in out_off["summary"]
    assert "alpha_vs_hold" in (out_off["summary"]["exit_criteria"]["overall_thresholds"]["checks"] or {})
    assert "alpha_vs_benchmark" in (out_off["summary"]["exit_criteria"]["overall_thresholds"]["checks"] or {})
    assert "failed_checks" in (out_off["summary"]["exit_criteria"]["overall_thresholds"] or {})
    global_bins = ((out_off["summary"]["calibration_models"] or {}).get("global") or {}).get("bins") or []
    assert isinstance(global_bins, list)
    if global_bins:
        assert "mean_outcome_smoothed" in (global_bins[0] or {})
        assert "target" in (global_bins[0] or {})

    out_shadow = eval_recommendation.run_recommendation_eval(
        region="us",
        max_rows=200,
        mode="shadow",
        rolling_windows_days=[120],
        min_outcomes=1,
    )
    assert out_shadow["ok"] is True
    assert out_shadow["summary"]["mode"] == "shadow"

    with eng.connect() as conn:
        after = conn.execute(
            text("SELECT recommendation_id, status FROM user_recommendations ORDER BY recommendation_id")
        ).mappings().all()
        after_status = {str(r["recommendation_id"]): str(r["status"]) for r in after}
    assert after_status == before_status

    latest_off = eval_recommendation.get_latest_recommendation_eval(region="us", mode="offline")
    latest_shadow = eval_recommendation.get_latest_recommendation_eval(region="us", mode="shadow")
    assert latest_off is not None and latest_off["eval_type"] == "recommendation_backtest_offline"
    assert latest_shadow is not None and latest_shadow["eval_type"] == "recommendation_backtest_shadow"


def test_calibration_eval_segmented_and_rolling(monkeypatch, tmp_path):
    eng = _bootstrap(monkeypatch, tmp_path)
    _seed_eval_data(eng)

    out = eval_calibration.run_calibration_eval(
        region="us",
        max_rows=200,
        mode="shadow",
        rolling_windows_days=[120],
        max_calibration_error=0.5,
        min_outcomes=1,
    )
    assert out["ok"] is True
    summary = out["summary"]
    assert summary["mode"] == "shadow"
    assert summary["overall"]["outcome_count"] >= 1
    assert summary["overall"]["calibration_error"] is not None
    assert summary["overall"]["calibration_error_ci_high"] is not None
    assert "warmup_remaining" in (summary["stability"] or {})
    assert summary.get("stability_key")
    assert summary.get("eval_schema_version")
    assert "consecutive_pass_gate_effective" in (summary["exit_criteria"] or {})
    assert isinstance(summary["segment_readiness"]["failing_active_segments"], list)
    assert isinstance(summary["segment_readiness"]["active_segments_all"], list)
    assert "required_active_segments_effective" in (summary["segment_readiness"] or {})
    assert summary["time_split"]["symbol_embargo_applied"] is True
    assert isinstance(summary["segments"], dict)
    assert "120d" in summary["rolling_windows"]
    assert "exit_criteria" in summary
    assert isinstance(summary["exit_criteria"]["symbol_embargo_ok"], bool)

    latest = eval_calibration.get_latest_calibration_eval(region="us", mode="shadow")
    assert latest is not None
    assert latest["eval_type"] == "calibration_shadow"
