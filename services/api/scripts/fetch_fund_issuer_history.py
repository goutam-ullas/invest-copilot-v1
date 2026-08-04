"""Fetch a fixed official issuer history into owner-private evidence storage."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.issuer_history import (  # noqa: E402
    SOURCES,
    fetch_official_source,
    parse_official_history,
    write_private_issuer_history,
)
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only official issuer-history fetch")
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    parser.add_argument("--instrument-id", choices=sorted(SOURCES), required=True)
    args = parser.parse_args()

    profile = load_owner_profile(args.owner_config)
    source = SOURCES[args.instrument_id]
    fetched = fetch_official_source(source)
    observations = parse_official_history(source, fetched.raw)
    private_root = (
        pathlib.Path(__file__).resolve().parents[1]
        / ".fund-account-truth"
        / profile.profile_id
        / "issuer-market-data"
    )
    lineage = write_private_issuer_history(private_root, source, fetched, observations)
    print(json.dumps(lineage, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
