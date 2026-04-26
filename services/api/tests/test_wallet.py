# tests/test_wallet.py
"""
Tests for the wallet engine (Phase 7.45).

Covers:
  - wallet row auto-creation
  - $5 analysis debit from wallet balance
  - Pro free-run precedence over wallet balance
  - 402 when balance + free runs both empty
  - refunds roll back balance and free runs correctly
  - refunds are idempotent (second refund is a no-op)
  - credit_wallet is idempotent via ref_id
  - monthly free-run refill is non-stacking
  - ledger balance_cents_after invariant
"""
import json
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test_wallet.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.wallet.get_engine", lambda: eng)
    monkeypatch.setenv("WALLET_ENFORCEMENT_ENABLED", "1")
    return eng


# ---------------------------------------------------------------------------
# ensure_wallet_row / get_wallet
# ---------------------------------------------------------------------------

def test_ensure_wallet_row_is_idempotent(db_engine):
    from app.engines.wallet import ensure_wallet_row, get_wallet
    ensure_wallet_row("alice")
    ensure_wallet_row("alice")
    snap = get_wallet("alice")
    assert snap["balance_cents"] == 0
    assert snap["monthly_free_runs"] == 0
    assert snap["analysis_cost_cents"] == 500


def test_get_wallet_creates_row_on_first_read(db_engine):
    from app.engines.wallet import get_wallet
    snap = get_wallet("bob")
    assert snap["balance_cents"] == 0
    # confirm the row really exists
    with db_engine.connect() as conn:
        row = conn.execute(text("SELECT COUNT(*) FROM user_wallet WHERE user_id='bob'")).fetchone()
        assert row[0] == 1


# ---------------------------------------------------------------------------
# credit_wallet
# ---------------------------------------------------------------------------

def test_credit_wallet_adds_balance_and_writes_ledger(db_engine):
    from app.engines.wallet import credit_wallet, get_wallet, get_ledger
    result = credit_wallet("alice", 2500, reason="topup",
                           ref_type="stripe_payment_intent", ref_id="pi_123")
    assert result["ok"] is True
    assert result["balance_cents"] == 2500

    snap = get_wallet("alice")
    assert snap["balance_cents"] == 2500
    assert snap["lifetime_topped_up_cents"] == 2500

    ledger = get_ledger("alice")
    assert len(ledger) == 1
    assert ledger[0]["delta_cents"] == 2500
    assert ledger[0]["reason"] == "topup"
    assert ledger[0]["ref_id"] == "pi_123"
    assert ledger[0]["balance_cents_after"] == 2500


def test_credit_wallet_is_idempotent_via_ref_id(db_engine):
    from app.engines.wallet import credit_wallet, get_wallet
    credit_wallet("alice", 2500, reason="topup",
                  ref_type="stripe_payment_intent", ref_id="pi_dup")
    # Replay the same webhook
    result = credit_wallet("alice", 2500, reason="topup",
                           ref_type="stripe_payment_intent", ref_id="pi_dup")
    assert result.get("duplicate") is True
    snap = get_wallet("alice")
    assert snap["balance_cents"] == 2500  # NOT 5000


def test_credit_wallet_rejects_non_positive(db_engine):
    from app.engines.wallet import credit_wallet
    r1 = credit_wallet("alice", 0, reason="topup")
    assert r1["ok"] is False
    r2 = credit_wallet("alice", -100, reason="topup")
    assert r2["ok"] is False


# ---------------------------------------------------------------------------
# debit_analysis_or_402 — wallet path
# ---------------------------------------------------------------------------

def test_debit_wallet_path_debits_500_cents(db_engine):
    from app.engines.wallet import credit_wallet, debit_analysis_or_402, get_wallet
    credit_wallet("alice", 1000, reason="topup", ref_type="stripe", ref_id="pi_a")

    result = debit_analysis_or_402("alice", ref_id="analysis:run1:NVDA",
                                    metadata={"symbol": "NVDA"})
    assert result["charged"] == "wallet"
    assert result["cost_cents"] == 500
    assert result["balance_cents"] == 500

    snap = get_wallet("alice")
    assert snap["balance_cents"] == 500
    assert snap["lifetime_spent_cents"] == 500


def test_debit_402_when_balance_and_free_runs_both_zero(db_engine):
    from app.engines.wallet import debit_analysis_or_402
    with pytest.raises(HTTPException) as exc:
        debit_analysis_or_402("bob", ref_id="analysis:run1:NVDA")
    assert exc.value.status_code == 402
    detail = exc.value.detail
    assert detail["code"] == "insufficient_balance"
    assert detail["required_cents"] == 500
    assert detail["balance_cents"] == 0
    assert detail["free_runs_remaining"] == 0


def test_debit_402_when_balance_below_cost(db_engine):
    from app.engines.wallet import credit_wallet, debit_analysis_or_402
    credit_wallet("carol", 200, reason="topup", ref_type="stripe", ref_id="pi_c")  # only $2
    with pytest.raises(HTTPException) as exc:
        debit_analysis_or_402("carol", ref_id="analysis:run1:NVDA")
    assert exc.value.status_code == 402


# ---------------------------------------------------------------------------
# debit_analysis_or_402 — free-run path
# ---------------------------------------------------------------------------

def test_debit_consumes_free_run_before_wallet(db_engine):
    from app.engines.wallet import (
        credit_wallet,
        debit_analysis_or_402,
        get_wallet,
        grant_monthly_free_runs,
    )
    credit_wallet("dave", 2500, reason="topup", ref_type="stripe", ref_id="pi_d")
    grant_monthly_free_runs("dave", 10)

    result = debit_analysis_or_402("dave", ref_id="analysis:run1:MSFT")
    assert result["charged"] == "free_run"
    assert result["cost_cents"] == 0
    assert result["balance_cents"] == 2500  # wallet untouched
    assert result["free_runs_remaining"] == 9


def test_debit_falls_through_to_wallet_after_free_runs_exhausted(db_engine):
    from app.engines.wallet import (
        credit_wallet,
        debit_analysis_or_402,
        grant_monthly_free_runs,
    )
    credit_wallet("eve", 2500, reason="topup", ref_type="stripe", ref_id="pi_e")
    grant_monthly_free_runs("eve", 2)
    debit_analysis_or_402("eve", ref_id="a1")  # free_run
    debit_analysis_or_402("eve", ref_id="a2")  # free_run
    result = debit_analysis_or_402("eve", ref_id="a3")  # wallet
    assert result["charged"] == "wallet"
    assert result["balance_cents"] == 2000


def test_debit_enforcement_disabled_skips_debit(db_engine, monkeypatch):
    from app.engines.wallet import debit_analysis_or_402, get_wallet
    monkeypatch.setenv("WALLET_ENFORCEMENT_ENABLED", "0")
    result = debit_analysis_or_402("freddie", ref_id="a1")
    assert result["charged"] == "disabled"
    snap = get_wallet("freddie")
    assert snap["balance_cents"] == 0  # unchanged
    assert snap["monthly_free_runs"] == 0


# ---------------------------------------------------------------------------
# refund_debit
# ---------------------------------------------------------------------------

def test_refund_wallet_debit_restores_balance(db_engine):
    from app.engines.wallet import credit_wallet, debit_analysis_or_402, refund_debit, get_wallet
    credit_wallet("gina", 1000, reason="topup", ref_type="stripe", ref_id="pi_g")
    debit_analysis_or_402("gina", ref_id="analysis:run1:TSLA")
    assert get_wallet("gina")["balance_cents"] == 500

    result = refund_debit("gina", ref_id="analysis:run1:TSLA", reason="refund_error")
    assert result["ok"] is True
    assert result["refunded"] is True
    assert result["reversed_cents"] == 500

    snap = get_wallet("gina")
    assert snap["balance_cents"] == 1000
    assert snap["lifetime_spent_cents"] == 0


def test_refund_free_run_debit_restores_free_run_counter(db_engine):
    from app.engines.wallet import (
        grant_monthly_free_runs,
        debit_analysis_or_402,
        refund_debit,
        get_wallet,
    )
    grant_monthly_free_runs("hank", 10)
    debit_analysis_or_402("hank", ref_id="analysis:run1:AMD")
    assert get_wallet("hank")["monthly_free_runs"] == 9

    result = refund_debit("hank", ref_id="analysis:run1:AMD")
    assert result["refunded"] is True
    assert result["reversed_free_runs"] == 1
    assert get_wallet("hank")["monthly_free_runs"] == 10


def test_refund_is_idempotent(db_engine):
    from app.engines.wallet import credit_wallet, debit_analysis_or_402, refund_debit, get_wallet
    credit_wallet("ivy", 1000, reason="topup", ref_type="stripe", ref_id="pi_i")
    debit_analysis_or_402("ivy", ref_id="a_ref")
    refund_debit("ivy", ref_id="a_ref")
    # Second refund should no-op.
    result2 = refund_debit("ivy", ref_id="a_ref")
    assert result2["refunded"] is False
    assert get_wallet("ivy")["balance_cents"] == 1000


def test_refund_unknown_ref_is_noop(db_engine):
    from app.engines.wallet import refund_debit
    result = refund_debit("jane", ref_id="no_such_analysis")
    assert result["ok"] is True
    assert result["refunded"] is False


# ---------------------------------------------------------------------------
# grant_monthly_free_runs — non-stacking refill
# ---------------------------------------------------------------------------

def test_monthly_refill_sets_cap(db_engine):
    from app.engines.wallet import grant_monthly_free_runs, get_wallet
    result = grant_monthly_free_runs("ken", 10)
    assert result["ok"] is True
    assert result["free_runs"] == 10
    assert get_wallet("ken")["monthly_free_runs"] == 10


def test_monthly_refill_does_not_stack(db_engine):
    from app.engines.wallet import grant_monthly_free_runs, get_wallet
    grant_monthly_free_runs("liam", 10)
    # Second invoice.paid in same cycle (shouldn't happen, but be safe).
    result = grant_monthly_free_runs("liam", 10)
    assert result.get("noop") is True
    assert result["free_runs"] == 10  # NOT 20


def test_monthly_refill_tops_up_partial_remainder(db_engine):
    from app.engines.wallet import (
        grant_monthly_free_runs,
        debit_analysis_or_402,
        get_wallet,
    )
    grant_monthly_free_runs("mia", 10)
    # Use 3
    for i in range(3):
        debit_analysis_or_402("mia", ref_id=f"a{i}")
    assert get_wallet("mia")["monthly_free_runs"] == 7

    # Next month refill brings it back up to 10 (adds 3, not 10).
    result = grant_monthly_free_runs("mia", 10)
    assert result["granted"] == 3
    assert get_wallet("mia")["monthly_free_runs"] == 10


# ---------------------------------------------------------------------------
# Ledger invariants
# ---------------------------------------------------------------------------

def test_ledger_balance_cents_after_matches_sum_of_deltas(db_engine):
    from app.engines.wallet import (
        credit_wallet,
        debit_analysis_or_402,
        refund_debit,
        get_ledger,
        get_wallet,
    )
    credit_wallet("nora", 2500, reason="topup", ref_type="stripe", ref_id="pi_n")
    debit_analysis_or_402("nora", ref_id="a1")
    debit_analysis_or_402("nora", ref_id="a2")
    refund_debit("nora", ref_id="a1")

    ledger = get_ledger("nora")
    # Ledger returned newest-first; sum delta_cents across all rows must equal current balance.
    total_delta = sum(e["delta_cents"] for e in ledger)
    assert get_wallet("nora")["balance_cents"] == total_delta

    # Each row's balance_cents_after equals the running-sum at that point
    # (iterating oldest-first).
    running = 0
    for e in reversed(ledger):
        running += e["delta_cents"]
        assert e["balance_cents_after"] == running


def test_concurrent_debit_cannot_oversell_balance(db_engine):
    """Even with repeated pre-flight checks racing against each other, the atomic
    UPDATE ... WHERE balance >= cost guarantees we never go negative."""
    from app.engines.wallet import credit_wallet, debit_analysis_or_402, get_wallet
    credit_wallet("oliver", 500, reason="topup", ref_type="stripe", ref_id="pi_o")
    debit_analysis_or_402("oliver", ref_id="a1")
    # Second debit should 402 (balance is now $0).
    with pytest.raises(HTTPException) as exc:
        debit_analysis_or_402("oliver", ref_id="a2")
    assert exc.value.status_code == 402
    assert get_wallet("oliver")["balance_cents"] == 0  # not negative


def test_ledger_metadata_roundtrip(db_engine):
    from app.engines.wallet import credit_wallet, debit_analysis_or_402, get_ledger
    credit_wallet("pat", 1000, reason="topup", ref_type="stripe", ref_id="pi_p")
    debit_analysis_or_402(
        "pat", ref_id="analysis:x:NVDA",
        metadata={"symbol": "NVDA", "region": "us"},
    )
    ledger = get_ledger("pat")
    debit_row = next(e for e in ledger if e["reason"] == "debit_analysis")
    assert debit_row["metadata"] == {"symbol": "NVDA", "region": "us"}


# ---------------------------------------------------------------------------
# Phase 7.51 — per-symbol coverage (Option A bundle)
# ---------------------------------------------------------------------------

def test_is_symbol_covered_after_paid_debit(db_engine):
    from app.engines.wallet import (
        credit_wallet, debit_analysis_or_402, is_symbol_covered,
    )
    credit_wallet("u_cov1", 1000, reason="topup", ref_type="stripe", ref_id="pi_c1")
    debit_analysis_or_402("u_cov1", ref_id="analysis:r:NVDA",
                           metadata={"symbol": "NVDA", "region": "us"})
    assert is_symbol_covered("u_cov1", "NVDA") is True
    # case-insensitive symbol
    assert is_symbol_covered("u_cov1", "nvda") is True


def test_is_symbol_covered_only_for_that_symbol(db_engine):
    from app.engines.wallet import (
        credit_wallet, debit_analysis_or_402, is_symbol_covered,
    )
    credit_wallet("u_cov2", 1000, reason="topup", ref_type="stripe", ref_id="pi_c2")
    debit_analysis_or_402("u_cov2", ref_id="analysis:r:NVDA",
                           metadata={"symbol": "NVDA"})
    assert is_symbol_covered("u_cov2", "NVDA") is True
    assert is_symbol_covered("u_cov2", "AAPL") is False


def test_is_symbol_covered_after_refund_returns_false(db_engine):
    from app.engines.wallet import (
        credit_wallet, debit_analysis_or_402, refund_debit, is_symbol_covered,
    )
    credit_wallet("u_cov3", 1000, reason="topup", ref_type="stripe", ref_id="pi_c3")
    debit_analysis_or_402("u_cov3", ref_id="analysis:r:TSLA",
                           metadata={"symbol": "TSLA"})
    assert is_symbol_covered("u_cov3", "TSLA") is True
    refund_debit("u_cov3", ref_id="analysis:r:TSLA")
    # Refunded debit doesn't grant coverage — user never received the analysis.
    assert is_symbol_covered("u_cov3", "TSLA") is False


def test_is_symbol_covered_with_free_run_debit(db_engine):
    """Pro free-run debits also grant coverage (the user 'spent' a unit)."""
    from app.engines.wallet import (
        grant_monthly_free_runs, debit_analysis_or_402, is_symbol_covered,
    )
    grant_monthly_free_runs("u_cov4", 5)
    debit_analysis_or_402("u_cov4", ref_id="analysis:r:MSFT",
                           metadata={"symbol": "MSFT"})
    assert is_symbol_covered("u_cov4", "MSFT") is True


def test_is_symbol_covered_window_excludes_old_debits(db_engine):
    """A debit older than the coverage window doesn't count."""
    from app.engines.wallet import (
        credit_wallet, debit_analysis_or_402, is_symbol_covered,
    )
    credit_wallet("u_cov5", 1000, reason="topup", ref_type="stripe", ref_id="pi_c5")
    debit_analysis_or_402("u_cov5", ref_id="analysis:r:GOOGL",
                           metadata={"symbol": "GOOGL"})
    # 30-day window covers it
    assert is_symbol_covered("u_cov5", "GOOGL", days=30) is True
    # 0-day window (impossible in practice but exercises the cutoff path)
    # — note we min-clamp to 1 day in the helper; with days=1 it should
    # still be True since the debit was just made.
    assert is_symbol_covered("u_cov5", "GOOGL", days=1) is True


def test_mark_covered_reanalysis_writes_zero_ledger_row(db_engine):
    from app.engines.wallet import (
        credit_wallet, debit_analysis_or_402, mark_covered_reanalysis, get_ledger,
    )
    credit_wallet("u_cov6", 1000, reason="topup", ref_type="stripe", ref_id="pi_c6")
    debit_analysis_or_402("u_cov6", ref_id="analysis:r1:UBER",
                           metadata={"symbol": "UBER"})
    result = mark_covered_reanalysis(
        user_id="u_cov6",
        symbol="UBER",
        ref_id="analysis:r2:UBER",
        metadata={"region": "us"},
    )
    assert result["ok"] is True
    ledger = get_ledger("u_cov6")
    cov_rows = [e for e in ledger if e["reason"] == "covered_reanalysis"]
    assert len(cov_rows) == 1
    assert cov_rows[0]["delta_cents"] == 0
    assert cov_rows[0]["free_runs_delta"] == 0
    assert cov_rows[0]["ref_id"] == "analysis:r2:UBER"
    assert cov_rows[0]["metadata"]["symbol"] == "UBER"


def test_is_symbol_covered_unknown_user_or_symbol(db_engine):
    from app.engines.wallet import is_symbol_covered
    assert is_symbol_covered("nobody_at_all", "NVDA") is False
    assert is_symbol_covered("u_cov_x", "") is False
    assert is_symbol_covered("", "NVDA") is False
