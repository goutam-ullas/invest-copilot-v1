"""Authenticated, one-attempt PMO1 Phase A runner.

Construction and synthetic testing of this module do not authorize execution.
Every real private read remains behind the separately supplied gate artifacts.
"""

from __future__ import annotations

import calendar
import datetime
import hashlib
import json
import math
import os
import pathlib
import re
import stat
import sys
from typing import Mapping, Sequence

from app.fund_policy import pmo1_phase_a_kernel_v2 as kernel


class PMO1PhaseARunnerError(RuntimeError):
    pass


ROOT = pathlib.Path("${PROJECT_ROOT}")
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
OWNER_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
V1_TERMINAL_STATE = OWNER_ROOT / "pmo1-phase-a-v1.run-state.json"
PRIVATE_ROOT = OWNER_ROOT / "pmo1-phase-a-v4"
STATE_PATH = OWNER_ROOT / "pmo1-phase-a-v4.run-state.json"
STATE_NEXT = OWNER_ROOT / ".pmo1-phase-a-v4.run-state.json.next"
PUBLIC_RECEIPT = ROOT / "docs/fund/PMO1-phase-A-v4-public-receipt-2026-08-12.json"
PUBLIC_PENDING = ROOT / "docs/fund/.PMO1-phase-A-v4-public-receipt-2026-08-12.json.pending"
FEATURE_PANEL = OWNER_ROOT / "pmo1-stage0-v2/feature-panel.json"
OUTCOME_ROOT = OWNER_ROOT / "pmo1-alfred-successor-replay-v2"
OUTCOME_MANIFEST = OUTCOME_ROOT / "materialization-manifest.json"
OUTCOME_PATHS = {
    "BAMLH0A0HYM2": OUTCOME_ROOT / "BAMLH0A0HYM2.jsonl",
    "CPIAUCSL": OUTCOME_ROOT / "CPIAUCSL.jsonl",
    "DGS10": OUTCOME_ROOT / "DGS10.jsonl",
    "INDPRO": OUTCOME_ROOT / "INDPRO.jsonl",
    "T10YIE": OUTCOME_ROOT / "T10YIE.jsonl",
}
SOURCE_SNAPSHOT = OWNER_ROOT / "pmo1-phase-a-v2/sealed-outcome-snapshot.json"
SOURCE_SNAPSHOT_SHA256 = "d5b6736f2871b83576d98cc38d2e8575ddadc6603d5ad9689861382294ec1952"
SOURCE_SNAPSHOT_BYTES = 156136
SOURCE_ATTEMPT_ID = "619f2e2e671d52f17c0c56f6639bcea83328337f22f170a5ccb19e8fde2c26d5"
RUNTIME_EXECUTABLE = ROOT / "services/api/.fund-runtime/cpython-3.13.12/bin/python3.13"
RUNNER_SCRIPT = ROOT / "services/api/scripts/run_pmo1_phase_a_v4.py"

DESIGN_HASHES = {
    "v1": "2da756a16e47d7c2e20819fe71103f7712700eaa683792b20cd63b66b0efbe59",
    "v2": "65ffad210e797d86af32de442207289f7e330783af9f3ec78c24f363cabd0f10",
    "v3": "13cdc666b0bfb7dc816a25218a6cfe375c0aaf8faddb7c2fc35bd1ab5d88f3e0",
    "v4": "6042539a7c2e87332f6a1359587375689763cb3bc439f245e5d25066e432b59f",
    "v5": "a85eba6e804d82233a1e0516feedef859371209304880809d9c2d79ef65f82e7",
    "v6": "4bee5470e5a55efdeada037aa8d7605c04e171a7868621d09e944b905a386256",
    "v7": "d5c3c74ee75ed31f3a06aecd3f9010a5dc37d0adb16b05fb3bc06cf0f3b03663",
    "v8": "76319ddd54b1a0c36b90bd3a088fe77cc5c4cef6ad23c2523e8a3c1ee142022a",
    "v9": "06325905d49440e49a1afdf5b6a19064ce262fda63735bbf208cab3cf355e478",
    "v10": "ab46c34ba01a4f4686076977e77f1ac66305e64902be7271a98bf78bdff02e17",
    "v11": "b14cf32bb59f8faa53ff310cfff709116d4173cd11754175fe7ec800b2f17340",
    "v12": "c4b0df5d906d85bcfa49a8889f26334ab464f6dfa8b5dc1e95373711053fa390",
}
MERGED_DESIGN_SHA256 = "74ac443affbf52865e3f155f9d38ea2550fa8ea527ed443f7d2af201b9319d24"
V9_DESIGN_REVIEW_SHA256 = "9e995ca5a66fffde908f017a12d288c33c99c7da783ee888110b107dd4c3a210"
V9_DESIGN_ACCEPTANCE_SHA256 = "80fd8e053fccb27f1bf41dff4c94f2a177698820b86cb54a73ab159b950b3d59"
V10_REVIEW_SHA256 = "951203a82d395eda978333e0ebe375149514b4bb22637a0cc61a8a22546e96ab"
V11_REVIEW_SHA256 = "b72bbff4ed44dbf2f6b2c7373ad55da5eafc2196f337c6cc1d31353011a22a7f"
V12_DESIGN_REVIEW_SHA256 = "752ae5ac0b480d777920b3c93d2079bd01cb823b6a73a407e215a8f3c9893f84"
V12_DESIGN_ACCEPTANCE_SHA256 = "6efaa97df507d3e8b7d221bce3dd1b06d407c78a809e1cca2c114bf038591d77"
SUCCESSOR_REQUEST_SHA256 = "f02ebd12c2470fb5208a7bfe88f7b6914b30e66e6fc6d0ccdc25bde332329e8f"
DESIGN_REVIEW_SHA256 = "a8fd2f25ba35ddb456ab63ae53b5b931fe4b917661b02591354c0aadb37d7a50"
DESIGN_ACCEPTANCE_SHA256 = "81a886224df4c60354aa093b2a824554aaaa055b954d633bcc3d6425424dffae"
TERMINAL_V1_REVIEW_SHA256 = "f1bdb2cd190c94bfee10cf4c2c42962d3d83802532a42121a8aa56d074cd9bec"
KERNEL_SHA256 = "84075c1cc98915c1f9a030795937618d9f8e432f78cbb77d70b9ded7647daa16"
FEATURE_PANEL_SHA256 = "cecd86ff2349cf8d0911a7edda815a25c0767fc264677d016aa358f5c7721de2"
OUTCOME_MANIFEST_SHA256 = "2eff85634109118fd009246fb1ee6c498279c4cb6e9916826af8b8c355c91447"
PREREGISTRATION_V4_SHA256 = "3f8c55b54460c511af86f0b6bd7754f5b151654e73ed933a9792a8f498d1162f"
ANCHOR_ACCEPTANCE_SHA256 = "33f643c00b3dec12aef79a33df15b9c72d11982e5d3184ee3d117b600b8b0dc9"

V1_V9_DESIGN_PATHS = tuple(
    ROOT / f"docs/fund/PMO1-phase-A-authenticated-runner-{name}-2026-08-11.json"
    for name in (
        "v1-owner-decision-request", "v2-json-patch-closure", "v3-terminal-closure",
        "v4-final-closure", "v5-terminal-closure", "v6-terminal-closure",
        "v7-authority-and-method-closure", "v8-runtime-and-authority-binding",
        "v9-terminal-machine-closure",
    )
)
V10_V12_DESIGN_PATHS = (
    ROOT / "docs/fund/PMO1-phase-A-authenticated-runner-v10-identity-v3-consumer-owner-decision-request-2026-08-12.json",
    ROOT / "docs/fund/PMO1-phase-A-authenticated-runner-v11-governance-and-tree-closure-owner-decision-request-2026-08-12.json",
    ROOT / "docs/fund/PMO1-phase-A-authenticated-runner-v12-exact-gate-closure-owner-decision-request-2026-08-12.json",
)
DESIGN_PATHS = (*V1_V9_DESIGN_PATHS, *V10_V12_DESIGN_PATHS)
V9_DESIGN_REVIEW = ROOT / "docs/fund/PMO1-phase-A-authenticated-runner-v9-terminal-independent-review-2026-08-11.json"
V9_DESIGN_ACCEPTANCE = ROOT / "docs/fund/PMO1-phase-A-authenticated-runner-v9-owner-acceptance-2026-08-11.json"
V10_REVIEW = ROOT / "docs/fund/PMO1-phase-A-authenticated-runner-v10-identity-v3-consumer-owner-decision-request-independent-review-2026-08-12.json"
V11_REVIEW = ROOT / "docs/fund/PMO1-phase-A-authenticated-runner-v11-governance-and-tree-closure-owner-decision-request-independent-review-2026-08-12.json"
V12_DESIGN_REVIEW = ROOT / "docs/fund/PMO1-phase-A-authenticated-runner-v12-exact-gate-closure-owner-decision-request-independent-review-2026-08-12.json"
V12_DESIGN_ACCEPTANCE = ROOT / "docs/fund/PMO1-phase-A-authenticated-runner-v12-exact-gate-closure-owner-acceptance-2026-08-12.json"
SUCCESSOR_REQUEST = ROOT / "docs/fund/PMO1-phase-A-v3-reference-period-successor-owner-decision-request-2026-08-12.json"
DESIGN_REVIEW = ROOT / "docs/fund/PMO1-phase-A-v3-reference-period-successor-owner-decision-request-independent-review-2026-08-12.json"
DESIGN_ACCEPTANCE = ROOT / "docs/fund/PMO1-phase-A-v3-reference-period-successor-owner-acceptance-2026-08-12.json"
V7_PATCH = ROOT / "docs/fund/PMO1-phase-A-v7-unscoreable-climatology-preregistration-patch-2026-08-12.json"
V7_PATCH_SHA256 = "c0b9dd9a23a242b2738a4a2fe3a69003f3e6a8996997b386e43b39af35b5498f"
V7_REVIEW = ROOT / "docs/fund/PMO1-phase-A-v7-unscoreable-climatology-preregistration-patch-independent-review-2026-08-12.json"
V7_REVIEW_SHA256 = "116f7e8f3808d8b8a537ebba1ebc3daf7d769cd1b72e459049af7392478a9a43"
V7_ACCEPTANCE = ROOT / "docs/fund/PMO1-phase-A-v7-unscoreable-climatology-preregistration-patch-owner-acceptance-2026-08-12.json"
V7_ACCEPTANCE_SHA256 = "1615e71d2fb6f1350e472ca0e38145bac125e66437b53ae7d7114dd7c50273e8"
TERMINAL_V1_REVIEW = ROOT / "docs/fund/PMO1-phase-A-v1-terminal-failure-independent-review-2026-08-12.json"
IMPLEMENTATION_REVIEW = ROOT / "docs/fund/PMO1-phase-A-v4-unscoreable-climatology-successor-implementation-independent-review-2026-08-12.json"
RUNTIME_IDENTITY = ROOT / "docs/fund/PMO1-phase-A-runtime-identity-v3-public-receipt-2026-08-12.json"
RUNTIME_REVIEW = ROOT / "docs/fund/PMO1-phase-A-runtime-identity-v3-terminal-independent-review-2026-08-12.json"
RUNTIME_FAILURE = ROOT / "docs/fund/PMO1-phase-A-runtime-identity-v3-failure-receipt-2026-08-12.json"
RUNTIME_MANIFEST = ROOT / "docs/fund/private/PMO1-phase-A-runtime-construction-v7-tree-manifest.json"
RUNTIME_MANIFEST_SHA256 = "44a5748873b112a206e887c9a8c0d5f0e30593c6527bbbdce101345424e7a0b5"
RUNTIME_MANIFEST_BYTES = 348419
RUNTIME_ENTRY_COUNT = 2051
MODULE_AUTHORIZATION = ROOT / "docs/fund/PMO1-phase-A-v4-module-execution-use-owner-authorization-2026-08-12.json"
FRESH_ATTESTATION = ROOT / "docs/fund/PMO1-phase-A-v4-fresh-namespace-attestation-2026-08-12.json"
FRESH_REVIEW = ROOT / "docs/fund/PMO1-phase-A-v4-fresh-namespace-attestation-independent-review-2026-08-12.json"
ATTEMPT_AUTHORIZATION = ROOT / "docs/fund/PMO1-phase-A-v4-one-attempt-owner-authorization-2026-08-12.json"

IMPLEMENTATION_PATHS = (
    ROOT / "services/api/app/fund_policy/pmo1_phase_a_kernel_v2.py",
    ROOT / "services/api/app/fund_policy/pmo1_phase_a_runner_v4.py",
    ROOT / "services/api/scripts/run_pmo1_phase_a_v4.py",
    ROOT / "services/api/tests/test_pmo1_phase_a_kernel_v2.py",
    ROOT / "services/api/tests/test_pmo1_phase_a_runner_v4.py",
    ROOT / "services/api/tests/test_run_pmo1_phase_a_v4.py",
)
REVIEWED_IMPLEMENTATION_PATHS = IMPLEMENTATION_PATHS
FINAL_NAMES = (
    "sealed-outcome-snapshot.json", "candidate-status-panel.json",
    "fitted-components.json", "bootstrap-cell-results.json",
    "selected-forecast-panel.json", "private-manifest.json",
)
FINAL_PATHS = tuple(PRIVATE_ROOT / name for name in FINAL_NAMES)
PENDING_PATHS = tuple(PRIVATE_ROOT / f".{name}.pending" for name in FINAL_NAMES)
FINAL_PATH_BY_NAME = {name: path for name, path in zip(FINAL_NAMES, FINAL_PATHS)}
PENDING_PATH_BY_NAME = {name: path for name, path in zip(FINAL_NAMES, PENDING_PATHS)}
BOUND_PRIVATE_PATHS = {
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-a-v4/sealed-outcome-snapshot.json": FINAL_PATHS[0],
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-a-v4/candidate-status-panel.json": FINAL_PATHS[1],
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-a-v4/fitted-components.json": FINAL_PATHS[2],
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-a-v4/bootstrap-cell-results.json": FINAL_PATHS[3],
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-a-v4/selected-forecast-panel.json": FINAL_PATHS[4],
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-a-v4/private-manifest.json": FINAL_PATHS[5],
}
ALL_OUTPUT_PATHS = (*FINAL_PATHS, *PENDING_PATHS, STATE_PATH, STATE_NEXT, PUBLIC_RECEIPT, PUBLIC_PENDING)

PUBLIC_GOVERNANCE = (
    ("docs/fund/PMO1-phase-A-preregistration-v4-standalone-2026-08-11.json", PREREGISTRATION_V4_SHA256),
    ("docs/fund/PMO1-phase-A-preregistration-v6-json-patch-closure-2026-08-11.json", "dcd8ec7805ae668e0bd68ff0c0f44534699369c6c6309c70a5aaca79205f11eb"),
    ("docs/fund/PMO1-phase-A-preregistration-v6-terminal-independent-review-2026-08-11.json", "5c170af3eced16812e3d51751754a298519d9b8c60d5a1b5532f837205f759ff"),
    ("docs/fund/PMO1-phase-A-preregistration-v6-owner-acceptance-2026-08-11.json", "fa58f1eaaa0881931b50dedbb9352951ff9efc92c193346bf518d6ca5878edb5"),
    ("services/api/app/fund_policy/pmo1_phase_a_kernel_v2.py", KERNEL_SHA256),
    ("docs/fund/PMO1-phase-A-v7-unscoreable-climatology-preregistration-patch-2026-08-12.json", V7_PATCH_SHA256),
    ("docs/fund/PMO1-static-strategic-anchor-v1-owner-decision-request-2026-08-11.json", "2dd511f89973ff4b0196174283d6f66f4b1d7455c140b9cdd52fad3421270603"),
    ("docs/fund/PMO1-static-strategic-anchor-v1-terminal-independent-review-2026-08-11.json", "5b88d31ebc26e4f63ae66063613277b65f7436ffd3354c01032affb2f78ba100"),
    ("docs/fund/PMO1-static-strategic-anchor-v1-owner-acceptance-2026-08-11.json", ANCHOR_ACCEPTANCE_SHA256),
    ("docs/fund/master-plan-rebaseline-v7-probabilistic-macro-final-2026-08-11.json", "0ce7a0a178c01e59b280179b0fcd06fc069bc2154593e0cc84e7910f3b832863"),
    ("docs/fund/master-plan-rebaseline-v8-probabilistic-macro-authority-closure-2026-08-11.json", "85a1cf02340f677a9dedbda3106351d20b4630aa1ab4189c793ecd353892a77a"),
    ("docs/fund/PMO1-stage0-v2-public-receipt-2026-08-11.json", "56978dbdc622465e616b2ad2f109e95c8c4f861f751f94c01b0d96d1bed1d5ab"),
    ("docs/fund/PMO1-stage0-v2-terminal-independent-review-2026-08-11.json", "8c0a4d597c50ec9a05bffb932692bec7b36a77025bb776d6d426ae5eb9b623e2"),
    ("docs/fund/PMO1-stage0-module-research-admission-owner-acceptance-v2-2026-08-11.json", "be13322d473bf2316a5c1a470dfc7b2cdab7c3b28e10ad8411d3650c825dce60"),
    ("docs/fund/PMO1-ALFRED-successor-replay-v2-public-receipt-2026-08-11.json", "34cafc3132e9c6c496ada2744baab13d70635422670a80903f8fa3058dc50866"),
    ("docs/fund/PMO1-ALFRED-successor-replay-v2-terminal-independent-review-2026-08-11.json", "898c48fb5369a570c229cdb927f810279386a9afed3546ca7aa32ea87c1f3fb5"),
    ("docs/fund/fund-authenticated-python-runtime-identity-v9-result-2026-08-10.json", "d2a38a5fd6089ba070e844edfd1a663684c302bec2233477f6e08e759d9f1d21"),
    ("docs/fund/fund-authenticated-python-runtime-identity-v9-result-independent-review-2026-08-10.json", "647b06595fe9221d7a33f155adb6f3f8df0a4d30a46065352bd231fc3eca48be"),
    ("docs/fund/PMO1-phase-A-v2-feature-lexical-diagnostic-v2-public-receipt-2026-08-12.json", "d4290721e42d1b1fbad73e64dc61d106b53393dea5ed6b75bc9c7773ca17e983"),
    ("docs/fund/PMO1-phase-A-v2-feature-lexical-diagnostic-v2-terminal-independent-review-2026-08-12.json", "4ccec05e8a3d24e35ac6846f61872e26b606ae85279d08592e465057f0e8a225"),
)

ZERO_AUTHORITY = {
    "allocation": False, "deployment": False, "forecast_outcome_access": False,
    "historical_execution": False, "orders": False, "phase_B": False,
    "phase_C": False, "private_feature_access": False,
    "runtime_operation": False, "trades": False,
}
IMPLEMENTATION_REVIEW_AUTHORITY = {
    "allocation": False, "deployment": False, "feature_or_outcome_access": False,
    "historical_phase_A_execution": False, "network_or_private_data_access": False,
    "orders": False, "phase_B_or_C": False, "selection_or_calibration": False,
    "trades": False,
}
IMPLEMENTATION_AUTHORITY = {
    **IMPLEMENTATION_REVIEW_AUTHORITY, "implementation": True,
    "independent_exact_hash_implementation_review": True,
    "synthetic_adversarial_testing": True,
}
SUCCESSOR_AUTHORITY = {
    "allocation": False, "automatic_portfolio_use": False, "calibration": False,
    "deployment": False, "feature_or_outcome_access": False,
    "historical_execution": False, "implementation": True,
    "independent_exact_hash_implementation_review": True, "network": False,
    "orders": False, "phase_B": False, "phase_C": False,
    "provision_empty_v3_root_after_clean_review": True, "selection": False,
    "synthetic_adversarial_testing": True, "trades": False,
    "v1_or_v2_retry": False, "v3_attempt_authority": False,
}
STATE_AUTHORITY = {
    "active_weight": 0, "allocation": False, "deployment": False,
    "orders": False, "phase_B": False, "phase_C": False, "trades": False,
}
PROTECTED_COUNTERS = {
    "protected_candidate_rows_constructed": 0,
    "protected_claim_origins_constructed": 0,
    "protected_claim_outcomes_constructed": 0,
    "protected_feature_objects_decoded": 0,
    "protected_feature_values_decoded": 0,
    "protected_labels_constructed": 0,
    "protected_masks_decoded": 0,
}
SEALED_MASKS = {
    "M_credit_HYOAS": "011eaaccd86071c78d9f86d6ea5e52715311b5a1ec739de2b6a6cc7ab8f2caa7",
    "M_growth_INDPRO": "09e16c10995992a846d2e3cf17c9863c654e410760e80ff6d22902c731401acc",
    "M_inflation_CPI": "289781de5ee8e26dc7863bb2373c38fbe18e5083680f600e80ba00e24da665b0",
    "M_real_yield": "20f2069ef9cc7218c3f9509e1d363d6822b3d819decc8e9268c2597c07418907",
}
_SHA = re.compile(r"[0-9a-f]{64}")
_UTC_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}\+00:00")
_FEATURE_OBJECT = re.compile(
    rb'\{"component_identity_hash":(?:null|"[0-9a-f]{64}"),'
    rb'"module_id":"(?:M_growth_INDPRO|M_inflation_CPI|M_credit_HYOAS|M_real_yield)",'
    rb'"origin":"([0-9]{4}-[0-9]{2}-[0-9]{2})",'
    rb'"reference_period":(?:null|"[0-9]{4}-(?:0[1-9]|1[0-2])"),'
    rb'"status":"(?:ABSTAIN|AVAILABLE)",'
    rb'"value":(?:null|"(?:0|-?[1-9][0-9]*(?:\.[0-9]*[1-9])?|-?0\.[0-9]*[1-9])")\}'
)
_OUTCOME_LINE = re.compile(
    rb'\{"observation_date":"([0-9]{4}-[0-9]{2}-[0-9]{2})","realtime_end":"([0-9]{4}-[0-9]{2}-[0-9]{2})","realtime_start":"([0-9]{4}-[0-9]{2}-[0-9]{2})","value":"((?:[\x20-\x21\x23-\x5b\x5d-\x7e]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4})){1,128})"\}'
)
CELL_IDENTITIES = {
    f"{claim}__{candidate}": (claim, candidate)
    for claim in kernel.CLAIMS
    for candidate in kernel.CANDIDATES
}


def canonical_bytes(value: object) -> bytes:
    serialized = str(json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")))
    return serialized.encode("ascii") + b"\n"


def sha256(raw: bytes) -> str:
    digest = hashlib.sha256(raw)
    return digest.hexdigest()


def private_number(value: float) -> str:
    if not isinstance(value, float):
        raise PMO1PhaseARunnerError("private numeric differs")
    rendered = str(format(value, ".17g"))
    if not math.isfinite(value) or value == 0.0 and rendered.startswith("-"):
        raise PMO1PhaseARunnerError("private numeric differs")
    return rendered


def _date_text(value: object) -> str:
    if not isinstance(value, datetime.date):
        raise PMO1PhaseARunnerError("date type differs")
    return f"{value.year:04d}-{value.month:02d}-{value.day:02d}"


def _pairs_no_duplicates(pairs: Sequence[tuple[str, object]]) -> dict[str, object]:
    value = {}
    for key, item in pairs:
        if key in value:
            raise PMO1PhaseARunnerError("duplicate JSON key")
        value[key] = item
    return value


def parse_canonical(raw: bytes) -> object:
    if not isinstance(raw, bytes):
        raise PMO1PhaseARunnerError("JSON bytes differ")
    source_bytes = bytes(raw)
    try:
        source_bytes.decode("ascii")
    except UnicodeDecodeError as exc:
        raise PMO1PhaseARunnerError("JSON must be ASCII") from exc
    try:
        value = json.loads(raw, object_pairs_hook=_pairs_no_duplicates)
    except (UnicodeDecodeError, json.JSONDecodeError, PMO1PhaseARunnerError) as exc:
        raise PMO1PhaseARunnerError("JSON serialization differs") from exc
    if raw != canonical_bytes(value):
        raise PMO1PhaseARunnerError("JSON is not canonical")
    return value


def parse_ascii_json(raw: bytes) -> object:
    if not isinstance(raw, bytes):
        raise PMO1PhaseARunnerError("JSON bytes differ")
    source_bytes = bytes(raw)
    try:
        source_bytes.decode("ascii")
        return json.loads(raw, object_pairs_hook=_pairs_no_duplicates)
    except (UnicodeDecodeError, json.JSONDecodeError, PMO1PhaseARunnerError) as exc:
        raise PMO1PhaseARunnerError("JSON serialization differs") from exc


def _exists(path: pathlib.Path) -> bool:
    try:
        os.lstat(path)
        return True
    except FileNotFoundError:
        return False


def relative_path(path: pathlib.Path) -> str:
    root = str(ROOT) + "/"
    supplied = str(path)
    if supplied[:len(root)] != root:
        raise PMO1PhaseARunnerError("path is outside fixed root")
    return supplied[len(root):]


def _identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (info.st_dev, info.st_ino, stat.S_IMODE(info.st_mode), info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _open_parent_anchored(path: pathlib.Path) -> tuple[int, str]:
    supplied = str(path)
    if not supplied.startswith("/"):
        raise PMO1PhaseARunnerError("anchored path is not absolute")
    parts = tuple(component for component in pathlib.Path(supplied).parts if component != "/")
    if not parts:
        raise PMO1PhaseARunnerError("anchored path has no final component")
    descriptor = os.open("/", os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        root_info, root_path = os.fstat(descriptor), os.lstat("/")
        if not stat.S_ISDIR(root_info.st_mode) or _identity(root_info) != _identity(root_path):
            raise PMO1PhaseARunnerError("anchored root identity differs")
        for component in parts[:-1]:
            child = os.open(component, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=descriptor)
            try:
                child_info = os.fstat(child)
                path_info = os.stat(component, dir_fd=descriptor, follow_symlinks=False)
                if not stat.S_ISDIR(child_info.st_mode) or _identity(child_info) != _identity(path_info):
                    raise PMO1PhaseARunnerError("anchored directory identity differs")
            except BaseException:
                os.close(child)
                raise
            os.close(descriptor)
            descriptor = child
        return descriptor, parts[-1]
    except BaseException:
        os.close(descriptor)
        raise


def _open_anchored(path: pathlib.Path, flags: int, mode: int | None = None) -> int:
    parent, name = _open_parent_anchored(path)
    try:
        return os.open(name, flags, mode, dir_fd=parent) if mode is not None else os.open(name, flags, dir_fd=parent)
    finally:
        os.close(parent)


def _replace_anchored(source: pathlib.Path, destination: pathlib.Path) -> None:
    source_parent, source_name = _open_parent_anchored(source)
    try:
        destination_parent, destination_name = _open_parent_anchored(destination)
        try:
            os.replace(source_name, destination_name, src_dir_fd=source_parent, dst_dir_fd=destination_parent)
            os.fsync(destination_parent)
        finally:
            os.close(destination_parent)
    finally:
        os.close(source_parent)


def read_bound(path: pathlib.Path, *, mode: int, maximum: int, expected_sha256: str | None = None, expected_size: int | None = None) -> bytes:
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
    try:
        descriptor = _open_anchored(path, flags)
    except OSError as exc:
        raise PMO1PhaseARunnerError("bound file open differs") from exc
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode) != mode or before.st_size > maximum or expected_size is not None and before.st_size != expected_size:
            raise PMO1PhaseARunnerError("bound file identity differs")
        chunks = bytearray()
        while True:
            chunk = os.read(descriptor, min(1048576, maximum + 1 - len(chunks)))
            if not chunk:
                break
            chunks.extend(chunk)
            if len(chunks) > maximum:
                raise PMO1PhaseARunnerError("bound file exceeds limit")
        after = os.fstat(descriptor)
        path_after = os.lstat(path)
        raw = bytes(chunks)
        if _identity(before) != _identity(after) or _identity(after) != _identity(path_after) or expected_size is not None and len(raw) != expected_size or expected_sha256 is not None and sha256(raw) != expected_sha256:
            raise PMO1PhaseARunnerError("bound file authentication differs")
        return raw
    finally:
        os.close(descriptor)


def hash_file(path: pathlib.Path, *, mode: int) -> str:
    return sha256(read_bound(path, mode=mode, maximum=2147483648))


def implementation_files() -> dict[str, str]:
    return {relative_path(path): hash_file(path, mode=0o644) for path in REVIEWED_IMPLEMENTATION_PATHS}


def validate_public_governance() -> None:
    if len(PUBLIC_GOVERNANCE) != 20:
        raise PMO1PhaseARunnerError("governance cardinality differs")
    for relative, expected in PUBLIC_GOVERNANCE:
        mode = 0o600 if relative in {
            "docs/fund/PMO1-stage0-v2-public-receipt-2026-08-11.json",
            "docs/fund/PMO1-ALFRED-successor-replay-v2-public-receipt-2026-08-11.json",
            "docs/fund/PMO1-phase-A-v2-feature-lexical-diagnostic-v2-public-receipt-2026-08-12.json",
        } else 0o644
        raw = read_bound(ROOT / relative, mode=mode, maximum=33554432, expected_sha256=expected)
        if relative[-5:] == ".json":
            parse_ascii_json(raw)
    for path, version in zip(DESIGN_PATHS, DESIGN_HASHES):
        expected = DESIGN_HASHES[version]
        parse_ascii_json(read_bound(path, mode=0o644, maximum=33554432, expected_sha256=expected))
    parse_canonical(read_bound(V9_DESIGN_REVIEW, mode=0o644, maximum=33554432, expected_sha256=V9_DESIGN_REVIEW_SHA256))
    legacy_acceptance = parse_canonical(read_bound(V9_DESIGN_ACCEPTANCE, mode=0o644, maximum=33554432, expected_sha256=V9_DESIGN_ACCEPTANCE_SHA256))
    if not isinstance(legacy_acceptance, Mapping) or "accepted_design_hashes" not in legacy_acceptance or "accepted_review_sha256" not in legacy_acceptance or "owner_profile_id" not in legacy_acceptance or legacy_acceptance["accepted_design_hashes"] != {key: DESIGN_HASHES[key] for key in tuple(DESIGN_HASHES)[:9]} or legacy_acceptance["accepted_review_sha256"] != V9_DESIGN_REVIEW_SHA256 or legacy_acceptance["owner_profile_id"] != OWNER_PROFILE_ID:
        raise PMO1PhaseARunnerError("legacy design acceptance differs")
    parse_ascii_json(read_bound(V10_REVIEW, mode=0o644, maximum=33554432, expected_sha256=V10_REVIEW_SHA256))
    parse_ascii_json(read_bound(V11_REVIEW, mode=0o644, maximum=33554432, expected_sha256=V11_REVIEW_SHA256))
    review = parse_canonical(read_bound(V12_DESIGN_REVIEW, mode=0o644, maximum=33554432, expected_sha256=V12_DESIGN_REVIEW_SHA256))
    expected_hashes = {key: DESIGN_HASHES[key] for key in ("v10", "v11", "v12")}
    expected_review = {
        "artifact": "PMO1_phase_A_authenticated_runner_v10_v12_composite_owner_decision_request_independent_review",
        "findings": [], "reviewed_request_hashes": expected_hashes,
        "reviewer": {"identity": "independent_codex_reviewer", "no_files_modified": True, "runner_executed": False},
        "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass_for_owner_acceptance_of_implementation_only",
    }
    if review != expected_review:
        raise PMO1PhaseARunnerError("composite design review differs")
    acceptance = parse_canonical(read_bound(V12_DESIGN_ACCEPTANCE, mode=0o644, maximum=33554432, expected_sha256=V12_DESIGN_ACCEPTANCE_SHA256))
    expected_acceptance = {
        "accepted_authority": IMPLEMENTATION_AUTHORITY, "accepted_request_hashes": expected_hashes,
        "accepted_review_sha256": V12_DESIGN_REVIEW_SHA256,
        "artifact": "PMO1_phase_A_authenticated_runner_v12_exact_gate_closure_owner_acceptance",
        "owner_profile_id": OWNER_PROFILE_ID, "schema_version": "1.0",
        "status": "accepted_for_implementation_testing_and_independent_review_only",
    }
    if acceptance != expected_acceptance:
        raise PMO1PhaseARunnerError("v12 design acceptance differs")
    parse_canonical(read_bound(SUCCESSOR_REQUEST, mode=0o644, maximum=33554432, expected_sha256=SUCCESSOR_REQUEST_SHA256))
    successor_review = parse_ascii_json(read_bound(DESIGN_REVIEW, mode=0o644, maximum=33554432, expected_sha256=DESIGN_REVIEW_SHA256))
    expected_successor_review = {
        "artifact": "PMO1_phase_A_v3_reference_period_successor_owner_decision_request_independent_review",
        "authority": "review_only_no_implementation_private_data_runtime_or_investment_actions",
        "findings": [], "reviewed_request": {"path": relative_path(SUCCESSOR_REQUEST), "sha256": SUCCESSOR_REQUEST_SHA256},
        "reviewer": {"identity": "independent_codex_reviewer", "implementation_executed": False, "no_files_modified": True, "private_data_accessed": False, "runtime_executed": False},
        "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verified": {"diagnostic_closure_exact": True, "existing_v1_v2_evidence_immutable": True, "feature_or_outcome_access_authorized": False, "fresh_v3_namespace_required": True, "historical_execution_authorized": False, "least_authority_scope": True, "outcome_snapshot_reuse_deferred": True, "protected_row_policy_preserved": True, "root_creation_conditional_on_clean_review": True, "separate_execution_gate_required": True, "source_and_runner_semantics_bound": True},
        "verdict": "pass_for_owner_acceptance_of_v3_implementation_testing_review_and_conditional_empty_root_only",
    }
    if successor_review != expected_successor_review:
        raise PMO1PhaseARunnerError("successor design review differs")
    successor_acceptance = parse_ascii_json(read_bound(DESIGN_ACCEPTANCE, mode=0o644, maximum=33554432, expected_sha256=DESIGN_ACCEPTANCE_SHA256))
    expected_successor_acceptance = {
        "accepted_request": {"path": relative_path(SUCCESSOR_REQUEST), "sha256": SUCCESSOR_REQUEST_SHA256},
        "accepted_review": {"path": relative_path(DESIGN_REVIEW), "sha256": DESIGN_REVIEW_SHA256},
        "artifact": "PMO1_phase_A_v3_reference_period_successor_owner_acceptance",
        "authority": SUCCESSOR_AUTHORITY, "owner_profile_id": OWNER_PROFILE_ID,
        "schema_version": "1.0", "status": "accepted",
    }
    if successor_acceptance != expected_successor_acceptance:
        raise PMO1PhaseARunnerError("successor design acceptance differs")
    parse_canonical(read_bound(V7_PATCH, mode=0o644, maximum=33554432, expected_sha256=V7_PATCH_SHA256))
    parse_canonical(read_bound(V7_REVIEW, mode=0o644, maximum=33554432, expected_sha256=V7_REVIEW_SHA256))
    v7_acceptance = parse_canonical(read_bound(V7_ACCEPTANCE, mode=0o644, maximum=33554432, expected_sha256=V7_ACCEPTANCE_SHA256))
    if not isinstance(v7_acceptance, Mapping) or set(v7_acceptance) != {"accepted_patch", "accepted_review", "artifact", "authority", "owner_profile_id", "schema_version", "status"}:
        raise PMO1PhaseARunnerError("v7 acceptance schema differs")
    accepted_patch, accepted_review = v7_acceptance["accepted_patch"], v7_acceptance["accepted_review"]
    if not isinstance(accepted_patch, Mapping) or set(accepted_patch) != {"path", "sha256"} or not isinstance(accepted_review, Mapping) or set(accepted_review) != {"path", "sha256"} or accepted_patch["sha256"] != V7_PATCH_SHA256 or accepted_review["sha256"] != V7_REVIEW_SHA256:
        raise PMO1PhaseARunnerError("v7 acceptance differs")
    parse_canonical(read_bound(TERMINAL_V1_REVIEW, mode=0o644, maximum=33554432, expected_sha256=TERMINAL_V1_REVIEW_SHA256))


def require_implementation_review(files: Mapping[str, str]) -> str:
    raw = read_bound(IMPLEMENTATION_REVIEW, mode=0o644, maximum=33554432)
    review = parse_canonical(raw)
    governing = {"predecessor_reference_period_acceptance": DESIGN_ACCEPTANCE_SHA256, "v7_acceptance": V7_ACCEPTANCE_SHA256, "v7_patch": V7_PATCH_SHA256, "v7_review": V7_REVIEW_SHA256, "v3_terminal_failure_review": "979a89eac1db162d553c8cf05c23b25e7494afd1549f45402dbca2390a2091a3"}
    evidence = review["test_evidence"] if isinstance(review, Mapping) and "test_evidence" in review else None
    expected = {
        "artifact": "PMO1_phase_A_v4_unscoreable_climatology_successor_implementation_independent_review",
        "authority": IMPLEMENTATION_REVIEW_AUTHORITY, "findings": [], "governing_hashes": governing,
        "reviewed_files": {key: files[key] for key in sorted(files)},
        "reviewer": {"identity": "independent_codex_reviewer", "independent_from_implementation": True, "no_files_modified": True, "private_data_accessed": False, "runner_executed": False},
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "test_evidence": evidence,
        "verdict": "pass_for_later_separate_empty_v4_root_and_execution_gate_only",
    }
    if not isinstance(evidence, Mapping) or set(evidence) != {"commands_sha256", "passed", "synthetic_only"} or _SHA.fullmatch(str(evidence["commands_sha256"])) is None or not isinstance(evidence["passed"], int) or isinstance(evidence["passed"], bool) or evidence["passed"] <= 0 or evidence["synthetic_only"] is not True or review != expected:
        raise PMO1PhaseARunnerError("implementation review gate differs")
    return sha256(raw)


def _require_exact_gate(path: pathlib.Path, expected: Mapping[str, object]) -> tuple[Mapping[str, object], str]:
    raw = read_bound(path, mode=0o644, maximum=33554432)
    value = parse_canonical(raw)
    if not isinstance(value, Mapping) or value != expected:
        raise PMO1PhaseARunnerError("authorization gate differs")
    return value, sha256(raw)


def validate_runtime_identity() -> tuple[Mapping[str, object], str]:
    if _exists(RUNTIME_FAILURE):
        raise PMO1PhaseARunnerError("runtime identity failure exists")
    raw = read_bound(RUNTIME_IDENTITY, mode=0o644, maximum=33554432, expected_sha256="87a5c5fcbbb9993f8b98dd1d2b40f1327f4a7cbe80e69b2d17900a1389ae7748")
    value = parse_canonical(raw)
    if not isinstance(value, Mapping) or set(value) != {"artifact", "authority", "executable", "schema_version", "status"} or value["artifact"] != "PMO1_phase_A_runtime_identity_v3_public_receipt" or value["authority"] != ZERO_AUTHORITY or value["schema_version"] != "1.0" or value["status"] != "authenticated_runtime_identity_complete":
        raise PMO1PhaseARunnerError("runtime identity differs")
    executable = value["executable"]
    constants = {"architecture": "arm64", "implementation": "CPython", "mode": "0755", "path": "services/api/.fund-runtime/cpython-3.13.12/bin/python3.13", "platform": "macOS", "version": "3.13.12"}
    if not isinstance(executable, Mapping) or executable != {**constants, "bytes": 50264, "sha256": "acb9914e9834d6b97c2883689da32bc33fa0820c48d704193001671f2abb52b6"}:
        raise PMO1PhaseARunnerError("runtime executable receipt differs")
    runtime_sha = sha256(raw)
    review_raw = read_bound(RUNTIME_REVIEW, mode=0o644, maximum=33554432, expected_sha256="b22999ab062e1169d438e7db16efe59aa3577c150fac4e1b65f955da1d2785a0")
    review = parse_canonical(review_raw)
    review_keys = {"artifact", "authority", "child", "executable_identity", "findings", "reviewed_outputs", "reviewer", "runtime_authentication", "schema_version", "severity_counts", "verdict"}
    if not isinstance(review, Mapping) or set(review) != review_keys:
        raise PMO1PhaseARunnerError("runtime review differs")
    review_authority = review["authority"]
    runtime_authentication = review["runtime_authentication"]
    reviewed_outputs = review["reviewed_outputs"]
    if review["artifact"] != "PMO1_phase_A_runtime_identity_v3_terminal_independent_review" or review["findings"] != [] or review["schema_version"] != "1.0" or review["severity_counts"] != {"P0": 0, "P1": 0, "P2": 0, "P3": 0} or review["verdict"] != "accept_runtime_identity_v3_complete_for_hash_bound_successor_gate_only" or not isinstance(review_authority, Mapping) or any(review_authority[key] is not False for key in review_authority) or not review_authority or not isinstance(reviewed_outputs, Mapping) or "public_receipt_sha256" not in reviewed_outputs or reviewed_outputs["public_receipt_sha256"] != runtime_sha or not isinstance(runtime_authentication, Mapping) or any(key not in runtime_authentication for key in ("manifest_sha256", "entries", "missing_entries", "extra_entries", "changed_entries", "bytecode_drift")) or runtime_authentication["manifest_sha256"] != RUNTIME_MANIFEST_SHA256 or runtime_authentication["entries"] != 2051 or runtime_authentication["missing_entries"] != 0 or runtime_authentication["extra_entries"] != 0 or runtime_authentication["changed_entries"] != 0 or runtime_authentication["bytecode_drift"] is not False:
        raise PMO1PhaseARunnerError("runtime review differs")
    return value, runtime_sha


def attest_current_process(runtime: Mapping[str, object]) -> None:
    executable = runtime["executable"]
    if sys.executable != str(RUNTIME_EXECUTABLE) or sys.argv != [str(RUNNER_SCRIPT)] or sys.implementation.name != "cpython" or tuple(sys.version_info) != (3, 13, 12, "final", 0) or sys.flags.isolated != 1 or sys.flags.no_site != 1 or sys.flags.dont_write_bytecode != 1:
        raise PMO1PhaseARunnerError("runtime process attestation differs")
    raw = read_bound(RUNTIME_EXECUTABLE, mode=0o755, maximum=int(executable["bytes"]), expected_size=int(executable["bytes"]), expected_sha256=str(executable["sha256"]))
    if len(raw) != executable["bytes"]:
        raise PMO1PhaseARunnerError("runtime process bytes differ")


def _runtime_manifest_entries() -> dict[str, Mapping[str, object]]:
    raw = read_bound(RUNTIME_MANIFEST, mode=0o600, maximum=1048576, expected_sha256=RUNTIME_MANIFEST_SHA256, expected_size=RUNTIME_MANIFEST_BYTES)
    manifest = parse_canonical(raw)
    top = {"archive_sha256", "artifact", "destination_root", "entries", "run_id", "schema_version"}
    if not isinstance(manifest, Mapping) or set(manifest) != top or manifest["artifact"] != "PMO1_phase_A_runtime_construction_v7_tree_manifest" or manifest["destination_root"] != "services/api/.fund-runtime/cpython-3.13.12" or manifest["run_id"] != "pilot-project_owner-pmo1-runtime-construction-v7-001" or manifest["schema_version"] != "1.0" or manifest["archive_sha256"] != "740b063ae2ddb79da346ca9e3fca0181c32732456bcddb0437bdc0f661362f37" or not isinstance(manifest["entries"], list) or len(manifest["entries"]) != RUNTIME_ENTRY_COUNT:
        raise PMO1PhaseARunnerError("runtime manifest differs")
    expected = {}
    previous = ""
    for entry in manifest["entries"]:
        if not isinstance(entry, Mapping) or "path" not in entry or "type" not in entry or not isinstance(entry["path"], str):
            raise PMO1PhaseARunnerError("runtime manifest entry differs")
        path = entry["path"]
        kind = entry["type"]
        if not path or path <= previous or path[:1] == "/" or path[-1:] == "/" or "//" in path or path in {".", ".."} or path[:2] == "./" or path[:3] == "../" or "/./" in path or "/../" in path or path[-2:] == "/." or path[-3:] == "/..":
            raise PMO1PhaseARunnerError("runtime manifest path differs")
        if kind == "directory":
            valid = set(entry) == {"mode", "path", "type"} and entry["mode"] == "0755"
        elif kind == "regular_file":
            valid = set(entry) == {"bytes", "mode", "path", "sha256", "type"} and isinstance(entry["bytes"], int) and not isinstance(entry["bytes"], bool) and 0 <= entry["bytes"] <= 33554432 and entry["mode"] in {"0644", "0755"} and _SHA.fullmatch(str(entry["sha256"])) is not None
        elif kind == "symbolic_link":
            valid = set(entry) == {"path", "target", "type"} and isinstance(entry["target"], str) and 0 < len(entry["target"]) <= 4096
        else:
            valid = False
        if not valid:
            raise PMO1PhaseARunnerError("runtime manifest entry schema differs")
        expected[path] = entry
        previous = path
    if len(expected) != RUNTIME_ENTRY_COUNT:
        raise PMO1PhaseARunnerError("runtime manifest cardinality differs")
    return expected


def _authenticate_runtime_regular(parent_descriptor: int, name: str, expected: Mapping[str, object], before: os.stat_result) -> None:
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=parent_descriptor)
    except OSError as exc:
        raise PMO1PhaseARunnerError("runtime file open differs") from exc
    try:
        opened = os.fstat(descriptor)
        expected_mode = int(str(expected["mode"]), 8)
        expected_bytes = int(expected["bytes"])
        if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or stat.S_IMODE(opened.st_mode) != expected_mode or opened.st_size != expected_bytes or _identity(opened) != _identity(before):
            raise PMO1PhaseARunnerError("runtime file identity differs")
        digest = hashlib.sha256()
        total = 0
        while total < expected_bytes:
            chunk = os.read(descriptor, min(1048576, expected_bytes - total))
            if not chunk:
                raise PMO1PhaseARunnerError("runtime file truncated")
            digest.update(chunk)
            total += len(chunk)
        if os.read(descriptor, 1) or digest.hexdigest() != expected["sha256"]:
            raise PMO1PhaseARunnerError("runtime file content differs")
        after = os.fstat(descriptor)
        path_after = os.stat(name, dir_fd=parent_descriptor, follow_symlinks=False)
        if after.st_nlink != 1 or path_after.st_nlink != 1 or _identity(opened) != _identity(after) or _identity(after) != _identity(path_after):
            raise PMO1PhaseARunnerError("runtime file changed")
    finally:
        os.close(descriptor)


def _authenticate_runtime_directory(parent_descriptor: int, prefix: str, expected: Mapping[str, Mapping[str, object]], observed: dict[str, bool]) -> None:
    try:
        names = sorted(os.listdir(parent_descriptor))
    except OSError as exc:
        raise PMO1PhaseARunnerError("runtime directory enumeration differs") from exc
    for name in names:
        if not isinstance(name, str) or not name or name in {".", ".."} or "/" in name or "\x00" in name:
            raise PMO1PhaseARunnerError("runtime directory name differs")
        path = name if not prefix else prefix + "/" + name
        if path not in expected or path in observed or len(observed) >= RUNTIME_ENTRY_COUNT:
            raise PMO1PhaseARunnerError("runtime tree set differs")
        entry = expected[path]
        try:
            before = os.stat(name, dir_fd=parent_descriptor, follow_symlinks=False)
        except OSError as exc:
            raise PMO1PhaseARunnerError("runtime entry lookup differs") from exc
        observed[path] = True
        if entry["type"] == "regular_file":
            _authenticate_runtime_regular(parent_descriptor, name, entry, before)
        elif entry["type"] == "symbolic_link":
            if not stat.S_ISLNK(before.st_mode) or before.st_nlink != 1:
                raise PMO1PhaseARunnerError("runtime symlink type differs")
            try:
                target = os.readlink(name, dir_fd=parent_descriptor)
                after = os.stat(name, dir_fd=parent_descriptor, follow_symlinks=False)
                target_after = os.readlink(name, dir_fd=parent_descriptor)
            except OSError as exc:
                raise PMO1PhaseARunnerError("runtime symlink lookup differs") from exc
            if after.st_nlink != 1 or target != entry["target"] or target_after != target or _identity(before) != _identity(after):
                raise PMO1PhaseARunnerError("runtime symlink differs")
        elif entry["type"] == "directory":
            if not stat.S_ISDIR(before.st_mode) or stat.S_IMODE(before.st_mode) != int(str(entry["mode"]), 8):
                raise PMO1PhaseARunnerError("runtime directory identity differs")
            try:
                child = os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=parent_descriptor)
            except OSError as exc:
                raise PMO1PhaseARunnerError("runtime directory open differs") from exc
            try:
                opened = os.fstat(child)
                if _identity(opened) != _identity(before):
                    raise PMO1PhaseARunnerError("runtime directory descriptor differs")
                _authenticate_runtime_directory(child, path, expected, observed)
                after = os.fstat(child)
                path_after = os.stat(name, dir_fd=parent_descriptor, follow_symlinks=False)
                if _identity(opened) != _identity(after) or _identity(after) != _identity(path_after):
                    raise PMO1PhaseARunnerError("runtime directory changed")
            finally:
                os.close(child)
        else:
            raise PMO1PhaseARunnerError("runtime entry type differs")


def authenticate_runtime_tree() -> None:
    expected = _runtime_manifest_entries()
    runtime_root = RUNTIME_EXECUTABLE.parent.parent
    try:
        root_descriptor = os.open(runtime_root, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
    except OSError as exc:
        raise PMO1PhaseARunnerError("runtime root open differs") from exc
    try:
        root_before = os.fstat(root_descriptor)
        root_path = os.lstat(runtime_root)
        if not stat.S_ISDIR(root_before.st_mode) or stat.S_IMODE(root_before.st_mode) != 0o755 or _identity(root_before) != _identity(root_path):
            raise PMO1PhaseARunnerError("runtime root identity differs")
        observed = {}
        _authenticate_runtime_directory(root_descriptor, "", expected, observed)
        root_after = os.fstat(root_descriptor)
        path_after = os.lstat(runtime_root)
        if set(observed) != set(expected) or _identity(root_before) != _identity(root_after) or _identity(root_after) != _identity(path_after):
            raise PMO1PhaseARunnerError("runtime tree authentication differs")
    finally:
        os.close(root_descriptor)


def validate_execution_gates(implementation_review_sha: str, runtime_sha: str) -> tuple[str, str, str, datetime.datetime]:
    module = parse_canonical(read_bound(MODULE_AUTHORIZATION, mode=0o644, maximum=33554432))
    if not isinstance(module, Mapping) or set(module) != {"artifact", "authority", "modules", "owner_profile_id", "schema_version", "status"} or module["artifact"] != "PMO1_phase_A_v4_module_execution_use_owner_authorization" or module["authority"] != "exact_three_module_execution_use_true_credit_false_phase_B_phase_C_and_investment_actions_false" or module["modules"] != ["M_growth_INDPRO", "M_inflation_CPI", "M_real_yield"] or module["owner_profile_id"] != OWNER_PROFILE_ID or module["schema_version"] != "1.0" or module["status"] != "accepted_for_one_historical_phase_A_v4_research_attempt_only":
        raise PMO1PhaseARunnerError("module authorization differs")
    module_sha = sha256(canonical_bytes(module))
    fresh = parse_canonical(read_bound(FRESH_ATTESTATION, mode=0o644, maximum=33554432))
    expected_paths = sorted(relative_path(path) for path in ALL_OUTPUT_PATHS)
    if not isinstance(fresh, Mapping) or set(fresh) != {"all_absent", "artifact", "attempt_id", "checked_at_utc", "checked_paths", "schema_version", "status"} or fresh["artifact"] != "PMO1_phase_A_v4_fresh_namespace_attestation" or fresh["all_absent"] is not True or fresh["checked_paths"] != expected_paths or fresh["schema_version"] != "1.0" or fresh["status"] != "fresh_namespace_verified":
        raise PMO1PhaseARunnerError("fresh namespace attestation differs")
    fresh_sha = sha256(canonical_bytes(fresh))
    fresh_review = parse_canonical(read_bound(FRESH_REVIEW, mode=0o644, maximum=33554432))
    expected_fresh_review = {"artifact": "PMO1_phase_A_v4_fresh_namespace_attestation_independent_review", "authority": "attestation_review_only_all_actions_false", "findings": [], "reviewed_attestation_sha256": fresh_sha, "reviewer": "independent_codex_reviewer_popper", "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "verdict": "pass_for_exact_v4_attempt_namespace_only"}
    if fresh_review != expected_fresh_review:
        raise PMO1PhaseARunnerError("fresh namespace review differs")
    fresh_review_sha = sha256(canonical_bytes(fresh_review))
    attempt = kernel.attempt_id([V7_PATCH_SHA256, implementation_review_sha, FEATURE_PANEL_SHA256, SOURCE_SNAPSHOT_SHA256, ANCHOR_ACCEPTANCE_SHA256])
    if fresh["attempt_id"] != attempt:
        raise PMO1PhaseARunnerError("fresh attempt identity differs")
    authorization = parse_canonical(read_bound(ATTEMPT_AUTHORIZATION, mode=0o644, maximum=33554432))
    bound = {"fresh_namespace_attestation": fresh_sha, "fresh_namespace_review": fresh_review_sha, "module_execution_use_authorization": module_sha, "runner_design_owner_acceptance": DESIGN_ACCEPTANCE_SHA256, "runner_design_review": DESIGN_REVIEW_SHA256, "runner_implementation_review": implementation_review_sha, "runtime_identity": runtime_sha, "runtime_identity_review": hash_file(RUNTIME_REVIEW, mode=0o644), "source_outcome_snapshot": SOURCE_SNAPSHOT_SHA256}
    attempt_authority = {"allocation": False, "deployment": False, "historical_phase_A_one_attempt": True, "orders": False, "phase_B": False, "phase_C": False, "trades": False}
    if not isinstance(authorization, Mapping) or set(authorization) != {"artifact", "attempt_id", "authority", "bound_hashes", "owner_profile_id", "schema_version", "status"} or authorization["artifact"] != "PMO1_phase_A_v4_one_attempt_owner_authorization" or authorization["attempt_id"] != attempt or authorization["authority"] != attempt_authority or authorization["bound_hashes"] != bound or authorization["owner_profile_id"] != OWNER_PROFILE_ID or authorization["schema_version"] != "1.0" or authorization["status"] != "accepted_one_exact_phase_A_v4_research_attempt":
        raise PMO1PhaseARunnerError("one-attempt authorization differs")
    timestamp = fresh["checked_at_utc"]
    if not isinstance(timestamp, str) or _UTC_TIMESTAMP.fullmatch(timestamp) is None:
        raise PMO1PhaseARunnerError("freshness timestamp grammar differs")
    checked = datetime.datetime.fromisoformat(timestamp)
    checked_text = f"{checked.year:04d}-{checked.month:02d}-{checked.day:02d}T{checked.hour:02d}:{checked.minute:02d}:{checked.second:02d}.{checked.microsecond:06d}+00:00"
    if checked_text != timestamp or checked.tzinfo != datetime.timezone.utc:
        raise PMO1PhaseARunnerError("freshness timestamp roundtrip differs")
    return attempt, module_sha, sha256(canonical_bytes(authorization)), checked


def require_freshness(checked: datetime.datetime) -> None:
    now = datetime.datetime.now(datetime.timezone.utc)
    age = now - checked
    if age < datetime.timedelta(0) or age > datetime.timedelta(seconds=300):
        raise PMO1PhaseARunnerError("freshness clock differs")


def validate_fresh_namespace() -> None:
    validate_private_root()
    parent, name = _open_parent_anchored(PRIVATE_ROOT)
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=parent)
        try:
            if os.listdir(descriptor):
                raise PMO1PhaseARunnerError("fresh private root is not empty")
        finally:
            os.close(descriptor)
    finally:
        os.close(parent)
    for path in ALL_OUTPUT_PATHS:
        try:
            os.lstat(path)
        except FileNotFoundError:
            continue
        raise PMO1PhaseARunnerError("fresh namespace differs")


def validate_private_root() -> None:
    parent, name = _open_parent_anchored(PRIVATE_ROOT)
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=parent)
        try:
            info, path_info = os.fstat(descriptor), os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.getuid() or info.st_nlink < 2 or _identity(info) != _identity(path_info):
                raise PMO1PhaseARunnerError("private output root differs")
        finally:
            os.close(descriptor)
    except FileNotFoundError as exc:
        raise PMO1PhaseARunnerError("private output root is unavailable") from exc
    except OSError as exc:
        raise PMO1PhaseARunnerError("private output root differs") from exc
    finally:
        os.close(parent)


def _write_exclusive(path: pathlib.Path, raw: bytes) -> None:
    descriptor = _open_anchored(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    try:
        offset = 0
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            if written <= 0:
                raise PMO1PhaseARunnerError("exclusive write made no progress")
            offset += written
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _fsync_parent(path: pathlib.Path) -> None:
    descriptor, _name = _open_parent_anchored(path)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def publish_no_replace(pending: pathlib.Path, final: pathlib.Path, raw: bytes) -> None:
    if _exists(pending):
        if read_bound(pending, mode=0o600, maximum=len(raw), expected_size=len(raw), expected_sha256=sha256(raw)) != raw:
            raise PMO1PhaseARunnerError("pending publication differs")
    else:
        _write_exclusive(pending, raw)
        _fsync_parent(pending)
    pending_parent, pending_name = _open_parent_anchored(pending)
    try:
        final_parent, final_name = _open_parent_anchored(final)
        try:
            os.link(pending_name, final_name, src_dir_fd=pending_parent, dst_dir_fd=final_parent, follow_symlinks=False)
            os.fsync(final_parent)
        except FileExistsError:
            if read_bound(final, mode=0o600, maximum=len(raw), expected_size=len(raw), expected_sha256=sha256(raw)) != raw:
                raise PMO1PhaseARunnerError("final publication differs")
        finally:
            os.close(final_parent)
        os.unlink(pending_name, dir_fd=pending_parent)
        os.fsync(pending_parent)
    finally:
        os.close(pending_parent)


def state_base(attempt: str, implementation_hashes: Mapping[str, str], input_hashes: Mapping[str, str], module_sha: str, authorization_sha: str, runtime_sha: str) -> dict[str, object]:
    contracts = {
        "anchor_owner_acceptance": ANCHOR_ACCEPTANCE_SHA256,
        "phase_A_v4": PREREGISTRATION_V4_SHA256,
        "phase_A_v7": V7_PATCH_SHA256,
        "phase_A_v6": "dcd8ec7805ae668e0bd68ff0c0f44534699369c6c6309c70a5aaca79205f11eb",
        "runner_design_owner_acceptance": DESIGN_ACCEPTANCE_SHA256,
        "runner_design_review": DESIGN_REVIEW_SHA256,
        "runner_design_v1": DESIGN_HASHES["v1"],
        "runner_design_v2": DESIGN_HASHES["v2"],
        "runner_design_v3": DESIGN_HASHES["v3"],
        "runner_design_v4": DESIGN_HASHES["v4"],
        "runner_design_v5": DESIGN_HASHES["v5"],
    }
    return {"artifact": "PMO1_phase_A_v4_run_state", "attempt_id": attempt, "authority": STATE_AUTHORITY, "contract_hashes": contracts, "implementation_hashes": dict(implementation_hashes), "input_hashes": dict(input_hashes), "module_execution_authorization_sha256": module_sha, "one_attempt_owner_authorization_sha256": authorization_sha, "runtime_identity_sha256": runtime_sha, "schema_version": "1.0"}


def state_value(base: Mapping[str, object], state: str, revision: int, **extra: object) -> dict[str, object]:
    value = {**base, "state": state, "state_revision": revision, **extra}
    validate_state(value)
    return value


def validate_state(value: object) -> None:
    common = {"artifact", "attempt_id", "authority", "contract_hashes", "implementation_hashes", "input_hashes", "module_execution_authorization_sha256", "one_attempt_owner_authorization_sha256", "runtime_identity_sha256", "schema_version", "state", "state_revision"}
    extras = {
        ("PREPARED", 0): set(),
        ("OUTCOME_SNAPSHOT_PENDING", 0): {"attempt_consumed"},
        ("OUTCOME_SNAPSHOT_PENDING", 1): {"attempt_consumed", "snapshot_bytes", "snapshot_sha256"},
        ("OUTCOMES_SEALED", 0): {"attempt_consumed", "snapshot_bytes", "snapshot_sha256"},
        ("RESULT_PENDING", 0): {"attempt_consumed", "result_files", "snapshot_bytes", "snapshot_sha256"},
        ("PUBLIC_PENDING", 0): {"attempt_consumed", "result_files", "snapshot_bytes", "snapshot_sha256"},
        ("PUBLIC_PENDING", 1): {"attempt_consumed", "public_receipt_bytes", "public_receipt_sha256", "receipt_bound_run_state_sha256", "result_files", "snapshot_bytes", "snapshot_sha256"},
        ("COMPLETE", 0): {"attempt_consumed", "public_pending_revision_1_sha256", "public_receipt_bytes", "public_receipt_sha256", "receipt_bound_run_state_sha256", "result_files", "snapshot_bytes", "snapshot_sha256"},
        ("FAILED_AFTER_ACCESS", 0): {"attempt_consumed", "failure_code", "last_valid_state", "last_valid_state_revision", "last_valid_state_sha256", "retained_artifact_bindings"},
    }
    if not isinstance(value, Mapping) or not common <= set(value):
        raise PMO1PhaseARunnerError("state identity differs")
    if value["artifact"] != "PMO1_phase_A_v4_run_state" or value["schema_version"] != "1.0" or value["authority"] != STATE_AUTHORITY or _SHA.fullmatch(str(value["attempt_id"])) is None or not isinstance(value["state_revision"], int) or isinstance(value["state_revision"], bool):
        raise PMO1PhaseARunnerError("state identity differs")
    state_name, revision = value["state"], value["state_revision"]
    variant = (state_name, revision)
    if variant not in extras or set(value) != common | extras[variant]:
        raise PMO1PhaseARunnerError("state variant differs")
    hash_maps = {
        "contract_hashes": {"anchor_owner_acceptance", "phase_A_v4", "phase_A_v6", "phase_A_v7", "runner_design_owner_acceptance", "runner_design_review", "runner_design_v1", "runner_design_v2", "runner_design_v3", "runner_design_v4", "runner_design_v5"},
        "implementation_hashes": {"kernel", "runner", "runner_script", "runner_test", "runner_script_test", "implementation_review"},
        "input_hashes": {"feature_panel", "source_outcome_snapshot"},
    }
    for key in ("contract_hashes", "implementation_hashes", "input_hashes"):
        keys = hash_maps[key]
        supplied = value[key]
        if not isinstance(supplied, Mapping) or set(supplied) != keys or any(_SHA.fullmatch(str(supplied[item])) is None for item in supplied):
            raise PMO1PhaseARunnerError("state hash mapping differs")
    for key in ("module_execution_authorization_sha256", "one_attempt_owner_authorization_sha256", "runtime_identity_sha256"):
        if _SHA.fullmatch(str(value[key])) is None:
            raise PMO1PhaseARunnerError("state governing hash differs")
    if state_name != "PREPARED" and value["attempt_consumed"] is not True:
        raise PMO1PhaseARunnerError("attempt consumption differs")
    for key in ("snapshot_bytes", "public_receipt_bytes"):
        if key in value and (not isinstance(value[key], int) or isinstance(value[key], bool) or value[key] <= 0):
            raise PMO1PhaseARunnerError("state byte count differs")
    for key in ("snapshot_sha256", "public_receipt_sha256", "receipt_bound_run_state_sha256", "public_pending_revision_1_sha256", "last_valid_state_sha256"):
        if key in value and _SHA.fullmatch(str(value[key])) is None:
            raise PMO1PhaseARunnerError("state artifact hash differs")
    if "result_files" in value:
        _validate_file_bindings(value["result_files"], set(FINAL_NAMES))
    if state_name == "FAILED_AFTER_ACCESS":
        if value["failure_code"] not in {"AUTHORIZATION_GATE", "CAPABILITY_GUARD", "FIXED_INPUT_TAMPER", "PUBLIC_COMMIT", "RESULT_COMMIT", "RUNTIME_OR_CONTRACT_CHANGE", "SNAPSHOT_COMMIT", "SOURCE_PARSE", "STATE_RECOVERY", "UNKNOWN_POST_ACCESS"} or value["last_valid_state"] not in {"OUTCOME_SNAPSHOT_PENDING", "OUTCOMES_SEALED", "RESULT_PENDING", "PUBLIC_PENDING"} or not isinstance(value["last_valid_state_revision"], int) or isinstance(value["last_valid_state_revision"], bool):
            raise PMO1PhaseARunnerError("failure state differs")
        retained = value["retained_artifact_bindings"]
        if not isinstance(retained, Mapping) or set(retained) != {"private_files", "public_receipt"}:
            raise PMO1PhaseARunnerError("failure retention differs")
        private_files = retained["private_files"]
        if not isinstance(private_files, Mapping) or any(key not in FINAL_NAMES for key in private_files):
            raise PMO1PhaseARunnerError("failure private retention differs")
        _validate_file_bindings(private_files, set(private_files))
        if retained["public_receipt"] is not None:
            _validate_file_binding(retained["public_receipt"], relative_path(PUBLIC_RECEIPT))


def _validate_file_binding(value: object, expected_path: str | None = None) -> None:
    if not isinstance(value, Mapping) or set(value) != {"bytes", "mode", "path", "sha256"} or not isinstance(value["bytes"], int) or isinstance(value["bytes"], bool) or value["bytes"] <= 0 or value["mode"] != "0600" or not isinstance(value["path"], str) or _SHA.fullmatch(str(value["sha256"])) is None:
        raise PMO1PhaseARunnerError("file binding differs")
    if expected_path is not None and value["path"] != expected_path:
        raise PMO1PhaseARunnerError("file binding path differs")


def _validate_file_bindings(value: object, expected: set[str]) -> None:
    if not isinstance(value, Mapping) or set(value) != expected:
        raise PMO1PhaseARunnerError("file binding mapping differs")
    for name in value:
        item = value[name]
        _validate_file_binding(item, relative_path(FINAL_PATH_BY_NAME[name]))


def cas_state(expected_raw: bytes | None, value: Mapping[str, object]) -> bytes:
    validate_state(value)
    raw = canonical_bytes(value)
    if expected_raw is None:
        _write_exclusive(STATE_PATH, raw)
        _fsync_parent(STATE_PATH)
        return raw
    current = read_bound(STATE_PATH, mode=0o600, maximum=33554432)
    if current != expected_raw:
        raise PMO1PhaseARunnerError("state predecessor differs")
    predecessor = parse_canonical(current)
    if not isinstance(predecessor, Mapping):
        raise PMO1PhaseARunnerError("state predecessor schema differs")
    validate_state(predecessor)
    if not _edge_allowed(predecessor, value):
        raise PMO1PhaseARunnerError("state transition differs")
    _write_exclusive(STATE_NEXT, raw)
    if read_bound(STATE_PATH, mode=0o600, maximum=33554432) != expected_raw:
        raise PMO1PhaseARunnerError("state predecessor raced")
    _replace_anchored(STATE_NEXT, STATE_PATH)
    return raw


def _edge_allowed(current: Mapping[str, object], target: Mapping[str, object]) -> bool:
    current_identity = (current["state"], current["state_revision"])
    target_identity = (target["state"], target["state_revision"])
    revision_edge = current_identity == ("OUTCOME_SNAPSHOT_PENDING", 0) and target_identity == ("OUTCOME_SNAPSHOT_PENDING", 1) or current_identity == ("PUBLIC_PENDING", 0) and target_identity == ("PUBLIC_PENDING", 1)
    failure_edge = target_identity == ("FAILED_AFTER_ACCESS", 0) and current["state"] not in {"COMPLETE", "FAILED_AFTER_ACCESS", "PREPARED"}
    kernel_edge = target_identity[1] == 0 and kernel.transition_allowed(str(current_identity[0]), str(target_identity[0]))
    same_base = _state_base_from(current) == _state_base_from(target)
    return same_base and (revision_edge or failure_edge or kernel_edge)


def reconcile_state_next(current_raw: bytes, current: Mapping[str, object]) -> tuple[bytes, Mapping[str, object]]:
    if not _exists(STATE_NEXT):
        return current_raw, current
    next_raw = read_bound(STATE_NEXT, mode=0o600, maximum=33554432)
    successor = parse_canonical(next_raw)
    validate_state(successor)
    if not isinstance(successor, Mapping) or not _edge_allowed(current, successor):
        raise PMO1PhaseARunnerError("pending state transition differs")
    if read_bound(STATE_PATH, mode=0o600, maximum=33554432) != current_raw:
        raise PMO1PhaseARunnerError("pending state predecessor raced")
    _replace_anchored(STATE_NEXT, STATE_PATH)
    return next_raw, successor


def authenticate_state_next_read_only(current_raw: bytes, current: Mapping[str, object]) -> None:
    if not _exists(STATE_NEXT):
        return
    next_raw = read_bound(STATE_NEXT, mode=0o600, maximum=33554432)
    successor = parse_canonical(next_raw)
    validate_state(successor)
    if not isinstance(successor, Mapping) or not _edge_allowed(current, successor):
        raise PMO1PhaseARunnerError("pending state transition differs")
    if read_bound(STATE_PATH, mode=0o600, maximum=33554432) != current_raw:
        raise PMO1PhaseARunnerError("pending state predecessor raced")


def _array_objects(raw: bytes) -> list[bytes]:
    if not isinstance(raw, bytes):
        raise PMO1PhaseARunnerError("feature bytes differ")
    source_bytes = bytes(raw)
    try:
        source_bytes.decode("ascii")
    except UnicodeDecodeError as exc:
        raise PMO1PhaseARunnerError("feature stream must be ASCII") from exc
    if len(raw) > 33554432 or raw[:1] != b"[" or raw[-2:] != b"]\n":
        raise PMO1PhaseARunnerError("feature stream grammar differs")
    objects = []
    index, terminal = 1, len(raw) - 2
    while index < terminal:
        if raw[index:index + 1] != b"{":
            raise PMO1PhaseARunnerError("feature object boundary differs")
        start, depth, quoted, escaped = index, 0, False, False
        while index < terminal:
            character = raw[index:index + 1]
            if quoted:
                if escaped:
                    escaped = False
                elif character == b"\\":
                    escaped = True
                elif character == b'"':
                    quoted = False
            elif character == b'"':
                quoted = True
            elif character == b"{":
                depth += 1
            elif character == b"}":
                depth -= 1
                if depth == 0:
                    index += 1
                    break
            index += 1
        if quoted or escaped or depth != 0:
            raise PMO1PhaseARunnerError("feature object is incomplete")
        object_raw = raw[start:index]
        if len(object_raw) > 16384:
            raise PMO1PhaseARunnerError("feature object exceeds limit")
        objects.append(object_raw)
        if index == terminal:
            break
        if raw[index:index + 1] != b",":
            raise PMO1PhaseARunnerError("feature array separator differs")
        index += 1
    if index != terminal:
        raise PMO1PhaseARunnerError("feature array trailing data differs")
    return objects


def selective_feature_rows(raw: bytes) -> tuple[list[dict[str, object]], dict[str, int]]:
    objects = _array_objects(raw)
    if len(objects) != 908:
        raise PMO1PhaseARunnerError("feature object cardinality differs")
    decoded = []
    counters = dict(PROTECTED_COUNTERS)
    expected_origins = []
    current = datetime.date(2007, 9, 30)
    while current <= datetime.date(2026, 7, 31):
        expected_origins.extend([_date_text(current)] * 4)
        year, month = current.year + (current.month == 12), current.month % 12 + 1
        current = datetime.date(year, month, calendar.monthrange(year, month)[1])
    for ordinal, object_raw in enumerate(objects):
        feature_bytes = bytes(object_raw)
        match = _FEATURE_OBJECT.fullmatch(feature_bytes)
        if match is None:
            raise PMO1PhaseARunnerError("feature object lexical schema differs")
        origin_parts = feature_bytes.split(b'"origin":"', 1)
        origin_tail = bytes(origin_parts[1])
        origin_tokens = origin_tail.split(b'"', 1)
        origin_bytes = bytes(origin_tokens[0])
        origin = origin_bytes.decode("ascii")
        value_parts = feature_bytes.split(b'"value":', 1)
        value_tail = bytes(value_parts[1])
        value_token = bytes(value_tail[:-1])
        parsed_origin = datetime.date.fromisoformat(origin)
        if not isinstance(parsed_origin, datetime.date) or len(value_token) > 130 or origin != expected_origins[ordinal] or _date_text(parsed_origin) != origin:
            raise PMO1PhaseARunnerError("feature object order or value limit differs")
        if origin > "2023-08-31":
            continue
        item = json.loads(feature_bytes, object_pairs_hook=_pairs_no_duplicates)
        if not isinstance(item, Mapping) or set(item) != {"component_identity_hash", "module_id", "origin", "reference_period", "status", "value"} or item["origin"] != origin or item["module_id"] not in {"M_growth_INDPRO", "M_inflation_CPI", "M_credit_HYOAS", "M_real_yield"}:
            raise PMO1PhaseARunnerError("feature object differs")
        if item["module_id"] == "M_credit_HYOAS" and (item["status"] != "ABSTAIN" or any(item[key] is not None for key in ("reference_period", "value", "component_identity_hash"))):
            raise PMO1PhaseARunnerError("forbidden credit feature differs")
        available = False
        if item["module_id"] != "M_credit_HYOAS":
            available = item["status"] == "AVAILABLE" and isinstance(item["reference_period"], str) and re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", item["reference_period"]) is not None and isinstance(item["value"], str) and isinstance(item["component_identity_hash"], str) and _SHA.fullmatch(item["component_identity_hash"]) is not None
            abstain = item["status"] == "ABSTAIN" and all(item[key] is None for key in ("reference_period", "value", "component_identity_hash"))
            if not (available or abstain):
                raise PMO1PhaseARunnerError("feature availability payload differs")
        normalized = dict(item)
        if available:
            reference_text = str(item["reference_period"])
            normalized["reference_period"] = [int(reference_text[:4]), int(reference_text[5:7])]
        decoded.append(normalized)
    return decoded, counters


def outcome_metadata(raw: bytes, series_id: str) -> list[tuple[str, datetime.date, datetime.date, datetime.date]]:
    if not isinstance(raw, bytes):
        raise PMO1PhaseARunnerError("outcome bytes differ")
    source_bytes = bytes(raw)
    try:
        source_bytes.decode("ascii")
    except UnicodeDecodeError as exc:
        raise PMO1PhaseARunnerError("outcome stream must be ASCII") from exc
    if raw and raw[-1:] != b"\n":
        raise PMO1PhaseARunnerError("outcome stream grammar differs")
    metadata = []
    for line in source_bytes.splitlines():
        line_bytes = bytes(line)
        if len(line_bytes) > 16384:
            raise PMO1PhaseARunnerError("outcome line exceeds limit")
        match = _OUTCOME_LINE.fullmatch(line_bytes)
        if match is None:
            raise PMO1PhaseARunnerError("outcome line differs")
        observed = datetime.date.fromisoformat(bytes(line_bytes[21:31]).decode("ascii"))
        end = datetime.date.fromisoformat(bytes(line_bytes[49:59]).decode("ascii"))
        start = datetime.date.fromisoformat(bytes(line_bytes[79:89]).decode("ascii"))
        if start > end:
            raise PMO1PhaseARunnerError("outcome interval differs")
        metadata.append((series_id, observed, start, end))
    return metadata


def _active_metadata(index: Mapping[tuple[str, int, int], Sequence[tuple[str, datetime.date, datetime.date, datetime.date]]], series_id: str, period: tuple[int, int], cutoff: datetime.date) -> list[tuple[str, datetime.date, datetime.date, datetime.date]]:
    key = (series_id, period[0], period[1])
    source = index[key] if key in index else ()
    return [item for item in source if item[2] <= cutoff <= item[3]]


def source_demand_set(metadata: Sequence[tuple[str, datetime.date, datetime.date, datetime.date]]) -> set[tuple[str, datetime.date, datetime.date, datetime.date]]:
    index: dict[tuple[str, int, int], list[tuple[str, datetime.date, datetime.date, datetime.date]]] = {}
    periods: dict[str, set[tuple[int, int]]] = {}
    for item in metadata:
        key = (item[0], item[1].year, item[1].month)
        prior_rows = index[key] if key in index else []
        index[key] = [*prior_rows, item]
        prior_periods = periods[item[0]] if item[0] in periods else set()
        periods[item[0]] = {*prior_periods, (item[1].year, item[1].month)}
    demanded: set[tuple[str, datetime.date, datetime.date, datetime.date]] = set()
    origin = datetime.date(2007, 9, 30)
    while origin <= datetime.date(2023, 8, 31):
        for series_id in ("INDPRO", "CPIAUCSL"):
            available_periods = periods[series_id] if series_id in periods else set()
            candidates = sorted((period for period in available_periods if period <= (origin.year, origin.month)), reverse=True)
            reference = None
            for period in candidates:
                previous = kernel._month_shift(period, -12)
                if _active_metadata(index, series_id, period, origin) and _active_metadata(index, series_id, previous, origin):
                    reference = period
                    break
            if reference is not None:
                for item in _active_metadata(index, series_id, reference, origin):
                    demanded.add(item)
                for item in _active_metadata(index, series_id, kernel._month_shift(reference, -12), origin):
                    demanded.add(item)
                target = kernel._month_shift(reference, 12)
                cutoff = kernel._month_end(target) + datetime.timedelta(days=120)
                for item in _active_metadata(index, series_id, target, cutoff):
                    demanded.add(item)
                for item in _active_metadata(index, series_id, kernel._month_shift(target, -12), cutoff):
                    demanded.add(item)
        for series_group in (("BAMLH0A0HYM2",), ("DGS10", "T10YIE")):
            candidate_periods = set()
            for series_id in series_group:
                available_periods = periods[series_id] if series_id in periods else set()
                for period in available_periods:
                    candidate_periods.add(period)
            candidates = sorted((period for period in candidate_periods if period <= (origin.year, origin.month)), reverse=True)
            reference = None
            for period in candidates:
                date_sets = [{item[1] for item in _active_metadata(index, series_id, period, origin)} for series_id in series_group]
                common = date_sets[0] if len(date_sets) == 1 else {item for item in date_sets[0] if item in date_sets[1]}
                if common:
                    reference = period
                    observed = max(common)
                    for series_id in series_group:
                        for item in _active_metadata(index, series_id, period, origin):
                            if item[1] == observed:
                                demanded.add(item)
                    break
            if reference is not None:
                target = kernel._month_shift(reference, 12)
                cutoff = kernel._month_end(target) + datetime.timedelta(days=120)
                date_sets = [{item[1] for item in _active_metadata(index, series_id, target, cutoff)} for series_id in series_group]
                common = date_sets[0] if len(date_sets) == 1 else {item for item in date_sets[0] if item in date_sets[1]}
                if common:
                    observed = max(common)
                    for series_id in series_group:
                        for item in _active_metadata(index, series_id, target, cutoff):
                            if item[1] == observed:
                                demanded.add(item)
        year, month = origin.year + (origin.month == 12), origin.month % 12 + 1
        origin = datetime.date(year, month, calendar.monthrange(year, month)[1])
    return demanded


def selective_outcome_rows(raw: bytes, series_id: str, demanded: set[tuple[str, datetime.date, datetime.date, datetime.date]]) -> list[kernel.VintageObservation]:
    if not isinstance(raw, bytes):
        raise PMO1PhaseARunnerError("outcome bytes differ")
    source_bytes = bytes(raw)
    rows = []
    for line in source_bytes.splitlines():
        line_bytes = bytes(line)
        match = _OUTCOME_LINE.fullmatch(line_bytes)
        if match is None:
            raise PMO1PhaseARunnerError("outcome line differs")
        observed = datetime.date.fromisoformat(bytes(line_bytes[21:31]).decode("ascii"))
        end = datetime.date.fromisoformat(bytes(line_bytes[49:59]).decode("ascii"))
        start = datetime.date.fromisoformat(bytes(line_bytes[79:89]).decode("ascii"))
        if (series_id, observed, start, end) not in demanded:
            continue
        decoded = parse_ascii_json(line_bytes + b"\n")
        if not isinstance(decoded, Mapping) or set(decoded) != {"observation_date", "realtime_end", "realtime_start", "value"} or not isinstance(decoded["value"], str):
            raise PMO1PhaseARunnerError("outcome value differs")
        value = decoded["value"]
        rows.append(kernel.VintageObservation(series_id, observed, start, end, value))
    return rows


def outcome_snapshot(rows: Sequence[kernel.VintageObservation], attempt: str) -> tuple[dict[str, object], dict[tuple[str, str], kernel.ClaimOutcome | None]]:
    origins = []
    current = datetime.date(2007, 9, 30)
    while current <= datetime.date(2023, 8, 31):
        origins.append(current)
        year, month = current.year + (current.month == 12), current.month % 12 + 1
        current = datetime.date(year, month, calendar.monthrange(year, month)[1])
    output_rows = []
    outcomes = {}
    for claim in kernel.CLAIMS:
        for origin in origins:
            outcome = kernel._construct_claim_outcome_unchecked(rows, claim, origin)
            origin_text = _date_text(origin)
            outcomes[(claim, origin_text)] = outcome
            if outcome is None:
                output_rows.append({"claim": claim, "label": None, "origin": origin_text, "origin_measure": None, "reference_period": None, "resolution_cutoff": None, "status": "UNRESOLVED_LABEL", "target_measure": None})
            else:
                resolution_cutoff = outcome.resolution_cutoff
                if not isinstance(resolution_cutoff, datetime.date):
                    raise PMO1PhaseARunnerError("outcome resolution type differs")
                output_rows.append({"claim": claim, "label": outcome.label, "origin": origin_text, "origin_measure": private_number(float(outcome.origin_measure)), "reference_period": list(outcome.reference_period), "resolution_cutoff": _date_text(resolution_cutoff), "status": "RESOLVED", "target_measure": private_number(float(outcome.target_measure))})
    value = {"artifact": "PMO1_phase_A_v1_sealed_outcome_snapshot", "attempt_id": attempt, "claims": list(kernel.CLAIMS), "input_hashes": {"outcome_materialization_manifest": OUTCOME_MANIFEST_SHA256}, "origins": [_date_text(item) for item in origins], "rows": output_rows, "schema_version": "1.0"}
    if len(output_rows) != 768:
        raise PMO1PhaseARunnerError("snapshot cardinality differs")
    return value, outcomes


def _claim_modules(claim: str) -> tuple[str, ...]:
    modules = []
    for candidate in kernel.CANDIDATES:
        for module in kernel.SLOTS[candidate][claim]:
            if module not in modules:
                modules.append(module)
    return tuple(modules)


def _component_probability(model: kernel.LogisticComponent, value: str) -> float:
    if not isinstance(value, str):
        raise PMO1PhaseARunnerError("component value differs")
    numeric = float(value)
    z = (numeric - model.mean) / model.standard_deviation
    linear = model.beta0 + model.beta1 * z
    if not math.isfinite(numeric) or not math.isfinite(linear):
        raise PMO1PhaseARunnerError("component prediction differs")
    return kernel._clip_probability(kernel.stable_sigmoid(linear))


def build_results(feature_rows: Sequence[Mapping[str, object]], outcomes: Mapping[tuple[str, str], kernel.ClaimOutcome | None], attempt: str, snapshot_sha: str) -> dict[str, dict[str, object]]:
    by_feature = {(str(row["origin"]), str(row["module_id"])): row for row in feature_rows}
    origin_indexes = {identity: index for index, identity in enumerate(kernel.OUTER_ORIGINS)}
    training = {}
    for claim in kernel.CLAIMS:
        modules = _claim_modules(claim)
        claim_rows = []
        for origin in kernel.TRAINING_ORIGINS:
            origin_text = _date_text(origin)
            outcome = outcomes[(claim, origin_text)]
            reference = outcome.reference_period if outcome else (origin.year, origin.month)
            resolution = outcome.resolution_cutoff if outcome else kernel._month_end(kernel._month_shift(reference, 12)) + datetime.timedelta(days=120)
            for module in modules:
                feature = by_feature[(origin_text, module)]
                claim_rows.append(kernel.TrainingRow(origin, claim, module, reference, resolution, outcome.label if outcome else None, str(feature["status"]), feature["value"] if isinstance(feature["value"], str) else None))
        training[claim] = claim_rows
    panel = {}
    fitted = []
    models = {}
    for fold in kernel.FOLDS:
        for claim in kernel.CLAIMS:
            modules = _claim_modules(claim)
            for module in modules:
                model = kernel.fit_logistic_component_from_training(training, claim, fold, module)
                models[(fold, claim, module)] = model
                if module != "M_credit_HYOAS":
                    fitted.append({"beta0": None if model is None else private_number(model.beta0), "beta1": None if model is None else private_number(model.beta1), "claim": claim, "fold_id": fold, "mean": None if model is None else private_number(model.mean), "module_id": module, "standard_deviation": None if model is None else private_number(model.standard_deviation), "status": "ABSTAIN" if model is None else "FITTED"})
    for claim in kernel.CLAIMS:
        for candidate in kernel.CANDIDATES:
            cell = f"{claim}__{candidate}"
            panel[cell] = []
            for outer_fold, origin_text in kernel.OUTER_ORIGINS:
                outcome = outcomes[(claim, origin_text)]
                null = kernel.fold_climatology_from_training(training, claim, outer_fold)
                components = {}
                for module in kernel.SLOTS[candidate][claim]:
                    model = models[(outer_fold, claim, module)]
                    feature = by_feature[(origin_text, module)]
                    components[module] = _component_probability(model, str(feature["value"])) if model is not None and feature["status"] == "AVAILABLE" else None
                probability = kernel.candidate_probability(candidate, claim, components, float(null)) if null is not None else None
                panel[cell] = [*panel[cell], kernel.score_row(origin_text, outer_fold, outcome.label if outcome else None, probability, null)]
    if len(fitted) != 21:
        raise PMO1PhaseARunnerError("fitted component cardinality differs")
    results = kernel.evaluate_family(panel, training)
    holm = kernel.holm_bonferroni({cell: results[cell].raw_p for cell in kernel.CELL_ORDER})
    selected, scores = kernel.select_global_candidate(results, holm)
    candidate_rows = []
    for cell in kernel.CELL_ORDER:
        claim, candidate = CELL_IDENTITIES[cell]
        for row in panel[cell]:
            candidate_rows.append({"candidate_brier": None if row.candidate_brier is None else private_number(row.candidate_brier), "candidate_id": candidate, "candidate_probability": None if row.candidate_probability is None else private_number(row.candidate_probability), "claim": claim, "fold_id": row.fold_id, "label": row.label, "null_brier": None if row.null_brier is None else private_number(row.null_brier), "null_probability": None if row.null_probability is None else private_number(row.null_probability), "origin": row.origin, "paired_skill": None if row.paired_skill is None else private_number(row.paired_skill), "status": row.status})
    selected_rows = []
    for claim in kernel.CLAIMS:
        for fold, origin in kernel.OUTER_ORIGINS:
            outcome = outcomes[(claim, origin)]
            if selected == "N0_matched_mask_expanding_climatology":
                probability = kernel.fold_climatology_from_training(training, claim, fold)
                status = "UNRESOLVED_LABEL" if outcome is None else "UNSCOREABLE_CLIMATOLOGY" if probability is None else "PROBABILITY"
            else:
                row = panel[f"{claim}__{selected}"][origin_indexes[(fold, origin)]]
                probability, status = row.candidate_probability, row.status
            selected_rows.append({"claim": claim, "fold_id": fold, "label": None if outcome is None else outcome.label, "origin": origin, "probability": None if probability is None else private_number(float(probability)), "status": status})
    cells = {cell: {"common_mask_count": results[cell].common_mask_count, "fold_probability_counts": dict(results[cell].fold_probability_counts), "holm_adjusted_p": private_number(holm[cell][0]), "holm_rejected": holm[cell][1], "mean_skill": private_number(results[cell].mean_skill), "probability_count": results[cell].probability_count, "raw_p": private_number(results[cell].raw_p), "selectable": results[cell].selectable} for cell in kernel.CELL_ORDER}
    return {
        "candidate-status-panel.json": {"artifact": "PMO1_phase_A_v4_candidate_status_panel", "attempt_id": attempt, "rows": candidate_rows, "schema_version": "1.0", "snapshot_sha256": snapshot_sha},
        "fitted-components.json": {"artifact": "PMO1_phase_A_v4_fitted_components", "attempt_id": attempt, "records": fitted, "schema_version": "1.0", "snapshot_sha256": snapshot_sha},
        "bootstrap-cell-results.json": {"artifact": "PMO1_phase_A_v4_bootstrap_cell_results", "attempt_id": attempt, "cells": cells, "schema_version": "1.0", "snapshot_sha256": snapshot_sha},
        "selected-forecast-panel.json": {"artifact": "PMO1_phase_A_v4_selected_forecast_panel", "attempt_id": attempt, "rows": selected_rows, "schema_version": "1.0", "selected_global_candidate": selected, "snapshot_sha256": snapshot_sha},
        "_selection": {"selected": selected, "scores": scores, "results": results, "holm": holm},
    }


def _private_float(value: object) -> float:
    if not isinstance(value, str):
        raise PMO1PhaseARunnerError("private numeric type differs")
    numeric = float(value)
    if private_number(numeric) != value:
        raise PMO1PhaseARunnerError("private numeric serialization differs")
    return numeric


def validate_candidate_artifact(value: object, attempt: str, snapshot_sha: str) -> None:
    if not isinstance(value, Mapping) or set(value) != {"artifact", "attempt_id", "rows", "schema_version", "snapshot_sha256"} or value["artifact"] != "PMO1_phase_A_v4_candidate_status_panel" or value["attempt_id"] != attempt or value["schema_version"] != "1.0" or value["snapshot_sha256"] != snapshot_sha or not isinstance(value["rows"], list) or len(value["rows"]) != 864:
        raise PMO1PhaseARunnerError("candidate artifact schema differs")
    identities = [(cell, fold, origin) for cell in kernel.CELL_ORDER for fold, origin in kernel.OUTER_ORIGINS]
    keys = {"candidate_brier", "candidate_id", "candidate_probability", "claim", "fold_id", "label", "null_brier", "null_probability", "origin", "paired_skill", "status"}
    for row, identity in zip(value["rows"], identities):
        cell, fold, origin = identity
        claim, candidate = CELL_IDENTITIES[cell]
        if not isinstance(row, Mapping) or set(row) != keys or (row["claim"], row["candidate_id"], row["fold_id"], row["origin"]) != (claim, candidate, fold, origin):
            raise PMO1PhaseARunnerError("candidate artifact row identity differs")
        score = kernel.ScoreRow(origin, fold, str(row["status"]), row["label"], None if row["candidate_probability"] is None else _private_float(row["candidate_probability"]), None if row["null_probability"] is None else _private_float(row["null_probability"]), None if row["candidate_brier"] is None else _private_float(row["candidate_brier"]), None if row["null_brier"] is None else _private_float(row["null_brier"]), None if row["paired_skill"] is None else _private_float(row["paired_skill"]))
        kernel._validate_score_row(score, fold, origin)


def validate_fitted_artifact(value: object, attempt: str, snapshot_sha: str) -> None:
    if not isinstance(value, Mapping) or set(value) != {"artifact", "attempt_id", "records", "schema_version", "snapshot_sha256"} or value["artifact"] != "PMO1_phase_A_v4_fitted_components" or value["attempt_id"] != attempt or value["schema_version"] != "1.0" or value["snapshot_sha256"] != snapshot_sha or not isinstance(value["records"], list) or len(value["records"]) != 21:
        raise PMO1PhaseARunnerError("fitted artifact schema differs")
    expected = []
    for fold in kernel.FOLDS:
        for claim in kernel.CLAIMS:
            for module in _claim_modules(claim):
                if module != "M_credit_HYOAS":
                    expected.append((fold, claim, module))
    keys = {"beta0", "beta1", "claim", "fold_id", "mean", "module_id", "standard_deviation", "status"}
    for record, identity in zip(value["records"], expected):
        if not isinstance(record, Mapping) or set(record) != keys or (record["fold_id"], record["claim"], record["module_id"]) != identity or record["status"] not in {"ABSTAIN", "FITTED"}:
            raise PMO1PhaseARunnerError("fitted artifact record differs")
        numerics = ("beta0", "beta1", "mean", "standard_deviation")
        if record["status"] == "ABSTAIN" and any(record[key] is not None for key in numerics):
            raise PMO1PhaseARunnerError("abstaining component differs")
        if record["status"] == "FITTED":
            values = [_private_float(record[key]) for key in numerics]
            if values[3] <= 0.0:
                raise PMO1PhaseARunnerError("fitted component scale differs")


def validate_bootstrap_artifact(value: object, attempt: str, snapshot_sha: str) -> None:
    if not isinstance(value, Mapping) or set(value) != {"artifact", "attempt_id", "cells", "schema_version", "snapshot_sha256"} or value["artifact"] != "PMO1_phase_A_v4_bootstrap_cell_results" or value["attempt_id"] != attempt or value["schema_version"] != "1.0" or value["snapshot_sha256"] != snapshot_sha or not isinstance(value["cells"], Mapping) or set(value["cells"]) != set(kernel.CELL_ORDER):
        raise PMO1PhaseARunnerError("bootstrap artifact schema differs")
    keys = {"common_mask_count", "fold_probability_counts", "holm_adjusted_p", "holm_rejected", "mean_skill", "probability_count", "raw_p", "selectable"}
    for cell in kernel.CELL_ORDER:
        item = value["cells"][cell]
        if not isinstance(item, Mapping) or set(item) != keys or not isinstance(item["fold_probability_counts"], Mapping) or set(item["fold_probability_counts"]) != set(kernel.FOLDS) or not isinstance(item["holm_rejected"], bool) or not isinstance(item["selectable"], bool):
            raise PMO1PhaseARunnerError("bootstrap cell schema differs")
        for key in ("common_mask_count", "probability_count"):
            if not isinstance(item[key], int) or isinstance(item[key], bool) or item[key] < 0:
                raise PMO1PhaseARunnerError("bootstrap count differs")
        for fold in kernel.FOLDS:
            count = item["fold_probability_counts"][fold]
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise PMO1PhaseARunnerError("bootstrap fold count differs")
        for key in ("holm_adjusted_p", "mean_skill", "raw_p"):
            _private_float(item[key])


def validate_selected_artifact(value: object, attempt: str, snapshot_sha: str) -> None:
    if not isinstance(value, Mapping) or set(value) != {"artifact", "attempt_id", "rows", "schema_version", "selected_global_candidate", "snapshot_sha256"} or value["artifact"] != "PMO1_phase_A_v4_selected_forecast_panel" or value["attempt_id"] != attempt or value["schema_version"] != "1.0" or value["snapshot_sha256"] != snapshot_sha or value["selected_global_candidate"] not in (*kernel.CANDIDATES, "N0_matched_mask_expanding_climatology") or not isinstance(value["rows"], list) or len(value["rows"]) != 288:
        raise PMO1PhaseARunnerError("selected artifact schema differs")
    expected = [(claim, fold, origin) for claim in kernel.CLAIMS for fold, origin in kernel.OUTER_ORIGINS]
    keys = {"claim", "fold_id", "label", "origin", "probability", "status"}
    for row, identity in zip(value["rows"], expected):
        if not isinstance(row, Mapping) or set(row) != keys or (row["claim"], row["fold_id"], row["origin"]) != identity or row["status"] not in {"UNRESOLVED_LABEL", "UNSCOREABLE_CLIMATOLOGY", "ABSTAIN", "PROBABILITY"}:
            raise PMO1PhaseARunnerError("selected artifact row differs")
        if row["status"] == "UNRESOLVED_LABEL" and (row["label"] is not None or row["probability"] is not None):
            raise PMO1PhaseARunnerError("selected unresolved row differs")
        if row["status"] == "UNSCOREABLE_CLIMATOLOGY" and (type(row["label"]) is not int or row["label"] not in {0, 1} or row["probability"] is not None):
            raise PMO1PhaseARunnerError("selected unscoreable row differs")
        if row["status"] == "ABSTAIN" and (type(row["label"]) is not int or row["label"] not in {0, 1} or row["probability"] is not None):
            raise PMO1PhaseARunnerError("selected abstain row differs")
        if row["status"] == "PROBABILITY" and (type(row["label"]) is not int or row["label"] not in {0, 1} or row["probability"] is None):
            raise PMO1PhaseARunnerError("selected probability row differs")
        if row["status"] == "PROBABILITY":
            _private_float(row["probability"])


def validate_result_artifacts(artifacts: Mapping[str, object], attempt: str, snapshot_sha: str) -> None:
    validate_candidate_artifact(artifacts["candidate-status-panel.json"], attempt, snapshot_sha)
    validate_fitted_artifact(artifacts["fitted-components.json"], attempt, snapshot_sha)
    validate_bootstrap_artifact(artifacts["bootstrap-cell-results.json"], attempt, snapshot_sha)
    validate_selected_artifact(artifacts["selected-forecast-panel.json"], attempt, snapshot_sha)


def validate_private_manifest(value: object, state: Mapping[str, object]) -> None:
    keys = {"artifact", "attempt_id", "contract_hashes", "implementation_hashes", "input_hashes", "private_files", "protected_access_counters", "runtime_identity_sha256", "schema_version", "selected_global_candidate"}
    expected_private = {name: state["result_files"][name] for name in FINAL_NAMES[:5]}
    if not isinstance(value, Mapping) or set(value) != keys or value["artifact"] != "PMO1_phase_A_v4_private_manifest" or value["attempt_id"] != state["attempt_id"] or value["contract_hashes"] != state["contract_hashes"] or value["implementation_hashes"] != state["implementation_hashes"] or value["input_hashes"] != state["input_hashes"] or value["private_files"] != expected_private or value["protected_access_counters"] != PROTECTED_COUNTERS or value["runtime_identity_sha256"] != state["runtime_identity_sha256"] or value["schema_version"] != "1.0" or value["selected_global_candidate"] not in (*kernel.CANDIDATES, "N0_matched_mask_expanding_climatology"):
        raise PMO1PhaseARunnerError("private manifest differs")


def _state_base_from(value: Mapping[str, object]) -> dict[str, object]:
    keys = ("artifact", "attempt_id", "authority", "contract_hashes", "implementation_hashes", "input_hashes", "module_execution_authorization_sha256", "one_attempt_owner_authorization_sha256", "runtime_identity_sha256", "schema_version")
    return {key: value[key] for key in keys}


def load_state() -> tuple[bytes, Mapping[str, object]]:
    raw = read_bound(STATE_PATH, mode=0o600, maximum=33554432)
    value = parse_canonical(raw)
    validate_state(value)
    if not isinstance(value, Mapping):
        raise PMO1PhaseARunnerError("state mapping differs")
    return raw, value


def _binding(path: pathlib.Path, raw: bytes) -> dict[str, object]:
    return {"bytes": len(raw), "mode": "0600", "path": relative_path(path), "sha256": sha256(raw)}


def _read_binding(binding: Mapping[str, object]) -> bytes:
    _validate_file_binding(binding)
    supplied_path = str(binding["path"])
    path = BOUND_PRIVATE_PATHS[supplied_path] if supplied_path in BOUND_PRIVATE_PATHS else None
    if path is None:
        raise PMO1PhaseARunnerError("bound path is not allowlisted")
    return read_bound(path, mode=0o600, maximum=int(binding["bytes"]), expected_size=int(binding["bytes"]), expected_sha256=str(binding["sha256"]))


def _read_retained_private(name: str, binding: Mapping[str, object]) -> bytes:
    if name not in FINAL_PATH_BY_NAME or binding["path"] != relative_path(FINAL_PATH_BY_NAME[name]):
        raise PMO1PhaseARunnerError("retained private path differs")
    if _exists(FINAL_PATH_BY_NAME[name]):
        return _read_binding(binding)
    return read_bound(PENDING_PATH_BY_NAME[name], mode=0o600, maximum=int(binding["bytes"]), expected_size=int(binding["bytes"]), expected_sha256=str(binding["sha256"]))


def _write_or_authenticate_pending(path: pathlib.Path, raw: bytes) -> None:
    if _exists(path):
        if read_bound(path, mode=0o600, maximum=len(raw), expected_size=len(raw), expected_sha256=sha256(raw)) != raw:
            raise PMO1PhaseARunnerError("pending artifact differs")
    else:
        _write_exclusive(path, raw)
        _fsync_parent(path)


def _complete_bound_publication(binding: Mapping[str, object], pending: pathlib.Path, final: pathlib.Path) -> None:
    if _exists(pending):
        raw = read_bound(pending, mode=0o600, maximum=int(binding["bytes"]), expected_size=int(binding["bytes"]), expected_sha256=str(binding["sha256"]))
        publish_no_replace(pending, final, raw)
    elif _exists(final):
        read_bound(final, mode=0o600, maximum=int(binding["bytes"]), expected_size=int(binding["bytes"]), expected_sha256=str(binding["sha256"]))
    else:
        raise PMO1PhaseARunnerError("bound artifact is unavailable")


def _retained_bindings(state: Mapping[str, object]) -> dict[str, object]:
    private_files = {}
    if "snapshot_sha256" in state:
        expected = {"bytes": state["snapshot_bytes"], "mode": "0600", "path": relative_path(FINAL_PATHS[0]), "sha256": state["snapshot_sha256"]}
        private_files[FINAL_NAMES[0]] = expected
    if "result_files" in state and isinstance(state["result_files"], Mapping):
        for name in state["result_files"]:
            binding = state["result_files"][name]
            private_files[name] = binding
    public = None
    if "public_receipt_sha256" in state:
        public = {"bytes": state["public_receipt_bytes"], "mode": "0600", "path": relative_path(PUBLIC_RECEIPT), "sha256": state["public_receipt_sha256"]}
    return {"private_files": private_files, "public_receipt": public}


def fail_after_access(current_raw: bytes, current: Mapping[str, object], code: str) -> bytes:
    if current["state"] in {"COMPLETE", "FAILED_AFTER_ACCESS", "PREPARED"}:
        raise PMO1PhaseARunnerError("failure transition source differs")
    failed = state_value(_state_base_from(current), "FAILED_AFTER_ACCESS", 0, attempt_consumed=True, failure_code=code, last_valid_state=current["state"], last_valid_state_revision=current["state_revision"], last_valid_state_sha256=sha256(current_raw), retained_artifact_bindings=_retained_bindings(current))
    return cas_state(current_raw, failed)


def outcomes_from_snapshot(raw: bytes, attempt: str) -> dict[tuple[str, str], kernel.ClaimOutcome | None]:
    value = parse_canonical(raw)
    expected_top = {"artifact", "attempt_id", "claims", "input_hashes", "origins", "rows", "schema_version"}
    if not isinstance(value, Mapping) or set(value) != expected_top or value["artifact"] != "PMO1_phase_A_v1_sealed_outcome_snapshot" or value["attempt_id"] != attempt or value["claims"] != list(kernel.CLAIMS) or value["input_hashes"] != {"outcome_materialization_manifest": OUTCOME_MANIFEST_SHA256} or value["schema_version"] != "1.0" or not isinstance(value["rows"], list) or len(value["rows"]) != 768:
        raise PMO1PhaseARunnerError("sealed snapshot schema differs")
    origins = []
    current = datetime.date(2007, 9, 30)
    while current <= datetime.date(2023, 8, 31):
        origins.append(_date_text(current))
        year, month = current.year + (current.month == 12), current.month % 12 + 1
        current = datetime.date(year, month, calendar.monthrange(year, month)[1])
    if value["origins"] != origins:
        raise PMO1PhaseARunnerError("sealed snapshot origin universe differs")
    expected = [(claim, origin) for claim in kernel.CLAIMS for origin in origins]
    outcomes = {}
    for row, expected_identity in zip(value["rows"], expected):
        if not isinstance(row, Mapping) or set(row) != {"claim", "label", "origin", "origin_measure", "reference_period", "resolution_cutoff", "status", "target_measure"}:
            raise PMO1PhaseARunnerError("sealed snapshot row differs")
        identity = (str(row["claim"]), str(row["origin"]))
        if identity != expected_identity:
            raise PMO1PhaseARunnerError("sealed snapshot row order differs")
        if row["status"] == "UNRESOLVED_LABEL":
            if any(row[key] is not None for key in ("label", "origin_measure", "reference_period", "resolution_cutoff", "target_measure")):
                raise PMO1PhaseARunnerError("unresolved snapshot row differs")
            outcomes[identity] = None
            continue
        if row["status"] != "RESOLVED" or not isinstance(row["label"], int) or isinstance(row["label"], bool) or row["label"] not in {0, 1} or not isinstance(row["reference_period"], list) or len(row["reference_period"]) != 2 or any(not isinstance(item, int) or isinstance(item, bool) for item in row["reference_period"]):
            raise PMO1PhaseARunnerError("resolved snapshot row differs")
        origin_measure, target_measure = float(str(row["origin_measure"])), float(str(row["target_measure"]))
        if private_number(origin_measure) != row["origin_measure"] or private_number(target_measure) != row["target_measure"]:
            raise PMO1PhaseARunnerError("snapshot private numeric differs")
        resolution = datetime.date.fromisoformat(str(row["resolution_cutoff"]))
        reference = (int(row["reference_period"][0]), int(row["reference_period"][1]))
        if not 1 <= reference[0] <= 9999 or not 1 <= reference[1] <= 12 or resolution != kernel._month_end(kernel._month_shift(reference, 12)) + datetime.timedelta(days=120) or _date_text(resolution) != row["resolution_cutoff"]:
            raise PMO1PhaseARunnerError("snapshot resolution differs")
        outcomes[identity] = kernel.ClaimOutcome(str(row["claim"]), reference, origin_measure, target_measure, int(row["label"]), resolution)
    return outcomes


def _public_receipt_from_results(state: Mapping[str, object], run_state_sha: str) -> dict[str, object]:
    bindings = state["result_files"]
    candidate = parse_canonical(_read_binding(bindings["candidate-status-panel.json"]))
    bootstrap = parse_canonical(_read_binding(bindings["bootstrap-cell-results.json"]))
    selected = parse_canonical(_read_binding(bindings["selected-forecast-panel.json"]))
    if not isinstance(candidate, Mapping) or not isinstance(bootstrap, Mapping) or not isinstance(selected, Mapping):
        raise PMO1PhaseARunnerError("result artifact mapping differs")
    if candidate["artifact"] != "PMO1_phase_A_v4_candidate_status_panel" or bootstrap["artifact"] != "PMO1_phase_A_v4_bootstrap_cell_results" or selected["artifact"] != "PMO1_phase_A_v4_selected_forecast_panel":
        raise PMO1PhaseARunnerError("result artifact identity differs")
    validate_candidate_artifact(candidate, str(state["attempt_id"]), str(state["snapshot_sha256"]))
    validate_bootstrap_artifact(bootstrap, str(state["attempt_id"]), str(state["snapshot_sha256"]))
    validate_selected_artifact(selected, str(state["attempt_id"]), str(state["snapshot_sha256"]))
    fitted = parse_canonical(_read_binding(bindings["fitted-components.json"]))
    validate_fitted_artifact(fitted, str(state["attempt_id"]), str(state["snapshot_sha256"]))
    private_manifest = parse_canonical(_read_binding(bindings["private-manifest.json"]))
    validate_private_manifest(private_manifest, state)
    candidate_rows = candidate["rows"]
    cells = bootstrap["cells"]
    selected_candidate = selected["selected_global_candidate"]
    if not isinstance(candidate_rows, list) or len(candidate_rows) != 864 or not isinstance(cells, Mapping) or set(cells) != set(kernel.CELL_ORDER) or selected_candidate not in (*kernel.CANDIDATES, "N0_matched_mask_expanding_climatology"):
        raise PMO1PhaseARunnerError("result artifact cardinality differs")
    per_cell = {}
    for cell in kernel.CELL_ORDER:
        item = cells[cell]
        per_cell[cell] = {"fold_oos_counts": item["fold_probability_counts"], "holm_adjusted_p": float(item["holm_adjusted_p"]), "holm_rejected": item["holm_rejected"], "mean_skill": float(item["mean_skill"]), "oos_count": item["probability_count"], "raw_p": float(item["raw_p"])}
    scores = {}
    for candidate_id in kernel.CANDIDATES:
        contributions = []
        for claim in kernel.CLAIMS:
            item = cells[f"{claim}__{candidate_id}"]
            contributions.append(float(item["mean_skill"]) if item["selectable"] else 0.0)
        scores[candidate_id] = math.fsum(contributions) / 4.0
    counts = {status: sum(row["status"] == status for row in candidate_rows) for status in ("PROBABILITY", "ABSTAIN", "UNRESOLVED_LABEL", "UNSCOREABLE_CLIMATOLOGY")}
    receipt = {"active_weight": 0, "artifact": "PMO1_phase_A_v4_public_receipt", "artifact_hashes": {"anchor_acceptance": ANCHOR_ACCEPTANCE_SHA256, "implementation_review": state["implementation_hashes"]["implementation_review"], "outcome_source_manifest": OUTCOME_MANIFEST_SHA256, "preregistration_composite": V7_PATCH_SHA256, "private_manifest": bindings["private-manifest.json"]["sha256"], "run_state": run_state_sha}, "authority": {"allocation": False, "deployment": False, "orders": False, "phase_B": False, "trades": False}, "availability_mask_hashes": dict(SEALED_MASKS), "forecast_labels_accessed": True, "global_scores": scores, "per_cell": per_cell, "row_and_status_counts": {"ABSTAIN": counts["ABSTAIN"], "PROBABILITY": counts["PROBABILITY"], "UNRESOLVED_LABEL": counts["UNRESOLVED_LABEL"], "UNSCOREABLE_CLIMATOLOGY": counts["UNSCOREABLE_CLIMATOLOGY"], "candidate_rows": 864, "selected_rows": 288}, "schema_version": "1.0", "selected_global_candidate": selected_candidate, "status": "completed_pending_independent_terminal_review"}
    kernel.validate_public_payload(receipt)
    return receipt


def advance_publication(current_raw: bytes, current: Mapping[str, object]) -> int:
    if current["state"] == "RESULT_PENDING":
        _complete_bound_publication(current["result_files"][FINAL_NAMES[0]], PENDING_PATHS[0], FINAL_PATHS[0])
        for index in (1, 2, 3, 4, 5):
            binding = current["result_files"][FINAL_NAMES[index]]
            _complete_bound_publication(binding, PENDING_PATHS[index], FINAL_PATHS[index])
        public0 = state_value(_state_base_from(current), "PUBLIC_PENDING", 0, attempt_consumed=True, result_files=current["result_files"], snapshot_bytes=current["snapshot_bytes"], snapshot_sha256=current["snapshot_sha256"])
        public0_raw = canonical_bytes(public0)
        receipt_raw = canonical_bytes(_public_receipt_from_results(current, sha256(public0_raw)))
        _write_or_authenticate_pending(PUBLIC_PENDING, receipt_raw)
        current_raw = cas_state(current_raw, public0)
        current = public0
    if current["state"] == "PUBLIC_PENDING" and current["state_revision"] == 0:
        receipt_raw = read_bound(PUBLIC_PENDING, mode=0o600, maximum=33554432)
        receipt = parse_canonical(receipt_raw)
        kernel.validate_public_payload(receipt)
        if receipt["artifact_hashes"]["run_state"] != sha256(current_raw):
            raise PMO1PhaseARunnerError("receipt state binding differs")
        public1 = state_value(_state_base_from(current), "PUBLIC_PENDING", 1, attempt_consumed=True, public_receipt_bytes=len(receipt_raw), public_receipt_sha256=sha256(receipt_raw), receipt_bound_run_state_sha256=sha256(current_raw), result_files=current["result_files"], snapshot_bytes=current["snapshot_bytes"], snapshot_sha256=current["snapshot_sha256"])
        current_raw = cas_state(current_raw, public1)
        current = public1
    if current["state"] == "PUBLIC_PENDING" and current["state_revision"] == 1:
        receipt_binding = {"bytes": current["public_receipt_bytes"], "mode": "0600", "path": relative_path(PUBLIC_RECEIPT), "sha256": current["public_receipt_sha256"]}
        _complete_bound_publication(receipt_binding, PUBLIC_PENDING, PUBLIC_RECEIPT)
        receipt_raw = read_bound(PUBLIC_RECEIPT, mode=0o600, maximum=int(current["public_receipt_bytes"]), expected_size=int(current["public_receipt_bytes"]), expected_sha256=str(current["public_receipt_sha256"]))
        complete = state_value(_state_base_from(current), "COMPLETE", 0, attempt_consumed=True, public_pending_revision_1_sha256=sha256(current_raw), public_receipt_bytes=len(receipt_raw), public_receipt_sha256=sha256(receipt_raw), receipt_bound_run_state_sha256=current["receipt_bound_run_state_sha256"], result_files=current["result_files"], snapshot_bytes=current["snapshot_bytes"], snapshot_sha256=current["snapshot_sha256"])
        cas_state(current_raw, complete)
        return 0
    raise PMO1PhaseARunnerError("publication recovery state differs")


def materialize_results(sealed_raw: bytes, sealed: Mapping[str, object], feature_rows: Sequence[Mapping[str, object]], outcomes: Mapping[tuple[str, str], kernel.ClaimOutcome | None]) -> int:
    artifacts = build_results(feature_rows, outcomes, str(sealed["attempt_id"]), str(sealed["snapshot_sha256"]))
    validate_result_artifacts(artifacts, str(sealed["attempt_id"]), str(sealed["snapshot_sha256"]))
    selection = artifacts["_selection"]
    snapshot_binding = {"bytes": sealed["snapshot_bytes"], "mode": "0600", "path": relative_path(FINAL_PATHS[0]), "sha256": sealed["snapshot_sha256"]}
    bindings = {FINAL_NAMES[0]: snapshot_binding}
    for index, name in enumerate(FINAL_NAMES[1:5], start=1):
        raw = canonical_bytes(artifacts[name])
        _write_or_authenticate_pending(PENDING_PATHS[index], raw)
        bindings[name] = _binding(FINAL_PATHS[index], raw)
    manifest_value = {"artifact": "PMO1_phase_A_v4_private_manifest", "attempt_id": sealed["attempt_id"], "contract_hashes": sealed["contract_hashes"], "implementation_hashes": sealed["implementation_hashes"], "input_hashes": sealed["input_hashes"], "private_files": {key: bindings[key] for key in sorted(bindings)}, "protected_access_counters": PROTECTED_COUNTERS, "runtime_identity_sha256": sealed["runtime_identity_sha256"], "schema_version": "1.0", "selected_global_candidate": selection["selected"]}
    manifest_raw = canonical_bytes(manifest_value)
    _write_or_authenticate_pending(PENDING_PATHS[5], manifest_raw)
    bindings[FINAL_NAMES[5]] = _binding(FINAL_PATHS[5], manifest_raw)
    result = state_value(_state_base_from(sealed), "RESULT_PENDING", 0, attempt_consumed=True, result_files=bindings, snapshot_bytes=sealed["snapshot_bytes"], snapshot_sha256=sealed["snapshot_sha256"])
    result_raw = cas_state(sealed_raw, result)
    return advance_publication(result_raw, result)


def recover(expected_base: Mapping[str, object] | None = None) -> int:
    current_raw, current = load_state()
    current_raw, current = reconcile_state_next(current_raw, current)
    if expected_base is not None and _state_base_from(current) != expected_base:
        if current["state"] not in {"COMPLETE", "FAILED_AFTER_ACCESS", "PREPARED"}:
            fail_after_access(current_raw, current, "RUNTIME_OR_CONTRACT_CHANGE")
        raise PMO1PhaseARunnerError("recovery binding differs")
    if current["state"] == "COMPLETE":
        for name in FINAL_NAMES:
            _read_binding(current["result_files"][name])
        receipt_raw = read_bound(PUBLIC_RECEIPT, mode=0o600, maximum=int(current["public_receipt_bytes"]), expected_size=int(current["public_receipt_bytes"]), expected_sha256=str(current["public_receipt_sha256"]))
        receipt = parse_canonical(receipt_raw)
        kernel.validate_public_payload(receipt)
        if receipt["artifact_hashes"]["run_state"] != current["receipt_bound_run_state_sha256"]:
            raise PMO1PhaseARunnerError("terminal receipt state binding differs")
        return 0
    if current["state"] == "FAILED_AFTER_ACCESS":
        retained = current["retained_artifact_bindings"]
        for name in retained["private_files"]:
            _read_retained_private(name, retained["private_files"][name])
        if retained["public_receipt"] is not None:
            binding = retained["public_receipt"]
            path = PUBLIC_RECEIPT if _exists(PUBLIC_RECEIPT) else PUBLIC_PENDING
            read_bound(path, mode=0o600, maximum=int(binding["bytes"]), expected_size=int(binding["bytes"]), expected_sha256=str(binding["sha256"]))
        return 0
    if current["state"] == "OUTCOME_SNAPSHOT_PENDING" and current["state_revision"] == 0:
        fail_after_access(current_raw, current, "STATE_RECOVERY")
        return 0
    if current["state"] == "OUTCOME_SNAPSHOT_PENDING" and current["state_revision"] == 1:
        expected = {"bytes": current["snapshot_bytes"], "mode": "0600", "path": relative_path(FINAL_PATHS[0]), "sha256": current["snapshot_sha256"]}
        try:
            _complete_bound_publication(expected, PENDING_PATHS[0], FINAL_PATHS[0])
        except PMO1PhaseARunnerError:
            fail_after_access(current_raw, current, "SNAPSHOT_COMMIT")
            return 0
        sealed = state_value(_state_base_from(current), "OUTCOMES_SEALED", 0, attempt_consumed=True, snapshot_bytes=current["snapshot_bytes"], snapshot_sha256=current["snapshot_sha256"])
        current_raw = cas_state(current_raw, sealed)
        current = sealed
    if current["state"] == "OUTCOMES_SEALED":
        snapshot_raw = read_bound(FINAL_PATHS[0], mode=0o600, maximum=int(current["snapshot_bytes"]), expected_size=int(current["snapshot_bytes"]), expected_sha256=str(current["snapshot_sha256"]))
        outcomes = outcomes_from_snapshot(snapshot_raw, SOURCE_ATTEMPT_ID)
        feature_raw = read_bound(FEATURE_PANEL, mode=0o600, maximum=33554432, expected_sha256=FEATURE_PANEL_SHA256)
        feature_rows, counters = selective_feature_rows(feature_raw)
        if counters != PROTECTED_COUNTERS:
            raise PMO1PhaseARunnerError("protected access counter differs")
        return materialize_results(current_raw, current, feature_rows, outcomes)
    if current["state"] in {"RESULT_PENDING", "PUBLIC_PENDING"}:
        return advance_publication(current_raw, current)
    raise PMO1PhaseARunnerError("recovery state differs")


def main() -> int:
    existing_raw = None
    existing = None
    validate_public_governance()
    files = implementation_files()
    implementation_review_sha = require_implementation_review(files)
    runtime, runtime_sha = validate_runtime_identity()
    attempt, module_sha, authorization_sha, checked = validate_execution_gates(implementation_review_sha, runtime_sha)
    attest_current_process(runtime)
    authenticate_runtime_tree()
    validate_private_root()
    if _exists(STATE_PATH):
        existing_raw, existing = load_state()
        authenticate_state_next_read_only(existing_raw, existing)
    if existing is not None:
        existing_raw, existing = reconcile_state_next(existing_raw, existing)
    implementation_hashes = {"kernel": KERNEL_SHA256, "runner": files[relative_path(IMPLEMENTATION_PATHS[1])], "runner_script": files[relative_path(IMPLEMENTATION_PATHS[2])], "runner_test": files[relative_path(IMPLEMENTATION_PATHS[4])], "runner_script_test": files[relative_path(IMPLEMENTATION_PATHS[5])], "implementation_review": implementation_review_sha}
    inputs = {"feature_panel": FEATURE_PANEL_SHA256, "source_outcome_snapshot": SOURCE_SNAPSHOT_SHA256}
    base = state_base(attempt, implementation_hashes, inputs, module_sha, authorization_sha, runtime_sha)
    if existing is not None:
        prepared_raw, prepared = existing_raw, existing
        if _state_base_from(prepared) != base:
            if prepared["state"] not in {"COMPLETE", "FAILED_AFTER_ACCESS", "PREPARED"}:
                fail_after_access(prepared_raw, prepared, "RUNTIME_OR_CONTRACT_CHANGE")
            raise PMO1PhaseARunnerError("restart bindings differ")
        if prepared["state"] != "PREPARED":
            try:
                return recover(base)
            except BaseException:
                current_raw, current = load_state()
                if current["state"] not in {"COMPLETE", "FAILED_AFTER_ACCESS", "PREPARED"}:
                    fail_after_access(current_raw, current, "STATE_RECOVERY")
                raise
    else:
        validate_fresh_namespace()
        prepared = state_value(base, "PREPARED", 0)
        prepared_raw = cas_state(None, prepared)
    pending0 = state_value(base, "OUTCOME_SNAPSHOT_PENDING", 0, attempt_consumed=True)
    pending0_raw = cas_state(prepared_raw, pending0)
    try:
        try:
            require_freshness(checked)
        except BaseException:
            fail_after_access(pending0_raw, pending0, "AUTHORIZATION_GATE")
            raise
        snapshot_raw = read_bound(SOURCE_SNAPSHOT, mode=0o600, maximum=SOURCE_SNAPSHOT_BYTES, expected_size=SOURCE_SNAPSHOT_BYTES, expected_sha256=SOURCE_SNAPSHOT_SHA256)
        outcomes = outcomes_from_snapshot(snapshot_raw, SOURCE_ATTEMPT_ID)
        validate_private_root()
        snapshot_pending = PENDING_PATHS[0]
        _write_exclusive(snapshot_pending, snapshot_raw)
        _fsync_parent(snapshot_pending)
        pending1 = state_value(base, "OUTCOME_SNAPSHOT_PENDING", 1, attempt_consumed=True, snapshot_bytes=len(snapshot_raw), snapshot_sha256=sha256(snapshot_raw))
        pending1_raw = cas_state(pending0_raw, pending1)
        publish_no_replace(snapshot_pending, FINAL_PATHS[0], snapshot_raw)
        sealed = state_value(base, "OUTCOMES_SEALED", 0, attempt_consumed=True, snapshot_bytes=len(snapshot_raw), snapshot_sha256=sha256(snapshot_raw))
        sealed_raw = cas_state(pending1_raw, sealed)
        feature_raw = read_bound(FEATURE_PANEL, mode=0o600, maximum=33554432, expected_sha256=FEATURE_PANEL_SHA256)
        feature_rows, counters = selective_feature_rows(feature_raw)
        if counters != PROTECTED_COUNTERS:
            raise PMO1PhaseARunnerError("protected access counter differs")
        return materialize_results(sealed_raw, sealed, feature_rows, outcomes)
    except BaseException:
        if _exists(STATE_PATH):
            current_raw, current = load_state()
            if current["state"] not in {"COMPLETE", "FAILED_AFTER_ACCESS", "PREPARED"}:
                fail_after_access(current_raw, current, "UNKNOWN_POST_ACCESS")
        raise


__all__ = ["ALL_OUTPUT_PATHS", "DESIGN_HASHES", "IMPLEMENTATION_PATHS", "PMO1PhaseARunnerError", "PROTECTED_COUNTERS", "ROOT", "ZERO_AUTHORITY", "attest_current_process", "authenticate_runtime_tree", "authenticate_state_next_read_only", "build_results", "canonical_bytes", "cas_state", "hash_file", "implementation_files", "main", "outcome_snapshot", "parse_canonical", "private_number", "publish_no_replace", "read_bound", "selective_feature_rows", "selective_outcome_rows", "sha256", "state_base", "state_value", "validate_execution_gates", "validate_fresh_namespace", "validate_public_governance", "validate_runtime_identity", "validate_state"]
