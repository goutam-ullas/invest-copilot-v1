"""Hybrid research — trigger + handler wiring.

The core behavior: with HYBRID_RESEARCH_ENABLED, a deep-dive open on a name whose
winning row is a THIN engine row must ENQUEUE a hybrid depth pass (not treat it as
a cache hit); with the flag off, the click path is byte-identical to today.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.engines import analysis_eligibility as ae


# ── _is_deep_row predicate ───────────────────────────────────────────────────

def test_thin_engine_row_is_not_deep():
    assert ae._is_deep_row({"model_version": "expectations_engine:v1", "checklist_json": {}}) is False


def test_engine_row_with_narrative_is_deep():
    assert ae._is_deep_row({"model_version": "expectations_engine:v1",
                            "checklist_json": {"bull_cases": ["x"]}}) is True


def test_hybrid_and_la_rows_are_deep():
    assert ae._is_deep_row({"model_version": "hybrid:v1", "checklist_json": {}}) is True
    assert ae._is_deep_row({"model_version": "lead_analyst:v1", "checklist_json": {}}) is True


def test_is_deep_row_handles_json_string_and_nondict():
    import json
    assert ae._is_deep_row({"model_version": "expectations_engine:v1",
                            "checklist_json": json.dumps({"scorecard": {"v": 1}})}) is True
    assert ae._is_deep_row("not a dict") is True   # unknown shape → don't over-trigger


# ── handler registration + dispatch ──────────────────────────────────────────

def test_hybrid_handler_registered_and_dispatches():
    from app.workers.runner import _payload_handlers
    handlers = _payload_handlers()
    assert "analyst.hybrid" in handlers
    captured = {}

    def fake_hybrid(*, symbol=None, user_id=None, region=None, **kw):
        captured.update(symbol=symbol, user_id=user_id, region=region)
        return {"ok": True}

    with patch("app.engines.analyst.run_hybrid_analyst", fake_hybrid):
        out = handlers["analyst.hybrid"]({"symbol": "nvda", "user_id": "u1", "region": "us"})
    assert out["ok"] is True and captured["symbol"] == "NVDA"


def test_hybrid_handler_missing_symbol():
    from app.workers.runner import _payload_handlers
    out = _payload_handlers()["analyst.hybrid"]({"user_id": "u1"})
    assert out["ok"] is False and out["error"] == "missing_symbol"


def test_hybrid_evaluation_threads_non_persisting_mode(monkeypatch):
    import json
    from app.engines import analyst

    class _Row:
        _mapping = {
            "symbol": "NVDA", "region": "us", "run_ts": "2026-08-18T00:00:00+00:00",
            "view": "NEGATIVE", "conviction": 35, "thesis": "relative view",
            "target_range": json.dumps({"low": 90, "base": 120, "high": 150}),
            "price_snapshot": json.dumps({"price": 100}), "upside_pct": 0.2,
            "checklist_json": json.dumps({
                "p_beat_sector_pct": 35,
                "absolute_return_distribution": {
                    "convention": "annual_total_return", "horizon_years": 1,
                    "p10": -0.2, "p50": 0.08, "p90": 0.3,
                },
            }),
            "thesis_json": None, "model_version": "expectations_engine:v1",
        }

    class _Result:
        def fetchone(self):
            return _Row()

    class _Conn:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def execute(self, *args, **kwargs):
            return _Result()

    class _Engine:
        def connect(self):
            return _Conn()

    captured = {}
    monkeypatch.setattr("app.db.get_engine", lambda: _Engine())
    monkeypatch.setattr(analyst, "_fresh_hybrid_quote", lambda symbol: {
        "ok": True, "price": 101.0, "market_cap": 1_000_000.0,
        "currency": "USD", "source": "FMP_STABLE_QUOTE",
        "asof_ts": "2026-08-18T12:00:00+00:00",
    })

    def fake_latest(**kwargs):
        captured.update(kwargs)
        return {
            "ok": True, "persistence_mode": "evaluation_only",
            "evaluation_rows": [{"symbol": "NVDA"}],
        }

    monkeypatch.setattr(analyst, "run_analyst_latest", fake_latest)
    out = analyst.run_hybrid_analyst("nvda", persist_outputs=False)
    assert out["ok"] is True
    assert captured["persist_outputs"] is False
    assert captured["model_version_override"] == "hybrid:v1"
    anchor = captured["engine_anchor_by_symbol"]["NVDA"]
    assert anchor["relative_view"] == "NEGATIVE"
    assert anchor["absolute_view"] == "POSITIVE"
    quote_override = captured["price_override_by_symbol"]["NVDA"]
    assert quote_override["price"] == 101.0
    assert quote_override["anchor_spot"] == 100.0


def test_hybrid_rejects_stale_quote_instead_of_using_anchor_spot(monkeypatch):
    import json
    from app.engines import analyst

    class _Row:
        _mapping = {
            "symbol": "NVDA", "region": "us", "run_ts": "2026-07-01T00:00:00+00:00",
            "view": "NEGATIVE", "conviction": 35, "thesis": "relative view",
            "target_range": json.dumps({"low": 90, "base": 120, "high": 150}),
            "price_snapshot": json.dumps({"price": 100}), "upside_pct": 0.2,
            "checklist_json": json.dumps({
                "p_beat_sector_pct": 35,
                "absolute_return_distribution": {
                    "convention": "annual_total_return", "horizon_years": 1,
                    "p10": -0.2, "p50": 0.08, "p90": 0.3,
                },
            }),
            "thesis_json": None, "model_version": "expectations_engine:v1",
        }

    class _Result:
        def fetchone(self): return _Row()
    class _Conn:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, *args, **kwargs): return _Result()
    class _Engine:
        def connect(self): return _Conn()

    monkeypatch.setattr("app.db.get_engine", lambda: _Engine())
    monkeypatch.setattr(analyst, "_fresh_hybrid_quote", lambda symbol: {
        "ok": False, "reason": "fresh_quote_stale", "age_hours": 240.0,
    })
    out = analyst.run_hybrid_analyst("NVDA", persist_outputs=False)
    assert out["ok"] is False
    assert out["error"] == "hybrid_fresh_quote_unavailable"
    assert out["anchor_spot"] == 100.0


def test_fresh_hybrid_quote_enforces_real_96_hour_boundary(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.engines import analyst

    now = datetime.now(timezone.utc)
    monkeypatch.setattr(
        "app.integrations.fmp.get_quote",
        lambda symbol: {"price": 101.0, "timestamp": (now - timedelta(hours=95)).timestamp()},
    )
    assert analyst._fresh_hybrid_quote("NVDA")["ok"] is True

    monkeypatch.setattr(
        "app.integrations.fmp.get_quote",
        lambda symbol: {"price": 101.0, "timestamp": (now - timedelta(hours=97)).timestamp()},
    )
    stale = analyst._fresh_hybrid_quote("NVDA")
    assert stale["ok"] is False
    assert stale["reason"] == "fresh_quote_stale"


def test_hybrid_wrapper_rejects_public_success_with_zero_rows(monkeypatch):
    from app.engines import analyst

    monkeypatch.setattr(analyst, "_fresh_hybrid_quote", lambda symbol: {
        "ok": True, "price": 101.0, "source": "FMP_STABLE_QUOTE",
        "asof_ts": "2026-08-18T12:00:00+00:00",
    })
    monkeypatch.setattr(
        analyst,
        "run_analyst_latest",
        lambda **kwargs: {
            "ok": True, "evaluation_rows": [],
            "failures": [{"symbol": "NVDA", "error": "hybrid_lead_analyst_incomplete"}],
        },
    )
    # No engine row is sufficient to exercise the plain-LA branch of the
    # wrapper; the acceptance contract is identical for either branch.
    class _Result:
        def fetchone(self): return None
    class _Conn:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, *args, **kwargs): return _Result()
    class _Engine:
        def connect(self): return _Conn()
    monkeypatch.setattr("app.db.get_engine", lambda: _Engine())

    out = analyst.run_hybrid_analyst("NVDA", persist_outputs=False)
    assert out["ok"] is False
    assert out["error"] == "hybrid_analysis_not_accepted"


# ── trigger: thin engine row → enqueue hybrid (flag on) ──────────────────────

def _patch_common(monkeypatch, cached, is_pro=True):
    monkeypatch.setattr("app.engines.analyst.get_research", lambda **kw: cached, raising=False)
    monkeypatch.setattr(ae, "_is_ipo_symbol", lambda s, r: False)
    monkeypatch.setenv("LEAD_ANALYST_ENABLED", "1")
    monkeypatch.setattr("app.engines.billing.is_plan_at_least", lambda u, t: is_pro, raising=False)


def test_thin_row_without_absolute_distribution_enqueues_plain_when_flag_on(monkeypatch):
    _patch_common(monkeypatch, {"model_version": "expectations_engine:v1", "checklist_json": {}})
    monkeypatch.setattr(ae, "HYBRID_RESEARCH_ENABLED", True)

    submitted = {}

    class _State:
        run_id = "r1"

    def fake_submit(*, job_name, fn, payload, max_attempts, idempotency_key):
        submitted.update(job_name=job_name, idem=idempotency_key, payload=payload)
        return _State()

    monkeypatch.setattr("app.workers.durable_jobs.queue.submit", fake_submit)
    monkeypatch.setattr("app.engines.analysis_eligibility.upsert_recently_researched",
                        lambda *a, **k: None, raising=False)

    out = ae.ensure_analysis_for_click("u1", "NVDA", "us")
    assert out["status"] == "pending"
    assert submitted["job_name"] == "analyst.click"
    assert submitted["idem"].startswith("click:u1:NVDA")


def test_thin_row_with_valid_absolute_distribution_enqueues_hybrid(monkeypatch):
    _patch_common(monkeypatch, {
        "model_version": "expectations_engine:v1",
        "target_range": {"low": 90, "base": 110, "high": 130},
        "checklist_json": {"absolute_return_distribution": {
            "convention": "annual_total_return",
            "horizon_years": 1,
            "p10": -0.2,
            "p50": 0.08,
            "p90": 0.3,
        }},
    })
    monkeypatch.setattr(ae, "HYBRID_RESEARCH_ENABLED", True)
    submitted = {}

    class _State:
        run_id = "r2"

    def fake_submit(*, job_name, fn, payload, max_attempts, idempotency_key):
        submitted.update(job_name=job_name, idem=idempotency_key)
        return _State()

    monkeypatch.setattr("app.workers.durable_jobs.queue.submit", fake_submit)
    monkeypatch.setattr(
        "app.engines.analysis_eligibility.upsert_recently_researched",
        lambda *a, **k: None, raising=False,
    )
    out = ae.ensure_analysis_for_click("u1", "NVDA", "us")
    assert out["status"] == "pending"
    assert submitted["job_name"] == "analyst.hybrid"
    assert submitted["idem"].startswith("hybrid:u1:NVDA")


def test_thin_row_is_ready_when_flag_off(monkeypatch):
    _patch_common(monkeypatch, {"model_version": "expectations_engine:v1", "checklist_json": {}})
    monkeypatch.setattr(ae, "HYBRID_RESEARCH_ENABLED", False)
    out = ae.ensure_analysis_for_click("u1", "NVDA", "us")
    assert out == {"status": "ready", "cached": True}


def test_deep_row_is_ready_even_with_flag_on(monkeypatch):
    _patch_common(monkeypatch, {"model_version": "hybrid:v1", "checklist_json": {"scorecard": {"v": 1}}})
    monkeypatch.setattr(ae, "HYBRID_RESEARCH_ENABLED", True)
    out = ae.ensure_analysis_for_click("u1", "NVDA", "us")
    assert out == {"status": "ready", "cached": True}
