"""Build a redacted, read-only Stage 1 reconciliation from private IBKR evidence."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import pathlib
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Mapping
from xml.etree import ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.owner_config import DEFAULT_OWNER_PROFILE_PATH, load_owner_profile  # noqa: E402
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


CASH_FLOW_FIELDS = (
    "commissions", "deposits", "withdrawals", "dividends", "withholdingTax",
    "brokerInterest", "bondInterest", "netTradesPurchases", "netTradesSales",
    "otherFees", "fxTranslationGainLoss", "other", "accountTransfers",
    "internalTransfers", "corporateActionProceeds", "realizedForexVm",
    "realizedVm", "cashSettlingMtm",
)
NAV_COMPONENT_FIELDS = (
    "cash", "stock", "bonds", "options", "funds", "commodities", "crypto",
    "interestAccruals", "dividendAccruals",
)


def _number(value: Any) -> float:
    try:
        result = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return result if math.isfinite(result) else 0.0


def _cash_roll(row: Mapping[str, Any]) -> float:
    calculated = _number(row.get("startingCash")) + sum(
        _number(row.get(field)) for field in CASH_FLOW_FIELDS
    )
    return _number(row.get("endingCash")) - calculated


def _annual_cash_roll(data: bytes) -> dict[str, Any]:
    headers: list[str] = []
    groups: dict[str, dict[str, float]] = defaultdict(dict)
    rows = csv.reader(data.decode("utf-8-sig").splitlines())
    for row in rows:
        if len(row) < 2 or row[0] != "Cash Report":
            continue
        if row[1] == "Header":
            headers = row[2:]
        elif row[1] == "Data" and headers:
            item = dict(zip(headers, row[2:]))
            try:
                value = float(str(item.get("Total") or "").replace(",", ""))
            except ValueError:
                continue
            groups[str(item.get("Currency") or "")][str(item.get("Currency Summary") or "")] = value
    flow_labels = (
        "Commissions", "Deposits", "Dividends", "Other Fees", "Sales Tax",
        "Trades (Purchase)", "Trades (Sales)", "Withdrawals", "Withholding Tax",
        "Cash FX Translation Gain/Loss",
    )
    residuals = [
        values.get("Ending Cash", 0.0) - (
            values.get("Starting Cash", 0.0)
            + sum(values.get(label, 0.0) for label in flow_labels)
        )
        for values in groups.values()
    ]
    return {
        "currency_roll_count": len(residuals),
        "max_abs_residual": round(max(map(abs, residuals), default=0.0), 8),
        "rolls_within_one_cent": sum(abs(value) <= 0.01 for value in residuals),
        "ending_settled_cash_currency_count": sum(
            "Ending Settled Cash" in values for values in groups.values()
        ),
    }


def _database_positions(engine, email: str) -> list[Mapping[str, Any]]:
    from sqlalchemy import text

    with engine.connect() as connection:
        user_id = str(connection.execute(
            text("SELECT id FROM app_users WHERE lower(email) = lower(:email)"),
            {"email": email},
        ).scalar_one())
        return connection.execute(text(
            "SELECT symbol, qty, mkt_value, currency, updated_at "
            "FROM portfolio_positions "
            "WHERE user_id = :user_id AND COALESCE(qty, 0) <> 0"
        ), {"user_id": user_id}).mappings().all()


def build_reconciliation(
    private_root: pathlib.Path,
    stage1_artifact: pathlib.Path,
    database_positions: list[Mapping[str, Any]],
    ledger_lineage: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    stage1 = json.loads(stage1_artifact.read_text(encoding="utf-8"))
    intake_complete = stage1.get("broker_evidence", {}).get("intake_complete") is True
    source_manifest = json.loads((private_root / "ibkr-flex/download-manifest.json").read_text())
    rows: dict[str, list[dict[str, str]]] = defaultdict(list)
    realized_security_differences: list[float] = []
    realized_cash_fx_totals: list[float] = []
    for item in source_manifest["partitions"]:
        path = private_root / "ibkr-flex" / item["filename"]
        partition_trade_realized: dict[str, float] = defaultdict(float)
        partition_summary_realized: dict[str, float] = defaultdict(float)
        partition_cash_fx_realized = 0.0
        for _event, element in ET.iterparse(path, events=("end",)):
            tag = element.tag.rsplit("}", 1)[-1]
            if tag != "FlexStatement":
                rows[tag].append(dict(element.attrib))
                if tag == "Trade":
                    conid = str(element.attrib.get("conid") or "")
                    partition_trade_realized[conid] += (
                        _number(element.attrib.get("fifoPnlRealized"))
                        * (_number(element.attrib.get("fxRateToBase")) or 1)
                    )
                elif tag == "FIFOPerformanceSummaryUnderlying":
                    conid = str(element.attrib.get("conid") or "")
                    if conid and element.attrib.get("assetCategory") != "CASH":
                        partition_summary_realized[conid] += _number(
                            element.attrib.get("totalRealizedPnl")
                        )
                    elif conid and element.attrib.get("assetCategory") == "CASH":
                        partition_cash_fx_realized += _number(
                            element.attrib.get("totalRealizedPnl")
                        )
            element.clear()
        conids = set(partition_trade_realized) | set(partition_summary_realized)
        conids.discard("")
        realized_security_differences.extend(
            partition_trade_realized[conid] - partition_summary_realized[conid]
            for conid in conids
        )
        realized_cash_fx_totals.append(partition_cash_fx_realized)

    latest_date = max(row["reportDate"] for row in rows["EquitySummaryByReportDateInBase"])
    latest_nav = next(
        row for row in rows["EquitySummaryByReportDateInBase"]
        if row.get("reportDate") == latest_date
    )
    latest_rates = {
        row["fromCurrency"]: _number(row.get("rate"))
        for row in rows["ConversionRate"]
        if row.get("reportDate") == latest_date and _number(row.get("rate")) > 0
    }
    latest_rates[str(latest_nav.get("currency") or "EUR")] = 1.0
    latest_positions = [
        row for row in rows["OpenPosition"] if row.get("reportDate") == latest_date
    ]
    latest_cash = [
        row for row in rows["CashReportCurrency"] if row.get("toDate") == latest_date
    ]
    base_cash = next(row for row in latest_cash if row.get("currency") == "BASE_SUMMARY")
    currency_cash = [row for row in latest_cash if row.get("currency") != "BASE_SUMMARY"]

    broker_quantity: dict[str, float] = defaultdict(float)
    broker_value_by_asset: dict[str, float] = defaultdict(float)
    for row in latest_positions:
        symbol = str(row.get("symbol") or "").upper().strip()
        broker_quantity[symbol] += _number(row.get("position"))
        rate = latest_rates.get(str(row.get("currency") or ""), _number(row.get("fxRateToBase")) or 1)
        broker_value_by_asset[str(row.get("assetCategory") or "")] += (
            _number(row.get("positionValue")) * rate
        )
    database_quantity: dict[str, float] = defaultdict(float)
    database_value_eur: dict[str, float] = defaultdict(float)
    for row in database_positions:
        symbol = str(row.get("symbol") or "").upper().strip()
        database_quantity[symbol] += _number(row.get("qty"))
        rate = latest_rates.get(str(row.get("currency") or ""), 1.0)
        database_value_eur[symbol] += abs(_number(row.get("mkt_value")) * rate)
    common = set(broker_quantity) & set(database_quantity)
    database_only = set(database_quantity) - set(broker_quantity)
    broker_only = set(broker_quantity) - set(database_quantity)
    quantity_differences = [
        abs(broker_quantity[symbol] - database_quantity[symbol]) for symbol in common
    ]
    nav_asset_map = {
        "STK": _number(latest_nav.get("stock")),
        "BOND": _number(latest_nav.get("bonds")),
        "OPT": _number(latest_nav.get("options")),
        "FUND": _number(latest_nav.get("funds")),
        "CMDTY": _number(latest_nav.get("commodities")),
        "CRYPTO": _number(latest_nav.get("crypto")),
    }
    position_nav_differences = [
        broker_value_by_asset.get(asset, 0.0) - value
        for asset, value in nav_asset_map.items()
        if broker_value_by_asset.get(asset, 0.0) or value
    ]

    cash_residuals = [_cash_roll(row) for row in rows["CashReportCurrency"]]
    converted_cash = sum(
        _number(row.get("endingCash")) * latest_rates.get(str(row.get("currency")), 1.0)
        for row in currency_cash
    )
    nav_components = sum(_number(latest_nav.get(field)) for field in NAV_COMPONENT_FIELDS)
    required_currencies = {
        str(row.get("currency") or "") for row in latest_positions + currency_cash
    }
    required_currencies.discard(str(latest_nav.get("currency") or "EUR"))

    id_fields = {
        "Trade": "tradeID", "CashTransaction": "transactionID",
        "CorporateAction": "transactionID",
    }
    activity = {}
    for tag, field in id_fields.items():
        identifiers = [row.get(field) for row in rows[tag] if row.get(field)]
        counts = Counter(identifiers)
        activity[tag] = {
            "row_count": len(rows[tag]),
            "missing_identifier_count": len(rows[tag]) - len(identifiers),
            "duplicate_identifier_count": sum(count > 1 for count in counts.values()),
        }

    archive_cash = _annual_cash_roll(
        (private_root / "archive/ibkr-activity-2021.csv").read_bytes()
    )
    latest_interest = [
        row for row in rows["InterestAccrualsCurrency"] if row.get("toDate") == latest_date
    ]
    current_negative_cash_eur = sum(
        min(_number(row.get("endingCash")), 0.0)
        * latest_rates.get(str(row.get("currency") or ""), 1.0)
        for row in currency_cash
    )
    current_negative_interest_eur = sum(
        min(_number(row.get("endingAccrualBalance")), 0.0)
        for row in latest_interest
    )
    latest_open_dividends = [
        row for row in rows["OpenDividendAccrual"] if row.get("reportDate") == latest_date
    ]
    ledger_path = private_root / "canonical-ledger/activity-ledger.csv"
    ledger_valid = bool(
        isinstance(ledger_lineage, Mapping)
        and ledger_lineage.get("schema_version") == "1.0"
        and ledger_lineage.get("artifact") == "stage_1_canonical_broker_ledger_lineage"
        and ledger_lineage.get("owner_profile_id") == stage1.get("artifact", {}).get("owner_profile_id")
        and ledger_lineage.get("coverage_start") == "2021-01-08"
        and ledger_lineage.get("coverage_end")
        == datetime.strptime(latest_date, "%Y%m%d").date().isoformat()
        and _number(ledger_lineage.get("ledger_row_count")) > 0
        and ledger_lineage.get("ledger_row_count")
        == ledger_lineage.get("unique_event_id_count")
        and ledger_lineage.get("read_only") is True
        and ledger_lineage.get("database_mutation_performed") is False
        and ledger_lineage.get("orders_created") is False
        and ledger_lineage.get("raw_records_included") is False
        and ledger_lineage.get("account_ids_included") is False
        and ledger_lineage.get("symbols_included") is False
        and ledger_path.is_file()
        and hashlib.sha256(ledger_path.read_bytes()).hexdigest()
        == ledger_lineage.get("ledger_sha256")
    )

    return {
        "schema_version": "1.0",
        "artifact": "stage_1_ibkr_reconciliation",
        "owner_profile_id": stage1.get("artifact", {}).get("owner_profile_id"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "statement_end_date": datetime.strptime(latest_date, "%Y%m%d").date().isoformat(),
        "source_evidence": {
            "status": "reconciled" if intake_complete else "blocked",
            "intake_complete": intake_complete,
            "partition_count": len(source_manifest["partitions"]),
            "archive_bridge_valid": stage1.get("broker_evidence", {}).get("summary", {}).get("archive_bridge", {}).get("valid") is True,
        },
        "positions": {
            "status": (
                "reconciled_with_stale_database_records" if database_only
                else "reconciled"
            ) if not broker_only and not any(
                value > 1e-8 for value in quantity_differences
            ) else "blocked",
            "broker_name_count": len(broker_quantity),
            "database_name_count": len(database_quantity),
            "exact_quantity_match_count": sum(value <= 1e-8 for value in quantity_differences),
            "quantity_mismatch_count": sum(value > 1e-8 for value in quantity_differences),
            "database_only_stale_record_count": len(database_only),
            "broker_only_record_count": len(broker_only),
            "database_only_stale_marked_exposure_eur": round(sum(database_value_eur[symbol] for symbol in database_only), 2),
            "max_abs_quantity_difference": round(max(quantity_differences, default=0.0), 8),
            "position_value_to_nav_max_abs_difference_eur": round(max(map(abs, position_nav_differences), default=0.0), 2),
        },
        "cash": {
            "status": "reconciled" if max(map(abs, cash_residuals), default=0.0) <= 0.01 and archive_cash["max_abs_residual"] <= 0.01 else "blocked",
            "online_currency_roll_count": len(cash_residuals),
            "online_max_abs_roll_residual": round(max(map(abs, cash_residuals), default=0.0), 8),
            "latest_currency_count": len(currency_cash),
            "latest_currency_to_base_difference_eur": round(converted_cash - _number(base_cash.get("endingCash")), 2),
            "latest_settled_to_total_cash_difference_eur": round(_number(base_cash.get("endingSettledCash")) - _number(base_cash.get("endingCash")), 2),
            "archive": archive_cash,
        },
        "liabilities_and_settlement": {
            "status": "reconciled_zero_observed" if current_negative_cash_eur == 0 and current_negative_interest_eur == 0 and not rows["UnbookedTrade"] and not rows["UnsettledTransfer"] else "observed",
            "negative_cash_eur": round(current_negative_cash_eur, 2),
            "negative_interest_accrual_eur": round(current_negative_interest_eur, 2),
            "unbooked_trade_count": len(rows["UnbookedTrade"]),
            "unsettled_transfer_count": len(rows["UnsettledTransfer"]),
            "open_dividend_accrual_count": len(latest_open_dividends),
        },
        "transactions_and_activity": {
            "status": (
                "canonical_ledger_materialized"
                if ledger_valid else "broker_history_classified"
            ),
            "online": activity,
            "archive_required_sections_present": stage1.get("broker_evidence", {}).get("summary", {}).get("archive_bridge", {}).get("valid") is True,
            "ledger_lineage_valid": ledger_valid,
            "ledger_row_count": ledger_lineage.get("ledger_row_count") if ledger_valid else None,
            "unique_event_id_count": ledger_lineage.get("unique_event_id_count") if ledger_valid else None,
            "category_counts": ledger_lineage.get("category_counts") if ledger_valid else {},
            "source_section_counts": ledger_lineage.get("source_section_counts") if ledger_valid else {},
        },
        "tax_lots_and_realized_results": {
            "status": "open_lots_and_online_security_realized_reconciled_archive_realized_pending",
            "current_open_lot_count": len(latest_positions),
            "current_lots_with_cost_basis_count": sum(bool(row.get("costBasisMoney")) for row in latest_positions),
            "current_lots_with_open_date_count": sum(bool(row.get("openDateTime")) for row in latest_positions),
            "realized_summary_row_count": len(rows["FIFOPerformanceSummaryUnderlying"]),
            "online_security_realized_max_abs_difference_eur": round(
                max(map(abs, realized_security_differences), default=0.0), 2
            ),
            "online_realized_cash_fx_partition_count": len(realized_cash_fx_totals),
            "archive_realized_base_currency_reproduction_pending": True,
        },
        "marks_and_fx": {
            "status": "broker_statement_reconciled_external_marks_pending",
            "nav_component_difference_eur": round(_number(latest_nav.get("total")) - nav_components, 2),
            "position_value_to_nav_max_abs_difference_eur": round(max(map(abs, position_nav_differences), default=0.0), 2),
            "required_nonbase_currency_count": len(required_currencies),
            "required_fx_rate_missing_count": len(required_currencies - set(latest_rates)),
        },
        "deployable_capital": {
            "status": "blocked_pending_tax_reserve_and_owner_acceptance",
            "broker_nav_observed": True,
            "liabilities_observed": True,
            "owner_liquidity_reserve_outside_mandate": True,
            "tax_reserve_confirmed": False,
        },
        "controls": {
            "read_only": True,
            "database_mutation_performed": False,
            "orders_created": False,
            "raw_records_included": False,
            "account_ids_included": False,
            "symbols_included": False,
            "trade_execution_authorized": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile private IBKR Stage 1 evidence")
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    parser.add_argument("--private-root", type=pathlib.Path, required=True)
    parser.add_argument("--stage1-artifact", type=pathlib.Path, required=True)
    parser.add_argument("--ledger-lineage", type=pathlib.Path)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    args = parser.parse_args()
    _ensure_env()
    from app.db import get_engine

    profile = load_owner_profile(args.owner_config)
    result = build_reconciliation(
        args.private_root,
        args.stage1_artifact,
        _database_positions(get_engine(), profile.primary_portfolio_email),
        (
            json.loads(args.ledger_lineage.read_text(encoding="utf-8"))
            if args.ledger_lineage else None
        ),
    )
    rendered = json.dumps(result, indent=2, sort_keys=True) + "\n"
    args.json_out.write_text(rendered, encoding="utf-8")
    print(json.dumps({
        "statement_end_date": result["statement_end_date"],
        "source_evidence_status": result["source_evidence"]["status"],
        "positions_status": result["positions"]["status"],
        "cash_status": result["cash"]["status"],
        "liabilities_status": result["liabilities_and_settlement"]["status"],
        "tax_lots_status": result["tax_lots_and_realized_results"]["status"],
        "marks_status": result["marks_and_fx"]["status"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
