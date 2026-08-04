from scripts.materialize_ibkr_ledger import _annual_events, _online_event


def test_online_cash_transaction_is_classified_without_losing_broker_id():
    event = _online_event("CashTransaction", {
        "transactionID": "1",
        "type": "Dividends",
        "reportDate": "20260803",
        "currency": "EUR",
        "amount": "10",
        "accountId": "private",
    }, "2026")

    assert event["event_id"] == "CashTransaction:1"
    assert event["event_category"] == "income"
    assert event["cash_amount"] == "10"


def test_annual_materialization_excludes_total_rows_without_account_scope():
    data = b"""Dividends,Header,Currency,Account,Date,Description,Amount\nDividends,Data,EUR,A1,20210101,Dividend,10\nDividends,Data,EUR,,20210101,Total,10\n"""

    events = _annual_events(data, "a" * 64)

    assert len(events) == 1
    assert events[0]["event_category"] == "income"
    assert events[0]["account_id"] == "A1"
