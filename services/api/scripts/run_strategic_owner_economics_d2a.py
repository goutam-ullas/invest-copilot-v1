"""One-shot authenticated execution of strategic owner economics D2A."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import platform
import sys
from typing import Mapping

import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as ledger_api  # noqa: E402
from app.fund_policy import strategic_owner_economics_d2a as d2a  # noqa: E402
from scripts import run_pmo1_science_v1 as helpers  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
LEDGER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v2.jsonl"
LEDGER_SHA256 = "43c340273778796e5c46add34bf86a93899972bf4d8356745b6898db87c7e4b3"
HICP_PANEL = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/inflation-vintages/stage4-netherlands-hicp-panel-export-v1.json"
HICP_PANEL_SHA256 = "49019be6dc32dfc69110982cd8016fcbdc194177fda7c6800ce0868a4a6ffb3e"
PREREGISTRATION = ROOT / "docs/fund/strategic-owner-economics-d2a-preregistration-2026-08-14.md"
MODULE = ROOT / "services/api/app/fund_policy/strategic_owner_economics_d2a.py"
RUNNER = Path(__file__).resolve()
MODULE_TEST = ROOT / "services/api/tests/test_strategic_owner_economics_d2a.py"
RUNNER_TEST = ROOT / "services/api/tests/test_run_strategic_owner_economics_d2a.py"
REVIEW_RECEIPT = ROOT / "docs/fund/strategic-owner-economics-d2a-independent-review.json"
PUBLIC_ATTEMPT = ROOT / "docs/fund/strategic-owner-economics-d2a-attempt-2026-08-14.json"
PUBLIC_RECEIPT = ROOT / "docs/fund/strategic-owner-economics-d2a-result-2026-08-14.json"
OUTPUT_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-owner-economics-d2a"
EXPECTED_PYTHON_IMPLEMENTATION = "CPython"
EXPECTED_PYTHON_VERSION = "3.12.13"
EXPECTED_NUMPY_VERSION = "2.1.3"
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


def require_review(path: Path = REVIEW_RECEIPT) -> tuple[str, dict[str, str]]:
    try:
        raw = path.read_bytes()
        payload = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise d2a.StrategicOwnerEconomicsD2AError("accepted independent review is unavailable") from exc
    expected_files = reviewed_files()
    if not isinstance(payload, Mapping) or payload.get("classification") != "substantive" or payload.get("verdict") != "pass" or payload.get("reviewed_files") != expected_files:
        raise d2a.StrategicOwnerEconomicsD2AError("accepted independent review binding differs")
    return hashlib.sha256(raw).hexdigest(), dict(expected_files)


def _bound_bytes(path: Path, expected_sha256: str, label: str) -> bytes:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise d2a.StrategicOwnerEconomicsD2AError(f"{label} binding differs")
    return raw


def require_runtime() -> dict[str, str]:
    identity = {
        "python_implementation": platform.python_implementation(),
        "python_version": platform.python_version(),
        "numpy_version": numpy.__version__,
    }
    expected = {
        "python_implementation": EXPECTED_PYTHON_IMPLEMENTATION,
        "python_version": EXPECTED_PYTHON_VERSION,
        "numpy_version": EXPECTED_NUMPY_VERSION,
    }
    if identity != expected:
        raise d2a.StrategicOwnerEconomicsD2AError("authenticated runtime identity differs")
    return identity


def run_once() -> dict[str, object]:
    runtime_identity = require_runtime()
    if PUBLIC_ATTEMPT.exists() or PUBLIC_RECEIPT.exists():
        raise FileExistsError("strategic owner economics D2A receipt exists")
    review_sha256, accepted_files = require_review()
    attempt = {
        "status": "started",
        "ledger_sha256": LEDGER_SHA256,
        "hicp_panel_sha256": HICP_PANEL_SHA256,
        "independent_review_sha256": review_sha256,
        "reviewed_files": accepted_files,
        "runtime_identity": runtime_identity,
        "authority": "research_only",
    }
    helpers.write_new(PUBLIC_ATTEMPT, attempt)
    try:
        OUTPUT_ROOT.mkdir(parents=True, mode=0o700, exist_ok=False)
        helpers.write_new(OUTPUT_ROOT / "attempt.json", attempt)
        ledger_raw = _bound_bytes(LEDGER, LEDGER_SHA256, "canonical ledger")
        hicp_raw = _bound_bytes(HICP_PANEL, HICP_PANEL_SHA256, "HICP panel")
        result = d2a.build_owner_economics(
            ledger_api.parse_canonical_ledger_bytes(ledger_raw),
            json.loads(hicp_raw),
        )
        private_result = {**result, "attempt": attempt}
        helpers.write_new(OUTPUT_ROOT / "result.json", private_result)
        receipt = {
            **result,
            "private_result_sha256": helpers.file_sha256(OUTPUT_ROOT / "result.json"),
            "ledger_sha256": LEDGER_SHA256,
            "hicp_panel_sha256": HICP_PANEL_SHA256,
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
            "hicp_panel_sha256": HICP_PANEL_SHA256,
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
