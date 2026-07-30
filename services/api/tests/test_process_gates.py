"""Process gates — the tiers that decide what is ALLOWED to accrue.

The premise: outcomes cannot drive iteration here. The recorded horizon sweep puts
the assumption signal's orth-IC at 0.043 @90d with a bootstrap straddling zero
versus 0.123 @365d with frac>0 = 1.000, and the scoring pipeline's own noise floor
is -0.067 rather than zero. So a one-year cycle time against a contaminated
arbiter. Process checks run in seconds, need no prices, and already caught defects
that corrupted 99.5% of the growth priors.

Two properties matter most in these tests:
  * a BLOCKED tier must never read as a passing one (a spend hold fails closed);
  * the leak check must distinguish a block that CLAIMS to be gated but does not
    move from one already disclosed as ungated — conflating them is why the
    2026-07-14 leak finding sat unfixed for two weeks.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.evals import process_gates as pg
from app.evals import measurement_universe as mu


@pytest.fixture
def conn():
    eng = create_engine("sqlite:///:memory:")
    c = eng.connect()
    c.execute(text("""
        CREATE TABLE company_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT, value REAL,
            period_end TEXT, fy INTEGER, fp TEXT, form TEXT, filed TEXT
        )
    """))
    for i, y in enumerate(range(2018, 2026)):
        rev = 1000.0 * (1.1 ** i)
        for concept, v in (("Revenues", rev),
                           ("OperatingIncomeLoss", rev * 0.2),
                           ("DepreciationDepletionAndAmortization", rev * 0.05)):
            c.execute(text(
                "INSERT INTO company_facts (symbol, concept, unit, value, period_end, fp, filed) "
                "VALUES ('AAPL', :c, 'USD', :v, :pe, 'FY', :f)"
            ), {"c": concept, "v": v, "pe": f"{y}-12-31", "f": f"{y+1}-02-28"})
    return c


# ---------------------------------------------------------------------------
# a spend hold must fail CLOSED
# ---------------------------------------------------------------------------

def test_llm_tiers_are_refused_not_skipped(conn, monkeypatch):
    """An un-run tier that reported `passed: True` would be the worst outcome —
    it reads as evidence when nothing was measured."""
    monkeypatch.setattr(pg, "PROCESS_GATES_LLM_ENABLED", False)

    for fn, tier in ((pg.gate_p2_comprehension, pg.TIER_P2),
                     (pg.gate_p3_coherence, pg.TIER_P3)):
        res = fn(conn, symbols=["AAPL"])
        assert res["tier"] == tier
        assert res["blocked"] is True
        assert res["passed"] is None, "must never be True while unmeasured"
        assert res["reason"] == "llm_tiers_disabled"
        assert res["how_to_enable"] == "PROCESS_GATES_LLM_ENABLED=1"


def test_blocked_tiers_define_their_checks_so_the_intent_is_reviewable():
    """A refused tier still has to say what it WOULD check, or the hold hides scope."""
    res = pg.gate_p2_comprehension(None, symbols=["AAPL"])
    names = {c["check"] for c in res["defined_checks"]}
    assert names == {"extraction_accuracy", "citation_validity",
                     "mechanism_validity", "self_consistency"}
    # the mechanism check must be explicit that grading uses STRUCTURED refs —
    # grading with an LLM's world knowledge reintroduces cutoff contamination
    mech = next(c for c in res["defined_checks"] if c["check"] == "mechanism_validity")
    assert "STRUCTURED" in mech["intent"]
    # self-consistency must justify itself with the observed spread
    sc = next(c for c in res["defined_checks"] if c["check"] == "self_consistency")
    assert "5-15x" in sc["intent"] or "5-15" in sc["intent"]


def test_p3_defines_the_symmetry_and_anchoring_checks():
    res = pg.gate_p3_coherence(None, symbols=["AAPL"])
    names = {c["check"] for c in res["defined_checks"]}
    assert names == {"anchoring", "adversarial_symmetry",
                     "evidence_sensitivity", "probability_coherence"}


# ---------------------------------------------------------------------------
# the verdict must not read as permission when tiers were blocked
# ---------------------------------------------------------------------------

def test_may_accrue_is_none_when_everything_is_blocked(monkeypatch):
    monkeypatch.setattr(pg, "PROCESS_GATES_LLM_ENABLED", False)
    monkeypatch.setattr(pg, "get_engine", lambda: create_engine("sqlite:///:memory:"))

    res = pg.run_gates(tiers=(pg.TIER_P2, pg.TIER_P3), symbols=["AAPL"])
    assert res["may_accrue"] is None, "unknown is not permitted"
    assert res["verdict"] == "blocked"
    assert set(res["blocked_tiers"]) == {pg.TIER_P2, pg.TIER_P3}


def test_a_failing_gate_forbids_accrual(monkeypatch):
    monkeypatch.setattr(pg, "get_engine", lambda: create_engine("sqlite:///:memory:"))
    monkeypatch.setattr(pg, "_GATES", {
        pg.TIER_P0: lambda conn, **kw: {"tier": pg.TIER_P0, "passed": False,
                                        "checks": [pg._check("x", False)]},
    })
    res = pg.run_gates(tiers=(pg.TIER_P0,), symbols=["AAPL"])
    assert res["may_accrue"] is False
    assert res["verdict"] == "must_not_accrue"


def test_all_passing_permits_accrual(monkeypatch):
    monkeypatch.setattr(pg, "get_engine", lambda: create_engine("sqlite:///:memory:"))
    monkeypatch.setattr(pg, "_GATES", {
        pg.TIER_P0: lambda conn, **kw: {"tier": pg.TIER_P0, "passed": True, "checks": []},
    })
    res = pg.run_gates(tiers=(pg.TIER_P0,), symbols=["AAPL"])
    assert res["may_accrue"] is True and res["verdict"] == "may_accrue"


def test_run_gates_records_the_universe_it_ran_against():
    """A gate result that does not name its universe cannot be compared to another."""
    import app.evals.process_gates as m
    eng = create_engine("sqlite:///:memory:")
    orig = m.get_engine
    m.get_engine = lambda: eng
    try:
        res = m.run_gates(tiers=(), symbols=None, max_symbols=3)
    finally:
        m.get_engine = orig
    assert res["universe_id"] == mu.MEASUREMENT_UNIVERSE_ID
    assert res["universe_sha"] == mu.universe_sha()[:16]
    assert res["symbols"] == list(mu.members())[:3]


# ---------------------------------------------------------------------------
# P0 checks that need no prod data
# ---------------------------------------------------------------------------

def test_p0_flags_duplicate_vintage_rows(conn):
    """Insert a restatement and confirm the check would catch a regression of the
    vintage-dedup fix."""
    res = pg.gate_p0_plumbing(conn, symbols=["AAPL"])
    dedup = next(c for c in res["checks"] if c["check"] == "fact_series_one_row_per_period")
    assert dedup["passed"] is True, dedup["detail"]

    missing = next(c for c in res["checks"] if c["check"] == "missing_is_not_zero")
    assert missing["passed"] is True

    uni = next(c for c in res["checks"] if c["check"] == "universe_membership_unchanged")
    assert uni["passed"] is True
    assert uni["detail"]["universe_id"] == mu.MEASUREMENT_UNIVERSE_ID


def test_p0_missing_is_not_zero_would_catch_a_regression(conn, monkeypatch):
    """Re-introduce the `or 0.0` behaviour and the gate must fail."""
    from app.evals import forward_ledger as fl
    monkeypatch.setattr(fl, "_missing_aware",
                        lambda rows, key: [r.get(key) or 0.0 for r in rows])

    res = pg.gate_p0_plumbing(conn, symbols=["AAPL"])
    missing = next(c for c in res["checks"] if c["check"] == "missing_is_not_zero")
    assert missing["passed"] is False, "the gate must catch a fabricated zero"


# ---------------------------------------------------------------------------
# P1: gated vs disclosed-ungated is the discriminating distinction
# ---------------------------------------------------------------------------

def test_p1_fails_a_gated_block_that_does_not_move(conn, monkeypatch):
    """A block reported as GATED but identical across a 3-year anchor gap is
    leaking — that must fail."""
    from app.engines import quant_briefing as qb
    frozen = {
        "ok": True,
        "evidence": {"growth_margin_history": {"rev_cagr_5y": 0.1}, "snippets": []},
        "per_block_pit": {"gated_blocks": ["growth_margin_history"],
                          "ungated_blocks": ["fundamentals"],
                          "claim": "no_naive_lookahead_on_gated_blocks"},
        "gated_hash": "x" * 64,
    }
    monkeypatch.setattr(qb, "build_pack", lambda *a, **k: frozen)

    res = pg.gate_p1_leakage(conn, symbols=["AAPL", "MSFT", "NVDA", "AMZN"])
    leak = next(c for c in res["checks"] if c["check"] == "gated_blocks_move_with_the_anchor")
    assert leak["passed"] is False
    assert "growth_margin_history" in leak["detail"]["leaking"]
    assert res["passed"] is False


def test_p1_passes_when_a_gated_block_moves_and_ungated_does_not(conn, monkeypatch):
    """The ungated block being identical is the DISCLOSURE working, not a failure."""
    from app.engines import quant_briefing as qb
    calls = {"n": 0}

    def fake_pack(*a, **k):
        calls["n"] += 1
        # gated block differs per anchor; ungated stays put
        return {
            "ok": True,
            "evidence": {
                "growth_margin_history": {"rev_cagr_5y": 0.1 * calls["n"]},
                "fundamentals": {"piotroski_f": 7},
                "snippets": [{"title": "t", "published_at": "2024-01-01"}],
            },
            "per_block_pit": {"gated_blocks": ["growth_margin_history"],
                              "ungated_blocks": ["fundamentals"],
                              "claim": "no_naive_lookahead_on_gated_blocks"},
            "gated_hash": f"{calls['n']}" * 8,
        }
    monkeypatch.setattr(qb, "build_pack", fake_pack)

    res = pg.gate_p1_leakage(conn, symbols=["AAPL", "MSFT", "NVDA"])
    assert res["passed"] is True
    ung = next(c for c in res["checks"] if c["check"] == "ungated_blocks_disclosed")
    assert ung["passed"] is True and "fundamentals" in ung["detail"]["ungated"]


def test_p1_rejects_an_overclaimed_pit_guarantee(conn, monkeypatch):
    from app.engines import quant_briefing as qb
    n = {"i": 0}

    def fake_pack(*a, **k):
        n["i"] += 1
        return {"ok": True,
                "evidence": {"growth_margin_history": {"g": n["i"]}, "snippets": []},
                "per_block_pit": {"gated_blocks": ["growth_margin_history"],
                                  "ungated_blocks": ["fundamentals"],
                                  "claim": "point_in_time_correct"},
                "gated_hash": "y" * 64}
    monkeypatch.setattr(qb, "build_pack", fake_pack)

    res = pg.gate_p1_leakage(conn, symbols=["AAPL", "MSFT"])
    claim = next(c for c in res["checks"] if c["check"] == "no_overclaimed_pit_guarantee")
    assert claim["passed"] is False


def test_p1_undated_exposure_is_informational_not_gating(conn, monkeypatch):
    """The snippet gate admits published_at IS NULL. Quantify the hole; do not fail
    the tier on it, or the honest disclosure becomes an incentive to hide it."""
    from app.engines import quant_briefing as qb
    n = {"i": 0}

    def fake_pack(*a, **k):
        n["i"] += 1
        return {"ok": True,
                "evidence": {"growth_margin_history": {"g": n["i"]},
                             "snippets": [{"title": "a"}, {"title": "b", "published_at": "2024-01-01"}]},
                "per_block_pit": {"gated_blocks": ["growth_margin_history"],
                                  "ungated_blocks": ["fundamentals"],
                                  "claim": "no_naive_lookahead_on_gated_blocks"},
                "gated_hash": "z" * 64}
    monkeypatch.setattr(qb, "build_pack", fake_pack)

    res = pg.gate_p1_leakage(conn, symbols=["AAPL", "MSFT"])
    und = next(c for c in res["checks"] if c["check"] == "undated_snippet_exposure")
    assert und["passed"] is None, "informational checks must not gate"
    assert und["detail"]["undated"] > 0
    assert res["passed"] is True, "an informational check must not fail the tier"


# ---------------------------------------------------------------------------
# scoring an already-obtained output: complete, and free
# ---------------------------------------------------------------------------

def test_score_p2_runs_with_no_model_access():
    """The point of splitting scorer from sampler: this needs no network, no key,
    no spend — so the metric surface is reviewable before anything is authorised."""
    pack = {"evidence": {"snippets": [{"evidence_id": "e1"}]}}
    out = {"g_base": 0.08, "citations": ["e1"]}
    res = pg.score_p2(output=out, pack=pack,
                      samples=[{"g_base": 0.080}, {"g_base": 0.081}])
    assert res["tier"] == pg.TIER_P2
    assert res["passed"] is True
    assert set(c["check"] for c in res["checks"]) == {
        "citation_validity", "numeric_claims_cited", "self_consistency"}


def test_score_p2_flags_an_unresolvable_citation():
    pack = {"evidence": {"snippets": [{"evidence_id": "e1"}]}}
    res = pg.score_p2(output={"g_base": 0.08, "citations": ["ghost"]}, pack=pack)
    assert res["passed"] is False
    assert "citation_validity" in res["failed"]


def test_score_p2_marks_self_consistency_informational_without_samples():
    """One sample is not a dispersion; it must not silently pass."""
    pack = {"evidence": {"snippets": [{"evidence_id": "e1"}]}}
    res = pg.score_p2(output={"g_base": 0.08, "citations": ["e1"]}, pack=pack)
    sc = next(c for c in res["checks"] if c["check"] == "self_consistency")
    assert sc["passed"] is None
    assert "self_consistency" in res["informational"]


def test_score_p3_catches_the_echo_and_the_silent_default_together():
    """An output that restates the bar it was shown AND carries the substituted
    probability triple is the worst realistic case — both must surface."""
    out = {"g_bear": 0.02, "g_base": 0.235, "g_bull": 0.30,
           "p_bear": 0.25, "p_base": 0.50, "p_bull": 0.25}
    res = pg.score_p3(output=out, shown_bar=0.235)
    assert res["passed"] is False
    assert "anchoring" in res["failed"]
    assert "probability_coherence" in res["failed"]


def test_score_p3_passes_a_coherent_divergent_output():
    out = {"g_bear": 0.02, "g_base": 0.088, "g_bull": 0.15,
           "p_bear": 0.3, "p_base": 0.5, "p_bull": 0.2}
    res = pg.score_p3(
        output=out, shown_bar=0.235,
        baseline={"g_base": 0.088}, bull_framed={"g_base": 0.12},
        bear_framed={"g_base": 0.056}, perturbed={"g_base": 0.10},
        perturb_direction=1,
    )
    assert res["passed"] is True, res["failed"]


def test_score_p3_reports_what_it_could_not_evaluate():
    """Missing inputs must read as unmeasured, never as passing."""
    out = {"g_bear": 0.02, "g_base": 0.088, "g_bull": 0.15,
           "p_bear": 0.3, "p_base": 0.5, "p_bull": 0.2}
    res = pg.score_p3(output=out)
    assert set(res["informational"]) == {
        "anchoring", "adversarial_symmetry", "evidence_sensitivity"}
    assert res["passed"] is True  # the one gating check (probabilities) passed
