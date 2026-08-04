"""Fetch a fixed official issuer history into owner-private evidence storage."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.issuer_history import (  # noqa: E402
    MAX_SOURCE_BYTES,
    SOURCES,
    FetchedIssuerSource,
    fetch_official_source,
    fetch_and_archive_share_split_evidence,
    parse_official_history,
    write_private_issuer_history,
)
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only official issuer-history fetch")
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    parser.add_argument("--instrument-id", choices=sorted(SOURCES), required=True)
    parser.add_argument(
        "--raw-file", type=pathlib.Path,
        help="Explicit issuer export for sources that cannot be fetched by a stable direct URL",
    )
    args = parser.parse_args()

    profile = load_owner_profile(args.owner_config)
    source = SOURCES[args.instrument_id]
    if args.raw_file:
        raw = args.raw_file.read_bytes()
        if not raw or len(raw) > MAX_SOURCE_BYTES:
            raise ValueError("issuer export is empty or exceeds the size limit")
        if not raw.startswith(b"PK\x03\x04"):
            raise ValueError("issuer export is not an XLSX file")
        retrieved_at = datetime.fromtimestamp(
            args.raw_file.stat().st_mtime, tz=timezone.utc
        ).isoformat()
        fetched = FetchedIssuerSource(
            raw=raw,
            requested_url=source.source_url,
            final_url=source.source_url,
            redirect_urls=(),
            content_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
            retrieved_at=retrieved_at,
            local_export_name=args.raw_file.name,
            retrieval_time_basis="local_export_file_mtime",
        )
    else:
        fetched = fetch_official_source(source)
    observations = parse_official_history(source, fetched.raw)
    private_root = (
        pathlib.Path(__file__).resolve().parents[1]
        / ".fund-account-truth"
        / profile.profile_id
        / "issuer-market-data"
    )
    if source.share_splits:
        fetch_and_archive_share_split_evidence(private_root, source)
    lineage = write_private_issuer_history(private_root, source, fetched, observations)
    print(json.dumps(lineage, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
