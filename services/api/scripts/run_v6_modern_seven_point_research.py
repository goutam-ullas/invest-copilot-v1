"""One-shot authenticated V6 modern-ledger, D1, and D2 research pipeline."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import sys
from datetime import datetime, timezone
from typing import Any, Mapping

import numpy


ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services/api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy import canonical_strategic_private_adapter_v1 as private_adapter  # noqa: E402
from app.fund_policy import d1_v6_modern_risk as d1  # noqa: E402
from app.fund_policy import d2_v6_modern_owner_economics as d2  # noqa: E402
from app.fund_policy import v6_modern_seven_point as ledger_api  # noqa: E402


ATTEMPT_ID = "v6-modern-seven-point-20260815-v2"
LINEAGE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/lineage.json"
LINEAGE_SHA = "48ba25321f3867940dee0e14aa80c3d3e9db57842d04d2410494dae5a8cafc5e"
PANEL = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/extended-panels-v1/extended-panels.csv"
PANEL_SHA = "ddf3f06fd1f23f86062887966963aca27e8d0d3caa1fe98c03cf58f52f29343e"
HICP = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/inflation-vintages/stage4-netherlands-hicp-panel-export-v1.json"
HICP_SHA = "49019be6dc32dfc69110982cd8016fcbdc194177fda7c6800ce0868a4a6ffb3e"
CASH_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/cash-benchmark"
EONIA, EONIA_SHA = CASH_ROOT / "ecb-eonia-raw.csv", "7db144f104dcae42a072d79adb69407637bdd5c91a4afd1b77d27e36ede22458"
ESTR, ESTR_SHA = CASH_ROOT / "ecb-estr-raw.csv", "c60b74e9013aa2d409d75360cfb2668b4a5d8508e42763b61999f074d7fcafde"
TAX, TAX_SHA = ROOT / "docs/fund/nl-box3-tax-reserve-2026-08-04.json", "7212e6f5a71980da2f767699e0d5d096ca50de46b57f0ffab85e22042a9eb542"
DEPLOYABLE, DEPLOYABLE_SHA = ROOT / "docs/fund/stage1-deployable-capital-2026-08-04.json", "5bf4fa909f8769a554048bd7197b429f5831db5b5686c0c7c911027d24e0430c"
SIGNED, SIGNED_SHA = ROOT / "docs/fund/stage1-signed-completion-2026-08-04.json", "f281d15b3b2c9be23e5df7194db6b378f5c67ebf1d3cc620fe6658a620a41a7f"
ACCEPTANCE, ACCEPTANCE_SHA = ROOT / "docs/fund/stage2-dutch-tax-measurement-owner-acceptance-2026-08-06.json", "5d8cf0ec415b89b62dbba36d628ec9cdd75906be2bb9e5959c3326397d74cdf4"

V1_FAILURE_RECEIPT = ROOT / "docs/fund/v6-modern-seven-point-public-receipt-2026-08-15.json"
V1_FAILURE_RECEIPT_SHA = "5c6bca717ba2a9bad1eb80ac9d36788c38c0e140f950195a75b3ce4f08f1fd7c"
IMPLEMENTATION_REVIEW = ROOT / "docs/fund/v6-modern-seven-point-v2-implementation-independent-review-2026-08-15.json"
PRIVATE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v6-modern-seven-point-v2"
MARKER = PRIVATE_ROOT / "attempt-consumed.json"
PRIVATE_LEDGER = PRIVATE_ROOT / "ledger.jsonl"
PRIVATE_D1 = PRIVATE_ROOT / "d1-result.json"
PRIVATE_D2 = PRIVATE_ROOT / "d2-result.json"
PRIVATE_TERMINAL = PRIVATE_ROOT / "terminal-receipt.json"
PUBLIC_D1 = ROOT / "docs/fund/v6-modern-seven-point-v2-d1-public-result-2026-08-15.json"
PUBLIC_D2 = ROOT / "docs/fund/v6-modern-seven-point-v2-d2-public-result-2026-08-15.json"
PUBLIC_RECEIPT = ROOT / "docs/fund/v6-modern-seven-point-v2-public-receipt-2026-08-15.json"

REVIEWED_PATHS = (
    "docs/fund/v6-modern-seven-point-ledger-preregistration-2026-08-15.md",
    "docs/fund/d1-v6-modern-seven-point-risk-preregistration-2026-08-15.md",
    "docs/fund/d2-v6-modern-seven-point-owner-economics-preregistration-2026-08-15.md",
    "docs/fund/v6-modern-seven-point-design-batch-independent-review-2026-08-15.md",
    "docs/fund/v6-modern-seven-point-v1-terminal-failure-2026-08-15.md",
    "services/api/app/fund_policy/v6_modern_seven_point.py",
    "services/api/app/fund_policy/d1_v6_modern_risk.py",
    "services/api/app/fund_policy/d2_v6_modern_owner_economics.py",
    "services/api/scripts/run_v6_modern_seven_point_research.py",
    "services/api/tests/test_v6_modern_seven_point.py",
    "services/api/tests/test_d1_v6_modern_risk.py",
    "services/api/tests/test_d2_v6_modern_owner_economics.py",
    "services/api/tests/test_run_v6_modern_seven_point_research.py",
    "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
    "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py",
    "services/api/app/fund_policy/strategic_owner_economics_d2a.py",
    "services/api/app/fund_policy/strategic_owner_economics_d2b.py",
    "services/api/app/fund_policy/strategic_owner_economics_d2c.py",
)
AUTHORITY = {
    "allocation": False, "candidate_admission": False, "deployment": False,
    "orders": False, "selection": False, "trades": False,
}


class V6ModernResearchRunnerError(RuntimeError):
    pass


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sha256_path(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def canonical_json(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def write_new(path: Path, raw: bytes, mode: int) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb", closefd=False) as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        os.close(descriptor)
    parent = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


def reviewed_files() -> dict[str, str]:
    return {path: sha256_path(ROOT / path) for path in REVIEWED_PATHS}


def require_implementation_review() -> tuple[str, dict[str, str]]:
    raw = IMPLEMENTATION_REVIEW.read_bytes()
    try:
        review = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise V6ModernResearchRunnerError("implementation review differs") from exc
    expected = reviewed_files()
    if not (
        isinstance(review, Mapping)
        and review.get("classification") == "substantive"
        and review.get("verdict") == "CLEAN"
        and review.get("severity_counts") == {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
        and review.get("reviewed_files") == expected
    ):
        raise V6ModernResearchRunnerError("implementation review differs")
    return sha256_bytes(raw), expected


def require_runtime() -> dict[str, str]:
    actual = {
        "python_implementation": platform.python_implementation(),
        "python_version": platform.python_version(),
        "numpy_version": numpy.__version__,
    }
    expected = {"python_implementation": "CPython", "python_version": "3.12.13", "numpy_version": "2.1.3"}
    if actual != expected:
        raise V6ModernResearchRunnerError("runtime identity differs")
    return actual


def bound(path: Path, digest: str, label: str) -> bytes:
    raw = path.read_bytes()
    if sha256_bytes(raw) != digest:
        raise V6ModernResearchRunnerError(f"{label} binding differs")
    return raw


def require_v1_failure() -> None:
    try:
        payload = json.loads(bound(V1_FAILURE_RECEIPT, V1_FAILURE_RECEIPT_SHA, "V1 failure receipt"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise V6ModernResearchRunnerError("V1 failure receipt differs") from exc
    if not isinstance(payload, Mapping) or payload.get("status") != "failed_no_retry":
        raise V6ModernResearchRunnerError("V1 failure receipt differs")


def adapt_bound_panel(panel_raw: bytes, lineage_raw: bytes) -> Any:
    return private_adapter.adapt_authenticated_private_panel(panel_raw, lineage_raw)


def public_d1_result(result: Mapping[str, Any]) -> dict[str, Any]:
    projected = json.loads(canonical_json(result))
    for point in projected["point_results"]:
        point.pop("variant_measurements", None)
    projected["detail_policy"] = "variant_measurements_private_aggregate_public"
    projected["publication_validity"] = {
        "required_receipt": str(PUBLIC_RECEIPT.relative_to(ROOT)),
        "required_receipt_status": "completed_pending_terminal_review",
        "orphan_result_valid": False,
    }
    return projected


def public_d2_result(result: Mapping[str, Any]) -> dict[str, Any]:
    projected = json.loads(canonical_json(result))
    projected["publication_validity"] = {
        "required_receipt": str(PUBLIC_RECEIPT.relative_to(ROOT)),
        "required_receipt_status": "completed_pending_terminal_review",
        "orphan_result_valid": False,
    }
    return projected


def input_hashes() -> dict[str, str]:
    return {
        "acceptance_sha256": ACCEPTANCE_SHA,
        "deployable_sha256": DEPLOYABLE_SHA,
        "eonia_sha256": EONIA_SHA,
        "estr_sha256": ESTR_SHA,
        "hicp_sha256": HICP_SHA,
        "lineage_sha256": LINEAGE_SHA,
        "panel_sha256": PANEL_SHA,
        "signed_envelope_sha256": SIGNED_SHA,
        "tax_sha256": TAX_SHA,
    }


def completed_terminal(
    *,
    review_sha: str,
    runtime_identity: Mapping[str, str],
    ledger_sha: str,
    d1_raw: bytes,
    public_d1_raw: bytes,
    d2_raw: bytes,
    public_d2_raw: bytes,
    complete_path_counts: Mapping[str, int],
) -> dict[str, Any]:
    return {
        "artifact": "v6_modern_seven_point_terminal_receipt",
        "attempt_id": ATTEMPT_ID,
        "authority": AUTHORITY,
        "complete_path_counts": dict(complete_path_counts),
        "d1_private_sha256": sha256_bytes(d1_raw),
        "d1_public_sha256": sha256_bytes(public_d1_raw),
        "d2_private_sha256": sha256_bytes(d2_raw),
        "d2_public_sha256": sha256_bytes(public_d2_raw),
        "implementation_review_sha256": review_sha,
        "input_hashes": input_hashes(),
        "ledger_sha256": ledger_sha,
        "marker_sha256": sha256_path(MARKER),
        "runtime_identity": dict(runtime_identity),
        "status": "completed_pending_terminal_review",
    }


def publish_completed(public_d1_raw: bytes, public_d2_raw: bytes, terminal: Mapping[str, Any], files: Mapping[str, str]) -> dict[str, Any]:
    write_new(PUBLIC_D1, public_d1_raw, 0o644)
    write_new(PUBLIC_D2, public_d2_raw, 0o644)
    write_new(PRIVATE_TERMINAL, canonical_json(terminal), 0o600)
    receipt = {
        **terminal,
        "artifact": "v6_modern_seven_point_public_receipt",
        "private_terminal_sha256": sha256_path(PRIVATE_TERMINAL),
        "reviewed_files": dict(files),
    }
    write_new(PUBLIC_RECEIPT, canonical_json(receipt), 0o644)
    return receipt


def record_failure(exc: Exception, review_sha: str) -> None:
    failure = {
        "artifact": "v6_modern_seven_point_public_receipt",
        "attempt_id": ATTEMPT_ID,
        "authority": AUTHORITY,
        "error_class": type(exc).__name__,
        "implementation_review_sha256": review_sha,
        "input_hashes": input_hashes(),
        "marker_sha256": sha256_path(MARKER),
        "status": "failed_no_retry",
    }
    if not PRIVATE_TERMINAL.exists():
        write_new(PRIVATE_TERMINAL, canonical_json(failure), 0o600)
    if not PUBLIC_RECEIPT.exists():
        write_new(PUBLIC_RECEIPT, canonical_json(failure), 0o644)


def _json_input(path: Path, digest: str, label: str) -> dict[str, Any]:
    try:
        value = json.loads(bound(path, digest, label))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise V6ModernResearchRunnerError(f"{label} JSON differs") from exc
    if not isinstance(value, dict):
        raise V6ModernResearchRunnerError(f"{label} JSON differs")
    return value


def run_once() -> dict[str, Any]:
    if any(path.exists() for path in (PRIVATE_ROOT, PUBLIC_D1, PUBLIC_D2, PUBLIC_RECEIPT)):
        raise FileExistsError("V6 modern research output exists; retry prohibited")
    runtime_identity = require_runtime()
    review_sha, files = require_implementation_review()
    require_v1_failure()
    os.mkdir(PRIVATE_ROOT, 0o700)
    os.chmod(PRIVATE_ROOT, 0o700)
    marker = {
        "artifact": "v6_modern_seven_point_attempt_marker",
        "attempt_id": ATTEMPT_ID,
        "authority": AUTHORITY,
        "consumed_at": datetime.now(timezone.utc).isoformat(),
        "implementation_review_sha256": review_sha,
        "runtime_identity": runtime_identity,
        "status": "consumed_before_private_input_open",
    }
    write_new(MARKER, canonical_json(marker), 0o600)
    try:
        lineage_raw = bound(LINEAGE, LINEAGE_SHA, "lineage")
        panel_raw = bound(PANEL, PANEL_SHA, "panel")
        panel = adapt_bound_panel(panel_raw, lineage_raw)
        ledger = ledger_api.execute(panel)
        ledger_raw = ledger_api.canonical_ledger_bytes(ledger)
        ledger_sha = sha256_bytes(ledger_raw)
        write_new(PRIVATE_LEDGER, ledger_raw, 0o600)

        d1_result = d1.build_risk_report(ledger, ledger_sha256=ledger_sha)
        d2_result = d2.build_owner_economics(
            ledger,
            _json_input(HICP, HICP_SHA, "HICP"),
            bound(EONIA, EONIA_SHA, "EONIA"),
            bound(ESTR, ESTR_SHA, "ESTR"),
            _json_input(TAX, TAX_SHA, "tax"),
            _json_input(DEPLOYABLE, DEPLOYABLE_SHA, "deployable"),
            _json_input(SIGNED, SIGNED_SHA, "signed"),
            _json_input(ACCEPTANCE, ACCEPTANCE_SHA, "acceptance"),
        )
        d1_raw, d2_raw = canonical_json(d1_result), canonical_json(d2_result)
        write_new(PRIVATE_D1, d1_raw, 0o600)
        write_new(PRIVATE_D2, d2_raw, 0o600)
        public_d1_raw = canonical_json(public_d1_result(d1_result))
        public_d2_raw = canonical_json(public_d2_result(d2_result))
        terminal = completed_terminal(
            review_sha=review_sha,
            runtime_identity=runtime_identity,
            ledger_sha=ledger_sha,
            d1_raw=d1_raw,
            public_d1_raw=public_d1_raw,
            d2_raw=d2_raw,
            public_d2_raw=public_d2_raw,
            complete_path_counts=ledger_api.completion_counts(ledger),
        )
        return publish_completed(public_d1_raw, public_d2_raw, terminal, files)
    except Exception as exc:
        record_failure(exc, review_sha)
        raise


if __name__ == "__main__":
    run_once()
