"""One bounded offline freshness-gated PMO1 Stage 0 execution."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import pmo1_feature_stage0_v1 as core
from app.fund_policy import pmo1_feature_stage0_v2 as freshness
from app.fund_policy import pmo1_stage0_execution_v1 as execution
from app.fund_policy import pmo1_stage0_source_v2 as source


ROOT = Path(__file__).resolve().parents[3]
SOURCE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-alfred-successor-replay-v2"
SOURCE_MANIFEST = SOURCE_ROOT / "materialization-manifest.json"
SOURCE_REVIEW = ROOT / "docs/fund/PMO1-ALFRED-successor-replay-v2-terminal-independent-review-2026-08-11.json"
PRIVATE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-stage0-v2"
TEMP_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/.pmo1-stage0-v2.tmp"
STATE_PATH = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-stage0-v2.run-state.json"
PUBLIC_RECEIPT = ROOT / "docs/fund/PMO1-stage0-v2-public-receipt-2026-08-11.json"
PUBLIC_TEMP = ROOT / "docs/fund/.PMO1-stage0-v2-public-receipt-2026-08-11.json.tmp"
REVIEW_PATH = ROOT / "docs/fund/PMO1-stage0-v2-implementation-independent-review-2026-08-11.json"
CONTRACT_PATH = "docs/fund/PMO1-stage0-v2-execution-contract-2026-08-11.json"
CONTRACT_SHA256 = "ce1b1bbfbb0f86b32eba3b3ad58be982826235ff9302c4fa885b7ed7040189f9"
AUTHORITY = {
    "allocation": False, "calibration": False, "deployment": False,
    "forecast_label_access": False, "module_admission": False,
    "orders": False, "portfolio_outcome_access": False,
    "selection": False, "trades": False,
}
BOUND_FILES = {
    CONTRACT_PATH: CONTRACT_SHA256,
    "docs/fund/PMO1-ALFRED-successor-replay-v2-terminal-independent-review-2026-08-11.json": source.TERMINAL_REVIEW_SHA256,
    "docs/fund/PMO1-feature-stage0-v1-terminal-independent-review-2026-08-11.json": "2308826b885f3c20de5aadaac2f89aebbbadaf37a921ec8d0649e8dddf37f0cd",
    "docs/fund/PMO1-stage0-module-research-admission-owner-acceptance-v1-2026-08-11.json": "3cb9a87e8fc1d1d7b3e349aa5c9a34f5922cb871967eeea2baa24968860430c9",
    "docs/fund/PMO1-stage0-source-and-freshness-v2-implementation-independent-review-2026-08-11.json": "f32e4bb592f8978608eb18c5dcd4b2eb10fdc673f2ad4a9ee0b6fd5335e60f30",
    "docs/fund/PMO1-stage0-v1-evidence-supersession-2026-08-11.json": "1590bd312417b64b25ef9a3acecb0c8dadb78a518d27234dc48b9834c0a67c2e",
}
IMPLEMENTATION_PATHS = (
    "services/api/app/fund_policy/pmo1_alfred_snapshot_v1.py",
    "services/api/app/fund_policy/pmo1_feature_stage0_v1.py",
    "services/api/app/fund_policy/pmo1_feature_stage0_v2.py",
    "services/api/app/fund_policy/pmo1_stage0_execution_v1.py",
    "services/api/app/fund_policy/pmo1_stage0_source_v2.py",
    "services/api/scripts/run_pmo1_stage0_v2.py",
    "services/api/tests/test_pmo1_feature_stage0_v2.py",
    "services/api/tests/test_pmo1_stage0_execution_v1.py",
    "services/api/tests/test_pmo1_stage0_source_v2.py",
    "services/api/tests/test_run_pmo1_stage0_v2.py",
)
EXPECTED_TEST_EVIDENCE = {"focused_tests_passed": 40, "independently_reproduced": True}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def implementation_files() -> dict[str, str]:
    return {path: file_sha256(ROOT / path) for path in IMPLEMENTATION_PATHS}


def _write_exclusive(path: Path, payload: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _state_base(files: dict[str, str], review_sha256: str) -> dict[str, object]:
    return {
        "artifact": "PMO1_stage0_v2_run_state",
        "governing_contract_sha256": CONTRACT_SHA256,
        "implementation_files": files,
        "implementation_review_sha256": review_sha256,
    }


def _replace_state(state: dict[str, object]) -> None:
    temporary = STATE_PATH.with_suffix(".json.tmp")
    payload = core.canonical_bytes(state)
    if temporary.exists():
        if temporary.read_bytes() != payload:
            temporary.unlink()
    if not temporary.exists():
        _write_exclusive(temporary, payload)
    os.replace(temporary, STATE_PATH)
    _fsync_directory(STATE_PATH.parent)


def _load_state(files: dict[str, str], review_sha256: str) -> dict[str, object]:
    raw = STATE_PATH.read_bytes()
    state = json.loads(raw)
    base = _state_base(files, review_sha256)
    extras = {
        "started": set(),
        "private_complete": {"private_feature_panel_sha256", "private_source_evidence_sha256"},
        "public_complete": {
            "private_feature_panel_sha256", "private_source_evidence_sha256",
            "public_receipt_sha256",
        },
    }
    phase = state.get("state") if isinstance(state, dict) else None
    if (
        raw != core.canonical_bytes(state) or phase not in extras
        or set(state) != set(base) | {"state"} | extras[phase]
        or any(state.get(key) != value for key, value in base.items())
    ):
        raise core.PMO1FeatureError("run state differs")
    return state


def require_review(files: dict[str, str]) -> str:
    raw = REVIEW_PATH.read_bytes()
    review = json.loads(raw)
    expected = {
        "artifact", "authority", "findings", "governing_contract_sha256",
        "reviewed_files", "reviewer", "schema_version", "severity_counts",
        "test_evidence", "verdict",
    }
    if (
        raw != core.canonical_bytes(review) or set(review) != expected
        or review.get("artifact") != "PMO1_stage0_v2_implementation_independent_review"
        or review.get("authority") != AUTHORITY or review.get("findings") != []
        or review.get("governing_contract_sha256") != CONTRACT_SHA256
        or review.get("reviewed_files") != files
        or review.get("reviewer") != "independent_codex_reviewer_popper"
        or review.get("schema_version") != "1.0"
        or review.get("severity_counts") != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
        or review.get("test_evidence") != EXPECTED_TEST_EVIDENCE
        or review.get("verdict") != "pass_for_one_bounded_offline_stage0_run"
    ):
        raise core.PMO1FeatureError("implementation review gate differs")
    return core.sha256(raw)


def validate_bound_files() -> None:
    for relative, expected in BOUND_FILES.items():
        if file_sha256(ROOT / relative) != expected:
            raise core.PMO1FeatureError("bound governance input differs")


def build_public_receipt(
    private_rows: list[dict[str, object]], source_counts: dict[str, int],
    files: dict[str, str], review_sha256: str,
) -> dict[str, object]:
    receipt = execution.stage0_receipt(private_rows)
    receipt.update({
        "artifact": "PMO1_stage0_v2_public_receipt",
        "authority": AUTHORITY,
        "authenticated_source_manifest_sha256": source.PRIVATE_MANIFEST_SHA256,
        "authenticated_source_terminal_review_sha256": source.TERMINAL_REVIEW_SHA256,
        "governing_contract_sha256": CONTRACT_SHA256,
        "implementation_files": files,
        "implementation_review_sha256": review_sha256,
        "normalized_nonmissing_interval_row_counts": source_counts,
        "owner_rejected_modules": sorted(freshness.OWNER_REJECTED_MODULES),
        "status": "completed_pending_independent_terminal_review_and_new_owner_admission",
    })
    return receipt


def _source_evidence(rows: tuple[core.VintageRow, ...]) -> dict[str, object]:
    counts = {series_id: sum(row.series_id == series_id for row in rows) for series_id in core.SERIES}
    return {
        "manifest_sha256": source.PRIVATE_MANIFEST_SHA256,
        "normalized_nonmissing_interval_row_counts": counts,
        "terminal_review_sha256": source.TERMINAL_REVIEW_SHA256,
    }


def _load_private(root: Path, state: dict[str, object] | None = None):
    try:
        if root.is_symlink() or root.stat().st_mode & 0o777 != 0o700:
            raise core.PMO1FeatureError("private directory mode differs")
        panel_path, evidence_path = root / "feature-panel.json", root / "source-evidence.json"
        if any(path.is_symlink() or path.stat().st_mode & 0o777 != 0o600 for path in (panel_path, evidence_path)):
            raise core.PMO1FeatureError("private file mode differs")
        panel_raw, evidence_raw = panel_path.read_bytes(), evidence_path.read_bytes()
        panel, evidence = json.loads(panel_raw), json.loads(evidence_raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise core.PMO1FeatureError("private artifact differs") from exc
    if (
        panel_raw != core.canonical_bytes(panel) or evidence_raw != core.canonical_bytes(evidence)
        or not isinstance(panel, list) or not isinstance(evidence, dict)
        or set(evidence) != {
            "manifest_sha256", "normalized_nonmissing_interval_row_counts",
            "terminal_review_sha256",
        }
        or evidence["manifest_sha256"] != source.PRIVATE_MANIFEST_SHA256
        or evidence["terminal_review_sha256"] != source.TERMINAL_REVIEW_SHA256
        or set(evidence["normalized_nonmissing_interval_row_counts"]) != set(core.SERIES)
        or any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0
            for value in evidence["normalized_nonmissing_interval_row_counts"].values()
        )
    ):
        raise core.PMO1FeatureError("private artifact differs")
    execution.stage0_receipt(panel)
    credit = [item for item in panel if item["module_id"] == "M_credit_HYOAS"]
    if any(item["status"] != "ABSTAIN" or any(
        item[key] is not None for key in ("reference_period", "value", "component_identity_hash")
    ) for item in credit):
        raise core.PMO1FeatureError("owner-rejected credit payload differs")
    panel_sha, evidence_sha = core.sha256(panel_raw), core.sha256(evidence_raw)
    if state is not None and (
        state.get("private_feature_panel_sha256") != panel_sha
        or state.get("private_source_evidence_sha256") != evidence_sha
    ):
        raise core.PMO1FeatureError("private artifact hash differs")
    return panel, evidence, panel_sha, evidence_sha


def _discard_unpublished_private_temp() -> None:
    if TEMP_ROOT.is_symlink() or not TEMP_ROOT.is_dir() or TEMP_ROOT.stat().st_mode & 0o777 != 0o700:
        raise core.PMO1FeatureError("unpublished private temporary identity differs")
    allowed = {"feature-panel.json", "source-evidence.json"}
    entries = list(TEMP_ROOT.iterdir())
    if any(
        item.name not in allowed or item.is_symlink() or not item.is_file()
        or item.stat().st_mode & 0o777 != 0o600
        for item in entries
    ):
        raise core.PMO1FeatureError("unpublished private temporary contents differ")
    for item in entries:
        item.unlink()
    TEMP_ROOT.rmdir()
    _fsync_directory(TEMP_ROOT.parent)


def _discard_unpublished_public_temp() -> None:
    if (
        PUBLIC_TEMP.is_symlink() or not PUBLIC_TEMP.is_file()
        or PUBLIC_TEMP.stat().st_mode & 0o777 != 0o600
    ):
        raise core.PMO1FeatureError("unpublished public temporary identity differs")
    PUBLIC_TEMP.unlink()
    _fsync_directory(PUBLIC_TEMP.parent)


def _write_private_temp(rows: tuple[core.VintageRow, ...]) -> None:
    private_rows = freshness.construct_private_features(rows)
    TEMP_ROOT.mkdir(mode=0o700, parents=False)
    _write_exclusive(TEMP_ROOT / "feature-panel.json", core.canonical_bytes(private_rows))
    _write_exclusive(TEMP_ROOT / "source-evidence.json", core.canonical_bytes(_source_evidence(rows)))
    _fsync_directory(TEMP_ROOT)
    _require_reconstruction(TEMP_ROOT, rows)


def _require_reconstruction(root: Path, rows: tuple[core.VintageRow, ...]) -> None:
    panel, evidence, _panel_sha, _evidence_sha = _load_private(root)
    if (
        core.canonical_bytes(panel) != core.canonical_bytes(freshness.construct_private_features(rows))
        or evidence != _source_evidence(rows)
    ):
        raise core.PMO1FeatureError("private reconstruction differs")


def _publish(
    state: dict[str, object], files: dict[str, str], review_sha: str,
) -> None:
    panel, evidence, panel_sha, evidence_sha = _load_private(PRIVATE_ROOT, state)
    expected = core.canonical_bytes(build_public_receipt(
        panel, evidence["normalized_nonmissing_interval_row_counts"], files, review_sha,
    ))
    if PUBLIC_RECEIPT.exists():
        if PUBLIC_RECEIPT.read_bytes() != expected:
            raise core.PMO1FeatureError("public receipt differs")
    else:
        if PUBLIC_TEMP.exists():
            if PUBLIC_TEMP.read_bytes() != expected:
                _discard_unpublished_public_temp()
        if not PUBLIC_TEMP.exists():
            _write_exclusive(PUBLIC_TEMP, expected)
        os.replace(PUBLIC_TEMP, PUBLIC_RECEIPT)
        _fsync_directory(PUBLIC_RECEIPT.parent)
    _replace_state({
        **_state_base(files, review_sha), "state": "public_complete",
        "private_feature_panel_sha256": panel_sha,
        "private_source_evidence_sha256": evidence_sha,
        "public_receipt_sha256": file_sha256(PUBLIC_RECEIPT),
    })


def main() -> None:
    files = implementation_files()
    review_sha = require_review(files)
    validate_bound_files()
    if STATE_PATH.exists():
        state = _load_state(files, review_sha)
        if state["state"] == "public_complete":
            panel, evidence, _panel_sha, _evidence_sha = _load_private(PRIVATE_ROOT, state)
            expected = core.canonical_bytes(build_public_receipt(
                panel, evidence["normalized_nonmissing_interval_row_counts"], files, review_sha,
            ))
            if PUBLIC_RECEIPT.read_bytes() != expected or file_sha256(PUBLIC_RECEIPT) != state["public_receipt_sha256"]:
                raise core.PMO1FeatureError("terminal public receipt differs")
            return
        if state["state"] == "private_complete":
            _publish(state, files, review_sha)
            return
        if PUBLIC_RECEIPT.exists() or PUBLIC_TEMP.exists() or (PRIVATE_ROOT.exists() and TEMP_ROOT.exists()):
            raise core.PMO1FeatureError("started-state artifact topology differs")
    elif any(path.exists() for path in (PRIVATE_ROOT, TEMP_ROOT, PUBLIC_RECEIPT, PUBLIC_TEMP)):
        raise core.PMO1FeatureError("fresh output namespace required")
    else:
        state = {**_state_base(files, review_sha), "state": "started"}
        _write_exclusive(STATE_PATH, core.canonical_bytes(state))
        _fsync_directory(STATE_PATH.parent)

    rows = source.load_production_rows(SOURCE_ROOT, SOURCE_MANIFEST, SOURCE_REVIEW)
    if PRIVATE_ROOT.exists():
        _require_reconstruction(PRIVATE_ROOT, rows)
    else:
        if TEMP_ROOT.exists():
            try:
                _require_reconstruction(TEMP_ROOT, rows)
            except core.PMO1FeatureError:
                _discard_unpublished_private_temp()
        if not TEMP_ROOT.exists():
            _write_private_temp(rows)
        os.replace(TEMP_ROOT, PRIVATE_ROOT)
        _fsync_directory(PRIVATE_ROOT.parent)
        _require_reconstruction(PRIVATE_ROOT, rows)
    _panel, _evidence, panel_sha, evidence_sha = _load_private(PRIVATE_ROOT)
    state = {
        **_state_base(files, review_sha), "state": "private_complete",
        "private_feature_panel_sha256": panel_sha,
        "private_source_evidence_sha256": evidence_sha,
    }
    _replace_state(state)
    _publish(state, files, review_sha)


if __name__ == "__main__":
    main()
