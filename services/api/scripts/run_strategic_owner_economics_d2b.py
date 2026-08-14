"""One-shot authenticated execution of strategic owner economics D2B."""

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
from app.fund_policy import strategic_owner_economics_d2b as d2b  # noqa: E402
from scripts import run_pmo1_science_v1 as helpers  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
LEDGER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v2.jsonl"
LEDGER_SHA256 = "43c340273778796e5c46add34bf86a93899972bf4d8356745b6898db87c7e4b3"
CASH_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/cash-benchmark"
EONIA = CASH_ROOT / "ecb-eonia-raw.csv"
EONIA_SHA256 = "7db144f104dcae42a072d79adb69407637bdd5c91a4afd1b77d27e36ede22458"
ESTR = CASH_ROOT / "ecb-estr-raw.csv"
ESTR_SHA256 = "c60b74e9013aa2d409d75360cfb2668b4a5d8508e42763b61999f074d7fcafde"
PREREGISTRATION = ROOT / "docs/fund/strategic-owner-economics-d2b-preregistration-2026-08-14.md"
MODULE = ROOT / "services/api/app/fund_policy/strategic_owner_economics_d2b.py"
RUNNER = Path(__file__).resolve()
MODULE_TEST = ROOT / "services/api/tests/test_strategic_owner_economics_d2b.py"
RUNNER_TEST = ROOT / "services/api/tests/test_run_strategic_owner_economics_d2b.py"
REVIEW_RECEIPT = ROOT / "docs/fund/strategic-owner-economics-d2b-independent-review.json"
PUBLIC_ATTEMPT = ROOT / "docs/fund/strategic-owner-economics-d2b-attempt-2026-08-14.json"
PUBLIC_RECEIPT = ROOT / "docs/fund/strategic-owner-economics-d2b-result-2026-08-14.json"
OUTPUT_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-owner-economics-d2b"
DEPENDENCIES = (
    ROOT / "services/api/app/__init__.py", ROOT / "services/api/app/fund_policy/__init__.py",
    ROOT / "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    ROOT / "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py",
    ROOT / "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v2.py",
    ROOT / "services/api/app/fund_policy/pmo1_science_v1.py",
    ROOT / "services/api/app/fund_policy/strategic_owner_economics_d2a.py",
    ROOT / "services/api/scripts/__init__.py", ROOT / "services/api/scripts/run_pmo1_science_v1.py",
)


def reviewed_files() -> dict[str, str]:
    return {str(path.relative_to(ROOT)): helpers.file_sha256(path) for path in (PREREGISTRATION, MODULE, RUNNER, MODULE_TEST, RUNNER_TEST, *DEPENDENCIES)}


def require_review(path: Path = REVIEW_RECEIPT) -> tuple[str, dict[str, str]]:
    try:
        raw = path.read_bytes()
        payload = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise d2b.StrategicOwnerEconomicsD2BError("accepted independent review is unavailable") from exc
    expected = reviewed_files()
    if not isinstance(payload, Mapping) or payload.get("classification") != "substantive" or payload.get("verdict") != "pass" or payload.get("reviewed_files") != expected:
        raise d2b.StrategicOwnerEconomicsD2BError("accepted independent review binding differs")
    return hashlib.sha256(raw).hexdigest(), expected


def require_runtime() -> dict[str, str]:
    identity = {"python_implementation": platform.python_implementation(), "python_version": platform.python_version(), "numpy_version": numpy.__version__}
    if identity != {"python_implementation": "CPython", "python_version": "3.12.13", "numpy_version": "2.1.3"}:
        raise d2b.StrategicOwnerEconomicsD2BError("authenticated runtime identity differs")
    return identity


def bound(path: Path, digest: str, label: str) -> bytes:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise d2b.StrategicOwnerEconomicsD2BError(f"{label} binding differs")
    return raw


def run_once() -> dict[str, object]:
    identity = require_runtime()
    if PUBLIC_ATTEMPT.exists() or PUBLIC_RECEIPT.exists():
        raise FileExistsError("strategic owner economics D2B receipt exists")
    review_sha, files = require_review()
    attempt = {"status": "started", "ledger_sha256": LEDGER_SHA256, "eonia_sha256": EONIA_SHA256, "estr_sha256": ESTR_SHA256, "independent_review_sha256": review_sha, "reviewed_files": files, "runtime_identity": identity, "authority": "research_only"}
    helpers.write_new(PUBLIC_ATTEMPT, attempt)
    try:
        OUTPUT_ROOT.mkdir(parents=True, mode=0o700, exist_ok=False)
        helpers.write_new(OUTPUT_ROOT / "attempt.json", attempt)
        result = d2b.build_owner_economics(ledger_api.parse_canonical_ledger_bytes(bound(LEDGER, LEDGER_SHA256, "ledger")), bound(EONIA, EONIA_SHA256, "EONIA"), bound(ESTR, ESTR_SHA256, "ESTR"))
        helpers.write_new(OUTPUT_ROOT / "result.json", {**result, "attempt": attempt})
        receipt = {**result, "private_result_sha256": helpers.file_sha256(OUTPUT_ROOT / "result.json"), "ledger_sha256": LEDGER_SHA256, "eonia_sha256": EONIA_SHA256, "estr_sha256": ESTR_SHA256, "independent_review_sha256": review_sha, "reviewed_files": files, "allocation_deployment_orders_trades_authorized": False}
        helpers.write_new(PUBLIC_RECEIPT, receipt)
        return receipt
    except Exception as exc:
        failure = {"status": "failed_no_retry", "error_type": type(exc).__name__, "error": str(exc)[:500], "independent_review_sha256": review_sha, "reviewed_files": files, "portfolio_authority": "none", "allocation_deployment_orders_trades_authorized": False}
        helpers.write_new(PUBLIC_RECEIPT, failure)
        raise


if __name__ == "__main__":
    print(json.dumps(run_once(), sort_keys=True))
