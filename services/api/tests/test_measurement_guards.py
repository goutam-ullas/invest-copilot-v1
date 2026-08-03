# tests/test_measurement_guards.py
"""MEASUREMENT GUARDS — tests that must FAIL on the pre-remediation code.

These encode three defects found by the adversarial review
(`docs/forecasting/adversarial-review-quant-stack-v1.md`). Each one is written to fail
*now*, for the *specific* reason named, so that "the fix landed" is a behavioural fact
rather than an intention. The standing lesson this file exists to honour: a harness that
verifies intent rather than behaviour is worse than no harness, because it reports
success. Test the guard by making the thing it guards actually break.

  F2  outcome winsorization — realized forward returns are clipped at p2/p98 before the
      L/S spread is formed. You cannot know the forward-return percentiles at trade time;
      clipping them cuts variance and inflates Sharpe, and it contaminates the pod
      admission gate (`pod_orthogonality`) that decides which pods get seats.
      Sites: qv_pod.rebuild_series(+_v2), qv_capacity._ls, pod_orthogonality._realized_at_horizon.

  F3  exit-side survivorship — deep_backbone.build resolves the forward price as the last
      bar within 15 days of the horizon end, so a name that delists mid-hold yields
      realized=None and is dropped by every downstream `if rr is not None`. The panel is
      survivorship-free in MEMBERSHIP and survivorship-biased in REALIZATION.

  F5  the "anchor-block bootstrap" is an iid bootstrap — book_backtest._anchor_block_ci
      resamples individual per-anchor diffs independently and reports sd/sqrt(n). With
      monthly anchors and 365d holds, adjacent diffs share ~11/12 of their window; the
      true SE is roughly sqrt(12)x larger. Every clears_mde admission is anti-conservative.

EXPECTED RED (pre-fix):
  F2 tests  -> AssertionError (the clipped and unclipped spreads differ)
  F3 tests  -> AttributeError (deep_backbone._forward_mark does not exist yet)
  F5 tests  -> TypeError (_anchor_block_ci takes no block-length argument)

The F3 and F5 reds are contract-shaped rather than behavioural, and that is deliberate:
both fixes require a seam that does not exist yet. Their ASSERTIONS are behavioural — they
fail for the right reason once the seam exists but the behaviour is wrong.
"""
from __future__ import annotations

import math

import pytest

from app.evals import book_backtest as bb
from app.evals import deep_backbone as db
from app.evals import pod_orthogonality as po
from app.evals import qv_capacity as qc

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# helpers — synthetic cross-sections, no DB
# ---------------------------------------------------------------------------

# _pctl(sorted, p) indexes at int(p*n), so winsorization only bites once
# int(0.02*n) >= 1, i.e. n >= 50. 60 names clips exactly the top and bottom one.
N_NAMES = 60
ANCHOR = "2015-01-02"
HORIZON = 180

# The two names whose outcomes the p2/p98 clip removes. Both are real, tradeable
# events: a takeout in the long leg and a collapse in the short leg.
BIG_WINNER_RET = 3.00     # +300%, held by the highest-scoring name (long leg)
BIG_LOSER_RET = -0.95     # -95%, held by the lowest-scoring name (short leg)


def _synthetic_cells(anchor: str = ANCHOR, horizon: int = HORIZON) -> dict:
    """One sector, N_NAMES names, scores strictly increasing so the tercile split is
    deterministic. Ordinary returns in the middle; one extreme winner at the top of the
    long leg and one extreme loser at the bottom of the short leg."""
    rows = []
    for i in range(N_NAMES):
        if i == N_NAMES - 1:
            ret = BIG_WINNER_RET
        elif i == 0:
            ret = BIG_LOSER_RET
        else:
            ret = 0.01 * (i % 7) - 0.02      # bounded, well inside the p2/p98 fence
        rows.append({
            "ticker": f"SYM{i:03d}",
            "anchor": anchor,
            "sector": "Technology",
            "_z_quality": i / 10.0,
            "_z_value": i / 10.0,
            "_z_momentum": 0.0,
            "_mktcap": 1e9,
            "_advv": 1e7,
            "_capq": 2,
            "realized": {horizon: ret},
        })
    return {anchor: rows}


# ---------------------------------------------------------------------------
# F2 — outcome winsorization
# ---------------------------------------------------------------------------

def test_f2_qv_capacity_ls_does_not_clip_realized_returns():
    """The default L/S path must not winsorize OUTCOMES.

    Clipping realized returns at p2/p98 is not implementable: the percentiles of the
    forward-return cross-section are unknown at trade time. Winsorizing the SCORE is fine
    and is a separate, legitimate control (book_construction does it for capacity).

    PRE-FIX RED: the clipped spread differs from the unclipped one because the +300%
    takeout in the long leg is pulled down to the second-highest return.
    """
    cells = _synthetic_cells()

    default = qc._ls(cells, HORIZON)                 # whatever the shipped default does
    unclipped = qc._ls(cells, HORIZON, winsor=0.0)   # explicit: no outcome clipping

    assert default and unclipped, "synthetic cross-section produced no L/S spread"
    got = default[ANCHOR][0]
    want = unclipped[ANCHOR][0]
    assert got == pytest.approx(want, rel=1e-9), (
        f"default L/S spread {got:.6f} != unclipped {want:.6f} — realized returns are "
        f"being winsorized (F2). The tails removed are a +{BIG_WINNER_RET:.0%} long-leg "
        f"takeout and a {BIG_LOSER_RET:.0%} short-leg collapse, both real and tradeable."
    )


def test_f2_clipping_materially_inflates_the_spread_direction(monkeypatch):
    """Characterises the SIZE of the F2 distortion, and proves the A/B flag still reproduces it.

    Two jobs. First, it asserts the defect was material rather than cosmetic — which is why it
    had to be removed rather than documented. Second, it exercises EVAL_WINSOR_REALIZED: the
    re-quote's credibility depends on being able to reproduce the OLD published numbers on
    demand, so the legacy path has to stay reachable and has to still clip.
    """
    from app.evals import realized as rz

    cells = _synthetic_cells()
    unclipped = qc._ls(cells, HORIZON, winsor=0.02)[ANCHOR][0]   # flag off => no clipping

    monkeypatch.setattr(rz, "WINSOR_REALIZED_ENABLED", True)     # opt into the legacy path
    clipped = qc._ls(cells, HORIZON, winsor=0.02)[ANCHOR][0]

    # k = 20 per leg; removing a +300% winner moves the long leg by ~(3.00 - next)/20.
    assert abs(unclipped - clipped) > 0.05, (
        f"expected a material gap between clipped ({clipped:.4f}) and unclipped "
        f"({unclipped:.4f}) spreads on a cross-section with fat tails"
    )


def test_f2_pod_orthogonality_does_not_clip_realized_returns(monkeypatch):
    """The POD ADMISSION gate must not clip outcomes either.

    This is the more damaging of the F2 sites: pods are compared on winsorized outcomes,
    so a pod whose edge lives in the tail is systematically under-credited relative to one
    whose edge is a smooth middle-of-distribution tilt. That is a DIRECTIONAL distortion
    of which pods hold seats in the book.

    PRE-FIX RED: the returned dict is clipped relative to the batch-fetched truth.
    """
    truth = {f"SYM{i:03d}": (0.01 * (i % 7) - 0.02) for i in range(N_NAMES)}
    truth["SYM059"] = BIG_WINNER_RET
    truth["SYM000"] = BIG_LOSER_RET

    from app.evals import alpha_phase_a as pa
    monkeypatch.setattr(pa, "_batch_fwd_returns", lambda conn, syms, anchor, h: dict(truth))

    grp = [{"sym": s} for s in truth]
    got = po._realized_at_horizon(conn=None, grp=grp, anchor=ANCHOR, horizon=90)

    assert got == pytest.approx(truth, rel=1e-9), (
        "pod_orthogonality._realized_at_horizon winsorized the realized cross-section "
        "(F2) — the admission gate is scoring pods on outcomes no one could have earned"
    )


# ---------------------------------------------------------------------------
# F3 — exit-side survivorship
# ---------------------------------------------------------------------------

def test_f3_forward_mark_seam_exists():
    """deep_backbone must expose a pure forward-mark decision.

    The realized return is currently computed inline inside `build`, which is DB-bound and
    Postgres-only (DISTINCT ON), so the delisting behaviour cannot be tested at all. The
    fix needs a pure seam: given the forward bar (or its absence), the last traded bar, and
    the delisting state, what return did the position actually earn?

    PRE-FIX RED: AttributeError — the seam does not exist.
    """
    assert hasattr(db, "_forward_mark"), (
        "deep_backbone._forward_mark(entry_px, fwd_px, last_px, is_delisted, delist_kind) "
        "does not exist — the mid-hold delisting path is untestable (F3)"
    )


def test_f3_delisted_name_returns_a_terminal_mark_not_none():
    """A name that stops trading mid-hold must earn a return, not vanish.

    Dropping it is selection on outcome: the name was scored, assigned to a leg, and then
    deleted from the cross-section BECAUSE of what happened to it. Bankruptcies concentrate
    in the short leg and cash acquisitions in the long leg, so the two biases push opposite
    ways and the net is unknown — which is exactly why it cannot be asserted to be zero.

    PRE-FIX RED: AttributeError from the missing seam.
    """
    mark = getattr(db, "_forward_mark", None)
    assert mark is not None, "F3 seam missing (see test_f3_forward_mark_seam_exists)"

    # Acquired at $50 having entered at $40: a +25% long-leg win that is currently discarded.
    acquired = mark(entry_px=40.0, fwd_px=None, last_px=50.0,
                    is_delisted=True, delist_kind="acquisition")
    assert acquired == pytest.approx(0.25, rel=1e-6), (
        f"acquisition terminal mark should be +25%, got {acquired}"
    )

    # Bankrupt, last print $0.40 from $40: a -99% short-leg win that is currently discarded.
    bankrupt = mark(entry_px=40.0, fwd_px=None, last_px=0.40,
                    is_delisted=True, delist_kind="bankruptcy")
    assert bankrupt is not None and bankrupt < -0.9, (
        f"bankruptcy terminal mark should be a near-total loss, got {bankrupt}"
    )

    # Still trading with no bar in the window is a DATA gap, not a delisting — must stay
    # None so a stale/missing panel is never silently marked as a return.
    gap = mark(entry_px=40.0, fwd_px=None, last_px=38.0,
               is_delisted=False, delist_kind=None)
    assert gap is None, f"a non-delisted data gap must stay None, got {gap}"


def test_f3_terminal_mark_only_inside_the_holding_window():
    """A delisting AFTER the horizon end must not be marked into this window.

    REGRESSION GUARD for a look-ahead introduced by the F3 fix itself and caught only by running it
    on real data: "is this ticker delisted?" was answered over all time, so a name that delisted in
    2023 supplied its 2023 price as the terminal mark for a 2009 horizon — a 15-year return booked
    as a 1-year one. Measured before the guard: the recovered set averaged +145% against a panel
    mean of +3.2% at the 2015 anchor, topping out at +49,900%.

    The direction is what makes it dangerous: it inflates returns, so the defect would have shown
    up as the remediation IMPROVING the book.
    """
    mark = getattr(db, "_forward_mark", None)
    assert mark is not None, "F3 seam missing"

    common = dict(entry_px=40.0, fwd_px=None, last_px=20000.0, is_delisted=True,
                  delist_kind="bankruptcy", anchor="2008-01-02", horizon_end="2009-01-01")

    # Delisted long AFTER the horizon end -> the missing bar is a data gap, not an exit.
    assert mark(**{**common, "last_date": "2023-05-01"}) is None, (
        "a delisting after the horizon end was marked into this window — 15 years of return "
        "booked as one (the +49,900% artifact)"
    )
    # Delisted BEFORE the anchor -> the name was not tradeable at entry.
    assert mark(**{**common, "last_date": "2007-06-01"}) is None, (
        "a name that stopped trading before the anchor must not carry a return"
    )
    # Delisted INSIDE the window -> this is the real exit, so it must be marked.
    inside = mark(**{**common, "last_date": "2008-06-01"})
    assert inside is not None, "a genuine mid-hold delisting must still earn a terminal mark"

    # Knowing the window but not the exit date must REFUSE, not guess.
    assert mark(**{**common, "last_date": None}) is None, (
        "an unknown exit date must be refused rather than assumed to fall in the window"
    )


# ---------------------------------------------------------------------------
# Tradeable universe — the implementable replacement for outcome winsorization
# ---------------------------------------------------------------------------

def test_universe_excludes_untradeable_names_at_entry():
    """Sub-penny and illiquid names must be excluded AT ENTRY, not clipped at exit.

    This is what `_winsor_realized` was really reaching for when it called clipping "MANDATORY
    spine discipline". The fat tail it feared is a MIXTURE: sub-penny arithmetic (LRCI $0.0001 ->
    $0.05 = +49,900%) that nobody could trade, and genuine takeouts (GEVA $94 -> $239 = +153%)
    that the book should absolutely earn. Clipping the outcome discards both and is a look-ahead;
    an entry filter discards only the first and is knowable at trade time.
    """
    assert db.is_tradeable(50.0, 5e6) is True, "a liquid $50 name must be tradeable"
    assert db.is_tradeable(0.0001, 5e6) is False, "a sub-penny shell is not tradeable (LRCI)"
    assert db.is_tradeable(0.002, 5e6) is False, "a sub-penny shell is not tradeable (CLWA)"
    assert db.is_tradeable(94.14, 5e6) is True, "a real takeout candidate must stay in (GEVA)"
    assert db.is_tradeable(50.0, 1000.0) is False, "a $1k/day name cannot carry a position"
    # Unknown liquidity must EXCLUDE, not admit — a gap in the volume panel must never widen
    # the universe.
    assert db.is_tradeable(50.0, None) is False, "unknown liquidity must be excluded, not admitted"


def test_universe_filter_thresholds_are_the_house_standard():
    """The liquidity floor matches pit_survivorship_test's existing $1M/day, rather than being a
    fresh number chosen to make a result look better."""
    from app.evals import pit_survivorship_test as pit
    assert db.MIN_DOLLAR_VOL == pit.MIN_DOLLAR_VOL, (
        f"liquidity floor {db.MIN_DOLLAR_VOL} diverges from the house standard {pit.MIN_DOLLAR_VOL}"
    )
    assert db.MIN_PRICE >= 1.0, "a price floor below $1 readmits the sub-penny grid artifacts"


def test_adv_query_is_point_in_time():
    """The liquidity used to gate ENTRY must never see past the anchor.

    This one gates what goes into the book, so a leak here is a live look-ahead rather than a
    reporting error. Asserts on the emitted SQL because the bound is in the query text.
    """
    import inspect
    src = inspect.getsource(db._adv_asof)
    assert "date <= :a" in src, "ADV window is not bounded at the anchor — entry filter would leak"
    assert "date >= :d0" in src, "ADV window has no lower bound"


# ---------------------------------------------------------------------------
# F5 — the bootstrap that names a correction it does not apply
# ---------------------------------------------------------------------------

def _overlapping_diffs(n_months: int = 120, block: int = 12, seed: int = 11) -> list[float]:
    """Per-anchor diffs shaped like the real thing: monthly anchors, each holding a `block`-
    month forward window, so adjacent observations share (block-1)/block of their return.
    Deterministic."""
    import random
    rnd = random.Random(seed)
    increments = [rnd.gauss(0.0, 0.01) for _ in range(n_months + block)]
    return [sum(increments[t:t + block]) for t in range(n_months)]


def _naive_se(xs: list[float]) -> float:
    n = len(xs)
    m = sum(xs) / n
    return (sum((x - m) ** 2 for x in xs) / (n - 1)) ** 0.5 / (n ** 0.5)


def test_f5_bootstrap_accepts_a_block_length():
    """The estimator must take the dependence length it claims to correct for.

    The current docstring says "n is small + overlapping -> this is the honest arbiter,
    not a t-stat", but the body resamples anchors independently, which reproduces the iid
    SE exactly. An estimator cannot correct for an overlap it is never told about.

    PRE-FIX RED: TypeError — unexpected keyword argument 'block'.
    """
    diffs = _overlapping_diffs()
    ci = bb._anchor_block_ci(diffs, block=12)
    assert ci is not None and "se" in ci


def test_f5_block_bootstrap_inflates_se_under_overlap():
    """With a 12-month block the SE must materially exceed the iid SE; at block=1 it must
    degenerate back to it.

    The degeneracy check is the important half: it proves the block machinery is actually
    engaged rather than a constant fudge factor applied to everything.

    PRE-FIX RED: TypeError from the missing parameter.
    """
    diffs = _overlapping_diffs(n_months=120, block=12)
    iid = _naive_se(diffs)

    blocked = bb._anchor_block_ci(diffs, block=12)
    degenerate = bb._anchor_block_ci(diffs, block=1)

    assert blocked["se"] > 1.5 * iid, (
        f"block-12 SE {blocked['se']:.5f} is not materially above the iid SE {iid:.5f} — "
        f"the overlap correction is not being applied (F5). Expected roughly sqrt(12)x."
    )
    assert degenerate["se"] == pytest.approx(iid, rel=0.25), (
        f"block-1 SE {degenerate['se']:.5f} should degenerate to the iid SE {iid:.5f}; "
        f"it does not, so the correction is not a function of the block length"
    )


def test_f5_mde_tracks_the_corrected_se():
    """The admission threshold must inherit the correction.

    `mde_80pw` is what `pod_orthogonality.seat_test` compares against to decide whether a
    signal earns a seat. If the SE is corrected but the MDE is not, every admission
    decision keeps the old anti-conservative bar.

    PRE-FIX RED: TypeError from the missing parameter.
    """
    diffs = _overlapping_diffs()
    blocked = bb._anchor_block_ci(diffs, block=12)
    # Both fields are rounded to 5dp and the MDE is derived from the UNROUNDED se, so the
    # comparison has to tolerate one ulp at that granularity rather than assert exact equality.
    assert blocked["mde_80pw"] == pytest.approx(2.8 * blocked["se"], abs=1.5e-5), (
        "mde_80pw is not derived from the corrected SE — admissions would keep the old bar"
    )


def test_f5_reported_block_length_is_visible_in_the_output():
    """The block length is a methodological parameter, so it has to travel with the result.

    A CI whose dependence assumption is invisible cannot be audited later, which is the
    whole point of the sealed record.
    """
    diffs = _overlapping_diffs()
    ci = bb._anchor_block_ci(diffs, block=12)
    assert ci.get("block") == 12, f"block length absent from the CI payload: {ci}"


# ---------------------------------------------------------------------------
# F3b — survivorship filter on the PUBLIC record
# ---------------------------------------------------------------------------

def test_f3b_delisted_position_settles_instead_of_dropping_its_anchor():
    """A delisted position must settle, so its anchor is not silently removed from the record.

    The defect was subtler than "unsettled names count as zero" (the COALESCE is a no-op — it only
    evaluates when fully_settled, where nothing is null). It was: `_fwd_return_any` returns None for
    a delisted name, so that anchor's `scored < n` FOREVER, `fully_settled` is never true,
    `book_return_365d` stays None, and the whole anchor never enters published performance.

    Anchors containing delistings are exactly the anchors containing bankruptcies and takeouts, so
    dropping them is a survivorship filter on the public track record — the credibility asset.

    Guards the seam rather than the DB: the settlement path must consult the same _forward_mark the
    research path uses, so ledger and backtest cannot disagree about what a delisted position earned.
    """
    import inspect
    from app.evals import forward_ledger as fl
    src = inspect.getsource(fl._fwd_return_any)
    assert "_forward_mark" in src, (
        "settlement does not fall back to a terminal mark — delisted names still drop their anchor"
    )
    assert "_delist_state" in src, "settlement cannot tell a delisting from a data gap"


def test_f3b_public_record_reports_settled_weight_coverage():
    """Partial settlement must be legible, not merely absent.

    A matured anchor stuck below full settlement is one the record would otherwise omit without
    saying so. Reporting settled WEIGHT (not just settled count) makes that visible — a book can be
    95% settled by name and still carry a large unsettled weight.
    """
    import inspect
    from app.evals import forward_ledger as fl
    src = inspect.getsource(fl.book_public_record)
    assert "settled_weight_fraction" in src, "public record does not expose settlement coverage"
    assert "SUM(ABS(weight))" in src, "coverage is by count only, not by weight"


# ---------------------------------------------------------------------------
# F7 — pre-registration of the deterministic book
# ---------------------------------------------------------------------------

def test_f7_one_primary_allocator_and_a_corrected_secondary_family():
    """Exactly one primary, and every other sealed allocator pays a stated multiplicity penalty.

    Five allocators sealing in parallel and "arbitrated head-to-head" is a 5-way max-statistic — the
    same selection the write-once ledger exists to prevent, one layer up.
    """
    from app.evals import book_registry as br
    assert isinstance(br.PRIMARY_ALLOCATOR, str) and br.PRIMARY_ALLOCATOR
    assert br.PRIMARY_ALLOCATOR not in br.SECONDARY_ALLOCATORS, "primary cannot also be secondary"
    m = br.PRE_REGISTRATION["multiplicity"]
    assert m["family_size"] == len(br.SECONDARY_ALLOCATORS)
    assert m["adjusted_alpha"] < m["nominal_alpha"], "secondaries must pay a penalty"


def test_f7_primary_is_not_the_best_backtest():
    """The primary must not be the best-backtesting scheme.

    In-sample: equal_capital 0.684, meanvar 1.199, risk_parity 1.231, meanvar_floored 1.661. If the
    top scorer were named primary, pre-registration would be laundering the selection it exists to
    prevent — the registration would be a formality wrapped around the same choice.
    """
    from app.evals import book_registry as br
    assert br.PRIMARY_ALLOCATOR != "multistrat_mvf", (
        "the best-backtesting allocator was named primary — that is the selection this file prevents"
    )


def test_f7_equity_floor_is_the_governance_cap_not_a_swept_value():
    """The floor must be tied to the concentration cap, not left as an independently fitted number.

    0.60 was originally picked after seeing 0.55/0.60/0.65 -> 1.52/1.54/1.55. Binding it to
    MV_MAX_WEIGHT makes it ONE governance constant rather than two fitted ones — if someone retunes
    the cap the floor follows, and neither can be quietly swept again.
    """
    from app.evals import combined_book as cb
    assert cb.EQUITY_FLOOR == cb.MV_MAX_WEIGHT, (
        "EQUITY_FLOOR has drifted away from the concentration cap and is a free parameter again"
    )


def _stress(**windows):
    """Shape of tail_risk.stress_pnl output."""
    return {k: {"covered": True, "cum_return": v, "n_months": 3} for k, v in windows.items()}


def test_f7_role_routing_is_IMPLEMENTED_not_merely_declared():
    """The gate must be CODE, not a registry entry.

    This guard previously asserted on `book_registry.ROLE_TESTS` STRINGS. It therefore passed for
    days while `pod_admission` still ran the old two-factor corr/Sharpe rule — a test that verified
    intent rather than behaviour, inside the suite built to prevent exactly that. It now calls the
    executing function.
    """
    from app.evals import combined_book as cb
    assert hasattr(cb, "pod_admission_routed"), "role routing is declared but not implemented"


def test_f7_complete_hedge_can_admit_without_a_sharpe_bar():
    """A hedge can clear without Sharpe, but crisis returns alone are insufficient.

    F6 ranked it bottom (Sharpe −0.039, deflated probability 0.120). F10 showed +84.0% COVID, +23.9%
    Volmageddon, +24.2% EU-2011, mean +22.1% across the crises it lived through. Insurance is
    supposed to bleed in calm markets. The full gate must still establish convexity, executable
    liquidity, bounded bleed and cost, implementation feasibility, and forward monitoring.
    """
    from app.evals import combined_book as cb
    v = cb.pod_admission_routed(
        role="hedge", corr_to_book=-0.176, tail_corr=-0.271, uncond_corr=-0.176,
        stress=_stress(eu_debt_2011=0.242, china_deval_2015=-0.153, volmageddon_2018=0.239,
                       covid_2020=0.840, inflation_2022=-0.061),
        evidence_version=cb.POD_ADMISSION_EVIDENCE_SCHEMA_VERSION,
        provenance={
            "source_artifact": "test fixture",
            "measurement_run_id": "complete-hedge-v1",
            "measured_at": "2026-08-03",
            "methodology_version": cb.POD_ADMISSION_POLICY_VERSION,
        },
        convexity={"measured": True, "payoff_slope": 1.2},
        liquidity={
            "capacity_usd": 1_000_000,
            "target_allocation_usd": 10_000,
            "stress_exit_days": 2,
            "max_exit_days": 5,
        },
        annual_bleed=0.004,
        premium_budget=0.005,
        implementation={"feasible": True},
        implementation_cost={
            "measured": True,
            "estimated_annual_cost_bps": 20,
            "budget_bps": 30,
        },
        forward_monitoring={
            "pre_registered": True,
            "active": True,
            "bleed_and_payoff_tracked": True,
        },
    )
    assert v["admit"] is True, f"a fully evidenced hedge was rejected: {v['reason']}"
    assert not any(check["check"] == "standalone_sharpe" for check in v["checks"])


def test_f7_alpha_pod_that_breaks_in_a_crisis_is_REJECTED():
    """merger_arb's real numbers: passes every old test, loses 43% in the GFC.

    Leave-one-out corr −0.165 (well inside 0.30) and the top deflated probability in the family
    (0.832) — it cleared the old gate comfortably. The committed alpha rule says no single named
    crisis worse than −25%. GFC −43.2%, COVID −22.4%.
    """
    from app.evals import combined_book as cb
    v = cb.pod_admission_routed(
        role="alpha", corr_to_book=-0.165, deflated_prob=0.832, tail_corr=-0.189, uncond_corr=-0.165,
        stress=_stress(dotcom_2000_02=0.827, gfc_2008=-0.432, covid_2020=-0.224, inflation_2022=-0.050))
    assert v["admit"] is False, "an alpha pod losing 43% in the GFC was admitted"
    assert any(c["check"] == "no_crisis_worse_than_limit" and c["passed"] is False for c in v["checks"])


def test_f7_fair_weather_diversifier_is_REJECTED():
    """fx_carry: the book's best-looking diversifier until the book is losing.

    Unconditional corr −0.213 — the most negative in the family. In the book's worst decile it flips
    to +0.246. Its own annotation says "risk-ON / crisis-fragile -> NOT a hedge"; the gate must act
    on that rather than leave it in prose.
    """
    from app.evals import combined_book as cb
    v = cb.pod_admission_routed(
        role="alpha", corr_to_book=-0.213, deflated_prob=0.99, tail_corr=0.246, uncond_corr=-0.213,
        stress=_stress(gfc_2008=-0.171, covid_2020=-0.053, inflation_2022=0.013))
    assert v["admit"] is False, "a fair-weather diversifier was admitted"
    assert any(c["check"] == "not_fair_weather" and c["passed"] is False for c in v["checks"])


def test_f7_absence_of_evidence_does_not_admit():
    """Missing tests must block, not default open.

    The old rule's failure mode was admitting on two numbers because those were the two it happened
    to have. A hedge with too few covered crisis windows is UNVERIFIED, not merely unproven, and an
    alpha pod with no deflated Sharpe has not cleared the search.
    """
    from app.evals import combined_book as cb
    thin = cb.pod_admission_routed(role="hedge", stress=_stress(covid_2020=0.84))
    assert thin["admit"] is False and "INCOMPLETE" in thin["reason"]
    no_dsr = cb.pod_admission_routed(role="alpha", corr_to_book=0.0, tail_corr=0.0, uncond_corr=0.0,
                                     stress=_stress(gfc_2008=0.05))
    assert no_dsr["admit"] is False, "an alpha pod with no deflated Sharpe was admitted"


def test_f7_registration_is_hashed():
    """A registration that can be edited quietly is not a registration."""
    from app.evals import book_registry as br
    a = br.registration_sha()
    assert len(a) == 64 and a == br.registration_sha(), "sha must be stable and full-length"


# ---------------------------------------------------------------------------
# The active book, and the de-admitted controls
# ---------------------------------------------------------------------------

def test_active_long_only_book_has_its_own_sealed_track():
    """The form that survived remediation must be the form that accrues.

    `persist_qv_book` seals the LONG/SHORT book, whose alpha does not survive borrow (t 0.62). Until
    this existed, the ledger was accruing a year of evidence on the retired book while the
    long-only active form — the one with alpha +1.51% at t 2.90 — accrued nothing.
    """
    from app.evals import qv_pod as qp
    assert hasattr(qp, "persist_qv_active_book")
    assert qp.QV_ACTIVE_BOOK_TYPE != qp.QV_BOOK_TYPE, "the active book needs its own track"
    assert qp.QV_ACTIVE_MODEL_VERSION != qp.QV_MODEL_VERSION


def test_active_book_is_flagged_benchmark_relative():
    """Guards the trap this book creates.

    Its ABSOLUTE return is ~pure market beta (long-only QV standalone: market beta 1.011, R² 0.835,
    FF5+MOM alpha −0.02% at t −0.01). Settling it like the L/S books and publishing
    `sum(weight * realized)` would report the market's return as the strategy's. Anything reading
    this book_type has to subtract the benchmark, so the requirement must be stated at the seam.
    """
    import inspect
    from app.evals import qv_pod as qp
    src = inspect.getsource(qp.persist_qv_active_book)
    assert "BENCHMARK-RELATIVE" in src, "the benchmark-relative requirement is not stated"
    assert qp.QV_ACTIVE_BENCHMARK, "no benchmark identified for the active book"
    out_keys = inspect.getsource(qp.persist_qv_active_book)
    assert '"benchmark"' in out_keys, "the seal result must carry its benchmark"


def test_de_admitted_pods_carry_a_use_rule_not_just_a_label():
    """De-admitted pods keep accruing — that is deliberate and valuable — but a descriptive label is
    not enough.

    A forward track on a de-admitted pod TESTS THE DE-ADMISSION, which is worth having: options_flow
    was killed for a look-ahead artifact, and a forward track cannot contain look-ahead. But without
    a pre-commitment, a de-admitted pod that looks good later is a candidate for quiet promotion and
    the effective search space grows unnoticed. The label must bind how the result may be USED.
    """
    from app.evals import book_registry as br
    assert br.DE_ADMITTED, "de-admitted pods must be recorded, not merely stopped or forgotten"
    for pod, meta in br.DE_ADMITTED.items():
        assert meta.get("reason"), f"{pod} has no de-admission reason"
        assert meta.get("de_admitted_on"), f"{pod} has no de-admission date"
        assert meta.get("why_keep"), f"{pod} keeps accruing with no stated purpose"
    rule = br.DE_ADMITTED_USE_RULE.lower()
    assert "control" in rule, "de-admitted results must be reported as controls"
    assert "new registration" in rule, "re-admission must require a new registration, not a promotion"
    assert "excluded" in rule, "de-admitted pods must be excluded from combined-book figures"


# ---------------------------------------------------------------------------
# F9 — costs; F12 — value denominators; entry-price staleness
# ---------------------------------------------------------------------------

def test_f9_turnover_counts_exits_and_drift_not_just_new_names():
    """Σ|Δw|, not a name-set delta.

    The old measure charged the ENTRY of new names only. It missed exits entirely (dropping a
    position is a trade), missed weight drift within retained names, and missed the short leg
    rebalancing alongside the long.
    """
    from app.evals import cost_model as cm
    prev = {"A": 0.5, "B": 0.5}
    # B is dropped and C added: a name-set delta sees "1 of 2 new" = 0.5; the truth is
    # |0.4-0.5| + |0-0.5| + |0.6-0| = 1.2 of notional traded.
    assert cm.turnover_from_weights(prev, {"A": 0.4, "C": 0.6}) == pytest.approx(1.2)
    # pure drift, no membership change at all — the old measure scored this ZERO
    assert cm.turnover_from_weights(prev, {"A": 0.9, "B": 0.1}) == pytest.approx(0.8)
    assert cm.turnover_from_weights(prev, dict(prev)) == pytest.approx(0.0)


def test_f9_costs_differ_by_instrument_and_unknowns_are_not_cheap():
    """One global 10bps constant spanned G10 FX to mid-cap shorts — a ~40x range."""
    from app.evals import cost_model as cm
    assert cm.cost_bps_for("fx_carry") < cm.cost_bps_for("qv_factor"), "FX must be cheaper than mid-cap equity"
    assert cm.cost_bps_for("futures_trend") < cm.cost_bps_for("country_rotation")
    # an unmapped pod must not default to the cheap end
    assert cm.cost_bps_for("some_unmapped_pod") >= cm.cost_bps_for("etf_broad")


def test_f9_unknown_liquidity_is_expensive_not_free():
    """Unknown ADV must cost the cap, not zero — otherwise illiquidity is free."""
    from app.evals import cost_model as cm
    assert cm.impact_bps(0.05, None) == cm.IMPACT_CAP_BPS
    assert cm.impact_bps(0.05, 1e9) < cm.impact_bps(0.05, 1e6), "impact must rise as ADV falls"
    # impact must scale with AUM — a figure quoted without its AUM is implicitly "at zero"
    assert cm.impact_bps(0.05, 1e7, aum=1e9) > cm.impact_bps(0.05, 1e7, aum=1e6)


def test_f12_value_uses_anchor_price_not_report_date_snapshot():
    """A name that halved since its last filing must look CHEAPER, not unchanged.

    SF1's ev/marketcap/ps/pe are computed at the REPORT date, so up to a quarter of price movement is
    missing from the denominator. That is point-in-time safe but it is not a value factor — it is
    value blended with ~1 quarter of reversal.
    """
    from app.evals.factor_library import _value_composite
    f = {"ebitda": 100.0, "fcf": 50.0, "revenue": 1000.0, "netinc": 60.0,
         "sharesbas": 100.0, "netdebt": 0.0,
         "ev": 2000.0, "marketcap": 2000.0, "ps": 2.0, "pe": 33.0}
    rich = _value_composite(f, 20.0)     # mktcap 2000
    cheap = _value_composite(f, 10.0)    # price halved -> mktcap 1000
    assert cheap["fcf_mc"] > rich["fcf_mc"], "halving the price must raise the yield"
    assert cheap["earn_yield"] > rich["earn_yield"]
    # and the legacy report-date path must still be reachable so pre-F12 figures reproduce
    legacy = _value_composite(f)
    assert legacy and legacy["fcf_mc"] == pytest.approx(50.0 / 2000.0)


def test_entry_price_window_is_tight():
    """An entry price may not be 12 days stale.

    The 12-day default is right for the momentum LOOKBACKS (finding a bar ~365d back in a thin name
    needs slack) and wrong for the price you notionally transact at — it captures up to 12 days of
    return you could not have earned. The entry call site must pass the tighter window.
    """
    import inspect
    from app.evals import deep_backbone as db
    from app.evals import factor_library as fl
    assert db.ENTRY_WINDOW_DAYS <= 5, "entry window too loose to be an entry price"
    assert db.ENTRY_WINDOW_DAYS >= 3, "below ~3 days a holiday weekend drops the whole cross-section"
    for mod in (db, fl):
        assert "window=ENTRY_WINDOW_DAYS" in inspect.getsource(mod.build), (
            f"{mod.__name__}.build still takes its entry price on the 12-day default"
        )


# ---------------------------------------------------------------------------
# sanity — the synthetic fixture itself is doing what the tests assume
# ---------------------------------------------------------------------------

def test_fixture_places_the_tails_in_the_intended_legs():
    """Guards the guards: if the tercile split moved, the F2 tests would pass vacuously."""
    cells = _synthetic_cells()
    rows = cells[ANCHOR]
    assert len(rows) == N_NAMES
    scores = [qc._score_qv(r) for r in rows]
    assert scores == sorted(scores), "scores must be monotonically increasing"
    assert rows[-1]["realized"][HORIZON] == BIG_WINNER_RET, "winner must be top-scored (long leg)"
    assert rows[0]["realized"][HORIZON] == BIG_LOSER_RET, "loser must be bottom-scored (short leg)"
    # winsorization only bites when int(0.02*n) >= 1
    assert int(0.02 * N_NAMES) >= 1, "fixture too small for p2/p98 clipping to engage"
    assert math.isclose(1 / 3, qc._ls.__defaults__[-1]), "tercile split assumption changed"
