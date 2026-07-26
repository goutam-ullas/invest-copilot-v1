"""Universe-breadth composite scoring — pure, no DB. See app/evals/universe_breadth.py."""
from app.evals import universe_breadth as ub


def _row(t, sec, mom, roe, gm, ey, mcap):
    return {"ticker": t, "sector": sec, "mom": mom, "roe": roe, "gm": gm,
            "val": {"earn_yield": ey}, "mcap": mcap, "realized": 0.0}


def test_composite_ranks_value_quality_momentum():
    # one sector, 6 names; T5 is best on all three legs, T0 worst
    rows = [_row(f"T{i}", "Tech", mom=i / 10, roe=i / 10, gm=i / 10, ey=i / 10, mcap=1e9)
            for i in range(6)]
    sc = ub._composite_scores(rows)
    assert set(sc) == {f"T{i}" for i in range(6)}
    assert sc["T5"] > sc["T3"] > sc["T0"], "monotone in the combined value/quality/momentum rank"
    # within-sector z -> composite ~ centered
    assert abs(sum(sc.values())) < 1e-6


def test_composite_drops_thin_sector():
    rows = [_row(f"T{i}", "Tech", i / 10, i / 10, i / 10, i / 10, 1e9) for i in range(6)]
    rows += [_row("E0", "Energy", 0.1, 0.1, 0.1, 0.1, 1e9)]   # 1-name sector -> dropped (<5)
    sc = ub._composite_scores(rows)
    assert "E0" not in sc
    assert len([k for k in sc if k.startswith("T")]) == 6


def test_composite_partial_legs():
    # names with only momentum (no fundamentals) still score off the available leg
    rows = [{"ticker": f"T{i}", "sector": "Tech", "mom": i / 10, "roe": None, "gm": None,
             "val": {}, "mcap": 1e9, "realized": 0.0} for i in range(6)]
    sc = ub._composite_scores(rows)
    assert sc and sc["T5"] > sc["T0"], "momentum-only still ranks"
