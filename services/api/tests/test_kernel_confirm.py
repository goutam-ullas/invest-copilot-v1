# tests/test_kernel_confirm.py
"""Tests for the ZERO-NEW-LLM-CALL kernel confirmation bridge
(app/evals/kernel_confirm.py).

No network. xe_iter_analyst/xe_iter_context are hand-seeded (mirrors
test_rank_ic_iterate.py's fixture pattern). run_engine_pit is monkeypatched to
a deterministic fake (proves the wiring: seats_override set, spine arm plain)
without touching the real aggregator/kernel — those code paths are already
covered by test_pit_backtest.py::TestSeatsOverride. The LLM callers
(forecast_seats.run_seats_for_symbol's LLM branch is inherently skipped at
run_llm=False; analyst_seat_v3.run_analyst_pod and _call_claude/_call_openai)
are monkeypatched to RAISE, proving zero LLM calls are made anywhere in this
module's flow.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.evals import kernel_confirm as kc
from app.evals import rank_ic_iterate as ri


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        ri.ensure_cache_tables(conn)
    return eng


CHASH = "cafef00d" * 8  # 64 hex chars, fake but well-formed


def _seat_output(delta: float, abstained: bool = False) -> dict:
    return {
        "seat_id": "iter_analyst", "seat_kind": "llm", "abstained": abstained,
        "abstain_reason": "seat_abstained" if abstained else None,
        "notches": [] if abstained else [
            {"driver": "growth_y1", "delta_sigma": delta,
             "direction": "up" if delta >= 0 else "down",
             "cited_claim_ids": []}],
        "p_exceed": {}, "fundamental_path": [], "falsifiers": [],
    }


def _seed_cell(conn, sym: str, anchor: str, *, chash: str = CHASH,
              seat_output: dict | None = None, no_cache_row: bool = False,
              spot: float = 100.0, realized_365d: float = 0.10) -> None:
    conn.execute(text("""
        INSERT OR IGNORE INTO xe_iter_context
          (symbol, region, anchor, spot, realized_365d, inversion_json,
           prior_growth_json, built_at)
        VALUES (:s,'us',:a,:spot,:r,'{}','{}','now')
    """), {"s": sym, "a": anchor, "spot": spot, "r": realized_365d})
    if not no_cache_row:
        conn.execute(text("""
            INSERT INTO xe_iter_analyst
              (symbol, region, anchor, contract_hash, seat_output_json,
               proxy_scalar, collected_at)
            VALUES (:s,'us',:a,:h,:so,:p,'now')
        """), {"s": sym, "a": anchor, "h": chash,
               "so": json.dumps(seat_output or _seat_output(0)),
               "p": 0.0})
    conn.commit()


# ---------------------------------------------------------------------------
# Fake run_engine_pit — records calls, returns deterministic implied/realized
# derived from the seats_override notch sum (analyst arm) vs a fixed spine
# value (spine arm), so rank-IC is hand-computable.
# ---------------------------------------------------------------------------

def _make_fake_run_engine_pit(calls: list):
    def _fake(symbol, anchor_date, region="us", *, conn=None, run_llm=False,
              seat_impl="notch", seats_override=None, persist=None,
              seed=12345, asof_calibration=None):
        calls.append({
            "symbol": symbol, "anchor_date": anchor_date, "run_llm": run_llm,
            "seats_override": seats_override,
        })
        if seats_override is not None:
            # analyst (confirm) arm — implied derived from the injected notch
            total = 0.0
            for s in seats_override.get("seats") or []:
                for n in (s.get("notches") or []):
                    total += float(n.get("delta_sigma") or 0)
            implied = 0.01 * total
        else:
            # spine arm — deterministic, arm-independent floor value
            implied = 0.0
        return {
            "ok": True, "symbol": symbol, "abstained": False,
            "invertible": True, "upside_pct": round(implied, 4),
            "realized_365d_return": 0.10 if symbol != "DOWN" else -0.10,
        }
    return _fake


class TestKernelConfirmWiring:
    def test_uses_seats_override_never_triggers_real_llm_path(
            self, db_engine, monkeypatch):
        """Hard proof of zero LLM calls: forecast_seats.run_seats_for_symbol's
        LLM branch would only fire if run_llm=True were passed to it — assert
        it is called with run_llm=False. analyst_seat_v3.run_analyst_pod and
        the raw LLM callers are monkeypatched to raise; if kernel_confirm ever
        reached them, the test would fail with that AssertionError."""
        from app.engines.expectations import forecast_seats
        from app.evals import analyst_seat_v3

        with db_engine.connect() as conn:
            _seed_cell(conn, "AAA", "2020-01-02", seat_output=_seat_output(3))
            _seed_cell(conn, "BBB", "2020-01-02", seat_output=_seat_output(-3))

        det_calls = {"n": 0, "run_llm_values": []}
        real_det = forecast_seats.run_seats_for_symbol

        def _spy_det(symbol, region="us", *, conn=None, as_of=None,
                     run_llm=True):
            det_calls["n"] += 1
            det_calls["run_llm_values"].append(run_llm)
            assert run_llm is False, (
                "kernel_confirm must call run_seats_for_symbol with "
                "run_llm=False (the free deterministic-only path)")
            return real_det(symbol, region, conn=conn, as_of=as_of,
                            run_llm=run_llm)

        monkeypatch.setattr(forecast_seats, "run_seats_for_symbol", _spy_det)

        def _boom_pod(*a, **kw):
            raise AssertionError("run_analyst_pod must NEVER be called by "
                                 "kernel_confirm")
        monkeypatch.setattr(analyst_seat_v3, "run_analyst_pod", _boom_pod)

        def _boom_llm(*a, **kw):
            raise AssertionError("no raw LLM call may happen")
        monkeypatch.setattr("app.integrations.openai_llm._call_claude", _boom_llm)
        monkeypatch.setattr("app.integrations.openai_llm._call_openai", _boom_llm)

        calls: list = []
        fake_pit = _make_fake_run_engine_pit(calls)
        monkeypatch.setattr("app.evals.pit_backtest.run_engine_pit", fake_pit)

        res = kc.run_kernel_confirm(CHASH, region="us", conn=db_engine.connect())

        assert res["ok"] is True
        assert res["n_llm_calls_made"] == 0
        assert res["cells_confirmed"] == 2
        assert det_calls["n"] == 2  # deterministic seats fetched, run_llm=False
        # analyst arm calls carried seats_override; spine arm calls did not
        analyst_calls = [c for c in calls if c["seats_override"] is not None]
        spine_calls = [c for c in calls if c["seats_override"] is None]
        assert len(analyst_calls) == 2
        assert len(spine_calls) == 2
        for c in spine_calls:
            assert c["run_llm"] is False
        for c in analyst_calls:
            assert c["run_llm"] is True

    def test_rank_ic_math_matches_hand_computation(self, db_engine, monkeypatch):
        """4 names, known notch directions vs known realized returns → the
        analyst-arm rank-IC should be perfectly positive (+1) since the fake
        engine derives implied strictly monotonically from the injected notch
        delta, and realized is seeded strictly monotonically too."""
        with db_engine.connect() as conn:
            _seed_cell(conn, "A", "2020-01-02", seat_output=_seat_output(1),
                      realized_365d=0.05)
            _seed_cell(conn, "B", "2020-01-02", seat_output=_seat_output(2),
                      realized_365d=0.10)
            _seed_cell(conn, "C", "2020-01-02", seat_output=_seat_output(3),
                      realized_365d=0.20)
            _seed_cell(conn, "D", "2020-01-02", seat_output=_seat_output(4),
                      realized_365d=0.30)

        calls: list = []

        def _fake(symbol, anchor_date, region="us", *, conn=None,
                  run_llm=False, seat_impl="notch", seats_override=None,
                  persist=None, seed=12345, asof_calibration=None):
            calls.append(1)
            if seats_override is not None:
                total = sum(
                    float(n.get("delta_sigma") or 0)
                    for s in seats_override.get("seats") or []
                    for n in (s.get("notches") or []))
                implied = total  # monotonic with the seeded delta
            else:
                implied = 0.0  # spine floor — no signal
            realized = {"A": 0.05, "B": 0.10, "C": 0.20, "D": 0.30}[symbol]
            return {"ok": True, "abstained": False, "upside_pct": implied,
                    "realized_365d_return": realized}

        monkeypatch.setattr("app.evals.pit_backtest.run_engine_pit", _fake)

        res = kc.run_kernel_confirm(CHASH, region="us", conn=db_engine.connect())
        assert res["ok"] is True
        assert res["cells_confirmed"] == 4
        anchor_res = res["per_anchor"][0]
        assert anchor_res["ic"]["analyst"] == pytest.approx(1.0)
        # spine implied is constant (zero variance) → rank-IC is None
        assert anchor_res["ic"]["spine"] is None
        assert res["pooled_rank_ic"]["analyst"] == pytest.approx(1.0)

    def test_cached_abstained_seat_is_skipped_and_counted(
            self, db_engine, monkeypatch):
        with db_engine.connect() as conn:
            _seed_cell(conn, "OK", "2020-01-02", seat_output=_seat_output(1))
            _seed_cell(conn, "ABST", "2020-01-02",
                      seat_output=_seat_output(0, abstained=True))

        calls: list = []
        monkeypatch.setattr("app.evals.pit_backtest.run_engine_pit",
                            _make_fake_run_engine_pit(calls))

        res = kc.run_kernel_confirm(CHASH, region="us", conn=db_engine.connect())
        assert res["ok"] is True
        assert res["cells_confirmed"] == 1
        assert res["cells_skipped_abstained"] == 1
        skipped = [d for d in res["skip_details"] if d["symbol"] == "ABST"]
        assert skipped and skipped[0]["status"] == "skipped_abstained"
        # the abstained cell must never have reached run_engine_pit
        abst_syms = {c["symbol"] for c in calls}
        assert "ABST" not in abst_syms

    def test_cell_missing_from_cache_is_skipped_and_counted(
            self, db_engine, monkeypatch):
        with db_engine.connect() as conn:
            _seed_cell(conn, "OK", "2020-01-02", seat_output=_seat_output(1))
            # context exists but no xe_iter_analyst row under CHASH
            _seed_cell(conn, "MISSING", "2020-01-02", no_cache_row=True)

        calls: list = []
        monkeypatch.setattr("app.evals.pit_backtest.run_engine_pit",
                            _make_fake_run_engine_pit(calls))

        res = kc.run_kernel_confirm(
            CHASH, region="us", symbols=["OK", "MISSING"],
            anchors=["2020-01-02"], conn=db_engine.connect())
        assert res["ok"] is True
        assert res["cells_confirmed"] == 1
        assert res["cells_skipped_no_cache"] == 1
        skipped = [d for d in res["skip_details"] if d["symbol"] == "MISSING"]
        assert skipped and skipped[0]["status"] == "skipped_no_cache"

    def test_hash_prefix_resolution_reuses_resolve_hash(
            self, db_engine, monkeypatch):
        """collect prints a 12-char prefix; kernel_confirm must resolve it via
        rank_ic_iterate._resolve_hash exactly like score() does."""
        with db_engine.connect() as conn:
            _seed_cell(conn, "AAA", "2020-01-02", seat_output=_seat_output(1))

        calls: list = []
        monkeypatch.setattr("app.evals.pit_backtest.run_engine_pit",
                            _make_fake_run_engine_pit(calls))

        res = kc.run_kernel_confirm(CHASH[:12], region="us",
                                    conn=db_engine.connect())
        assert res["ok"] is True
        assert res["contract_hash"] == CHASH
        assert res["cells_confirmed"] == 1

        # a non-matching prefix fails cleanly (no_or_ambiguous_hash)
        miss = kc.run_kernel_confirm("deadbeef0000", region="us",
                                     conn=db_engine.connect())
        assert miss["ok"] is False
        assert "no_or_ambiguous_hash" in miss["reason"]

    def test_seats_override_shape_matches_run_seats_for_symbol(
            self, db_engine, monkeypatch):
        """The composed seats_override must carry ok/seats/n_seats/n_abstained
        (the shape run_engine_pit's downstream code expects) with the cached
        seat appended to the free deterministic list."""
        with db_engine.connect() as conn:
            _seed_cell(conn, "AAA", "2020-01-02", seat_output=_seat_output(2))

        captured: dict = {}

        def _fake(symbol, anchor_date, region="us", *, conn=None,
                  run_llm=False, seat_impl="notch", seats_override=None,
                  persist=None, seed=12345, asof_calibration=None):
            if seats_override is not None:
                captured["override"] = seats_override
                return {"ok": True, "abstained": False, "upside_pct": 0.02,
                        "realized_365d_return": 0.10}
            return {"ok": True, "abstained": False, "upside_pct": 0.0,
                    "realized_365d_return": 0.10}

        monkeypatch.setattr("app.evals.pit_backtest.run_engine_pit", _fake)

        res = kc.run_kernel_confirm(CHASH, region="us", conn=db_engine.connect())
        assert res["cells_confirmed"] == 1
        override = captured["override"]
        assert override["ok"] is True
        assert isinstance(override["seats"], list)
        assert override["n_seats"] == len(override["seats"])
        assert override["n_abstained"] == sum(
            1 for s in override["seats"] if s.get("abstained"))
        # the cached seat is present in the composed list
        seat_ids = [s.get("seat_id") for s in override["seats"]]
        assert "iter_analyst" in seat_ids


def test_cli_resolves_preset_name_not_just_a_hash(monkeypatch, db_engine):
    """CLI --contract-hash accepts a PRESET NAME (e.g. 'baseline'), not just a
    hash/prefix — real-worker bug: _resolve_hash only does prefix->full LIKE
    matching, so passing 'baseline' directly returned no_or_ambiguous_hash.
    main() must translate a preset name via rank_ic_iterate._as_hash first."""
    real_hash = ri.contract_hash(ri.resolve_contract("baseline"))
    with db_engine.connect() as conn:
        _seed_cell(conn, "AAA", "2020-01-02", chash=real_hash,
                   seat_output=_seat_output(2))

    captured: dict = {}

    def _fake_run_kernel_confirm(contract_hash, **kw):
        captured["chash"] = contract_hash
        return {"ok": True, "cells_confirmed": 0}

    monkeypatch.setattr("app.evals.kernel_confirm.run_kernel_confirm",
                        _fake_run_kernel_confirm)
    monkeypatch.setattr("app.evals.kernel_confirm.get_engine",
                        lambda: db_engine, raising=False)

    rc = kc.main(["--contract-hash", "baseline", "--json"])
    assert rc == 0
    # main() must have resolved the NAME to the full hash before calling
    # run_kernel_confirm — not passed "baseline" through verbatim
    assert captured["chash"] == real_hash
    assert captured["chash"] != "baseline"
