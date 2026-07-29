"""Overnight-premium pod — pure helpers, no DB. See app/evals/overnight_pod.py."""
from app.evals import overnight_pod as op


def test_z_centers_and_scales():
    z = op._z({"a": 1.0, "b": 2.0, "c": 3.0})
    assert abs(sum(z.values())) < 1e-9, "z-scores sum to ~0"
    assert z["c"] > z["b"] > z["a"], "monotone"


def test_z_too_few():
    assert op._z({"a": 1.0}) == {}


def test_overnight_intraday_decomposition_identity():
    # openadj = open * (closeadj/close); (1+overnight)*(1+intraday) == closeadj[t]/closeadj[t-1]
    o1, c1, ca1 = 102.0, 105.0, 105.0     # no adjustment day (ca==c)
    ca0 = 100.0
    adj1 = ca1 / c1
    oadj1 = o1 * adj1
    overnight = oadj1 / ca0 - 1.0
    intraday = ca1 / oadj1 - 1.0
    assert abs((1 + overnight) * (1 + intraday) - ca1 / ca0) < 1e-12, "overnight+intraday compounds to close-to-close"


def test_overnight_decomposition_with_split_adjustment():
    # a 2:1 split day: close raw 50, closeadj 100 (prior close 100). open raw 51 -> openadj 102.
    o1, c1, ca1 = 51.0, 50.0, 100.0
    ca0 = 98.0
    adj1 = ca1 / c1                    # 2.0
    oadj1 = o1 * adj1                  # 102.0
    overnight = oadj1 / ca0 - 1.0      # 102/98 - 1
    assert overnight > 0
    assert abs((1 + overnight) * (1 + (ca1 / oadj1 - 1.0)) - ca1 / ca0) < 1e-12
