from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.integrations.ibkr.market_data import (
    InstrumentRequest,
    fetch_history,
    write_private_history,
)


class FakeIB:
    def __init__(self):
        self.requests = []

    def qualifyContracts(self, contract):
        contract.conId = 123
        return [contract]

    def reqHistoricalData(self, contract, **kwargs):
        self.requests.append(kwargs)
        return [
            SimpleNamespace(
                date=date(2026, 8, 3), open=100, high=102, low=99, close=101, volume=10
            )
        ]


def _request():
    return InstrumentRequest(
        instrument_id="global-equity-primary",
        sleeve="global_equity",
        isin="IE00B3YLTY66",
        symbol="SPYI",
        security_type="STK",
        exchange="SMART",
        primary_exchange="IBIS2",
        currency="EUR",
    )


def test_fetcher_exposes_only_approved_history_types():
    ib = FakeIB()
    contract = SimpleNamespace(conId=0)

    rows = fetch_history(ib, contract, series="ADJUSTED_LAST")

    assert rows[0]["close"] == 101.0
    assert ib.requests[0]["whatToShow"] == "ADJUSTED_LAST"
    assert ib.requests[0]["keepUpToDate"] is False
    with pytest.raises(ValueError, match="unsupported"):
        fetch_history(ib, contract, series="TRADES")


def test_private_writer_hashes_files_and_applies_restrictive_modes(tmp_path):
    rows = [{"date": "2026-08-03", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 10}]

    manifest = write_private_history(
        tmp_path / "market-data", _request(), {"ADJUSTED_LAST": rows}
    )

    output = tmp_path / "market-data" / "global-equity-primary-adjusted_last.csv"
    lineage = tmp_path / "market-data" / "global-equity-primary-lineage.json"
    assert output.stat().st_mode & 0o777 == 0o600
    assert lineage.stat().st_mode & 0o777 == 0o600
    assert manifest["series"]["ADJUSTED_LAST"]["row_count"] == 1
    assert manifest["controls"]["orders_created"] is False
