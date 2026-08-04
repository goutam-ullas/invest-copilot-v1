"""Fetch and build the owner-private ECB overnight cash benchmark candidate."""

from __future__ import annotations

import argparse
import csv
import io
import json
import pathlib
import sys
from datetime import date

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.cash_benchmark import (  # noqa: E402
    build_cash_benchmark,
    write_private_cash_benchmark,
)
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402


ECB_SERIES = {
    "eonia": "https://data-api.ecb.europa.eu/service/data/EON/D.EONIA_TO.RATE",
    "estr": "https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2X2A25.WT",
}


def _fetch(url: str) -> bytes:
    response = requests.get(
        url, params={"format": "csvdata", "startPeriod": "2007-05-25"}, timeout=60
    )
    response.raise_for_status()
    if not response.content or len(response.content) > 10_000_000:
        raise ValueError("ECB response is empty or exceeds the size limit")
    return response.content


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    args = parser.parse_args()
    profile = load_owner_profile(args.owner_config)
    if profile.objective_currency != "EUR":
        raise ValueError("ECB cash benchmark requires an EUR policy mandate")
    raw = {name: _fetch(url) for name, url in ECB_SERIES.items()}
    parsed = {
        name: list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))
        for name, content in raw.items()
    }
    rows = build_cash_benchmark(
        parsed["eonia"], parsed["estr"], as_of_date=date.today()
    )
    private_root = (
        pathlib.Path(__file__).resolve().parents[1]
        / ".fund-account-truth"
        / profile.profile_id
        / "cash-benchmark"
    )
    private_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, content in raw.items():
        raw_path = private_root / f"ecb-{name}-raw.csv"
        raw_path.write_bytes(content)
        raw_path.chmod(0o600)
    manifest = write_private_cash_benchmark(
        private_root, rows=rows, eonia_raw=raw["eonia"], estr_raw=raw["estr"]
    )
    print(json.dumps({
        "ok": True,
        "owner_profile_id": profile.profile_id,
        "series": manifest,
        "canonical_database_mutation_performed": False,
        "capital_deployment_authorized": False,
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
