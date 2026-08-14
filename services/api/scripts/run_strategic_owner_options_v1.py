"""One-shot extraction of research-only strategic owner options."""

from __future__ import annotations

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys
from typing import Mapping

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import canonical_strategic_runtime_v5 as runtime  # noqa: E402
from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as ledger_api  # noqa: E402
from app.fund_policy import strategic_owner_options_v1 as options  # noqa: E402
from scripts import run_pmo1_science_v1 as helpers  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
LEDGER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v2.jsonl"
LEDGER_SHA256 = "43c340273778796e5c46add34bf86a93899972bf4d8356745b6898db87c7e4b3"
OUTPUT_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-owner-options-v1"
PUBLIC_RECEIPT = ROOT / "docs/fund/strategic-owner-options-v1-result-2026-08-14.json"
PUBLIC_ATTEMPT = ROOT / "docs/fund/strategic-owner-options-v1-attempt-2026-08-14.json"
REVIEW_RECEIPT = ROOT / "docs/fund/strategic-owner-options-v1-independent-review.json"
PREREGISTRATION = ROOT / "docs/fund/strategic-owner-options-v1-preregistration-2026-08-14.md"
MODULE = ROOT / "services/api/app/fund_policy/strategic_owner_options_v1.py"
RUNNER = Path(__file__).resolve()
DEPENDENCIES = (
    ROOT / "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    ROOT / "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py",
    ROOT / "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v2.py",
    ROOT / "services/api/scripts/run_pmo1_science_v1.py",
)


def reviewed_files() -> dict[str, str]:
    return {str(path.relative_to(ROOT)): helpers.file_sha256(path) for path in (PREREGISTRATION, MODULE, RUNNER, *DEPENDENCIES)}


def require_review(path: Path = REVIEW_RECEIPT) -> tuple[dict[str, object], str, dict[str, str]]:
    try:
        raw = path.read_bytes()
        payload = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise options.StrategicOwnerOptionsError("accepted independent review is unavailable") from exc
    expected_files = reviewed_files()
    if not isinstance(payload, Mapping) or payload.get("classification") != "substantive" or payload.get("verdict") != "pass" or payload.get("reviewed_files") != expected_files:
        raise options.StrategicOwnerOptionsError("accepted independent review binding differs")
    accepted_files = dict(expected_files)
    return dict(payload), hashlib.sha256(raw).hexdigest(), accepted_files


def extract(ledger: ledger_api.StaticOptimizerLedgerV2) -> dict[str, object]:
    ledger_api.validate_ledger(ledger)
    eligible = []
    ineligible = []
    for candidate_index, candidate_id in enumerate(ledger_api.CANDIDATE_IDS):
        start = candidate_index * runtime.CANONICAL_VARIANT_COUNT
        paths = ledger.path_records[start:start + runtime.CANONICAL_VARIANT_COUNT]
        if any(path["completed_origin_count"] != len(ledger_api.ORIGINS) for path in paths):
            ineligible.append({"candidate_id": candidate_id, "reason": "incomplete_variant_paths"})
            continue
        metrics = [runtime.nominal_metrics(
            [float(Decimal(value)) for value in path["fund_returns"]],
            [float(Decimal(value)) for value in path["turnovers"]],
            [float(Decimal(value)) for value in path["trading_costs"]],
        ) for path in paths]
        eligible.append(options.summarize_candidate(candidate_id, metrics))
    return options.build_options(eligible, ineligible)


def run_once() -> dict[str, object]:
    if PUBLIC_RECEIPT.exists() or PUBLIC_ATTEMPT.exists():
        raise FileExistsError("strategic owner-options receipt exists")
    _review, review_sha256, accepted_files = require_review()
    attempt = {"status": "started", "reviewed_files": accepted_files, "independent_review_sha256": review_sha256, "ledger_sha256": LEDGER_SHA256, "authority": "research_only"}
    helpers.write_new(PUBLIC_ATTEMPT, attempt)
    try:
        OUTPUT_ROOT.mkdir(parents=True, mode=0o700, exist_ok=False)
        helpers.write_new(OUTPUT_ROOT / "attempt.json", attempt)
        ledger_raw = LEDGER.read_bytes()
        if hashlib.sha256(ledger_raw).hexdigest() != LEDGER_SHA256:
            raise options.StrategicOwnerOptionsError("canonical ledger binding differs")
        result = extract(ledger_api.parse_canonical_ledger_bytes(ledger_raw))
        helpers.write_new(OUTPUT_ROOT / "result.json", {**result, "attempt": attempt})
        receipt = dict(result)
        receipt["private_result_sha256"] = helpers.file_sha256(OUTPUT_ROOT / "result.json")
        receipt["ledger_sha256"] = LEDGER_SHA256
        receipt["independent_review_sha256"] = review_sha256
        receipt["reviewed_files"] = accepted_files
        receipt["allocation_deployment_orders_trades_authorized"] = False
        helpers.write_new(PUBLIC_RECEIPT, receipt)
        return receipt
    except Exception as exc:
        failure = {"status": "failed_no_retry", "error_type": type(exc).__name__, "error": str(exc)[:500], "ledger_sha256": LEDGER_SHA256, "independent_review_sha256": review_sha256, "reviewed_files": accepted_files, "portfolio_authority": "none", "allocation_deployment_orders_trades_authorized": False}
        helpers.write_new(PUBLIC_RECEIPT, failure)
        if OUTPUT_ROOT.exists():
            try:
                helpers.write_new(OUTPUT_ROOT / "failure.json", failure)
            except Exception:
                pass
        raise


if __name__ == "__main__":
    print(json.dumps(run_once(), sort_keys=True))
