"""Run one governed value-blind PMO1 feature lexical diagnostic."""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import pmo1_phase_a_feature_lexical_diagnostic_v2 as diagnostic


ROOT = Path(__file__).resolve().parents[3]
OWNER_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
PRIVATE_ROOT = OWNER_ROOT / "pmo1-phase-a-v2-feature-lexical-diagnostic-v2"
FEATURE_PANEL = OWNER_ROOT / "pmo1-stage0-v2/feature-panel.json"
STATE = OWNER_ROOT / "pmo1-phase-a-v2.run-state.json"
SNAPSHOT = OWNER_ROOT / "pmo1-phase-a-v2/sealed-outcome-snapshot.json"
MARKER = PRIVATE_ROOT / "authority-consumed.json"
TERMINAL = PRIVATE_ROOT / "terminal-report.json"
PUBLIC = ROOT / "docs/fund/PMO1-phase-A-v2-feature-lexical-diagnostic-v2-public-receipt-2026-08-12.json"
PUBLIC_PENDING = ROOT / "docs/fund/.PMO1-phase-A-v2-feature-lexical-diagnostic-v2-public-receipt-2026-08-12.json.pending"
REQUEST = ROOT / "docs/fund/PMO1-phase-A-v2-feature-lexical-diagnostic-v2-owner-decision-request-2026-08-12.json"
REQUEST_REVIEW = ROOT / "docs/fund/PMO1-phase-A-v2-feature-lexical-diagnostic-v2-owner-decision-request-independent-review-2026-08-12.json"
ACCEPTANCE = ROOT / "docs/fund/PMO1-phase-A-v2-feature-lexical-diagnostic-v2-owner-acceptance-2026-08-12.json"
IMPLEMENTATION_REVIEW = ROOT / "docs/fund/PMO1-phase-A-v2-feature-lexical-diagnostic-v2-implementation-independent-review-2026-08-12.json"
RUNTIME_IDENTITY = ROOT / "docs/fund/PMO1-phase-A-runtime-identity-v3-public-receipt-2026-08-12.json"
RUNTIME_REVIEW = ROOT / "docs/fund/PMO1-phase-A-runtime-identity-v3-terminal-independent-review-2026-08-12.json"

REQUEST_SHA = "551bd18ff6f07329080cf0c8cc5d585ff80ddf56e4f0dd19d95978c288e939b2"
REQUEST_REVIEW_SHA = "786205afb0d9cb3c12fb2f611147e0b88ef783c23f02d2ec704147be5f4e546b"
ACCEPTANCE_SHA = "0bc3e38f46f57968f429ce5607cb3dfbbc673650afa16126b3117121efb728be"
RUNTIME_IDENTITY_SHA = "87a5c5fcbbb9993f8b98dd1d2b40f1327f4a7cbe80e69b2d17900a1389ae7748"
RUNTIME_REVIEW_SHA = "b22999ab062e1169d438e7db16efe59aa3577c150fac4e1b65f955da1d2785a0"
FEATURE_SHA = "cecd86ff2349cf8d0911a7edda815a25c0767fc264677d016aa358f5c7721de2"
STATE_SHA = "568df20b54c23c1b4d6732cf28c2c58c28220451b40db55761b92180a1fe285f"
SNAPSHOT_SHA = "d5b6736f2871b83576d98cc38d2e8575ddadc6603d5ad9689861382294ec1952"
RUN_ID = "pilot-project_owner-pmo1-phase-a-v2-feature-lexical-diagnostic-v2-001"
IMPLEMENTATION_FILES = (
    "services/api/app/fund_policy/pmo1_phase_a_feature_lexical_diagnostic_v2.py",
    "services/api/scripts/diagnose_pmo1_phase_a_feature_lexical_v2.py",
    "services/api/tests/test_pmo1_phase_a_feature_lexical_diagnostic_v2.py",
    "services/api/tests/test_diagnose_pmo1_phase_a_feature_lexical_v2.py",
)
AUTHORITY = {
    "allocation": False, "automatic_portfolio_use": False, "calibration": False,
    "deployment": False, "diagnostic_completed": True, "historical_phase_A_execution": False,
    "orders": False, "outcome_access": False, "phase_B": False, "phase_C": False,
    "retry_v1_or_v2": False, "selection": False, "successor_execution": False,
    "trades": False,
}


def _hash_file(path: Path, mode: int = 0o644, maximum: int = 33_554_432) -> str:
    raw = diagnostic.read_bound(path, mode=mode, maximum=maximum, expected_sha256=_unchecked_hash(path, mode, maximum))
    return diagnostic.sha256(raw)


def _unchecked_hash(path: Path, mode: int, maximum: int) -> str:
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != mode or info.st_nlink != 1 or info.st_size > maximum:
            raise diagnostic.PMO1FeatureLexicalDiagnosticError("governance file identity differs")
        digest = __import__("hashlib").sha256()
        while chunk := os.read(descriptor, 1_048_576):
            digest.update(chunk)
        return digest.hexdigest()
    finally:
        os.close(descriptor)


def implementation_hashes() -> dict[str, str]:
    return {name: _hash_file(ROOT / name) for name in IMPLEMENTATION_FILES}


def validate_governance() -> str:
    fixed = ((REQUEST, REQUEST_SHA), (REQUEST_REVIEW, REQUEST_REVIEW_SHA), (ACCEPTANCE, ACCEPTANCE_SHA), (RUNTIME_IDENTITY, RUNTIME_IDENTITY_SHA), (RUNTIME_REVIEW, RUNTIME_REVIEW_SHA))
    for path, expected in fixed:
        diagnostic.read_bound(path, mode=0o644, maximum=33_554_432, expected_sha256=expected)
    raw = diagnostic.read_bound(IMPLEMENTATION_REVIEW, mode=0o644, maximum=33_554_432, expected_sha256=_unchecked_hash(IMPLEMENTATION_REVIEW, 0o644, 33_554_432))
    try:
        review = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise diagnostic.PMO1FeatureLexicalDiagnosticError("implementation review differs") from exc
    expected_keys = {"artifact", "authority", "findings", "reviewed_bindings", "reviewed_files", "reviewer", "schema_version", "severity_counts", "test_evidence", "verdict"}
    if raw != diagnostic.canonical_bytes(review) or set(review) != expected_keys or review["artifact"] != "PMO1_phase_A_v2_feature_lexical_diagnostic_v2_implementation_independent_review" or review["findings"] != [] or review["reviewed_files"] != implementation_hashes() or review["reviewed_bindings"] != {"owner_acceptance_sha256": ACCEPTANCE_SHA, "request_review_sha256": REQUEST_REVIEW_SHA, "request_sha256": REQUEST_SHA, "runtime_identity_sha256": RUNTIME_IDENTITY_SHA, "runtime_review_sha256": RUNTIME_REVIEW_SHA} or review["severity_counts"] != {"P0": 0, "P1": 0, "P2": 0, "P3": 0} or review["test_evidence"] != {"focused_tests_passed": 34, "independently_reproduced": True} or review["verdict"] != "pass_for_exactly_one_dormant_conditional_value_blind_diagnostic" or review["authority"] != "implementation_review_only_no_diagnostic_private_data_or_investment_actions":
        raise diagnostic.PMO1FeatureLexicalDiagnosticError("implementation review gate differs")
    return diagnostic.sha256(raw)


def _validate_root() -> int:
    descriptor = os.open(PRIVATE_ROOT, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        info, path_info = os.fstat(descriptor), os.lstat(PRIVATE_ROOT)
        identity = lambda value: (value.st_dev, value.st_ino, stat.S_IMODE(value.st_mode), value.st_nlink)
        if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700 or info.st_nlink < 2 or identity(info) != identity(path_info):
            raise diagnostic.PMO1FeatureLexicalDiagnosticError("private root differs")
        if os.listdir(descriptor):
            raise diagnostic.PMO1FeatureLexicalDiagnosticError("private root is not fresh")
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


def _exclusive_at(root_descriptor: int, name: str, raw: bytes) -> None:
    descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600, dir_fd=root_descriptor)
    try:
        offset = 0
        while offset < len(raw):
            written = os.write(descriptor, raw[offset:])
            if written <= 0:
                raise diagnostic.PMO1FeatureLexicalDiagnosticError("durable write made no progress")
            offset += written
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    os.fsync(root_descriptor)


def _exclusive(path: Path, raw: bytes) -> None:
    directory = os.open(path.parent, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        _exclusive_at(directory, path.name, raw)
    finally:
        os.close(directory)


def _read_at(root_descriptor: int, name: str, maximum: int = 32_768) -> bytes:
    descriptor = os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=root_descriptor)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size > maximum:
            raise diagnostic.PMO1FeatureLexicalDiagnosticError("private artifact identity differs")
        raw = bytearray()
        while chunk := os.read(descriptor, min(4096, maximum + 1 - len(raw))):
            raw.extend(chunk)
            if len(raw) > maximum:
                raise diagnostic.PMO1FeatureLexicalDiagnosticError("private artifact exceeds limit")
        return bytes(raw)
    finally:
        os.close(descriptor)


def _zero_aggregate() -> dict[str, object]:
    return {"array_object_count": 0, "objects_matching_current_contract": 0, "objects_not_matching_current_contract": 0, "per_fixed_field_token_type_counts": {field: {token: 0 for token in diagnostic.TOKEN_TYPES} for field in diagnostic.FIELDS}, "per_invariant_pass_and_fail_counts": {name: {"fail": 0, "pass": 0} for name in diagnostic.PREDICATES}, "punctuation_class_counts": {name: 0 for name in diagnostic.PUNCTUATION_CLASSES}}


def _publish_public(report_raw: bytes) -> None:
    _exclusive(PUBLIC_PENDING, report_raw)
    os.link(PUBLIC_PENDING, PUBLIC)
    os.unlink(PUBLIC_PENDING)
    parent = os.open(PUBLIC.parent, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


def _report(aggregate: dict[str, object], marker_sha: str, state_pre: str, state_post: str | None, snapshot_pre: str, snapshot_post: str | None, status: str) -> dict[str, object]:
    return {"aggregate_diagnostic": aggregate, "artifact": "PMO1_phase_A_v2_feature_lexical_diagnostic_v2_terminal_report", "authority": AUTHORITY, "authority_marker_sha256": marker_sha, "feature_panel_sha256": FEATURE_SHA, "owner_profile_id": "pilot_project_owner_personal_fund", "run_id": RUN_ID, "sealed_snapshot_post_sha256": snapshot_post, "sealed_snapshot_pre_sha256": snapshot_pre, "status": status, "terminal_state_post_sha256": state_post, "terminal_state_pre_sha256": state_pre}


def _snapshot_identity() -> tuple[int, int, int, int, int, int, int]:
    info = os.lstat(SNAPSHOT)
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size != 156_136:
        raise diagnostic.PMO1FeatureLexicalDiagnosticError("sealed snapshot metadata differs")
    return (info.st_dev, info.st_ino, stat.S_IMODE(info.st_mode), info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _authenticate_active_runtime() -> None:
    expected = ROOT / "services/api/.fund-runtime/cpython-3.13.12/bin/python3.13"
    if Path(sys.executable).absolute() != expected:
        raise diagnostic.PMO1FeatureLexicalDiagnosticError("active runtime path differs")
    if not (sys.flags.dont_write_bytecode == 1 and sys.flags.isolated == 1 and sys.flags.no_site == 1 and sys.flags.ignore_environment == 1):
        raise diagnostic.PMO1FeatureLexicalDiagnosticError("active runtime isolation differs")
    diagnostic.read_bound(expected, mode=0o755, maximum=50_264, expected_sha256="acb9914e9834d6b97c2883689da32bc33fa0820c48d704193001671f2abb52b6")


def run() -> dict[str, object]:
    def timeout_handler(_signum, _frame):
        raise diagnostic.PMO1FeatureLexicalDiagnosticError("diagnostic timeout")
    previous_handler = signal.signal(signal.SIGALRM, timeout_handler)
    try:
        return _run_once()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, previous_handler)


def _run_once() -> dict[str, object]:
    implementation_review_sha = validate_governance()
    _authenticate_active_runtime()
    root_descriptor = _validate_root()
    try:
        state_pre = diagnostic.sha256(diagnostic.read_bound(STATE, mode=0o600, maximum=33_554_432, expected_sha256=STATE_SHA))
        snapshot_identity_pre = _snapshot_identity()
        snapshot_pre = SNAPSHOT_SHA
        marker = {"artifact": "PMO1_phase_A_v2_feature_lexical_diagnostic_v2_authority_marker", "implementation_review_sha256": implementation_review_sha, "owner_acceptance_sha256": ACCEPTANCE_SHA, "owner_profile_id": "pilot_project_owner_personal_fund", "request_review_sha256": REQUEST_REVIEW_SHA, "request_sha256": REQUEST_SHA, "run_id": RUN_ID, "status": "CONSUMED_NO_RETRY"}
        marker_raw = diagnostic.canonical_bytes(marker)
        try:
            _exclusive_at(root_descriptor, MARKER.name, marker_raw)
        except FileExistsError as exc:
            signal.setitimer(signal.ITIMER_REAL, 0.0)
            raise diagnostic.PMO1FeatureLexicalDiagnosticError("diagnostic authority is already owned or consumed") from exc
        except BaseException as exc:
            signal.setitimer(signal.ITIMER_REAL, 0.0)
            try:
                partial_marker = _read_at(root_descriptor, MARKER.name)
            except (FileNotFoundError, diagnostic.PMO1FeatureLexicalDiagnosticError):
                raise diagnostic.PMO1FeatureLexicalDiagnosticError("authority marker was not durably consumed") from exc
            failure_raw = diagnostic.canonical_bytes(_report(_zero_aggregate(), diagnostic.sha256(partial_marker), state_pre, None, snapshot_pre, None, "FAILED_AFTER_AUTHORITY_CONSUMPTION"))
            _exclusive_at(root_descriptor, TERMINAL.name, failure_raw)
            _publish_public(failure_raw)
            raise diagnostic.PMO1FeatureLexicalDiagnosticError("authority marker persistence failed terminally") from exc
        aggregate = _zero_aggregate()
        analysis_passed = False
        preservation_passed = False
        state_post = None
        snapshot_post = None
        try:
            signal.setitimer(signal.ITIMER_REAL, 30.0)
            try:
                feature_raw = diagnostic.read_bound(FEATURE_PANEL, mode=0o600, maximum=33_554_432, expected_sha256=FEATURE_SHA)
                aggregate = diagnostic.diagnose(feature_raw)
                diagnostic.validate_aggregate(aggregate)
                analysis_passed = True
            except BaseException:
                pass
            try:
                state_post = diagnostic.sha256(diagnostic.read_bound(STATE, mode=0o600, maximum=33_554_432, expected_sha256=STATE_SHA))
                if _snapshot_identity() != snapshot_identity_pre:
                    raise diagnostic.PMO1FeatureLexicalDiagnosticError("sealed snapshot identity changed")
                snapshot_post = SNAPSHOT_SHA
                preservation_passed = True
            except BaseException:
                state_post = None
                snapshot_post = None
        except BaseException:
            analysis_passed = False
            preservation_passed = False
            state_post = None
            snapshot_post = None
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0.0)
        status = "COMPLETED" if analysis_passed and preservation_passed else "FAILED_AFTER_AUTHORITY_CONSUMPTION"
        report = _report(aggregate if analysis_passed else _zero_aggregate(), diagnostic.sha256(marker_raw), state_pre, state_post, snapshot_pre, snapshot_post, status)
        report_raw = diagnostic.canonical_bytes(report)
        if len(report_raw) > 32_768:
            raise diagnostic.PMO1FeatureLexicalDiagnosticError("public output exceeds limit")
        _exclusive_at(root_descriptor, TERMINAL.name, report_raw)
    finally:
        os.close(root_descriptor)
    _publish_public(report_raw)
    if status != "COMPLETED":
        raise diagnostic.PMO1FeatureLexicalDiagnosticError("diagnostic failed after authority consumption")
    return report


if __name__ == "__main__":
    run()
