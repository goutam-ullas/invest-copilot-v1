"""Run the single PMO1 science v1 evaluation against the sealed local archive."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
from typing import Mapping

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import pmo1_science_v1 as science  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
SOURCE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-alfred-successor-replay-v2"
OUTPUT_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-science-evaluation-v1"
PUBLIC_RECEIPT = ROOT / "docs/fund/pmo1-science-evaluation-v1-result-2026-08-14.json"
PREREGISTRATION = ROOT / "docs/fund/pmo1-science-preregistration-v1-2026-08-14.md"
IMPLEMENTATION = ROOT / "services/api/app/fund_policy/pmo1_science_v1.py"
RUNNER = Path(__file__).resolve()
REVIEW_RECEIPT = ROOT / "docs/fund/pmo1-science-evaluation-v1-independent-review.json"
SOURCE_MANIFEST_SHA256 = "2eff85634109118fd009246fb1ee6c498279c4cb6e9916826af8b8c355c91447"
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")


class PMO1ScienceRunnerError(RuntimeError):
    pass


def canonical_bytes(value: object) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_new(path: Path, value: object) -> None:
    data = canonical_bytes(value)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def parse_series(path: Path, series_id: str) -> list[science.Observation]:
    rows = []
    for line_number, raw in enumerate(path.read_bytes().splitlines(), start=1):
        try:
            supplied = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PMO1ScienceRunnerError(f"invalid JSONL at {series_id}:{line_number}") from exc
        if not isinstance(supplied, Mapping) or set(supplied) != {"observation_date", "realtime_end", "realtime_start", "value"}:
            raise PMO1ScienceRunnerError("archive row schema differs")
        value_text = supplied["value"]
        if value_text == ".":
            value = None
        elif not isinstance(value_text, str) or _NUMBER.fullmatch(value_text) is None:
            raise PMO1ScienceRunnerError("archive value differs")
        else:
            value = float(value_text)
            if not math.isfinite(value):
                raise PMO1ScienceRunnerError("archive value is nonfinite")
        try:
            rows.append(science.Observation(
                series_id=series_id,
                observation_date=science.date.fromisoformat(supplied["observation_date"]),
                realtime_start=science.date.fromisoformat(supplied["realtime_start"]),
                realtime_end=science.date.fromisoformat(supplied["realtime_end"]),
                value=value,
            ))
        except (TypeError, ValueError) as exc:
            raise PMO1ScienceRunnerError("archive date differs") from exc
    return rows


def validate_archive(source_root: Path, expected_manifest_sha256: str | None = None) -> dict[str, object]:
    manifest_path = source_root / "materialization-manifest.json"
    try:
        manifest = json.loads(manifest_path.read_bytes())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PMO1ScienceRunnerError("archive manifest is unavailable") from exc
    if expected_manifest_sha256 is not None and file_sha256(manifest_path) != expected_manifest_sha256:
        raise PMO1ScienceRunnerError("archive manifest binding differs")
    entries = manifest.get("series") if isinstance(manifest, Mapping) else None
    if not isinstance(entries, list) or {item.get("series_id") for item in entries if isinstance(item, Mapping)} != set(science.SERIES):
        raise PMO1ScienceRunnerError("archive series universe differs")
    for item in entries:
        if not isinstance(item, Mapping):
            raise PMO1ScienceRunnerError("archive manifest entry differs")
        path = source_root / f"{item['series_id']}.jsonl"
        if (
            not path.is_file() or path.is_symlink()
            or path.stat().st_size != item.get("materialization_bytes")
            or file_sha256(path) != item.get("materialization_sha256")
        ):
            raise PMO1ScienceRunnerError("archive binding differs")
    return dict(manifest)


def reviewed_files() -> dict[str, str]:
    return {
        str(path.relative_to(ROOT)): file_sha256(path)
        for path in (PREREGISTRATION, IMPLEMENTATION, RUNNER)
    }


def require_review(path: Path = REVIEW_RECEIPT) -> dict[str, object]:
    try:
        receipt = json.loads(path.read_bytes())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PMO1ScienceRunnerError("accepted independent review is unavailable") from exc
    if (
        not isinstance(receipt, Mapping)
        or receipt.get("classification") != "substantive"
        or receipt.get("verdict") != "pass"
        or receipt.get("reviewed_files") != reviewed_files()
    ):
        raise PMO1ScienceRunnerError("accepted independent review binding differs")
    return dict(receipt)


def run_once(
    source_root: Path = SOURCE_ROOT,
    output_root: Path = OUTPUT_ROOT,
    public_receipt: Path = PUBLIC_RECEIPT,
    review_receipt: Path = REVIEW_RECEIPT,
) -> dict[str, object]:
    if public_receipt.exists():
        raise FileExistsError("PMO1 science evaluation receipt already exists")
    review = require_review(review_receipt)
    output_root.mkdir(parents=True, mode=0o700, exist_ok=False)
    attempt = {
        "schema_version": "1.0",
        "status": "started",
        "preregistration_sha256": file_sha256(PREREGISTRATION),
        "implementation_sha256": file_sha256(IMPLEMENTATION),
        "runner_sha256": file_sha256(RUNNER),
        "source_manifest_sha256": SOURCE_MANIFEST_SHA256,
        "independent_review_sha256": file_sha256(review_receipt),
        "authority": "historical_research_only_no_portfolio_use",
    }
    write_new(output_root / "attempt.json", attempt)
    try:
        manifest = validate_archive(source_root, SOURCE_MANIFEST_SHA256)
        rows = []
        for series_id in science.SERIES:
            rows.extend(parse_series(source_root / f"{series_id}.jsonl", series_id))
        result = science.evaluate(rows)
        private_result = {**result, "attempt": attempt, "source_manifest": manifest}
        write_new(output_root / "result.json", private_result)
        public_claims = [
            {key: value for key, value in claim.items() if key != "forecasts"}
            for claim in result["claims"]
        ]
        receipt = {
            "schema_version": "1.0",
            "status": "completed_research_only",
            "claims": public_claims,
            "private_result_sha256": file_sha256(output_root / "result.json"),
            "source_manifest_sha256": attempt["source_manifest_sha256"],
            "independent_review_sha256": attempt["independent_review_sha256"],
            "portfolio_authority": "none",
            "allocation_deployment_orders_trades_authorized": False,
        }
        write_new(public_receipt, receipt)
        return receipt
    except Exception as exc:
        failure = {
            "schema_version": "1.0",
            "status": "failed_no_retry",
            "error_type": type(exc).__name__,
            "error": str(exc)[:500],
        }
        write_new(output_root / "failure.json", failure)
        write_new(public_receipt, {
            **failure,
            "independent_review_sha256": attempt["independent_review_sha256"],
            "source_manifest_sha256": attempt["source_manifest_sha256"],
            "portfolio_authority": "none",
            "allocation_deployment_orders_trades_authorized": False,
        })
        raise


def main() -> None:
    print(json.dumps(run_once(), sort_keys=True))


if __name__ == "__main__":
    main()
