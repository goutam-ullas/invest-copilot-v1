"""Create a private, read-only canonical publication preflight package."""

from __future__ import annotations

import argparse
import csv
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.canonical_publication import (  # noqa: E402
    build_publication_rows,
    publication_summary,
)
from app.fund_policy.issuer_history import SOURCES  # noqa: E402
from app.fund_policy.measurement_config import load_measurement_profile  # noqa: E402
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    parser.add_argument("--measurement-config", type=pathlib.Path, required=True)
    parser.add_argument("--private-out", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    args = parser.parse_args()
    owner = load_owner_profile(args.owner_config)
    profile = load_measurement_profile(args.measurement_config)
    benchmark_by_sleeve = {
        item["id"]: item for item in profile.payload["policy_benchmarks"]
    }
    private_root = pathlib.Path(__file__).resolve().parents[1] / ".fund-account-truth" / owner.profile_id
    publication_rows = []
    series_summary = []
    for source in SOURCES.values():
        benchmark = benchmark_by_sleeve[source.sleeve]
        candidate = private_root / "issuer-measurement" / f"{source.instrument_id}-policy-eur.csv"
        lineage = private_root / "issuer-measurement" / f"{source.instrument_id}-policy-lineage.json"
        rows, candidate_lineage = build_publication_rows(
            candidate, lineage,
            measurement_profile_id=profile.profile_id,
            series_id=benchmark["series_id"],
            source_provider=benchmark["provider"],
            instrument_id=source.instrument_id,
            sleeve=source.sleeve,
            policy_currency=profile.policy_currency,
        )
        publication_rows.extend(rows)
        series_summary.append({
            "sleeve": source.sleeve,
            "instrument_id": source.instrument_id,
            "series_id": benchmark["series_id"],
            "row_count": len(rows),
            "first_date": rows[0]["observation_date"],
            "last_date": rows[-1]["observation_date"],
            "same_valuation_timestamp_verified": candidate_lineage["controls"]["same_valuation_timestamp_verified"],
            "decision_status": benchmark["decision_status"],
        })
    args.private_out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with args.private_out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=publication_rows[0].keys())
        writer.writeheader()
        writer.writerows(publication_rows)
    os.chmod(args.private_out, 0o600)
    summary = publication_summary(
        owner_profile_id=owner.profile_id,
        measurement_profile_id=profile.profile_id,
        series=series_summary,
        row_count=len(publication_rows),
    )
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
