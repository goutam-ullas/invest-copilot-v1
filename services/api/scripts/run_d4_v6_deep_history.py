"""Run the single D4-V6 seven-point deep-history successor attempt."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "services/api"))

from app.fund_policy import d4_v6_deep_history as kernel  # noqa: E402


ATTEMPT_ID = "d4-v6-seven-point-20260815-v3"
PREREGISTRATION = REPO_ROOT / "docs/fund/d4-v6-seven-point-deep-history-successor-preregistration-2026-08-15.md"
PREREGISTRATION_SHA = "93a6423d607427372efe16d00af5866fa694660c239876230896c8f2aa9a4964"
PREREGISTRATION_REVIEW = REPO_ROOT / "docs/fund/d4-v6-seven-point-deep-history-successor-preregistration-independent-review-2026-08-15.md"
PREREGISTRATION_REVIEW_SHA = "d086238547e912dbb43c206b0629a93286c659d4a3087fb168723d581c00fa0c"
KERNEL_SHA = "367570bd862c03010b9b0680df32019f97f8c609a6c24897aae1e7c074bff780"
V2_REMEDIATION = REPO_ROOT / "docs/fund/d4-v6-seven-point-v2-content-sanity-remediation-2026-08-15.md"
V2_REMEDIATION_SHA = "d4c53ca1e6153425fd2e9f6f037903a049b5ecb3627703e4e9ef28ec582f5c34"
V2_REMEDIATION_REVIEW = REPO_ROOT / "docs/fund/d4-v6-seven-point-v2-content-sanity-remediation-independent-review-2026-08-15.md"
V2_REMEDIATION_REVIEW_SHA = "b60900737f0a3e53d2f3de8c0a2f3c3db2d26e2668d466ed61cf26257d0b844c"
V1_BINDINGS = (
    (REPO_ROOT / "docs/fund/d4-v6-seven-point-deep-history-public-receipt-2026-08-15.json", "832e78e5089fd12a028ff521845d32606576d94a36a5f12546060b84375e7750"),
    (REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-v6-seven-point-v1/attempt-consumed.json", "49d93d5bea19e5c16744f22ce76d8132652288447d8ed336bc432f8bcb78b09a"),
    (REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-v6-seven-point-v1/terminal-receipt.json", "76d0c4dcd89633b020ed8d1f2593426e33034663f2b1906a0dba42bdb7733d93"),
)
V2_BINDINGS = (
    (REPO_ROOT / "docs/fund/d4-v6-seven-point-deep-history-v2-public-receipt-2026-08-15.json", "dca658eadbe857d4bc7f7e98bdfaa1c482b5480dad8e991ad6e924b458bff6a7"),
    (REPO_ROOT / "docs/fund/d4-v6-seven-point-deep-history-v2-public-aggregate-2026-08-15.json", "ef111d121835bb70129a485e8991b737fd632f25826719130306d8f8b2f6fe12"),
    (REPO_ROOT / "docs/fund/d4-v6-seven-point-deep-history-v2-result-2026-08-15.md", "d08bb7dca0ff450ce2b1f8070c2c9ca15f442adcda29781abd071b68d577fbc9"),
    (REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-v6-seven-point-v2/attempt-consumed.json", "8b6afea1567ff97db8e4761ee152bb4f018e26d5f85f876b2b6f02b324157383"),
    (REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-v6-seven-point-v2/result.json", "323f5bfc0b80a24a5222d5b28f5d5b5dcbed26a83d184e19b243fe673f17a3ee"),
    (REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-v6-seven-point-v2/terminal-receipt.json", "23610cd75e56b23ad0b1cf327b7911007eeaf367206fe33769664776a39996f5"),
    (REPO_ROOT / "docs/fund/d4-v6-seven-point-v2-terminal-independent-review-2026-08-15.md", "75e063918b367e1d3e43ad657458ea41b0e7e6e715adc3aef366aba7ee017547"),
)
V3_REMEDIATION = REPO_ROOT / "docs/fund/d4-v6-seven-point-v3-empty-history-remediation-2026-08-15.md"
V3_REMEDIATION_SHA = "3a31a1ba1878963ea254c1bf9fa459ca615bb023ee03a87f907aff69a4718497"
V3_REMEDIATION_REVIEW = REPO_ROOT / "docs/fund/d4-v6-seven-point-v3-empty-history-remediation-independent-review-2026-08-15.md"
V3_REMEDIATION_REVIEW_SHA = "5ad0e4ac0b38a13811cae50b0886b0c4054347dc0b6a343837c60a7e5f245e8a"
PUBLIC_BINDINGS = (
    (REPO_ROOT / "docs/fund/master-plan-v6-risk-tolerance-agnostic-frontier-2026-08-15.md", "414b54b1a995e0adccf5b5098bc5c4ca509b6ecc67401e5e9ad3d8a911b53601"),
    (REPO_ROOT / "docs/fund/master-plan-v6-risk-tolerance-agnostic-frontier-independent-review-2026-08-15.md", "2d99faca48d16068a929b312cc208bc59f3ef4fca6c17065e77e87a8fde949c0"),
    (REPO_ROOT / "docs/fund/d4-deep-history-outcome-preregistration-2026-08-15.md", "663f1ad2cf980d0d192a54ca9c2d2eace04e6749b044a1fdf7b0805c214add80"),
    (REPO_ROOT / "docs/fund/d4-deep-history-outcome-v4-terminal-independent-review-2026-08-15.md", "056328569fd11294cf8afa35282b53287304657faee0712edc75296004cb958b"),
    (REPO_ROOT / "docs/fund/d4-return-convention-reconciliation-gate-2026-08-15.md", "9900bba934ae4355afcc5120605adf1c0495618e6528c7eca9ae2c2f952bd0dd"),
    (REPO_ROOT / "docs/fund/d4-source-content-sanity-v1-2026-08-15.md", "e5a98ed0d19e036cd5f1dba75c748d2932fe552acf3b5758aef68cb7677ccc7e"),
)
SOURCE = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-source-data/jst-d4-normalized.csv"
SOURCE_SHA = "8de594b800238c293d3fb3b0d60f70d811e1181e68d1bd2f00ceb1fb842c79fc"

PRIVATE_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-v6-seven-point-v3"
MARKER = PRIVATE_ROOT / "attempt-consumed.json"
PRIVATE_RESULT = PRIVATE_ROOT / "result.json"
PRIVATE_TERMINAL = PRIVATE_ROOT / "terminal-receipt.json"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/d4-v6-seven-point-deep-history-v3-public-receipt-2026-08-15.json"
PUBLIC_AGGREGATE = REPO_ROOT / "docs/fund/d4-v6-seven-point-deep-history-v3-public-aggregate-2026-08-15.json"
PUBLIC_RESULT = REPO_ROOT / "docs/fund/d4-v6-seven-point-deep-history-v3-result-2026-08-15.md"


def sha256_bytes(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def sha256_path(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def canonical_json(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def atomic_write(path: Path, body: bytes, mode: int) -> None:
    if path.exists():
        raise FileExistsError(f"governed output exists: {path.name}")
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb", closefd=False) as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        os.close(descriptor)
    try:
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def validate_public_contract() -> str:
    for path, expected in (
        (PREREGISTRATION, PREREGISTRATION_SHA),
        (PREREGISTRATION_REVIEW, PREREGISTRATION_REVIEW_SHA),
        (Path(kernel.__file__).resolve(), KERNEL_SHA),
        (V2_REMEDIATION, V2_REMEDIATION_SHA),
        (V2_REMEDIATION_REVIEW, V2_REMEDIATION_REVIEW_SHA),
        (V3_REMEDIATION, V3_REMEDIATION_SHA),
        (V3_REMEDIATION_REVIEW, V3_REMEDIATION_REVIEW_SHA),
        *PUBLIC_BINDINGS,
        *V1_BINDINGS,
        *V2_BINDINGS,
    ):
        if sha256_path(path) != expected:
            raise ValueError(f"contract hash differs: {path.name}")
    return sha256_path(Path(__file__).resolve())


def create_marker(runner_sha: str) -> None:
    if PRIVATE_ROOT.exists() or PUBLIC_RECEIPT.exists() or PUBLIC_AGGREGATE.exists() or PUBLIC_RESULT.exists():
        raise FileExistsError("D4-V6 output exists; retry prohibited")
    os.mkdir(PRIVATE_ROOT, 0o700)
    os.chmod(PRIVATE_ROOT, 0o700)
    marker = {
        "artifact": "d4_v6_seven_point_attempt_marker",
        "attempt_id": ATTEMPT_ID,
        "consumed_at": datetime.now(timezone.utc).isoformat(),
        "kernel_sha256": KERNEL_SHA,
        "preregistration_review_sha256": PREREGISTRATION_REVIEW_SHA,
        "preregistration_sha256": PREREGISTRATION_SHA,
        "runner_sha256": runner_sha,
        "schema_version": "1.0",
        "status": "consumed_before_input_open",
    }
    atomic_write(MARKER, canonical_json(marker), 0o600)


def result_memo(aggregate: dict[str, Any]) -> bytes:
    lines = [
        "# D4-V6 Seven-Point Deep-History Result",
        "",
        "**Evidence:** non-PIT discovery and stress; generic three-asset proxy only  ",
        "**Authority:** no selection, candidate admission, allocation, deployment, orders, or trades",
        "",
        "## Coverage",
        "",
        f"- Source countries: {aggregate['coverage']['source_country_count']}",
        f"- Analytical countries: {aggregate['coverage']['analytical_country_count']}",
        f"- Eligible country-years: {aggregate['coverage']['eligible_country_years']}",
        f"- Seven-year windows: {aggregate['coverage']['seven_year_windows']}",
        f"- Ten-year windows: {aggregate['coverage']['ten_year_windows']}",
        "",
        "## Equal-Country Hurdle Clearance",
        "",
        "| Point | Inflation + 3%, 7y | Bill proxy + 2.5%, 7y | Inflation + 3%, 10y | Bill proxy + 2.5%, 10y |",
        "|---|---:|---:|---:|---:|",
    ]
    for point in kernel.POINTS:
        values = []
        for horizon, metric in ((7, "INFLATION_PLUS_3_CLEARANCE"), (7, "BILL_RATE_PROXY_PLUS_2_5_CLEARANCE"), (10, "INFLATION_PLUS_3_CLEARANCE"), (10, "BILL_RATE_PROXY_PLUS_2_5_CLEARANCE")):
            value = aggregate["base_rates"][str(horizon)][point][metric]["equal_country_rate"]
            values.append("unavailable" if value is None else f"{100 * value:.1f}%")
        lines.append(f"| `{point}` | " + " | ".join(values) + " |")
    lines.extend([
        "",
        "## Boundaries",
        "",
        "Inflation-linked bonds map to the nominal-bond proxy; gold and commodities map to the bill proxy. The direction of resulting error is unknown. Modern six-sleeve evidence remains separate.",
        "",
        *[f"- `{item}`" for item in kernel.DISCLAIMERS],
        "",
    ])
    return "\n".join(lines).encode("utf-8")


def terminal_receipt(status: str, runner_sha: str, **updates: Any) -> dict[str, Any]:
    return {
        "artifact": "d4_v6_seven_point_terminal_receipt",
        "attempt_id": ATTEMPT_ID,
        "kernel_sha256": KERNEL_SHA,
        "preregistration_sha256": PREREGISTRATION_SHA,
        "runner_sha256": runner_sha,
        "schema_version": "1.0",
        "terminal_status": status,
        "authority": {
            "allocation": False, "candidate_admission": False, "deployment": False,
            "orders": False, "selection": False, "trades": False,
        },
        **updates,
    }


def recover_public_receipt() -> bool:
    if not PRIVATE_TERMINAL.exists() or PUBLIC_RECEIPT.exists():
        return False
    runner_sha = validate_public_contract()
    terminal_body = PRIVATE_TERMINAL.read_bytes()
    terminal = json.loads(terminal_body)
    if any(not path.exists() for path in (PRIVATE_RESULT, PUBLIC_AGGREGATE, PUBLIC_RESULT)):
        raise ValueError("completed output is absent during publication recovery")
    expected_terminal = terminal_receipt(
        "completed", runner_sha,
        aggregate_sha256=sha256_path(PUBLIC_AGGREGATE),
        private_result_sha256=sha256_path(PRIVATE_RESULT),
        public_result_sha256=sha256_path(PUBLIC_RESULT),
        source_sha256=SOURCE_SHA,
    )
    if terminal_body != canonical_json(expected_terminal):
        raise ValueError("private terminal differs during publication recovery")
    public = {**terminal, "private_terminal_receipt_sha256": sha256_bytes(terminal_body), "publication_recovered_without_economic_rerun": True}
    atomic_write(PUBLIC_RECEIPT, canonical_json(public), 0o644)
    return True


def main() -> int:
    marker_visible = False
    runner_sha = "UNVALIDATED"
    try:
        if PRIVATE_ROOT.exists():
            if recover_public_receipt():
                return 0
            raise FileExistsError("D4-V6 output exists; retry prohibited")
        runner_sha = validate_public_contract()
        create_marker(runner_sha)
        marker_visible = True
        source_body = SOURCE.read_bytes()
        if sha256_bytes(source_body) != SOURCE_SHA:
            raise ValueError("JST source hash differs")
        private, aggregate = kernel.calculate(source_body)
        private["lineage"] = {
            "attempt_id": ATTEMPT_ID, "kernel_sha256": KERNEL_SHA,
            "preregistration_sha256": PREREGISTRATION_SHA, "runner_sha256": runner_sha,
            "source_sha256": SOURCE_SHA,
        }
        aggregate["lineage"] = private["lineage"]
        private_body = canonical_json(private)
        aggregate_body = canonical_json(aggregate)
        memo_body = result_memo(aggregate)
        atomic_write(PRIVATE_RESULT, private_body, 0o600)
        atomic_write(PUBLIC_AGGREGATE, aggregate_body, 0o644)
        atomic_write(PUBLIC_RESULT, memo_body, 0o644)
        receipt = terminal_receipt(
            "completed", runner_sha,
            aggregate_sha256=sha256_bytes(aggregate_body),
            private_result_sha256=sha256_bytes(private_body),
            public_result_sha256=sha256_bytes(memo_body),
            source_sha256=SOURCE_SHA,
        )
        private_terminal_body = canonical_json(receipt)
        atomic_write(PRIVATE_TERMINAL, private_terminal_body, 0o600)
        public_receipt = {**receipt, "private_terminal_receipt_sha256": sha256_bytes(private_terminal_body)}
        atomic_write(PUBLIC_RECEIPT, canonical_json(public_receipt), 0o644)
        return 0
    except Exception as error:
        if marker_visible:
            if PRIVATE_TERMINAL.exists():
                existing = json.loads(PRIVATE_TERMINAL.read_bytes())
                if existing.get("terminal_status") == "completed":
                    return 1
            failure = terminal_receipt("failed", runner_sha, failure_class=type(error).__name__, failure_reason=str(error)[:200])
            if not PRIVATE_TERMINAL.exists():
                atomic_write(PRIVATE_TERMINAL, canonical_json(failure), 0o600)
            if not PUBLIC_RECEIPT.exists():
                public = {**failure, "private_terminal_receipt_sha256": sha256_path(PRIVATE_TERMINAL)}
                atomic_write(PUBLIC_RECEIPT, canonical_json(public), 0o644)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
