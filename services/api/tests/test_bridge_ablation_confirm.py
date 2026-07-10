from app.evals import bridge_ablation_confirm as ba


def test_summarize_ranks_incremental_signal_by_anchor():
    rows = [
        {"anchor": "2020-01-02", "symbol": "A", "realized": 0.10,
         "analyst_delta_final": 0.01},
        {"anchor": "2020-01-02", "symbol": "B", "realized": 0.20,
         "analyst_delta_final": 0.02},
        {"anchor": "2021-01-04", "symbol": "A", "realized": 0.30,
         "analyst_delta_final": 0.03},
        {"anchor": "2021-01-04", "symbol": "B", "realized": 0.10,
         "analyst_delta_final": 0.01},
    ]

    out = ba._summarize(rows, ["analyst_delta_final"])

    assert out["n_cells"] == 4
    assert out["pooled_rank_ic"]["analyst_delta_final"] == 1.0
    assert out["sign_test_positive_ic"]["analyst_delta_final"]["positive"] == 2


def test_p_exceed_score_centers_driver_probabilities():
    assert ba._p_exceed_score({"growth_y1": 0.60, "margin": 0.40}) == 0.0
    assert ba._p_exceed_score({}) is None
