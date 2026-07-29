"""Futures TSMOM pod — pure helpers, no DB. See app/evals/futures_pod.py."""
from app.evals import futures_pod as fp


def test_shift():
    assert fp._shift("2020-01", -1) == "2019-12"
    assert fp._shift("2020-01", -13) == "2018-12"
    assert fp._shift("2020-12", 1) == "2021-01"


def test_futures_weights_directional_gross_net():
    # @CL uptrend (long), @GC downtrend (short); flat vols
    months = [f"2020-{m:02d}" for m in range(1, 13)] + [f"2021-{m:02d}" for m in range(1, 13)]
    closes = {s: {} for s in fp.CONTRACTS}
    rets = {s: {} for s in fp.CONTRACTS}
    for i, ym in enumerate(months):
        closes["@CL"][ym] = 50.0 + i          # rising -> long
        closes["@GC"][ym] = 2000.0 - i * 5    # falling -> short
        rets["@CL"][ym] = 0.02 + 0.01 * ((i % 3) - 1)   # varying -> nonzero trailing vol
        rets["@GC"][ym] = -0.02 + 0.01 * ((i % 2) - 0.5)
    w = fp.futures_weights("2021-06", closes, rets)
    assert w, "weights produced"
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-9, "gross-normalized to 1"
    assert w.get("@CL", 0) > 0 and w.get("@GC", 0) < 0, "long uptrend, short downtrend (directional TSMOM)"
