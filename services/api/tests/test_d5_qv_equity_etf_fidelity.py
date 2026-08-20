from __future__ import annotations

import json

import pytest

from app.fund_policy.d5_qv_equity_etf_fidelity import (
    PRODUCTS, combine_snapshots, factor_fidelity, parse_holdings, parse_product,
    score_qv_universe,
)


def test_product_requires_exact_dutch_catalogue_identity():
    expected = PRODUCTS["US_QUALITY"]
    payload = {str(expected["product_id"]): {
        "isin": expected["isin"], "fundName": expected["name"], "domicile": "Ireland",
        "ter": {"r": expected["ter_percent"]}, "inceptionDate": {"r": 20161013},
        "totalNetAssets": {"r": 100.0}, "productPageUrl": "/nl/product",
    }}
    assert parse_product(payload, expected)["official_dutch_catalogue_presence"] is True
    payload[str(expected["product_id"])]["isin"] = "wrong"
    with pytest.raises(ValueError, match="identity"):
        parse_product(payload, expected)


def _holdings_body(expected):
    points = {
        "asOfDate": {"value": 20260817}, "ticker": {"value": ["AAA", "BBB"]},
        "isin": {"value": ["US0000000001", "US0000000002"]},
        "issueName": {"value": ["A", "B"]}, "holdingPercent": {"value": [50.0, 50.0]},
        "countryOfRisk": {"value": ["United States", "United States"]},
        "sectorName": {"value": ["Tech", "Health"]}, "assetClass": {"value": ["Equity", "Equity"]},
    }
    return json.dumps({
        "productId": expected["product_id"], "fundName": expected["name"],
        "componentsByNameMap": {"holdings": {"containersByNameMap": {"all": {"dataPointsByNameMap": points}}}},
    }).encode()


def test_holdings_parse_basket_and_fidelity_are_outcome_free():
    expected = PRODUCTS["US_QUALITY"]
    snapshot = parse_holdings(_holdings_body(expected), "US_QUALITY", expected)
    basket = combine_snapshots("PAIR", snapshot, snapshot)
    scores = {
        "AAA": {"qv_score": 1.0, "value_score": 0.5, "quality_score": 1.5},
        "BBB": {"qv_score": -1.0, "value_score": -0.5, "quality_score": -1.5},
        "CCC": {"qv_score": 0.0, "value_score": 0.0, "quality_score": 0.0},
    }
    result = factor_fidelity(basket, scores)
    assert result["mapped_us_weight_percent"] == pytest.approx(100)
    assert result["weighted_scores_on_mapped_us_subset"]["qv_score"] == pytest.approx(0)


def test_qv_scoring_requires_two_components_each():
    rows = [
        {"ticker": f"T{i}", "value_components": {"a": i, "b": i + 1},
         "quality_components": {"c": 2 * i, "d": 2 * i + 1}}
        for i in range(12)
    ]
    scores = score_qv_universe(rows)
    assert len(scores) == 12
    assert scores["T11"]["qv_score"] > scores["T0"]["qv_score"]
