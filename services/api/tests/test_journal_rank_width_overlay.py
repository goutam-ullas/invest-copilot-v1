from app.evals import journal_rank_width_overlay as jrw


def test_parse_bridge_map():
    out = jrw._parse_bridge_map("180:notch_p_exceed:0.20,365:notch_proxy:0.20")

    assert out == {
        180: ("notch_p_exceed", 0.20),
        365: ("notch_proxy", 0.20),
    }


def test_payload_marks_ship_dark_and_horizon_specific_bridge():
    payload = jrw._payload(
        source_q={"p10": 80, "p50": 100, "p90": 140},
        bridged_q={"p10": 85, "p50": 105, "p90": 150},
        horizon=180,
        source_contract_hash="pod_hash",
        signal="notch_p_exceed",
        lam=0.20,
        width_mult=0.75,
    )

    assert payload["quantiles"]["p50"] == 105
    assert payload["basis"] == "ship_dark_rank_width_bridge"
    assert payload["bridge"]["center_signal"] == "notch_p_exceed"
    assert payload["bridge"]["center_lambda"] == 0.20
    assert payload["bridge"]["width_mult"] == 0.75
    assert payload["ship_dark"] is True
    assert payload["does_not_affect_price"] is True


def test_bridged_by_symbol_uses_rank_center_plus_width():
    rows = [
        {
            "symbol": "A",
            "anchor": "2021-01-04",
            "notch_p_exceed": 1.0,
            "notch": {
                "spot_at_anchor": 100,
                "upside_pct": 0.0,
                "fair_value": {"p10": 80, "p50": 100, "p90": 120},
            },
        },
        {
            "symbol": "B",
            "anchor": "2021-01-04",
            "notch_p_exceed": -1.0,
            "notch": {
                "spot_at_anchor": 100,
                "upside_pct": 0.0,
                "fair_value": {"p10": 80, "p50": 100, "p90": 120},
            },
        },
    ]

    out = jrw._bridged_by_symbol(
        rows, signal="notch_p_exceed", lam=0.20, width_mult=0.75)

    assert set(out) == {"A", "B"}
    assert out["A"]["fair_value"]["p50"] > 100
    assert out["A"]["fair_value"]["p90"] - out["A"]["fair_value"]["p10"] == 30
