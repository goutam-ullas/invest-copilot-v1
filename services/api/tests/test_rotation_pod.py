"""Sector-rotation pod signal + weights + the combined-book pod-admission gate — pure, no DB.
See app/evals/rotation_pod.py + combined_book.pod_admission."""
from app.evals import rotation_pod as rp
from app.evals import combined_book as cb


def test_prev_ym():
    assert rp._prev_ym("2026-01", 1) == "2025-12"
    assert rp._prev_ym("2026-03", 3) == "2025-12"
    assert rp._prev_ym("2026-07", 12) == "2025-07"


def test_rotation_weights_long_short():
    scores = {f"E{i}": float(i) for i in range(8)}       # E7 highest .. E0 lowest
    w = rp._rotation_weights(scores, top_k=3)
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-9, "gross exposure 1"
    assert abs(sum(w.values())) < 1e-9, "dollar-neutral"
    assert all(w[e] > 0 for e in ("E5", "E6", "E7")), "top-3 long"
    assert all(w[e] < 0 for e in ("E0", "E1", "E2")), "bottom-3 short"
    assert "E3" not in w and "E4" not in w, "middle sectors excluded"


def test_rotation_weights_too_few_sectors():
    assert rp._rotation_weights({"A": 1.0, "B": 2.0}, top_k=3) == {}


def test_sector_scores_ranks_by_momentum_and_base_rate():
    months = [f"2024-{m:02d}" for m in range(1, 13)] + [f"2025-{m:02d}" for m in range(1, 13)]
    labels = {m: "R" for m in months}                    # single regime
    mret = {f"E{i}": {m: i * 0.01 for m in months} for i in range(8)}  # higher i => higher momentum + base rate
    sc = rp.sector_scores("2025-12", mret, {f"E{i}": f"S{i}" for i in range(8)}, labels)
    assert sc, "scores produced"
    assert sc["E7"] > sc["E0"], "the higher-return sector ranks above the lower"


def test_sector_scores_too_few_history():
    assert rp.sector_scores("2025-12", {"A": {"2025-11": 0.01}}, {"A": "S"}, {"2025-11": "R"}) == {}


def test_pod_admission_rule():
    # rotation-like: low/negative corr + crisis hedge -> ADMIT
    assert cb.pod_admission(corr_to_book=-0.16, standalone_sharpe=0.10, crisis_hedge=True)["admit"] is True
    # event/PEAD-like: low corr but ~zero alpha, not a hedge -> REJECT (dilutes)
    assert cb.pod_admission(corr_to_book=0.04, standalone_sharpe=0.0, crisis_hedge=False)["admit"] is False
    # too correlated even with alpha -> REJECT (not a diversifier)
    assert cb.pod_admission(corr_to_book=0.6, standalone_sharpe=0.5, crisis_hedge=False)["admit"] is False
    # low corr + real standalone alpha -> ADMIT
    assert cb.pod_admission(corr_to_book=0.1, standalone_sharpe=0.5, crisis_hedge=False)["admit"] is True
