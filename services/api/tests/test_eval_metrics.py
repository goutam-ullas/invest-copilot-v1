from app.evals.analyst_eval import rank_stability


def test_rank_stability_overlap_and_delta():
    prev = [
        {"symbol": "AAA", "rank": 1},
        {"symbol": "BBB", "rank": 2},
    ]
    cur = [
        {"symbol": "AAA", "rank": 2},
        {"symbol": "BBB", "rank": 1},
        {"symbol": "CCC", "rank": 3},
    ]
    out = rank_stability(prev, cur)
    assert out["overlap"] == 2
    assert out["avg_abs_rank_delta"] == 1.0
