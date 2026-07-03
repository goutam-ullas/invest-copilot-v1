"""Tests for the Expectations Engine Phase 3 (PR-3.3) — the price-blind grader
SEATS + the Stage-B additions (options_implied, pack_leak_check, retrieval
determinism).

The two load-bearing invariants under test:
  1. A seat's OUTPUT can NEVER carry a price-typed field — a seat that tries to
     return a dollar value has it stripped/rejected.
  2. The deterministic validator CLIPS over-cap notches and DROPS uncited ones,
     never re-prompting.

Plus: deterministic seats are deterministic; options_implied degrades cleanly
with no chains; the leak-check backstop catches a planted price in a pack;
retrieval is now reproducible (same inputs → same content_hash). LLM clients
are MOCKED — no real API calls.
"""
from __future__ import annotations

import json
import types

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.expectations.forecast_seats as fs
import app.engines.expectations.options_implied as oi
import app.engines.expectations.pack_leak_check as plc
import app.engines.expectations.evidence_retrieval as er


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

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


def _claims_by_id(*claims):
    return {c["claim_id"]: c for c in claims}


def _claim(cid, tier, cap, driver="growth_y1"):
    return {"claim_id": cid, "tier": tier, "notch_cap": cap, "driver": driver,
            "polarity": "positive", "claim_text": "x"}


def _enable_retrieval(monkeypatch):
    """settings is a frozen dataclass — swap er.settings for a stub with the
    retrieval flag on (and the model default)."""
    stub = types.SimpleNamespace(
        XE_EVIDENCE_RETRIEVAL_ENABLED=True,
        XE_EVIDENCE_RETRIEVAL_MODEL="claude-haiku-4-5",
        XE_PACK_SPOT_BAND=0.30,
    )
    monkeypatch.setattr(er, "settings", stub)


# ===========================================================================
# INVARIANT 2 — no price-typed field can ever be emitted
# ===========================================================================

def test_empty_output_has_no_price_key():
    """The canonical seat-output schema carries no price/target/valuation key."""
    out = fs._empty_seat_output("seat_x", "llm")
    for k in out.keys():
        assert not fs._PRICE_KEY_RE.search(k), f"schema key {k} names a price"
    assert not fs._has_price_field(out)


def test_reject_price_fields_strips_dollar_output():
    """A seat that tries to return a dollar/target/fair-value field has it
    STRIPPED before anything is read (the second invariant's enforcement)."""
    raw = {
        "notches": [{"driver": "growth_y1", "delta_sigma": 1,
                     "cited_claim_ids": ["c1"], "direction": "up"}],
        "p_exceed": {"growth_y1": 0.6},
        # a model hallucinating valuation output:
        "fair_value": 250.0,
        "price_target": 300,
        "upside_pct": 42.0,
        "target_price_per_share": 275,
    }
    clean, stripped = fs._reject_price_fields(raw)
    assert "notches" in clean and "p_exceed" in clean
    # every price-named field is gone
    for bad in ("fair_value", "price_target", "upside_pct", "target_price_per_share"):
        assert bad not in clean
        assert bad in stripped


def test_finalize_strips_residual_price_key_without_raising():
    """Defence-in-depth: a residual price-named key present at finalize time is
    STRIPPED (not asserted/raised) so the invariant holds even under `python -O`
    and the never-raise contract is honoured."""
    out = fs._empty_seat_output("seat_x", "llm")
    out["price_target"] = 500.0          # a residual price key slipped through
    assert fs._has_price_field(out) is True
    fin = fs._finalize_seat_output(out, {})
    assert "price_target" not in fin
    assert fs._has_price_field(fin) is False


def test_seat_that_emits_price_is_rejected(monkeypatch, db_engine):
    """End-to-end: an LLM seat whose raw output includes a dollar value produces
    a finalized output with NO price field (the assertion in _finalize holds)."""
    def fake_call_claude(system, user, schema, model):
        # a rogue model that emits a price target alongside notches
        return {
            "notches": [{"driver": "growth_y1", "delta_sigma": 1,
                         "cited_claim_ids": ["cok"], "direction": "up"}],
            "p_exceed": {"growth_y1": 0.62},
            "fundamental_path": [], "falsifiers": [],
            "price_target": 999.0, "fair_value_per_share": 812.5,
        }
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", fake_call_claude)
    claims = [_claim("cok", "A", 4)]
    out = fs._run_llm_seat(
        seat_id="seat_sonnet_persistence", provider="anthropic",
        model="claude-sonnet-4-6", persona="X",
        pack={"symbol": "NVDA", "evidence": {}}, claims=claims,
        claims_by_id=_claims_by_id(*claims))
    # no price field survived
    assert not fs._has_price_field(out)
    assert "price_target" not in out and "fair_value_per_share" not in out
    # the legitimate notch DID survive
    assert len(out["notches"]) == 1
    assert out["notches"][0]["driver"] == "growth_y1"


# ===========================================================================
# THE VALIDATOR — clip over-cap, drop uncited
# ===========================================================================

def test_validator_clips_over_cap_notch():
    """A Tier-C claim caps at ±1; a seat citing it with |delta|=3 is CLIPPED to
    ±1 (sign/direction preserved), and clipped_count increments."""
    claims_by_id = _claims_by_id(_claim("cC", "C", 1))
    notches = [{"driver": "growth_y1", "delta_sigma": 3, "direction": "up",
                "cited_claim_ids": ["cC"]}]
    val, clipped, dropped = fs.validate_notches(notches, claims_by_id)
    assert clipped == 1 and dropped == 0
    assert len(val) == 1
    assert val[0]["delta_sigma"] == 1  # clipped to the Tier-C cap
    assert val[0]["direction"] == "up"


def test_validator_clips_negative_over_cap_preserves_sign():
    """A negative over-cap notch clips magnitude but keeps the down direction."""
    claims_by_id = _claims_by_id(_claim("cB", "B", 2))
    notches = [{"driver": "margin", "delta_sigma": -5, "direction": "down",
                "cited_claim_ids": ["cB"]}]
    val, clipped, dropped = fs.validate_notches(notches, claims_by_id)
    assert clipped == 1
    assert val[0]["delta_sigma"] == -2  # clipped to Tier-B cap, sign kept


def test_validator_drops_uncited_notch():
    """A notch citing NO claim (or a claim_id not in this symbol's evidence) is
    DROPPED — the claim vocabulary is the only licence to move a driver."""
    claims_by_id = _claims_by_id(_claim("cA", "A", 4))
    notches = [
        {"driver": "growth_y1", "delta_sigma": 2, "direction": "up",
         "cited_claim_ids": []},                      # uncited → drop
        {"driver": "margin", "delta_sigma": 1, "direction": "up",
         "cited_claim_ids": ["ghost"]},               # unknown id → drop
        {"driver": "terminal", "delta_sigma": 1, "direction": "up",
         "cited_claim_ids": ["cA"]},                  # valid → keep
    ]
    val, clipped, dropped = fs.validate_notches(notches, claims_by_id)
    assert dropped == 2
    assert len(val) == 1
    assert val[0]["driver"] == "terminal"


def test_validator_best_tier_cap_wins():
    """When a notch cites multiple claims, the MAX cap (best evidence) applies."""
    claims_by_id = _claims_by_id(_claim("cC", "C", 1), _claim("cA", "A", 4))
    notches = [{"driver": "growth_y1", "delta_sigma": 4, "direction": "up",
                "cited_claim_ids": ["cC", "cA"]}]
    val, clipped, dropped = fs.validate_notches(notches, claims_by_id)
    assert clipped == 0  # 4 ≤ A-cap(4), no clip despite the C claim
    assert val[0]["delta_sigma"] == 4


def test_validator_absolute_cap():
    """Even a Tier-A claim can't push past the absolute ±4 cap."""
    claims_by_id = _claims_by_id({"claim_id": "cA", "tier": "A", "notch_cap": 99})
    notches = [{"driver": "growth_y1", "delta_sigma": 10, "direction": "up",
                "cited_claim_ids": ["cA"]}]
    val, clipped, dropped = fs.validate_notches(notches, claims_by_id)
    assert clipped == 1
    assert abs(val[0]["delta_sigma"]) == fs._ABS_NOTCH_CAP


# ===========================================================================
# NORMALIZERS — coerce raw → strict schema
# ===========================================================================

def test_normalize_notches_rejects_bad_driver_and_zero():
    raw = [
        {"driver": "revenue", "delta_sigma": 2},          # bad driver → drop
        {"driver": "growth_y1", "delta_sigma": 0},        # zero → drop
        {"driver": "margin", "delta_sigma": 1.4, "direction": "up",
         "cited_claim_ids": "c1"},                        # coerce str→[str], round
    ]
    out = fs._normalize_notches(raw)
    assert len(out) == 1
    assert out[0]["driver"] == "margin"
    assert out[0]["delta_sigma"] == 1
    assert out[0]["cited_claim_ids"] == ["c1"]


def test_normalize_p_exceed_range_and_scale():
    raw = {"growth_y1": 62, "margin": 0.4, "junk": 0.9, "terminal": 1.5}
    out = fs._normalize_p_exceed(raw)
    assert out["growth_y1"] == 0.62   # 0-100 → 0-1
    assert out["margin"] == 0.4
    assert "junk" not in out          # non-driver dropped
    assert out["terminal"] == 1.0     # clamped


# ===========================================================================
# DETERMINISTIC SEATS — determinism + clean abstain
# ===========================================================================

def test_naive_seat_is_flat_and_deterministic():
    a = fs._seat_naive()
    b = fs._seat_naive()
    assert a["notches"] == [] == b["notches"]
    assert a["p_exceed"] == {d: 0.50 for d in fs.DRIVERS}
    assert a == b
    assert not fs._has_price_field(a)


def test_deterministic_seats_finalize_without_citation(monkeypatch, db_engine):
    """A deterministic seat's notches survive finalization even though it cites
    NO claim (they're anchored in market data, not the filing vocabulary)."""
    out = fs._empty_seat_output("seat_factor_momentum", "deterministic")
    out["notches"] = [fs._notch("growth_y1", 5)]  # over the absolute cap
    fin = fs._finalize_seat_output(out, {})
    assert len(fin["notches"]) == 1                # NOT dropped (deterministic)
    assert abs(fin["notches"][0]["delta_sigma"]) == fs._ABS_NOTCH_CAP  # clipped
    assert fin["clipped_count"] == 1


def test_factor_momentum_seat_deterministic(patched, db_engine):
    """Same screen_results z-scores → identical seat output on repeat calls."""
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS screen_results "
                       "(symbol TEXT, score_growth REAL, score_momentum REAL, "
                       " score_quality REAL, run_ts TEXT)"))
        c.execute(text("INSERT INTO screen_results VALUES "
                       "('ABC', 1.5, 1.2, -1.3, '2026-01-01')"))
    with db_engine.connect() as conn:
        a = fs._seat_factor_momentum(conn, "ABC")
        b = fs._seat_factor_momentum(conn, "ABC")
    assert a["notches"] == b["notches"]
    # +growth (z≥1) and -margin (quality z≤-1)
    drivers = {n["driver"]: n["delta_sigma"] for n in a["notches"]}
    assert drivers.get("margin", 0) < 0
    assert any(n["driver"] == "growth_y1" and n["delta_sigma"] > 0 for n in a["notches"])
    assert not fs._has_price_field(a)


def test_factor_momentum_seat_abstains_without_scores(patched, db_engine):
    with db_engine.connect() as conn:
        out = fs._seat_factor_momentum(conn, "NOPE")
    assert out["abstained"] is True
    assert out["abstain_reason"] == "no_screen_scores"


# ===========================================================================
# OPTIONS-IMPLIED SEAT — degrade cleanly with no chains
# ===========================================================================

def test_options_implied_abstains_no_chain(monkeypatch):
    """No options chain (fetch returns None) → clean abstain, no fabricated
    notch."""
    monkeypatch.setattr("app.data.market_data.fetch_options_flow_signal",
                        lambda sym, region=None: None)
    out = oi.compute_options_implied_seat("NVDA", "us")
    assert out["abstained"] is True
    assert out["abstain_reason"] == "no_options_chain"
    assert out["notches"] == []


def test_options_implied_non_us_abstains():
    out = oi.compute_options_implied_seat("BP.L", "uk")
    assert out["abstained"] is True
    assert out["abstain_reason"] == "non_us_no_options"


def test_options_implied_bullish_flow_notch(monkeypatch):
    """Decisive bullish flow → a +growth_y1 notch + directional p_exceed, no
    price."""
    monkeypatch.setattr(
        "app.data.market_data.fetch_options_flow_signal",
        lambda sym, region=None: {"label": "bullish_flow",
                                  "put_call_volume_ratio": 0.5})
    monkeypatch.setattr("app.integrations.polygon.get_options_snapshot",
                        lambda *a, **k: [])
    out = oi.compute_options_implied_seat("NVDA", "us")
    assert out["abstained"] is False
    assert any(n["driver"] == "growth_y1" and n["delta_sigma"] > 0
               for n in out["notches"])
    assert out["p_exceed"].get("growth_y1", 0) > 0.5
    assert not fs._has_price_field(out)


def test_options_implied_implied_move_damps_conviction(monkeypatch):
    """A large implied move pulls p_exceed toward 0.50 (less conviction)."""
    monkeypatch.setattr(
        "app.data.market_data.fetch_options_flow_signal",
        lambda sym, region=None: {"label": "bullish_flow",
                                  "put_call_volume_ratio": 0.5})
    # snapshot with a very high ATM IV → large implied move
    hi_iv = [{"details": {"strike_price": 100.0}, "implied_volatility": 1.2}]
    monkeypatch.setattr("app.integrations.polygon.get_options_snapshot",
                        lambda *a, **k: hi_iv)
    out = oi.compute_options_implied_seat("NVDA", "us", spot=100.0)
    p = out["p_exceed"]["growth_y1"]
    # damped toward 0.50 vs the undamped 0.58 base
    assert 0.50 < p < 0.58


# ===========================================================================
# LEAK-CHECK BACKSTOP — catches a planted price in a pack
# ===========================================================================

def test_leak_check_catches_planted_price(monkeypatch):
    """A pack with an exotic price phrasing the regex missed is caught by the
    Haiku backstop, which returns the offending token."""
    def fake_call_claude(system, user, schema, model):
        return {"leaked_tokens": ["premium north of 320"]}
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", fake_call_claude)
    monkeypatch.setattr(plc, "_flag_enabled", lambda: True)
    pack = {"symbol": "NVDA", "evidence": {
        "snippets": [{"text": "The stock deserves a premium north of 320 given growth.",
                      "title": "note"}]}}
    res = plc.check_pack(pack)
    assert res["leaked"] is True
    assert "premium north of 320" in res["tokens"]


def test_leak_check_redacts_flagged_token(monkeypatch):
    """guard_pack_for_seats redacts the flagged substring from a DEEP COPY;
    original untouched."""
    monkeypatch.setattr(plc, "_flag_enabled", lambda: True)
    monkeypatch.setattr(plc, "check_pack", lambda pack: {
        "ok": True, "checked": True, "leaked": True,
        "tokens": ["worth 250"], "degraded": False})
    pack = {"symbol": "X", "evidence": {
        "snippets": [{"text": "Analysts say it's worth 250 today.", "title": "t"}]}}
    g = plc.guard_pack_for_seats(pack)
    assert g["redacted"] is True
    redacted_text = g["pack"]["evidence"]["snippets"][0]["text"]
    assert "worth 250" not in redacted_text
    assert "[redacted]" in redacted_text
    # original untouched
    assert "worth 250" in pack["evidence"]["snippets"][0]["text"]


def test_leak_check_degrades_to_pass_when_haiku_unavailable(monkeypatch):
    """Haiku unavailable → degrade to PASS (not a hard fail) + degraded flag."""
    def boom(system, user, schema, model):
        raise RuntimeError("no key")
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", boom)
    monkeypatch.setattr(plc, "_flag_enabled", lambda: True)
    pack = {"symbol": "X", "evidence": {"snippets": [{"text": "growth is 20%"}]}}
    res = plc.check_pack(pack)
    assert res["leaked"] is False
    assert res["degraded"] is True


def test_leak_check_disabled_passes(monkeypatch):
    monkeypatch.setattr(plc, "_flag_enabled", lambda: False)
    res = plc.check_pack({"symbol": "X", "evidence": {}})
    assert res["leaked"] is False and res["degraded"] is True


# ===========================================================================
# RETRIEVAL DETERMINISM — same inputs → same content_hash
# ===========================================================================

def test_gen_queries_deterministic_via_memo(monkeypatch):
    """Two _gen_queries calls with the SAME inputs return IDENTICAL queries even
    though the underlying Haiku call is non-deterministic — the process memo +
    persistent cache pin it."""
    er._QUERY_MEMO.clear()
    calls = {"n": 0}

    def flaky_complete_json(use_case, system, user, schema_hint, model=None):
        # returns DIFFERENT queries each call — the non-determinism we cache away
        calls["n"] += 1
        return {"queries": [f"query variant {calls['n']}", "demand outlook"]}

    monkeypatch.setattr("app.integrations.openai_llm.complete_json", flaky_complete_json)
    _enable_retrieval(monkeypatch)

    q1 = er._gen_queries("NVDA", "Technology", ["ITEM_1A_RISK_FACTORS"],
                         as_of_key="2026-01-01", conn=None)
    q2 = er._gen_queries("NVDA", "Technology", ["ITEM_1A_RISK_FACTORS"],
                         as_of_key="2026-01-01", conn=None)
    assert q1 == q2
    assert calls["n"] == 1  # Haiku hit ONCE; the memo served the second call


def test_gen_queries_persistent_cache_cross_process(db_engine, monkeypatch):
    """The persistent evidence_query_cache reproduces queries across a cleared
    process memo (simulating a fresh process) → the pack content_hash stays
    stable across runs."""
    er._QUERY_MEMO.clear()
    calls = {"n": 0}

    def flaky_complete_json(use_case, system, user, schema_hint, model=None):
        calls["n"] += 1
        return {"queries": [f"variant {calls['n']}", "margins costs"]}

    monkeypatch.setattr("app.integrations.openai_llm.complete_json", flaky_complete_json)
    _enable_retrieval(monkeypatch)
    # the write opens its OWN connection via er.get_engine() + commits, so point
    # that at the test DB.
    monkeypatch.setattr(er, "get_engine", lambda: db_engine)

    # first call: miss → Haiku + committed cache write (on its own connection)
    with db_engine.connect() as conn1:
        q1 = er._gen_queries("KO", "Consumer", ["ITEM_7_MDA"],
                             as_of_key="2026-02-01", conn=conn1)
    er._QUERY_MEMO.clear()  # simulate a NEW process (memo gone)
    # second call on a FRESH connection: the committed cache row serves it
    with db_engine.connect() as conn2:
        q2 = er._gen_queries("KO", "Consumer", ["ITEM_7_MDA"],
                             as_of_key="2026-02-01", conn=conn2)
    assert q1 == q2
    assert calls["n"] == 1  # the persistent cache served the second call


def test_gen_queries_different_asof_different_key(monkeypatch):
    """A different as_of is a different cache key (PIT replay vs live don't
    collide)."""
    er._QUERY_MEMO.clear()
    seq = iter([{"queries": ["a b"]}, {"queries": ["c d"]}])

    def next_complete(use_case, system, user, schema_hint, model=None):
        return next(seq)

    monkeypatch.setattr("app.integrations.openai_llm.complete_json", next_complete)
    _enable_retrieval(monkeypatch)
    q_a = er._gen_queries("X", "Tech", ["ITEM_1A_RISK_FACTORS"], as_of_key="2026-01-01")
    q_b = er._gen_queries("X", "Tech", ["ITEM_1A_RISK_FACTORS"], as_of_key="2026-06-01")
    assert q_a != q_b  # different as_of → different queries (not memo-collided)


# ===========================================================================
# ORCHESTRATION + PERSISTENCE (deterministic-only path, no LLM)
# ===========================================================================

def test_run_seats_deterministic_only(patched, db_engine, monkeypatch):
    """run_seats_for_symbol with run_llm=False runs only the deterministic seats
    and every output is price-clean."""
    # keep options/consensus/scenario cheap → abstain
    monkeypatch.setattr("app.data.market_data.fetch_options_flow_signal",
                        lambda sym, region=None: None)
    res = fs.run_seats_for_symbol("ABC", "us", conn=db_engine.connect(),
                                  run_llm=False)
    assert res["ok"] is True
    ids = {s["seat_id"] for s in res["seats"]}
    assert "seat_naive" in ids
    assert "seat_consensus_implied" in ids
    for s in res["seats"]:
        assert not fs._has_price_field(s)


def test_run_seats_batch_persists(patched, db_engine, monkeypatch):
    """Batch path writes rows to forecast_seat_outputs; seats_written matches
    total_seats (the anti-silent-write-failure invariant). Flag ON."""
    monkeypatch.setattr(fs, "_flag_enabled", lambda: True)
    monkeypatch.setattr("app.data.market_data.fetch_options_flow_signal",
                        lambda sym, region=None: None)
    with db_engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS screen_results "
                       "(symbol TEXT, score_growth REAL, score_momentum REAL, "
                       " score_quality REAL, run_ts TEXT)"))
        c.execute(text("INSERT INTO screen_results VALUES "
                       "('ABC', 1.5, 0.2, 0.1, '2026-01-01')"))
    out = fs.run_seats_batch(["ABC"], "us", run_llm=False)
    assert out["ok"] is True
    assert out["total_seats"] > 0
    assert out["seats_written"] == out["total_seats"]  # no silent write failure
    # readable back
    seats = fs.fetch_seats("ABC", "us")
    assert len(seats) == out["total_seats"]
    for s in seats:
        assert not fs._has_price_field(s)


def test_run_seats_batch_flag_gated(patched, monkeypatch):
    """Flag OFF → the batch persistence path is skipped."""
    monkeypatch.setattr(fs, "_flag_enabled", lambda: False)
    out = fs.run_seats_batch(["ABC"], "us", run_llm=False)
    assert out["ok"] is True and out.get("skipped") is True


def test_llm_seat_no_claims_yields_no_notches(monkeypatch, db_engine):
    """With NO claims available, an LLM seat that returns notches has them ALL
    dropped (nothing to cite) — the claim vocabulary is the only licence."""
    def fake_call_claude(system, user, schema, model):
        return {"notches": [{"driver": "growth_y1", "delta_sigma": 2,
                             "cited_claim_ids": ["nonexistent"], "direction": "up"}],
                "p_exceed": {"growth_y1": 0.6}}
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", fake_call_claude)
    out = fs._run_llm_seat(
        seat_id="seat_sonnet_fade", provider="anthropic", model="claude-sonnet-4-6",
        persona="X", pack={"symbol": "X", "evidence": {}}, claims=[],
        claims_by_id={})
    assert out["notches"] == []
    assert out["dropped_count"] == 1
    # p_exceed is a probability view, kept even without a cited notch
    assert out["p_exceed"].get("growth_y1") == 0.6


# ===========================================================================
# ADVERSARIAL-REVIEW FIXES (Stage B1)
# ===========================================================================

def test_abstain_reason_price_is_sanitized_before_persist(patched, db_engine, monkeypatch):
    """FINDING 1: an LLM seat abstaining with a dollar figure in the reason must
    NOT persist a price — the value-level scan replaces it with a safe generic.
    """
    # the value-level scanner catches it directly
    assert fs._text_has_price("fair value is 250/share, abstaining") is True
    assert fs._sanitize_free_text("fair value is 250/share") == \
        "[reason redacted: contained a price]"
    assert fs._sanitize_free_text("no_options_chain") == "no_options_chain"

    # end-to-end: a seat abstaining with a price reason → persisted reason clean
    monkeypatch.setattr(fs, "_flag_enabled", lambda: True)
    run_ts = "2026-07-03T00:00:00Z"
    seats = [{"seat_id": "seat_x", "seat_kind": "llm", "model_id": "m",
              "notches": [], "p_exceed": {}, "fundamental_path": [],
              "falsifiers": [], "clipped_count": 0, "dropped_count": 0,
              "ok": True, "abstained": True,
              "abstain_reason": "our fair value is $250, abstaining"}]
    with db_engine.connect() as conn:
        n = fs._persist_seats(conn, "ABC", "us", run_ts, "hash", seats)
        conn.commit()
    assert n == 1
    got = fs.fetch_seats("ABC", "us", run_ts=run_ts)
    assert len(got) == 1
    reason = got[0]["abstain_reason"]
    assert "$250" not in reason and "250" not in reason
    assert reason == "[reason redacted: contained a price]"


def test_consensus_seat_combines_signals_not_overwrite(patched, db_engine, monkeypatch):
    """FINDING 2: two corroborating bullish consensus signals (high NTM growth +
    positive revision momentum) yield a HIGHER p_exceed than either alone,
    instead of the revision block overwriting the growth block."""
    from app.engines.expectations import common as xcommon

    def snap(conn, symbol, region, as_of=None):
        # NTM EPS growth ≈ +20% (>> the 8% ref + 5%) → bullish growth vote 0.58
        return {"eps_forward_periods": [
            {"eps_est_mean": 10.0}, {"eps_est_mean": 12.0}]}

    monkeypatch.setattr(xcommon, "consensus_snapshot", snap)

    # both signals fire → combined
    monkeypatch.setattr(xcommon, "revision_momentum_90d",
                        lambda c, s, r, as_of=None: 0.10)  # +10% → bullish 0.60
    with db_engine.connect() as conn:
        both = fs._seat_consensus_implied(conn, "ABC", "us")
    p_both = both["p_exceed"]["growth_y1"]

    # only growth fires (no revision momentum)
    monkeypatch.setattr(xcommon, "revision_momentum_90d",
                        lambda c, s, r, as_of=None: None)
    with db_engine.connect() as conn:
        growth_only = fs._seat_consensus_implied(conn, "ABC", "us")
    p_growth = growth_only["p_exceed"]["growth_y1"]

    # combined (0.5 + 0.08 + 0.10 = 0.68) > growth-only (0.58) — the first signal
    # is NOT discarded by the second.
    assert p_both > p_growth
    assert p_both == pytest.approx(0.68, abs=0.001)
    assert p_growth == pytest.approx(0.58, abs=0.001)
    assert both["p_exceed"]["growth_y1"] <= 0.98  # clamped


def test_options_implied_no_spot_uses_liquid_head_not_all(monkeypatch):
    """FINDING 3: with spot unknown, the ATM-IV proxy averages only the N most-
    liquid (head) contracts, not ALL contracts — deep-OTM skew at the tail must
    not inflate the average."""
    # 12 liquid near-money contracts at IV 0.30, then a long tail of deep-OTM
    # contracts at absurd IV 2.0 — averaging ALL would inflate ~0.30 → much higher.
    head = [{"details": {"strike_price": 100.0}, "implied_volatility": 0.30}
            for _ in range(oi._MAX_NO_SPOT_CONTRACTS)]
    tail = [{"details": {"strike_price": 500.0}, "implied_volatility": 2.0}
            for _ in range(40)]
    iv = oi._annualized_atm_iv(head + tail, spot=None)
    assert iv == pytest.approx(0.30, abs=1e-9)  # only the liquid head counted


def test_options_implied_spot_known_restricts_to_atm(monkeypatch):
    """With spot known, only contracts within ±15% moneyness are averaged."""
    contracts = [
        {"details": {"strike_price": 100.0}, "implied_volatility": 0.30},  # ATM
        {"details": {"strike_price": 105.0}, "implied_volatility": 0.32},  # near
        {"details": {"strike_price": 300.0}, "implied_volatility": 1.50},  # deep OTM — excluded
    ]
    iv = oi._annualized_atm_iv(contracts, spot=100.0)
    assert iv == pytest.approx((0.30 + 0.32) / 2, abs=1e-9)


def test_evidence_query_cache_persists_cross_connection(db_engine, monkeypatch):
    """FINDING 4: _cache_write_queries must COMMIT so the row is readable from a
    SEPARATE (fresh) connection — simulating cross-process reproducibility. The
    verifier found the table empty after a write; this asserts it is now durable.
    """
    # point the module's engine at our test DB (write opens its OWN connection)
    monkeypatch.setattr(er, "get_engine", lambda: db_engine)
    ihash = "hash_persist_test"
    er._cache_write_queries(None, ihash, "KO", "2026-01-01", ["margins costs", "demand"])

    # read back on a BRAND-NEW connection (the writer's connection is closed)
    with db_engine.connect() as fresh:
        row = fresh.execute(
            text("SELECT queries_json FROM evidence_query_cache WHERE input_hash = :h"),
            {"h": ihash}).fetchone()
    assert row is not None, "cache row must survive the write (committed)"
    got = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    assert got == ["margins costs", "demand"]

    # and _cache_read_queries returns it on a fresh connection too
    with db_engine.connect() as fresh2:
        cached = er._cache_read_queries(fresh2, ihash)
    assert cached == ["margins costs", "demand"]


# ---------------------------------------------------------------------------
# Real-prod-data crash fixes (period label int-coercion; leak-check %-filter)
# ---------------------------------------------------------------------------

def test_normalize_path_tolerates_period_labels():
    from app.engines.expectations import forecast_seats as fs
    # a source may hand back a period LABEL as `q` instead of an int quarter
    raw = [
        {"q": "Q1 FY2027 (May 2026)", "p10": -0.05, "p50": 0.0, "p90": 0.05},
        {"q": "Q2 2026", "p50": 0.02},
        {"q": 3, "p50": 0.03},
    ]
    out = fs._normalize_fundamental_path(raw)              # must not raise int('Q1 FY2027…')
    assert [e["q"] for e in out] == [1, 2, 3]  # labels → position index; int kept
    assert out[0]["p50"] == 0.0


def test_leak_check_percentage_not_flagged_as_price():
    from app.engines.expectations import pack_leak_check as plc
    assert plc._is_false_positive_token("5.8%") is True
    assert plc._is_false_positive_token("35% margin") is True
    assert plc._is_false_positive_token("300 bps") is True
    assert plc._is_false_positive_token("40% of revenue") is True
    # real prices are kept
    assert plc._is_false_positive_token("$250") is False
    assert plc._is_false_positive_token("price target 300") is False
    assert plc._is_false_positive_token("worth 88 per share") is False
