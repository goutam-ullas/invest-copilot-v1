from app.evals import substrate_overlay_validation as val


def test_score_orders_signal_against_realized():
    rows = [
        {"anchor": "2020-01-02", "sector": "Tech",
         "raw_proxy": 1.0, "realized_180": 0.1},
        {"anchor": "2020-01-02", "sector": "Tech",
         "raw_proxy": 2.0, "realized_180": 0.2},
        {"anchor": "2020-01-02", "sector": "Energy",
         "raw_proxy": 3.0, "realized_180": 0.3},
    ]

    score = val._score(rows, "raw_proxy", 180)

    assert score["pooled_rank_ic"] == 1.0
    assert score["sign_test"]["positive"] == 1
