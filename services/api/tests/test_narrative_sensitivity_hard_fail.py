"""Bug 6 — narrative_sensitivity_drivers hard-fail enforcement.

Original failure (observed in prod, NVDA refresh post-`e47ac8ca`):
the agent submits empty `narrative_sensitivity_drivers` 3 times in a
row, the agentic loop's force-accept path kicks in and persists a
verdict with `narrative_sensitivity=None`, and the user-facing
Sensitivity Drivers chart never populates.

Fix layers exercised here:
  1. `call_claude_agentic` detects narrative_sensitivity_drivers as the
     terminating failure cause, marks the verdict `_finalize_failed=True`
     and `ok=False` (instead of force-accepting).
  2. `persist_verdict` early-returns False when `_finalize_failed=True`,
     leaving the prior `analyst_research` row in place.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest


class _StubSettings:
    """Overrides named here; everything else falls through to real settings.

    A hand-built SimpleNamespace has to be extended every time the code under
    test reads a new setting, and it fails as an AttributeError deep inside the
    loop rather than as a clear "your stub is stale". That already happened
    twice — `LA_FINALIZE_REPAIR_MODEL` (added 2026-05-21) broke both tests in
    this file. Delegating keeps the stub honest as config grows.
    """

    def __init__(self, **overrides):
        self._overrides = overrides

    def __getattr__(self, name):
        if name in self._overrides:
            return self._overrides[name]
        from app.core.config import settings as _real
        return getattr(_real, name)


# ---------------------------------------------------------------------------
# Layer 1 — agentic loop hard-fails when retries exceeded with NSD missing
# ---------------------------------------------------------------------------


class _FakeToolUse:
    type = "tool_use"

    def __init__(self, name: str, inp: dict, tool_id: str = "t1"):
        self.name = name
        self.input = inp
        self.id = tool_id


class _FakeUsage:
    def __init__(
        self,
        input_tokens: int = 100,
        output_tokens: int = 50,
        cache_read: int = 0,
        cache_creation: int = 0,
    ):
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.cache_read_input_tokens = cache_read
        self.cache_creation_input_tokens = cache_creation


class _FakeResponse:
    def __init__(self, content):
        self.content = content
        self.usage = _FakeUsage()


def _fake_finalize_input(drivers=None):
    """Build a finalize_report tool_use payload with the given drivers."""
    return {
        "view": "POSITIVE",
        "conviction_score": 60,
        "target_base": 110.0,
        "target_low": 80.0,
        "target_high": 140.0,
        "thesis": "Test thesis",
        "methodology_used": ["dcf"],
        "explanation_short": "Test",
        "variant_perception": "test",
        "narrative_sensitivity_drivers": drivers if drivers is not None else [],
    }


def test_agentic_loop_hard_fails_when_nsd_empty_after_retries(monkeypatch):
    """Agent submits empty drivers 3 times. Loop's narrative-sensitivity
    detection must mark the verdict `_finalize_failed=True` rather than
    force-accept the broken verdict.

    The hard-fail is now opt-in: it was retired as a default alongside the
    required `narrative_sensitivity_drivers` field. `_NSD_HARD_FAIL` is a
    local read of `LA_NSD_HARD_FAIL` (default "0") inside
    `call_claude_agentic`, evaluated per call, so setting the env var here
    takes effect. The default force-accept behaviour is covered by
    `test_agentic_loop_force_accepts_other_reconciliation_failures`.
    """
    import app.integrations.openai_llm as openai_llm

    monkeypatch.setenv("LA_NSD_HARD_FAIL", "1")

    # Stub settings (frozen dataclass) by replacing the module reference
    # with a permissive SimpleNamespace.
    monkeypatch.setattr(
        openai_llm,
        "settings",
        _StubSettings(ANTHROPIC_API_KEY="fake-key", ADVISOR_MODEL="claude-fake",
                      LA_FINALIZE_REPAIR_MODEL=None),
    )

    call_count = {"n": 0}

    class _FakeClient:
        def __init__(self, **kw):
            self.messages = self

        def create(self, **kw):
            # Always return finalize_report with empty drivers — the
            # tool_executor handler returns reconciliation_ok=False
            # and the loop should retry up to the cap then hard-fail.
            call_count["n"] += 1
            return _FakeResponse([
                _FakeToolUse(
                    "finalize_report",
                    _fake_finalize_input(drivers=[]),
                    tool_id=f"t{call_count['n']}",
                )
            ])

    import anthropic as _anthropic_mod
    monkeypatch.setattr(_anthropic_mod, "Anthropic", _FakeClient)

    # tool_executor: invoke the real finalize handler so we get the
    # narrative_sensitivity_drivers rejection. Fed empty drivers it
    # returns the structured reconciliation_ok=False payload.
    from app.engines.analyst_tools import _handle_finalize_report

    def _executor(name, inp):
        if name == "finalize_report":
            return _handle_finalize_report(dict(inp), run_overrides={})
        return {"ok": True}

    verdict = openai_llm.call_claude_agentic(
        system="x",
        initial_message="y",
        tools=[{"name": "finalize_report", "description": "z",
                "input_schema": {"type": "object"}}],
        tool_executor=_executor,
        max_iterations=10,
        terminal_tool="finalize_report",
        model="claude-fake",
    )

    # Hard-fail contract: ok=False, _finalize_failed=True, error names the cause.
    assert verdict.get("ok") is False
    assert verdict.get("_finalize_failed") is True
    assert verdict.get("error") == "narrative_sensitivity_drivers_required_after_retries"
    # Reconciliation errors are surfaced for ops triage.
    assert verdict.get("_reconciliation_errors")
    assert any(
        "narrative_sensitivity_drivers" in e
        for e in verdict["_reconciliation_errors"]
    )
    # Three calls — initial + 2 retries; force-accept fires on retry 3.
    assert call_count["n"] >= 3
    # Loop did NOT mark `_reconciliation_forced` — that's the legacy
    # path we explicitly bypassed for this failure mode.
    assert not verdict.get("_reconciliation_forced")


def test_agentic_loop_force_accepts_other_reconciliation_failures(monkeypatch):
    """Symmetric guarantee: when the failure is NOT narrative_sensitivity
    (e.g. probability sums or scenario blends), the legacy force-accept
    path still fires after retries. We don't want to over-fire the
    hard-fail and break unrelated callers."""
    import app.integrations.openai_llm as openai_llm

    monkeypatch.setattr(
        openai_llm,
        "settings",
        _StubSettings(ANTHROPIC_API_KEY="fake-key", ADVISOR_MODEL="claude-fake",
                      LA_FINALIZE_REPAIR_MODEL=None),
    )

    call_count = {"n": 0}

    class _FakeClient:
        def __init__(self, **kw):
            self.messages = self

        def create(self, **kw):
            call_count["n"] += 1
            return _FakeResponse([
                _FakeToolUse(
                    "finalize_report",
                    _fake_finalize_input(),
                    tool_id=f"t{call_count['n']}",
                )
            ])

    import anthropic as _anthropic_mod
    monkeypatch.setattr(_anthropic_mod, "Anthropic", _FakeClient)

    # Synthetic executor that always returns a non-NSD reconciliation failure.
    def _executor(name, inp):
        return {
            "ok": False,
            "finalized": False,
            "reconciliation_ok": False,
            "errors": ["expected_price_mismatch: probabilities × prices != expected"],
            "instruction": "fix it",
            "last_attempt": dict(inp),
        }

    verdict = openai_llm.call_claude_agentic(
        system="x",
        initial_message="y",
        tools=[{"name": "finalize_report", "description": "z",
                "input_schema": {"type": "object"}}],
        tool_executor=_executor,
        max_iterations=10,
        terminal_tool="finalize_report",
        model="claude-fake",
    )

    # Legacy path: _reconciliation_forced=True, NOT _finalize_failed.
    assert verdict.get("_reconciliation_forced") is True
    assert verdict.get("_finalize_failed") is None or verdict.get("_finalize_failed") is False
    assert verdict.get("ok") is not False  # not flipped to False


# ---------------------------------------------------------------------------
# Layer 1b — persist_verdict early-returns when _finalize_failed=True
# ---------------------------------------------------------------------------


def test_persist_verdict_skips_when_finalize_failed_flag_set(monkeypatch):
    """When the loop hard-fails, persist must NOT write a row — leaving
    the prior `analyst_research` row as the source of truth."""
    write_called = {"yes": False}

    def _stub_write_research(**kwargs):
        write_called["yes"] = True

    monkeypatch.setattr(
        "app.engines.analyst_modules.persistence.write_research",
        _stub_write_research,
    )

    from app.engines.lead_analyst import persist_verdict

    verdict = {
        "view": "POSITIVE",
        "conviction_score": 60,
        "thesis": "...",
        "target_base": 110.0,
        # The hallmarks of a hard-fail verdict from openai_llm.
        "_finalize_failed": True,
        "ok": False,
        "error": "narrative_sensitivity_drivers_required_after_retries",
        "_finalize_retries": 3,
        "_reconciliation_errors": [
            "narrative_sensitivity_drivers invalid: Need 4-8 narrative drivers; got 0."
        ],
    }
    ok = persist_verdict("NVDA", verdict, sector="Technology", price=100.0)

    # Returns False so callers know the row was NOT written.
    assert ok is False
    # write_research must not have been invoked — prior row stands.
    assert write_called["yes"] is False


def test_persist_verdict_proceeds_when_finalize_failed_absent(monkeypatch):
    """Sanity check: the new gate fires only on `_finalize_failed=True`.
    A normal verdict (force-accepted reconciliation, missing flag, etc.)
    must still write a row."""
    captured: dict = {}
    monkeypatch.setattr(
        "app.engines.analyst_modules.persistence.write_research",
        lambda **kwargs: captured.update(kwargs),
    )
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: None,
    )

    class _StubConn:
        def execute(self, *_a, **_k):
            class _R:
                def fetchone(self):
                    return (1,)
            return _R()
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(
        "app.db.get_engine",
        lambda: type("E", (), {"connect": lambda self: _StubConn()})(),
    )
    monkeypatch.setattr(
        "app.engines.symbol_priority.mark_refreshed",
        lambda *a, **k: None,
    )

    from app.engines.lead_analyst import persist_verdict

    verdict = {
        "view": "POSITIVE",
        "conviction_score": 60,
        "thesis": "...",
        "target_base": 110.0,
        # No _finalize_failed → normal write path.
    }
    ok = persist_verdict("NVDA", verdict, sector="Technology", price=100.0)
    assert ok is True
    assert captured  # write_research was called
