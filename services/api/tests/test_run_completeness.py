"""An incomplete Lead Analyst run must not shadow a complete one.

The defect, measured 2026-08-30: MSFT's 08-28 run persisted `view=NEUTRAL
conviction=40` at 21,878 bytes with no `variant_perception` (REQUIRED at
finalize), no adversarial/bull challenge and no stress summary. Every read path
takes the newest row, so it superseded the 08-27 run (73,665 bytes, all four
present) and the product served the smaller one. The visible symptom was an
empty valuation-methods section; the actual loss was most of the analysis.

The tests that matter are the two REFUSALS to over-reach: a complete run with
thin inputs must still publish (AVGO excluded its DCF as unreliable, TSM has
only ever produced one method — both are complete), and a symbol with no
complete predecessor must still get its first row.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.analyst_modules import run_completeness as rc


COMPLETE = {**{f: "present" for f in rc.MANDATORY_FIELDS}, "stress_summary": {"bear": 1}}
TRUNCATED = {"view": "NEUTRAL", "conviction": 40, "bear_cases": ["x"]}


@pytest.fixture
def db(tmp_path):
    """SQLite stand-in. `may_supersede` uses the Postgres `?&` operator, so the
    query itself cannot run here — these tests exercise the decision logic and
    the fail-open path, and the operator is covered by the prod measurement."""
    eng = create_engine(f"sqlite:///{tmp_path/'rc.db'}")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE analyst_research (id INTEGER PRIMARY KEY, "
                       "symbol TEXT, region TEXT, model_version TEXT, run_ts TEXT, "
                       "checklist_json TEXT)"))
    return eng


def test_assess_flags_exactly_the_mandatory_gates():
    assert rc.assess(COMPLETE) == {"complete": True, "missing": [], "degraded": False}
    out = rc.assess(TRUNCATED)
    assert out["complete"] is False
    assert set(rc.MANDATORY_FIELDS).issubset(set(out["missing"]))
    assert "step3(stress_or_comps)" in out["missing"]


def test_the_loop_s_OWN_fallback_stamp_marks_a_run_incomplete():
    """`_fallback_verdict_from_tools` stamps methodology_used=['timeout_fallback']
    when the loop runs out of iterations. That is the run admitting it did not
    finish, and it is the signal `analyst.py` and `routes/engines.py` already
    use. It must count even when the mandatory fields somehow survive."""
    stamped = {**COMPLETE, "methodology_used": ["timeout_fallback"]}
    out = rc.assess(stamped)
    assert out["complete"] is False
    assert out["degraded"] is True
    assert out["missing"] == [], "the fields were present; the STAMP is what failed it"

    assert rc.assess({**COMPLETE, "methodology_used": ["error_fallback"]})["complete"] is False


def test_the_degraded_flag_counts_when_it_survives():
    """`_analysis_degraded` is set on the fallback verdict but never reaches the
    persisted checklist — measured 0 of 95 rows. Read anyway: if the drop is
    ever fixed, this is the cleanest signal there is."""
    assert rc.assess({**COMPLETE, "_analysis_degraded": True})["complete"] is False


def test_a_normal_methodology_does_not_trip_the_stamp():
    ok = {**COMPLETE, "methodology_used": ["scenario_dcf", "forward_pe_on_consensus_eps"]}
    assert rc.assess(ok)["complete"] is True


def test_a_thin_but_complete_run_is_complete():
    """AVGO excluded its DCF as unreliable and carries two methods, not three;
    TSM has only ever produced one. Both did the work. Completeness is about the
    mandatory SEQUENCE, never about how rich the inputs turned out."""
    thin = {**COMPLETE, "per_scenario_method_prices": {"base": {"forward_pe": 358.46}}}
    assert rc.assess(thin)["complete"] is True


def test_empty_values_do_not_count_as_present():
    for empty in (None, "", [], {}):
        probe = {**COMPLETE, "variant_perception": empty}
        assert rc.assess(probe)["complete"] is False, f"{empty!r} counted as present"


def test_complete_run_always_allowed(db):
    with db.connect() as c:
        out = rc.may_supersede(c, "MSFT", "us", "lead_analyst:v1", COMPLETE)
    assert out["allowed"] is True


def test_incomplete_run_allowed_when_nothing_to_shadow(db, monkeypatch):
    """A symbol with no complete predecessor must still get a row — otherwise a
    first analysis that came back thin leaves the symbol with nothing at all."""
    monkeypatch.setattr(rc, "SUPERSEDE_GUARD_ENABLED", True)
    with db.connect() as c:
        out = rc.may_supersede(c, "NEWCO", "us", "lead_analyst:v1", TRUNCATED)
    # SQLite cannot run `?&`, so the query raises and the guard FAILS OPEN.
    assert out["allowed"] is True


class _FoundConn:
    """A conn that reports a complete predecessor, so the REFUSAL branch runs.

    SQLite cannot execute the `?&` operator the real query uses, so every
    db-backed test here fails open and never reaches the refusal. Without this
    stand-in, mutating `allowed: False` to `True` left the whole suite green —
    the one behaviour the module exists for was untested."""

    def execute(self, *a, **k):
        class _R:
            def fetchone(self_inner):
                return (19487, "2026-08-27 20:37:38")
        return _R()


def test_incomplete_run_is_REFUSED_when_a_complete_one_exists(monkeypatch):
    monkeypatch.setattr(rc, "SUPERSEDE_GUARD_ENABLED", True)
    out = rc.may_supersede(_FoundConn(), "MSFT", "us", "lead_analyst:v1", TRUNCATED)
    assert out["allowed"] is False, "an incomplete run was allowed to shadow a complete one"
    assert out["shadowed_id"] == 19487
    assert set(rc.MANDATORY_FIELDS).issubset(set(out["missing"]))


def test_a_COMPLETE_run_is_allowed_even_with_a_predecessor(monkeypatch):
    """The guard must block degraded runs, not fresh analysis."""
    monkeypatch.setattr(rc, "SUPERSEDE_GUARD_ENABLED", True)
    out = rc.may_supersede(_FoundConn(), "MSFT", "us", "lead_analyst:v1", COMPLETE)
    assert out["allowed"] is True


def test_guard_fails_open_rather_than_dropping_a_run(db):
    """A guard that errors must not fail a persist already paid for."""
    class _Boom:
        def execute(self, *a, **k):
            raise RuntimeError("connection lost")
    out = rc.may_supersede(_Boom(), "MSFT", "us", "lead_analyst:v1", TRUNCATED)
    assert out["allowed"] is True


def test_disabling_the_flag_restores_the_old_behaviour(db, monkeypatch):
    monkeypatch.setattr(rc, "SUPERSEDE_GUARD_ENABLED", False)
    with db.connect() as c:
        out = rc.may_supersede(c, "MSFT", "us", "lead_analyst:v1", TRUNCATED)
    assert out["allowed"] is True
    assert out["complete"] is False


def test_lead_analyst_consults_the_guard_before_writing():
    """The guard is worthless if the persist path does not call it. Asserted on
    the source because the write itself needs a live LA run to exercise."""
    import inspect
    from app.engines import lead_analyst

    src = inspect.getsource(lead_analyst)

    # The IMPORT must bind the real name. A previous version of this assertion
    # only searched for the string "may_supersede", which still appears at the
    # call site even when the import is broken — so swapping the import for
    # something else left it green.
    assert "import may_supersede" in src, "the guard is no longer imported"

    # And its result must gate the write, before the write.
    idx_guard = src.index("import may_supersede")
    idx_gate = src.index('if not _sup.get("allowed")')
    idx_write = src.index("write_research(\n            run_ts=run_ts")
    assert idx_guard < idx_gate < idx_write, (
        "the guard does not gate the write that precedes it"
    )


def test_step3_is_satisfied_by_EITHER_branch():
    """Step 3 is "run_scenario_stress OR deep_comps". Pinning it to
    `stress_summary` would mark a legitimate comps run incomplete — and because
    the guard DISCARDS, that silently drops good analysis, which is this guard's
    own failure mode wearing the other sign.

    No sampled run has taken the comps branch (0 of 4), so this encodes the
    contract rather than a measurement."""
    base = {f: "present" for f in rc.MANDATORY_FIELDS}
    assert rc.assess({**base, "stress_summary": {"x": 1}})["complete"] is True
    assert rc.assess({**base, "valuation_band": "premium"})["complete"] is True
    assert rc.assess({**base, "peer_premium_pct": 12.4})["complete"] is True

    neither = rc.assess(base)
    assert neither["complete"] is False
    assert "step3(stress_or_comps)" in neither["missing"]


# --- verified methodology --------------------------------------------------

def test_verified_methodology_reports_only_what_was_PRICED():
    """TSM's real shape: five methods declared, one priced. `methodology_used`
    is authored by the model in finalize_report and records nothing, yet
    memo_export puts it in the exported memo — so the overstatement reaches the
    person who acts on it."""
    tsm = {
        "per_scenario_method_prices": {"base": {"segment_sotp": 447.53}},
        "methodology_used": ["segment_sum_of_parts_dcf", "ev_ebitda_peer_multiple",
                             "scenario_weighted_expected_value", "peg_cross_check",
                             "industry_demand_supply_decomposition"],
    }
    assert rc.verified_methodology(tsm) == ["Sum of the parts"]


def test_verified_methodology_counts_work_that_prices_nothing():
    """Stress, tornado and reverse-DCF produce no price but are real work."""
    out = rc.verified_methodology({
        "per_scenario_method_prices": {"base": {"dcf": 1, "forward_pe": 2}},
        "stress_summary": {"bear": 1}, "reverse_dcf": {"implied": 0.2},
    })
    assert "DCF" in out and "Forward P/E" in out
    assert "Scenario stress" in out and "Reverse DCF" in out


def test_verified_methodology_is_EMPTY_rather_than_falling_back():
    """A degraded run verifies nothing. Empty is the honest answer — the caller
    must not substitute the declaration."""
    assert rc.verified_methodology({"methodology_used": ["timeout_fallback"]}) == []
    assert rc.verified_methodology({}) == []
    assert rc.verified_methodology(None) == []


def test_null_prices_do_not_count_as_a_method():
    out = rc.verified_methodology({"per_scenario_method_prices": {"base": {"dcf": None}}})
    assert out == []


def test_memo_export_uses_the_verified_list_not_the_declaration():
    import inspect
    from app.engines import memo_export
    src = inspect.getsource(memo_export)
    assert "_verified_methodology(reasoning)" in src, (
        "memo_export no longer derives methodology from what actually ran"
    )
