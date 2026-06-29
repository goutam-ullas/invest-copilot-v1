from __future__ import annotations

import app.routes.advisor as advisor


def _patch(monkeypatch, *, convs=None, thesis=None, edits=None, acc=None, open_q=None):
    monkeypatch.setattr(
        "app.engines.examined_conviction.list_examined_convictions",
        lambda user_id, symbol, limit=20: {"ok": True, "symbol": symbol, "convictions": convs or []},
    )
    monkeypatch.setattr("app.engines.thesis_manager.fetch_thesis", lambda symbol, user_id: thesis)
    monkeypatch.setattr("app.engines.valuation_edits.get_valuation_edits", lambda user_id, symbol, region="us": edits)
    monkeypatch.setattr(
        "app.engines.examined_conviction.compute_acc",
        lambda user_id, region="us": acc or {"ok": False},
    )
    monkeypatch.setattr(
        "app.engines.examined_conviction.open_questions",
        lambda user_id, region="us": open_q or {"ok": True, "open": []},
    )


def test_empty_when_nothing(monkeypatch):
    _patch(monkeypatch)
    assert advisor._build_conviction_context("user-1", "AAPL") == ""


def test_no_user_returns_empty(monkeypatch):
    _patch(monkeypatch)
    assert advisor._build_conviction_context("", "AAPL") == ""


def test_symbol_convictions_and_thesis(monkeypatch):
    _patch(
        monkeypatch,
        convs=[
            {
                "stance_action": "hold",
                "conviction": 72,
                "reason": "margins expanding, services mix up",
                "revisit_condition": "FCF margin < 22%",
                "resolved_outcome": None,
                "created_at": "2026-06-01T00:00:00Z",
            }
        ],
        thesis={
            "view": "POSITIVE",
            "conviction": 70,
            "thesis_json": {
                "thesis_statement": "Services re-rates the multiple.",
                "thesis_breakers": ["services growth < 10%", "regulatory break-up"],
            },
        },
        edits={"assumptions": {"wacc": 0.09}},
    )
    out = advisor._build_conviction_context("user-1", "AAPL")
    assert "HOLD @ conviction 72" in out
    assert "margins expanding" in out
    assert "revisit if: FCF margin < 22%" in out
    assert "living thesis on AAPL" in out
    assert "Services re-rates" in out
    assert "saved a custom valuation model for AAPL" in out


def test_portfolio_nudge(monkeypatch):
    _patch(
        monkeypatch,
        acc={"ok": True, "acc_weight_pct": 42.0},
        open_q={"ok": True, "open": [{"symbol": "NVDA", "weight_pct": 18.0}, {"symbol": "MSFT", "weight_pct": 9.0}]},
    )
    out = advisor._build_conviction_context("user-1", None)
    assert "Authored-Conviction Coverage is 42%" in out
    assert "NVDA (18%)" in out


def test_cap_enforced(monkeypatch):
    long_reason = "x" * 9000
    _patch(
        monkeypatch,
        convs=[{"stance_action": "add", "conviction": 50, "reason": long_reason, "created_at": "2026-06-01"}],
    )
    out = advisor._build_conviction_context("user-1", "AAPL")
    assert len(out) <= advisor._AMBIENT_MEMORY_MAX_CHARS + 2  # +" …"


def test_resilient_to_engine_errors(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr("app.engines.examined_conviction.list_examined_convictions", boom)
    monkeypatch.setattr("app.engines.thesis_manager.fetch_thesis", boom)
    monkeypatch.setattr("app.engines.valuation_edits.get_valuation_edits", boom)
    monkeypatch.setattr("app.engines.examined_conviction.compute_acc", boom)
    monkeypatch.setattr("app.engines.examined_conviction.open_questions", boom)
    # never raises — returns "" when everything fails
    assert advisor._build_conviction_context("user-1", "AAPL") == ""
