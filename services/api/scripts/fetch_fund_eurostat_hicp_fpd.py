"""Fetch private Eurostat first-published Netherlands HICP gap evidence."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.eurostat_hicp import (  # noqa: E402
    add_eurostat_current_snapshot,
    fetch_eurostat_current,
    fetch_eurostat_fpd,
    fetch_release_date_evidence,
    parse_eurostat_fpd,
    write_private_eurostat_fpd,
)
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402
from app.fund_policy.measurement_config import load_measurement_profile  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    args = parser.parse_args()
    owner = load_owner_profile(args.owner_config)
    measurement = load_measurement_profile()
    if measurement.owner_profile_id != owner.profile_id:
        raise ValueError("owner and measurement profile mismatch")
    raw = fetch_eurostat_fpd()
    current_raw = fetch_eurostat_current()
    retrieved_at = datetime.now(timezone.utc).isoformat()
    rows = add_eurostat_current_snapshot(
        parse_eurostat_fpd(raw), current_raw, retrieved_at=retrieved_at
    )
    root = (
        pathlib.Path(__file__).resolve().parents[1] / ".fund-account-truth"
        / owner.profile_id / "inflation-vintages"
    )
    lineage = write_private_eurostat_fpd(
        root, raw, current_raw, rows, retrieved_at=retrieved_at,
        owner_profile_id=owner.profile_id,
        measurement_profile_id=measurement.profile_id,
        release_date_evidence=fetch_release_date_evidence(),
    )
    print(json.dumps(lineage, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
