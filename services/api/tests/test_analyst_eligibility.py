from app.engines.analyst_modules.eligibility import classify_symbol_eligibility, assess_data_readiness


def test_classify_symbol_excludes_non_operating_vehicle():
    row = {
        "symbol": "USO",
        "name": "United States Oil Fund LP",
        "market_cap": 3_000_000_000,
        "price": 75.0,
        "dollar_vol_90d": 50_000_000,
    }
    out = classify_symbol_eligibility(
        row,
        min_market_cap=500_000_000,
        min_price=5.0,
        min_dollar_vol_90d=5_000_000,
    )
    assert out["eligible"] is False
    assert out["reason"] == "non_operating_or_fund_vehicle"


def test_classify_symbol_keeps_operating_company():
    row = {
        "symbol": "AAPL",
        "name": "Apple Inc.",
        "market_cap": 2_500_000_000_000,
        "price": 220.0,
        "dollar_vol_90d": 500_000_000,
    }
    out = classify_symbol_eligibility(
        row,
        min_market_cap=500_000_000,
        min_price=5.0,
        min_dollar_vol_90d=5_000_000,
    )
    assert out["eligible"] is True
    assert out["reason"] is None


def test_assess_data_readiness_flags_missing_inputs():
    prepared = {
        "evidence": [{"id": 1}],
        "facts_out": {"availability": {"revenue_points": 2, "profit_points": 1, "fcf_points": 0}},
        "history_points": 20,
        "price_sanity": "unknown",
        "target_range": {"available": False},
    }
    out = assess_data_readiness(
        prepared,
        min_evidence_docs=3,
        min_revenue_points=4,
        min_profit_points=4,
        min_fcf_points=3,
        min_fact_series_pass=2,
        require_all_fact_series=False,
        min_history_points=120,
        allow_quote_only_price=False,
        require_price_sanity_ok=True,
        require_target_range_available=False,
    )
    assert out["ready"] is False
    assert "insufficient_evidence_docs" in out["reasons"]
    assert "insufficient_revenue_points" in out["reasons"]
    assert "insufficient_profit_points" in out["reasons"]
    assert "insufficient_fcf_points" in out["reasons"]
    assert "insufficient_price_history" in out["reasons"]
    assert "price_not_fresh" in out["reasons"]


def test_assess_data_readiness_passes_when_contract_is_met():
    prepared = {
        "evidence": [{"id": 1}, {"id": 2}, {"id": 3}],
        "facts_out": {"availability": {"revenue_points": 8, "profit_points": 8, "fcf_points": 6}},
        "history_points": 300,
        "price_sanity": "ok",
        "target_range": {"available": True},
    }
    out = assess_data_readiness(
        prepared,
        min_evidence_docs=3,
        min_revenue_points=4,
        min_profit_points=4,
        min_fcf_points=3,
        min_fact_series_pass=2,
        require_all_fact_series=False,
        min_history_points=120,
        allow_quote_only_price=True,
        require_price_sanity_ok=True,
        require_target_range_available=True,
    )
    assert out["ready"] is True
    assert out["reasons"] == []


def test_assess_data_readiness_relaxed_facts_and_history_waiver():
    prepared = {
        "evidence": [{"id": 1}, {"id": 2}, {"id": 3}],
        "facts_out": {"availability": {"revenue_points": 8, "profit_points": 8, "fcf_points": 1}},
        "history_points": 0,
        "price_sanity": "ok",
        "target_range": {"available": False},
    }
    out = assess_data_readiness(
        prepared,
        min_evidence_docs=3,
        min_revenue_points=4,
        min_profit_points=4,
        min_fcf_points=3,
        min_fact_series_pass=2,
        require_all_fact_series=False,
        min_history_points=120,
        allow_quote_only_price=True,
        require_price_sanity_ok=True,
        require_target_range_available=False,
    )
    assert out["ready"] is True
