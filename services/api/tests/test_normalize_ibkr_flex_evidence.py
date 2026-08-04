import hashlib
import json
from pathlib import Path

from scripts.normalize_ibkr_flex_evidence import normalize_flex_archive


def test_normalizer_maps_ibkr_fields_and_preserves_explicit_gaps(tmp_path: Path):
    source = tmp_path / "source"
    output = tmp_path / "output"
    source.mkdir()
    xml = b"""<FlexQueryResponse><FlexStatements><FlexStatement>
      <AccountInformation accountId="A1" currency="EUR" dateOpened="20210108"/>
      <EquitySummaryByReportDateInBase accountId="A1" reportDate="20260803" cash="2" stock="8" bonds="0" options="0" interestAccruals="0" dividendAccruals="0" total="10"/>
      <OpenPosition accountId="A1" reportDate="20260803" currency="EUR" assetCategory="STK" symbol="ABC" conid="1" isin="XX1" position="2" multiplier="1" markPrice="4" positionValue="8" costBasisPrice="3" costBasisMoney="6" fxRateToBase="1" side="Long" levelOfDetail="LOT" openDateTime="20220101;120000" originatingTransactionID="T1" accruedInt=""/>
      <FIFOPerformanceSummaryUnderlying accountId="A1" assetCategory="STK" symbol="ABC" conid="1" realizedSTProfit="1" realizedSTLoss="0" realizedLTProfit="2" realizedLTLoss="0" totalRealizedPnl="3" totalUnrealizedPnl="1" totalFifoPnl="4"/>
      <Transfers/><UnbookedTrades/><UnsettledTransfers/>
    </FlexStatement></FlexStatements></FlexQueryResponse>"""
    source_file = source / "part.xml"
    source_file.write_bytes(xml)
    manifest = {
        "owner_profile_id": "owner-1",
        "requested_start": "2022-01-03",
        "requested_end": "2026-08-03",
        "archive_gap": {"start": "2021-01-08", "end": "2022-01-02"},
        "partitions": [{
            "filename": source_file.name,
            "requested_start": "2022-01-03",
            "requested_end": "2026-08-03",
            "sha256": hashlib.sha256(xml).hexdigest(),
        }],
    }
    (source / "download-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    result = normalize_flex_archive(source, output)

    position = (output / "open_positions_lots.csv").read_text(encoding="utf-8")
    assert "assetclass" in position
    assert "STK" in position
    assert "20220101;120000" in position
    assert result["normalization_complete"] is False
    assert result["empty_sections"] == ["cash_report", "cash_transactions", "corporate_actions", "fx_rates", "interest_accruals", "open_dividend_accruals", "statement_of_funds", "trades", "transfers", "unbooked_trades", "unsettled_transfers"]
    assert result["broker_section_container_counts"] == {
        "transfers": 1,
        "unbooked_trades": 1,
        "unsettled_transfers": 1,
    }
    transfer_evidence = next(
        item for item in result["broker_native_no_activity_evidence"]
        if item["section"] == "transfers"
    )
    assert transfer_evidence["container_tag"] == "Transfers"
    assert transfer_evidence["row_tag"] == "Transfer"
    assert transfer_evidence["sources"][0]["path"] == "source/part.xml"
    assert "accruedinterest" not in result["missing_required_fields"].get("open_positions_lots", [])
    assert "realizedshorttermprofit" not in result["missing_required_fields"].get("realized_performance", [])
    assert (output / "normalization-lineage.json").stat().st_mode & 0o777 == 0o600


def test_normalizer_rejects_source_hash_mismatch(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "part.xml").write_text("<FlexQueryResponse/>", encoding="utf-8")
    (source / "download-manifest.json").write_text(json.dumps({
        "partitions": [{"filename": "part.xml", "sha256": "0" * 64}],
    }), encoding="utf-8")

    try:
        normalize_flex_archive(source, tmp_path / "output")
    except ValueError as exc:
        assert "source hash mismatch" in str(exc)
    else:
        raise AssertionError("expected source hash mismatch")


def test_normalizer_rejects_source_path_escape(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "download-manifest.json").write_text(json.dumps({
        "partitions": [{"filename": "../outside.xml", "sha256": "0" * 64}],
    }), encoding="utf-8")

    try:
        normalize_flex_archive(source, tmp_path / "output")
    except ValueError as exc:
        assert "unsafe source filename" in str(exc)
    else:
        raise AssertionError("expected unsafe source filename")


def test_normalizer_handles_ibkr_summary_and_sentinel_rows(tmp_path: Path):
    source = tmp_path / "source"
    output = tmp_path / "output"
    source.mkdir()
    xml = b"""<FlexQueryResponse><FlexStatements><FlexStatement>
      <AccountInformation accountId="A1" currency="EUR" dateOpened="20210108"/>
      <CashReportCurrency accountId="A1" fromDate="20260101" toDate="20260803" currency="BASE_SUMMARY" startingCash="1" commissions="0" deposits="0" withdrawals="0" dividends="0" withholdingTax="0" brokerInterest="0" bondInterest="0" otherFees="0" endingCash="1" endingSettledCash="1"/>
      <ConversionRate reportDate="20260803" fromCurrency="USD" toCurrency="EUR" rate="-1"/>
      <ConversionRate reportDate="20260803" fromCurrency="GBP" toCurrency="EUR" rate="1.2"/>
      <FIFOPerformanceSummaryUnderlying accountId="A1" totalRealizedPnl="1" totalUnrealizedPnl="2" totalFifoPnl="3"/>
    </FlexStatement></FlexStatements></FlexQueryResponse>"""
    path = source / "part.xml"
    path.write_bytes(xml)
    (source / "download-manifest.json").write_text(json.dumps({
        "partitions": [{"filename": path.name, "sha256": hashlib.sha256(xml).hexdigest()}],
    }), encoding="utf-8")

    result = normalize_flex_archive(source, output)

    assert "BASE_SUMMARY" not in (output / "cash_report.csv").read_text()
    assert "EUR" in (output / "cash_report.csv").read_text()
    assert "-1" not in (output / "fx_rates.csv").read_text()
    assert result["filtered_noncanonical_row_counts"] == {
        "fx_rates": 1,
        "realized_performance": 1,
    }
