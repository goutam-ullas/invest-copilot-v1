from app.engines.expectations import value_chain_taxonomy as tax


def test_map_segment_semiconductor_has_value_chain_profile():
    mapped = tax.map_segment("Compute and Networking GPU", "Information Technology")

    assert mapped["industry"] == "Semiconductors"
    assert mapped["value_chain_role"] == "producer"
    assert mapped["confidence"] > 0.8
    assert mapped["exposure"]["capex_cycle"] >= 0.9
    assert "hyperscaler_capex" in mapped["profile"]["kpis"]


def test_macro_brief_exposes_channel_pressure():
    brief = tax.macro_brief_from_gate(
        "2022-01-03", {"gate": 0.75}, region="us")

    assert brief["state"] == "stress"
    assert brief["channel_pressure"]["duration"] == 0.75
    assert brief["channel_pressure"]["inflation_beneficiary"] < 0
