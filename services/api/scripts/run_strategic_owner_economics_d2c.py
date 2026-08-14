"""One-shot authenticated execution of strategic owner economics D2C."""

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
from app.fund_policy import strategic_owner_economics_d2c as d2c  # noqa: E402
from scripts import run_pmo1_science_v1 as helpers  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
LEDGER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v2.jsonl"
LEDGER_SHA256 = "43c340273778796e5c46add34bf86a93899972bf4d8356745b6898db87c7e4b3"
CASH_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/cash-benchmark"
EONIA, EONIA_SHA256 = CASH_ROOT / "ecb-eonia-raw.csv", "7db144f104dcae42a072d79adb69407637bdd5c91a4afd1b77d27e36ede22458"
ESTR, ESTR_SHA256 = CASH_ROOT / "ecb-estr-raw.csv", "c60b74e9013aa2d409d75360cfb2668b4a5d8508e42763b61999f074d7fcafde"
TAX, TAX_SHA256 = ROOT / "docs/fund/nl-box3-tax-reserve-2026-08-04.json", "7212e6f5a71980da2f767699e0d5d096ca50de46b57f0ffab85e22042a9eb542"
DEPLOYABLE, DEPLOYABLE_SHA256 = ROOT / "docs/fund/stage1-deployable-capital-2026-08-04.json", "5bf4fa909f8769a554048bd7197b429f5831db5b5686c0c7c911027d24e0430c"
SIGNED, SIGNED_SHA256 = ROOT / "docs/fund/stage1-signed-completion-2026-08-04.json", "f281d15b3b2c9be23e5df7194db6b378f5c67ebf1d3cc620fe6658a620a41a7f"
ACCEPTANCE, ACCEPTANCE_SHA256 = ROOT / "docs/fund/stage2-dutch-tax-measurement-owner-acceptance-2026-08-06.json", "5d8cf0ec415b89b62dbba36d628ec9cdd75906be2bb9e5959c3326397d74cdf4"
D2B_RESULT, D2B_RESULT_SHA256 = ROOT / "docs/fund/strategic-owner-economics-d2b-result-2026-08-14.json", "e23d7bf4a1b3b21ba62f9baae8fb175d423253ccf344e674744432bbf8a1b1bc"
PREREGISTRATION = ROOT / "docs/fund/strategic-owner-economics-d2c-preregistration-2026-08-14.md"
MODULE, RUNNER = ROOT / "services/api/app/fund_policy/strategic_owner_economics_d2c.py", Path(__file__).resolve()
MODULE_TEST = ROOT / "services/api/tests/test_strategic_owner_economics_d2c.py"
RUNNER_TEST = ROOT / "services/api/tests/test_run_strategic_owner_economics_d2c.py"
REVIEW_RECEIPT = ROOT / "docs/fund/strategic-owner-economics-d2c-independent-review.json"
PUBLIC_ATTEMPT = ROOT / "docs/fund/strategic-owner-economics-d2c-attempt-2026-08-14.json"
PUBLIC_RECEIPT = ROOT / "docs/fund/strategic-owner-economics-d2c-result-2026-08-14.json"
OUTPUT_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-owner-economics-d2c"
DEPENDENCIES = tuple(ROOT / path for path in (
    "services/api/app/__init__.py", "services/api/app/fund_policy/__init__.py",
    "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py",
    "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v2.py",
    "services/api/app/fund_policy/pmo1_science_v1.py",
    "services/api/app/fund_policy/strategic_owner_economics_d2a.py",
    "services/api/app/fund_policy/strategic_owner_economics_d2b.py",
    "services/api/scripts/__init__.py", "services/api/scripts/run_pmo1_science_v1.py",
))


def reviewed_files() -> dict[str, str]:
    return {str(path.relative_to(ROOT)): helpers.file_sha256(path) for path in (PREREGISTRATION, MODULE, RUNNER, MODULE_TEST, RUNNER_TEST, *DEPENDENCIES)}


def require_review(path: Path = REVIEW_RECEIPT) -> tuple[str, dict[str, str]]:
    try:
        raw = path.read_bytes()
        payload = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise d2c.StrategicOwnerEconomicsD2CError("accepted independent review is unavailable") from exc
    expected = reviewed_files()
    if not isinstance(payload, Mapping) or payload.get("classification") != "substantive" or payload.get("verdict") != "pass" or payload.get("reviewed_files") != expected:
        raise d2c.StrategicOwnerEconomicsD2CError("accepted independent review binding differs")
    return hashlib.sha256(raw).hexdigest(), expected


def require_runtime() -> dict[str, str]:
    identity = {"python_implementation": platform.python_implementation(), "python_version": platform.python_version(), "numpy_version": numpy.__version__}
    if identity != {"python_implementation": "CPython", "python_version": "3.12.13", "numpy_version": "2.1.3"}:
        raise d2c.StrategicOwnerEconomicsD2CError("authenticated runtime identity differs")
    return identity


def bound(path: Path, digest: str, label: str) -> bytes:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise d2c.StrategicOwnerEconomicsD2CError(f"{label} binding differs")
    return raw


def run_once() -> dict[str, object]:
    identity = require_runtime()
    if PUBLIC_ATTEMPT.exists() or PUBLIC_RECEIPT.exists():
        raise FileExistsError("strategic owner economics D2C receipt exists")
    review_sha, files = require_review()
    attempt = {"status": "started", "ledger_sha256": LEDGER_SHA256, "eonia_sha256": EONIA_SHA256, "estr_sha256": ESTR_SHA256, "tax_sha256": TAX_SHA256, "deployable_sha256": DEPLOYABLE_SHA256, "signed_sha256": SIGNED_SHA256, "acceptance_sha256": ACCEPTANCE_SHA256, "d2b_result_sha256": D2B_RESULT_SHA256, "independent_review_sha256": review_sha, "reviewed_files": files, "runtime_identity": identity, "authority": "research_only"}
    helpers.write_new(PUBLIC_ATTEMPT, attempt)
    try:
        OUTPUT_ROOT.mkdir(parents=True, mode=0o700, exist_ok=False)
        helpers.write_new(OUTPUT_ROOT / "attempt.json", attempt)
        load_json = lambda path, digest, label: json.loads(bound(path, digest, label))
        d2b_result = load_json(D2B_RESULT, D2B_RESULT_SHA256, "D2B result")
        if d2b_result.get("status") != "research_only_d2b_cash_hurdle_completion":
            raise d2c.StrategicOwnerEconomicsD2CError("D2B result identity differs")
        result = d2c.build_owner_economics(
            ledger_api.parse_canonical_ledger_bytes(bound(LEDGER, LEDGER_SHA256, "ledger")),
            bound(EONIA, EONIA_SHA256, "EONIA"), bound(ESTR, ESTR_SHA256, "ESTR"),
            load_json(TAX, TAX_SHA256, "tax"), load_json(DEPLOYABLE, DEPLOYABLE_SHA256, "deployable"),
            load_json(SIGNED, SIGNED_SHA256, "signed"), load_json(ACCEPTANCE, ACCEPTANCE_SHA256, "acceptance"),
        )
        helpers.write_new(OUTPUT_ROOT / "result.json", {**result, "attempt": attempt})
        receipt = {**result, "private_result_sha256": helpers.file_sha256(OUTPUT_ROOT / "result.json"), **{key: attempt[key] for key in ("ledger_sha256", "eonia_sha256", "estr_sha256", "tax_sha256", "deployable_sha256", "signed_sha256", "acceptance_sha256", "d2b_result_sha256", "independent_review_sha256", "reviewed_files")}, "allocation_deployment_orders_trades_authorized": False}
        helpers.write_new(PUBLIC_RECEIPT, receipt)
        return receipt
    except Exception as exc:
        failure = {"status": "failed_no_retry", "error_type": type(exc).__name__, "error": str(exc)[:500], "independent_review_sha256": review_sha, "reviewed_files": files, "portfolio_authority": "none", "allocation_deployment_orders_trades_authorized": False}
        helpers.write_new(PUBLIC_RECEIPT, failure)
        raise


if __name__ == "__main__":
    print(json.dumps(run_once(), sort_keys=True))
