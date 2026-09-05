"""Phase 0 of the driver-model plan (2026-09-05), decision 1: the Lead Analyst
retires from the user path outright.

Three properties, each verified by breaking it (see the plan's mutation rule):
  1. a single-symbol read is engine-only by default;
  2. a symbol-page cache miss enqueues the deterministic engine run, never the
     Lead Analyst or the hybrid pass;
  3. the click path has no code path into the Lead Analyst at all.
"""
from __future__ import annotations

import re
from pathlib import Path


def test_single_symbol_read_is_engine_only_by_default(monkeypatch):
    from app.engines.expectations import read_pref as rp
    monkeypatch.delenv("XE_SYMBOL_READ_ENGINE_ONLY", raising=False)
    assert rp.engine_only() is True
    assert rp.mv_filter(engine_only=True) == "model_version = 'expectations_engine:v1'"
    assert rp.mv_prefer_order(engine_only=True) == ""


def test_engine_only_switch_can_be_turned_off(monkeypatch):
    from app.engines.expectations import read_pref as rp
    monkeypatch.setenv("XE_SYMBOL_READ_ENGINE_ONLY", "0")
    assert rp.engine_only() is False
    # and the mixed allowlist still exists for a rollback
    monkeypatch.setenv("XE_READ_PREFER_ENGINE", "1")
    monkeypatch.setenv("XE_READ_PREFER_HYBRID", "0")
    assert "lead_analyst:v1" in rp.mv_filter()


def test_engine_preference_default_is_on(monkeypatch):
    from app.engines.expectations import read_pref as rp
    monkeypatch.delenv("XE_READ_PREFER_ENGINE", raising=False)
    assert rp.prefer_engine() is True


def test_cache_miss_enqueues_engine_run_not_lead_analyst(monkeypatch):
    import app.engines.analysis_eligibility as ae
    monkeypatch.setattr("app.engines.analyst.get_research",
                        lambda symbol, region, user_id: None)
    monkeypatch.setattr("app.engines.billing.is_plan_at_least", lambda u, t: True)
    monkeypatch.setattr(ae, "_is_ipo_symbol", lambda s, r: False)
    # Even with the old switches ON, nothing routes to the LA or hybrid.
    monkeypatch.setenv("LEAD_ANALYST_ENABLED", "1")
    monkeypatch.setattr(ae, "HYBRID_RESEARCH_ENABLED", True)

    submitted = {}
    class _State:
        run_id = "run-xe-1"
    def _submit(*, job_name, fn, payload, max_attempts, idempotency_key):
        submitted.update(job_name=job_name, fn=fn, payload=payload, idem=idempotency_key)
        return _State()
    monkeypatch.setattr("app.workers.durable_jobs.queue.submit", _submit)

    calls = []
    monkeypatch.setattr(
        "app.engines.expectations.expectations_pipeline.run_symbol_batch",
        lambda syms, region, **kw: calls.append((syms, region, kw)) or {"ok": True})

    out = ae.ensure_analysis_for_click("pro1", "tsm", "us")
    assert out["status"] == "pending" and out["run_id"] == "run-xe-1"
    assert submitted["job_name"] == "xe.symbol"
    assert submitted["idem"].startswith("xe:pro1:TSM:us:")
    assert submitted["payload"]["symbol"] == "TSM"
    # the enqueued fn is the deterministic engine, with the LLM seats off
    submitted["fn"]()
    assert calls == [(["TSM"], "us", {"run_llm": False})]


def test_worker_registers_the_engine_handler():
    from app.workers.runner import _payload_handlers
    handlers = _payload_handlers()
    assert "xe.symbol" in handlers and callable(handlers["xe.symbol"])


def _code_only(path: Path) -> str:
    """Source with comments and docstrings removed, so the guard judges what
    runs, not what a comment remembers."""
    import ast
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (isinstance(body, list) and body and isinstance(body[0], ast.Expr)
                and isinstance(getattr(body[0], "value", None), ast.Constant)
                and isinstance(body[0].value.value, str)):
            body.pop(0)
    return ast.unparse(tree)


def test_click_path_has_no_route_into_the_lead_analyst():
    src = Path(__file__).resolve().parents[1] / "app" / "engines" / "analysis_eligibility.py"
    text = _code_only(src)
    for needle in ("run_analyst_latest", "run_hybrid_analyst", "la_paused", "analyst.click", "analyst.hybrid"):
        assert needle not in text, f"click path still references {needle!r}"
    # the click enqueues the deterministic engine with the LLM seats off
    assert "expectations_pipeline import run_symbol_batch" in text
    assert re.search(r"\(\[sym\], region, run_llm=False\)", text)
