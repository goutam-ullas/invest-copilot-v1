"""Phase 7.51b — chat tool symbol-coverage gate tests.

Forensic, peer comparison, and valuation deep-dive tools are free for
covered symbols and return an `unlock_required` response for uncovered
symbols. The chat agent surfaces that message to the user and offers
the unlock CTA.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations
from app.engines.copilot_tools import run_tool


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.wallet.get_engine", lambda: eng)
    monkeypatch.setenv("WALLET_ENFORCEMENT_ENABLED", "1")
    return eng


def _seed_coverage(eng, user_id: str, symbol: str):
    """Helper: pay $5 to debit_analysis on `symbol` so it's covered."""
    from app.engines.wallet import credit_wallet, debit_analysis_or_402
    credit_wallet(user_id, 1000, reason="topup", ref_type="stripe", ref_id=f"pi_{symbol}")
    debit_analysis_or_402(
        user_id, ref_id=f"analysis:r:{symbol}",
        metadata={"symbol": symbol, "region": "us"},
    )


# ---------------------------------------------------------------------------
# unlock_required when symbol uncovered
# ---------------------------------------------------------------------------

def test_forensic_check_returns_unlock_required_for_uncovered_symbol(db_engine, monkeypatch):
    # Stub etf check to return False (treat as a stock)
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)

    result = run_tool("forensic_check", {"symbol": "MSFT"}, user_id="u_uncov")
    assert result["ok"] is True  # tool ran, just returned a coverage error
    inner = result["result"]
    assert inner["type"] == "unlock_required"
    assert inner["symbol"] == "MSFT"
    assert inner["cost_cents"] == 500
    assert inner["tool"] == "forensic_check"
    assert "MSFT" in inner["user_message"]
    assert "$5" in inner["user_message"]


def test_peer_comparison_returns_unlock_required_for_uncovered_symbol(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)

    result = run_tool("peer_comparison", {"symbol": "TSLA"}, user_id="u_uncov2")
    inner = result["result"]
    assert inner["type"] == "unlock_required"
    assert inner["symbol"] == "TSLA"
    assert inner["tool"] == "peer_comparison"


def test_valuation_deep_dive_returns_unlock_required_for_uncovered_symbol(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)

    result = run_tool("valuation_deep_dive", {"symbol": "AMD"}, user_id="u_uncov3")
    inner = result["result"]
    assert inner["type"] == "unlock_required"
    assert inner["symbol"] == "AMD"
    assert inner["tool"] == "valuation_deep_dive"


# ---------------------------------------------------------------------------
# Tools run normally (no unlock_required) when symbol IS covered
# ---------------------------------------------------------------------------

def test_forensic_check_proceeds_when_symbol_covered(db_engine, monkeypatch):
    """When the symbol is covered, the gate returns None and the tool
    proceeds to its normal logic (which may itself fail in the test
    environment due to missing forensic data — what matters is that
    we did NOT short-circuit with `unlock_required`)."""
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)
    # Stub fetch_forensic_signals so the tool returns a clean result.
    import app.engines.copilot_tools as ct
    monkeypatch.setattr(
        "app.engines.forensic_signals.fetch_forensic_signals",
        lambda sym: {"ok": True, "piotroski": 7},
    )

    _seed_coverage(db_engine, "u_cov_a", "MSFT")
    result = run_tool("forensic_check", {"symbol": "MSFT"}, user_id="u_cov_a")
    inner = result["result"]
    assert inner.get("type") != "unlock_required", inner
    assert inner["type"] == "forensic_check"
    assert inner["symbol"] == "MSFT"


# ---------------------------------------------------------------------------
# Gate skipped when enforcement disabled or user_id missing
# ---------------------------------------------------------------------------

def test_gate_skipped_when_enforcement_disabled(db_engine, monkeypatch):
    monkeypatch.setenv("WALLET_ENFORCEMENT_ENABLED", "0")
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)
    monkeypatch.setattr(
        "app.engines.forensic_signals.fetch_forensic_signals",
        lambda sym: {"ok": True, "piotroski": 6},
    )
    result = run_tool("forensic_check", {"symbol": "GOOGL"}, user_id="u_anyone")
    inner = result["result"]
    # Enforcement off → no unlock_required even though uncovered.
    assert inner.get("type") != "unlock_required"


def test_gate_skipped_when_user_id_missing(db_engine, monkeypatch):
    """Internal/legacy callers without a user_id (e.g. ops scripts)
    should not be blocked by the coverage gate."""
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)
    monkeypatch.setattr(
        "app.engines.forensic_signals.fetch_forensic_signals",
        lambda sym: {"ok": True, "piotroski": 5},
    )
    result = run_tool("forensic_check", {"symbol": "NVDA"}, user_id=None)
    inner = result["result"]
    assert inner.get("type") != "unlock_required"


# ---------------------------------------------------------------------------
# Pro users bypass the gate entirely (regression for the 2026-05-18 bug
# where the chat path paywalled Pro users on tools they could already
# access for free via the symbol page).
# ---------------------------------------------------------------------------

def test_pro_user_bypasses_coverage_gate(db_engine, monkeypatch):
    """A Pro user should NOT see unlock_required even on an uncovered
    symbol. Their plan grants unlimited deep-research access."""
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)
    monkeypatch.setattr(
        "app.engines.forensic_signals.fetch_forensic_signals",
        lambda sym: {"ok": True, "piotroski": 8},
    )
    # Pretend this user is on Pro.
    monkeypatch.setattr(
        "app.engines.billing.is_plan_at_least",
        lambda uid, tier: tier in ("starter", "pro"),
    )
    result = run_tool("valuation_deep_dive", {"symbol": "NVDA"}, user_id="u_pro_user")
    inner = result["result"]
    assert inner.get("type") != "unlock_required", inner


def test_starter_user_still_sees_unlock_required(db_engine, monkeypatch):
    """Counterpart: confirm Starter users still hit the gate
    (otherwise the Pro bypass would have over-applied)."""
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)
    monkeypatch.setattr(
        "app.engines.billing.is_plan_at_least",
        lambda uid, tier: tier == "starter",  # Pro check returns False
    )
    result = run_tool("valuation_deep_dive", {"symbol": "NVDA"}, user_id="u_starter")
    inner = result["result"]
    assert inner["type"] == "unlock_required"


# ---------------------------------------------------------------------------
# ETF short-circuit beats coverage gate (existing behaviour preserved)
# ---------------------------------------------------------------------------

def test_etf_short_circuit_beats_coverage_gate(db_engine, monkeypatch):
    """ETFs already short-circuit with a friendly redirect message
    BEFORE the coverage gate fires. This stays true in 7.51b."""
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: True)
    result = run_tool("forensic_check", {"symbol": "QQQ"}, user_id="u_etf")
    inner = result["result"]
    assert inner.get("is_etf") is True
    assert inner.get("type") != "unlock_required"
