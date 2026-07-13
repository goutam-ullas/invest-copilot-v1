# tests/test_rank_ic_iterate.py
"""Tests for the cheap contract-iteration harness (app/evals/rank_ic_iterate.py).

The LLM is always mocked (via the llm_stub hook or a monkeypatched _call_claude);
no network calls. SQLite tmp DB + run_migrations. The engine is NOT exercised —
build_context is monkeypatched to a canned context so we test the harness plumbing
(hashing, caching, resumability, proxy math, rank-IC, peer block, schema round-trip)
in isolation.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.evals import rank_ic_iterate as ri


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        ri.ensure_cache_tables(conn)
    return eng


# ---------------------------------------------------------------------------
# (a) contract_hash stability + sensitivity
# ---------------------------------------------------------------------------

def test_contract_hash_stable_and_sensitive():
    h1 = ri.contract_hash({})
    h2 = ri.contract_hash({})
    assert h1 == h2
    # equivalent contracts (defaults filled) hash identically
    assert ri.contract_hash(None) == ri.contract_hash(dict(ri._DEFAULT_KNOBS))
    # changing a knob changes the hash
    assert ri.contract_hash({"use_peer_context": True}) != h1
    assert ri.contract_hash({"output_mode": "mispricing_scalar"}) != h1
    assert ri.contract_hash({"peer_k": 5}) != h1
    # presets resolve
    assert ri.resolve_contract("peers")["use_peer_context"] is True
    assert ri.resolve_contract("scalar")["output_mode"] == "mispricing_scalar"


def test_cli_backfill_180d_subcommand(monkeypatch, capsys):
    captured = {}

    def fake_backfill(*, region):
        captured["region"] = region
        return {"ok": True, "n_rows": 2, "n_backfilled": 1,
                "n_still_missing": 1}

    monkeypatch.setattr(ri, "backfill_realized_180d", fake_backfill)
    rc = ri._main(["backfill-180d", "--region", "us"])
    assert rc == 0
    assert captured["region"] == "us"
    assert "backfilled=1" in capsys.readouterr().out


def test_pg_leaf_cache_ops_rollback_after_execute_failure():
    """A failed per-cell DB helper must not leave Postgres in aborted state."""

    class _Dialect:
        name = "postgresql"

    class _Engine:
        dialect = _Dialect()

    class _Nested:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    class _BoomConn:
        engine = _Engine()

        def __init__(self):
            self.rollback_calls = 0
            self.begin_nested_calls = 0

        def begin_nested(self):
            self.begin_nested_calls += 1
            return _Nested()

        def execute(self, *args, **kwargs):
            raise RuntimeError("synthetic pg failure")

        def rollback(self):
            self.rollback_calls += 1

    conn = _BoomConn()
    ctx = {
        "symbol": "AAPL", "region": "us", "anchor": "2020-01-02",
        "spot": 100.0, "realized_365d": 0.1, "realized_180d": 0.05,
        "inversion": {"invertible": False, "reason": "solve_did_not_converge"},
        "pack_hash": None, "prior_growth": {},
    }

    assert ri._read_context(conn, "AAPL", "us", "2020-01-02") is None
    assert ri._cached_realized_from_features(
        conn, "AAPL", "us", "2020-01-02", horizon=180) is None
    ri._upsert_context(conn, ctx)
    ri._upsert_analyst(conn, "AAPL", "us", "2020-01-02", "hash", {}, None)
    assert ri._analyst_exists(conn, "AAPL", "us", "2020-01-02", "hash") is False

    assert conn.begin_nested_calls == 5
    assert conn.rollback_calls == 5


# ---------------------------------------------------------------------------
# (c) proxy_scalar math
# ---------------------------------------------------------------------------

def test_proxy_scalar_notches_sum():
    out = {"abstained": False, "notches": [
        {"driver": "growth_y1", "delta_sigma": 3},
        {"driver": "margin", "delta_sigma": -1},
        {"driver": "terminal", "delta_sigma": 2},
    ]}
    assert ri._proxy_scalar(out, "notches") == 4.0


def test_proxy_scalar_mispricing_passthrough():
    assert ri._proxy_scalar({"abstained": False, "mispricing": -3},
                            "mispricing_scalar") == -3.0


def test_proxy_scalar_abstain_is_none():
    assert ri._proxy_scalar({"abstained": True, "notches": []}, "notches") is None
    assert ri._proxy_scalar({"abstained": False, "notches": []}, "notches") == 0.0
    assert ri._proxy_scalar({}, "mispricing_scalar") is None


# ---------------------------------------------------------------------------
# (d) score rank-IC on a hand-built fixture
# ---------------------------------------------------------------------------

def _seed_scored_cells(conn, chash, pairs, anchor="2020-01-02"):
    """pairs = [(symbol, proxy, realized)]."""
    for sym, proxy, realized in pairs:
        conn.execute(text("""
            INSERT OR IGNORE INTO xe_iter_context
              (symbol, region, anchor, spot, realized_365d, inversion_json,
               prior_growth_json, built_at)
            VALUES (:s,'us',:a, 100.0, :r, '{}', '{}', 'now')
        """), {"s": sym, "a": anchor, "r": realized})
        conn.execute(text("""
            INSERT INTO xe_iter_analyst
              (symbol, region, anchor, contract_hash, seat_output_json,
               proxy_scalar, collected_at)
            VALUES (:s,'us',:a,:h,'{}',:p,'now')
        """), {"s": sym, "a": anchor, "h": chash, "p": proxy})
    conn.commit()


def test_score_perfect_rank_ic(db_engine):
    chash = "perfectrank"
    with db_engine.connect() as conn:
        # proxy monotonically increasing with realized → +1
        _seed_scored_cells(conn, chash, [
            ("A", 1.0, 0.05), ("B", 2.0, 0.10),
            ("C", 3.0, 0.20), ("D", 4.0, 0.30)])
    res = ri.score(chash, conn=db_engine.connect())
    assert res["ok"]
    assert res["pooled_mean_ic"] == pytest.approx(1.0)
    assert res["per_anchor"]["2020-01-02"]["n"] == 4


def test_score_reversed_rank_ic(db_engine):
    chash = "reversed"
    with db_engine.connect() as conn:
        _seed_scored_cells(conn, chash, [
            ("A", 4.0, 0.05), ("B", 3.0, 0.10),
            ("C", 2.0, 0.20), ("D", 1.0, 0.30)])
    res = ri.score(chash, conn=db_engine.connect())
    assert res["pooled_mean_ic"] == pytest.approx(-1.0)


def test_score_resolves_12char_prefix(db_engine):
    """collect prints a 12-char prefix but stores the full 64-char hash — score
    must resolve the prefix (the real-smoke bug)."""
    full = "fc3a012a8470fd1dcd30885ac8b21573fb26af66a47485bf8d5a8a594c5429b7"
    with db_engine.connect() as conn:
        _seed_scored_cells(conn, full, [
            ("A", 1.0, 0.05), ("B", 2.0, 0.10),
            ("C", 3.0, 0.20), ("D", 4.0, 0.30)])
    res = ri.score(full[:12], conn=db_engine.connect())  # pass the printed prefix
    assert res["ok"] and res["contract_hash"] == full
    assert res["pooled_mean_ic"] == pytest.approx(1.0)
    # a non-matching prefix fails cleanly
    miss = ri.score("deadbeef0000", conn=db_engine.connect())
    assert miss["ok"] is False and "no_or_ambiguous_hash" in miss["reason"]


# ---------------------------------------------------------------------------
# (e) peer-context block: peer_k peers, no price token
# ---------------------------------------------------------------------------

def test_peer_context_block():
    ctx_by_cell = {
        ("AAA", "2020-01-02"): {"inversion": {"invertible": True, "sector": "Tech",
            "per_driver_percentiles": {"growth_y1": 80, "margin": 60}}},
        ("BBB", "2020-01-02"): {"inversion": {"invertible": True, "sector": "Tech",
            "per_driver_percentiles": {"growth_y1": 40, "margin": 55}}},
        ("CCC", "2020-01-02"): {"inversion": {"invertible": True, "sector": "Tech",
            "per_driver_percentiles": {"growth_y1": 20, "margin": 30}}},
        ("DDD", "2020-01-02"): {"inversion": {"invertible": True, "sector": "Tech",
            "per_driver_percentiles": {"growth_y1": 90, "margin": 70}}},
        # different anchor — must be excluded
        ("ZZZ", "2019-01-02"): {"inversion": {"invertible": True, "sector": "Tech",
            "per_driver_percentiles": {"growth_y1": 10}}},
    }
    block = ri._peer_context_block("AAA", "2020-01-02", "us", 2, ctx_by_cell)
    assert block  # non-empty
    # exactly peer_k peer lines (+1 header)
    peer_lines = [ln for ln in block.splitlines() if ln.strip().split(":")[0].strip()
                  in ("BBB", "CCC", "DDD")]
    assert len(peer_lines) == 2
    assert "ZZZ" not in block   # wrong anchor excluded
    assert "AAA" not in block   # self excluded
    # no price token
    from app.evals import analyst_seat_v3 as a3
    assert not a3._PRICE_TOKEN_RE.search(block)


# ---------------------------------------------------------------------------
# collect: caching-once, resumability, dry-run zero-network — with a canned ctx
# ---------------------------------------------------------------------------

@pytest.fixture
def patched_engine(db_engine, monkeypatch):
    """Route the harness at the tmp DB + stub the contract-independent context
    build with a spy counter (so we can assert build_context runs once)."""
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)

    calls = {"build_context": 0, "pack": 0, "claims": 0}

    def fake_build_context(conn, sym, region, anchor, *, seed=12345):
        calls["build_context"] += 1
        return {
            "symbol": sym, "region": region, "anchor": anchor, "spot": 100.0,
            "realized_365d": 0.10 if sym == "AAA" else -0.05,
            "inversion": {"invertible": True, "sector": "Tech",
                          "per_driver_percentiles": {"growth_y1": 50}},
            "pack_hash": None, "prior_growth": {},
        }

    def fake_collect_one(conn, sym, region, anchor, ctx, contract,
                         ctx_by_cell, *, stub=None):
        calls["pack"] += 1
        # honor the stub so dry-run stays zero-network
        if stub is not None:
            schema = (ri._MISPRICING_SCHEMA
                      if contract["output_mode"] == "mispricing_scalar"
                      else {"notches": "..."})
            return stub("sys", f"{sym}", schema, "m")
        return {"abstained": False, "notches": [
            {"driver": "growth_y1", "delta_sigma": 2}]}

    monkeypatch.setattr(ri, "build_context", fake_build_context)
    monkeypatch.setattr(ri, "_collect_one_analyst", fake_collect_one)
    return db_engine, calls


def test_collect_caches_context_once_and_resumable(patched_engine):
    eng, calls = patched_engine
    c1 = ri.resolve_contract("baseline")
    c2 = ri.resolve_contract("peers")  # different contract, SAME cells

    r1 = ri.collect(["AAA", "BBB"], ["2020-01-02"], c1, dry_run=True,
                    verbose=False)
    assert r1["ok"]
    assert r1["contexts_built"] == 2
    assert calls["build_context"] == 2

    # re-collect for a DIFFERENT contract → contexts reused, not rebuilt
    r2 = ri.collect(["AAA", "BBB"], ["2020-01-02"], c2, dry_run=True,
                    verbose=False)
    assert r2["contexts_built"] == 0
    assert r2["contexts_reused"] == 2
    assert calls["build_context"] == 2  # unchanged

    # re-collect SAME contract again → analyst rows already exist → skipped
    r3 = ri.collect(["AAA", "BBB"], ["2020-01-02"], c1, dry_run=True,
                    verbose=False)
    assert r3["analyst_collected"] == 0
    assert r3["analyst_skipped"] == 2


def test_collect_dry_run_zero_network(patched_engine, monkeypatch):
    eng, _calls = patched_engine
    # make any real LLM call explode — dry-run must never reach it
    import app.integrations.openai_llm as llm
    monkeypatch.setattr(llm, "_call_claude",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("network called")))
    monkeypatch.setattr(llm, "_call_openai",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("network called")))
    res = ri.collect(["AAA"], ["2020-01-02"], "baseline", dry_run=True,
                     verbose=False)
    assert res["ok"]
    assert res["analyst_collected"] == 1


def test_collect_does_not_cache_transient_llm_failure(patched_engine,
                                                      monkeypatch):
    eng, _calls = patched_engine

    def transient_failure(conn, sym, region, anchor, ctx, contract,
                          ctx_by_cell, *, stub=None):
        return {"abstained": True, "abstain_reason": "llm_unavailable"}

    monkeypatch.setattr(ri, "_collect_one_analyst", transient_failure)
    res = ri.collect(["AAA"], ["2020-01-02"], "baseline", dry_run=False,
                     verbose=False)
    assert res["ok"]
    assert res["analyst_collected"] == 0
    assert res["analyst_failed_transient"] == 1

    with eng.connect() as conn:
        row = conn.execute(text("""
            SELECT 1 FROM xe_iter_analyst
             WHERE symbol='AAA' AND contract_hash=:h
        """), {"h": ri.contract_hash(ri.resolve_contract("baseline"))}).fetchone()
    assert row is None


def test_analyst_exists_ignores_cached_transient_failure(db_engine):
    with db_engine.connect() as conn:
        ri._upsert_analyst(
            conn, "AAA", "us", "2020-01-02", "hash",
            {"abstained": True, "abstain_reason": "llm_unavailable"},
            None,
        )
        assert ri._analyst_exists(conn, "AAA", "us", "2020-01-02", "hash") is False

        ri._upsert_analyst(
            conn, "BBB", "us", "2020-01-02", "hash",
            {"abstained": False, "notches": []},
            0.0,
        )
        assert ri._analyst_exists(conn, "BBB", "us", "2020-01-02", "hash") is True


def test_transient_failure_detector_ignores_business_credit_terms():
    assert ri._contains_transient_failure(
        {"rationale": "Credit Karma segment demand improved"}) is False
    assert ri._contains_transient_failure(
        {"error": "insufficient_quota"}) is True
    assert ri._contains_transient_failure(
        {"error": "Anthropic low credit balance"}) is True


# ---------------------------------------------------------------------------
# (b)+(g) real _run_variant_analyst with a mocked LLM: notches + scalar
# ---------------------------------------------------------------------------

def _fake_pack():
    return {"ok": True, "content_hash": "h"}


def test_run_variant_notches_mode(monkeypatch):
    contract = ri.resolve_contract("baseline")
    ctx = {"symbol": "AAA", "inversion": {"invertible": True,
           "per_driver_percentiles": {"growth_y1": 50}}}

    # a cited claim so _finalize_seat_output keeps the notch (uncited → dropped)
    claim = {"claim_id": "C1", "tier": "A"}
    claims_by_id = {"C1": claim}

    def stub(system, user, schema, model):
        assert "delta_sigma" in str(schema)  # got the notch schema
        return {"notches": [{"driver": "growth_y1", "delta_sigma": 3,
                             "direction": "up", "cited_claim_ids": ["C1"]}],
                "p_exceed": {}, "fundamental_path": [], "falsifiers": []}

    out = ri._run_variant_analyst(ctx, contract, [claim], claims_by_id,
                                  _fake_pack(), llm_stub=stub)
    assert out["notches"][0]["driver"] == "growth_y1"
    assert ri._proxy_scalar(out, "notches") == 3.0


def test_run_variant_mispricing_mode_roundtrip(monkeypatch):
    contract = ri.resolve_contract("scalar")
    ctx = {"symbol": "AAA", "inversion": {"invertible": True,
           "per_driver_percentiles": {}}}

    captured = {}

    def stub(system, user, schema, model):
        captured["schema"] = schema
        return {"mispricing": 12, "rationale": "way undervalued"}  # out of range

    out = ri._run_variant_analyst(ctx, contract, [], {}, _fake_pack(),
                                  llm_stub=stub)
    assert "mispricing" in captured["schema"]           # variant schema used
    assert out["mispricing"] == 5                        # clamped into [-5,5]
    assert ri._proxy_scalar(out, "mispricing_scalar") == 5.0


def test_run_variant_llm_failure_abstains():
    contract = ri.resolve_contract("baseline")
    ctx = {"symbol": "AAA", "inversion": {}}

    def boom(*a, **k):
        raise RuntimeError("boom")

    out = ri._run_variant_analyst(ctx, contract, [], {}, _fake_pack(),
                                  llm_stub=boom)
    assert out["abstained"] is True


# ---------------------------------------------------------------------------
# compare
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# collect_notch_layer — caches the FULL persona-notch-seat layer, wholesale
# ---------------------------------------------------------------------------

def _fake_seats_result(sym: str, deltas: list[float]) -> dict:
    seats = []
    for i, d in enumerate(deltas):
        seats.append({
            "seat_id": f"seat_{i}", "seat_kind": "llm", "abstained": False,
            "notches": [{"driver": "growth_y1", "delta_sigma": d,
                        "direction": "up" if d >= 0 else "down",
                        "cited_claim_ids": []}],
        })
    return {"ok": True, "symbol": sym, "region": "us", "seats": seats,
            "n_seats": len(seats), "n_abstained": 0}


@pytest.fixture
def patched_notch_engine(db_engine, monkeypatch):
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)

    def fake_build_context(conn, sym, region, anchor, *, seed=12345):
        return {
            "symbol": sym, "region": region, "anchor": anchor, "spot": 100.0,
            "realized_365d": 0.10, "realized_180d": 0.05,
            "inversion": {"invertible": True, "sector": "Tech"},
            "pack_hash": None, "prior_growth": {},
        }

    monkeypatch.setattr(ri, "build_context", fake_build_context)
    return db_engine


def test_collect_notch_layer_caches_full_seats_list(patched_notch_engine,
                                                     monkeypatch):
    calls = {"n": 0}

    def fake_run_seats(sym, region="us", *, conn=None, as_of=None,
                       run_llm=True):
        calls["n"] += 1
        assert run_llm is True  # a genuine paid collect, not a free replay
        return _fake_seats_result(sym, [1.0, -2.0, 0.5])

    monkeypatch.setattr("app.engines.expectations.forecast_seats."
                        "run_seats_for_symbol", fake_run_seats)

    res = ri.collect_notch_layer(["AAA", "BBB"], ["2020-01-02"], dry_run=False,
                                 verbose=False)
    assert res["ok"] is True
    assert res["contract_hash"] == ri.NOTCH_LAYER_CONTRACT_HASH
    assert res["notch_collected"] == 2
    assert calls["n"] == 2

    with patched_notch_engine.connect() as conn:
        row = conn.execute(
            text("SELECT seat_output_json, proxy_scalar FROM xe_iter_analyst "
                 "WHERE symbol='AAA' AND contract_hash=:h"),
            {"h": ri.NOTCH_LAYER_CONTRACT_HASH}).fetchone()
    assert row is not None
    payload = ri._json_load(row._mapping["seat_output_json"])
    assert isinstance(payload["seats"], list)
    assert len(payload["seats"]) == 3
    # proxy = sum of delta_sigma across all non-abstained LLM seats
    assert row._mapping["proxy_scalar"] == pytest.approx(-0.5)


def test_collect_notch_layer_idempotent_resumable(patched_notch_engine,
                                                   monkeypatch):
    calls = {"n": 0}

    def fake_run_seats(sym, region="us", *, conn=None, as_of=None,
                       run_llm=True):
        calls["n"] += 1
        return _fake_seats_result(sym, [1.0])

    monkeypatch.setattr("app.engines.expectations.forecast_seats."
                        "run_seats_for_symbol", fake_run_seats)

    r1 = ri.collect_notch_layer(["AAA"], ["2020-01-02"], verbose=False)
    assert r1["notch_collected"] == 1
    assert calls["n"] == 1

    r2 = ri.collect_notch_layer(["AAA"], ["2020-01-02"], verbose=False)
    assert r2["notch_collected"] == 0
    assert r2["notch_skipped"] == 1
    assert calls["n"] == 1  # not re-paid


def test_collect_notch_layer_dry_run_zero_network(patched_notch_engine,
                                                   monkeypatch):
    def boom(*a, **k):
        raise AssertionError("dry-run must never call run_seats_for_symbol")

    monkeypatch.setattr("app.engines.expectations.forecast_seats."
                        "run_seats_for_symbol", boom)

    res = ri.collect_notch_layer(["AAA"], ["2020-01-02"], dry_run=True,
                                 verbose=False)
    assert res["ok"] is True
    assert res["notch_collected"] == 1
    assert res["llm_calls"] == 0


def test_collect_notch_layer_does_not_cache_transient_failure(
        patched_notch_engine, monkeypatch):
    def failed_run_seats(sym, region="us", *, conn=None, as_of=None,
                         run_llm=True):
        return {"ok": False, "seats": [], "error": "llm_unavailable"}

    monkeypatch.setattr("app.engines.expectations.forecast_seats."
                        "run_seats_for_symbol", failed_run_seats)

    res = ri.collect_notch_layer(["AAA"], ["2020-01-02"], dry_run=False,
                                 verbose=False)
    assert res["ok"] is True
    assert res["notch_collected"] == 0
    assert res["notch_failed_transient"] == 1

    with patched_notch_engine.connect() as conn:
        row = conn.execute(text("""
            SELECT 1 FROM xe_iter_analyst
             WHERE symbol='AAA' AND contract_hash=:h
        """), {"h": ri.NOTCH_LAYER_CONTRACT_HASH}).fetchone()
    assert row is None


def test_collect_analyst_pod_caches_full_a1_a2_seats(patched_notch_engine,
                                                     monkeypatch):
    calls = {"n": 0}

    def fake_run_pod(sym, region="us", *, conn=None, as_of=None,
                     run_llm=True, seed=12345, use_shared_substrate=False,
                     **_kw):
        calls["n"] += 1
        assert run_llm is True
        assert use_shared_substrate is False
        return _fake_seats_result(sym, [2.0, -0.5])

    monkeypatch.setattr("app.evals.analyst_seat_v3.run_analyst_pod",
                        fake_run_pod)

    res = ri.collect_analyst_pod(["AAA", "BBB"], ["2020-01-02"],
                                 dry_run=False, verbose=False)
    assert res["ok"] is True
    assert res["contract_hash"] == ri.ANALYST_POD_CONTRACT_HASH
    assert res["pod_collected"] == 2
    assert calls["n"] == 2

    with patched_notch_engine.connect() as conn:
        row = conn.execute(
            text("SELECT seat_output_json, proxy_scalar FROM xe_iter_analyst "
                 "WHERE symbol='AAA' AND contract_hash=:h"),
            {"h": ri.ANALYST_POD_CONTRACT_HASH}).fetchone()
    assert row is not None
    payload = ri._json_load(row._mapping["seat_output_json"])
    assert isinstance(payload["seats"], list)
    assert len(payload["seats"]) == 2
    assert row._mapping["proxy_scalar"] == pytest.approx(1.5)


def test_collect_analyst_pod_idempotent_resumable(patched_notch_engine,
                                                  monkeypatch):
    calls = {"n": 0}

    def fake_run_pod(sym, region="us", *, conn=None, as_of=None,
                     run_llm=True, seed=12345, use_shared_substrate=False,
                     **_kw):
        calls["n"] += 1
        return _fake_seats_result(sym, [1.0])

    monkeypatch.setattr("app.evals.analyst_seat_v3.run_analyst_pod",
                        fake_run_pod)

    r1 = ri.collect_analyst_pod(["AAA"], ["2020-01-02"], verbose=False)
    assert r1["pod_collected"] == 1
    assert calls["n"] == 1

    r2 = ri.collect_analyst_pod(["AAA"], ["2020-01-02"], verbose=False)
    assert r2["pod_collected"] == 0
    assert r2["pod_skipped"] == 1
    assert calls["n"] == 1


def test_collect_analyst_pod_dry_run_does_not_cache_row(
        patched_notch_engine, monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("dry-run must not call analyst pod")

    monkeypatch.setattr("app.evals.analyst_seat_v3.run_analyst_pod",
                        fail_if_called)

    res = ri.collect_analyst_pod(["AAA"], ["2020-01-02"], dry_run=True,
                                 verbose=False)
    assert res["ok"] is True
    assert res["pod_collected"] == 1
    assert res["llm_calls"] == 0

    with patched_notch_engine.connect() as conn:
        row = conn.execute(text("""
            SELECT 1 FROM xe_iter_analyst
             WHERE symbol='AAA' AND contract_hash=:h
        """), {"h": ri.ANALYST_POD_CONTRACT_HASH}).fetchone()
    assert row is None


def test_collect_analyst_pod_shared_substrate_uses_separate_hash(
        patched_notch_engine, monkeypatch):
    calls = {"n": 0, "flags": []}

    def fake_run_pod(sym, region="us", *, conn=None, as_of=None,
                     run_llm=True, seed=12345, use_shared_substrate=False,
                     **_kw):
        calls["n"] += 1
        calls["flags"].append(use_shared_substrate)
        return _fake_seats_result(sym, [1.25])

    monkeypatch.setattr("app.evals.analyst_seat_v3.run_analyst_pod",
                        fake_run_pod)

    res = ri.collect_analyst_pod(
        ["AAA"], ["2020-01-02"], verbose=False,
        use_shared_substrate=True)

    assert res["ok"] is True
    assert res["contract_hash"] == ri.ANALYST_POD_SUBSTRATE_CONTRACT_HASH
    assert calls["flags"] == [True]

    with patched_notch_engine.connect() as conn:
        base = conn.execute(text("""
            SELECT 1 FROM xe_iter_analyst
             WHERE symbol='AAA' AND contract_hash=:h
        """), {"h": ri.ANALYST_POD_CONTRACT_HASH}).fetchone()
        sub = conn.execute(text("""
            SELECT 1 FROM xe_iter_analyst
             WHERE symbol='AAA' AND contract_hash=:h
        """), {"h": ri.ANALYST_POD_SUBSTRATE_CONTRACT_HASH}).fetchone()
    assert base is None
    assert sub is not None


def test_collect_analyst_pod_spot_aware_uses_separate_hash_and_passes_spot(
        patched_notch_engine, monkeypatch):
    calls = {"kwargs": []}

    def fake_run_pod(sym, region="us", *, conn=None, as_of=None,
                     run_llm=True, seed=12345, use_shared_substrate=False,
                     spot_aware=False, spot=None):
        calls["kwargs"].append({
            "use_shared_substrate": use_shared_substrate,
            "spot_aware": spot_aware,
            "spot": spot,
        })
        return _fake_seats_result(sym, [1.75])

    monkeypatch.setattr("app.evals.analyst_seat_v3.run_analyst_pod",
                        fake_run_pod)

    res = ri.collect_analyst_pod(
        ["AAA"], ["2020-01-02"], verbose=False,
        use_shared_substrate=True, spot_aware=True)

    assert res["ok"] is True
    assert res["contract_hash"] == ri.ANALYST_POD_SUBSTRATE_SPOT_CONTRACT_HASH
    assert calls["kwargs"] == [{
        "use_shared_substrate": True,
        "spot_aware": True,
        "spot": 100.0,
    }]

    with patched_notch_engine.connect() as conn:
        row = conn.execute(text("""
            SELECT seat_output_json, proxy_scalar FROM xe_iter_analyst
             WHERE symbol='AAA' AND contract_hash=:h
        """), {"h": ri.ANALYST_POD_SUBSTRATE_SPOT_CONTRACT_HASH}).fetchone()
    assert row is not None
    assert row._mapping["proxy_scalar"] == pytest.approx(1.75)


def test_notch_layer_proxy_scalar_sums_llm_seats_only():
    result = {
        "seats": [
            {"seat_kind": "llm", "abstained": False,
             "notches": [{"delta_sigma": 2}, {"delta_sigma": -1}]},
            {"seat_kind": "llm", "abstained": True,
             "notches": [{"delta_sigma": 99}]},  # excluded: abstained
            {"seat_kind": "deterministic", "abstained": False,
             "notches": [{"delta_sigma": 5}]},  # excluded: not llm
        ]
    }
    assert ri._notch_layer_proxy_scalar(result) == pytest.approx(1.0)


def test_compare_ranks_contracts(db_engine):
    with db_engine.connect() as conn:
        _seed_scored_cells(conn, "good", [
            ("A", 1.0, 0.05), ("B", 2.0, 0.10), ("C", 3.0, 0.20)])
        _seed_scored_cells(conn, "bad", [
            ("A", 3.0, 0.05), ("B", 2.0, 0.10), ("C", 1.0, 0.20)],
            anchor="2020-01-02")
    res = ri.compare(["bad", "good"], conn=db_engine.connect())
    assert res["ok"]
    assert res["ranking"][0] == "good"  # +1 IC ranks above -1 IC
