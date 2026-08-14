"""Run the one-attempt PMO1 science v2 terminal-snapshot evaluation."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Mapping

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import pmo1_science_v2 as science  # noqa: E402
from scripts import run_pmo1_science_v1 as v1_runner  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
SOURCE_ROOT = v1_runner.SOURCE_ROOT
OUTPUT_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-science-evaluation-v2"
PUBLIC_RECEIPT = ROOT / "docs/fund/pmo1-science-evaluation-v2-result-2026-08-14.json"
REVIEW_RECEIPT = ROOT / "docs/fund/pmo1-science-evaluation-v2-independent-review.json"
V1_PREREGISTRATION = v1_runner.PREREGISTRATION
V2_PREREGISTRATION = ROOT / "docs/fund/pmo1-science-v2-preregistration-2026-08-14.md"
V1_KERNEL = v1_runner.IMPLEMENTATION
V1_RUNNER = ROOT / "services/api/scripts/run_pmo1_science_v1.py"
V2_ADAPTER = ROOT / "services/api/app/fund_policy/pmo1_science_v2.py"
RUNNER = Path(__file__).resolve()


def reviewed_files() -> dict[str, str]:
    return {
        str(path.relative_to(ROOT)): v1_runner.file_sha256(path)
        for path in (
            V1_PREREGISTRATION, V2_PREREGISTRATION, V1_KERNEL,
            V1_RUNNER, V2_ADAPTER, RUNNER,
        )
    }


def require_review(path: Path = REVIEW_RECEIPT) -> dict[str, object]:
    try:
        receipt = json.loads(path.read_bytes())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise v1_runner.PMO1ScienceRunnerError("accepted v2 review is unavailable") from exc
    if (
        not isinstance(receipt, Mapping)
        or receipt.get("classification") != "substantive"
        or receipt.get("verdict") != "pass"
        or receipt.get("reviewed_files") != reviewed_files()
    ):
        raise v1_runner.PMO1ScienceRunnerError("accepted v2 review binding differs")
    return dict(receipt)


def run_once(
    source_root: Path = SOURCE_ROOT,
    output_root: Path = OUTPUT_ROOT,
    public_receipt: Path = PUBLIC_RECEIPT,
    review_receipt: Path = REVIEW_RECEIPT,
) -> dict[str, object]:
    if public_receipt.exists():
        raise FileExistsError("PMO1 science v2 receipt already exists")
    require_review(review_receipt)
    output_root.mkdir(parents=True, mode=0o700, exist_ok=False)
    attempt = {
        "schema_version": "2.0",
        "status": "started",
        "reviewed_files": reviewed_files(),
        "independent_review_sha256": v1_runner.file_sha256(review_receipt),
        "source_manifest_sha256": v1_runner.SOURCE_MANIFEST_SHA256,
        "authority": "terminal_snapshot_historical_research_only_no_portfolio_use",
    }
    v1_runner.write_new(output_root / "attempt.json", attempt)
    try:
        manifest = v1_runner.validate_archive(source_root, v1_runner.SOURCE_MANIFEST_SHA256)
        rows = []
        for series_id in science.v1.SERIES:
            rows.extend(v1_runner.parse_series(source_root / f"{series_id}.jsonl", series_id))
        result = science.evaluate(rows)
        v1_runner.write_new(output_root / "result.json", {**result, "attempt": attempt, "source_manifest": manifest})
        receipt = {
            "schema_version": "2.0",
            "status": "completed_research_only",
            "claims": [{key: value for key, value in claim.items() if key != "forecasts"} for claim in result["claims"]],
            "terminal_cutoffs": result["terminal_cutoffs"],
            "private_result_sha256": v1_runner.file_sha256(output_root / "result.json"),
            "source_manifest_sha256": attempt["source_manifest_sha256"],
            "independent_review_sha256": attempt["independent_review_sha256"],
            "portfolio_authority": "none",
            "allocation_deployment_orders_trades_authorized": False,
        }
        v1_runner.write_new(public_receipt, receipt)
        return receipt
    except Exception as exc:
        failure = {"schema_version": "2.0", "status": "failed_no_retry", "error_type": type(exc).__name__, "error": str(exc)[:500]}
        v1_runner.write_new(output_root / "failure.json", failure)
        v1_runner.write_new(public_receipt, {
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
