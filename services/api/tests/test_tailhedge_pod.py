"""Long-vol tail-hedge pod — pure signal helpers, no DB. See app/evals/tailhedge_pod.py."""
from app.evals import tailhedge_pod as tp


def test_tail_weight_long_only_and_scaled():
    # at/below the MA -> flat (no bleed); above -> scaled up to full at THRESH
    assert tp.tail_weight(15.0, 15.0) == 0.0                 # VIX == MA -> flat
    assert tp.tail_weight(12.0, 15.0) == 0.0                 # VIX below MA -> flat (never negative)
    assert abs(tp.tail_weight(15.0 * 1.10, 15.0, thresh=0.20) - 0.5) < 1e-9   # 10% above, thresh 20% -> 0.5
    assert tp.tail_weight(15.0 * 1.30, 15.0, thresh=0.20) == 1.0              # 30% above -> clipped to full
    assert tp.tail_weight(50.0, 20.0) == 1.0                 # deep stress -> full long vol


def test_tail_weight_guards():
    assert tp.tail_weight(20.0, 0.0) == 0.0
    assert tp.tail_weight(20.0, None) == 0.0


def test_vix_ma_series_trailing_pit():
    vix = {f"2020-{m:02d}": 10.0 + m for m in range(1, 13)}   # 11..22
    ma = tp._vix_ma_series(vix, window=6)
    # last month's MA = mean of the last 6 (months 7..12 -> 17..22) = 19.5
    assert abs(ma["2020-12"] - 19.5) < 1e-9
    # early months use a shorter (>= window//2) trailing window
    assert "2020-03" in ma


def test_maxdd():
    assert tp._maxdd([0.1, 0.1, 0.1]) == 0.0                  # monotone up -> no drawdown
    dd = tp._maxdd([0.5, -0.5, -0.5])
    assert dd < 0                                             # a real drawdown is negative


def test_overlay_test_reduces_drawdown_when_negatively_correlated():
    # a hedge that pays exactly when the base crashes should shrink the drawdown
    base = [0.02, 0.02, -0.20, 0.02, 0.02, -0.20] * 6        # periodic crashes
    tail = [-0.01, -0.01, 0.60, -0.01, -0.01, 0.60] * 6      # spikes on the crash months
    ov = tp._overlay_test(tail, base, alloc=0.10)
    assert ov["ok"]
    assert ov["overlay_maxdd"] > ov["base_maxdd"], "overlay drawdown is shallower (less negative)"
    assert ov["maxdd_reduction"] > 0
