"""Value-blind structural replay of the sealed ALFRED v3 archive."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy.alfred_successor_reconstruction_v4 import (  # noqa: E402
    APPROVED_SERIES,
    V3_BATCH_ID,
    V3_MANIFEST_HASH,
    ZERO_AUTHORITY,
    require_accepted_governance,
    sha256_bytes,
)
from app.fund_policy.raw_source_archive import canonical_bytes, verify_stored_raw_source_archive  # noqa: E402
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
PASS_PATTERN = re.compile(r"^pass-([12])\.")
OUTPUT_PATTERN = re.compile(r"\.output-([1234])\.")


def _normalized_request(name: str) -> str:
    return PASS_PATTERN.sub("pass-N.", name)


def _series_id(name: str) -> str | None:
    parts = name.split(".")
    return parts[1] if len(parts) > 2 and parts[1] in APPROVED_SERIES else None


def replay_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    payload_rows = [row for row in rows if not row["logical_payload_name"].endswith(".metadata.json")]
    by_request: dict[str, dict[int, str]] = {}
    series: dict[str, dict[str, Any]] = {
        item: {
            "raw_payload_count": 0,
            "json_success_count": 0,
            "non_json_or_error_count": 0,
            "output_response_counts": {str(output): 0 for output in range(1, 5)},
            "sparse_count_row_inequality_count": 0,
            "zero_sparse_rows_with_positive_count": 0,
            "reusable_predecessor_classes": [],
        }
        for item in APPROVED_SERIES
    }
    for row in payload_rows:
        name = str(row["logical_payload_name"])
        raw = bytes(row["response_bytes"])
        if sha256_bytes(raw) != row["payload_sha256"]:
            raise ValueError(f"stored payload hash mismatch:{name}")
        match = PASS_PATTERN.match(name)
        if match:
            by_request.setdefault(_normalized_request(name), {})[int(match.group(1))] = row["payload_sha256"]
        series_id = _series_id(name)
        if series_id is None:
            continue
        target = series[series_id]
        target["raw_payload_count"] += 1
        output_match = OUTPUT_PATTERN.search(name)
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            target["non_json_or_error_count"] += 1
            continue
        if payload.get("error_code") or "observations" not in payload and output_match:
            target["non_json_or_error_count"] += 1
            continue
        target["json_success_count"] += 1
        if not output_match:
            continue
        output_type = output_match.group(1)
        target["output_response_counts"][output_type] += 1
        observations = payload.get("observations") or []
        count = int(payload.get("count", len(observations)))
        if output_type in {"3", "4"} and len(observations) != count:
            target["sparse_count_row_inequality_count"] += 1
            if not observations and count > 0:
                target["zero_sparse_rows_with_positive_count"] += 1
    exact_pairs = {
        request: captures
        for request, captures in by_request.items()
        if set(captures) == {1, 2} and captures[1] == captures[2]
    }
    for series_id, target in series.items():
        prefixes = {
            "metadata": f"pass-N.{series_id}.series.json",
            "release": f"pass-N.{series_id}.release.json",
            "vintage_dates": f"pass-N.{series_id}.vintage-dates",
            "output_type_1": f"pass-N.{series_id}.output-1.",
        }
        reusable: list[str] = []
        for label, prefix in prefixes.items():
            matches = [name for name in exact_pairs if name == prefix or name.startswith(prefix)]
            if matches:
                reusable.append(label)
        target["reusable_predecessor_classes"] = reusable
        target["all_required_predecessor_classes_reusable"] = set(reusable) == set(prefixes)
    return {
        "stored_payload_count": len(rows),
        "economic_values_inspected_or_emitted": False,
        "normalized_request_count": len(by_request),
        "exact_two_pass_request_count": len(exact_pairs),
        "all_normalized_requests_have_exact_two_pass_match": len(exact_pairs) == len(by_request),
        "series": [
            {"series_id": series_id, **series[series_id]} for series_id in APPROVED_SERIES
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    destination = args.output.expanduser().resolve()
    if destination.exists():
        raise SystemExit("refusing to overwrite value-blind replay artifact")
    require_accepted_governance(ROOT)
    _ensure_env()
    from app.db import get_engine

    with get_engine().connect() as conn:
        verification = verify_stored_raw_source_archive(conn, V3_MANIFEST_HASH)
        if not verification.get("verified"):
            raise SystemExit(f"sealed v3 archive verification failed:{verification.get('reason')}")
        rows = conn.execute(
            text(
                """
                SELECT logical_payload_name,payload_sha256,response_bytes
                FROM fund_raw_source_archive_payloads
                WHERE manifest_hash=:manifest AND retrieval_batch_id=:batch
                ORDER BY logical_payload_name
                """
            ),
            {"manifest": V3_MANIFEST_HASH, "batch": V3_BATCH_ID},
        ).mappings().all()
    diagnostic = replay_rows([dict(row) for row in rows])
    artifact = {
        "schema_version": "1.0",
        "artifact": "stage4_alfred_successor_v4_value_blind_v3_replay",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "accepted_design_sha256": "5b09c6b8999db99c0c88c7599bc95e03f07800fdacd029ea5b640c81210082b3",
        "owner_acceptance_sha256": "1df610d67f13fdb53963e78d28610ee97595d52ea2981c8e5d3b676941a598ad",
        "sealed_v3_manifest_hash": V3_MANIFEST_HASH,
        "sealed_v3_batch_id": V3_BATCH_ID,
        "archive_verified": True,
        "diagnostic": diagnostic,
        "authority": {
            "value_blind_replay_completed": True,
            "new_economic_value_retrieval": False,
            **ZERO_AUTHORITY,
        },
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(canonical_bytes(artifact) + b"\n")
    print(json.dumps({"output": str(destination), "sha256": hashlib.sha256(destination.read_bytes()).hexdigest()}, sort_keys=True))


if __name__ == "__main__":
    main()
