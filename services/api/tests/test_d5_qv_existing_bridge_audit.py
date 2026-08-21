from __future__ import annotations

import pytest

from app.fund_policy.d5_qv_existing_bridge_audit import (
    build_assessment, summarize_provider_response,
)


def _probes():
    rows = []
    for symbol in ("BMW.DE", "7203.T"):
        rows.append({
            **summarize_provider_response(200, [{"symbol": symbol}], b"profile"),
            "symbol": symbol, "endpoint": "profile",
        })
        for endpoint in ("eod", "splits", "dividends"):
            rows.append({
                **summarize_provider_response(402, None, b"restricted"),
                "symbol": symbol, "endpoint": endpoint,
            })
    return rows


def test_provider_summary_retains_shape_not_values():
    result = summarize_provider_response(200, [{"symbol": "BMW.DE", "price": 100}], b"x")
    assert result["field_names"] == ["price", "symbol"]
    assert result["row_count"] == 1
    assert result["economic_values_retained"] is False


def test_owned_us_only_and_fmp_entitlement_build_closed_result():
    payload = build_assessment(
        [{"region": "us", "source": "polygon", "rows": 10, "symbols": 2}],
        [{"exchange": "XNAS", "securities": 2, "active": 1, "delisted": 1}],
        _probes(),
    )
    assert payload["decision"]["existing_owned_bridge_sufficient"] is False
    assert payload["authority"]["trades"] is False


def test_non_us_owned_coverage_or_unexpected_entitlement_requires_review():
    with pytest.raises(ValueError, match="region boundary"):
        build_assessment(
            [{"region": "eu", "source": "x", "rows": 1, "symbols": 1}],
            [{"exchange": "XNAS", "securities": 1}], _probes(),
        )
    probes = _probes()
    probes[1]["provider_or_entitlement_error"] = False
    with pytest.raises(ValueError, match="unexpected"):
        build_assessment(
            [{"region": "us", "source": "x", "rows": 1, "symbols": 1}],
            [{"exchange": "XNAS", "securities": 1}], probes,
        )
