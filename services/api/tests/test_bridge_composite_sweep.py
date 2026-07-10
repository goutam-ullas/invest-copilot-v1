from app.evals import bridge_composite_sweep as sweep


def test_weight_grid_is_convex_and_includes_preferred_shape():
    weights = sweep._weight_grid(0.05)

    assert {"proxy": 0.45, "p_exceed": 0.35, "delta_final": 0.2} in weights
    assert all(abs(sum(w.values()) - 1.0) < 1e-9 for w in weights)
    assert all(all(v >= 0 for v in w.values()) for w in weights)


def test_composite_scores_z_components_within_anchor():
    rows = [
        {"anchor": "2020-01-02", "sector": "Tech", "realized": 0.10,
         "analyst_proxy": 1.0, "analyst_p_exceed": 0.51,
         "analyst_delta_final": 0.01},
        {"anchor": "2020-01-02", "sector": "Tech", "realized": 0.20,
         "analyst_proxy": 2.0, "analyst_p_exceed": 0.52,
         "analyst_delta_final": 0.02},
        {"anchor": "2020-01-02", "sector": "Tech", "realized": 0.30,
         "analyst_proxy": 3.0, "analyst_p_exceed": 0.53,
         "analyst_delta_final": 0.03},
    ]
    sweep._zscore_rows(
        rows,
        ("analyst_proxy", "analyst_p_exceed", "analyst_delta_final"),
    )
    sweep._score_composite(
        rows,
        {"proxy": 0.45, "p_exceed": 0.35, "delta_final": 0.20},
        "analyst",
        "score",
    )

    assert sweep._rank_ic(rows, "score") == 1.0
