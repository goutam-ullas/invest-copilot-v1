"""Ingest FRED/ALFRED release vintages for the account-independent foundation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.account_independent_foundation import (  # noqa: E402
    DEFAULT_RESEARCH_CONFIG,
    load_research_config,
)
from app.fund_policy.fred_vintages import (  # noqa: E402
    FredVintageClient,
    ingest_fred_vintages,
    summarize_fred_vintages,
)
from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import (  # noqa: E402
    upgrade as ensure_schema,
)
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


EXTRA_RESEARCH_SERIES = ("BAMLH0A0HYM2", "NFCI", "STLFSI4")


def _hash(payload) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=pathlib.Path, default=DEFAULT_RESEARCH_CONFIG)
    parser.add_argument("--series", action="append", default=[])
    parser.add_argument("--json-out", type=pathlib.Path)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--chunk-size", type=int, default=50)
    parser.add_argument("--include-revisions", action="store_true")
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()

    _ensure_env()
    config = load_research_config(args.config)
    configured = {
        str(value)
        for spec in config["factor_series"].values()
        for key, value in spec.items()
        if key in {"series_id", "secondary_series_id"} and value
    }
    series_ids = args.series or sorted(configured | set(EXTRA_RESEARCH_SERIES))

    from app.db import get_engine

    api_key = os.getenv("FRED_API_KEY", "").strip()
    if not args.report_only and not api_key:
        raise SystemExit("FRED_API_KEY is required")
    engine = get_engine()
    if args.report_only:
        with engine.connect() as conn:
            result = summarize_fred_vintages(
                conn, research_profile_id=config["research_profile_id"]
            )
        if args.json_out:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0

    client = FredVintageClient(
        api_key, timeout=args.timeout, vintage_chunk_size=args.chunk_size
    )
    with engine.begin() as conn:
        ensure_schema(conn)
    result = {
        "research_profile_id": config["research_profile_id"],
        "source_id": "fred_alfred",
        "series_count": 0,
        "vintage_rows": 0,
        "observation_mode": "all_revisions" if args.include_revisions else "initial_release_only",
        "series": {},
    }
    for series_id in series_ids:
        print(json.dumps({"status": "fetching", "series_id": series_id}), flush=True)
        with engine.begin() as conn:
            series_result = ingest_fred_vintages(
                conn,
                client=client,
                research_profile_id=config["research_profile_id"],
                source_registry_hash=_hash(config["source_registry"]),
                series_ids=[series_id],
                include_revisions=args.include_revisions,
            )
        result["series"].update(series_result["series"])
        result["series_count"] += series_result["series_count"]
        result["vintage_rows"] += series_result["vintage_rows"]
        print(json.dumps({
            "status": "committed",
            "series_id": series_id,
            "vintage_rows": series_result["vintage_rows"],
        }), flush=True)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
