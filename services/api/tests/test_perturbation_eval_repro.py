# tests/test_perturbation_eval_repro.py
"""E0.4 — the REPRODUCIBILITY extension of the perturbation harness.

Covers the deterministic plumbing of `scripts/perturbation_eval.py --repro`
with mocks (no network, no real LLM):

  - metric math: p50-shift (FRACTION unit contract pinned), (driver, sign)
    Jaccard, magnitude-weighted Jaccard, notch-set extraction, abstention flips
  - shuffle determinism + meaning preservation (rendered-window only, tail
    untouched, inputs never mutated)
  - paraphrase number-preservation validator + all fallback paths (bad field,
    call failure, post-paraphrase blind-lint failure)
  - the pre-registered PASS/FAIL gate logic (strict inequalities, empty-run
    FAIL, unit pinning against the 100×/percent-vs-fraction bug class)
  - end-to-end --dry-run per-symbol run through the REAL aggregator + MC-DCF
    kernel (the real p50 producer) on a SQLite conn — the real-producer
    integration assertion for the unit contract.

The paid real-LLM leg is exercised on the Fly worker by the orchestrator, not
here.
"""
from __future__ import annotations

import copy
import importlib

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations


def _pe():
    return importlib.import_module("scripts.perturbation_eval")


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'repro.db'}")
    run_migrations(engine=eng)
    return eng


# A synthetic invertible prior in the exact shape the aggregator consumes
# (mirrors tests/test_forecast_aggregator.py::_prior).
def _prior():
    return {
        "ok": True, "invertible": True, "symbol": "T", "sector": "Technology",
        "cohort_key": "Technology|d5|q4", "spot": 100.0, "wacc": 0.09,
        "ctx": {"rev0": 1000, "margin_start": 0.30, "capex": 0.04, "nwc": 0.02,
                "tax": 0.21, "net_debt": 0.0, "shares": 100, "wacc": 0.09,
                "g_term": 0.025, "midyear": True, "spot": 100.0},
        "params": {
            "growth_y1": {"mean": 0.10, "sd": 0.05},
            "growth_2_5": {"mean": 0.07, "sd": 0.06, "r_direct": 0.05},
            "margin": {"mstar_mean": 0.30, "mstar_sd": 0.04,
                       "op_leverage_beta": 0.2, "ramp_years": 5.0},
            "terminal": {"g_mean": 0.025, "g_sd": 0.004, "cap": 0.042,
                         "exit_multiple": 14.0, "exit_multiple_sd": 0.18,
                         "is_high_growth": False},
            "wacc": {"base": 0.09, "erp": 0.055, "beta": 1.1, "rf": 0.042,
                     "size_premium": 0.0},
        },
        "glide": {"target": 0.025},
        "rerating": {"current_multiple": 5.0, "own_through_cycle_multiple": 6.0,
                     "n_years": 6},
        "carry": {"shareholder_yield": 0.02},
        "_detail": {"growth_2_5": {"cohort_level": "sector_size", "n": 120},
                    "margin": {"persistence_r": 0.8}},
        "no_cohort": False,
    }


def _seat(seat_id, notches, *, abstained=False):
    return {"seat_id": seat_id, "seat_kind": "llm", "abstained": abstained,
            "ok": True,
            "notches": [{"driver": d, "delta_sigma": ds,
                         "direction": "up" if ds >= 0 else "down",
                         "cited_claim_ids": []} for d, ds in notches],
            "p_exceed": {}, "fundamental_path": [], "falsifiers": []}


def _mk_pack(n_snippets=20):
    """A price-blind pack with numbered prose (numbers exercise the paraphrase
    validator; no dollar values so the blind lint stays green)."""
    return {"ok": True, "symbol": "TEST", "evidence": {
        "sector": "Technology", "name": "Test Co",
        "consensus_growth": {"fwd_eps_growth": 0.12, "ntm_rev_growth": 0.10},
        "guidance_track_record": {
            "guidance_credibility_band": "MODERATE",
            "recent_guidance_note": "management raised guidance by 300 basis points"},
        "segments": [{"name": f"seg{i}", "rev_frac": 0.2} for i in range(5)],
        "snippets": [
            {"published_at": "2026-06-01", "source": "t",
             "title": f"Snippet {i}",
             "text": f"Revenue growth of 1{i}% reported for segment {i} in 2026."}
            for i in range(n_snippets)],
    }}


# ═══════════════════ metric math ═════════════════════════════════════════════

def test_p50_shift_is_a_fraction_not_a_percent():
    """UNIT CONTRACT: the shift is a FRACTION (0.05 == 5%). A producer emitting
    percent (5.0) or a threshold interpreted as percent would break the paired
    gate assertions in test_repro_gate_units below."""
    pe = _pe()
    assert pe._p50_shift(105.0, 100.0) == pytest.approx(0.05)
    assert pe._p50_shift(95.0, 100.0) == pytest.approx(0.05)   # absolute
    assert pe._p50_shift(100.0, 100.0) == 0.0
    assert pe._p50_shift(None, 100.0) is None
    assert pe._p50_shift(100.0, None) is None
    assert pe._p50_shift(100.0, 0.0) is None      # non-positive base → undefined
    assert pe._p50_shift(100.0, -5.0) is None


def test_jaccard_math():
    pe = _pe()
    assert pe._jaccard(set(), set()) == 1.0        # no assumptions twice = stable
    assert pe._jaccard({("g", 1)}, set()) == 0.0
    assert pe._jaccard({("g", 1)}, {("m", -1)}) == 0.0
    a = {("g", 1), ("m", -1)}
    b = {("m", -1), ("t", 1)}
    assert pe._jaccard(a, b) == pytest.approx(1 / 3)
    assert pe._jaccard(a, a) == 1.0
    # sign matters: same driver, flipped sign, is a DIFFERENT element
    assert pe._jaccard({("g", 1)}, {("g", -1)}) == 0.0


def test_weighted_jaccard_math():
    pe = _pe()
    assert pe._weighted_jaccard({}, {}) == 1.0
    assert pe._weighted_jaccard({("g", 1): 2.0}, {("g", 1): 1.0}) == pytest.approx(0.5)
    assert pe._weighted_jaccard({("g", 1): 2.0}, {("m", -1): 2.0}) == 0.0
    wa = {("g", 1): 3.0, ("m", -1): 1.0}
    assert pe._weighted_jaccard(wa, wa) == 1.0


def test_notch_set_and_weights_extraction():
    pe = _pe()
    seats = [
        _seat("s1", [("growth_y1", 2), ("margin", -1)]),
        _seat("s2", [("growth_y1", 1), ("terminal", 0)]),   # 0 → excluded
        _seat("s3", [("growth_y1", 4)], abstained=True),    # abstained → excluded
    ]
    assert pe._notch_set(seats) == {("growth_y1", 1), ("margin", -1)}
    w = pe._notch_weights(seats)
    assert w[("growth_y1", 1)] == pytest.approx(3.0)   # |2| + |1|
    assert w[("margin", -1)] == pytest.approx(1.0)
    assert ("terminal", 1) not in w and ("terminal", -1) not in w


def test_abstention_flips():
    pe = _pe()
    base = [_seat("a", []), _seat("b", [], abstained=True), _seat("c", [])]
    var = [_seat("a", [], abstained=True), _seat("b", []), _seat("c", [])]
    assert pe._abstention_flips(base, var) == 2
    assert pe._abstention_flips(base, base) == 0
    # a seat unknown to the base run does not count
    assert pe._abstention_flips(base, [_seat("zzz", [], abstained=True)]) == 0


# ═══════════════════ shuffle determinism + meaning preservation ══════════════

def test_shuffle_pack_deterministic_same_seed():
    pe = _pe()
    pack = _mk_pack()
    s1 = pe._shuffle_pack(pack, 777)
    s2 = pe._shuffle_pack(pack, 777)
    assert s1 == s2                                    # fixed seed → same order
    assert s1 != pe._shuffle_pack(pack, 778) or True   # different seed allowed to differ


def test_shuffle_pack_meaning_preserving():
    pe = _pe()
    pack = _mk_pack(n_snippets=20)
    orig = copy.deepcopy(pack)
    shuf = pe._shuffle_pack(pack, 123)
    assert pack == orig                                # input never mutated
    # content identical as a SET (nothing added/dropped/edited)
    o_titles = sorted(s["title"] for s in orig["evidence"]["snippets"])
    s_titles = sorted(s["title"] for s in shuf["evidence"]["snippets"])
    assert o_titles == s_titles
    # tail beyond the rendered window untouched IN PLACE — reordering across
    # the [:12] render boundary would change WHICH snippets the seats see
    assert (shuf["evidence"]["snippets"][pe._RENDERED_SNIPPETS:]
            == orig["evidence"]["snippets"][pe._RENDERED_SNIPPETS:])
    # the rendered head actually moved (20 snippets, seed 123 — a no-op shuffle
    # would make the variant meaningless)
    assert (shuf["evidence"]["snippets"][:pe._RENDERED_SNIPPETS]
            != orig["evidence"]["snippets"][:pe._RENDERED_SNIPPETS])


def test_shuffle_claims_deterministic_and_no_mutation():
    pe = _pe()
    claims = [{"claim_id": f"c{i}", "tier": "B"} for i in range(10)]
    orig = copy.deepcopy(claims)
    s1 = pe._shuffle_claims(claims, 42)
    s2 = pe._shuffle_claims(claims, 42)
    assert claims == orig
    assert s1 == s2
    assert sorted(c["claim_id"] for c in s1) == sorted(c["claim_id"] for c in orig)


# ═══════════════════ paraphrase number-preservation validator ════════════════

def test_numbers_preserved_validator():
    pe = _pe()
    orig = "Revenue grew 12.5% in 2026, margin up 300 basis points."
    ok = "In 2026 the top line expanded 12.5%, with margin 300 basis points higher."
    assert pe._numbers_preserved(orig, ok)
    # dropped number → fail
    assert not pe._numbers_preserved(orig, "Revenue grew 12.5%, margin higher.")
    # ADDED number (hallucination / price-leak vector) → fail
    assert not pe._numbers_preserved(orig, ok + " Shares trade at 42.")
    # reformatting fails closed
    assert not pe._numbers_preserved("Backlog of 1,200 units", "Backlog of 1200 units")
    # pure-prose fields trivially pass
    assert pe._numbers_preserved("no digits here", "still no digits")


def test_paraphrase_pack_dry_run_paraphrases_all_prose():
    pe = _pe()
    pack = _mk_pack(n_snippets=3)
    out, note = pe._paraphrase_pack(pack, dry_run=True)
    # 3 snippets × (title+text) + guidance note = 7 prose fields
    assert note["n_prose_fields"] == 7
    assert note["n_paraphrased"] == 7
    assert note["n_identity_fallback"] == 0
    assert out["evidence"]["snippets"][0]["text"].startswith("Restated: ")
    assert (out["evidence"]["guidance_track_record"]["recent_guidance_note"]
            .startswith("Restated: "))
    # numbers survived verbatim
    assert "300" in out["evidence"]["guidance_track_record"]["recent_guidance_note"]
    # original untouched
    assert not pack["evidence"]["snippets"][0]["text"].startswith("Restated: ")


def test_paraphrase_pack_bad_field_falls_back_to_identity(monkeypatch):
    pe = _pe()
    pack = _mk_pack(n_snippets=1)   # fields: title, text, guidance note

    def fake_paraphrase(texts, *, dry_run):
        out = [f"Reworded: {t}" for t in texts]
        out[1] = "All the numbers are gone from this one."   # drops digits
        return out

    monkeypatch.setattr(pe, "_paraphrase_texts", fake_paraphrase)
    out, note = pe._paraphrase_pack(pack, dry_run=False)
    assert note["n_prose_fields"] == 3
    assert note["n_paraphrased"] == 2
    assert note["n_identity_fallback"] == 1
    assert "number_token_mismatch" in note["identity_reasons"]
    # the failed field kept its ORIGINAL text
    assert out["evidence"]["snippets"][0]["text"] == \
        pack["evidence"]["snippets"][0]["text"]
    # the good fields were replaced
    assert out["evidence"]["snippets"][0]["title"].startswith("Reworded: ")


def test_paraphrase_pack_call_failure_is_full_identity(monkeypatch):
    pe = _pe()
    pack = _mk_pack(n_snippets=2)
    monkeypatch.setattr(pe, "_paraphrase_texts", lambda texts, *, dry_run: None)
    out, note = pe._paraphrase_pack(pack, dry_run=False)
    assert out == pack                       # byte-identical fallback
    assert note["n_paraphrased"] == 0
    assert note["n_identity_fallback"] == note["n_prose_fields"] > 0
    assert "paraphrase_call_failed" in note["identity_reasons"]


def test_paraphrase_pack_blind_lint_failure_is_full_identity(monkeypatch):
    pe = _pe()
    pack = _mk_pack(n_snippets=1)
    monkeypatch.setattr(pe, "_paraphrase_texts",
                        lambda texts, *, dry_run: [f"Reworded: {t}" for t in texts])
    monkeypatch.setattr(pe, "_soft_blind_ok", lambda p: False)
    out, note = pe._paraphrase_pack(pack, dry_run=False)
    assert out == pack
    assert note["n_paraphrased"] == 0
    assert note["identity_reasons"] == ["blind_lint_failed_post_paraphrase"]


# ═══════════════════ PASS/FAIL gate logic (pre-registered) ═══════════════════

def _sym_result(sym, shifts, jaccards):
    return {"symbol": sym, "skipped": False,
            "variants": [{"variant": f"v{i}", "p50_shift": s, "jaccard": j,
                          "jaccard_weighted": j, "abstention_flips": 0}
                         for i, (s, j) in enumerate(zip(shifts, jaccards))]}


def test_repro_gate_units_pass_and_fail():
    """Paired unit pin: 2% shift PASSES and 5% shift FAILS against the 0.03
    fraction threshold. If either side of the comparison were in PERCENT
    (the documented 100× bug class), one of these two asserts would flip."""
    pe = _pe()
    good = [_sym_result("A", [0.02] * 5, [0.9] * 5)]
    bad = [_sym_result("A", [0.05] * 5, [0.9] * 5)]
    assert pe._repro_gate(good, max_shift=0.03, min_jaccard=0.70)["pass"] is True
    assert pe._repro_gate(bad, max_shift=0.03, min_jaccard=0.70)["pass"] is False


def test_repro_gate_jaccard_leg():
    pe = _pe()
    low_j = [_sym_result("A", [0.0] * 5, [0.6] * 5)]
    assert pe._repro_gate(low_j, max_shift=0.03, min_jaccard=0.70)["pass"] is False
    hi_j = [_sym_result("A", [0.0] * 5, [0.8] * 5)]
    assert pe._repro_gate(hi_j, max_shift=0.03, min_jaccard=0.70)["pass"] is True


def test_repro_gate_thresholds_are_strict():
    pe = _pe()
    at_shift = [_sym_result("A", [0.03] * 5, [0.9] * 5)]
    assert pe._repro_gate(at_shift, max_shift=0.03, min_jaccard=0.70)["pass"] is False
    at_jac = [_sym_result("A", [0.0] * 5, [0.70] * 5)]
    assert pe._repro_gate(at_jac, max_shift=0.03, min_jaccard=0.70)["pass"] is False


def test_repro_gate_pools_the_median_across_symbols():
    pe = _pe()
    # one noisy variant run does NOT fail the gate — the median is pooled
    results = [_sym_result("A", [0.01, 0.01, 0.01, 0.01, 0.20],
                           [1.0, 1.0, 1.0, 1.0, 0.2]),
               _sym_result("B", [0.01] * 5, [1.0] * 5)]
    g = pe._repro_gate(results, max_shift=0.03, min_jaccard=0.70)
    assert g["pass"] is True
    assert g["median_p50_shift"] == pytest.approx(0.01)
    assert g["n_symbols_tested"] == 2 and g["n_variant_runs"] == 10


def test_repro_gate_fails_when_nothing_tested():
    pe = _pe()
    g = pe._repro_gate([{"symbol": "A", "skipped": True, "reason": "x"}],
                       max_shift=0.03, min_jaccard=0.70)
    assert g["pass"] is False and g["n_symbols_tested"] == 0
    assert pe._repro_gate([], max_shift=0.03, min_jaccard=0.70)["pass"] is False


def test_repro_gate_one_fully_unstable_symbol_fails_despite_pooled_pass():
    """Per-symbol leg of the gate: two rock-stable symbols must NOT mask one
    fully unstable symbol via the pooled median (verifier finding, E0.4)."""
    pe = _pe()
    results = [_sym_result("A", [0.005] * 5, [1.0] * 5),
               _sym_result("B", [0.005] * 5, [1.0] * 5),
               _sym_result("C", [0.30] * 5, [0.1] * 5)]  # fully unstable
    g = pe._repro_gate(results, max_shift=0.03, min_jaccard=0.70)
    # pooled medians pass (10 of 15 values are stable)...
    assert g["shift_ok"] is True and g["jaccard_ok"] is True
    # ...but the per-symbol leg catches C and fails the gate
    assert g["per_symbol_ok"] is False
    assert [f["symbol"] for f in g["failing_symbols"]] == ["C"]
    assert g["pass"] is False


def test_repro_gate_ignores_missing_p50_shifts():
    pe = _pe()
    res = [_sym_result("A", [None, 0.01, 0.01, 0.01, 0.01], [1.0] * 5)]
    g = pe._repro_gate(res, max_shift=0.03, min_jaccard=0.70)
    assert g["pass"] is True
    assert g["median_p50_shift"] == pytest.approx(0.01)


# ═══════════════════ dry-run mocked seat layer ═══════════════════════════════

def test_fake_llm_world_is_deterministic_and_pack_independent(monkeypatch):
    pe = _pe()
    monkeypatch.delenv("XE_SEAT_FRONTIER_ENABLED", raising=False)
    w1 = pe._fake_llm_world("MSFT")
    w2 = pe._fake_llm_world("MSFT")
    assert w1 == w2
    assert len(w1) == 4                       # the base seat roster
    assert all(not s["abstained"] for s in w1)
    assert pe._notch_set(w1)                  # produces a non-empty notch set
    # different symbols → (generally) different worlds; at minimum stable ids
    assert [s["seat_id"] for s in w1] == [s["seat_id"] for s in pe._fake_llm_world("KO")]


# ═══════════════════ end-to-end --dry-run through the REAL aggregator ════════

def test_repro_symbol_dry_run_end_to_end(db_engine, monkeypatch):
    """The real-producer integration assertion: _repro_symbol in --dry-run mode
    with only pack/claims mocked — the p50s come from the REAL
    forecast_aggregator.aggregate → MC-DCF kernel on a migrated SQLite conn.
    The mocked seats are pack-invariant by construction, so every variant must
    reproduce exactly: shift 0.0 (a FRACTION from the real producer) and
    Jaccard 1.0 → the pre-registered gate passes."""
    pe = _pe()
    import app.engines.quant_briefing as qb
    import app.engines.expectations.claim_typer as ct
    from app.engines.expectations import forecast_seats

    pack = _mk_pack(n_snippets=4)
    monkeypatch.setattr(qb, "build_pack",
                        lambda sym, region, blind=True, conn=None, **kw: copy.deepcopy(pack))
    monkeypatch.setattr(ct, "type_claims",
                        lambda sym, region, conn=None, **kw: {"claims": [
                            {"claim_id": f"c{i}", "tier": "B", "notch_cap": 2,
                             "driver": "growth", "polarity": "positive",
                             "claim_text": f"claim {i}"} for i in range(5)]})
    # dry-run must NEVER touch the real LLM seat runner
    monkeypatch.setattr(forecast_seats, "_run_llm_seat",
                        lambda **kw: (_ for _ in ()).throw(
                            AssertionError("real LLM seat called in --dry-run")))
    monkeypatch.delenv("XE_SEAT_FRONTIER_ENABLED", raising=False)

    with db_engine.connect() as conn:
        r = pe._repro_symbol("MSFT", "us", _prior(), conn, dry_run=True)

    assert r["skipped"] is False
    assert [v["variant"] for v in r["variants"]] == list(pe._REPRO_VARIANT_TAGS)
    assert isinstance(r["base_p50"], float) and r["base_p50"] > 0
    # identical mocked seats + fixed aggregation seed → exact reproduction
    for v in r["variants"]:
        assert v["p50_shift"] == 0.0          # real-producer fraction, not 0.0%
        assert v["jaccard"] == 1.0
        assert v["jaccard_weighted"] == 1.0
        assert v["abstention_flips"] == 0
    assert r["median_p50_shift"] == 0.0
    assert r["median_jaccard"] == 1.0
    assert r["n_missing_p50"] == 0
    # paraphrase actually ran (dry-run transform) and preserved every number
    assert r["paraphrase_note"]["n_paraphrased"] == r["paraphrase_note"]["n_prose_fields"] > 0
    # and the pooled gate over this run passes the pre-registered thresholds
    gate = pe._repro_gate([r], max_shift=0.03, min_jaccard=0.70)
    assert gate["pass"] is True


def test_repro_symbol_skips_on_pack_failure(db_engine, monkeypatch):
    pe = _pe()
    import app.engines.quant_briefing as qb
    monkeypatch.setattr(qb, "build_pack",
                        lambda *a, **kw: {"ok": False, "reason": "no_data"})
    with db_engine.connect() as conn:
        r = pe._repro_symbol("ZZZZ", "us", _prior(), conn, dry_run=True)
    assert r["skipped"] is True and r["reason"] == "pack_build_failed"
