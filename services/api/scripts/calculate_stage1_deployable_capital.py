"""Calculate Stage 1 deployable capital without authorizing deployment."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from xml.etree import ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.owner_config import DEFAULT_OWNER_PROFILE_PATH, load_owner_profile  # noqa: E402


def calculate_deployable_capital(
    net_nav: Decimal,
    tax_reserve: Decimal,
    liquidity_reserve: Decimal,
    additional_liabilities: Decimal,
) -> Decimal:
    return (
        net_nav - tax_reserve - liquidity_reserve - additional_liabilities
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _latest_nav(private_root: pathlib.Path) -> tuple[str, Decimal, str]:
    source_root = private_root / "ibkr-flex"
    manifest = json.loads((source_root / "download-manifest.json").read_text(encoding="utf-8"))
    partition = manifest["partitions"][-1]
    path = source_root / partition["filename"]
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != partition["sha256"]:
        raise ValueError("IBKR Flex source hash mismatch")
    target = str(manifest["requested_end"]).replace("-", "")
    values: list[Decimal] = []
    for _event, element in ET.iterparse(path, events=("end",)):
        if (
            element.tag.rsplit("}", 1)[-1] == "EquitySummaryByReportDateInBase"
            and element.attrib.get("reportDate") == target
        ):
            if element.attrib.get("currency") != "EUR":
                raise ValueError("deployable capital requires EUR base NAV")
            values.append(Decimal(str(element.attrib.get("total"))))
        element.clear()
    if not values or len(set(values)) != 1:
        raise ValueError("latest broker NAV is missing or inconsistent")
    return str(manifest["requested_end"]), values[0], hashlib.sha256(data).hexdigest()


def build_deployable_artifact(
    private_root: pathlib.Path,
    owner_config: pathlib.Path,
    account_truth_path: pathlib.Path,
    tax_reserve_path: pathlib.Path,
) -> dict[str, Any]:
    profile = load_owner_profile(owner_config)
    account_truth_data = account_truth_path.read_bytes()
    account_truth = json.loads(account_truth_data.decode("utf-8"))
    if account_truth.get("blockers") != ["open_stage1_exception:S1-E08"]:
        raise ValueError("all Stage 1 blockers except S1-E08 must be closed")
    if account_truth.get("artifact", {}).get("owner_profile_id") != profile.profile_id:
        raise ValueError("account-truth owner mismatch")
    tax_data = tax_reserve_path.read_bytes()
    tax = json.loads(tax_data.decode("utf-8"))
    if (
        hashlib.sha256(tax_data).hexdigest() != profile.tax_reserve_evidence_sha256
        or tax.get("owner_profile_id") != profile.profile_id
        or Decimal(str(tax.get("calculation", {}).get("provisional_reserve_eur")))
        != Decimal(str(profile.tax_reserve_amount))
    ):
        raise ValueError("tax reserve evidence is invalid or unbound")
    statement_date, net_nav, source_hash = _latest_nav(private_root)
    tax_reserve = Decimal(str(profile.tax_reserve_amount or 0))
    liquidity_reserve = Decimal(str(profile.minimum_owner_liquidity_reserve_amount))
    additional_liabilities = Decimal(0)
    deployable = calculate_deployable_capital(
        net_nav, tax_reserve, liquidity_reserve, additional_liabilities
    )
    money = lambda value: float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {
        "schema_version": "1.0",
        "artifact": "stage_1_deployable_capital_calculation",
        "owner_profile_id": profile.profile_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "statement_date": statement_date,
        "currency": "EUR",
        "status": "calculated_pending_independent_review_and_owner_signature",
        "calculation": {
            "reconciled_net_broker_nav_eur": money(net_nav),
            "less_tax_reserve_eur": money(tax_reserve),
            "less_owner_liquidity_reserve_eur": money(liquidity_reserve),
            "less_additional_liabilities_eur": money(additional_liabilities),
            "deployable_capital_eur": money(deployable),
            "formula": "net_broker_nav_minus_tax_reserve_minus_owner_liquidity_reserve_minus_additional_liabilities",
        },
        "interpretation": {
            "tax_reserve_retained_within_mandate": profile.tax_reserve_retained_within_mandate,
            "tax_payment_source": profile.tax_payment_source,
            "deployable_capital_is_reallocatable_risk_budget_not_uninvested_cash": True,
        },
        "dependencies": {
            "account_truth_sha256": hashlib.sha256(account_truth_data).hexdigest(),
            "tax_reserve_sha256": hashlib.sha256(tax_data).hexdigest(),
            "latest_ibkr_partition_sha256": source_hash,
        },
        "gates": {
            "independent_codex_review": "pending",
            "owner_signature": "pending",
            "S1_E08": "open",
            "capital_deployment_authorized": False,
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
    parser = argparse.ArgumentParser(description="Calculate Stage 1 deployable capital")
    parser.add_argument("--private-root", type=pathlib.Path, required=True)
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    parser.add_argument("--account-truth", type=pathlib.Path, required=True)
    parser.add_argument("--tax-reserve", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    args = parser.parse_args()
    result = build_deployable_artifact(
        args.private_root, args.owner_config, args.account_truth, args.tax_reserve
    )
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": result["status"],
        "statement_date": result["statement_date"],
        "deployable_capital_eur": result["calculation"]["deployable_capital_eur"],
        "independent_review": result["gates"]["independent_codex_review"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
