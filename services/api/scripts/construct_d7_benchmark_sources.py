#!/usr/bin/env python3
"""Construct the owner-private D7 benchmark source package and public receipt."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.strategic_measurement_d7_benchmarks import source_manifest  # noqa: E402


OWNER = "pilot_project_owner_personal_fund"
PRIVATE_ROOT = ROOT / "services/api/.fund-account-truth" / OWNER / "d7-measurement"
PUBLIC_RECEIPT = ROOT / "docs/fund/strategic-measurement-d7-source-package-receipt-v2-2026-08-15.json"


def _canonical_bytes(payload: object) -> bytes:
    return (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")


def _write_once(path: Path, data: bytes) -> None:
    if path.exists():
        if path.read_bytes() != data:
            raise RuntimeError(f"immutable D7 artifact differs: {path.name}")
        return
    pending = path.with_name(f".{path.name}.pending")
    pending.write_bytes(data)
    try:
        pending.rename(path)
    finally:
        if pending.exists():
            pending.unlink()


def _binding(reference: str, expected_sha256: str) -> dict:
    path = ROOT / reference
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha256:
        raise RuntimeError(f"D7 lineage binding differs: {reference}")
    return {"reference": reference, "sha256": expected_sha256}


def _export_spy(path: Path) -> dict:
    from dotenv import dotenv_values
    from sqlalchemy import create_engine, text

    env = dotenv_values(ROOT / "services/.env")
    database_url = env.get("DATABASE_URL") or env.get("NEON_CONN_STR")
    if not database_url:
        raise RuntimeError("owner-controlled Neon connection is unavailable")
    query = text("""
        SELECT substr(CAST(ts AS text),1,10) AS day,
               MIN(close_tr) AS minimum_value,
               MAX(close_tr) AS maximum_value,
               COUNT(*) AS physical_rows,
               string_agg(DISTINCT source, ',' ORDER BY source) AS row_sources
        FROM market_price_daily
        WHERE symbol='SPY' AND region='us' AND close_tr IS NOT NULL
        GROUP BY day
        ORDER BY day
    """)
    with create_engine(str(database_url)).connect() as connection:
        rows = connection.execute(query).fetchall()
    if not rows or any(float(row.minimum_value) != float(row.maximum_value) for row in rows):
        raise RuntimeError("SPY same-date total-return values differ")
    handle = io.StringIO(newline="")
    writer = csv.writer(handle, lineterminator="\n")
    writer.writerow(("date", "value"))
    writer.writerows((row.day, format(float(row.minimum_value), ".17g")) for row in rows)
    _write_once(path, handle.getvalue().encode("utf-8"))
    return {
        "table": "market_price_daily",
        "filter": "symbol=SPY;region=us;close_tr IS NOT NULL",
        "date_collapse": "same_UTC_date_duplicates_require_identical_close_tr_then_one_value",
        "physical_row_count": sum(int(row.physical_rows) for row in rows),
        "canonical_date_count": len(rows),
        "row_sources": sorted({source for row in rows for source in str(row.row_sources).split(",")}),
        "adjustment_semantics": "yfinance_auto_adjust_true_total_return_close_as_documented_by_backfill_close_tr",
        "known_limit": "mutable_normalized_archive_not_provider_raw_payload; historical rows may rebase on later full refresh",
    }


def main() -> None:
    PRIVATE_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    PRIVATE_ROOT.chmod(0o700)
    spy_path = PRIVATE_ROOT / "spy-neon-total-return-snapshot-v2.csv"
    spy_database_lineage = _export_spy(spy_path)
    definitions = (
        (
            "spyi_official_accumulating_nav_usd",
            ROOT / "services/api/.fund-account-truth" / OWNER / "issuer-market-data/global-equity-spdr-acwi-imi-acc-history.csv",
            "USD accumulating-share-class NAV level",
            "issuer_nav_total_return_before_owner_implementation_costs",
            "owner_private_official_issuer_research",
            [_binding("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/global-equity-spdr-acwi-imi-acc-lineage.json", "064d54ca219550289478ff25f34e537a2460460cdd8aaf1a866687d1ad85823a")],
        ),
        (
            "eunh_official_growth_10000_eur",
            ROOT / "services/api/.fund-account-truth" / OWNER / "issuer-market-data/nominal-government-bonds-ishares-core-eur-history.csv",
            "EUR distribution-inclusive growth-of-10000 level",
            "issuer_total_return_before_owner_implementation_costs",
            "owner_private_official_issuer_research",
            [_binding("services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/nominal-government-bonds-ishares-core-eur-lineage.json", "dc24ad9c26a1123bce45298a92d7dabd97a7cd421ea015e5efa64feced1da83d")],
        ),
        (
            "fred_dexuseu_usd_per_eur",
            ROOT / "services/api/.fund-account-truth" / OWNER / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv",
            "USD per EUR spot reference-rate level",
            "exact_date_fx_translation_input_not_a_return_series",
            "owner_private_official_public_source_research",
            [_binding("docs/fund/stage3-outcome-FX-policy-v3-research-reconciliation-v27-terminal-state-2026-08-10.json", "521a312969bf71d83ef5319e80baf52f9e5935558be0de9e3b1b42c7bc10b6ff")],
        ),
        (
            "ecb_eonia_estr_plus_8_5bp_cash",
            ROOT / "services/api/.fund-account-truth" / OWNER / "cash-benchmark/ecb-eonia-estr-85-cash-benchmark.csv",
            "EUR synthetic gross cash accumulation index level",
            "eonia_then_estr_plus_8_5bp_act_360_not_investable_instrument",
            "owner_private_official_public_source_research",
            [_binding("services/api/.fund-account-truth/pilot_project_owner_personal_fund/cash-benchmark/ecb-eonia-estr-85-cash-benchmark-lineage.json", "8a1d64a305fea2b4a9b4a7373e3133b7e108d88733b9dae508a4d085e8dca63c")],
        ),
        (
            "spy_neon_investable_sp500_proxy_usd",
            spy_path,
            "USD distribution-adjusted SPY total-return level",
            "investable_proxy_total_return_not_official_sp500_index",
            "owner_private_neon_research_no_raw_redistribution",
            [
                _binding("docs/fund/historical-outcome-lineage-census-v1-2026-08-10.json", "29d2af8d0b35002d49c7429f0fdb8f522216201044afc86d212dab79a28d9026"),
                _binding("services/api/scripts/backfill_close_tr.py", "a868d3fc0d121342f69a70fb167730394fadaa3522c837d714d1fef2c4f0a0e1"),
                _binding("services/api/app/migrations/versions/v20260801_0233_market_price_close_tr.py", "3876e23490e9a5d8772c84e59c24b651c1cbc7c971e4b57fbb2c7f1d5fa85216"),
            ],
        ),
    )
    manifests = []
    for source_id, path, units, convention, rights, lineage_bindings in definitions:
        manifest = source_manifest(
            path,
            source_id=source_id,
            units_interpretation=units,
            return_convention=convention,
            rights_label=rights,
        )
        manifest["lineage_bindings"] = lineage_bindings
        if source_id == "spy_neon_investable_sp500_proxy_usd":
            manifest["database_lineage"] = spy_database_lineage
        manifests.append(manifest)
    package = {
        "schema_version": "1.0",
        "artifact": "d7_owner_private_benchmark_source_package",
        "owner_profile_id": OWNER,
        "status": "CONSTRUCTED_REQUIRES_SUBSTANTIVE_CONTENT_SANITY_REVIEW",
        "sources": manifests,
        "authority": {
            "selection": False, "ranking": False, "metric_admission": False,
            "automatic_portfolio_use": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False,
        },
    }
    private_path = PRIVATE_ROOT / "benchmark-source-package-v2.json"
    private_bytes = _canonical_bytes(package)
    _write_once(private_path, private_bytes)
    private_hash = hashlib.sha256(private_bytes).hexdigest()
    receipt = {
        "schema_version": "1.0",
        "artifact": "d7_benchmark_source_package_public_receipt",
        "owner_profile_id": OWNER,
        "as_of_date": "2026-08-15",
        "status": "SOURCE_PACKAGE_CONSTRUCTED_NOT_METRIC_ADMISSION",
        "private_package_sha256": private_hash,
        "sources": [
            {
                "source_id": item["source_id"],
                "source_sha256": item["source_sha256"],
                "first_date": item["period"]["first_date"],
                "last_date": item["period"]["last_date"],
                "observation_count": item["period"]["observation_count"],
                "units_interpretation": item["semantics"]["units_interpretation"],
            }
            for item in manifests
        ],
        "required_next_gate": "independent_reviewer_countersigns_private_first_last_range_sign_and_units",
        "authority": package["authority"],
    }
    _write_once(PUBLIC_RECEIPT, _canonical_bytes(receipt))
    print(json.dumps({"private_package_sha256": private_hash, "public_receipt": str(PUBLIC_RECEIPT)}, sort_keys=True))


if __name__ == "__main__":
    main()
