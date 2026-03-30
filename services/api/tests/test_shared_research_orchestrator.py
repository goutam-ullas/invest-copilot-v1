from __future__ import annotations

import pytest


def test_run_domain_packet_success(monkeypatch):
    """Mock a successful domain function call."""
    from app.engines.shared_research_orchestrator import _run_domain_packet

    def mock_subprocess(fn, kwargs, timeout_seconds):
        return fn(**kwargs)

    monkeypatch.setattr(
        "app.engines.shared_research_orchestrator._run_in_subprocess_with_timeout",
        mock_subprocess,
    )

    def fake_analyst(symbol="AAPL", **kwargs):
        return {"symbol": symbol, "quality_score": 78, "ok": True}

    result, error, attempts = _run_domain_packet(
        domain="fundamentals",
        symbol="AAPL",
        region="us",
        user_id="test",
        fn=fake_analyst,
        timeout_seconds=30,
        retries=2,
        retry_backoff_seconds=0,
    )
    assert error is None
    assert result["symbol"] == "AAPL"
    assert attempts == 1


def test_run_domain_packet_retries_on_failure(monkeypatch):
    """Function fails on first call, succeeds on second."""
    from app.engines.shared_research_orchestrator import _run_domain_packet

    call_count = {"n": 0}

    def mock_subprocess(fn, kwargs, timeout_seconds):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise RuntimeError("transient failure")
        return fn(**kwargs)

    monkeypatch.setattr(
        "app.engines.shared_research_orchestrator._run_in_subprocess_with_timeout",
        mock_subprocess,
    )

    def fake_analyst(symbol="AAPL", **kwargs):
        return {"symbol": symbol, "ok": True}

    result, error, attempts = _run_domain_packet(
        domain="fundamentals",
        symbol="AAPL",
        region="us",
        user_id="test",
        fn=fake_analyst,
        timeout_seconds=30,
        retries=3,
        retry_backoff_seconds=0,
    )
    assert error is None
    assert attempts == 2
    assert result["ok"] is True


def test_run_domain_packet_all_fail(monkeypatch):
    """Function always fails → returns error after max retries."""
    from app.engines.shared_research_orchestrator import _run_domain_packet

    def mock_subprocess(fn, kwargs, timeout_seconds):
        raise RuntimeError("persistent failure")

    monkeypatch.setattr(
        "app.engines.shared_research_orchestrator._run_in_subprocess_with_timeout",
        mock_subprocess,
    )

    def fake_analyst(**kwargs):
        return {"ok": True}

    result, error, attempts = _run_domain_packet(
        domain="fundamentals",
        symbol="AAPL",
        region="us",
        user_id="test",
        fn=fake_analyst,
        timeout_seconds=30,
        retries=2,
        retry_backoff_seconds=0,
    )
    assert error is not None
    assert "persistent failure" in error
    assert attempts >= 2
    assert result == {} or result is None or not result.get("ok")
