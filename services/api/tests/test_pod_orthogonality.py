"""ensemble_scores_plus (6-seat 1/N variant) invariants + pod_admission directional corr gate. Pure, no DB.
See app/evals/forward_ledger.py (ensemble_scores_plus) + app/evals/combined_book.py (pod_admission)."""
from app.evals import forward_ledger as fl
from app.evals import combined_book as cb


def _rows(n=6):
    """Minimal ledger-shaped rows with distinct component values so within-anchor z-scores are non-degenerate."""
    out = []
    for i in range(n):
        out.append({
            "symbol": f"S{i}", "value": i * 1.0, "quality": (n - i) * 1.0, "momentum": i * 0.5,
            "assumption_value_gap": i * 0.3, "beat_logodds": (i % 3) * 1.0,
            "bull_case_gap": i * 0.2, "bear_case_gap": (n - i) * 0.1,
            "dcf_sensitivity_span": i * 0.4, "sellside_revision_momentum": (i % 2) * 1.0,
            "llm_holistic_read": i * 0.1,
        })
    return out


def test_plus_constant_extra_is_five_sixths_scaling():
    # a CONSTANT extra signal -> z(extra)=0 -> 6-seat = 5-seat * 5/6 for every name (rank-preserving, no new info)
    rows5 = _rows()
    ens5 = fl.ensemble_scores(rows5, annotate=True)
    rows6 = _rows()
    for g in rows6:
        g["_extra"] = 1.0                      # constant
    ens6 = fl.ensemble_scores_plus(rows6, "_extra")
    for s in ens5:
        assert abs(ens6[s] - ens5[s] * 5.0 / 6.0) < 1e-9, "constant extra just rescales by 5/6, adds no ranking"


def test_plus_extra_shifts_ranking_toward_high_extra():
    rows = _rows()
    for i, g in enumerate(rows):
        g["_extra"] = float(i)                 # monotone in i
    ens5 = fl.ensemble_scores([dict(g) for g in rows], annotate=True)
    ens6 = fl.ensemble_scores_plus(rows, "_extra")
    # the highest-extra name (S5) should gain 6-seat score RELATIVE to the lowest-extra (S0) vs the 5-seat gap
    d5 = ens5["S5"] - ens5["S0"]
    d6 = ens6["S5"] - ens6["S0"]
    assert d6 > d5 * 5.0 / 6.0, "adding a seat that ranks S5>S0 widens their 6-seat gap beyond the pure rescale"


def test_plus_is_pure_1n_sixth_weight():
    # the extra seat enters at EXACTLY 1/6: 6*plus - 5*ens == z(extra) per name (no fitted weights)
    from app.evals import alpha_phase_a as pa
    rows = _rows()
    for i, g in enumerate(rows):
        g["_extra"] = float(i * i)
    ens5 = fl.ensemble_scores([dict(g) for g in rows], annotate=True)
    ens6 = fl.ensemble_scores_plus(rows, "_extra")
    zextra = pa._z([float(i * i) for i in range(len(rows))])
    for i, g in enumerate(rows):
        s = g["symbol"]
        assert abs(6.0 * ens6[s] - 5.0 * ens5[s] - zextra[i]) < 1e-9, "extra seat weight is exactly 1/6"


def test_admission_directional_corr_gate():
    # HIGH POSITIVE corr -> reject (re-bets the book), even with alpha
    assert cb.pod_admission(corr_to_book=0.635, standalone_sharpe=0.5)["admit"] is False
    # strong NEGATIVE corr + alpha -> ADMIT (diversifier with edge)
    assert cb.pod_admission(corr_to_book=-0.6, standalone_sharpe=0.5)["admit"] is True
    # strong NEGATIVE corr but NO edge (losing book, not a hedge) -> reject on edge, not on corr
    assert cb.pod_admission(corr_to_book=-0.598, standalone_sharpe=-0.27)["admit"] is False
    # mildly negative + crisis hedge -> ADMIT (rotation/trend case, unchanged)
    assert cb.pod_admission(corr_to_book=-0.16, standalone_sharpe=0.1, crisis_hedge=True)["admit"] is True
