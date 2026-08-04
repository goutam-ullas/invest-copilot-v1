"""Calculate a provisional Dutch Box 3 reserve from private broker evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Mapping
from xml.etree import ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.owner_config import DEFAULT_OWNER_PROFILE_PATH, load_owner_profile  # noqa: E402


def _decimal(value: Any) -> Decimal:
    return Decimal(str(value))


def calculate_reserve(
    mandate_nav: Decimal,
    assumptions: Mapping[str, Any],
    policy: Mapping[str, Any],
) -> dict[str, Decimal]:
    people = Decimal(2 if assumptions["fiscal_partner"] else 1)
    bank = _decimal(assumptions["outside_bank_deposits_eur"])
    other = mandate_nav + _decimal(
        assumptions["outside_investments_and_other_assets_eur"]
    )
    gross_debts = _decimal(assumptions["deductible_debts_eur"])
    debt_threshold = _decimal(policy["debt_threshold_per_person"]) * people
    deductible_debts = max(gross_debts - debt_threshold, Decimal(0))
    return_base = bank + other - deductible_debts
    exemption = _decimal(policy["exemption_per_person"]) * people
    taxable_base = max(return_base - exemption, Decimal(0))
    taxable_share = taxable_base / return_base if return_base > 0 else Decimal(0)
    rates = policy["deemed_return_rates"]
    deemed_return = (
        bank * _decimal(rates["bank_deposits"])
        + other * _decimal(rates["investments_and_other_assets"])
        - deductible_debts * _decimal(rates["deductible_debts"])
    )
    box3_income = max(deemed_return * taxable_share, Decimal(0))
    reserve = (box3_income * _decimal(policy["tax_rate"])).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return {
        "bank_deposits": bank,
        "investments_and_other_assets": other,
        "deductible_debts": deductible_debts,
        "return_base": return_base,
        "exemption": exemption,
        "taxable_base": taxable_base,
        "taxable_share": taxable_share,
        "deemed_return": deemed_return,
        "box3_income": box3_income,
        "reserve": reserve,
    }


def _mandate_nav(private_root: pathlib.Path, valuation_date: str) -> tuple[Decimal, int]:
    source_root = private_root / "ibkr-flex"
    manifest = json.loads((source_root / "download-manifest.json").read_text(encoding="utf-8"))
    target = valuation_date.replace("-", "")
    values: list[Decimal] = []
    for partition in manifest["partitions"]:
        path = source_root / partition["filename"]
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != partition["sha256"]:
            raise ValueError("IBKR Flex source hash mismatch")
        for _event, element in ET.iterparse(path, events=("end",)):
            tag = element.tag.rsplit("}", 1)[-1]
            if (
                tag == "EquitySummaryByReportDateInBase"
                and element.attrib.get("reportDate") == target
            ):
                if element.attrib.get("currency") != "EUR":
                    raise ValueError("Box 3 reserve requires EUR base NAV")
                values.append(_decimal(element.attrib.get("total")))
            element.clear()
    if not values or len(set(values)) != 1:
        raise ValueError("valuation-date broker NAV is missing or inconsistent")
    return values[0], len(values)


def build_artifact(
    private_root: pathlib.Path,
    owner_config: pathlib.Path,
    policy_path: pathlib.Path,
) -> dict[str, Any]:
    profile = load_owner_profile(owner_config)
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    assumptions = profile.tax_reserve_planning_assumptions
    if profile.tax_residence_country_code != "NL":
        raise ValueError("Dutch Box 3 policy requires NL tax residence")
    if assumptions["assessment_year"] != policy["assessment_year"]:
        raise ValueError("owner assumptions and tax policy year differ")
    nav, source_row_count = _mandate_nav(private_root, policy["valuation_date"])
    result = calculate_reserve(nav, assumptions, policy)
    money = lambda value: float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {
        "schema_version": "1.0",
        "artifact": "provisional_nl_box3_tax_reserve",
        "owner_profile_id": profile.profile_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "assessment_year": policy["assessment_year"],
        "valuation_date": policy["valuation_date"],
        "currency": "EUR",
        "methodology": "all_mandate_nav_classified_as_investments_and_other_assets",
        "planning_assumptions": dict(assumptions),
        "calculation": {
            "mandate_nav_eur": money(nav),
            "box3_return_base_eur": money(result["return_base"]),
            "household_exemption_eur": money(result["exemption"]),
            "taxable_base_eur": money(result["taxable_base"]),
            "deemed_return_eur": money(result["deemed_return"]),
            "taxable_share": round(float(result["taxable_share"]), 8),
            "box3_income_eur": money(result["box3_income"]),
            "provisional_reserve_eur": money(result["reserve"]),
        },
        "policy": {
            "policy_id": policy["policy_id"],
            "deemed_return_rates": policy["deemed_return_rates"],
            "tax_rate": policy["tax_rate"],
            "exemption_per_person": policy["exemption_per_person"],
            "primary_source": policy["primary_source"],
            "status": policy["status"],
        },
        "evidence": {
            "broker_nav_source_row_count": source_row_count,
            "duplicate_valuation_rows_identical": source_row_count > 1,
        },
        "controls": {
            "reserve_retained_within_mandate": profile.tax_reserve_retained_within_mandate,
            "tax_payment_source": profile.tax_payment_source,
            "qualified_tax_review_required": True,
            "capital_deployment_authorized": False,
            "orders_created": False,
            "database_mutation_performed": False,
            "account_ids_included": False,
            "symbols_included": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Calculate provisional NL Box 3 reserve")
    parser.add_argument("--private-root", type=pathlib.Path, required=True)
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    parser.add_argument("--policy", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    args = parser.parse_args()
    result = build_artifact(args.private_root, args.owner_config, args.policy)
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "assessment_year": result["assessment_year"],
        "valuation_date": result["valuation_date"],
        "provisional_reserve_eur": result["calculation"]["provisional_reserve_eur"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
