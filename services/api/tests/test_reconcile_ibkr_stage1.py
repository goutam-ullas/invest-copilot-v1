from scripts.reconcile_ibkr_stage1 import _annual_cash_roll, _cash_roll


def test_cash_roll_uses_nonduplicated_ibkr_flow_fields():
    row = {
        "startingCash": "100",
        "deposits": "10",
        "withdrawals": "-3",
        "dividends": "2",
        "commissions": "-1",
        "endingCash": "108",
        "depositWithdrawals": "7",
    }

    assert _cash_roll(row) == 0


def test_annual_cash_roll_accepts_statement_rounding():
    data = b"""Cash Report,Header,Currency Summary,Currency,Total\nCash Report,Data,Starting Cash,EUR,100\nCash Report,Data,Deposits,EUR,10\nCash Report,Data,Commissions,EUR,-1\nCash Report,Data,Ending Cash,EUR,109.004\nCash Report,Data,Ending Settled Cash,EUR,109.004\n"""

    result = _annual_cash_roll(data)

    assert result["currency_roll_count"] == 1
    assert result["max_abs_residual"] == 0.004
    assert result["rolls_within_one_cent"] == 1
