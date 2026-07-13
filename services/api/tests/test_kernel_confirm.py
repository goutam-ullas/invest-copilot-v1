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
              seed=12345, asof_calibration=None, horizon_days_override=None):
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
                  persist=None, seed=12345, asof_calibration=None,
                  horizon_days_override=None):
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

    def test_proper_scores_are_reported_from_price_quantiles(
            self, db_engine, monkeypatch):
        """CRPS/pinball metrics are computed from run_engine_pit's absolute
        price quantiles plus the horizon-specific realized return."""
        with db_engine.connect() as conn:
            _seed_cell(conn, "A", "2020-01-02", seat_output=_seat_output(0))
            _seed_cell(conn, "B", "2020-01-02", seat_output=_seat_output(2))

        def _fake(symbol, anchor_date, region="us", *, conn=None,
                  run_llm=False, seat_impl="notch", seats_override=None,
                  persist=None, seed=12345, asof_calibration=None,
                  horizon_days_override=None):
            realized = {"A": 0.00, "B": 0.20}[symbol]
            if seats_override is not None:
                total = sum(
                    float(n.get("delta_sigma") or 0)
                    for s in seats_override.get("seats") or []
                    for n in (s.get("notches") or []))
                p50 = 100.0 + 10.0 * total
            else:
                p50 = 100.0
            return {
                "ok": True, "abstained": False, "spot_at_anchor": 100.0,
                "upside_pct": p50 / 100.0 - 1.0,
                "fair_value": {"p10": p50 - 5.0, "p50": p50, "p90": p50 + 5.0},
                "realized_365d_return": realized,
            }

        monkeypatch.setattr("app.evals.pit_backtest.run_engine_pit", _fake)

        res = kc.run_kernel_confirm(CHASH, region="us", conn=db_engine.connect())
        assert res["ok"] is True
        scores = res["by_horizon"]["365"]["pooled_scores"]
        delta = res["by_horizon"]["365"]["pooled_score_delta"]
        assert scores["spine"]["crps_mean"] is not None
        assert scores["analyst"]["pinball_mean"] is not None
        assert scores["analyst"]["coverage"] == pytest.approx(1.0)
        assert delta["analyst_minus_spine_crps_pct"] < 0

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
                  persist=None, seed=12345, asof_calibration=None,
                  horizon_days_override=None):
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


def test_cli_forwards_e1_1_horizons_and_include_notch(monkeypatch):
    """The worker E1.1 command needs to confirm both horizons and the cached
    notch comparator from the CLI, not a Python one-off."""
    captured: dict = {}

    def _fake_run_kernel_confirm(contract_hash, **kw):
        captured["chash"] = contract_hash
        captured.update(kw)
        return {"ok": True, "cells_confirmed": 0}

    monkeypatch.setattr("app.evals.kernel_confirm.run_kernel_confirm",
                        _fake_run_kernel_confirm)

    rc = kc.main(["--contract-hash", "baseline",
                  "--horizons", "180,365",
                  "--include-notch", "--json"])
    assert rc == 0
    assert captured["chash"] == ri.contract_hash(ri.resolve_contract("baseline"))
    assert captured["horizons"] == (180, 365)
    assert captured["include_notch"] is True


# ---------------------------------------------------------------------------
# 180d realized backfill/compute (E1.1c) — free deterministic price reads
# ---------------------------------------------------------------------------

class TestRealized180dBackfill:
    def test_backfill_computes_180d_from_matured_ret(self, db_engine,
                                                      monkeypatch):
        """Hand-built fixture: a known spot + a known price 180 days later ->
        a known 180d return, computed via the SAME _matured_ret helper
        run_engine_pit uses (not reinvented)."""
        with db_engine.connect() as conn:
            conn.execute(text("""
                INSERT INTO xe_iter_context
                  (symbol, region, anchor, spot, realized_365d,
                   inversion_json, prior_growth_json, built_at)
                VALUES ('AAA','us','2020-01-02',100.0,0.20,'{}','{}','now')
            """))
            conn.commit()

        from app.evals import pit_backtest as pb

        def fake_matured_ret(conn, sym, region, anchor_dt, entry_price, days):
            assert days == 180
            assert entry_price == 100.0
            return 0.08

        monkeypatch.setattr(pb, "_matured_ret", fake_matured_ret)

        res = ri.backfill_realized_180d(conn=db_engine.connect())
        assert res["ok"] is True
        assert res["n_rows"] == 1
        assert res["n_backfilled"] == 1

        with db_engine.connect() as conn:
            row = conn.execute(text(
                "SELECT realized_180d FROM xe_iter_context WHERE symbol='AAA'"
            )).fetchone()
        assert row._mapping["realized_180d"] == pytest.approx(0.08)

    def test_backfill_idempotent_skips_already_populated_rows(
            self, db_engine, monkeypatch):
        with db_engine.connect() as conn:
            conn.execute(text("""
                INSERT INTO xe_iter_context
                  (symbol, region, anchor, spot, realized_365d, realized_180d,
                   inversion_json, prior_growth_json, built_at)
                VALUES ('AAA','us','2020-01-02',100.0,0.20,0.05,'{}','{}','now')
            """))
            conn.commit()

        calls = {"n": 0}
        from app.evals import pit_backtest as pb

        def fake_matured_ret(*a, **k):
            calls["n"] += 1
            return 0.99

        monkeypatch.setattr(pb, "_matured_ret", fake_matured_ret)
        res = ri.backfill_realized_180d(conn=db_engine.connect())
        assert res["n_rows"] == 0
        assert calls["n"] == 0

    def test_build_context_computes_both_horizons(self, db_engine,
                                                   monkeypatch):
        """build_context (used by BOTH collect() and collect_notch_layer())
        populates realized_180d alongside realized_365d for a fresh cell."""
        from app.evals import rank_ic_iterate as ri_mod
        from app.evals import pit_backtest as pb

        def fake_build_distribution(sym, region, *, conn, seed, anchor_date,
                                    anchor_pit):
            return {"invertible": True, "spot": 100.0, "sector": "Tech",
                    "prior": {"params": {}}}

        def fake_invert(sym, region, conn, *, anchor_date, persist=False):
            return {"invertible": True, "sector": "Tech"}

        def fake_matured_ret(conn, sym, region, anchor_dt, entry_price, days):
            return {90: 0.02, 180: 0.05, 365: 0.20}[days]

        monkeypatch.setattr(
            "app.engines.expectations.prior_assembler.build_distribution",
            fake_build_distribution)
        monkeypatch.setattr(
            "app.engines.expectations.expectations_inversion.invert_expectations",
            fake_invert)
        monkeypatch.setattr(pb, "_matured_ret", fake_matured_ret)

        with db_engine.connect() as conn:
            ctx = ri_mod.build_context(conn, "AAA", "us", "2020-01-02")
        assert ctx is not None
        assert ctx["realized_365d"] == pytest.approx(0.20)
        assert ctx["realized_180d"] == pytest.approx(0.05)


# ---------------------------------------------------------------------------
# horizon_days_override — free multi-horizon re-pricing of cached seats
# ---------------------------------------------------------------------------

class TestHorizonOverrideZeroLlm:
    def test_horizon_override_makes_zero_new_llm_calls(self, db_engine,
                                                        monkeypatch):
        with db_engine.connect() as conn:
            _seed_cell(conn, "AAA", "2020-01-02", seat_output=_seat_output(2))

        monkeypatch.setattr("app.integrations.openai_llm._call_claude",
                            lambda *a, **k: (_ for _ in ()).throw(
                                AssertionError("no LLM call allowed")))
        monkeypatch.setattr("app.integrations.openai_llm._call_openai",
                            lambda *a, **k: (_ for _ in ()).throw(
                                AssertionError("no LLM call allowed")))

        horizons_seen: list = []

        def fake_pit(symbol, anchor_date, region="us", *, conn=None,
                    run_llm=False, seat_impl="notch", seats_override=None,
                    persist=None, seed=12345, asof_calibration=None,
                    horizon_days_override=None):
            horizons_seen.append(horizon_days_override)
            key = {180: "realized_180d_return", 365: "realized_365d_return"}[
                horizon_days_override or 365]
            return {"ok": True, "abstained": False, "upside_pct": 0.05,
                    key: 0.10}

        monkeypatch.setattr("app.evals.pit_backtest.run_engine_pit", fake_pit)

        res = kc.run_kernel_confirm(CHASH, region="us", horizons=(180, 365),
                                    conn=db_engine.connect())
        assert res["ok"] is True
        assert res["n_llm_calls_made"] == 0
        assert 180 in horizons_seen
        assert 365 in horizons_seen
        assert "180" in res["by_horizon"]
        assert "365" in res["by_horizon"]

    def test_report_shape_covers_both_horizons_and_legacy_keys_mirror_365(
            self, db_engine, monkeypatch):
        with db_engine.connect() as conn:
            _seed_cell(conn, "A", "2020-01-02", seat_output=_seat_output(1),
                      realized_365d=0.10)
            _seed_cell(conn, "B", "2020-01-02", seat_output=_seat_output(3),
                      realized_365d=0.30)

        def fake_pit(symbol, anchor_date, region="us", *, conn=None,
                    run_llm=False, seat_impl="notch", seats_override=None,
                    persist=None, seed=12345, asof_calibration=None,
                    horizon_days_override=None):
            h = horizon_days_override or 365
            key = {180: "realized_180d_return", 365: "realized_365d_return"}[h]
            if seats_override is not None:
                total = sum(
                    float(n.get("delta_sigma") or 0)
                    for s in seats_override.get("seats") or []
                    for n in (s.get("notches") or []))
                implied = total
            else:
                implied = 0.0
            realized = {"A": 0.10, "B": 0.30}[symbol]
            return {"ok": True, "abstained": False, "upside_pct": implied,
                    key: realized}

        monkeypatch.setattr("app.evals.pit_backtest.run_engine_pit", fake_pit)

        res = kc.run_kernel_confirm(CHASH, region="us", horizons=(365, 180),
                                    conn=db_engine.connect())
        assert res["ok"] is True
        assert res["pooled_rank_ic"]["analyst"] == pytest.approx(1.0)
        assert res["by_horizon"]["365"]["pooled_rank_ic"]["analyst"] == \
            pytest.approx(1.0)
        assert res["by_horizon"]["180"]["pooled_rank_ic"]["analyst"] == \
            pytest.approx(1.0)


# ---------------------------------------------------------------------------
# 3-arm (spine/notch/analyst) support + notch-layer row recognition
# ---------------------------------------------------------------------------

class TestNotchLayerArm:
    def _seed_notch_layer(self, conn, sym: str, anchor: str,
                          deltas: list[float]) -> None:
        seats = [{"seat_id": f"s{i}", "seat_kind": "llm", "abstained": False,
                  "notches": [{"driver": "growth_y1", "delta_sigma": d,
                              "direction": "up" if d >= 0 else "down",
                              "cited_claim_ids": []}]}
                 for i, d in enumerate(deltas)]
        payload = {"ok": True, "symbol": sym, "region": "us", "seats": seats,
                  "n_seats": len(seats), "n_abstained": 0}
        conn.execute(text("""
            INSERT INTO xe_iter_analyst
              (symbol, region, anchor, contract_hash, seat_output_json,
               proxy_scalar, collected_at)
            VALUES (:s,'us',:a,:h,:so,:p,'now')
        """), {"s": sym, "a": anchor, "h": ri.NOTCH_LAYER_CONTRACT_HASH,
               "so": json.dumps(payload), "p": sum(deltas)})
        conn.commit()

    def test_notch_layer_row_detected_by_fixed_hash(self):
        assert kc._is_notch_layer_row(ri.NOTCH_LAYER_CONTRACT_HASH,
                                      {"seats": []})
        assert not kc._is_notch_layer_row(
            CHASH, {"seat_id": "iter_analyst", "notches": []})

    def test_notch_layer_row_detected_by_payload_shape_fallback(self):
        assert kc._is_notch_layer_row("deadbeef" * 8, {"seats": [{"a": 1}]})
        assert not kc._is_notch_layer_row(
            "deadbeef" * 8, {"seat_id": "x", "notches": []})

    def test_notch_layer_composer_filters_cached_deterministic_seats(self):
        det_res = {
            "ok": True, "symbol": "A", "region": "us",
            "seats": [
                {"seat_id": "seat_naive", "seat_kind": "deterministic",
                 "abstained": False, "notches": []}
            ],
        }
        cached = {
            "ok": True, "symbol": "A", "region": "us",
            "seats": [
                {"seat_id": "cached_det", "seat_kind": "deterministic",
                 "abstained": False, "notches": [
                     {"driver": "growth_y1", "delta_sigma": 99}]},
                {"seat_id": "llm_a", "seat_kind": "llm",
                 "abstained": False, "notches": [
                     {"driver": "growth_y1", "delta_sigma": 1}]},
                {"seat_id": "llm_b", "seat_kind": "llm",
                 "abstained": False, "notches": [
                     {"driver": "growth_y1", "delta_sigma": 2}]},
            ],
        }

        out = kc._compose_seats_override_notch_layer(det_res, cached)

        assert [s["seat_id"] for s in out["seats"]] == [
            "seat_naive", "llm_a", "llm_b"]
        assert out["n_seats"] == 3

    def test_include_notch_adds_third_arm_from_separate_cache(
            self, db_engine, monkeypatch):
        with db_engine.connect() as conn:
            _seed_cell(conn, "A", "2020-01-02", seat_output=_seat_output(1),
                      realized_365d=0.10)
            _seed_cell(conn, "B", "2020-01-02", seat_output=_seat_output(3),
                      realized_365d=0.30)
            self._seed_notch_layer(conn, "A", "2020-01-02", [0.5])
            self._seed_notch_layer(conn, "B", "2020-01-02", [1.5])

        def fake_pit(symbol, anchor_date, region="us", *, conn=None,
                    run_llm=False, seat_impl="notch", seats_override=None,
                    persist=None, seed=12345, asof_calibration=None,
                    horizon_days_override=None):
            if seats_override is None:
                implied = 0.0
            else:
                total = sum(
                    float(n.get("delta_sigma") or 0)
                    for s in seats_override.get("seats") or []
                    for n in (s.get("notches") or []))
                implied = total
            realized = {"A": 0.10, "B": 0.30}[symbol]
            return {"ok": True, "abstained": False, "upside_pct": implied,
                    "realized_365d_return": realized}

        monkeypatch.setattr("app.evals.pit_backtest.run_engine_pit", fake_pit)

        res = kc.run_kernel_confirm(CHASH, region="us", include_notch=True,
                                    conn=db_engine.connect())
        assert res["ok"] is True
        assert "notch" in res["arms"]
        anchor_res = res["per_anchor"][0]
        assert anchor_res["ic"]["notch"] is not None
        assert anchor_res["ic"]["analyst"] is not None
        assert "notch_minus_spine" in anchor_res["delta"]
        assert "analyst_minus_notch" in anchor_res["delta"]

    def test_include_notch_for_non_notch_multi_seat_pod(
            self, db_engine, monkeypatch):
        pod_payload_a = {
            "ok": True, "symbol": "A", "region": "us",
            "seats": [
                {"seat_id": "seat_analyst_a1", "seat_kind": "llm",
                 "abstained": False, "notches": [
                     {"driver": "growth_y1", "delta_sigma": 1.0}]},
                {"seat_id": "seat_analyst_a2", "seat_kind": "llm",
                 "abstained": False, "notches": [
                     {"driver": "growth_y1", "delta_sigma": 1.0}]},
            ],
        }
        pod_payload_b = {
            "ok": True, "symbol": "B", "region": "us",
            "seats": [
                {"seat_id": "seat_analyst_a1", "seat_kind": "llm",
                 "abstained": False, "notches": [
                     {"driver": "growth_y1", "delta_sigma": 3.0}]},
                {"seat_id": "seat_analyst_a2", "seat_kind": "llm",
                 "abstained": False, "notches": [
                     {"driver": "growth_y1", "delta_sigma": 3.0}]},
            ],
        }
        with db_engine.connect() as conn:
            _seed_cell(conn, "A", "2020-01-02", chash=ri.ANALYST_POD_CONTRACT_HASH,
                       seat_output=pod_payload_a, realized_365d=0.10)
            _seed_cell(conn, "B", "2020-01-02", chash=ri.ANALYST_POD_CONTRACT_HASH,
                       seat_output=pod_payload_b, realized_365d=0.30)
            self._seed_notch_layer(conn, "A", "2020-01-02", [0.5])
            self._seed_notch_layer(conn, "B", "2020-01-02", [1.5])

        def fake_pit(symbol, anchor_date, region="us", *, conn=None,
                    run_llm=False, seat_impl="notch", seats_override=None,
                    persist=None, seed=12345, asof_calibration=None,
                    horizon_days_override=None):
            implied = 0.0
            if seats_override is not None:
                implied = sum(
                    float(n.get("delta_sigma") or 0)
                    for s in seats_override.get("seats") or []
                    for n in (s.get("notches") or []))
            return {"ok": True, "abstained": False, "upside_pct": implied,
                    "realized_365d_return": {"A": 0.10, "B": 0.30}[symbol]}

        monkeypatch.setattr("app.evals.pit_backtest.run_engine_pit", fake_pit)

        res = kc.run_kernel_confirm("analyst-pod", region="us",
                                    include_notch=True,
                                    conn=db_engine.connect())
        assert res["ok"] is True
        assert res["contract_hash"] == ri.ANALYST_POD_CONTRACT_HASH
        assert "notch" in res["arms"]
        anchor_res = res["per_anchor"][0]
        assert anchor_res["ic"]["analyst"] == pytest.approx(1.0)
        assert anchor_res["ic"]["notch"] == pytest.approx(1.0)
        assert "analyst_minus_notch" in anchor_res["delta"]

    def test_include_notch_missing_row_degrades_gracefully(
            self, db_engine, monkeypatch):
        with db_engine.connect() as conn:
            _seed_cell(conn, "A", "2020-01-02", seat_output=_seat_output(1))

        monkeypatch.setattr(
            "app.evals.pit_backtest.run_engine_pit",
            _make_fake_run_engine_pit([]))

        res = kc.run_kernel_confirm(CHASH, region="us", include_notch=True,
                                    conn=db_engine.connect())
        assert res["ok"] is True
        assert res["cells_confirmed"] == 1
