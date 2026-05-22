"""Tests for the analyst.click worker handler + ensure_analysis_for_click
idempotency fix (2026-05-22 NCLH incident).

Verifies:
  1. The handler is registered under the static name "analyst.click".
  2. Handler extracts symbol from payload and dispatches to run_analyst_latest.
  3. Handler returns ok=False when symbol missing.
  4. ensure_analysis_for_click uses idempotency_key = click:{user}:{sym}:{region}:{date}
     so repeat calls within the same UTC day reuse the existing queue row
     instead of spawning a new one.
"""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest


def test_analyst_click_handler_is_registered():
    """The "analyst.click" key must exist in the worker registry."""
    from app.workers.runner import _payload_handlers
    handlers = _payload_handlers()
    assert "analyst.click" in handlers
    assert callable(handlers["analyst.click"])


def test_handler_dispatches_to_run_analyst_latest_with_symbol():
    from app.workers.runner import _payload_handlers
    handler = _payload_handlers()["analyst.click"]

    captured = {}

    def fake_run_latest(*, symbols_override=None, user_id=None, region=None, **kw):
        captured["symbols_override"] = symbols_override
        captured["user_id"] = user_id
        captured["region"] = region
        return {"ok": True, "symbols": symbols_override}

    with patch("app.engines.analyst.run_analyst_latest", fake_run_latest):
        result = handler({
            "symbol": "nclh",  # case is normalized to upper
            "user_id": "u1",
            "region": "us",
        })

    assert result["ok"] is True
    assert captured["symbols_override"] == ["NCLH"]
    assert captured["user_id"] == "u1"
    assert captured["region"] == "us"


def test_handler_missing_symbol_returns_error():
    from app.workers.runner import _payload_handlers
    handler = _payload_handlers()["analyst.click"]
    out = handler({"user_id": "u1"})
    assert out["ok"] is False
    assert out["error"] == "missing_symbol"


def test_handler_empty_symbol_returns_error():
    from app.workers.runner import _payload_handlers
    handler = _payload_handlers()["analyst.click"]
    out = handler({"symbol": "   ", "user_id": "u1"})
    assert out["ok"] is False


def test_idempotency_key_format_in_ensure_analysis_for_click():
    """Repeat click within the same UTC day should produce the same
    idempotency_key, so durable_jobs.enqueue's dedup path is triggered."""
    from app.engines import analysis_eligibility as ae

    captured_keys: list[str] = []

    class _FakeQueue:
        def submit(self, *, job_name, fn, payload, max_attempts, idempotency_key):
            captured_keys.append(idempotency_key)
            return MagicMock(run_id="rid-123")

    fake_queue = _FakeQueue()

    # All deps mocked so we go through the enqueue path.
    with patch("app.engines.analysis_eligibility._run_latest_imported", create=True), \
         patch("app.workers.durable_jobs.queue", fake_queue), \
         patch("app.engines.analyst.get_research", return_value=None), \
         patch("app.engines.billing.is_plan_at_least", return_value=True), \
         patch("app.engines.coverage_manager.upsert_recently_researched"), \
         patch("app.engines.analyst_progress.start_run"), \
         patch.dict("os.environ", {"LEAD_ANALYST_ENABLED": "1"}):
        result1 = ae.ensure_analysis_for_click(
            user_id="u1", symbol="NCLH", region="us",
        )
        result2 = ae.ensure_analysis_for_click(
            user_id="u1", symbol="NCLH", region="us",
        )

    # Both calls should have produced an idempotency_key with the same format
    today_str = datetime.now(timezone.utc).strftime("%Y%m%d")
    expected = f"click:u1:NCLH:us:{today_str}"
    assert len(captured_keys) == 2
    assert captured_keys[0] == expected
    assert captured_keys[1] == expected
    assert captured_keys[0] == captured_keys[1]
    # Both returned ready/pending — the queue's idempotency handling
    # (real durable_jobs.enqueue) would return the same RunState on the
    # second call. Here we just verify the route's *output* shape stays
    # consistent.
    assert result1["status"] in ("pending", "ready")
    assert result2["status"] in ("pending", "ready")


def test_idempotency_key_differs_across_users_or_symbols():
    """Different (user, symbol, region) tuples must produce DIFFERENT keys."""
    from app.engines import analysis_eligibility as ae

    captured_keys: list[str] = []

    class _FakeQueue:
        def submit(self, *, job_name, fn, payload, max_attempts, idempotency_key):
            captured_keys.append(idempotency_key)
            return MagicMock(run_id="rid")

    fake_queue = _FakeQueue()
    with patch("app.workers.durable_jobs.queue", fake_queue), \
         patch("app.engines.analyst.get_research", return_value=None), \
         patch("app.engines.billing.is_plan_at_least", return_value=True), \
         patch("app.engines.coverage_manager.upsert_recently_researched"), \
         patch("app.engines.analyst_progress.start_run"), \
         patch.dict("os.environ", {"LEAD_ANALYST_ENABLED": "1"}):
        ae.ensure_analysis_for_click(user_id="u1", symbol="NCLH", region="us")
        ae.ensure_analysis_for_click(user_id="u2", symbol="NCLH", region="us")
        ae.ensure_analysis_for_click(user_id="u1", symbol="AAPL", region="us")
        ae.ensure_analysis_for_click(user_id="u1", symbol="NCLH", region="eu")

    assert len(set(captured_keys)) == 4  # all unique
