"""Build owner-private EUR series candidates without mutating canonical tables."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import pathlib
import sys

from sqlalchemy import text

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.issuer_history import SOURCES  # noqa: E402
from app.fund_policy.issuer_measurement import (  # noqa: E402
    build_policy_currency_series,
    validate_issuer_history_lineage,
    write_private_policy_series,
)
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402


def _load_service_env() -> None:
    from dotenv import load_dotenv

    load_dotenv(pathlib.Path(__file__).resolve().parents[2] / ".env", override=False)


def _csv_rows(path: pathlib.Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def main() -> int:
    parser = argparse.ArgumentParser(description="Build private issuer EUR measurement candidates")
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    args = parser.parse_args()
    _load_service_env()
    from app.db import get_engine

    profile = load_owner_profile(args.owner_config)
    if profile.objective_currency != "EUR":
        raise ValueError("this methodology currently supports EUR policy mandates only")
    owner_root = (
        pathlib.Path(__file__).resolve().parents[1]
        / ".fund-account-truth"
        / profile.profile_id
    )
    issuer_root = owner_root / "issuer-market-data"
    output_root = owner_root / "issuer-measurement"
    with get_engine().connect() as connection:
        base_fx = connection.execute(text("""
            SELECT CAST(date AS DATE) AS date, value, source_ref, payload_json
            FROM macro_fred_series
            WHERE series_id='DEXUSEU'
            ORDER BY date
        """)).mappings().all()
        vintage_fx = connection.execute(text("""
            SELECT observation_date AS date, value, source_payload_hash AS content_hash
            FROM fund_macro_source_vintages
            WHERE series_id='DEXUSEU'
              AND available_at <= CURRENT_TIMESTAMP
            ORDER BY observation_date, available_at DESC
        """)).mappings().all()
    latest_fx = {
        str(row["date"])[:10]: {
            "value": row["value"],
            "content_hash": hashlib.sha256(json.dumps({
                "series_id": "DEXUSEU",
                "date": str(row["date"])[:10],
                "value": float(row["value"]),
                "source_ref": str(row["source_ref"] or ""),
                "payload_json": row["payload_json"],
            }, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "lineage_tier": "fred_standard_history",
        }
        for row in base_fx
    }
    latest_vintage_fx = {}
    for row in vintage_fx:
        key = str(row["date"])[:10]
        latest_vintage_fx.setdefault(key, {
            "value": row["value"],
            "content_hash": row["content_hash"],
            "lineage_tier": "fred_vintage_history",
        })
    latest_fx.update(latest_vintage_fx)
    fx_rows = [{"date": key, "value": value["value"]} for key, value in sorted(latest_fx.items())]
    fx_lineage_sha256 = hashlib.sha256(
        json.dumps(
            [
                {
                    "date": key,
                    "content_hash": value["content_hash"],
                    "lineage_tier": value["lineage_tier"],
                }
                for key, value in sorted(latest_fx.items())
            ],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    results = []
    for source in SOURCES.values():
        history_path = issuer_root / f"{source.instrument_id}-history.csv"
        lineage_path = issuer_root / f"{source.instrument_id}-lineage.json"
        lineage = json.loads(lineage_path.read_text(encoding="utf-8"))
        validate_issuer_history_lineage(
            history_path,
            lineage,
            instrument_id=source.instrument_id,
            isin=source.isin,
            currency=source.currency,
            series_semantics=source.series_semantics,
        )
        rows = build_policy_currency_series(
            _csv_rows(history_path),
            source_currency=source.currency,
            policy_currency=profile.objective_currency,
            fx_rows=fx_rows,
        )
        manifest = write_private_policy_series(
            output_root,
            instrument_id=source.instrument_id,
            sleeve=source.sleeve,
            source_currency=source.currency,
            policy_currency=profile.objective_currency,
            issuer_lineage_sha256=hashlib.sha256(lineage_path.read_bytes()).hexdigest(),
            rows=rows,
            fx_lineage_sha256=(fx_lineage_sha256 if source.currency != "EUR" else None),
        )
        results.append(manifest)
    print(json.dumps({
        "ok": True,
        "owner_profile_id": profile.profile_id,
        "series": results,
        "canonical_database_mutation_performed": False,
        "capital_deployment_authorized": False,
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
