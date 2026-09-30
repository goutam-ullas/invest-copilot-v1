"""The read audit (2026-09-13): deterministic checks over a consult read."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import audit as A
from app.engines.drivers import inversion as I
from app.engines.drivers import repair as R
from app.engines.drivers import sensitivity as S
from app.engines.drivers import values as V


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    with eng.begin() as c:
        # company_facts is a Postgres-only migration; the audit reads three of its columns
        c.execute(text("CREATE TABLE IF NOT EXISTS company_facts (symbol TEXT, concept TEXT, unit TEXT, value REAL, period_end TEXT, fy INTEGER, fp TEXT, form TEXT)"))
        for pe, fp, v in (("2025-12-31", "FY", 52.0e9), ("2026-03-31", "Q1", 13.0e9), ("2026-06-30", "Q2", 14.0e9)):
            c.execute(text("INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) VALUES ('UBER', 'Revenues', 'USD', :v, :pe, 2026, :fp, '10-Q')"),
                      {"v": v, "pe": pe, "fp": fp})
        for pe, rev, eps in (("2026-12-31", 57.8e9, 3.37), ("2027-12-31", 66.8e9, 4.45)):
            c.execute(text("INSERT INTO consensus_estimates (symbol, region, period_type, period_end, rev_est_mean, eps_est_mean, num_analysts) VALUES ('UBER', 'us', 'annual', :pe, :rev, :eps, 30)"),
                      {"pe": pe, "rev": rev, "eps": eps})
        created_at = datetime.now(timezone.utc).isoformat()
        for v in range(1, 6):
            c.execute(text("INSERT INTO company_driver_models (symbol, region, version, status, archetype, structure_json, created_at) VALUES ('UBER', 'us', :v, 'draft', 'marketplace', '{}', :ts)"),
                      {"v": v, "ts": created_at})
    return eng


def _read(at_trend=56.16, spot=71.67, mobility_growth=0.183):
    fade = lambda g: [g * (0.8 ** t) for t in range(10)]
    return {"ok": True, "symbol": "UBER",
            "structure": {"version": 5, "status": "draft", "reviewed_by": None, "collapsed": ["mobility", "delivery"],
                          "segments": [{"id": "mobility", "weight": 0.57, "growth_expr": "mobility_growth", "drivers": [{"id": "mobility_growth"}]},
                                       {"id": "delivery", "weight": 0.33, "growth_expr": "delivery_growth", "drivers": [{"id": "delivery_growth"}]},
                                       {"id": "freight", "weight": 0.10, "growth_expr": "freight_growth", "drivers": [{"id": "freight_growth"}]}]},
            "price": {"spot": spot, "at_trend": at_trend, "model_baseline": 68.7,
                      "margin_bridge": {"label": "GAAP operating margin", "kernel_y5": 0.133},
                      "stamp": {"hist": {"latest_revenue": 52.0e9},
                                "baseline": {"revenue_cagr": 0.09, "ebitda_margin_y5": 0.18}}},
            "drivers": {"mobility_growth": {"label": "Mobility revenue", "unit": "pct", "reported": {"period_end": "2025-12-31", "value": mobility_growth, "n_observations": 8, "source": "company_segments"}, "trend": {"path": fade(mobility_growth)}},
                        "delivery_growth": {"label": "Delivery revenue", "unit": "pct", "reported": {"period_end": "2025-12-31", "value": 0.254, "n_observations": 8, "source": "company_segments"}, "trend": {"path": fade(0.254)}},
                        "freight_growth": {"label": "Freight", "unit": "pct", "reported": {"period_end": "2025-12-31", "value": -0.008, "n_observations": 8, "source": "company_segments"}, "trend": {"path": fade(-0.008), "unpriceable": False}},
                        "operating_margin": {"label": "GAAP operating margin", "unit": "ratio", "reported": {"period_end": "2026-06-30", "value": 0.133, "n_observations": 8, "source": "xbrl"}, "trend": {"path": [0.133] * 10}}},
            "sensitivities": [{"driver_id": "operating_margin", "shock_size": 0.3545, "shock_basis": "1 sd of 34 observations"},
                              {"driver_id": "mobility_growth", "shock_size": 0.05, "shock_basis": "archetype default (+5% absolute)"}],
            "coverage": {"n_drivers": 4, "n_meeting": 1}}


def _investor_useful_read():
    read = _read()
    read["structure"]["status"] = "active"
    read["structure"]["reviewed_by"] = "reviewer"
    read["structure"]["collapsed"] = []
    read["coverage"] = {"n_drivers": 4, "n_meeting": 4}
    for did, row in read["drivers"].items():
        row["reported"]["period_end"] = "2026-06-30"
        row["definition"] = {
            "text": f"{row.get('label') or did} source-defined driver.",
            "denominator": "source basis",
        }
    read["drivers"]["mobility_growth"]["price_implied"] = {"value": 0.18, "price_at": 71.67}
    read["sensitivities"] = [{
        "driver_id": "mobility_growth",
        "span_pct": 0.50,
        "price_up": 80.0,
        "price_down": 60.0,
    }]
    read["expectations"] = {"sentence": {"parts": {"driver_id": "mobility_growth"}}}
    read["fragile"] = [{"driver_id": "mobility_growth", "reason": "largest dependency"}]
    read["watches"] = [{"driver_id": "mobility_growth", "observable": "next segment revenue print"}]
    read["evidence"] = {"mobility_growth": {"n": 2, "for": 1, "against": 1}}
    read["case"] = {
        "story": "The argument turns on mobility_growth.",
        "bear_mechanism": "The bear case rests on mobility_growth slowing.",
        "base_mechanism": "The base case keeps mobility_growth near trend.",
        "bull_mechanism": "The bull case rests on mobility_growth improving.",
        "drivers": ["mobility_growth"],
    }
    return read


def test_the_audit_names_the_uber_defects(db_engine):
    obs = {"operating_margin": [{"value": v} for v in [-0.5, -0.4, -0.3, -0.2, -0.1, 0.0, 0.05, 0.08, 0.10, 0.11, 0.12, 0.12, 0.13, 0.13, 0.13, 0.13]]}
    with db_engine.connect() as c:
        r = A.audit(_read(), c, "us", observations=obs)
    codes = {f["code"] for f in r["flags"]}
    assert {"stale_print", "broken_shock", "unreviewed", "thin_prints", "churn"} <= codes
    stale = [f for f in r["flags"] if f["code"] == "stale_print"]
    assert any(f["driver_id"] == "mobility_growth" and "2 quarters behind" in f["text"] for f in stale)
    assert r["checks"]["newest_reported_period"] == "2026-06-30"
    # FY2025 growth carried forward sits within 10% of the street for both years (+7%, +6%).
    # The price gap is not automatically a kernel flaw: here the baseline near spot carries
    # a higher year-five margin than the at-trend read, so the reconciliation explains it.
    assert r["checks"]["street"][0]["fy"] == "2026-12-31" and 0 < r["checks"]["street"][0]["diff"] < 0.10
    assert "street_gap" not in codes
    assert r["checks"]["kernel_reconciliation"]["classification"] == "explained_by_margin_expectations"
    assert not any(w["code"] == "kernel_gap_unexplained" for w in r["gate"]["warnings"])
    assert "kernel_gap" not in codes
    assert r["n_high"] == 0


def test_ratio_sensitivity_shock_is_capped_to_local_scenario_width():
    obs = [
        {"cadence": "quarterly", "period_end": f"2024-{i:02d}-28", "value": v}
        for i, v in enumerate([-0.60, 0.45, -0.35, 0.50, -0.40, 0.35, -0.30, 0.42, -0.25, 0.38, -0.20, 0.36], start=1)
    ]
    size, basis = S.shock_for({"unit": "ratio"}, obs)
    assert size == pytest.approx(0.15)
    assert "capped local shock" in basis


def test_pct_sensitivity_shock_is_capped_to_local_scenario_width():
    obs = [
        {"cadence": "quarterly", "period_end": f"2024-{i:02d}-28", "value": v}
        for i, v in enumerate([-0.20, 0.24, -0.18, 0.22, -0.16, 0.20, -0.15, 0.19, -0.13, 0.18, -0.12, 0.17], start=1)
    ]
    size, basis = S.shock_for({"unit": "pct"}, obs)
    assert size == pytest.approx(0.12)
    assert "capped local shock" in basis


def test_near_consensus_revenue_gap_escalates_only_when_unexplained(db_engine):
    read = _read()
    read["price"].pop("margin_bridge", None)
    read["price"]["stamp"] = {"hist": {"latest_revenue": 52.0e9}}
    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})
    assert r["checks"]["kernel_reconciliation"]["classification"] == "unexplained_after_reconciliation"
    assert any(w["code"] == "kernel_gap_unexplained" for w in r["gate"]["warnings"])


def test_large_market_valuation_premium_explains_kernel_gap(db_engine):
    read = _read(at_trend=100.0, spot=160.0)
    read["structure"]["status"] = "active"
    read["structure"]["reviewed_by"] = "reviewer"
    read["structure"]["collapsed"] = []
    read["coverage"] = {"n_drivers": 4, "n_meeting": 4}
    read["price"].pop("margin_bridge", None)
    read["price"]["levers"] = {
        "discount_rate": {"value": 0.065, "kernel": 0.10},
        "exit_multiple": {"value": 24.0, "kernel": 10.0},
    }
    for row in read["drivers"].values():
        row["reported"]["period_end"] = "2026-06-30"
        row["definition"] = {"text": "Source-defined driver.", "denominator": "source basis"}
    read["sensitivities"] = [{
        "driver_id": "mobility_growth",
        "span_pct": 0.25,
        "price_up": 80.0,
        "price_down": 60.0,
    }]

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    recon = out["checks"]["kernel_reconciliation"]
    assert recon["classification"] == "explained_by_market_valuation_premium"
    assert recon["primary_explanation"]["outside_calibrated_band"] is True
    assert not any(w["code"] == "kernel_gap_unexplained" for w in out["gate"]["warnings"])
    assert not any(f["code"] == "kernel_gap" for f in out["flags"])


def test_out_of_range_valuation_edges_explain_kernel_gap(db_engine):
    read = _read(at_trend=138.5, spot=434.67)
    read["structure"]["status"] = "active"
    read["structure"]["reviewed_by"] = "reviewer"
    read["structure"]["collapsed"] = []
    read["coverage"] = {"n_drivers": 4, "n_meeting": 4}
    read["price"]["model_baseline"] = 51.92
    read["price"]["margin_bridge"] = {
        "label": "GAAP operating margin",
        "kernel_y5": 0.6034,
    }
    read["price"]["stamp"] = {
        "hist": {"latest_revenue": 52.0e9},
        "baseline": {"revenue_cagr": 0.1497, "ebitda_margin_y5": 0.15},
    }
    read["price"]["levers"] = {
        "discount_rate": {"value": None, "edge": 0.03, "price_at_edge": 281.79, "kernel": 0.0948},
        "exit_multiple": {"value": None, "edge": 30.0, "price_at_edge": 144.2, "kernel": 27.0},
    }
    for row in read["drivers"].values():
        row["reported"]["period_end"] = "2026-06-30"
        row["definition"] = {"text": "Source-defined driver.", "denominator": "source basis"}
    read["sensitivities"] = [{
        "driver_id": "mobility_growth",
        "span_pct": 0.25,
        "price_up": 180.0,
        "price_down": 100.0,
    }]

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    recon = out["checks"]["kernel_reconciliation"]
    assert recon["classification"] == "explained_by_market_valuation_premium"
    assert recon["primary_explanation"]["basis"] in {"discount_rate_out_of_range", "terminal_multiple_out_of_range"}
    assert recon["primary_explanation"]["outside_calibrated_band"] is True
    assert not any(w["code"] == "kernel_gap_unexplained" for w in out["gate"]["warnings"])
    assert not any(f["code"] == "kernel_gap" for f in out["flags"])


def test_reconciled_kernel_gap_without_street_path_does_not_degrade_gate(db_engine, monkeypatch):
    read = _read(at_trend=100.0, spot=160.0)
    read["structure"]["status"] = "active"
    read["structure"]["reviewed_by"] = "reviewer"
    read["structure"]["collapsed"] = []
    read["coverage"] = {"n_drivers": 4, "n_meeting": 4}
    read["price"].pop("margin_bridge", None)
    read["price"]["levers"] = {
        "discount_rate": {"value": 0.065, "kernel": 0.10},
        "exit_multiple": {"value": 24.0, "kernel": 10.0},
    }
    for row in read["drivers"].values():
        row["reported"]["period_end"] = "2026-06-30"
        row["definition"] = {"text": "Source-defined driver.", "denominator": "source basis"}
    read["sensitivities"] = [{
        "driver_id": "mobility_growth",
        "span_pct": 0.25,
        "price_up": 80.0,
        "price_down": 60.0,
    }]
    monkeypatch.setattr(A, "_consensus_by_fy", lambda *a, **k: {})

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    assert out["checks"]["kernel_reconciliation"]["classification"] == "explained_by_market_valuation_premium"
    assert "street" not in out["checks"]
    assert not any(w["code"] == "kernel_gap_unexplained" for w in out["gate"]["warnings"])
    assert not any(f["code"] == "kernel_gap" for f in out["flags"])


def test_material_stale_driver_degrades_gate_with_root_cause(db_engine):
    read = _read()
    read["drivers"]["mobility_growth"]["price_implied"] = {"value": 0.18, "price_at": 71.67}
    read["sensitivities"] = [{"driver_id": "mobility_growth", "span_pct": 0.20, "price_up": 80.0, "price_down": 60.0}]
    with db_engine.begin() as c:
        c.execute(text("""INSERT INTO driver_kpi_observations
                          (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                          VALUES ('UBER', 'us', 'mobility_growth', '2025-12-31', 'annual', 0.183, 'pct', 'company_segments', 'company_segments:2025', 'Mobility revenue grew 18.3%.')"""))
    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})
    warnings = r["gate"]["warnings"]
    assert r["gate"]["status"] == "degraded"
    assert any(w["code"] == "stale_material_driver" and w["driver_id"] == "mobility_growth" for w in warnings)
    diag = [d for d in r["checks"]["driver_freshness"] if d["driver_id"] == "mobility_growth"][0]
    assert diag["quarters_behind"] == 2
    assert diag["root_cause"] == "segment_refresh_or_quarterly_segment_mapping_gap"


def test_material_driver_one_quarter_behind_latest_report_is_not_showcase(db_engine):
    read = _read()
    read["drivers"]["mobility_growth"]["reported"]["period_end"] = "2026-03-31"
    read["drivers"]["mobility_growth"]["price_implied"] = {"value": 0.18, "price_at": 71.67}
    read["sensitivities"] = [{"driver_id": "mobility_growth", "span_pct": 0.20, "price_up": 80.0, "price_down": 60.0}]
    with db_engine.begin() as c:
        c.execute(text("""INSERT INTO driver_kpi_observations
                          (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                          VALUES ('UBER', 'us', 'mobility_growth', '2026-03-31', 'quarterly', 0.183, 'pct',
                                  'press_release', 'q1', 'Mobility revenue grew 18.3%.')"""))
    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})
    warnings = r["gate"]["warnings"]
    assert r["gate"]["status"] == "degraded"
    assert any(w["code"] == "stale_material_driver" and w["driver_id"] == "mobility_growth" for w in warnings)
    diag = [d for d in r["checks"]["driver_freshness"] if d["driver_id"] == "mobility_growth"][0]
    assert diag["quarters_behind"] == 1
    assert diag["freshness_threshold_quarters"] == 1


def test_nonmaterial_displayed_driver_outside_age_window_degrades_gate(db_engine):
    read = _investor_useful_read()
    read["drivers"]["delivery_growth"]["reported"]["period_end"] = "2026-03-31"

    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})

    assert r["gate"]["status"] == "degraded"
    warning = next(w for w in r["gate"]["warnings"] if w["code"] == "stale_displayed_driver")
    assert warning["driver_id"] == "delivery_growth"
    diag = [d for d in r["checks"]["driver_freshness"] if d["driver_id"] == "delivery_growth"][0]
    assert diag["driver_print_age_days"] > A.MAX_DISPLAYED_DRIVER_PRINT_AGE_DAYS
    assert diag["max_driver_print_age_days"] == A.MAX_DISPLAYED_DRIVER_PRINT_AGE_DAYS


def test_displayed_ratio_driver_outside_age_window_degrades_gate(db_engine):
    read = _investor_useful_read()
    read["drivers"]["operating_margin"]["reported"]["period_end"] = "2026-03-31"

    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})

    warning = next(w for w in r["gate"]["warnings"] if w.get("driver_id") == "operating_margin")
    assert warning["code"] == "stale_displayed_driver"
    diag = [d for d in r["checks"]["driver_freshness"] if d["driver_id"] == "operating_margin"][0]
    assert diag["driver_print_age_days"] > A.MAX_DISPLAYED_DRIVER_PRINT_AGE_DAYS


def test_symbol_facts_outside_age_window_degrade_even_when_driver_matches_latest(db_engine):
    read = _investor_useful_read()
    read["symbol"] = "TSM"
    read["drivers"] = {
        "total_growth": {
            "label": "Revenue",
            "unit": "pct",
            "reported": {"period_end": "2024-12-31", "value": 0.30},
            "trend": {"path": [0.30] * 10},
            "price_implied": {"value": 0.30, "price_at": 71.67},
            "definition": {"text": "Revenue growth.", "denominator": "prior-period revenue"},
        }
    }
    read["sensitivities"] = [{"driver_id": "total_growth", "span_pct": 0.10, "price_up": 80.0, "price_down": 60.0}]
    read["expectations"] = {"sentence": {"parts": {"driver_id": "total_growth"}}}
    read["fragile"] = [{"driver_id": "total_growth"}]
    read["watches"] = [{"driver_id": "total_growth", "observable": "next revenue print"}]
    read["evidence"] = {"total_growth": {"n": 1, "for": 1}}
    read["case"] = {"story": "total_growth", "drivers": ["total_growth"]}
    with db_engine.begin() as c:
        c.execute(text("""INSERT INTO company_facts
                          (symbol, concept, unit, value, period_end, fy, fp, form)
                          VALUES ('TSM', 'Revenues', 'TWD', 100.0, '2024-12-31', 2024, 'FY', '20-F')"""))

    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})

    codes = {w["code"] for w in r["gate"]["warnings"]}
    assert {"stale_symbol_financials", "stale_displayed_driver"} <= codes
    assert r["checks"]["newest_reported_period"] == "2024-12-31"
    assert r["checks"]["newest_reported_period_age_days"] > A.MAX_COMPANY_FACT_AGE_DAYS


def test_fmp_statement_rows_advance_newest_reported_period(db_engine):
    read = _investor_useful_read()
    read["symbol"] = "TSM"
    read["drivers"] = {
        "total_growth": {
            "label": "Revenue",
            "unit": "pct",
            "reported": {"period_end": "2026-06-30", "value": 0.20, "source": "fmp_statement"},
            "trend": {"path": [0.20] * 10},
            "price_implied": {"value": 0.20, "price_at": 71.67},
            "definition": {"text": "Revenue growth.", "denominator": "prior-period revenue"},
        }
    }
    read["sensitivities"] = [{"driver_id": "total_growth", "span_pct": 0.10, "price_up": 80.0, "price_down": 60.0}]
    read["expectations"] = {"sentence": {"parts": {"driver_id": "total_growth"}}}
    read["fragile"] = [{"driver_id": "total_growth"}]
    read["watches"] = [{"driver_id": "total_growth", "observable": "next revenue print"}]
    read["evidence"] = {"total_growth": {"n": 1, "for": 1}}
    read["case"] = {"story": "total_growth", "drivers": ["total_growth"]}
    with db_engine.begin() as c:
        c.execute(text("""INSERT INTO company_facts
                          (symbol, concept, unit, value, period_end, fy, fp, form)
                          VALUES ('TSM', 'Revenues', 'TWD', 100.0, '2024-12-31', 2024, 'FY', '20-F')"""))
        c.execute(text("""INSERT INTO driver_kpi_observations
                          (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                          VALUES ('TSM', 'us', 'total_growth', '2026-06-30', 'quarterly', 0.20, 'pct',
                                  'fmp_statement', 'fmp_income_statement:2026-06-30',
                                  'Financial Modeling Prep income statement TWD: revenue growth; revenue 120 vs 100 a year earlier')"""))

    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})

    assert r["checks"]["newest_reported_period"] == "2026-06-30"
    assert "stale_symbol_financials" not in {w["code"] for w in r["gate"]["warnings"]}


def test_stale_driver_diagnosis_names_validator_rejected_current_candidates(db_engine):
    read = _read()
    read["drivers"]["mobility_growth"]["price_implied"] = {"value": 0.18, "price_at": 71.67}
    read["drivers"]["mobility_growth"]["reported"]["period_end"] = "2025-12-31"
    read["drivers"]["mobility_growth"]["reported"]["skipped_invalid_observations"] = [{
        "period_end": "2026-06-30",
        "cadence": "quarterly",
        "source": "company_segments",
        "source_ref": "company_segments:2026-06-30",
        "value": 0.18,
        "reason": "quote_not_specific_to_driver",
    }]
    read["sensitivities"] = [{"driver_id": "mobility_growth", "span_pct": 0.20, "price_up": 80.0, "price_down": 60.0}]
    with db_engine.begin() as c:
        c.execute(text("""INSERT INTO driver_kpi_observations
                          (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                          VALUES ('UBER', 'us', 'mobility_growth', '2026-06-30', 'quarterly', 0.18, 'pct',
                                  'company_segments', 'company_segments:2026-06-30', 'Mobility revenue 1 vs 1 a year earlier')"""))

    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})

    diag = [d for d in r["checks"]["driver_freshness"] if d["driver_id"] == "mobility_growth"][0]
    assert diag["root_cause"] == "validator_rejected_current_candidates"
    warning = next(w for w in r["gate"]["warnings"] if w["code"] == "stale_material_driver")
    assert warning["root_cause"] == "validator_rejected_current_candidates"


def test_resolved_forecast_bias_degrades_material_driver_readiness(db_engine):
    with db_engine.begin() as c:
        for i in range(5):
            issued = f"2026-0{i + 1}-15"
            actual = 0.18 + i * 0.002
            pred = 0.10 + i * 0.002
            c.execute(text("""
                INSERT INTO analysis_forecast_ledger
                  (symbol, region, issued_on, issued_at, surface, structure_version, driver_id,
                   forecast_type, source, horizon_idx, value, unit, status, outcome,
                   actual_value, actual_period, error_value, abs_error, resolved_at, digest)
                VALUES
                  ('UBER', 'us', :issued, :issued, 'driver_consultation', 5, 'mobility_growth',
                   'driver_trend_forecast', 'trend', 1, :pred, 'pct', 'resolved', 'above',
                   :actual, '2026-06-30', :err, :abs_err, '2026-07-15T00:00:00+00:00', :digest)
            """), {
                "issued": issued,
                "pred": pred,
                "actual": actual,
                "err": actual - pred,
                "abs_err": abs(actual - pred),
                "digest": f"forecast-bias-{i}",
            })
    read = _read()
    read["structure"]["status"] = "active"
    read["structure"]["reviewed_by"] = "reviewer"
    read["structure"]["collapsed"] = []
    read["coverage"] = {"n_drivers": 4, "n_meeting": 4}
    read["drivers"]["mobility_growth"]["reported"]["period_end"] = "2026-06-30"
    read["drivers"]["mobility_growth"]["definition"] = {
        "text": "Year-over-year segment revenue growth.",
        "denominator": "prior-period segment revenue",
    }
    read["drivers"]["mobility_growth"]["price_implied"] = {"value": 0.18, "price_at": 71.67}
    read["sensitivities"] = [{
        "driver_id": "mobility_growth",
        "span_pct": 0.25,
        "price_up": 80.0,
        "price_down": 60.0,
    }]

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    assert out["gate"]["status"] == "degraded"
    assert out["checks"]["forecast_calibration"][0]["bias"] == pytest.approx(0.08)
    assert out["checks"]["forecast_calibration"][0]["direction"] == "under-forecasted"
    assert any(w["code"] == "forecast_calibration_bias" for w in out["gate"]["warnings"])
    assert any(f["code"] == "forecast_bias" and f["severity"] == "medium" for f in out["flags"])


def test_applied_forecast_calibration_does_not_keep_the_gate_degraded(db_engine):
    with db_engine.begin() as c:
        for i in range(5):
            issued = f"2026-0{i + 1}-15"
            actual = 0.18 + i * 0.002
            pred = 0.10 + i * 0.002
            c.execute(text("""
                INSERT INTO analysis_forecast_ledger
                  (symbol, region, issued_on, issued_at, surface, structure_version, driver_id,
                   forecast_type, source, horizon_idx, value, unit, status, outcome,
                   actual_value, actual_period, error_value, abs_error, resolved_at, digest)
                VALUES
                  ('UBER', 'us', :issued, :issued, 'driver_consultation', 5, 'mobility_growth',
                   'driver_trend_forecast', 'trend', 1, :pred, 'pct', 'resolved', 'above',
                   :actual, '2026-06-30', :err, :abs_err, '2026-07-15T00:00:00+00:00', :digest)
            """), {
                "issued": issued,
                "pred": pred,
                "actual": actual,
                "err": actual - pred,
                "abs_err": abs(actual - pred),
                "digest": f"forecast-bias-applied-{i}",
            })
    read = _read()
    read["structure"]["status"] = "active"
    read["structure"]["reviewed_by"] = "reviewer"
    read["structure"]["collapsed"] = []
    read["coverage"] = {"n_drivers": 4, "n_meeting": 4}
    read["drivers"]["mobility_growth"]["reported"]["period_end"] = "2026-06-30"
    read["drivers"]["mobility_growth"]["definition"] = {
        "text": "Year-over-year segment revenue growth.",
        "denominator": "prior-period segment revenue",
    }
    read["drivers"]["mobility_growth"]["price_implied"] = {"value": 0.18, "price_at": 71.67}
    read["drivers"]["mobility_growth"]["trend"]["forecast_calibration"] = {
        "scope": "symbol_driver_replay",
        "n": 5,
        "bias": 0.08,
        "mae": 0.08,
        "applied": 0.04,
    }
    read["sensitivities"] = [{
        "driver_id": "mobility_growth",
        "span_pct": 0.25,
        "price_up": 80.0,
        "price_down": 60.0,
    }]

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    assert not any(w["code"] == "forecast_calibration_bias" for w in out["gate"]["warnings"])
    cal = out["checks"]["forecast_calibration"][0]
    assert cal["applied_to_current_trend"] is True
    assert cal["applied"] == pytest.approx(0.04)
    assert any(f["code"] == "forecast_bias" and f["severity"] == "low" for f in out["flags"])


def test_absolute_driver_error_is_not_reported_as_percentage_forecast_bias(db_engine):
    with db_engine.begin() as c:
        for i in range(5):
            c.execute(text("""
                INSERT INTO analysis_forecast_ledger
                  (symbol, region, issued_on, issued_at, surface, structure_version, driver_id,
                   forecast_type, source, horizon_idx, value, unit, status, outcome,
                   actual_value, actual_period, error_value, abs_error, resolved_at, digest)
                VALUES
                  ('UBER', 'us', :issued, :issued, 'driver_consultation', 5, 'mobility_growth',
                   'driver_trend_forecast', 'trend', 1, 100000, 'usd_m', 'resolved', 'below',
                   102000, '2026-06-30', 2000, 2000, '2026-07-15T00:00:00+00:00', :digest)
            """), {
                "issued": f"2026-0{i + 1}-15",
                "digest": f"absolute-forecast-error-{i}",
            })
    read = _read()
    read["drivers"]["mobility_growth"]["unit"] = "usd_m"

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    assert not out["checks"].get("forecast_calibration")
    assert not any(f["code"] == "forecast_bias" for f in out["flags"])
    assert not any(w["code"] == "forecast_calibration_bias" for w in out["gate"]["warnings"])


def test_impossible_ratio_error_is_not_reported_as_forecast_bias(db_engine):
    with db_engine.begin() as c:
        for i in range(5):
            c.execute(text("""
                INSERT INTO analysis_forecast_ledger
                  (symbol, region, issued_on, issued_at, surface, structure_version, driver_id,
                   forecast_type, source, horizon_idx, value, unit, status, outcome,
                   actual_value, actual_period, error_value, abs_error, resolved_at, digest)
                VALUES
                  ('UBER', 'us', :issued, :issued, 'driver_consultation', 5, 'mobility_growth',
                   'driver_trend_forecast', 'trend', 1, 0.18, 'ratio', 'resolved', 'above',
                   89742.5999, '2026-06-30', 89742.4199, 89742.4199,
                   '2026-07-15T00:00:00+00:00', :digest)
            """), {
                "issued": f"2026-0{i + 1}-15",
                "digest": f"impossible-audit-ratio-bias-{i}",
            })
    read = _read()
    read["drivers"]["mobility_growth"]["unit"] = "ratio"

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    assert not out["checks"].get("forecast_calibration")
    assert not any(f["code"] == "forecast_bias" for f in out["flags"])
    assert not any(w["code"] == "forecast_calibration_bias" for w in out["gate"]["warnings"])


def test_provider_contradiction_degrades_material_driver_readiness(db_engine):
    with db_engine.begin() as c:
        c.execute(text("""
            INSERT INTO driver_kpi_observations
              (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
            VALUES
              ('UBER', 'us', 'mobility_growth', '2026-06-30', 'quarterly', 0.180, 'pct', 'fmp', 'fmp:segments', 'FMP segment value'),
              ('UBER', 'us', 'mobility_growth', '2026-06-30', 'quarterly', 0.260, 'pct', 'xbrl', 'xbrl:segment', 'XBRL segment value')
        """))
    read = _read()
    read["structure"]["status"] = "active"
    read["structure"]["reviewed_by"] = "reviewer"
    read["structure"]["collapsed"] = []
    read["coverage"] = {"n_drivers": 4, "n_meeting": 4}
    read["drivers"]["mobility_growth"]["reported"]["period_end"] = "2026-06-30"
    read["drivers"]["mobility_growth"]["reported"]["value"] = 0.18
    read["drivers"]["mobility_growth"]["reported"]["source"] = "xbrl"
    read["drivers"]["mobility_growth"]["definition"] = {
        "text": "Year-over-year segment revenue growth.",
        "denominator": "prior-period segment revenue",
    }
    read["drivers"]["mobility_growth"]["price_implied"] = {"value": 0.18, "price_at": 71.67}
    read["sensitivities"] = [{
        "driver_id": "mobility_growth",
        "span_pct": 0.25,
        "price_up": 80.0,
        "price_down": 60.0,
    }]

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    assert out["gate"]["status"] == "degraded"
    assert out["checks"]["provider_integrity"][0]["driver_id"] == "mobility_growth"
    assert any(w["code"] == "provider_contradiction" for w in out["gate"]["warnings"])
    assert any(f["code"] == "provider_conflict" and f["severity"] == "high" for f in out["flags"])


def test_invalid_displayed_observation_blocks_the_integrity_gate(db_engine):
    read = _investor_useful_read()
    read["drivers"]["mobility_growth"]["reported"] = {
        "period_end": "2026-06-30",
        "cadence": "quarterly",
        "source": "transcript",
        "value": 0.17,
    }
    with db_engine.begin() as c:
        c.execute(text("""
            INSERT INTO driver_kpi_observations
              (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
            VALUES
              ('UBER', 'us', 'mobility_growth', '2026-06-30', 'quarterly', 0.17, 'pct', 'transcript', 'wrong-topic',
               'John Ternus: Thanks, Tim, and thanks to everyone on the call. Stepping into the role of CEO is an honor.')
        """))

    with db_engine.connect() as c:
        obs = V.observations("UBER", c, "us")
        out = A.audit(read, c, "us", observations=obs)

    assert out["gate"]["status"] == "blocked"
    assert any(b["code"] == "invalid_displayed_observation" and b["driver_id"] == "mobility_growth"
               for b in out["gate"]["blockers"])
    assert out["checks"]["displayed_observation_validation"]["invalid"][0]["reason"] == "quote_not_specific_to_driver"


def test_provider_conflict_ignores_different_cadence_than_reported_read(db_engine):
    with db_engine.begin() as c:
        c.execute(text("""
            INSERT INTO driver_kpi_observations
              (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
            VALUES
              ('UBER', 'us', 'mobility_growth', '2026-06-30', 'quarterly', 0.180, 'pct', 'filing', '10-K:test', 'Quarterly growth was 18%'),
              ('UBER', 'us', 'mobility_growth', '2026-06-30', 'quarterly', 0.320, 'pct', 'press_release', '8-K:test', 'Quarterly growth was 32%')
        """))
    read = _investor_useful_read()
    read["drivers"]["mobility_growth"]["reported"] = {
        "period_end": "2026-06-30",
        "cadence": "annual",
        "source": "company_segments",
        "value": 0.296,
    }

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    assert not any(f["code"] == "provider_conflict" and f.get("driver_id") == "mobility_growth" for f in out["flags"])
    assert not any(w["code"] == "provider_contradiction" for w in out["gate"]["warnings"])


def test_immaterial_stale_print_is_visible_but_not_gate_degrading(db_engine):
    read = _read()
    read["drivers"]["delivery_growth"]["price_implied"] = {"value": 1.20, "price_at": 71.67}
    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})
    delivery = [f for f in r["flags"] if f["code"] == "stale_print" and f["driver_id"] == "delivery_growth"][0]
    assert delivery["severity"] == "low"
    assert not any(w["code"] == "stale_material_driver" and w.get("driver_id") == "delivery_growth" for w in r["gate"]["warnings"])


def test_dominant_sensitivity_passes_when_the_read_explains_it():
    read = _read()
    read["expectations"] = {"sentence": {"parts": {"driver_id": "mobility_growth"}}}
    read["fragile"] = [{"driver_id": "mobility_growth", "reason": "largest dependency"}]
    read["watches"] = [{"driver_id": "mobility_growth"}]
    read["sensitivities"] = [{"driver_id": "mobility_growth", "span_pct": 0.90, "price_up": 90.0, "price_down": 50.0}]
    gate = A._analysis_integrity_gate(read)
    assert gate["checks"]["dominant_sensitivity"]["explained"] is True
    assert not any(w["code"] == "fragile_single_driver" for w in gate["warnings"])


def test_fragile_surface_includes_top_sensitivity_driver_without_variant_delta():
    from app.engines.drivers.consultation import _fragile

    drivers = {
        "services_growth": {"label": "Services growth",
                            "reported": {"value": 0.1, "period_end": "2026-06-30", "n_observations": 4, "source": "company_segments"},
                            "trend": {"path": [0.1]}, "price_implied": {"value": 0.16}},
        "cloud_growth": {"label": "Cloud growth",
                         "reported": {"value": 0.2, "period_end": "2026-06-30", "n_observations": 4, "source": "company_segments"},
                         "trend": {"path": [0.2]}, "price_implied": {"value": 0.24}},
    }
    variant = {"services_growth": {"trend": 0.1, "price_implied": 0.16, "delta": 0.06}}
    sens = [
        {"driver_id": "services_growth", "span_pct": 0.10},
        {"driver_id": "cloud_growth", "span_pct": 0.90},
    ]

    out = _fragile(drivers, sens, variant, limit=1)

    assert out[0]["driver_id"] == "cloud_growth"
    assert out[0]["basis"] == "largest valuation sensitivity"


def test_fragile_surface_excludes_unprovenanced_top_sensitivity_driver():
    from app.engines.drivers.consultation import _fragile

    drivers = {
        "valid_growth": {"label": "Valid growth",
                         "reported": {"value": 0.1, "period_end": "2026-06-30", "n_observations": 4, "source": "company_segments"},
                         "trend": {"path": [0.1]}, "price_implied": {"value": 0.16}},
        "unprinted_mix": {"label": "Unprinted mix",
                          "reported": {"value": 0.2, "n_observations": 0},
                          "trend": {"path": [0.2]}, "price_implied": {"value": 0.24}},
    }
    variant = {
        "valid_growth": {"trend": 0.1, "price_implied": 0.16, "delta": 0.06},
        "unprinted_mix": {"trend": 0.2, "price_implied": 0.24, "delta": 0.04},
    }
    sens = [
        {"driver_id": "valid_growth", "span_pct": 0.10},
        {"driver_id": "unprinted_mix", "span_pct": 0.90},
    ]

    out = _fragile(drivers, sens, variant, limit=2)

    assert [item["driver_id"] for item in out] == ["valid_growth"]


def test_usefulness_gate_degrades_clean_read_that_hides_the_top_driver(db_engine):
    read = _investor_useful_read()
    read["drivers"]["delivery_growth"]["price_implied"] = {"value": 0.20}
    read["expectations"] = {"sentence": {"parts": {"driver_id": "delivery_growth"}}}
    read["fragile"] = []
    read["watches"] = []
    read["case"] = {}

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    codes = {w["code"] for w in out["gate"]["warnings"]}
    assert out["gate"]["status"] == "degraded"
    assert {
        "usefulness_top_driver_hidden",
        "usefulness_missing_watch",
        "usefulness_missing_case",
    } <= codes
    useful = out["checks"]["analysis_usefulness"]
    assert useful["top_driver_id"] == "mobility_growth"
    assert useful["top_decision_driver"]["front_surface"] is False


def test_usefulness_gate_passes_when_top_driver_is_actionable(db_engine):
    with db_engine.connect() as c:
        out = A.audit(_investor_useful_read(), c, "us", observations={})

    assert out["gate"]["status"] == "pass"
    assert out["checks"]["analysis_usefulness"]["top_decision_driver"]["watch"] is True
    assert not any(w["code"].startswith("usefulness_") for w in out["gate"]["warnings"])


def test_taxonomy_admission_blocks_unborn_priced_driver(db_engine):
    read = _investor_useful_read()
    read["structure"]["taxonomy_admission"] = {
        "status": "blocked",
        "blockers": [{
            "driver_id": "edge_computing_revenue_growth",
            "root_cause": "company_segments_source_claim_without_segment_carrier_or_verified_line_share",
            "repair": "collapse mobility to mobility_growth",
        }],
    }

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    assert out["gate"]["status"] == "blocked"
    assert any(b["code"] == "issuer_driver_taxonomy_blocked"
               and b["root_cause"] == "company_segments_source_claim_without_segment_carrier_or_verified_line_share"
               for b in out["gate"]["blockers"])


def test_taxonomy_repair_collapses_unborn_driver_to_segment_carrier(db_engine):
    from app.engines.drivers.store import latest_structure, store_structure

    bad = {
        "archetype": "general_segments",
        "segments": [{
            "id": "mobility",
            "label": "Mobility",
            "weight": 1.0,
            "drivers": [
                {"id": "mobility_growth", "label": "Mobility revenue growth", "unit": "pct", "kind": "growth",
                 "history_source": "company_segments"},
                {"id": "edge_computing_revenue_growth", "label": "Edge computing revenue growth", "unit": "pct",
                 "kind": "growth", "history_source": "company_segments"},
            ],
            "growth_expr": "0.9 * mobility_growth + 0.1 * edge_computing_revenue_growth",
        }],
        "margin_drivers": [{"id": "operating_margin", "label": "Operating margin", "unit": "ratio", "kind": "rate",
                            "history_source": "xbrl"}],
        "margin_expr": "operating_margin",
        "constants": {},
    }
    with db_engine.begin() as c:
        c.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form)
            VALUES ('UBER', 'Revenues', 'USD', 44.0e9, '2024-12-31', 2024, 'FY', '10-K')
        """))
    with db_engine.connect() as c:
        store_structure(c, "UBER", "us", bad, status="active", identity={"ok": True}, authored_by="test")
        read = _investor_useful_read()
        read["audit"] = {"gate": {"blockers": [{
            "code": "issuer_driver_taxonomy_blocked",
            "driver_id": "edge_computing_revenue_growth",
            "root_cause": "company_segments_source_claim_without_segment_carrier_or_verified_line_share",
        }], "warnings": []}, "flags": []}

        out = R.repair_read("UBER", "us", read, c)
        fixed = latest_structure(c, "UBER", "us")

    assert out["changed"] is True
    assert any(a["kind"] == "repair_taxonomy_admission" for a in out["actions"])
    assert fixed["structure"]["segments"][0]["growth_expr"] == "mobility_growth"
    assert [d["id"] for d in fixed["structure"]["segments"][0]["drivers"]] == ["mobility_growth"]
    assert fixed["structure"]["taxonomy_admission"]["status"] == "pass"


def test_usefulness_gate_requires_top_driver_evidence():
    read = _investor_useful_read()
    read["evidence"] = {}

    gate = A._analysis_usefulness_gate(read)

    codes = {w["code"] for w in gate["warnings"]}
    assert gate["status"] == "degraded"
    assert "usefulness_missing_evidence" in codes
    assert gate["checks"]["top_decision_driver"]["evidence"] is False


def test_usefulness_gate_requires_price_needs_summary_on_top_driver():
    read = _investor_useful_read()
    read["expectations"] = {}
    read["fragile"] = [{"driver_id": "mobility_growth", "reason": "largest dependency"}]

    gate = A._analysis_usefulness_gate(read)

    codes = {w["code"] for w in gate["warnings"]}
    assert gate["status"] == "degraded"
    assert "usefulness_missing_price_needs_summary" in codes
    assert "usefulness_top_driver_hidden" not in codes
    assert gate["checks"]["top_decision_driver"]["price_needs_summary"] is False


def test_usefulness_gate_accepts_non_price_needs_top_driver_with_scenario_support():
    read = _investor_useful_read()
    read["drivers"]["mobility_growth"].pop("price_implied", None)
    read["drivers"]["mobility_growth"]["label"] = "Google Services revenue"
    read["expectations"] = {}
    read["fragile"] = []
    read["sensitivities"] = [{
        "driver_id": "mobility_growth",
        "span_pct": 0.50,
        "price_up": 90.0,
        "price_down": 55.0,
    }]

    gate = A._analysis_usefulness_gate(read)

    codes = {w["code"] for w in gate["warnings"]}
    top = gate["checks"]["top_decision_driver"]
    assert gate["status"] == "pass"
    assert "usefulness_missing_price_needs_summary" not in codes
    assert "usefulness_top_driver_hidden" not in codes
    assert top["price_needs_summary_required"] is False
    assert top["scenario"] is True
    assert top["front_surface"] is True


def test_usefulness_gate_accepts_common_growth_sentence_for_total_revenue_driver():
    read = _investor_useful_read()
    read["structure"]["segments"] = [{"id": "total", "label": "Revenue", "growth_expr": "total_growth",
                                      "drivers": [{"id": "total_growth"}]}]
    read["drivers"] = {
        "total_growth": {
            "label": "Revenue",
            "unit": "pct",
            "reported": {"period_end": "2026-06-30", "value": 0.10},
            "trend": {"path": [0.10]},
            "price_implied": {"value": 0.30, "price_at": 100.0},
        }
    }
    read["sensitivities"] = [{"driver_id": "total_growth", "span_pct": 0.50, "price_up": 120.0, "price_down": 80.0}]
    read["expectations"] = {"sentence": {"parts": {"common_delta": 0.40},
                                         "text": "For today's price to be right, every growth line has to run about 40 points above trend."}}
    read["fragile"] = [{"driver_id": "total_growth", "reason": "largest dependency"}]
    read["watches"] = [{"driver_id": "total_growth", "observable": "next revenue print"}]
    read["evidence"] = {"total_growth": {"n": 2, "for": 1, "against": 1}}
    read["case"] = {"bear_mechanism": "total_growth slows", "bull_mechanism": "total_growth improves",
                    "drivers": ["total_growth"]}

    gate = A._analysis_usefulness_gate(read)

    codes = {w["code"] for w in gate["warnings"]}
    assert "usefulness_missing_price_needs_summary" not in codes
    assert gate["checks"]["top_decision_driver"]["price_needs_summary"] is True


def test_usefulness_gate_flags_stale_displayed_case_even_without_dominant_driver():
    read = _investor_useful_read()
    read["sensitivities"] = [
        {"driver_id": "mobility_growth", "span_pct": 0.20, "price_up": 80.0, "price_down": 60.0},
        {"driver_id": "delivery_growth", "span_pct": 0.20},
        {"driver_id": "freight_growth", "span_pct": 0.20},
        {"driver_id": "operating_margin", "span_pct": 0.20},
    ]
    read["case"]["stale"] = True

    gate = A._analysis_usefulness_gate(read)

    assert gate["status"] == "degraded"
    assert any(w["code"] == "usefulness_stale_case" for w in gate["warnings"])
    assert gate["checks"]["reason"] == "no_driver_carries_enough_sensitivity_for_usefulness_gate"


def test_usefulness_gate_requires_scenario_surface_for_top_driver():
    read = _investor_useful_read()
    read["drivers"]["mobility_growth"].pop("price_implied", None)
    read["sensitivities"] = [{"driver_id": "mobility_growth", "span_pct": 0.50}]

    gate = A._analysis_usefulness_gate(read)

    codes = {w["code"] for w in gate["warnings"]}
    assert gate["status"] == "degraded"
    assert "usefulness_missing_scenario" in codes
    assert gate["checks"]["top_decision_driver"]["scenario"] is False


def test_street_gap_with_variant_bridge_is_not_gate_degrading(db_engine):
    read = _read(mobility_growth=0.40)
    read["price"]["street_total"] = {"path": [0.12, 0.10], "basis": "street revenue estimates"}
    read["variant_perception"] = {"mobility_growth": {"price_implied": 0.30, "trend": 0.40, "delta": -0.10}}
    read["expectations"] = {"sentence": {"parts": {"driver_id": "mobility_growth"}}}
    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})
    assert r["checks"]["street_reconciliation"]["classification"] == "variant_bridge_available"
    assert not any(f["code"] == "street_gap" for f in r["flags"])
    assert not any(w["code"] == "street_gap_unexplained" for w in r["gate"]["warnings"])


def test_a_path_far_above_the_street_is_the_operating_gap_not_the_kernel(db_engine):
    read = _read(mobility_growth=0.40)                     # carried forward, this runs far above consensus
    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})
    codes = {f["code"] for f in r["flags"]}
    assert "street_gap" in codes and "kernel_gap" not in codes
    assert any("against the street" in f["text"] for f in r["flags"])


def test_intentional_segment_carrier_is_a_check_not_a_medium_flag(db_engine):
    read = _read()
    read["structure"]["collapsed"] = ["mobility"]
    read["structure"]["segments"][0] = {"id": "mobility", "weight": 0.57, "growth_expr": "mobility_growth",
                                        "drivers": [{"id": "mobility_growth", "unit": "pct", "kind": "growth",
                                                     "history_source": "company_segments"}]}
    read["drivers"]["mobility_growth"]["reported"]["n_observations"] = 6
    read["drivers"]["mobility_growth"]["reported"]["period_end"] = "2026-06-30"
    read["drivers"]["mobility_growth"]["definition"] = {"text": "segment revenue growth", "denominator": "prior-period segment revenue"}
    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})
    assert not any(f["code"] == "collapsed" for f in r["flags"])
    assert r["checks"]["segment_carriers"][0]["intentional"] is True


def test_stale_collapsed_segment_metadata_is_not_a_public_medium_defect(db_engine):
    read = _investor_useful_read()
    read["structure"]["collapsed"] = ["edge_computing"]
    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})
    assert "edge_computing" in r["checks"]["stale_collapsed_segments"]
    assert not any(f["code"] == "collapsed" for f in r["flags"])
    assert r["polish"]["grade"] == "showcase"


def test_showcase_grade_requires_no_user_facing_defect_mediums(db_engine):
    read = _investor_useful_read()
    read["structure"]["collapsed"] = ["mobility"]
    read["structure"]["segments"][0] = {"id": "mobility", "weight": 0.57, "growth_expr": "mobility_growth",
                                        "drivers": [{"id": "mobility_growth", "unit": "pct", "kind": "growth",
                                                     "history_source": "company_segments"}]}
    read["drivers"]["mobility_growth"]["reported"]["n_observations"] = 6
    with db_engine.connect() as c:
        r = A.audit(read, c, "us", observations={})
    assert r["gate"]["status"] == "pass"
    assert r["polish"]["grade"] == "showcase"
    assert r["n_medium"] == 0


def test_showcase_grade_ignores_raw_kernel_check_when_not_a_kernel_gap_flag():
    flags: list[dict] = []
    gate = {"status": "pass", "blockers": [], "warnings": []}
    checks = {
        "street_reconciliation": {"explained": True},
        "kernel_reconciliation": {"needs_operator": True, "classification": "kernel_input_mismatch"},
    }
    out = A._polish_grade(flags, gate, checks)
    assert out["grade"] == "showcase"


def test_audits_persist_once_per_version_and_day_and_patterns_count_names(db_engine):
    with db_engine.connect() as c:
        r = A.audit(_read(), c, "us", observations={})
        r["repair"] = {"ok": True, "changed": False, "unfixed": [{"code": "math_price_implied_miss"}]}
        r["operator_message"] = {"ok": True, "id": 7, "status": "manual_repair_required"}
        assert A.persist(c, "UBER", "us", 5, r) and A.persist(c, "UBER", "us", 5, r)
        assert c.execute(text("SELECT COUNT(*) FROM driver_read_audits")).scalar() == 1
        stored = c.execute(text("SELECT checks_json FROM driver_read_audits WHERE symbol = 'UBER'")).scalar()
        stored_checks = json.loads(stored) if isinstance(stored, str) else stored
        assert stored_checks["integrity_gate"]["status"] == r["gate"]["status"]
        assert stored_checks["integrity_repair"]["unfixed"][0]["code"] == "math_price_implied_miss"
        assert stored_checks["operator_message"]["status"] == "manual_repair_required"
        for s in ("AAPL", "MSFT"):
            A.persist(c, s, "us", 1, {"flags": [{"code": "stale_print", "severity": "high", "text": "x"}], "n_high": 1, "n_medium": 0, "checks": {}, "audited_at": r["audited_at"]})
        pats = A.patterns(c, "us", days=7, min_names=3)
        assert pats and pats[0]["code"] == "stale_print" and pats[0]["n"] == 3


def test_kernel_inputs_the_filings_contradict_are_flagged(db_engine):
    """Register 73: the cash tax rate the company paid and the share count's drift are
    checked against the kernel's inputs; the kernel itself is not changed."""
    with db_engine.begin() as c:
        for fy, pe, paid, pretax, sh in (("2023", "2023-12-31", 0.30e9, 5.0e9, 2.00e9), ("2024", "2024-12-31", 0.40e9, 6.0e9, 2.07e9), ("2025", "2025-12-31", 0.35e9, 7.0e9, 2.10e9)):
            for concept, v in (("IncomeTaxesPaidNet", paid), ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", pretax),
                               ("WeightedAverageNumberOfDilutedSharesOutstanding", sh)):
                c.execute(text("INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form) VALUES ('UBER', :c, 'USD', :v, :pe, :fy, 'FY', '10-K')"),
                          {"c": concept, "v": v, "pe": pe, "fy": int(fy)})
    read = _read()
    read["price"]["stamp"]["baseline"] = {"effective_tax_rate": 0.21, "share_dilution_annual": -0.01}
    with db_engine.connect() as c:
        out = A.audit(read, c)
    ki = out["checks"]["kernel_inputs"]
    assert ki["cash_tax_rate"] == pytest.approx(0.06, abs=0.01) and ki["kernel_tax_rate"] == 0.21           # median of 6.0%, 6.7%, 5.0%
    assert ki["share_count_annual_change"] == pytest.approx((2.10 / 2.00) ** 0.5 - 1, abs=0.002)
    codes = [f["code"] for f in out["flags"] if f["code"] == "kernel_inputs"]
    assert len(codes) == 2                                                                                   # the tax rate (15 points apart) and the share drift (sign differs)
    texts = " ".join(f["text"] for f in out["flags"] if f["code"] == "kernel_inputs")
    assert "21%" in texts and "6%" in texts and "+2.5%" in texts and "-1.0%" in texts
    assert any(w["code"] == "kernel_inputs_reconciliation_required" for w in out["gate"]["warnings"])


def test_integrity_gate_blocks_inverted_margin_direction(db_engine):
    read = _read(at_trend=56.0, spot=72.63)
    read["structure"]["status"] = "active"
    read["structure"]["reviewed_by"] = "reviewer"
    read["drivers"]["operating_margin"]["kind"] = "margin"
    read["drivers"]["operating_margin"]["price_implied"] = {
        "value": 0.496,
        "price_at": 72.62,
        "basis": "solved",
    }
    read["sensitivities"] = [{
        "driver_id": "operating_margin",
        "shock_size": 0.02,
        "shock_basis": "archetype default (+2% absolute)",
        "price_up": 48.0,
        "price_down": 56.0,
        "span_pct": 0.12,
    }]
    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})
    assert out["gate"]["status"] == "blocked"
    assert any(b["code"] == "math_direction_inverted" for b in out["gate"]["blockers"])
    assert any(f["code"] == "math_direction_inverted" and f["severity"] == "high" for f in out["flags"])


def test_integrity_gate_ignores_tiny_direction_noise(db_engine):
    read = _read(at_trend=174.35, spot=361.99)
    read["structure"]["status"] = "active"
    read["structure"]["reviewed_by"] = "reviewer"
    read["drivers"]["operating_margin"]["kind"] = "margin"
    read["drivers"]["operating_margin"]["price_implied"] = {
        "value": None,
        "basis": "out of range",
    }
    read["sensitivities"] = [{
        "driver_id": "operating_margin",
        "shock_size": 0.094,
        "shock_basis": "1 sd of the newest 12 quarterly prints",
        "price_up": 174.35,
        "price_down": 174.76,
        "span_pct": 0.0024,
    }]
    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})
    assert not any(b["code"] == "math_direction_inverted" for b in out["gate"]["blockers"])


def test_integrity_gate_does_not_block_immaterial_direction_inversion(db_engine):
    read = _read(at_trend=56.0, spot=72.63)
    read["structure"]["status"] = "active"
    read["structure"]["reviewed_by"] = "reviewer"
    read["sensitivities"] = [
        {
            "driver_id": "operating_margin",
            "shock_size": 0.05,
            "shock_basis": "archetype default",
            "price_up": 80.0,
            "price_down": 40.0,
            "span_pct": 0.98,
        },
        {
            "driver_id": "delivery_growth",
            "shock_size": 0.05,
            "shock_basis": "archetype default",
            "price_up": 35.0,
            "price_down": 37.0,
            "span_pct": 0.02,
        },
    ]
    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})
    assert not any(b["code"] == "math_direction_inverted" for b in out["gate"]["blockers"])
    assert out["checks"]["analysis_integrity"]["immaterial_direction_inversions"][0]["driver_id"] == "delivery_growth"


def test_integrity_gate_blocks_price_needed_that_does_not_reproduce_spot(db_engine):
    read = _read(at_trend=210.0, spot=218.29)
    read["drivers"]["operating_margin"]["kind"] = "margin"
    read["drivers"]["operating_margin"]["price_implied"] = {
        "value": 0.50,
        "price_at": 371.74,
        "basis": "solved",
    }
    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})
    assert out["gate"]["status"] == "blocked"
    assert any(b["code"] == "math_price_implied_miss" for b in out["gate"]["blockers"])


def test_integrity_gate_blocks_issuer_invalid_driver_on_public_surfaces(db_engine):
    read = _investor_useful_read()
    row = read["drivers"]["mobility_growth"]
    row["reported"] = {"value": 0.18, "period_end": None, "n_observations": 0}
    row["analysis_admission"] = {"status": "admitted"}
    read["expectations"] = {
        "sentence": {"parts": {"driver_id": "mobility_growth"}},
        "ruler": [{"driver_id": "mobility_growth", "price_needs": 0.18, "analysis_admission": "admitted"}],
        "path": {"driver_id": "mobility_growth"},
    }
    read["case"] = {"bear_drivers": ["mobility_growth"], "bull_drivers": ["mobility_growth"]}

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    codes = {b["code"] for b in out["gate"]["blockers"]}
    assert out["gate"]["status"] == "blocked"
    assert "issuer_driver_invalid_admitted" in codes
    assert "issuer_driver_invalid_headline" in codes
    assert "issuer_driver_invalid_ruler" in codes
    assert out["gate"]["checks"]["issuer_driver_validity"]["mobility_growth"]["price_needs_allowed"] is False


def test_integrity_gate_blocks_material_displayed_driver_without_dated_print(db_engine):
    read = _investor_useful_read()
    read["drivers"]["delivery_growth"]["reported"] = {"value": 0.25, "period_end": None, "n_observations": 0}
    read["drivers"]["delivery_growth"]["price_implied"] = {"value": None, "price_at": None}
    read["drivers"]["delivery_growth"]["definition"] = {"text": "Delivery revenue growth", "denominator": "delivery revenue"}
    read["sensitivities"].append({
        "driver_id": "delivery_growth",
        "span_pct": 0.25,
        "price_up": 78.0,
        "price_down": 62.0,
    })

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    assert out["gate"]["status"] == "blocked"
    assert any(b["code"] == "issuer_driver_missing_print_material" and b["driver_id"] == "delivery_growth" for b in out["gate"]["blockers"])


def test_integrity_gate_blocks_absolute_span_missing_print_even_if_share_small(db_engine):
    read = _investor_useful_read()
    read["drivers"]["delivery_growth"]["reported"] = {"value": 0.25, "period_end": None, "n_observations": 0}
    read["drivers"]["delivery_growth"]["price_implied"] = {"value": None, "price_at": None}
    read["drivers"]["delivery_growth"]["definition"] = {"text": "Delivery revenue growth", "denominator": "delivery revenue"}
    read["sensitivities"] = [
        {"driver_id": "mobility_growth", "span_pct": 8.5, "price_up": 800.0, "price_down": 20.0},
        {"driver_id": "delivery_growth", "span_pct": 0.051, "price_up": 75.0, "price_down": 67.0},
    ]

    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})

    assert out["gate"]["status"] == "blocked"
    assert any(b["code"] == "issuer_driver_missing_print_material" and b["driver_id"] == "delivery_growth" for b in out["gate"]["blockers"])


def test_integrity_gate_blocks_impossible_ratio(db_engine):
    read = _read()
    read["drivers"]["operating_margin"]["kind"] = "margin"
    read["drivers"]["operating_margin"]["reported"]["value"] = 1.73
    with db_engine.connect() as c:
        out = A.audit(read, c, "us", observations={})
    assert out["gate"]["status"] == "blocked"
    assert any(b["code"] == "accounting_ratio_out_of_bounds" for b in out["gate"]["blockers"])


def test_readiness_repair_refreshes_stale_material_driver_once(db_engine, monkeypatch):
    calls: list[tuple[str, str]] = []

    def fake_refresh(symbol, region="us", *, driver_ids=None, conn=None, require_current_period=False, **_kwargs):  # noqa: ANN001
        calls.append((symbol, region))
        assert require_current_period is True
        conn.execute(text("""INSERT INTO driver_kpi_observations
                             (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                             VALUES ('UBER', 'us', 'mobility_growth', '2026-06-30', 'quarterly', 0.183, 'pct', 'company_segments', 'company_segments:2026Q2', 'Mobility revenue grew 18.3%.')"""))
        conn.commit()
        return {"ok": True, "strategy": "targeted", "company_segments": 2, "remaining_stale": [], "coverage": {"n_meeting": 1}}

    monkeypatch.setattr("app.engines.drivers.observations.targeted_refresh_driver_kpis", fake_refresh)
    read = {"audit": {"gate": {"status": "degraded", "warnings": [{
        "code": "stale_material_driver",
        "driver_id": "mobility_growth",
        "text": "Mobility revenue is stale.",
        "root_cause": "segment_refresh_or_quarterly_segment_mapping_gap",
    }]}}}
    with db_engine.connect() as c:
        out = R.repair_read("UBER", "us", read, c)
    assert out["changed"] is True
    assert calls == [("UBER", "us")]
    assert out["actions"][0]["kind"] == "targeted_refresh_driver_kpis"
    assert out["actions"][0]["after"]["strategy"] == "targeted"
    assert out["unfixed"] == []


def test_readiness_repair_refreshes_stale_displayed_driver_once(db_engine, monkeypatch):
    calls: list[list[str]] = []

    def fake_refresh(symbol, region="us", *, driver_ids=None, conn=None, require_current_period=False, **_kwargs):  # noqa: ANN001
        calls.append(sorted(driver_ids or []))
        assert require_current_period is True
        conn.execute(text("""INSERT INTO driver_kpi_observations
                             (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                             VALUES ('UBER', 'us', 'delivery_growth', '2026-06-30', 'quarterly', 0.254, 'pct', 'company_segments', 'company_segments:2026Q2', 'Delivery revenue grew 25.4%.')"""))
        conn.commit()
        return {"ok": True, "strategy": "targeted", "company_segments": 1, "remaining_stale": [], "coverage": {"n_meeting": 1}}

    monkeypatch.setattr("app.engines.drivers.observations.targeted_refresh_driver_kpis", fake_refresh)
    read = {"drivers": {"delivery_growth": {"reported": {"period_end": "2026-03-31"}}},
            "audit": {"gate": {"status": "degraded", "warnings": [{
                "code": "stale_displayed_driver",
                "driver_id": "delivery_growth",
                "text": "Delivery revenue is outside the freshness window.",
                "root_cause": "segment_refresh_or_quarterly_segment_mapping_gap",
            }]}}}
    with db_engine.connect() as c:
        out = R.repair_read("UBER", "us", read, c)

    assert out["changed"] is True
    assert calls == [["delivery_growth"]]
    assert out["actions"][0]["kind"] == "targeted_refresh_driver_kpis"
    assert out["unfixed"] == []


def test_readiness_repair_collapses_stale_segment_when_refresh_cannot_fix_it(db_engine, monkeypatch):
    structure = {
        "archetype": "marketplace",
        "segments": [
            {"id": "mobility", "label": "Mobility", "weight": 0.57,
             "drivers": [{"id": "mobility_gross_bookings_growth", "unit": "pct", "kind": "growth"},
                         {"id": "mobility_revenue_margin_change", "unit": "pct", "kind": "growth"}],
             "growth_expr": "(1 + mobility_gross_bookings_growth) * (1 + mobility_revenue_margin_change) - 1"},
            {"id": "delivery", "label": "Delivery", "weight": 0.33,
             "drivers": [{"id": "delivery_growth", "unit": "pct", "kind": "growth", "history_source": "company_segments"}],
             "growth_expr": "delivery_growth"},
            {"id": "freight", "label": "Freight", "weight": 0.10,
             "drivers": [{"id": "freight_growth", "unit": "pct", "kind": "growth", "history_source": "company_segments"}],
             "growth_expr": "freight_growth"},
        ],
        "margin_drivers": [{"id": "operating_margin", "unit": "ratio", "kind": "margin"}],
        "margin_expr": "operating_margin",
    }
    with db_engine.begin() as c:
        c.execute(text("""UPDATE company_driver_models
                          SET structure_json = :s, identity_json = :i, status = 'draft'
                          WHERE symbol = 'UBER' AND region = 'us' AND version = 5"""),
                  {"s": json.dumps(structure), "i": json.dumps({"ok": True})})

    def fake_refresh(symbol, region="us", *, driver_ids=None, conn=None, **_kwargs):  # noqa: ANN001
        return {"ok": True, "company_segments": 0}

    monkeypatch.setattr("app.engines.drivers.observations.targeted_refresh_driver_kpis", fake_refresh)
    monkeypatch.setattr("app.engines.drivers.repair._identity_for", lambda *args, **kwargs: {"ok": True})
    read = {"drivers": {"mobility_gross_bookings_growth": {"reported": {"period_end": "2025-12-31"}}},
            "audit": {"gate": {"status": "degraded", "warnings": [{
                "code": "stale_material_driver",
                "driver_id": "mobility_gross_bookings_growth",
                "text": "Mobility gross bookings is stale.",
                "root_cause": "document_extraction_or_admission_gap_after_latest_filing",
            }]}}}
    with db_engine.connect() as c:
        out = R.repair_read("UBER", "us", read, c)
        row = c.execute(text("""SELECT status, structure_json FROM company_driver_models
                                WHERE symbol = 'UBER' AND region = 'us'
                                ORDER BY version DESC LIMIT 1""")).fetchone()
    st = json.loads(row[1]) if isinstance(row[1], str) else row[1]
    mobility = next(s for s in st["segments"] if s["id"] == "mobility")
    assert out["changed"] is True and out["status"] == "active" and row[0] == "active"
    assert any(a["kind"] == "collapse_stale_segment_to_growth" for a in out["actions"])
    assert mobility["growth_expr"] == "mobility_growth"
    assert [d["id"] for d in mobility["drivers"]] == ["mobility_growth"]


def test_growth_drivers_get_source_basis_definitions():
    d = {"id": "delivery_gross_bookings_growth", "label": "Delivery gross bookings", "unit": "pct",
         "kind": "growth", "history_source": "press_release"}
    definition = V._definition_for_driver(d, {"margin_basis": "operating_margin"})
    assert definition["denominator"] == "prior-period company-reported KPI level"
    assert "Delivery gross bookings" in definition["text"]


def test_carried_segment_growth_rows_get_source_basis_definitions(monkeypatch):
    monkeypatch.setattr(I, "solve_driver", lambda *a, **k: {"value": 0.12, "basis": "solved"})
    monkeypatch.setattr(I, "solve_common_delta", lambda *a, **k: {"value": 0.0, "basis": "test"})
    structure = {
        "segments": [{"id": "family", "label": "Family of Apps", "drivers": [], "growth_expr": "family_growth"}],
        "margin_basis": "operating_margin",
    }
    table = {
        "drivers": {},
        "trend_paths": {"family_growth": [0.11]},
        "effective_structure": structure,
        "carried": {"family": {"carrier": "family_growth", "basis": "company segment table"}},
    }

    I.solve_all({"spot": 100.0}, structure, table)
    definition = table["drivers"]["family_growth"]["definition"]

    assert definition["denominator"] == "prior-period segment revenue"
    assert "Family of Apps revenue" in definition["text"]
