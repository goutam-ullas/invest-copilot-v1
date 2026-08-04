from datetime import date

from scripts.reconcile_ibkr_realized_results import _archive_realized, _rate_on_or_before


def test_fx_rate_carries_latest_business_day_to_weekend():
    rates = {date(2021, 1, 8): 1.22}

    assert _rate_on_or_before(rates, date(2021, 1, 10)) == 1.22


def test_archive_realized_converts_trades_and_reads_holding_buckets():
    data = b"""Trades,Header,Asset Category,Date/Time,Realized P/L,Comm/Fee,Basis\nTrades,Data,Stocks,2021-01-08,122,-1.22,100\nRealized & Unrealized Performance Summary,Header,Asset Category,Symbol,Realized S/T Profit,Realized S/T Loss,Realized L/T Profit,Realized L/T Loss,Realized Total\nRealized & Unrealized Performance Summary,Data,Stocks,A,100,0,0,0,100\n"""

    result = _archive_realized(data, {date(2021, 1, 8): 1.22})

    assert result["within_tolerance"] is True
    assert result["difference_eur"] == 0
    assert result["realized_trade_with_basis_count"] == 1
    assert result["summary_with_holding_period_buckets_count"] == 1
