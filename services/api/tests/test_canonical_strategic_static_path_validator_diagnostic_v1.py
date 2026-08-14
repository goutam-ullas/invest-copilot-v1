from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v1 as executor


SCRIPT = Path(__file__).parents[1] / "scripts" / "diagnose_canonical_strategic_static_path_validator_v1.py"
SPEC = importlib.util.spec_from_file_location("diagnose_canonical_strategic_static_path_validator_v1", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
diagnostic = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = diagnostic
SPEC.loader.exec_module(diagnostic)


class Crash(BaseException):
    pass


@dataclass
class Calls:
    adapt: int = 0
    execute: int = 0
    optimizer: int = 0


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _write(path: Path, raw: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(mode)


def _valid_record() -> dict:
    return {
        "candidate_id": diagnostic.CANDIDATE_ID,
        "completed_origin_count": 1,
        "failure_origin": executor.ORIGINS[1],
        "failure_reason": "static_per_rebalance_turnover_breach",
        "feasible_candidates": None,
        "fund_returns": ["0.000000000000"],
        "kind": "static_anchor",
        "objectives": None,
        "target_weight_units": None,
        "target_weights": [["0.250000000000", "0.300000000000", "0.150000000000", "0.100000000000", "0.050000000000", "0.150000000000"]],
        "tier": "F1_defensive",
        "trading_costs": ["0.000000000000"],
        "turnovers": ["0.000000000000"],
        "variant_id": diagnostic.VARIANT_ID,
    }


def _fixture(tmp_path: Path, *, record=None, execute_error: Exception | None = None, checkpoint=None):
    contract_path, review_path = "gov/contract.json", "gov/review.json"
    contract = _canonical({"artifact": "synthetic_validator_contract"})
    contract_hash = _hash(contract)
    review = _canonical({
        "artifact": "canonical_strategic_static_path_validator_diagnostic_contract_v2_independent_review",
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
        raw = f"synthetic validator implementation {index}\n".encode()
        _write(tmp_path / relative, raw)
        file_hashes[relative] = _hash(raw)
    implementation_review_path = "gov/implementation-review.json"
    implementation_review = _canonical({
        "artifact": "canonical_strategic_static_path_validator_diagnostic_v1_implementation_independent_review",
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

    def adapt(panel_bytes, lineage_bytes):
        calls.adapt += 1
        return "adapted"

    def execute(panel_value, variant_index, tier):
        calls.execute += 1
        assert variant_index == 0 and tier == "F1_defensive"
        if execute_error is not None:
            raise execute_error
        return copy.deepcopy(record if record is not None else _valid_record())

    operations = diagnostic.DiagnosticOperations(
        adapt=adapt,
        execute_static_path=execute,
        checkpoint=checkpoint or (lambda _name: None),
    )
    return config, operations, calls


def _recovery_operations(calls: Calls):
    def forbidden(*_args):
        calls.execute += 1
        raise AssertionError("private execution in recovery")

    return diagnostic.DiagnosticOperations(adapt=forbidden, execute_static_path=forbidden)


def _result(config) -> dict:
    return json.loads((config.root / config.result_final).read_bytes())


def test_exact_private_scope_is_static_f1_variant_zero_and_has_no_optimizer_surface(tmp_path: Path) -> None:
    config, operations, calls = _fixture(tmp_path)
    assert not hasattr(operations, "execute_optimizer_variant_paths")
    assert diagnostic.run(config, operations)["state"] == "PUBLIC_COMPLETE"
    assert calls.adapt == 1 and calls.execute == 1 and calls.optimizer == 0
    result = _result(config)
    assert result["candidate_id"] == diagnostic.CANDIDATE_ID
    assert result["variant_id"] == diagnostic.VARIANT_ID
    assert result["reason_code"] == "no_failure_reproduced"


@pytest.mark.parametrize(
    "reason,mutate",
    [
        ("path_schema", lambda value: value.pop("kind")),
        ("path_identity", lambda value: value.__setitem__("tier", "F2_balanced")),
        ("completed_origin_count", lambda value: value.__setitem__("completed_origin_count", True)),
        ("common_array_lengths", lambda value: value["turnovers"].clear()),
        ("target_vector_shape", lambda value: value["target_weights"][0].pop()),
        ("target_decimal_text", lambda value: value["target_weights"][0].__setitem__(0, "0.25")),
        ("target_weight_sum", lambda value: value["target_weights"][0].__setitem__(0, "0.260000000000")),
        ("fund_return_bound", lambda value: value["fund_returns"].__setitem__(0, "-1.000000000000")),
        ("turnover_or_cost_bound", lambda value: value["trading_costs"].__setitem__(0, "-0.000000000001")),
        ("failure_fields", lambda value: value.__setitem__("failure_origin", executor.ORIGINS[2])),
        ("static_optimizer_fields", lambda value: value.__setitem__("objectives", [])),
    ],
)
def test_every_validator_predicate_maps_to_exact_fixed_reason_code(tmp_path: Path, reason: str, mutate) -> None:
    record = _valid_record()
    mutate(record)
    config, operations, _ = _fixture(tmp_path, record=record)
    diagnostic.run(config, operations)
    result = _result(config)
    assert result["status"] == "diagnostic_completed"
    assert result["reason_code"] == reason
    assert set(result) == diagnostic._RESULT_KEYS
    text = (tmp_path / config.result_final).read_text()
    assert "0.250000000000" not in text and "fund_returns" not in text


def test_predicates_short_circuit_in_exact_source_order_within_target_vectors() -> None:
    record = _valid_record()
    record["completed_origin_count"] = 2
    record["failure_origin"] = executor.ORIGINS[2]
    for key in ("fund_returns", "trading_costs", "turnovers"):
        record[key].append(record[key][0])
    record["target_weights"][0][0] = "0.25"
    record["target_weights"].append(["0.000000000000"] * 5)
    assert diagnostic.classify_static_path(record) == "target_decimal_text"


def test_path_schema_wins_when_every_predicate_is_broken() -> None:
    record = _valid_record()
    record.pop("kind")
    record["candidate_id"] = "wrong"
    record["completed_origin_count"] = -1
    assert diagnostic.classify_static_path(record) == "path_schema"


def test_execution_or_authentication_failure_is_infrastructure_with_fixed_identities(tmp_path: Path) -> None:
    config, operations, _ = _fixture(tmp_path, execute_error=ValueError("secret numeric 123.45"))
    assert diagnostic.run(config, operations)["state"] == "PUBLIC_FAILED"
    result = _result(config)
    assert result["reason_code"] == "diagnostic_infrastructure"
    assert result["candidate_id"] == diagnostic.CANDIDATE_ID
    assert result["variant_id"] == diagnostic.VARIANT_ID
    assert "secret" not in (tmp_path / config.result_final).read_text()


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
def test_all_crash_windows_recover_without_private_execution(tmp_path: Path, point: str, terminal: str) -> None:
    def crash(name):
        if name == point:
            raise Crash

    config, operations, _ = _fixture(tmp_path, checkpoint=crash)
    with pytest.raises(Crash):
        diagnostic.run(config, operations)
    recovery_calls = Calls()
    assert diagnostic.run(config, _recovery_operations(recovery_calls))["state"] == terminal
    assert recovery_calls.execute == 0 and recovery_calls.adapt == 0


def test_result_pending_reconstructs_missing_corrupt_and_symlink_bytes(tmp_path: Path) -> None:
    for case in ("missing", "corrupt", "symlink"):
        root = tmp_path / case
        config, operations, _ = _fixture(
            root,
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
            target = root / "public/untrusted"
            _write(target, b"untrusted\n")
            pending.symlink_to(target)
        calls = Calls()
        assert diagnostic.run(config, _recovery_operations(calls))["state"] == "PUBLIC_COMPLETE"
        assert calls.execute == 0


def test_invalid_state_next_is_deleted_and_final_result_conflict_is_preserved(tmp_path: Path) -> None:
    config, operations, _ = _fixture(
        tmp_path,
        checkpoint=lambda name: (_ for _ in ()).throw(Crash()) if name == "state_adopted:RESULT_PENDING" else None,
    )
    with pytest.raises(Crash):
        diagnostic.run(config, operations)
    _write(tmp_path / config.state_next, _canonical({"state": "forged"}))
    _write(tmp_path / config.result_final, b"conflict\n")
    calls = Calls()
    with pytest.raises(diagnostic.CanonicalStrategicStaticPathValidatorDiagnosticV1Error):
        diagnostic.run(config, _recovery_operations(calls))
    assert not (tmp_path / config.state_next).exists()
    assert (tmp_path / config.result_final).read_bytes() == b"conflict\n"
    assert calls.execute == 0


def test_terminal_idempotence_and_exact_pending_cleanup(tmp_path: Path) -> None:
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
    assert calls.execute == 0


def test_terminal_conflicting_pending_is_not_deleted(tmp_path: Path) -> None:
    config, operations, _ = _fixture(tmp_path)
    diagnostic.run(config, operations)
    _write(tmp_path / config.result_pending, b"conflict\n")
    calls = Calls()
    with pytest.raises(diagnostic.CanonicalStrategicStaticPathValidatorDiagnosticV1Error):
        diagnostic.run(config, _recovery_operations(calls))
    assert (tmp_path / config.result_pending).exists()
    assert calls.execute == 0


def test_governance_gate_and_private_read_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, operations, calls = _fixture(tmp_path)
    events = []
    original = diagnostic._read

    def capture(path, **kwargs):
        if path == tmp_path / config.lineage_path:
            events.append("lineage")
        elif path == tmp_path / config.panel_path:
            events.append("panel")
        return original(path, **kwargs)

    monkeypatch.setattr(diagnostic, "_read", capture)
    diagnostic.run(config, operations)
    assert events == ["lineage", "panel"]

    other = tmp_path / "gate"
    config, operations, calls = _fixture(other)
    (other / config.implementation_paths[0]).write_text("changed\n")
    with pytest.raises(diagnostic.CanonicalStrategicStaticPathValidatorDiagnosticV1Error):
        diagnostic.run(config, operations)
    assert calls.adapt == calls.execute == 0


def test_result_matrix_rejects_wrong_status_reason_or_identity(tmp_path: Path) -> None:
    config, _, _ = _fixture(tmp_path)
    base = diagnostic._base(config, diagnostic._governance_gate(config))
    value = diagnostic._result(config, base, "path_schema")
    for mutation in (
        {"status": "diagnostic_failed"},
        {"reason_code": "unknown"},
        {"candidate_id": "static__F2_balanced"},
        {"variant_id": runtime.CANONICAL_VARIANT_IDS[1]},
    ):
        changed = {**value, **mutation}
        with pytest.raises(diagnostic.CanonicalStrategicStaticPathValidatorDiagnosticV1Error):
            diagnostic._validate_result(changed, config, base)
