"""One-shot authenticated execution of strategic uncertainty D1B."""

from __future__ import annotations

import hashlib
import json
import platform
from pathlib import Path
import sys
from typing import Mapping

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as ledger_api  # noqa: E402
from app.fund_policy import strategic_risk_completion_d1b as d1b  # noqa: E402
from scripts import run_pmo1_science_v1 as helpers  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
LEDGER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v2.jsonl"
LEDGER_SHA256 = d1b.LEDGER_SHA256
EXPECTED_RUNTIME = {"implementation": "cpython", "python_version": "3.12.13", "numpy_version": "2.1.3"}
PREREGISTRATION = ROOT / "docs/fund/strategic-risk-completion-d1b-preregistration-2026-08-14.md"
MODULE = ROOT / "services/api/app/fund_policy/strategic_risk_completion_d1b.py"
RUNNER = Path(__file__).resolve()
MODULE_TEST = ROOT / "services/api/tests/test_strategic_risk_completion_d1b.py"
RUNNER_TEST = ROOT / "services/api/tests/test_run_strategic_risk_completion_d1b.py"
REVIEW_RECEIPT = ROOT / "docs/fund/strategic-risk-completion-d1b-independent-review.json"
PUBLIC_ATTEMPT = ROOT / "docs/fund/strategic-risk-completion-d1b-attempt-2026-08-14.json"
PUBLIC_RECEIPT = ROOT / "docs/fund/strategic-risk-completion-d1b-result-2026-08-14.json"
OUTPUT_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-risk-completion-d1b"
DEPENDENCIES = (
    ROOT / "services/api/app/__init__.py",
    ROOT / "services/api/app/fund_policy/__init__.py",
    ROOT / "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    ROOT / "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py",
    ROOT / "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v2.py",
    ROOT / "services/api/app/fund_policy/pmo1_science_v1.py",
    ROOT / "services/api/scripts/__init__.py",
    ROOT / "services/api/scripts/run_pmo1_science_v1.py",
)


def reviewed_files() -> dict[str, str]:
    paths = (PREREGISTRATION, MODULE, RUNNER, MODULE_TEST, RUNNER_TEST, *DEPENDENCIES)
    return {str(path.relative_to(ROOT)): helpers.file_sha256(path) for path in paths}


def runtime_identity() -> dict[str, str]:
    return {
        "implementation": sys.implementation.name,
        "python_version": platform.python_version(),
        "numpy_version": np.__version__,
    }


def require_review(path: Path = REVIEW_RECEIPT) -> tuple[str, dict[str, str]]:
    try:
        raw = path.read_bytes()
        payload = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise d1b.StrategicRiskUncertaintyError("accepted independent review is unavailable") from exc
    expected_files = reviewed_files()
    if not isinstance(payload, Mapping) or payload.get("classification") != "substantive" or payload.get("verdict") != "pass" or payload.get("reviewed_files") != expected_files:
        raise d1b.StrategicRiskUncertaintyError("accepted independent review binding differs")
    return hashlib.sha256(raw).hexdigest(), dict(expected_files)


def run_once() -> dict[str, object]:
    if PUBLIC_ATTEMPT.exists() or PUBLIC_RECEIPT.exists():
        raise FileExistsError("strategic risk-completion D1B receipt exists")
    review_sha256, accepted_files = require_review()
    identity = runtime_identity()
    if identity != EXPECTED_RUNTIME:
        raise d1b.StrategicRiskUncertaintyError("authenticated runtime identity differs")
    attempt = {
        "status": "started",
        "ledger_sha256": LEDGER_SHA256,
        "runtime_identity": identity,
        "independent_review_sha256": review_sha256,
        "reviewed_files": accepted_files,
        "authority": "research_only",
    }
    helpers.write_new(PUBLIC_ATTEMPT, attempt)
    try:
        OUTPUT_ROOT.mkdir(parents=True, mode=0o700, exist_ok=False)
        helpers.write_new(OUTPUT_ROOT / "attempt.json", attempt)
        ledger_raw = LEDGER.read_bytes()
        if hashlib.sha256(ledger_raw).hexdigest() != LEDGER_SHA256:
            raise d1b.StrategicRiskUncertaintyError("canonical ledger binding differs")
        result = d1b.build_uncertainty(ledger_api.parse_canonical_ledger_bytes(ledger_raw))
        private_result = {**result, "attempt": attempt}
        helpers.write_new(OUTPUT_ROOT / "result.json", private_result)
        receipt = {
            **result,
            "private_result_sha256": helpers.file_sha256(OUTPUT_ROOT / "result.json"),
            "ledger_sha256": LEDGER_SHA256,
            "runtime_identity": identity,
            "independent_review_sha256": review_sha256,
            "reviewed_files": accepted_files,
            "allocation_deployment_orders_trades_authorized": False,
        }
        helpers.write_new(PUBLIC_RECEIPT, receipt)
        return receipt
    except Exception as exc:
        failure = {
            "status": "failed_no_retry",
            "error_type": type(exc).__name__,
            "error": str(exc)[:500],
            "ledger_sha256": LEDGER_SHA256,
            "runtime_identity": identity,
            "independent_review_sha256": review_sha256,
            "reviewed_files": accepted_files,
            "portfolio_authority": "none",
            "allocation_deployment_orders_trades_authorized": False,
        }
        helpers.write_new(PUBLIC_RECEIPT, failure)
        if OUTPUT_ROOT.exists():
            try:
                helpers.write_new(OUTPUT_ROOT / "failure.json", failure)
            except Exception:
                pass
        raise


if __name__ == "__main__":
    print(json.dumps(run_once(), sort_keys=True))
