"""Track-Along honesty guards (Part 1) — the forward-vs-backtest seal-timing guard and the
current-LLM-only filter. These two filters are what keep the public record from misleading:
a backtest anchor (sealed after the outcome window) must never count as forward validation,
and a dated-LLM arm must never appear as the live LLM pod.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.evals import forward_ledger as fl


# --------------------------------------------------------------------------- pure functions
@pytest.mark.unit
def test_anchor_provenance_timing():
    # A database-only timestamp cannot prove a timely seal.
    assert fl.anchor_provenance("2026-07-28", "2026-07-27 17:51:56+00:00") == "unverified"
    # A separately verified timestamp can establish a forward seal.
    assert fl.anchor_provenance(
        "2026-07-22", "2026-07-24 19:03:19+00:00", timestamp_verified=True
    ) == "forward"
    # sealed 26-27d late -> backtest (2026-06-30 anchors)
    assert fl.anchor_provenance("2026-06-30", "2026-07-27 09:08:01+00:00") == "backtest"
    # sealed 569d late -> backtest (the -6.04% assumption_value_gap anchor)
    assert fl.anchor_provenance("2025-01-02", "2026-07-25 19:33:00+00:00") == "backtest"
    # unknown commit time -> unverified (cannot prove forward)
    assert fl.anchor_provenance("2025-01-02", None) == "unverified"
    assert fl.is_forward_anchor("2026-07-28", "2026-07-27 00:00:00+00:00") is False
    assert fl.is_forward_anchor(
        "2026-07-28", "2026-07-27 00:00:00+00:00", timestamp_verified=True
    ) is True
    assert fl.is_forward_anchor("2025-01-02", "2026-07-25 00:00:00+00:00") is False
    assert fl.anchor_provenance(
        "2026-08-01", "2026-08-08T23:30:00-10:00", timestamp_verified=True
    ) == "backtest"


@pytest.mark.unit
def test_llm_provenance_and_publishability():
    assert fl.llm_provenance(fl.FRONTIER_LEDGER_MODEL_VERSION) == "llm_current"
    assert fl.llm_provenance(fl.LEDGER_MODEL_VERSION) == "llm_dated"       # gpt-4o dated arm
    assert fl.llm_provenance("assumption_value_gap:v1") == "llm_dated"     # dated gpt-4o pod
    assert fl.llm_provenance("carry_curve:v1") == "deterministic"
    assert fl.llm_provenance("merger_arb:v1") == "deterministic"
    # only the current-LLM + deterministic pods are publishable as a live forward record
    assert fl.is_publishable_llm_arm(fl.FRONTIER_LEDGER_MODEL_VERSION) is True
    assert fl.is_publishable_llm_arm("carry_curve:v1") is True
    assert fl.is_publishable_llm_arm(fl.LEDGER_MODEL_VERSION) is False
    assert fl.is_publishable_llm_arm("assumption_value_gap:v1") is False
    # human labels
    assert fl.reasoning_model_for(fl.FRONTIER_LEDGER_MODEL_VERSION) == fl.CURRENT_LLM_MODEL
    assert fl.reasoning_model_for("carry_curve:v1") == "deterministic (no LLM)"


# --------------------------------------------------------------------------- end-to-end book record
@pytest.fixture
def seeded(tmp_path, monkeypatch):
    """A SQLite ledger with two settled book anchors: one FORWARD-sealed, one BACKTEST-sealed."""
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    monkeypatch.setattr(fl, "get_engine", lambda: eng)
    with eng.connect() as c:
        fl._ensure_book_table(c)
        fl._ensure_commitments_table(c)
        # A deterministic pod with a FORWARD-sealed, fully-settled anchor (two names so book_ret is a real blend).
        for sym, w, rr in [("AAA", 0.5, 0.10), ("BBB", 0.5, 0.20)]:
            c.execute(text("INSERT INTO paper_book_positions (anchor_date, model_version, book_type, symbol, "
                           "region, weight, realized_365d, scored_at) VALUES "
                           "('2025-06-01','carry_curve:v1','carry_curve',:s,'us',:w,:rr,'2026-06-02')"),
                      {"s": sym, "w": w, "rr": rr})
        # The BACKTEST-sealed, settled anchor (the -6.04% shape): sealed long after the anchor.
        c.execute(text("INSERT INTO paper_book_positions (anchor_date, model_version, book_type, symbol, "
                       "region, weight, realized_365d, scored_at) VALUES "
                       "('2025-01-02','assumption_value_gap:v1','assumption_value_gap','ZZZ','us',1.0,-0.0604,"
                       "'2026-07-25')"))
        c.commit()
        # Commitments: forward one sealed next day; backtest one sealed 569 days late.
        dig_f = fl._book_anchor_digest(c, "2025-06-01", "carry_curve:v1", "carry_curve")
        c.execute(text("INSERT INTO ledger_seal_commitments (ledger, anchor_date, model_version, scope, "
                       "committed_digest, n_rows, committed_at) VALUES "
                       "('paper_book','2025-06-01','carry_curve:v1','carry_curve',:d,2,'2025-06-01 12:00:00+00:00')"),
                  {"d": dig_f})
        dig_b = fl._book_anchor_digest(c, "2025-01-02", "assumption_value_gap:v1", "assumption_value_gap")
        c.execute(text("INSERT INTO ledger_seal_commitments (ledger, anchor_date, model_version, scope, "
                       "committed_digest, n_rows, committed_at) VALUES "
                       "('paper_book','2025-01-02','assumption_value_gap:v1','assumption_value_gap',:d,1,"
                       "'2026-07-25 19:33:00+00:00')"),
                  {"d": dig_b})
        c.commit()
    return eng


@pytest.mark.integration
def test_book_record_separates_forward_from_backtest(seeded):
    rec = fl.book_public_record(horizon=365)
    assert rec["ok"]
    by_bt = {b["book_type"]: b for b in rec["books"]}

    # A timely-looking DB-only seal remains unverified and cannot feed forward performance.
    carry = by_bt["carry_curve"]
    assert carry["llm_provenance"] == "deterministic"
    carry_anchor = carry["anchors"][0]
    assert carry_anchor["provenance"] == "unverified"
    assert carry_anchor["status"] == "settled"
    assert carry_anchor["book_return_365d"] == pytest.approx(0.15, abs=1e-6)
    assert carry["performance"] is None

    # The backtest assumption_value_gap anchor: provenance backtest, dated LLM, and CRUCIALLY the -6.04%
    # is flagged has_settled_backtest but NEVER surfaced as forward `performance`.
    avg = by_bt["assumption_value_gap"]
    assert avg["llm_provenance"] == "llm_dated"
    avg_anchor = avg["anchors"][0]
    assert avg_anchor["provenance"] == "backtest"
    assert avg_anchor["book_return_365d"] == pytest.approx(-0.0604, abs=1e-6)
    assert avg["performance"] is None            # the misleading -6.04% forward result is GONE
    assert avg["has_settled_backtest"] is True

    # record-level honesty metadata present
    assert rec["current_llm_model"] == fl.CURRENT_LLM_MODEL
    assert rec["forward_guard"]["grace_days"] == fl.FORWARD_SEAL_GRACE_DAYS
