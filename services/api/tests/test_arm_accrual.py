"""The arm -> forward-ledger writer.

The experiment was fully pre-registered since 2026-07-30 and accruing NOTHING:
`arm_id` appeared in no ledger module. These tests pin the properties that make a
cell worth having once it does accrue — forward-only, comparable across arms, and
scoring a number nobody chose after seeing the outcome.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.evals import arm_accrual as aa
from app.evals import arm_registry as ar
from app.evals import forward_ledger as fl


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    with eng.connect() as c:
        fl._ensure_table(c)
    monkeypatch.setattr("app.evals.arm_accrual.get_engine", lambda: eng)
    monkeypatch.setattr("app.evals.forward_ledger.get_engine", lambda: eng)
    return eng


KERNEL = {"spot": 100.0, "implied_5y_cagr": 0.08, "terminal_margin": 0.2,
          "wacc": 0.09, "ctx": {}, "margin_start": 0.18, "market_drivers": {}}

# Realistic return shape of assumption_formation.assumption_signals. Spied rather
# than exercised for real: building a valid PIT inversion context by hand would mean
# these tests asserted against a kernel I fabricated, and the DCF conversion has its
# own tests. What is being pinned here is that derive_signal ROUTES through that
# conversion and takes ev_div from it — not that the conversion is correct.
_SIGNALS = {"ev_div": 0.1875, "base_div": 0.21, "cagr_gap": 0.07,
            "convexity": -0.04, "bull_div": 0.44, "bear_div": -0.09}


@pytest.fixture
def spy_signals(monkeypatch):
    seen = {}

    def fake(j, kernel):
        seen["output"], seen["kernel"] = j, kernel
        return dict(_SIGNALS)

    monkeypatch.setattr("app.evals.assumption_formation.assumption_signals", fake)
    return seen


# ---------------------------------------------------------------------------
# the spend path's safe state
# ---------------------------------------------------------------------------

def test_dry_run_is_the_DEFAULT_and_prices_the_run():
    """A spend path whose safe state is 'go' is one typo from an unintended run."""
    r = aa.accrue_anchor()
    assert r["dry_run"] is True
    assert r["estimate"]["total_usd"] > 0
    assert r["arms"] == ar.llm_arms()


def test_retired_arms_are_not_accrued():
    """Both generations would otherwise sample, doubling spend and turning the
    pre-registered comparison into an unregistered model bake-off."""
    r = aa.accrue_anchor()
    for dead in ar.retired_arms():
        assert dead not in r["arms"]


def test_a_stale_anchor_is_REFUSED_not_warned_about(db, monkeypatch):
    """An anchor sealed after the fact is a backtest wearing a forward label, and
    the label is the only thing that makes the record worth anything."""
    monkeypatch.setattr(ar, "ARMS_LLM_SPEND_AUTHORIZED", True)
    r = aa.accrue_anchor(anchor="2020-01-01", symbols=["AAPL"], dry_run=False)
    assert r["ok"] is False
    assert r["error"] == "anchor_not_forward"
    assert r["written"] if "written" in r else True


def test_an_unauthorised_run_raises_before_any_work(db, monkeypatch):
    monkeypatch.setattr(ar, "ARMS_LLM_SPEND_AUTHORIZED", False)
    with pytest.raises(ar.SpendNotAuthorized):
        aa.accrue_anchor(symbols=["AAPL"], dry_run=False)


# ---------------------------------------------------------------------------
# the declared signal
# ---------------------------------------------------------------------------

def test_the_signal_derivation_comes_from_the_SEALED_registration():
    """With outcomes in hand, 'ordinal_score' vs 'ordinal_score + w*ev_asymmetry'
    is two chances at a result. The choice must predate the data, so it lives in
    PRE_REGISTRATION and therefore inside registration_sha."""
    spec = ar.PRE_REGISTRATION["signal_derivation"]
    assert spec[ar.FAMILY_HOLISTIC]["source"] == "ordinal_score"
    assert spec[ar.FAMILY_HOLISTIC]["transform"] == "identity", "no free weight"
    assert spec[ar.FAMILY_STRUCTURED]["source"] == "ev_div"
    before = ar.registration_sha()
    spec[ar.FAMILY_HOLISTIC]["source"] = "tampered"
    try:
        assert ar.registration_sha() != before, "derivation is outside the seal"
    finally:
        spec[ar.FAMILY_HOLISTIC]["source"] = "ordinal_score"


def test_a_failed_derivation_returns_None_NOT_zero():
    """Zero is a legitimate signal — the arm judging a name fairly priced. Folding
    a failure into it makes a broken conversion indistinguishable from a neutral
    view, which is the missing-vs-zero confusion this ledger already regressed on."""
    assert aa.derive_signal("holistic:v2", {}, KERNEL) is None
    assert aa.derive_signal("structured:v2", {"g_base": None}, KERNEL) is None
    assert aa.derive_signal("structured:v2", {"g_base": 0.1}, None) is None
    assert aa.derive_signal("no_such:v1", {"ordinal_score": 1}, KERNEL) is None
    # and a real zero survives
    got = aa.derive_signal("holistic:v2", {"ordinal_score": 0}, KERNEL)
    assert got is not None and got["value"] == 0.0


def test_an_out_of_range_ordinal_is_rejected_rather_than_clipped():
    """The prompt specifies -2..2. A reply outside it is a spec violation, not a
    strong opinion; clipping would hide that the arm stopped answering the question."""
    assert aa.derive_signal("holistic:v2", {"ordinal_score": 7}, KERNEL) is None
    assert aa.derive_signal("holistic:v2", {"ordinal_score": -3}, KERNEL) is None
    assert aa.derive_signal("holistic:v2", {"ordinal_score": "x"}, KERNEL) is None
    assert aa.derive_signal("holistic:v2", {"ordinal_score": 2}, KERNEL)["value"] == 2.0


def test_the_structured_signal_goes_through_the_DCF_conversion(spy_signals):
    """The raw cagr_gap does NOT carry the measured alpha; the repriced ev_div does
    (orth-IC 0.106 vs QV). Taking cagr_gap — which is right there in the same dict
    and needs no kernel — would quietly drop the load-bearing step and still look
    like a working signal."""
    out = {"g_base": 0.15, "g_bull": 0.20, "g_bear": 0.05,
           "terminal_margin": 0.22, "p_base": 0.5, "p_bull": 0.25, "p_bear": 0.25}
    sig = aa.derive_signal("structured:v2", out, KERNEL)
    assert sig is not None
    assert sig["column"] == "assumption_value_gap"
    # the conversion was actually invoked, with the PIT kernel
    assert spy_signals["kernel"] is KERNEL
    assert spy_signals["output"]["g_base"] == 0.15
    # and the DECLARED component was taken, not a cheaper neighbour
    assert sig["value"] == pytest.approx(_SIGNALS["ev_div"])
    assert sig["value"] != pytest.approx(_SIGNALS["cagr_gap"])
    assert sig["components"] == _SIGNALS


def test_the_two_families_write_to_DIFFERENT_columns(spy_signals):
    """Different judgements on different scales. One column would blend an int
    ordinal with a repriced value gap into a meaningless series."""
    h = aa.derive_signal("holistic:v2", {"ordinal_score": 1}, KERNEL)
    s = aa.derive_signal("structured:v2", {"g_base": 0.1, "p_base": 1.0}, KERNEL)
    assert h["column"] != s["column"]


# ---------------------------------------------------------------------------
# comparability
# ---------------------------------------------------------------------------

def test_the_blind_arm_is_never_handed_the_bar(db):
    """Withholding the anchor IS the architecture under test. Its prompt has no
    {bar} slot, so a future edit that added one must not silently re-anchor the one
    arm designed not to be."""
    with db.connect() as c:
        assert aa._bar_text(c, "AAPL", "us", "blind_reconcile:v2", True) == "(withheld)"


def test_anchored_arms_share_pack_bytes_but_the_blind_arm_does_not(monkeypatch):
    """Arms judged on different bytes are not comparable, and the difference would
    absorb whichever evidence each arm happened to get. Same tier -> one build."""
    calls = []

    def fake_build_pack(sym, region, blind=False, as_of=None, conn=None):
        calls.append((sym, blind))
        return {"evidence": {}, "pack_sha": "blind" if blind else "std"}

    monkeypatch.setattr("app.engines.quant_briefing.build_pack", fake_build_pack)
    cache = {}
    packs = {aid: aa._pack_for(None, aid, "AAPL", "2026-07-31", cache)
             for aid in ("holistic:v2", "structured:v2", "blind_reconcile:v2")}
    assert packs["holistic:v2"]["pack_sha"] == packs["structured:v2"]["pack_sha"]
    assert packs["blind_reconcile:v2"]["pack_sha"] != packs["holistic:v2"]["pack_sha"]
    assert len(calls) == 2, f"one build per tier, got {calls}"
    assert sorted(b for _, b in calls) == [False, True]


# ---------------------------------------------------------------------------
# what lands in the ledger
# ---------------------------------------------------------------------------

def _write_one(db, arm_id, value_out):
    with db.connect() as c:
        sig = aa.derive_signal(arm_id, value_out, KERNEL)
        aa._upsert(c, symbol="AAPL", region="us", anchor="2026-07-31",
                   arm_id=arm_id, kernel=KERNEL, sig=sig, output=value_out,
                   pack_sha="abc123")
        c.commit()


def test_the_row_is_tagged_so_the_ledger_can_name_the_model_that_ran_it(db):
    """The tag is what lets forward_ledger publish the model an arm ACTUALLY ran
    instead of the global CURRENT_LLM_MODEL constant, which labels every generation
    identically on a surface whose whole claim is that the record is checkable."""
    _write_one(db, "holistic:v2", {"ordinal_score": 1})
    with db.connect() as c:
        mv = c.execute(text("SELECT model_version FROM signal_forward_ledger")).scalar()
    assert mv == "arm:holistic:v2"
    assert fl.registered_arm_model(mv) == "claude-opus-5"
    assert fl.reasoning_model_for(mv) == "claude-opus-5"
    assert fl.is_publishable_llm_arm(mv)


def test_the_packet_records_the_registration_the_cell_was_written_under(db):
    """A cell that cannot say which rules were in force is not evidence: the arm
    set, the primary comparison and the multiplicity plan can all move afterwards."""
    _write_one(db, "holistic:v2", {"ordinal_score": -1, "ev_asymmetry": 0.3})
    with db.connect() as c:
        pj = json.loads(c.execute(text("SELECT packet_json FROM signal_forward_ledger")).scalar())
    assert pj["registration_sha"] == ar.registration_sha()
    assert pj["arm_id"] == "holistic:v2"
    assert pj["pack_sha"] == "abc123"
    assert pj["output"]["ev_asymmetry"] == 0.3, "unused fields still stored"


def test_ev_asymmetry_is_stored_even_though_it_is_not_the_signal():
    """Declared out of the primary derivation, kept so a future registration can
    declare a blend as its OWN arm rather than reinterpreting these cells."""
    sig = aa.derive_signal("holistic:v2", {"ordinal_score": 1, "ev_asymmetry": -0.4},
                           KERNEL)
    assert sig["value"] == 1.0
    assert sig["components"]["ev_asymmetry"] == -0.4


def test_rewriting_the_same_cell_does_not_duplicate_it(db):
    _write_one(db, "holistic:v2", {"ordinal_score": 1})
    _write_one(db, "holistic:v2", {"ordinal_score": -2})
    with db.connect() as c:
        rows = c.execute(text("SELECT llm_holistic_read FROM signal_forward_ledger")).fetchall()
    assert len(rows) == 1 and rows[0][0] == -2.0


def test_two_arms_at_one_anchor_are_separate_cells(db, spy_signals):
    """Paired readout needs both, keyed apart. Collapsing them would make the
    primary comparison unreadable."""
    _write_one(db, "holistic:v2", {"ordinal_score": 1})
    _write_one(db, "structured:v2", {"g_base": 0.12, "p_base": 1.0})
    with db.connect() as c:
        rows = c.execute(text(
            "SELECT model_version, llm_holistic_read, assumption_value_gap "
            "FROM signal_forward_ledger ORDER BY model_version")).fetchall()
    assert len(rows) == 2
    by_mv = {r[0]: r for r in rows}
    assert by_mv["arm:holistic:v2"][1] is not None
    assert by_mv["arm:holistic:v2"][2] is None
    assert by_mv["arm:structured:v2"][2] is not None
    assert by_mv["arm:structured:v2"][1] is None


def test_an_undeclared_signal_column_is_refused(db):
    """The column comes from the sealed registration, never from a caller — so a
    typo cannot become a silently-dropped write or an injection point."""
    with db.connect() as c:
        with pytest.raises(ValueError):
            aa._upsert(c, symbol="AAPL", region="us", anchor="2026-07-31",
                       arm_id="holistic:v2", kernel=KERNEL,
                       sig={"column": "spot; DROP TABLE x", "value": 1.0},
                       output={}, pack_sha=None)


def test_coverage_reports_per_arm_and_names_the_model(db):
    _write_one(db, "holistic:v2", {"ordinal_score": 1})
    cov = aa.coverage("2026-07-31")
    assert cov["ok"] is True
    assert cov["arms"]["holistic:v2"]["n_cells"] == 1
    assert cov["arms"]["holistic:v2"]["model"] == "claude-opus-5"
    assert cov["arms"]["structured:v2"]["n_cells"] == 0
    assert cov["arms"]["holistic:v1"]["retired"] is True


def test_every_cell_records_WHICH_KERNEL_priced_it(db):
    """`apply_fix=True` does not identify the kernel — four independent env
    channels do. Without the fingerprint, fixing the reverse-DCF would make
    post-fix cells incomparable to pre-fix ones while both cite registration
    arms:v2 / sha 89f379c4."""
    _write_one(db, "holistic:v2", {"ordinal_score": 1})
    with db.connect() as c:
        pj = json.loads(c.execute(text("SELECT packet_json FROM signal_forward_ledger")).scalar())
    assert pj["kernel"].startswith("xe_inversion:")


def test_the_fingerprint_actually_TRACKS_the_channels(monkeypatch):
    """A fingerprint that does not move when the kernel does is decoration."""
    for env in ("XE_INVERSION_BUYBACK_ENABLED", "XE_INVERSION_EXIT_MULTIPLE_ENABLED",
                "XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED",
                "XE_INVERSION_QUALITY_WACC_ENABLED"):
        monkeypatch.setenv(env, "0")
    assert ar.kernel_fingerprint() == "xe_inversion:base"
    monkeypatch.setenv("XE_INVERSION_BUYBACK_ENABLED", "1")
    one = ar.kernel_fingerprint()
    assert one != "xe_inversion:base" and "buyback" in one
    monkeypatch.setenv("XE_INVERSION_QUALITY_WACC_ENABLED", "1")
    assert ar.kernel_fingerprint() != one, "adding a live channel must move it"


def test_the_accrual_path_itself_withholds_the_bar_from_the_blind_arm():
    """The guard moved: the bar is now computed ONCE per symbol and handed to the
    anchored arms, so the blind exclusion has to live on that path too. A single
    shared `bar` variable is exactly how the one arm built not to see an anchor
    would quietly start seeing it."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "app/evals/arm_accrual.py").read_text()
    body = src[src.index("bar_anchored ="):src.index("out = smp.sample_arm")]
    assert "FAMILY_BLIND" in body and '"(withheld)"' in body


def test_the_blind_arm_declares_only_what_ACCRUAL_elicits():
    """Accrual runs sample_arm = PASS 1. Declaring pass-3 fields (reconciliation,
    revised_g_base, delta_drivers) described an arm nobody was running."""
    emits = ar.ARMS["blind_reconcile:v2"]["emits"]
    for pass3 in ("reconciliation", "revised_g_base", "delta_drivers"):
        assert pass3 not in emits, f"{pass3} is pass-3; accrual never elicits it"
    assert "g_base" in emits and "p_base" in emits
    assert ar.ARMS["blind_reconcile:v2"]["accrual_pass"] == "blind_forecast_only"
    assert "anchor_pull" in ar.ARMS["blind_reconcile:v2"]["process_probe"]
