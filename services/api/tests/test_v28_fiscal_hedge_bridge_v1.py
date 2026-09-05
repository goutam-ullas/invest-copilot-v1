from app.fund_policy.v28_fiscal_hedge_bridge_v1 import (
    duration_shocks,
    exposure_matrix,
    hedge_carry_proxy,
    summarize_auctions,
)


def _auction(term, date, btc, dealer=10):
    return {
        "auction_date": date,
        "security_term": term,
        "cusip": "X",
        "reopening": "No",
        "inflation_index_security": "No",
        "high_yield": 4.0,
        "bid_to_cover_ratio": btc,
        "offering_amt": 100,
        "total_accepted": 100,
        "primary_dealer_accepted": dealer,
        "direct_bidder_accepted": 20,
        "indirect_bidder_accepted": 65,
    }


def test_auction_summary_uses_same_term_history():
    rows = []
    for term in ("10-Year", "30-Year"):
        rows.extend(_auction(term, f"2026-01-0{i}", float(i)) for i in range(1, 5))
    result = summarize_auctions(rows)
    assert result["observations"] == 8
    assert result["by_term"]["10-Year"]["latest_bid_to_cover_percentile"] == 1.0
    assert result["by_term"]["30-Year"]["latest"]["primary_dealer_share"] == 10 / 95


def test_auction_summary_rejects_tips():
    rows = [_auction("10-Year", f"2026-01-0{i}", 2.0) for i in range(1, 5)]
    rows[0]["inflation_index_security"] = "Yes"
    try:
        summarize_auctions(rows)
    except ValueError as exc:
        assert "inflation-indexed" in str(exc)
    else:
        raise AssertionError("TIPS row was accepted")


def test_exposure_matrix_applies_qv_only_inside_equity_sleeve():
    weights = {point: {"global_equity": 0.5} for point in ("R08", "R10", "R12", "R14")}
    result = exposure_matrix(weights, 0.6, 0.65)
    r08 = result[0]
    assert r08["qv_doses"][0]["total_portfolio_us_country_proxy"] == 0.3
    assert r08["qv_doses"][-1]["total_portfolio_us_country_proxy"] == 0.4
    assert r08["challenger_total_portfolio_us_country_proxy"] == 0.325


def test_hedge_proxy_sign_and_duration_shock_arithmetic():
    hedge = hedge_carry_proxy(3.63, 2.184)
    assert round(hedge["indicative_annual_drag_to_hedge_usd_into_eur_pct"], 3) == 1.446
    rows = duration_shocks([{"ytm_pct": 4.0, "duration_years": 5.0}], (-100, 100, 200))
    shocks = {row["yield_shock_bps"]: row for row in rows[0]["one_year_rate_shock_approximation"]}
    assert shocks[100]["carry_plus_price_effect_pct"] == -1.0
    assert shocks[-100]["carry_plus_price_effect_pct"] == 9.0
    assert shocks[200]["carry_plus_price_effect_pct"] == -6.0
