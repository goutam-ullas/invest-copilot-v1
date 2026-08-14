#!/usr/bin/env python3
"""Build all 135 research-only pre-inception proxy sensitivity panels."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

REPO_ROOT = Path(__file__).resolve().parents[3]
DEPENDENCY_HASHES = {
    "services/api/app/fund_policy/exact_outcome_panel.py": "c40c630a5fcd876f03645db351315ab0045e02b42d1b90687294810e96a9ef76",
    "services/api/app/fund_policy/issuer_measurement.py": "9a052c7eadd7f3cef664b5da8878e696a8611937c7f905b239853250f13960ac",
    "services/api/app/fund_policy/pre_inception_proxy_evidence.py": "c33532d1231d12de6b714cb941a93aab03e8179c7b3fac7bc882c47605ffca2b",
}
for _relative, _expected in DEPENDENCY_HASHES.items():
    if hashlib.sha256((REPO_ROOT / _relative).read_bytes()).hexdigest() != _expected:
        raise RuntimeError(f"construction dependency hash differs: {_relative}")

from app.fund_policy.exact_outcome_panel import policy_currency_rows, read_level_csv, verify_file  # noqa: E402
from app.fund_policy.extended_outcome_panel import (  # noqa: E402
    assemble_extended_rows,
    bond_proxy_returns,
    market_proxy_returns,
    monthly_level_returns,
    validate_constructed_rows,
    variant_definitions,
)
from app.fund_policy.pre_inception_proxy_evidence import (  # noqa: E402
    canonical_csv_bytes, canonical_json_bytes, publish_private_directory,
    sha256_bytes, write_once,
)


OWNER = "pilot_project_owner_personal_fund"
PRIVATE_OWNER = REPO_ROOT / "services/api/.fund-account-truth" / OWNER
EVIDENCE_ROOT = PRIVATE_OWNER / "strategic-proxies/evidence-v1"
OUTPUT_ROOT = PRIVATE_OWNER / "strategic-outcomes/extended-panels-v1"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/extended-EUR-outcome-panels-v1-public-receipt-2026-08-10.json"
TERMINAL_STATE = REPO_ROOT / "docs/fund/extended-EUR-outcome-panels-v1-terminal-state-2026-08-10.json"
CONTRACT = REPO_ROOT / "docs/fund/pre-inception-proxy-contract-v1-2026-08-10.json"
CONTRACT_SHA256 = "7a1ac9b915807f4af49f48cbd6e725709ad29caf6d32ac3537fbef828e871cee"
MARKET_EXTRACT = EVIDENCE_ROOT / "market-total-return-extract.csv"
MARKET_SHA256 = "d83d8648400d12b98bbc75eedc69ff35db28e71c12caf68eb070d8e68bf6ae91"
MACRO_EXTRACT = EVIDENCE_ROOT / "ecb-yield-vintage-extract.csv"
MACRO_SHA256 = "bbc9e14e24edc03a9b686b8415ee52ea10776ef5f277c101daf3706e0ee52e1b"
FX_PATH = PRIVATE_OWNER / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv"
FX_SHA256 = "f83d6a687db723d45588d50a2b2cdf103e8e108660a40dc9808a43e83cd82ca1"
EXACT_PANEL = PRIVATE_OWNER / "strategic-outcomes/exact-core-monthly-eur-v2.csv"
EXACT_PANEL_SHA256 = "31d6261b5e949fa2fe198773a7cef4dda5f28ab23be4a4fb1914433e0fecf770"
ISSUER_ROOT = PRIVATE_OWNER / "issuer-market-data"
SOURCES = {
    "cash": ("cash-xtrackers-eur-overnight-1c", "EUR", "ad43e63a9fca1876026c0f589c9f248b96eb8cfbbe0f8f021899c4c905bbad2e"),
    "broad_commodities": ("commodities-ishares-diversified-swap-de", "EUR", "46d9bc27e30b3669a20b3b8143a3e6a4c5800a05350eb312659567c7df4b245d"),
    "global_equity": ("global-equity-spdr-acwi-imi-acc", "USD", "d2613992ae84ba58f586c1aa7182697cc4f290dc1136556b7c514e8439fe0f5b"),
    "gold": ("gold-ishares-physical-gold-etc", "USD", "af8d7ec8a2cac3e8cf19d00cddede5dde59cb8c7b7d6b67362d659d95622c7d5"),
    "inflation_linked_bonds": ("inflation-bonds-ishares-eur-linked", "EUR", "57826ad350eab0e7bf3c73e5c8a77586665e279881667935aa23eed52f1f20b3"),
    "nominal_government_bonds": ("nominal-government-bonds-ishares-core-eur", "EUR", "df48adfd392e8036565220766b62a8336ee97454afb815a1c8120dfe5a825eed"),
}
SLEEVES = ("broad_commodities", "cash", "global_equity", "gold", "inflation_linked_bonds", "nominal_government_bonds")
FIELDS = (
    "variant_id", "month",
    *(field for sleeve in SLEEVES for field in (f"return_{sleeve}", f"source_date_{sleeve}")),
    "source_kind", "source_date_min", "source_date_max", "source_date_spread_days",
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def build_public(lineage: dict[str, object], lineage_bytes: bytes) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "artifact": "extended_EUR_outcome_panels_v1_public_receipt",
        "owner_profile_id": OWNER,
        "contract_sha256": CONTRACT_SHA256,
        "private_panel_sha256": lineage["panel_sha256"],
        "private_lineage_sha256": sha256_bytes(lineage_bytes),
        "row_count": lineage["row_count"], "variant_count": 135, "months_per_variant": 227,
        "first_month": "2007-09", "last_month": "2026-07",
        "exact_panel_unchanged_from": "2011-06",
        "contains_economic_values": False,
        "authority": {"historical_outcome_research": True, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }


def finish_publication_from_private() -> int:
    panel_path = OUTPUT_ROOT / "extended-panels.csv"
    lineage_path = OUTPUT_ROOT / "lineage.json"
    panel_bytes = panel_path.read_bytes()
    lineage_bytes = lineage_path.read_bytes()
    lineage = json.loads(lineage_bytes)
    if set(lineage) != {
        "schema_version", "artifact", "owner_profile_id", "contract_sha256",
        "panel_sha256", "row_count", "variant_count", "months_per_variant",
        "first_month", "last_month", "exact_panel_unchanged_from",
        "variant_definitions", "bindings", "controls",
    }:
        raise ValueError("private extended-panel lineage schema differs")
    if lineage["schema_version"] != "1.0" or lineage["artifact"] != "private_extended_EUR_outcome_panels_v1" or lineage["owner_profile_id"] != OWNER or lineage["contract_sha256"] != CONTRACT_SHA256:
        raise ValueError("private extended-panel lineage identity differs")
    if sha256_bytes(panel_bytes) != lineage["panel_sha256"] or lineage["row_count"] != 135 * 227 or lineage["variant_count"] != 135 or lineage["months_per_variant"] != 227:
        raise ValueError("private extended-panel hashes or dimensions differ")
    if lineage["bindings"]["exact_panel_v2_sha256"] != EXACT_PANEL_SHA256 or lineage["controls"] != {
        "contains_private_economic_values": True, "variant_selection_performed": False,
        "candidate_admission": False, "allocation": False, "deployment": False,
        "orders": False, "trades": False,
    }:
        raise ValueError("private extended-panel bindings or controls differ")
    public = build_public(lineage, lineage_bytes)
    public_bytes = json.dumps(public, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    if PUBLIC_RECEIPT.exists():
        if PUBLIC_RECEIPT.read_bytes() != public_bytes:
            raise ValueError("existing public extended-panel receipt differs")
    else:
        write_once(PUBLIC_RECEIPT, public_bytes)
    terminal = {
        "schema_version": "1.0", "artifact": "extended_EUR_outcome_panels_v1_terminal_state",
        "state": "COMPLETED", "public_receipt_sha256": sha256_bytes(public_bytes),
        "private_panel_sha256": lineage["panel_sha256"], "private_lineage_sha256": sha256_bytes(lineage_bytes),
        "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False,
    }
    if TERMINAL_STATE.exists():
        raise FileExistsError("extended panel construction is already complete")
    write_once(TERMINAL_STATE, json.dumps(terminal, indent=2, sort_keys=True).encode("utf-8") + b"\n")
    print(json.dumps(public, indent=2, sort_keys=True))
    return 0


def main() -> int:
    for path, expected in (
        (CONTRACT, CONTRACT_SHA256), (MARKET_EXTRACT, MARKET_SHA256),
        (MACRO_EXTRACT, MACRO_SHA256), (FX_PATH, FX_SHA256),
        (EXACT_PANEL, EXACT_PANEL_SHA256),
    ):
        verify_file(path, expected)
    if TERMINAL_STATE.exists():
        raise FileExistsError("extended panel construction is already complete")
    if OUTPUT_ROOT.exists():
        return finish_publication_from_private()
    if PUBLIC_RECEIPT.exists():
        raise ValueError("public receipt exists without recoverable private output")
    fx_rows = read_level_csv(FX_PATH)
    market, market_dates = market_proxy_returns(read_csv(MARKET_EXTRACT), fx_rows)
    bonds, bond_dates = bond_proxy_returns(read_csv(MACRO_EXTRACT))
    individual_exact = {}
    issuer_bindings = {}
    for sleeve, (instrument, currency, expected_hash) in SOURCES.items():
        path = ISSUER_ROOT / f"{instrument}-history.csv"
        verify_file(path, expected_hash)
        levels = policy_currency_rows(read_level_csv(path), source_currency=currency, fx_rows=fx_rows)
        individual_exact[sleeve] = monthly_level_returns(levels)
        issuer_bindings[sleeve] = {
            "path": str(path.relative_to(REPO_ROOT)), "sha256": expected_hash,
            "source_currency": currency,
        }
    exact_rows = read_csv(EXACT_PANEL)
    exact_panel = {row["month"]: {key: value for key, value in row.items() if key != "month"} for row in exact_rows}
    variants = variant_definitions()
    rows = assemble_extended_rows(
        variants=variants, market=market, market_dates=market_dates, bonds=bonds,
        bond_dates=bond_dates, individual_exact=individual_exact, exact_panel=exact_panel,
    )
    expected_rows = 135 * 227
    if len(rows) != expected_rows:
        raise ValueError("extended panel row count differs")
    validate_constructed_rows(rows, variants, exact_panel)
    panel_bytes = canonical_csv_bytes(rows, FIELDS)
    panel_sha = sha256_bytes(panel_bytes)
    lineage = {
        "schema_version": "1.0",
        "artifact": "private_extended_EUR_outcome_panels_v1",
        "owner_profile_id": OWNER,
        "contract_sha256": CONTRACT_SHA256,
        "panel_sha256": panel_sha,
        "row_count": len(rows),
        "variant_count": len(variants),
        "months_per_variant": 227,
        "first_month": "2007-09",
        "last_month": "2026-07",
        "exact_panel_unchanged_from": "2011-06",
        "variant_definitions": variants,
        "bindings": {
            "market_extract_sha256": MARKET_SHA256,
            "macro_extract_sha256": MACRO_SHA256,
            "FX_sha256": FX_SHA256,
            "exact_panel_v2_sha256": EXACT_PANEL_SHA256,
            "issuer_histories": issuer_bindings,
        },
        "controls": {
            "contains_private_economic_values": True,
            "variant_selection_performed": False,
            "candidate_admission": False,
            "allocation": False, "deployment": False, "orders": False, "trades": False,
        },
    }
    lineage_bytes = canonical_json_bytes(lineage) + b"\n"
    publish_private_directory(OUTPUT_ROOT, {
        "extended-panels.csv": panel_bytes,
        "lineage.json": lineage_bytes,
    })
    return finish_publication_from_private()


if __name__ == "__main__":
    raise SystemExit(main())
