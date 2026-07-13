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


def test_leave_one_anchor_out_selects_on_train_and_scores_heldout():
    rows = []
    for anchor in ("2020-01-02", "2021-01-04", "2022-01-03"):
        for i, realized in enumerate((0.10, 0.20, 0.30), start=1):
            rows.append({
                "anchor": anchor,
                "sector": "Tech",
                "realized": realized,
                "analyst_proxy": float(i),
                "analyst_p_exceed": float(4 - i),
                "analyst_delta_final": 1.0,
            })
    sweep._prepare_component_zscores(rows, "analyst")

    res = sweep._leave_one_anchor_out(
        rows,
        [
            {"proxy": 1.0, "p_exceed": 0.0, "delta_final": 0.0},
            {"proxy": 0.0, "p_exceed": 1.0, "delta_final": 0.0},
        ],
        "analyst",
    )

    assert res["pooled_rank_ic"] == 1.0
    assert res["sign_test"]["positive"] == 3
    assert all(
        f["selected_weights"] == {
            "proxy": 1.0, "p_exceed": 0.0, "delta_final": 0.0}
        for f in res["folds"]
    )
