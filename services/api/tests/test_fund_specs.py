"""Fund registry + fund_scores (seat-subset style mandates) — pure, no DB.
See app/evals/fund_specs.py + forward_ledger.fund_scores."""
import random

from app.evals import forward_ledger as fl
from app.evals import fund_specs as fs

_COLS = ["value", "quality", "momentum", "assumption_value_gap", "beat_logodds", "bull_case_gap", "bear_case_gap",
         "dcf_sensitivity_span", "sellside_revision_momentum", "llm_holistic_read", "macro_regime_tilt"]


def _mk(n, seed=0):
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        d = {"symbol": f"S{i}"}
        for c in _COLS:
            d[c] = round(rnd.uniform(-2, 2), 4)
        rows.append(d)
    return rows


def test_registry_integrity():
    labels = [f.label for f in fs.FUNDS]
    assert len(labels) == len(set(labels)), "fund labels unique"
    for f in fs.FUNDS:
        assert f.shape in ("ls", "long_only")
        assert set(f.seats) <= set(fs.SEATS), "seats are a subset of the 5 canonical seats"
        assert fs.get_fund(f.label) is f
    assert {f.label for f in fs.FUNDS} == {"neutral_ls", "balanced_lo", "growth_lo", "defensive_lo"}


def test_all_seat_fund_equals_ensemble():
    rows = _mk(20, seed=1)
    ens = fl.ensemble_scores([dict(r) for r in rows])
    for label in ("neutral_ls", "balanced_lo"):  # both use all 5 seats
        sc = fl.fund_scores([dict(r) for r in rows], fs.get_fund(label))
        assert max(abs(sc[s] - ens[s]) for s in ens) < 1e-12, f"{label} must equal the equal-weight ensemble"


def test_growth_is_mean_of_mom_and_fwd_seats():
    rows = _mk(18, seed=2)
    ann = [dict(r) for r in rows]
    fl.ensemble_scores(ann)  # annotate _seat_*
    sc = fl.fund_scores([dict(r) for r in rows], fs.get_fund("growth_lo"))
    for i, g in enumerate(ann):
        expected = (g["_seat_mom"] + g["_seat_fwd"]) / 2.0
        assert abs(sc[f"S{i}"] - expected) < 1e-9


def test_defensive_uses_qv_seat_plus_layer_a():
    rows = _mk(16, seed=3)
    ann = [dict(r) for r in rows]
    fl.ensemble_scores(ann)
    from app.evals import alpha_phase_a as pa
    la_z = pa._z([g.get("macro_regime_tilt") or 0.0 for g in ann])
    sc = fl.fund_scores([dict(r) for r in rows], fs.get_fund("defensive_lo"))
    for i, g in enumerate(ann):
        expected = (g["_seat_qv"] + la_z[i]) / 2.0
        assert abs(sc[f"S{i}"] - expected) < 1e-9


def test_subset_funds_differ_from_ensemble():
    rows = _mk(20, seed=4)
    ens = fl.ensemble_scores([dict(r) for r in rows])
    for label in ("growth_lo", "defensive_lo"):
        sc = fl.fund_scores([dict(r) for r in rows], fs.get_fund(label))
        assert any(abs(sc[s] - ens[s]) > 1e-6 for s in ens), f"{label} should differ from the full ensemble"


def test_empty_and_missing():
    assert fl.fund_scores([], fs.FUNDS[0]) == {}
