"""One bounded authenticated PMO1 feature and mask-only Stage 0 execution."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import macro_pit_admission_v2 as source
from app.fund_policy import pmo1_feature_stage0_v1 as features
from app.fund_policy import pmo1_stage0_execution_v1 as execution


ROOT = Path(__file__).resolve().parents[3]
SOURCE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/macro-pit-source-v1"
PRIVATE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-stage0-v1"
TEMP_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/.pmo1-stage0-v1.tmp"
STATE_PATH = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-stage0-v1.run-state.json"
PUBLIC_RECEIPT = ROOT / "docs/fund/PMO1-stage0-v1-public-receipt-2026-08-11.json"
REVIEW_PATH = ROOT / "docs/fund/PMO1-stage0-v1-implementation-independent-review-2026-08-11.json"
SOURCE_MANIFEST_SHA256 = "f52a8cd1037cf9b74e5a6125cd2c4e0cf6b965ee0e6eccbbcf6d97a9b10e4968"
AUTHORITY_CLOSURE = {
    "forecast_label_access": False, "portfolio_outcome_access": False,
    "calibration": False, "selection": False, "module_admission": False,
    "allocation": False, "deployment": False, "orders": False, "trades": False,
}
EXPECTED_TEST_EVIDENCE = {
    "focused_tests_passed": 38,
    "test_files_sha256": {
        "services/api/tests/test_pmo1_stage0_execution_v1.py": "5911db78cdd7cce49f3edadfb9f5d841a542ef214c7ba9df52e7c4bfdea320fc",
        "services/api/tests/test_run_pmo1_stage0_v1.py": "e98b6f6f76155b523b2a29cd87b0a91544289e9f861751c4476c39441dace75f",
    },
}

BOUND_FILES = {
    "docs/fund/PMO1-stage0-execution-contract-v1-2026-08-11.json": "8d0124083619cd585a7d06dd3629f153ac67cca6bdc673d651dac333741359a8",
    "docs/fund/PMO1-feature-stage0-v1-terminal-independent-review-2026-08-11.json": "2308826b885f3c20de5aadaac2f89aebbbadaf37a921ec8d0649e8dddf37f0cd",
    "docs/fund/PMO1-taxonomy-and-module-contract-v3-final-remediation-2026-08-11.json": "4621ec1972cfac9433c2a1c943f70e80c8fa61c857bf7fb06a22686039099c01",
    "docs/fund/PMO1-taxonomy-and-module-contract-v3-terminal-independent-review-2026-08-11.json": "a4db18b61929080466eb7ec936367eaea9047fadeaa1dbe27e1fb735a9d6068c",
    "docs/fund/macro-pit-archive-materializer-v1-public-receipt-2026-08-11.json": "f21c5d099eb3e06115f8ad87661b5c03d8fece8fbdc09db67340cfaec695ff4e",
    "docs/fund/macro-pit-archive-materializer-v1-implementation-independent-review-2026-08-11.json": "17204d22f19867717895ca1088d7ad463f0fe805cd6372478ac3c33cc9a712d7",
    "docs/fund/macro-pit-feature-admission-v3-implementation-independent-review-2026-08-11.json": "ee2d283a1d1f58543ce0589021efdb6a0a9ebc9e7382b3d59ac24ef8969e36c0",
    "docs/fund/macro-pit-feature-admission-v3-public-terminal-receipt-2026-08-11.json": "aacf45ff3d0de54ad62cdb005cccfab00201874897c053869f4d52f52af46611",
    "docs/fund/macro-pit-feature-admission-v3-terminal-independent-review-2026-08-11.json": "d65aec2ed7fcd452f513336569ed28db4336e7901630003c89ec393394d7dd11",
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/alfred-v4-failure-diagnostic/stage4-alfred-v4-predecessor-provenance-bundle.json": "7b4042a0cd2949a78ad4a41a3aaadb72d3d8aa1a8151369ca49131a62a23c2aa",
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/macro-pit-source-v1/materialization-manifest.json": SOURCE_MANIFEST_SHA256,
    "services/api/app/fund_policy/macro_pit_admission_v2.py": "313b13517940230c34b6a6eb8ab1a49aab08b6ebecf0c3cff0761fec133a73ae",
    "services/api/app/fund_policy/macro_pit_admission_v1.py": "a4ad597b1824516f8ef36f66fde454159be02c164d5fc5b1f74969507ada8139",
    "services/api/app/fund_policy/pmo1_feature_stage0_v1.py": "395da3c79ec21cdd90b1d53646b40b2bd00e9c1f198396ebe0e9c53b31be6bdd",
    "services/api/tests/test_macro_pit_admission_v2.py": "fc09a155cdb8e51470b4dd35fd45e95fa54d8ee4a31d9da67a298fd128823009",
    "services/api/tests/test_pmo1_feature_stage0_v1.py": "5eb51da523434ae278dbb86eb4aabca50543838f736c4d45a959141216e11583",
}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _write_exclusive(path: Path, payload: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def _replace_state(state: dict[str, object]) -> None:
    temporary = STATE_PATH.with_suffix(".json.tmp")
    if temporary.exists():
        temporary.unlink()
    _write_exclusive(temporary, features.canonical_bytes(state))
    os.replace(temporary, STATE_PATH)
    _fsync_directory(STATE_PATH.parent)


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _state_base(files: dict[str, str], review_sha256: str) -> dict[str, object]:
    return {
        "artifact": "PMO1_stage0_v1_run_state",
        "schema_version": "1.0",
        "execution_contract_sha256": BOUND_FILES["docs/fund/PMO1-stage0-execution-contract-v1-2026-08-11.json"],
        "implementation_files": files,
        "implementation_review_sha256": review_sha256,
        "source_manifest_sha256": SOURCE_MANIFEST_SHA256,
    }


def _load_state(files: dict[str, str], review_sha256: str) -> dict[str, object]:
    raw = STATE_PATH.read_bytes()
    state = json.loads(raw)
    if raw != features.canonical_bytes(state) or not isinstance(state, dict):
        raise features.PMO1FeatureError("run state is noncanonical")
    base = _state_base(files, review_sha256)
    phase = state.get("state")
    extras = {
        "started": set(),
        "private_complete": {"private_panel_sha256", "source_evidence_sha256"},
        "public_complete": {"private_panel_sha256", "source_evidence_sha256", "public_receipt_sha256"},
    }
    if phase not in extras or set(state) != set(base) | {"state"} | extras[phase]:
        raise features.PMO1FeatureError("run state schema differs")
    if any(state.get(key) != value for key, value in base.items()):
        raise features.PMO1FeatureError("run state binding differs")
    return state


def implementation_files() -> dict[str, str]:
    paths = (
        "services/api/app/fund_policy/pmo1_stage0_execution_v1.py",
        "services/api/scripts/run_pmo1_stage0_v1.py",
        "services/api/tests/test_pmo1_stage0_execution_v1.py",
        "services/api/tests/test_run_pmo1_stage0_v1.py",
    )
    return {item: file_sha256(ROOT / item) for item in paths}


def require_review(files: dict[str, str]) -> str:
    raw = REVIEW_PATH.read_bytes()
    review = json.loads(raw)
    expected_keys = {
        "artifact", "schema_version", "governing_contract_sha256", "reviewed_files",
        "reviewer", "severity_counts", "findings", "test_evidence", "authority", "verdict",
    }
    if (
        raw != features.canonical_bytes(review) or set(review) != expected_keys
        or review.get("artifact") != "PMO1_stage0_v1_implementation_independent_review"
        or review.get("schema_version") != "1.0"
        or review.get("governing_contract_sha256") != BOUND_FILES["docs/fund/PMO1-stage0-execution-contract-v1-2026-08-11.json"]
        or review.get("reviewed_files") != files or review.get("reviewer") != "independent_codex_reviewer"
        or review.get("severity_counts") != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
        or review.get("findings") != [] or review.get("test_evidence") != EXPECTED_TEST_EVIDENCE
        or review.get("authority") != AUTHORITY_CLOSURE
        or review.get("verdict") != "pass"
    ):
        raise features.PMO1FeatureError("implementation review gate differs")
    return features.sha256(raw)


def authenticated_source() -> tuple[dict[str, str], dict[str, tuple[object, ...]], dict[str, int]]:
    for relative, expected in BOUND_FILES.items():
        if expected is not None and file_sha256(ROOT / relative) != expected:
            raise features.PMO1FeatureError("bound input hash differs")
    manifest_path = SOURCE_ROOT / "materialization-manifest.json"
    manifest_raw = manifest_path.read_bytes()
    manifest = json.loads(manifest_raw)
    if manifest_raw != features.canonical_bytes(manifest):
        raise features.PMO1FeatureError("materialization manifest is noncanonical")
    entries = manifest.get("files")
    if not isinstance(entries, list) or len(entries) != 52:
        raise features.PMO1FeatureError("materialization file universe differs")
    expected_names = {"materialization-manifest.json"}
    authenticated_bytes = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"bytes", "kind", "logical_name", "sha256"}:
            raise features.PMO1FeatureError("materialization entry differs")
        name = entry["logical_name"]
        if name in expected_names:
            raise features.PMO1FeatureError("materialization entry is duplicated")
        path = SOURCE_ROOT / name
        info = os.lstat(path)
        if (
            not isinstance(name, str) or Path(name).name != name
            or not stat.S_ISREG(info.st_mode) or path.is_symlink()
            or info.st_size != entry["bytes"] or file_sha256(path) != entry["sha256"]
        ):
            raise features.PMO1FeatureError("materialized source file differs")
        authenticated_bytes[name] = path.read_bytes()
        if features.sha256(authenticated_bytes[name]) != entry["sha256"]:
            raise features.PMO1FeatureError("authenticated source bytes differ")
        expected_names.add(name)
    if {item.name for item in os.scandir(SOURCE_ROOT)} != expected_names:
        raise features.PMO1FeatureError("materialized source directory differs")
    parser_review = json.loads((ROOT / "docs/fund/macro-pit-feature-admission-v3-implementation-independent-review-2026-08-11.json").read_bytes())
    parser_files = parser_review.get("reviewed_files", {})
    for relative in (
        "services/api/app/fund_policy/macro_pit_admission_v1.py",
        "services/api/app/fund_policy/macro_pit_admission_v2.py",
        "services/api/tests/test_macro_pit_admission_v2.py",
    ):
        if parser_files.get(relative) != file_sha256(ROOT / relative):
            raise features.PMO1FeatureError("parser review transitive binding differs")
    bundle_path = ROOT / source.PRIVATE_BUNDLE_PATH
    plan = source.load_bound_lineage_plan(bundle_path.read_bytes())
    if {item.logical_name for item in plan.bindings} | {item.sidecar_name for item in plan.bindings} != set(authenticated_bytes):
        raise features.PMO1FeatureError("parser plan and materialization differ")
    states, rows = source.consume_lineage(plan, lambda name: authenticated_bytes[name])
    counts = {item: len(rows[item]) for item in sorted(rows)}
    return states, rows, counts


def build_public_receipt(
    private_rows: list[dict[str, object]], source_states: dict[str, str],
    source_counts: dict[str, int], files: dict[str, str], review_sha256: str,
) -> dict[str, object]:
    receipt = execution.stage0_receipt(private_rows)
    receipt.update({
        "artifact": "PMO1_stage0_v1_public_receipt",
        "status": "completed_pending_independent_terminal_review",
        "execution_contract_sha256": BOUND_FILES["docs/fund/PMO1-stage0-execution-contract-v1-2026-08-11.json"],
        "authenticated_source_states": source_states,
        "authenticated_source_interval_row_counts": source_counts,
        "implementation_files": files,
        "implementation_review_sha256": review_sha256,
        "authority": AUTHORITY_CLOSURE,
    })
    return receipt


def _load_private_artifacts(
    state: dict[str, object] | None = None,
) -> tuple[list[dict[str, object]], dict[str, object], str, str]:
    panel_raw = (PRIVATE_ROOT / "feature-panel.json").read_bytes()
    evidence_raw = (PRIVATE_ROOT / "source-evidence.json").read_bytes()
    panel, evidence = json.loads(panel_raw), json.loads(evidence_raw)
    if (
        panel_raw != features.canonical_bytes(panel) or evidence_raw != features.canonical_bytes(evidence)
        or not isinstance(panel, list) or not isinstance(evidence, dict)
        or set(evidence) != {"states", "interval_row_counts"}
    ):
        raise features.PMO1FeatureError("private artifact schema differs")
    execution.stage0_receipt(panel)
    states = evidence["states"]
    counts = evidence["interval_row_counts"]
    if (
        states != {item: "ADMITTED_PIT_SOURCE" for item in features.SERIES}
        or set(counts) != set(features.SERIES)
        or any(not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in counts.values())
    ):
        raise features.PMO1FeatureError("private source evidence differs")
    panel_sha, evidence_sha = features.sha256(panel_raw), features.sha256(evidence_raw)
    if state is not None and (
        state.get("private_panel_sha256") != panel_sha
        or state.get("source_evidence_sha256") != evidence_sha
    ):
        raise features.PMO1FeatureError("private artifact hash differs")
    return panel, evidence, panel_sha, evidence_sha


def _expected_public_bytes(
    files: dict[str, str], review_sha: str, state: dict[str, object] | None = None,
) -> tuple[bytes, str, str]:
    panel, evidence, panel_sha, evidence_sha = _load_private_artifacts(state)
    receipt = build_public_receipt(panel, evidence["states"], evidence["interval_row_counts"], files, review_sha)
    return features.canonical_bytes(receipt), panel_sha, evidence_sha


def _require_reconstructed_private(
    states: dict[str, str], source_rows: dict[str, tuple[object, ...]], counts: dict[str, int],
) -> None:
    normalized = execution.adapt_alfred_rows(states, source_rows)
    expected_panel = features.construct_private_features(normalized)
    expected_evidence = {"states": states, "interval_row_counts": counts}
    if (
        (PRIVATE_ROOT / "feature-panel.json").read_bytes() != features.canonical_bytes(expected_panel)
        or (PRIVATE_ROOT / "source-evidence.json").read_bytes() != features.canonical_bytes(expected_evidence)
    ):
        raise features.PMO1FeatureError("recovered private artifacts differ from authenticated reconstruction")


def _complete_public(files: dict[str, str], review_sha: str, state: dict[str, object]) -> None:
    expected, panel_sha, evidence_sha = _expected_public_bytes(files, review_sha, state if state["state"] != "started" else None)
    if PUBLIC_RECEIPT.exists():
        if PUBLIC_RECEIPT.read_bytes() != expected:
            raise features.PMO1FeatureError("public receipt differs")
    else:
        _write_exclusive(PUBLIC_RECEIPT, expected)
        _fsync_directory(PUBLIC_RECEIPT.parent)
    public_sha = file_sha256(PUBLIC_RECEIPT)
    if state["state"] == "public_complete" and state.get("public_receipt_sha256") != public_sha:
        raise features.PMO1FeatureError("public receipt hash differs")
    _replace_state({
        **_state_base(files, review_sha), "state": "public_complete",
        "private_panel_sha256": panel_sha, "source_evidence_sha256": evidence_sha,
        "public_receipt_sha256": public_sha,
    })


def main() -> None:
    files = implementation_files()
    review_sha = require_review(files)
    if STATE_PATH.exists():
        state = _load_state(files, review_sha)
        if state["state"] == "public_complete":
            if not PRIVATE_ROOT.is_dir() or not PUBLIC_RECEIPT.is_file():
                raise features.PMO1FeatureError("terminal artifact is absent")
            _complete_public(files, review_sha, state)
            return
        if state["state"] == "private_complete":
            if not PRIVATE_ROOT.is_dir():
                raise features.PMO1FeatureError("private artifact is absent")
            _complete_public(files, review_sha, state)
            return
        if PRIVATE_ROOT.is_dir():
            _panel, evidence, _panel_sha, _evidence_sha = _load_private_artifacts()
            expected_states, expected_rows, expected_counts = authenticated_source()
            if evidence != {"states": expected_states, "interval_row_counts": expected_counts}:
                raise features.PMO1FeatureError("recovered source evidence differs")
            _require_reconstructed_private(expected_states, expected_rows, expected_counts)
            panel_sha = file_sha256(PRIVATE_ROOT / "feature-panel.json")
            evidence_sha = file_sha256(PRIVATE_ROOT / "source-evidence.json")
            state = {**_state_base(files, review_sha), "state": "private_complete", "private_panel_sha256": panel_sha, "source_evidence_sha256": evidence_sha}
            _replace_state(state)
            _complete_public(files, review_sha, state)
            return
        if PUBLIC_RECEIPT.exists():
            raise features.PMO1FeatureError("public receipt precedes private completion")
        if TEMP_ROOT.exists():
            shutil.rmtree(TEMP_ROOT)
    elif PRIVATE_ROOT.exists() or PUBLIC_RECEIPT.exists() or TEMP_ROOT.exists():
        raise features.PMO1FeatureError("fresh output namespace required")
    else:
        _write_exclusive(STATE_PATH, features.canonical_bytes({**_state_base(files, review_sha), "state": "started"}))
        _fsync_directory(STATE_PATH.parent)
    states, source_rows, counts = authenticated_source()
    normalized = execution.adapt_alfred_rows(states, source_rows)
    private_rows = features.construct_private_features(normalized)
    receipt = build_public_receipt(private_rows, states, counts, files, review_sha)
    TEMP_ROOT.mkdir(mode=0o700, parents=False)
    _write_exclusive(TEMP_ROOT / "feature-panel.json", features.canonical_bytes(private_rows))
    _write_exclusive(TEMP_ROOT / "source-evidence.json", features.canonical_bytes({"states": states, "interval_row_counts": counts}))
    directory_fd = os.open(TEMP_ROOT, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    os.replace(TEMP_ROOT, PRIVATE_ROOT)
    _fsync_directory(PRIVATE_ROOT.parent)
    panel_sha = file_sha256(PRIVATE_ROOT / "feature-panel.json")
    evidence_sha = file_sha256(PRIVATE_ROOT / "source-evidence.json")
    _replace_state({**_state_base(files, review_sha), "state": "private_complete", "private_panel_sha256": panel_sha, "source_evidence_sha256": evidence_sha})
    _write_exclusive(PUBLIC_RECEIPT, features.canonical_bytes(receipt))
    _fsync_directory(PUBLIC_RECEIPT.parent)
    _replace_state({**_state_base(files, review_sha), "state": "public_complete", "private_panel_sha256": panel_sha, "source_evidence_sha256": evidence_sha, "public_receipt_sha256": file_sha256(PUBLIC_RECEIPT)})


if __name__ == "__main__":
    main()
