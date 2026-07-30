"""Paired arm comparison on the cell intersection, and a MEASURED null floor.

Two gaps this closes.

`score_forward` filters `WHERE model_version = :mv`, so it scores one arm at a
time, and per-arm row sets legitimately differ — a name is skipped when its LLM
calls fail to parse, and parse-failure rates differ by model. Comparing two arms'
independently pooled ICs therefore compares different universes, and the difference
absorbs whichever arm dropped the harder names. There was no join on
(symbol, anchor_date) anywhere in the file, though the eval layer already had the
paired bootstrap (`assumption_formation._bootstrap_ci(diff_pair=)`) unwired.

And every IC was implicitly quoted against zero. On the 19-anchor 2024-25 cohort a
deterministic pseudo-random control printed orth-IC -0.067 (L/S -0.135, t -2.14) —
residual pipeline structure of the same magnitude as the claimed effects. The floor
must be measured on the same cells, every run.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.evals import forward_ledger as fl


ARM_A, ARM_B = "arm_a:v1", "arm_b:v1"
ANCHORS = ("2024-01-31", "2024-02-29", "2024-03-31", "2024-04-30")


@pytest.fixture
def eng(monkeypatch):
    e = create_engine("sqlite:///:memory:")
    with e.connect() as c:
        fl._ensure_table(c)
        fl._ensure_commitments_table(c)
        c.commit()
    monkeypatch.setattr(fl, "get_engine", lambda: e)
    # realized_365d is pre-seeded, so settlement has nothing to do.
    monkeypatch.setattr(fl, "settle", lambda **kw: {"ok": True, "settled": 0})
    # Anchors must read as FORWARD-sealed or the honesty guard drops them.
    monkeypatch.setattr(fl, "is_forward_anchor", lambda a, c, **kw: True)
    return e


def _seed(e, arm, anchor, symbols, *, realized_fn, af_fn):
    with e.connect() as c:
        for i, sym in enumerate(symbols):
            c.execute(text("""
                INSERT INTO signal_forward_ledger
                  (symbol, region, anchor_date, model_version, universe, spot,
                   value, quality, momentum, assumption_value_gap, beat_logodds,
                   bull_case_gap, bear_case_gap, dcf_sensitivity_span,
                   sellside_revision_momentum, llm_holistic_read, macro_regime_tilt,
                   realized_365d)
                VALUES (:s,'us',:a,:mv,'test',100.0,
                        :v,:q,:m,:af,:lg,:bd,:rd,:tor,:sell,:h,:mac,:r)
            """), {
                "s": sym, "a": anchor, "mv": arm,
                "v": 0.1 * i, "q": 0.05 * i, "m": 0.02 * i,
                "af": af_fn(i), "lg": 0.01 * i, "bd": 0.2, "rd": 0.05,
                "tor": 0.3, "sell": 0.02 * i, "h": 0.01 * i, "mac": 0.0,
                "r": realized_fn(i),
            })
        c.commit()


# ---------------------------------------------------------------------------
# the null control
# ---------------------------------------------------------------------------

def test_null_control_is_deterministic_and_bounded():
    row = {"symbol": "AAPL", "anchor_date": "2024-01-31"}
    a = fl._null_control(row)
    assert a == fl._null_control(dict(row)), "must be reproducible"
    assert -1.0 <= a <= 1.0


def test_null_control_varies_by_symbol_and_by_anchor():
    base = {"symbol": "AAPL", "anchor_date": "2024-01-31"}
    assert fl._null_control(base) != fl._null_control({**base, "symbol": "MSFT"})
    assert fl._null_control(base) != fl._null_control({**base, "anchor_date": "2024-02-29"})


def test_null_control_matches_the_eval_layer_hash():
    """Eval and ledger must agree on what 'no signal' looks like, or the floor
    published beside a ledger IC would not be the floor the backtest measured."""
    from app.evals.assumption_formation import _rand_for
    assert fl._null_control({"symbol": "AAPL", "anchor_date": "2024-01-31"}) == \
        pytest.approx(_rand_for("AAPL", "2024-01-31"))


# ---------------------------------------------------------------------------
# pairing: the intersection is mandatory
# ---------------------------------------------------------------------------

def test_paired_scores_only_shared_cells_and_reports_the_drop(eng):
    """Arm B is missing two names at each anchor — a realistic parse-failure
    pattern. Those cells must be excluded from BOTH arms, and the exclusion
    reported rather than silently absorbed."""
    for a in ANCHORS:
        _seed(eng, ARM_A, a, [f"S{i}" for i in range(10)],
              realized_fn=lambda i: 0.01 * i, af_fn=lambda i: 0.05 * i)
        _seed(eng, ARM_B, a, [f"S{i}" for i in range(8)],   # 2 fewer
              realized_fn=lambda i: 0.01 * i, af_fn=lambda i: -0.05 * i)

    res = fl.score_forward_paired(arm_a=ARM_A, arm_b=ARM_B, min_cells=10)

    assert res["ok"] is True
    cov = res["coverage"]
    assert cov["arm_a_cells"] == 40 and cov["arm_b_cells"] == 32
    assert cov["shared_cells"] == 32
    assert cov["dropped_a_only"] == 8, "A-only cells must be dropped, and counted"
    assert cov["dropped_b_only"] == 0


def test_paired_reports_both_arms_the_diff_and_the_null_floor(eng):
    for a in ANCHORS:
        _seed(eng, ARM_A, a, [f"S{i}" for i in range(10)],
              realized_fn=lambda i: 0.01 * i, af_fn=lambda i: 0.05 * i)
        _seed(eng, ARM_B, a, [f"S{i}" for i in range(10)],
              realized_fn=lambda i: 0.01 * i, af_fn=lambda i: -0.05 * i)

    res = fl.score_forward_paired(arm_a=ARM_A, arm_b=ARM_B, min_cells=10, n_boot=60)

    assert set(res["orth_ic"]) == {"arm_a", "arm_b"}
    assert res["null_floor"] is not None, "the floor must be measured, not assumed"
    pd = res["paired_diff"]
    assert pd["point"] is not None
    assert pd["n_boot"] > 0 and pd["frac_gt_0"] is not None
    assert pd["p5"] <= pd["p50"] <= pd["p95"]
    # the readout rule travels with the result so a reader knows which estimator
    assert res["readout_rule"] == fl._MU_READOUT_RULE
    assert "not" in res["note"], "must not read as 'A is good'"


def test_paired_refuses_when_too_few_shared_cells(eng):
    """Below the floor the answer is 'we cannot tell', never a number."""
    _seed(eng, ARM_A, ANCHORS[0], ["S1", "S2"],
          realized_fn=lambda i: 0.01, af_fn=lambda i: 0.05)
    _seed(eng, ARM_B, ANCHORS[0], ["S1", "S2"],
          realized_fn=lambda i: 0.01, af_fn=lambda i: -0.05)

    res = fl.score_forward_paired(arm_a=ARM_A, arm_b=ARM_B, min_cells=20)
    assert res["note"] == "not_enough_shared_cells"
    assert "orth_ic" not in res
    assert res["coverage"]["shared_cells"] == 2


def test_paired_ignores_an_arm_with_no_overlap(eng):
    """Disjoint anchors mean nothing is comparable — that must not silently
    produce a confident-looking difference."""
    _seed(eng, ARM_A, "2024-01-31", [f"S{i}" for i in range(10)],
          realized_fn=lambda i: 0.01 * i, af_fn=lambda i: 0.05 * i)
    _seed(eng, ARM_B, "2024-06-30", [f"S{i}" for i in range(10)],
          realized_fn=lambda i: 0.01 * i, af_fn=lambda i: 0.05 * i)

    res = fl.score_forward_paired(arm_a=ARM_A, arm_b=ARM_B, min_cells=5)
    assert res["note"] == "not_enough_shared_cells"
    assert res["coverage"]["shared_cells"] == 0


def test_identical_arms_have_a_zero_paired_difference(eng):
    """Sanity anchor: the same signal on both sides must show no edge, and the
    bootstrap must straddle zero rather than manufacture significance."""
    for a in ANCHORS:
        for arm in (ARM_A, ARM_B):
            _seed(eng, arm, a, [f"S{i}" for i in range(10)],
                  realized_fn=lambda i: 0.01 * i, af_fn=lambda i: 0.05 * i)

    res = fl.score_forward_paired(arm_a=ARM_A, arm_b=ARM_B, min_cells=10, n_boot=60)
    assert res["paired_diff"]["point"] == pytest.approx(0.0, abs=1e-9)
    assert res["paired_diff"]["p5"] == pytest.approx(0.0, abs=1e-9)
    assert res["paired_diff"]["p95"] == pytest.approx(0.0, abs=1e-9)


# ---------------------------------------------------------------------------
# the single-arm scorer now publishes the floor too
# ---------------------------------------------------------------------------

def test_score_forward_publishes_the_null_floor_and_readout_rule(eng):
    for a in ANCHORS:
        _seed(eng, ARM_A, a, [f"S{i}" for i in range(20)],
              realized_fn=lambda i: 0.01 * i, af_fn=lambda i: 0.05 * i)

    res = fl.score_forward(model_version=ARM_A, min_names_per_anchor=15)

    assert res["ok"] is True
    assert "null_floor" in res, "every IC must be quotable against a measured floor"
    assert res["null_floor"]["control"] == "deterministic_hash"
    assert res["readout_rule"] == fl._MU_READOUT_RULE
    assert "seat_coverage" in res, "imputation stays visible"
