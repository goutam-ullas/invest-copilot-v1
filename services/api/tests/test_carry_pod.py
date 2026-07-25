"""Carry/curve pod signal — pure, no DB. See app/evals/carry_pod.py."""
from app.evals import carry_pod as cp


def test_carry_weight_steep_long():
    assert cp.carry_weight(1.5) == 1.0          # steep -> full long duration
    assert cp.carry_weight(3.0) == 1.0          # clipped
    assert abs(cp.carry_weight(0.75) - 0.5) < 1e-9


def test_carry_weight_inverted_short():
    assert cp.carry_weight(-1.5) == -1.0        # inverted -> full short duration
    assert cp.carry_weight(-3.0) == -1.0
    assert abs(cp.carry_weight(-0.75) - (-0.5)) < 1e-9


def test_carry_weight_flat_zero():
    assert cp.carry_weight(0.0) == 0.0


def _months(n=24, start=2020):
    out, y, m = [], start, 1
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        m += 1
        if m == 13:
            m = 1; y += 1
    return out


def test_xasset_weights_long_short_gross_net():
    ms = _months()
    # TLT carry RISING (current well above its history -> long); UUP carry FALLING (below -> short); HYG flat
    tlt = {ym: float(i) for i, ym in enumerate(ms)}          # increasing
    uup = {ym: float(len(ms) - i) for i, ym in enumerate(ms)}  # decreasing
    hyg = {ym: 5.0 for ym in ms}                              # flat
    proxies = {"TLT": tlt, "HYG": hyg, "UUP": uup}
    w = cp.xasset_weights("2022-01", proxies)                # score just past the history
    assert w, "weights produced"
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-9, "gross-normalized to 1"
    assert abs(sum(w.values())) < 1e-9, "cross-sectionally demeaned -> net ~0"
    assert w["TLT"] > 0 > w["UUP"], "rising-carry asset long, falling-carry asset short"


def test_xasset_weights_too_few_assets():
    assert cp.xasset_weights("2022-01", {"TLT": {"2021-12": 1.0}}) == {}
