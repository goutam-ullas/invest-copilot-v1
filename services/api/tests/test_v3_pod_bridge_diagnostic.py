from app.evals import v3_pod_bridge_diagnostic as diag


def test_anchor_transforms_and_blend_score():
    rows = [
        {"anchor": "2022-01-03", "symbol": "A", "sector": "Tech",
         "pod_proxy": 3.0, "notch_proxy": 2.0, "iter_proxy": 1.0,
         "pod_p_exceed": 0.1, "notch_p_exceed": 0.0, "iter_p_exceed": 0.0,
         "pod_regime_gate": 2.0, "realized_180": 0.3},
        {"anchor": "2022-01-03", "symbol": "B", "sector": "Tech",
         "pod_proxy": 2.0, "notch_proxy": 1.0, "iter_proxy": 0.0,
         "pod_p_exceed": 0.0, "notch_p_exceed": 0.0, "iter_p_exceed": 0.0,
         "pod_regime_gate": 1.0, "realized_180": 0.2},
        {"anchor": "2022-01-03", "symbol": "C", "sector": "Energy",
         "pod_proxy": 1.0, "notch_proxy": 0.0, "iter_proxy": -1.0,
         "pod_p_exceed": -0.1, "notch_p_exceed": 0.0, "iter_p_exceed": 0.0,
         "pod_regime_gate": 0.0, "realized_180": 0.1},
    ]

    diag._attach_anchor_transforms(rows)
    score = diag._score(rows, "blend_pod_notch_50", 180)

    assert all(r.get("blend_pod_notch_50") is not None for r in rows)
    assert score["pooled_rank_ic"] == 1.0
