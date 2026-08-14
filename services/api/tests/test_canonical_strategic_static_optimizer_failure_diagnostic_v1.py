from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from app.fund_policy import canonical_strategic_private_adapter_v1 as adapter
from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v1 as executor


SCRIPT = Path(__file__).parents[1] / "scripts" / "diagnose_canonical_strategic_static_optimizer_v1.py"
SPEC = importlib.util.spec_from_file_location("diagnose_canonical_strategic_static_optimizer_v1", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
diagnostic = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = diagnostic
SPEC.loader.exec_module(diagnostic)


class Crash(BaseException):
    pass


@dataclass
class Calls:
    replay: int = 0
    private: int = 0


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _write(path: Path, raw: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(mode)


def _fixture(tmp_path: Path, *, fail_stage: str | None = None, exception_type=None, checkpoint=None):
    contract_path, review_path = "gov/contract.json", "gov/review.json"
    contract = _canonical({"artifact": "synthetic_diagnostic_contract"})
    contract_hash = _hash(contract)
    review = _canonical({
        "artifact": "canonical_strategic_static_optimizer_failure_diagnostic_contract_v2_independent_review",
        "findings": [],
        "reviewed_contract": {"path": contract_path, "sha256": contract_hash},
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    })
    _write(tmp_path / contract_path, contract)
    _write(tmp_path / review_path, review)
    implementation_paths = tuple(f"implementation/file-{index}.py" for index in range(5))
    file_hashes = {}
    for index, relative in enumerate(implementation_paths):
        raw = f"synthetic diagnostic implementation {index}\n".encode()
        _write(tmp_path / relative, raw)
        file_hashes[relative] = _hash(raw)
    implementation_review_path = "gov/implementation-review.json"
    implementation_review = _canonical({
        "artifact": "canonical_strategic_static_optimizer_failure_diagnostic_v1_implementation_independent_review",
        "contract_review_sha256": _hash(review),
        "contract_sha256": contract_hash,
        "findings": [],
        "reviewed_files": dict(sorted(file_hashes.items())),
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    })
    _write(tmp_path / implementation_review_path, implementation_review)
    lineage, panel = b"synthetic lineage\n", b"synthetic panel\n"
    _write(tmp_path / "private/lineage", lineage)
    _write(tmp_path / "private/panel", panel)
    config = diagnostic.DiagnosticConfig(
        root=tmp_path,
        governance_bindings={contract_path: contract_hash, review_path: _hash(review)},
        contract_path=contract_path,
        contract_sha256=contract_hash,
        contract_review_path=review_path,
        contract_review_sha256=_hash(review),
        implementation_paths=implementation_paths,
        implementation_review_path=implementation_review_path,
        lineage_path="private/lineage",
        lineage_sha256=_hash(lineage),
        lineage_bytes=len(lineage),
        panel_path="private/panel",
        panel_sha256=_hash(panel),
        panel_bytes=len(panel),
        result_final="public/result.json",
        result_pending="public/result.json.pending",
        state_final="private/state.json",
        state_initial_pending="private/state.json.pending",
        state_next="private/state.json.next",
    )
    calls = Calls()
    records = {}
    exception_type = exception_type or executor.CanonicalStrategicStaticOptimizerExecutorV1Error

    def maybe(stage):
        if fail_stage == stage:
            raise exception_type("private message must never escape")

    def adapt_values(panel_bytes, lineage_bytes):
        calls.private += 1
        maybe("authenticate_panel")
        return "panel"

    def build_manifest(panel_value):
        maybe("build_manifest")
        return {"manifest": True}

    def static_path(panel_value, variant_index, tier):
        calls.replay += 1
        maybe("execute_static_path")
        return {"candidate": f"static__{tier}", "variant": runtime.CANONICAL_VARIANT_IDS[variant_index]}

    def optimizer_paths(panel_value, variant_index):
        calls.replay += 1
        maybe("execute_optimizer_variant_paths")
        return {
            tier: {"candidate": f"optimizer__{tier}", "variant": runtime.CANONICAL_VARIANT_IDS[variant_index]}
            for tier in executor.DESIGN_TIERS
        }

    def validate_path(record, candidate, variant):
        maybe("validate_path_record")

    def validate_ledger(ledger):
        maybe("validate_ledger")

    def serialize(value):
        if value == "parsed":
            maybe("roundtrip_ledger_in_memory")
        else:
            maybe("serialize_ledger_in_memory")
        return b"synthetic in-memory ledger\n"

    def parse(raw):
        maybe("parse_ledger_in_memory")
        return "parsed"

    def summarize(value):
        maybe("completion_summary")
        return ({}, {})

    operations = diagnostic.DiagnosticOperations(
        adapt=adapt_values,
        build_manifest=build_manifest,
        execute_static_path=static_path,
        execute_optimizer_variant_paths=optimizer_paths,
        validate_path_record=validate_path,
        validate_ledger=validate_ledger,
        serialize=serialize,
        parse=parse,
        completion_summary=summarize,
        checkpoint=checkpoint or (lambda _name: None),
    )
    return config, operations, calls


def _recovery_operations(calls: Calls, *, checkpoint=None):
    def forbidden(*_args):
        calls.private += 1
        raise AssertionError("private replay in recovery")

    return diagnostic.DiagnosticOperations(
        adapt=forbidden,
        build_manifest=forbidden,
        execute_static_path=forbidden,
        execute_optimizer_variant_paths=forbidden,
        validate_path_record=forbidden,
        validate_ledger=forbidden,
        serialize=forbidden,
        parse=forbidden,
        completion_summary=forbidden,
        checkpoint=checkpoint or (lambda _name: None),
    )


def _result(config) -> dict:
    return json.loads((config.root / config.result_final).read_bytes())


def test_no_failure_reproduced_and_no_ledger_persistence(tmp_path: Path) -> None:
    config, operations, calls = _fixture(tmp_path)
    state = diagnostic.run(config, operations)
    result = _result(config)
    assert state["state"] == "PUBLIC_COMPLETE"
    assert result["status"] == "no_failure_reproduced"
    assert result["stage"] == "no_failure_reproduced"
    assert result["exception_message_sha256"] is None
    assert not any("ledger" in path.name for path in tmp_path.rglob("*") if path.is_file())
    assert calls.private == 1


@pytest.mark.parametrize(
    "stage,expected_candidate,expected_variant",
    [
        ("authenticate_panel", None, None),
        ("build_manifest", None, None),
        ("execute_static_path", "static__F1_defensive", runtime.CANONICAL_VARIANT_IDS[0]),
        ("execute_optimizer_variant_paths", None, runtime.CANONICAL_VARIANT_IDS[0]),
        ("validate_path_record", "static__F1_defensive", runtime.CANONICAL_VARIANT_IDS[0]),
        ("validate_ledger", None, None),
        ("serialize_ledger_in_memory", None, None),
        ("parse_ledger_in_memory", None, None),
        ("roundtrip_ledger_in_memory", None, None),
        ("completion_summary", None, None),
    ],
)
@pytest.mark.parametrize("exception_type", diagnostic.PERMITTED_EXCEPTION_TYPES)
def test_every_component_stage_and_exception_class_maps_to_exact_completed_result(
    tmp_path: Path, stage: str, expected_candidate: str | None,
    expected_variant: str | None, exception_type,
) -> None:
    config, operations, _ = _fixture(
        tmp_path, fail_stage=stage, exception_type=exception_type
    )
    assert diagnostic.run(config, operations)["state"] == "PUBLIC_COMPLETE"
    result = _result(config)
    assert result["status"] == "diagnostic_completed"
    assert result["stage"] == stage
    assert result["candidate_id"] == expected_candidate
    assert result["variant_id"] == expected_variant
    assert result["exception_class"] == exception_type.__name__
    assert result["exception_message_sha256"] is None
    assert "private message" not in (config.root / config.result_final).read_text()


@pytest.mark.parametrize("stage", diagnostic.COMPONENT_STAGES)
def test_unknown_exception_at_every_stage_maps_to_infrastructure_without_leakage(
    tmp_path: Path, stage: str
) -> None:
    config, operations, _ = _fixture(tmp_path, fail_stage=stage, exception_type=ValueError)
    assert diagnostic.run(config, operations)["state"] == "PUBLIC_FAILED"
    result = _result(config)
    assert result["status"] == "diagnostic_failed"
    assert result["stage"] == "diagnostic_infrastructure"
    assert result["candidate_id"] is result["variant_id"] is None
    assert result["exception_class"] is result["exception_message_sha256"] is None
    assert "private message" not in (config.root / config.result_final).read_text()


@pytest.mark.parametrize(
    "mutation",
    [
        {"status": "diagnostic_failed", "stage": "authenticate_panel"},
        {"status": "no_failure_reproduced", "exception_class": "CanonicalStrategicRuntimeV5Error"},
        {"status": "diagnostic_completed", "stage": "execute_optimizer_variant_paths", "candidate_id": "optimizer__F1_defensive"},
        {"status": "diagnostic_completed", "stage": "build_manifest", "variant_id": runtime.CANONICAL_VARIANT_IDS[0]},
        {"status": "diagnostic_completed", "exception_message_sha256": "0" * 64},
    ],
)
def test_result_matrix_rejects_every_cross_classification(tmp_path: Path, mutation: dict) -> None:
    config, operations, _ = _fixture(tmp_path)
    identities = diagnostic._governance_gate(config)
    base = diagnostic._base(config, identities)
    value = diagnostic._result(
        config,
        base,
        diagnostic._Outcome(
            "diagnostic_completed", "authenticate_panel", exception_class="CanonicalStrategicPrivateAdapterError"
        ),
    )
    value.update(mutation)
    with pytest.raises(diagnostic.CanonicalStrategicStaticOptimizerDiagnosticV1Error):
        diagnostic._validate_result(value, config, base)


@pytest.mark.parametrize(
    "point,terminal",
    [
        ("initial_pending_written", "PUBLIC_FAILED"),
        ("started_published", "PUBLIC_FAILED"),
        ("private_lineage_read", "PUBLIC_FAILED"),
        ("private_panel_read", "PUBLIC_FAILED"),
        ("result_pending_written", "PUBLIC_FAILED"),
        ("state_next_written:RESULT_PENDING", "PUBLIC_COMPLETE"),
        ("state_adopted:RESULT_PENDING", "PUBLIC_COMPLETE"),
        ("result_published", "PUBLIC_COMPLETE"),
        ("state_next_written:PUBLIC_COMPLETE", "PUBLIC_COMPLETE"),
        ("state_adopted:PUBLIC_COMPLETE", "PUBLIC_COMPLETE"),
    ],
)
def test_every_crash_window_recovers_without_private_read_or_replay(
    tmp_path: Path, point: str, terminal: str
) -> None:
    def crash(name):
        if name == point:
            raise Crash

    config, operations, _ = _fixture(
        tmp_path,
        fail_stage="authenticate_panel",
        exception_type=adapter.CanonicalStrategicPrivateAdapterError,
        checkpoint=crash,
    )
    with pytest.raises(Crash):
        diagnostic.run(config, operations)
    recovery_calls = Calls()
    state = diagnostic.run(config, _recovery_operations(recovery_calls))
    assert state["state"] == terminal
    assert recovery_calls.private == 0


def test_started_recovery_always_fails_without_replay(tmp_path: Path) -> None:
    config, operations, _ = _fixture(
        tmp_path, checkpoint=lambda name: (_ for _ in ()).throw(Crash()) if name == "started_published" else None
    )
    with pytest.raises(Crash):
        diagnostic.run(config, operations)
    calls = Calls()
    assert diagnostic.run(config, _recovery_operations(calls))["state"] == "PUBLIC_FAILED"
    assert calls.private == 0


def test_result_pending_reconstructs_missing_corrupt_or_symlink_pending_without_replay(tmp_path: Path) -> None:
    for case in ("missing", "corrupt", "symlink"):
        root = tmp_path / case
        config, operations, _ = _fixture(
            root,
            fail_stage="authenticate_panel",
            exception_type=adapter.CanonicalStrategicPrivateAdapterError,
            checkpoint=lambda name: (_ for _ in ()).throw(Crash()) if name == "state_adopted:RESULT_PENDING" else None,
        )
        with pytest.raises(Crash):
            diagnostic.run(config, operations)
        pending = root / config.result_pending
        if case == "missing":
            pending.unlink()
        elif case == "corrupt":
            _write(pending, b"corrupt\n")
        else:
            pending.unlink()
            target = root / "public/untrusted-result"
            _write(target, b"untrusted\n")
            pending.symlink_to(target)
        calls = Calls()
        assert diagnostic.run(config, _recovery_operations(calls))["state"] == "PUBLIC_COMPLETE"
        assert calls.private == 0


def test_conflicting_final_result_and_invalid_state_next_fail_closed(tmp_path: Path) -> None:
    config, operations, _ = _fixture(
        tmp_path,
        fail_stage="authenticate_panel",
        exception_type=adapter.CanonicalStrategicPrivateAdapterError,
        checkpoint=lambda name: (_ for _ in ()).throw(Crash()) if name == "state_adopted:RESULT_PENDING" else None,
    )
    with pytest.raises(Crash):
        diagnostic.run(config, operations)
    _write(tmp_path / config.result_final, b"conflict\n")
    _write(tmp_path / config.state_next, _canonical({"state": "forged"}))
    calls = Calls()
    with pytest.raises(diagnostic.CanonicalStrategicStaticOptimizerDiagnosticV1Error):
        diagnostic.run(config, _recovery_operations(calls))
    assert not (tmp_path / config.state_next).exists()
    assert calls.private == 0


def test_governance_and_implementation_gate_precedes_private_read(tmp_path: Path) -> None:
    config, operations, calls = _fixture(tmp_path)
    (tmp_path / config.implementation_paths[0]).write_text("changed\n")
    with pytest.raises(diagnostic.CanonicalStrategicStaticOptimizerDiagnosticV1Error):
        diagnostic.run(config, operations)
    assert calls.private == 0
    assert not (tmp_path / config.state_final).exists()


def test_terminal_recovery_is_idempotent_and_cleans_only_exact_residue(tmp_path: Path) -> None:
    config, operations, _ = _fixture(tmp_path)
    terminal = diagnostic.run(config, operations)
    identities = diagnostic._governance_gate(config)
    base = diagnostic._base(config, identities)
    _write(tmp_path / config.result_pending, (tmp_path / config.result_final).read_bytes())
    _write(tmp_path / config.state_initial_pending, _canonical({**base, "state": "STARTED"}))
    calls = Calls()
    assert diagnostic.run(config, _recovery_operations(calls)) == terminal
    assert not (tmp_path / config.result_pending).exists()
    assert not (tmp_path / config.state_initial_pending).exists()
    assert calls.private == 0


def test_terminal_conflicting_residue_is_preserved_and_rejected(tmp_path: Path) -> None:
    config, operations, _ = _fixture(tmp_path)
    diagnostic.run(config, operations)
    _write(tmp_path / config.result_pending, b"conflict\n")
    calls = Calls()
    with pytest.raises(diagnostic.CanonicalStrategicStaticOptimizerDiagnosticV1Error):
        diagnostic.run(config, _recovery_operations(calls))
    assert (tmp_path / config.result_pending).exists()
    assert calls.private == 0


def test_fixed_private_read_order_and_mode_hash_failures_become_infrastructure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, operations, _ = _fixture(tmp_path)
    events = []
    original = diagnostic._read_bytes

    def capture(path, **kwargs):
        if path == tmp_path / config.lineage_path:
            events.append("lineage")
        if path == tmp_path / config.panel_path:
            events.append("panel")
        return original(path, **kwargs)

    monkeypatch.setattr(diagnostic, "_read_bytes", capture)
    diagnostic.run(config, operations)
    assert events == ["lineage", "panel"]

    other = tmp_path / "mode"
    config, operations, calls = _fixture(other)
    (other / config.lineage_path).chmod(0o644)
    assert diagnostic.run(config, operations)["state"] == "PUBLIC_FAILED"
    assert calls.private == 0
