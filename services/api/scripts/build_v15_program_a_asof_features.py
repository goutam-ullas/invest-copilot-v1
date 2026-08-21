#!/usr/bin/env python3
"""Build the outcome-blind, next-month-lagged Program A rate feature panel."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_program_a_asof_features import (  # noqa: E402
    build_lagged_linker_features,
)


OWNER_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
SOURCE_ROOT = OWNER_ROOT / "v15-program-a-v3-official-sources-v1"
SOURCE = SOURCE_ROOT / "bundesbank-linker-benchmark-monthly.csv"
OUTPUT_ROOT = OWNER_ROOT / "v15-program-a-v3-asof-features-v1"
OUTPUT = OUTPUT_ROOT / "rates-asof-panel.csv"
ACQUISITION = ROOT / "docs/fund/v15-program-a-v3-official-source-acquisition-receipt-v1-2026-08-21.json"
RECEIPT = ROOT / "docs/fund/v15-program-a-v3-asof-feature-receipt-v1-2026-08-21.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    if OUTPUT.exists() or RECEIPT.exists():
        raise FileExistsError("as-of feature output is write-once")
    acquisition = json.loads(ACQUISITION.read_text())
    expected = acquisition["bundesbank"]["derived_artifacts"][SOURCE.name]["sha256"]
    if sha256(SOURCE) != expected:
        raise ValueError("source does not match official acquisition receipt")
    with SOURCE.open(newline="", encoding="utf-8") as handle:
        features = build_lagged_linker_features(list(csv.DictReader(handle)))
    OUTPUT_ROOT.mkdir(mode=0o700, exist_ok=True)
    with OUTPUT.open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(features[0]))
        writer.writeheader()
        writer.writerows(features)
    OUTPUT.chmod(0o600)
    switch_rows = [row for row in features if row["linker_switch"] == 1]
    receipt = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_v3_asof_feature_receipt_v1",
        "status": "RATES_ASOF_PANEL_BUILT_REVIEW_PENDING",
        "bindings": {
            "acquisition_receipt_sha256": sha256(ACQUISITION),
            "source_sha256": expected,
            "output_sha256": sha256(OUTPUT),
        },
        "panel": {
            "rows": len(features),
            "first_origin": features[0]["forecast_origin_month"],
            "last_origin": features[-1]["forecast_origin_month"],
            "lag_rule": "following_month_end",
            "linker_switches": len(switch_rows),
            "residual_maturity_years": {
                "minimum": min(row["linker_residual_years"] for row in features),
                "maximum": max(row["linker_residual_years"] for row in features),
            },
            "content_sanity": {
                field: {
                    "minimum": min(float(row[field]) for row in features),
                    "maximum": max(float(row[field]) for row in features),
                }
                for field in (
                    "nearest_linker_real_yield_percent",
                    "matched_nominal_yield_percent",
                    "nominal_real_yield_spread_percent",
                )
            },
        },
        "evidence_boundary": {
            "pit_claim": "Bundesbank archived month-end bond observations are withheld until the following month-end; linker identity, residual maturity and switches remain explicit.",
            "not_constant_maturity": True,
            "spread_not_pure_expected_inflation": True,
            "ecb_curve_consumed": False,
            "outcomes_accessed": False,
        },
        "authority": {
            "model_construction": False,
            "calibration": False,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": receipt["status"], "rows": len(features)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
