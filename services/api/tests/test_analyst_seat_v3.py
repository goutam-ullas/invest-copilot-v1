"""Sprint-1 E1.1 — tests for the inversion-informed ANALYST POD (harness-side).

LLM clients are MOCKED — no network. SQLite tmp_path + run_migrations pattern.

Asserts:
  (a) run_engine_pit(..., seat_impl="notch") default path == no-arg path (shape);
  (b) run_analyst_pod returns run_seats_for_symbol's shape, and analyst seats
      emit schema-valid notches that forecast_aggregator.aggregate accepts;
  (c) the inversion-context string carries no price token;
  (d) run_llm=False → analyst seats abstain, pod == deterministic-only.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations
import app.engines.expectations.forecast_seats as fs
import app.evals.analyst_seat_v3 as av3
from app.evals import pit_backtest


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    return eng


@pytest.fixture
def patched(db_engine, monkeypatch):
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    monkeypatch.setattr(fs, "get_engine", lambda: db_engine)
    return db_engine


# A canned schema-valid structured completion (a notch citing a claim).
def _canned_llm(system, user, schema, model):
    return {
        "notches": [
            {"driver": "growth_y1", "delta_sigma": 1, "direction": "up",
             "cited_claim_ids": ["c1"]},
        ],
        "p_exceed": {"growth_y1": 0.6},
        "fundamental_path": [{"q": 1, "p10": 0.05, "p50": 0.10, "p90": 0.15}],
        "falsifiers": [{"metric": "revenue growth", "threshold": 0.0,
                        "deadline": "2024-12-31"}],
    }


# ── (c) inversion-context string ───────────────────────────────────────────

def test_inversion_context_no_price_token():
    inv = {
        "invertible": True,
        "implied": {"implied_5y_cagr": 0.12, "terminal_margin": 0.25,
                    "margin_start": 0.30},
        "per_driver_percentiles": {"growth_y1": 72, "implied_5y_cagr": 0.65,
                                   "terminal": 40},
        "growth_durability_pct": 88,
        "interpretation": "The market prices a top-of-model durability path.",
    }
    s = av3._inversion_context_str(inv)
    assert "$" not in s
    assert not fs._text_has_price(s)
    assert "p72" in s or "p65" in s  # percentiles rendered
    assert "MARKET-IMPLIED FUNDAMENTALS" in s


def test_inversion_context_redacts_planted_price():
    inv = {
        "invertible": True,
        "implied": {"implied_5y_cagr": 0.12},
        "per_driver_percentiles": {"growth_y1": 50},
        "interpretation": "fair value is $250 per share",
    }
    s = av3._inversion_context_str(inv)
    assert "$250" not in s
    assert "redacted" in s.lower()


def test_inversion_context_not_invertible():
    s = av3._inversion_context_str({"invertible": False})
    assert "not invertible" in s.lower()
    assert "$" not in s


def test_spot_context_is_explicitly_spot_aware():
    s = av3._spot_context_str({"anchor": "2020-01-02", "spot": 123.45})
    assert "spot-aware diagnostic" in s
    assert "$123.45" in s
    assert "no future data" in s


# ── (b) analyst seats emit schema-valid notches ────────────────────────────

def test_run_analyst_seat_schema_valid(monkeypatch):
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _canned_llm)
    claims_by_id = {"c1": {"claim_id": "c1", "tier": "A", "notch_cap": 4,
                           "driver": "growth_y1", "polarity": "positive",
                           "claim_text": "x"}}
    claims = list(claims_by_id.values())
    out = av3._run_analyst_seat(
        seat_id="seat_analyst_a1", provider="anthropic", model="m",
        pack={"symbol": "AAPL", "evidence": {}}, claims=claims,
        claims_by_id=claims_by_id, inv={"invertible": False})
    assert out["seat_kind"] == "llm"
    assert not out["abstained"]
    assert len(out["notches"]) == 1
    n = out["notches"][0]
    assert n["driver"] == "growth_y1"
    assert n["delta_sigma"] == 1
    assert n["cited_claim_ids"] == ["c1"]
    # no price-typed key
    assert not fs._has_price_field(out)


def test_run_analyst_seat_spot_aware_prompt_keeps_output_schema(monkeypatch):
    captured = {}

    def _capture(system, user, schema, model):
        captured["system"] = system
        captured["user"] = user
        return _canned_llm(system, user, schema, model)

    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _capture)
    claims_by_id = {"c1": {"claim_id": "c1", "tier": "A", "notch_cap": 4,
                           "driver": "growth_y1", "polarity": "positive",
                           "claim_text": "x"}}
    out = av3._run_analyst_seat(
        seat_id="seat_analyst_a1", provider="anthropic", model="m",
        pack={"symbol": "AAPL", "evidence": {}},
        claims=list(claims_by_id.values()), claims_by_id=claims_by_id,
        inv={"invertible": False},
        spot_context={"anchor": "2020-01-02", "spot": 123.45})
    assert not out["abstained"]
    assert "SPOT-AWARE" in captured["system"]
    assert "$123.45" in captured["user"]
    assert not fs._has_price_field(out)


def test_run_analyst_seat_uncited_notch_dropped(monkeypatch):
    def _uncited(system, user, schema, model):
        return {"notches": [{"driver": "growth_y1", "delta_sigma": 2,
                             "direction": "up", "cited_claim_ids": []}]}
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _uncited)
    out = av3._run_analyst_seat(
        seat_id="seat_analyst_a1", provider="anthropic", model="m",
        pack={"symbol": "AAPL", "evidence": {}}, claims=[], claims_by_id={},
        inv={"invertible": False})
    assert out["notches"] == []
    assert out["dropped_count"] == 1


def test_run_analyst_seat_llm_failure_abstains(monkeypatch):
    def _boom(system, user, schema, model):
        raise RuntimeError("no key")
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _boom)
    out = av3._run_analyst_seat(
        seat_id="seat_analyst_a1", provider="anthropic", model="m",
        pack={"symbol": "AAPL", "evidence": {}}, claims=[], claims_by_id={},
        inv={})
    assert out["abstained"] is True
    assert out["abstain_reason"] == "llm_unavailable"


# ── aggregator accepts the pod's seats ─────────────────────────────────────

def test_aggregator_accepts_analyst_notches(monkeypatch):
    """A schema-valid analyst seat output is consumed by forecast_aggregator
    identically to a notch seat (shape compatibility)."""
    from app.engines.expectations import forecast_aggregator as fa
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _canned_llm)
    claims_by_id = {"c1": {"claim_id": "c1", "tier": "A", "notch_cap": 4,
                           "driver": "growth_y1", "polarity": "positive",
                           "claim_text": "x"}}
    seat = av3._run_analyst_seat(
        seat_id="seat_analyst_a1", provider="anthropic", model="m",
        pack={"symbol": "AAPL", "evidence": {}},
        claims=list(claims_by_id.values()), claims_by_id=claims_by_id,
        inv={"invertible": False})
    # A minimal invertible prior so aggregate has a base distribution.
    prior = {
        "invertible": True, "symbol": "AAPL", "sector": "Technology",
        "spot": 100.0,
        "drivers": {
            "growth_y1": {"mean": 0.10, "sd": 0.05},
            "growth_2_5": {"mean": 0.08, "sd": 0.05},
            "margin": {"mean": 0.20, "sd": 0.04},
            "terminal": {"mean": 0.025, "sd": 0.01},
        },
    }
    # aggregate must not raise on the analyst seat shape; ok flag may vary with
    # the minimal prior, but it must return a dict with the standard keys.
    agg = fa.aggregate("AAPL", "us", prior, [seat], conn=None,
                       horizon_days=365, n=200, seed=1)
    assert isinstance(agg, dict)
    assert "ok" in agg


# ── (d) run_llm=False → deterministic-only ─────────────────────────────────

def test_pod_no_llm_is_deterministic_only(patched, monkeypatch):
    # If any LLM call fires, fail loudly.
    def _forbidden(*a, **k):
        raise AssertionError("LLM must not be called when run_llm=False")
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _forbidden)
    monkeypatch.setattr("app.integrations.openai_llm._call_openai", _forbidden)
    res = av3.run_analyst_pod("AAPL", "us", conn=patched.connect(),
                              as_of="2023-01-03", run_llm=False)
    assert res["ok"] is True
    # No LLM seats present; every seat is deterministic.
    kinds = {s["seat_kind"] for s in res["seats"]}
    assert kinds == {"deterministic"}
    # shape parity with run_seats_for_symbol
    for key in ("ok", "symbol", "region", "run_ts", "seats", "n_seats",
                "n_abstained"):
        assert key in res


def test_pod_shape_matches_run_seats(patched):
    """The pod's return dict has the SAME keys as run_seats_for_symbol."""
    conn = patched.connect()
    pod = av3.run_analyst_pod("AAPL", "us", conn=conn, as_of="2023-01-03",
                              run_llm=False)
    seats = fs.run_seats_for_symbol("AAPL", "us", conn=conn, as_of="2023-01-03",
                                    run_llm=False)
    assert set(pod.keys()) >= set(seats.keys())


# ── (a) default notch path unchanged ───────────────────────────────────────

def test_run_engine_pit_default_seat_impl_matches_noarg(patched):
    conn = patched.connect()
    a = pit_backtest.run_engine_pit("AAPL", "2023-01-03", conn=conn,
                                    run_llm=False)
    b = pit_backtest.run_engine_pit("AAPL", "2023-01-03", conn=conn,
                                    run_llm=False, seat_impl="notch")
    assert set(a.keys()) == set(b.keys())
    # the load-bearing outputs match on the (likely-abstaining) empty-DB fixture
    for k in ("ok", "abstained", "reason", "invertible", "upside_pct",
              "fair_value"):
        assert a.get(k) == b.get(k)
