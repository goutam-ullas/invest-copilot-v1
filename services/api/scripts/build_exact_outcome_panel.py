#!/usr/bin/env python3
"""Build the owner-private six-sleeve monthly EUR outcome panel."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy.exact_outcome_panel import (
    build_common_monthly_returns,
    policy_currency_rows,
    read_level_csv,
    verify_file,
    write_manifest,
    write_private_panel,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
PRIVATE_ROOT = REPO_ROOT / "services/api/.fund-account-truth" / OWNER_PROFILE_ID
ISSUER_ROOT = PRIVATE_ROOT / "issuer-market-data"
FX_PATH = PRIVATE_ROOT / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv"
FX_SHA256 = "f83d6a687db723d45588d50a2b2cdf103e8e108660a40dc9808a43e83cd82ca1"
ISSUER_MEASUREMENT_PATH = REPO_ROOT / "services/api/app/fund_policy/issuer_measurement.py"
ISSUER_MEASUREMENT_SHA256 = "9a052c7eadd7f3cef664b5da8878e696a8611937c7f905b239853250f13960ac"
ALIGNMENT_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage2-fx-calendar-date-research-acceptance-2026-08-04.json"
ALIGNMENT_ACCEPTANCE_SHA256 = "1ae143935814cea1085a94ef97e1c3dd879c94294e41ea8ac95d5f3fd396a087"

SOURCES = {
    "cash": ("cash-xtrackers-eur-overnight-1c", "EUR", "949747729a869f8a37db4c7aa02dee18f0c97aa3cb7b3c4127bc56ca12590b78"),
    "broad_commodities": ("commodities-ishares-diversified-swap-de", "EUR", "c7cf4550e574ff0698b562d04bd211211aa83a5e5c7d6ca01e5c2eb0ab425901"),
    "global_equity": ("global-equity-spdr-acwi-imi-acc", "USD", "064d54ca219550289478ff25f34e537a2460460cdd8aaf1a866687d1ad85823a"),
    "gold": ("gold-ishares-physical-gold-etc", "USD", "7210e51dedbc6b056f93ef48fb9c482b899f73de90ab749eadf021a7552ffc1a"),
    "inflation_linked_bonds": ("inflation-bonds-ishares-eur-linked", "EUR", "d1350ac61f45c070c7dd4c63bbdece1f9d7766c93bb7756ca4add41a361169f5"),
    "nominal_government_bonds": ("nominal-government-bonds-ishares-core-eur", "EUR", "dc24ad9c26a1123bce45298a92d7dabd97a7cd421ea015e5efa64feced1da83d"),
}


def main() -> int:
    verify_file(FX_PATH, FX_SHA256)
    verify_file(ISSUER_MEASUREMENT_PATH, ISSUER_MEASUREMENT_SHA256)
    verify_file(ALIGNMENT_ACCEPTANCE_PATH, ALIGNMENT_ACCEPTANCE_SHA256)
    fx_rows = read_level_csv(FX_PATH)
    series = {}
    bindings = {}
    for sleeve, (instrument_id, currency, lineage_sha256) in SOURCES.items():
        lineage_path = ISSUER_ROOT / f"{instrument_id}-lineage.json"
        history_path = ISSUER_ROOT / f"{instrument_id}-history.csv"
        verify_file(lineage_path, lineage_sha256)
        lineage = json.loads(lineage_path.read_text(encoding="utf-8"))
        verify_file(history_path, lineage["normalized_sha256"])
        series[sleeve] = policy_currency_rows(
            read_level_csv(history_path), source_currency=currency, fx_rows=fx_rows
        )
        bindings[sleeve] = {
            "instrument_id": instrument_id,
            "history_path": str(history_path.relative_to(REPO_ROOT)),
            "history_sha256": lineage["normalized_sha256"],
            "lineage_path": str(lineage_path.relative_to(REPO_ROOT)),
            "lineage_sha256": lineage_sha256,
            "source_currency": currency,
        }
    rows = build_common_monthly_returns(series)
    output_root = PRIVATE_ROOT / "strategic-outcomes"
    panel_path = output_root / "exact-core-monthly-eur-v2.csv"
    manifest = write_private_panel(
        panel_path,
        rows,
        owner_profile_id=OWNER_PROFILE_ID,
        source_bindings=bindings,
        fx_binding={
            "path": str(FX_PATH.relative_to(REPO_ROOT)),
            "sha256": FX_SHA256,
            "series_id": "DEXUSEU",
            "convention": "USD_per_EUR",
        },
        output_reference=str(panel_path.relative_to(REPO_ROOT)),
        dependency_bindings={
            "issuer_measurement": {
                "path": str(ISSUER_MEASUREMENT_PATH.relative_to(REPO_ROOT)),
                "sha256": ISSUER_MEASUREMENT_SHA256,
            },
            "calendar_date_research_alignment_acceptance": {
                "path": str(ALIGNMENT_ACCEPTANCE_PATH.relative_to(REPO_ROOT)),
                "sha256": ALIGNMENT_ACCEPTANCE_SHA256,
            },
        },
    )
    manifest_path = output_root / "exact-core-monthly-eur-v2-lineage.json"
    write_manifest(manifest_path, manifest)
    terminal_state = {
        "schema_version": "1.0",
        "artifact": "exact_instrument_monthly_EUR_outcome_panel_v2_terminal_state",
        "state": "COMPLETED",
        "private_output_sha256": manifest["output_sha256"],
        "private_lineage_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        "authority": {
            "research_evidence_constructed": True,
            "candidate_admission": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    terminal_path = output_root / "exact-core-monthly-eur-v2-terminal-state.json"
    write_manifest(terminal_path, terminal_state)
    receipt = {
        "schema_version": "1.0",
        "artifact": "exact_instrument_monthly_EUR_outcome_panel_public_receipt",
        "owner_profile_id": OWNER_PROFILE_ID,
        "methodology_version": manifest["methodology_version"],
        "private_output_sha256": manifest["output_sha256"],
        "private_lineage_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        "private_terminal_state_sha256": hashlib.sha256(terminal_path.read_bytes()).hexdigest(),
        "row_count": manifest["row_count"],
        "first_month": manifest["first_month"],
        "last_month": manifest["last_month"],
        "sleeves": manifest["sleeves"],
        "contains_observations": False,
        "status": "RESEARCH_CANDIDATE_V2_PENDING_INDEPENDENT_REVIEW",
        "authority": {
            "historical_outcome_research": True,
            "candidate_admission": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
