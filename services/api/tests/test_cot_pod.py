"""COT positioning pod v2 (breadth Tier-1 #1) — pure helpers, no DB. See app/evals/cot_pod.py."""
from app.evals import cot_pod as ctp


def test_cot_index_percentile_and_pit():
    # net-spec rising over time; current is the max -> percentile high; only dates <= known are used (PIT)
    s = {f"2020-{m:02d}-07": m / 100.0 for m in range(1, 13)}
    s["2020-12-31"] = 0.99                          # a FUTURE-of-known extreme that must be excluded
    ci = ctp._cot_index(s, "2020-11-30")
    assert ci is not None and 0.0 <= ci <= 1.0
    assert ci >= 0.9                                # latest<=known is the highest so far -> top of its own range


def test_cot_weights_extreme_only_fade_and_gross_one():
    mkt = {"@A": "MKT A", "@B": "MKT B"}
    # A: net-spec strongly rising, current = max -> COT-index ~1.0 (extreme long) ; B: flat -> ~0.5 (mid, excluded)
    nc = {"@A": {f"2019-{m:02d}-07": m for m in range(1, 13)} | {f"2020-{m:02d}-07": 12 + m for m in range(1, 13)},
          "@B": {f"2019-{m:02d}-07": 5 for m in range(1, 13)} | {f"2020-{m:02d}-07": 5 for m in range(1, 13)}}
    fret = {"@A": {f"2020-{m:02d}": 0.01 * ((m % 3) - 1) for m in range(1, 13)},
            "@B": {f"2020-{m:02d}": 0.01 * ((m % 2) - 0.5) for m in range(1, 13)}}
    w = ctp.cot_weights("2020-12", mkt, nc, fret)
    assert w, "weights produced"
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-9   # gross-normalized to 1
    assert w.get("@A", 0) < 0                                  # crowded-long extreme -> FADE -> short
    assert "@B" not in w                                       # mid market excluded (extreme-only)


def test_cot_weights_empty_on_no_extremes():
    # a market that never reaches an extreme -> no positions
    mkt = {"@A": "MKT A"}
    nc = {"@A": {f"2019-{m:02d}-07": 5 for m in range(1, 13)} | {f"2020-{m:02d}-07": 5 for m in range(1, 13)}}
    fret = {"@A": {f"2020-{m:02d}": 0.01 for m in range(1, 13)}}
    assert ctp.cot_weights("2020-12", mkt, nc, fret) == {}
