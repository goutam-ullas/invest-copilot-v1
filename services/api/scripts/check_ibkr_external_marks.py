"""Run a read-only external reasonableness check on IBKR statement marks."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping
from xml.etree import ElementTree as ET


def _number(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def compare_mark(
    broker_mark: float,
    broker_currency: str,
    external_price: float,
    external_currency: str,
    rates_to_eur: Mapping[str, float],
    tolerance: float = 0.05,
) -> dict[str, Any]:
    converted = (
        external_price
        * rates_to_eur[external_currency]
        / rates_to_eur[broker_currency]
    )
    difference = converted / broker_mark - 1 if broker_mark else float("inf")
    return {
        "external_price_in_broker_currency": converted,
        "difference_fraction": difference,
        "within_tolerance": abs(difference) <= tolerance,
    }


def _secure_write(path: pathlib.Path, data: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    descriptor = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    try:
        os.write(descriptor, data)
        os.fchmod(descriptor, 0o600)
    finally:
        os.close(descriptor)


def _public_quote(query: str, fallback_symbol: str, start: str, end: str):
    import yfinance as yf

    def search(value: str):
        for attempt in range(2):
            try:
                return [
                    item for item in yf.Search(value, max_results=10).quotes
                    if item.get("symbol")
                    and item.get("quoteType") in {"EQUITY", "ETF", "MUTUALFUND"}
                ]
            except Exception:
                if attempt == 0:
                    time.sleep(0.25)
        return []

    candidates = search(query)
    resolution = "public_identifier_search"
    if not candidates:
        candidates = search(fallback_symbol)
        resolution = "broker_symbol_fallback"
    if not candidates:
        return None
    symbol = str(candidates[0]["symbol"])
    ticker = yf.Ticker(symbol)
    try:
        currency = str(ticker.fast_info["currency"])
        history = ticker.history(
            start=start, end=end, auto_adjust=False, actions=False, raise_errors=False
        )
        closes = history["Close"].dropna()
        price = float(closes.iloc[0]) if len(closes) else None
    except Exception:
        return None
    if not currency or price is None:
        return None
    return {
        "external_symbol": symbol,
        "external_currency": currency,
        "external_close": price,
        "resolution": resolution,
        "candidate_count": len(candidates),
    }


def build_external_mark_check(
    private_root: pathlib.Path,
    tolerance: float = 0.05,
) -> tuple[dict[str, Any], bytes]:
    source_root = private_root / "ibkr-flex"
    manifest = json.loads((source_root / "download-manifest.json").read_text(encoding="utf-8"))
    latest_partition = manifest["partitions"][-1]
    path = source_root / latest_partition["filename"]
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != latest_partition["sha256"]:
        raise ValueError("IBKR Flex source hash mismatch")
    latest_date = str(manifest["requested_end"])
    latest_compact = latest_date.replace("-", "")
    positions: dict[str, dict[str, Any]] = {}
    exposure: dict[str, float] = defaultdict(float)
    rates = {"EUR": 1.0}
    for _event, element in ET.iterparse(path, events=("end",)):
        tag = element.tag.rsplit("}", 1)[-1]
        attributes = element.attrib
        if tag == "ConversionRate" and attributes.get("reportDate") == latest_compact:
            rates[str(attributes.get("fromCurrency"))] = _number(attributes.get("rate"))
        elif tag == "OpenPosition" and attributes.get("reportDate") == latest_compact:
            conid = str(attributes.get("conid") or "")
            positions.setdefault(conid, {
                "conid": conid,
                "public_identifier": attributes.get("isin") or attributes.get("securityID"),
                "broker_symbol": attributes.get("symbol"),
                "broker_currency": attributes.get("currency"),
                "broker_mark": _number(attributes.get("markPrice")),
            })
            exposure[conid] += abs(
                _number(attributes.get("positionValue"))
                * (_number(attributes.get("fxRateToBase")) or 1)
            )
        element.clear()

    start = latest_date
    end = (date.fromisoformat(latest_date) + timedelta(days=2)).isoformat()
    private_rows: list[dict[str, Any]] = []
    for item in positions.values():
        quote = _public_quote(
            str(item["public_identifier"] or item["broker_symbol"]),
            str(item["broker_symbol"]),
            start,
            end,
        )
        row = {**item, "exposure_eur": exposure[item["conid"]], "quote": quote}
        if quote and (
            quote["external_currency"] in rates
            and item["broker_currency"] in rates
        ):
            row["comparison"] = compare_mark(
                item["broker_mark"],
                item["broker_currency"],
                quote["external_close"],
                quote["external_currency"],
                rates,
                tolerance,
            )
        else:
            row["comparison"] = None
        private_rows.append(row)

    rendered_private = (json.dumps(private_rows, indent=2, sort_keys=True) + "\n").encode()
    matched = [row for row in private_rows if row["comparison"] and row["comparison"]["within_tolerance"]]
    mismatched = [row for row in private_rows if row["comparison"] and not row["comparison"]["within_tolerance"]]
    unresolved = [row for row in private_rows if not row["comparison"]]
    total_exposure = sum(row["exposure_eur"] for row in private_rows)
    matched_exposure = sum(row["exposure_eur"] for row in matched)
    maximum_difference = max(
        (abs(row["comparison"]["difference_fraction"]) for row in matched + mismatched),
        default=0.0,
    )
    artifact = {
        "schema_version": "1.0",
        "artifact": "stage_1_external_mark_reasonableness_check",
        "owner_profile_id": manifest.get("owner_profile_id"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "statement_date": latest_date,
        "source": "Yahoo Finance via yfinance",
        "source_role": "independent_reasonableness_check_not_canonical_valuation",
        "tolerance_fraction": tolerance,
        "status": "reconciled" if len(matched) == len(private_rows) else "blocked",
        "security_count": len(private_rows),
        "matched_security_count": len(matched),
        "mismatched_security_count": len(mismatched),
        "unresolved_security_count": len(unresolved),
        "matched_exposure_ratio": round(matched_exposure / total_exposure, 8) if total_exposure else 0,
        "maximum_abs_difference_fraction": round(maximum_difference, 8),
        "cross_currency_comparison_count": sum(
            row["quote"] and row["quote"]["external_currency"] != row["broker_currency"]
            for row in private_rows
        ),
        "symbol_fallback_count": sum(
            row["quote"] and row["quote"]["resolution"] == "broker_symbol_fallback"
            for row in private_rows
        ),
        "private_lineage_sha256": hashlib.sha256(rendered_private).hexdigest(),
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
    return artifact, rendered_private


def main() -> int:
    parser = argparse.ArgumentParser(description="Check IBKR marks against public closes")
    parser.add_argument("--private-root", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    parser.add_argument("--tolerance", type=float, default=0.05)
    args = parser.parse_args()
    artifact, private_data = build_external_mark_check(args.private_root, args.tolerance)
    private_path = args.private_root / "external-marks/yahoo-mark-check-private.json"
    _secure_write(private_path, private_data)
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": artifact["status"],
        "security_count": artifact["security_count"],
        "matched_security_count": artifact["matched_security_count"],
        "mismatched_security_count": artifact["mismatched_security_count"],
        "unresolved_security_count": artifact["unresolved_security_count"],
        "matched_exposure_ratio": artifact["matched_exposure_ratio"],
        "private_mode": oct(private_path.stat().st_mode & 0o777),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
