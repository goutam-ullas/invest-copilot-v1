from app.evals import bridge_overlay_portfolio as port


def test_bucket_spread_orders_top_minus_bottom():
    rows = [
        {"symbol": "A", "sector": "Tech", "realized": -0.1, "sig": 1},
        {"symbol": "B", "sector": "Tech", "realized": 0.0, "sig": 2},
        {"symbol": "C", "sector": "Tech", "realized": 0.2, "sig": 3},
        {"symbol": "D", "sector": "Tech", "realized": 0.4, "sig": 4},
        {"symbol": "E", "sector": "Tech", "realized": 0.8, "sig": 5},
    ]
    out = port._bucket_spread(rows, "sig", q=0.2)
    assert out["n_each"] == 1
    assert out["long_short_spread"] == 0.9


def test_sector_neutral_bucket_selects_within_sector():
    rows = []
    for sec in ("Tech", "Energy"):
        for i in range(5):
            rows.append({
                "symbol": f"{sec}{i}", "sector": sec, "sig": i,
                "realized": float(i),
            })
    out = port._sector_neutral_bucket_spread(rows, "sig", q=0.2)
    assert out["n_top"] == 2
    assert out["n_bottom"] == 2
    assert out["long_short_spread"] == 4.0
