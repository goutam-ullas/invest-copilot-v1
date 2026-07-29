"""COT positioning pod v2 (breadth Tier-1 #1) — pure helpers, no DB. See app/evals/cot_pod.py."""
from datetime import date, timedelta

from app.evals import cot_pod as ctp


def _fridays(n: int, start: date = date(2019, 1, 4)) -> list[str]:
    """`n` consecutive WEEKLY report dates (the real CFTC COT cadence) as ISO strings.

    `_cot_index` requires >=52 trailing weekly points before it will score (a weekly
    COT-index needs ~1yr of history), so these fixtures build a year+ of weekly
    observations rather than a handful of months.
    """
    return [(start + timedelta(weeks=i)).isoformat() for i in range(n)]


def test_cot_index_percentile_and_pit():
    # net-spec rising every week; current is the max -> percentile high; only dates <= known are used (PIT)
    fris = _fridays(60)
    s = {d: float(i) for i, d in enumerate(fris)}   # strictly rising net-spec
    known = fris[54]                                # 55 weekly points <= known (>= 52 required)
    s[fris[59]] = 10_000.0                          # a FUTURE-of-known extreme that must be excluded
    ci = ctp._cot_index(s, known)
    assert ci is not None and 0.0 <= ci <= 1.0
    assert ci >= 0.9                                # latest<=known is the highest so far -> top of its own range


def test_cot_weights_extreme_only_fade_and_gross_one():
    fris = _fridays(60)
    mkt = {"@A": "MKT A", "@B": "MKT B"}
    # A: net-spec rising every week, current = max -> COT-index ~1.0 (extreme long)
    # B: net-spec ends mid-range -> COT-index ~0.5 (not crowded -> excluded, extreme-only)
    b = {d: float(i) for i, d in enumerate(fris)}
    b[fris[-1]] = 29.0                              # current sits in the middle of its own trailing range
    nc = {"@A": {d: float(i) for i, d in enumerate(fris)}, "@B": b}
    fret = {"@A": {f"2019-{m:02d}": 0.01 * ((m % 3) - 1) for m in range(1, 13)}
                  | {f"2020-{m:02d}": 0.01 * ((m % 3) - 1) for m in range(1, 4)},
            "@B": {f"2019-{m:02d}": 0.01 for m in range(1, 13)}}
    w = ctp.cot_weights("2020-03", mkt, nc, fret)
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
