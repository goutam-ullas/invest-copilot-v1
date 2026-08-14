from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from app.fund_policy import canonical_strategic_static_optimizer_executor_v1 as executor


SCRIPT = Path(__file__).parents[1] / "scripts" / "run_canonical_strategic_static_optimizer_v1.py"
SPEC = importlib.util.spec_from_file_location("run_canonical_strategic_static_optimizer_v1", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
runner = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = runner
SPEC.loader.exec_module(runner)


class Crash(BaseException):
    pass


@dataclass
class Calls:
    private: list[str]
    execute: int = 0
    parse: int = 0


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _write(path: Path, raw: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(mode)


def _summary() -> tuple[dict[str, dict[str, int]], dict[str, None]]:
    return (
        {candidate: {"complete": 135, "ineligible": 0} for candidate in executor.CANDIDATE_IDS},
        {candidate: None for candidate in executor.CANDIDATE_IDS},
    )


def _fixture(tmp_path: Path, *, checkpoint=None):
    contract_path = "gov/contract.json"
    review_path = "gov/contract-review.json"
    implementation_paths = tuple(f"implementation/file-{index}.py" for index in range(8))
    contract = _canonical({"artifact": "synthetic_contract", "synthetic": "contract"})
    contract_hash = _hash(contract)
    review = _canonical({
        "artifact": "canonical_strategic_static_optimizer_ledger_contract_v5_independent_review",
        "findings": [],
        "reviewed_contract": {"path": contract_path, "sha256": contract_hash},
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    })
    _write(tmp_path / contract_path, contract)
    _write(tmp_path / review_path, review)
    reviewed_files = {}
    for index, relative in enumerate(implementation_paths):
        raw = f"synthetic implementation {index}\n".encode()
        _write(tmp_path / relative, raw)
        reviewed_files[relative] = _hash(raw)
    implementation_review_path = "gov/implementation-review.json"
    implementation_review = _canonical({
        "artifact": "canonical_strategic_static_optimizer_v1_implementation_independent_review",
        "contract_review_sha256": _hash(review),
        "contract_sha256": contract_hash,
        "findings": [],
        "reviewed_files": dict(sorted(reviewed_files.items())),
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    })
    _write(tmp_path / implementation_review_path, implementation_review)
    lineage = b"synthetic lineage\n"
    panel = b"synthetic panel\n"
    lineage_path = "private/lineage"
    panel_path = "private/panel"
    _write(tmp_path / lineage_path, lineage)
    _write(tmp_path / panel_path, panel)
    config = runner.RunnerConfig(
        root=tmp_path,
        governance_bindings={contract_path: contract_hash, review_path: _hash(review)},
        contract_path=contract_path,
        contract_sha256=contract_hash,
        contract_review_path=review_path,
        contract_review_sha256=_hash(review),
        implementation_paths=implementation_paths,
        implementation_review_path=implementation_review_path,
        lineage_path=lineage_path,
        lineage_sha256=_hash(lineage),
        lineage_bytes=len(lineage),
        panel_path=panel_path,
        panel_sha256=_hash(panel),
        panel_bytes=len(panel),
        ledger_final="private/ledger.jsonl",
        ledger_pending="private/ledger.jsonl.pending",
        receipt_final="public/receipt.json",
        receipt_pending="public/receipt.json.pending",
        state_final="private/state.json",
        state_initial_pending="private/state.json.pending",
        state_next="private/state.json.next",
    )
    calls = Calls([])
    ledger_raw = b"synthetic canonical ledger\n"

    def adapt(panel_bytes, lineage_bytes):
        calls.private.extend(["lineage-already-read", "panel-already-read"])
        assert panel_bytes == panel and lineage_bytes == lineage
        return "adapted"

    def execute(adapted):
        calls.execute += 1
        assert adapted == "adapted"
        return "ledger"

    def serialize(value):
        assert value in ("ledger", "parsed")
        return ledger_raw

    def parse(raw):
        calls.parse += 1
        assert raw == ledger_raw
        return "parsed"

    operations = runner.Operations(
        adapt=adapt,
        execute=execute,
        serialize=serialize,
        parse=parse,
        summarize=lambda value: _summary(),
        checkpoint=checkpoint or (lambda _name: None),
    )
    return config, operations, calls, ledger_raw


def _state(config) -> dict:
    return json.loads((config.root / config.state_final).read_bytes())


def _no_private_operations(calls: Calls):
    assert calls.private == []
    assert calls.execute == 0


def test_fresh_happy_path_reads_lineage_then_panel_once_and_completes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    events = []
    config, operations, calls, ledger_raw = _fixture(tmp_path, checkpoint=events.append)
    original = runner._read_bytes

    def capture(path, **kwargs):
        if path == config.root / config.lineage_path:
            events.append("opened_lineage")
        elif path == config.root / config.panel_path:
            events.append("opened_panel")
        return original(path, **kwargs)

    monkeypatch.setattr(runner, "_read_bytes", capture)
    state = runner.run(config, operations)
    assert state["state"] == "PUBLIC_COMPLETE"
    assert calls.execute == 1
    assert events.index("opened_lineage") < events.index("opened_panel")
    assert (tmp_path / config.ledger_final).read_bytes() == ledger_raw
    receipt = json.loads((tmp_path / config.receipt_final).read_bytes())
    assert receipt["status"] == "completed"
    assert receipt["authority"] == runner._AUTHORITY


@pytest.mark.parametrize("point", ["initial_pending_written", "started_published", "private_lineage_read", "private_panel_read"])
def test_crash_before_complete_ledger_recovers_failed_without_private_reread(tmp_path: Path, point: str) -> None:
    def crash(name):
        if name == point:
            raise Crash

    config, operations, calls, _ = _fixture(tmp_path, checkpoint=crash)
    with pytest.raises(Crash):
        runner.run(config, operations)
    recovery_config, recovery_operations, recovery_calls, _ = _fixture_existing(config, tmp_path)
    state = runner.run(recovery_config, recovery_operations)
    assert state["state"] == "PUBLIC_FAILED"
    _no_private_operations(recovery_calls)


def _fixture_existing(config, tmp_path, *, checkpoint=None):
    calls = Calls([])
    ledger_raw = b"synthetic canonical ledger\n"

    def forbidden(*_args):
        calls.private.append("forbidden")
        raise AssertionError("private operation during recovery")

    def parse(raw):
        calls.parse += 1
        assert raw == ledger_raw
        return "parsed"

    operations = runner.Operations(
        adapt=forbidden,
        execute=lambda _value: forbidden(),
        serialize=lambda value: ledger_raw,
        parse=parse,
        summarize=lambda value: _summary(),
        checkpoint=checkpoint or (lambda _name: None),
    )
    return config, operations, calls, ledger_raw


@pytest.mark.parametrize(
    "point",
    [
        "ledger_pending_written",
        "state_next_written:LEDGER_PENDING",
        "state_adopted:LEDGER_PENDING",
        "ledger_published",
        "state_next_written:LEDGER_COMPLETE",
        "state_adopted:LEDGER_COMPLETE",
        "receipt_pending_written",
        "state_next_written:RECEIPT_PENDING",
        "state_adopted:RECEIPT_PENDING",
        "receipt_published",
        "state_next_written:PUBLIC_COMPLETE",
        "state_adopted:PUBLIC_COMPLETE",
    ],
)
def test_every_post_ledger_crash_window_recovers_completed_without_reread(tmp_path: Path, point: str) -> None:
    def crash(name):
        if name == point:
            raise Crash

    config, operations, calls, _ = _fixture(tmp_path, checkpoint=crash)
    with pytest.raises(Crash):
        runner.run(config, operations)
    recovery_config, recovery_operations, recovery_calls, _ = _fixture_existing(config, tmp_path)
    state = runner.run(recovery_config, recovery_operations)
    assert state["state"] == "PUBLIC_COMPLETE"
    _no_private_operations(recovery_calls)
    assert calls.execute == 1


def test_execution_exception_publishes_fixed_failed_receipt(tmp_path: Path) -> None:
    config, operations, calls, _ = _fixture(tmp_path)

    def fail(_adapted):
        calls.execute += 1
        raise ValueError("synthetic failure")

    operations = runner.Operations(**{**operations.__dict__, "execute": fail})
    state = runner.run(config, operations)
    assert state["state"] == "PUBLIC_FAILED"
    receipt = json.loads((tmp_path / config.receipt_final).read_bytes())
    assert receipt == runner._failed_receipt(config, {key: state[key] for key in runner._BASE_KEYS if key != "state"})
    assert not (tmp_path / config.ledger_final).exists()


@pytest.mark.parametrize(
    "point",
    ["state_next_written:LEDGER_PENDING", "state_adopted:LEDGER_PENDING"],
)
def test_ordinary_exception_after_complete_pending_ledger_cannot_publish_failure(
    tmp_path: Path, point: str
) -> None:
    raised = False

    def fail_once(name):
        nonlocal raised
        if name == point and not raised:
            raised = True
            raise RuntimeError("synthetic interruption after complete ledger")

    config, operations, calls, _ = _fixture(tmp_path, checkpoint=fail_once)
    state = runner.run(config, operations)
    assert state["state"] == "PUBLIC_COMPLETE"
    assert calls.execute == 1
    assert (tmp_path / config.ledger_final).exists()
    assert not (tmp_path / config.ledger_pending).exists()


def test_started_valid_pending_ledger_is_adopted_but_invalid_is_failed(tmp_path: Path) -> None:
    config, operations, _, ledger_raw = _fixture(tmp_path, checkpoint=lambda name: (_ for _ in ()).throw(Crash()) if name == "ledger_pending_written" else None)
    with pytest.raises(Crash):
        runner.run(config, operations)
    recovery_config, recovery_operations, recovery_calls, _ = _fixture_existing(config, tmp_path)
    assert runner.run(recovery_config, recovery_operations)["state"] == "PUBLIC_COMPLETE"
    _no_private_operations(recovery_calls)

    other = tmp_path / "invalid"
    config2, operations2, _, _ = _fixture(other, checkpoint=lambda name: (_ for _ in ()).throw(Crash()) if name == "started_published" else None)
    with pytest.raises(Crash):
        runner.run(config2, operations2)
    _write(other / config2.ledger_pending, b"invalid", 0o600)
    config2, recovery2, calls2, _ = _fixture_existing(config2, other)
    assert runner.run(config2, recovery2)["state"] == "PUBLIC_FAILED"
    _no_private_operations(calls2)


def test_invalid_or_stale_state_next_is_deleted_without_authority(tmp_path: Path) -> None:
    config, operations, _, _ = _fixture(tmp_path, checkpoint=lambda name: (_ for _ in ()).throw(Crash()) if name == "started_published" else None)
    with pytest.raises(Crash):
        runner.run(config, operations)
    _write(tmp_path / config.state_next, _canonical({"state": "forged"}))
    config, recovery, calls, _ = _fixture_existing(config, tmp_path)
    assert runner.run(config, recovery)["state"] == "PUBLIC_FAILED"
    assert not (tmp_path / config.state_next).exists()
    _no_private_operations(calls)


@pytest.mark.parametrize("artifact", ["ledger_final", "receipt_final"])
def test_conflicting_published_artifact_hard_fails_without_retry(tmp_path: Path, artifact: str) -> None:
    point = "state_adopted:LEDGER_PENDING" if artifact == "ledger_final" else "state_adopted:RECEIPT_PENDING"
    config, operations, calls, _ = _fixture(tmp_path, checkpoint=lambda name: (_ for _ in ()).throw(Crash()) if name == point else None)
    with pytest.raises(Crash):
        runner.run(config, operations)
    _write(tmp_path / getattr(config, artifact), b"conflict", 0o600)
    config, recovery, recovery_calls, _ = _fixture_existing(config, tmp_path)
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV1Error):
        runner.run(config, recovery)
    _no_private_operations(recovery_calls)
    assert calls.execute == 1


def test_governance_or_implementation_hash_failure_precedes_private_read(tmp_path: Path) -> None:
    config, operations, calls, _ = _fixture(tmp_path)
    implementation = tmp_path / config.implementation_paths[0]
    implementation.write_text("changed\n")
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV1Error):
        runner.run(config, operations)
    _no_private_operations(calls)
    assert not (tmp_path / config.state_final).exists()


@pytest.mark.parametrize(
    "raw",
    [b'{"artifact":"first","artifact":"second"}\n', _canonical({})],
    ids=["duplicate-key", "missing-artifact-identity"],
)
def test_every_hash_matching_governance_binding_is_duplicate_safe_and_validated(
    tmp_path: Path, raw: bytes
) -> None:
    config, operations, calls, _ = _fixture(tmp_path)
    relative = "gov/additional-binding.json"
    _write(tmp_path / relative, raw)
    config = replace(
        config,
        governance_bindings={**config.governance_bindings, relative: _hash(raw)},
    )
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV1Error):
        runner.run(config, operations)
    _no_private_operations(calls)
    assert not (tmp_path / config.state_final).exists()


def test_hash_bound_pretty_governance_json_is_structurally_accepted(tmp_path: Path) -> None:
    config, operations, calls, _ = _fixture(tmp_path)
    relative = "gov/pretty-binding.json"
    raw = b'{\n  "artifact": "synthetic_pretty",\n  "schema_version": "1.0"\n}\n'
    _write(tmp_path / relative, raw)
    config = replace(
        config,
        governance_bindings={**config.governance_bindings, relative: _hash(raw)},
    )
    state = runner.run(config, operations)
    assert state["state"] == "PUBLIC_COMPLETE" and calls.execute == 1


def test_private_files_require_exact_hash_size_mode_and_no_symlink(tmp_path: Path) -> None:
    for mutation in ("mode", "hash", "symlink"):
        root = tmp_path / mutation
        config, operations, calls, _ = _fixture(root)
        lineage = root / config.lineage_path
        if mutation == "mode":
            lineage.chmod(0o644)
        elif mutation == "hash":
            lineage.write_bytes(b"wrong same length!!\n"[: config.lineage_bytes])
        else:
            target = root / "private/lineage-target"
            lineage.rename(target)
            lineage.symlink_to(target)
        state = runner.run(config, operations)
        assert state["state"] == "PUBLIC_FAILED"
        assert calls.execute == 0


def test_terminal_recovery_is_idempotent_and_never_executes(tmp_path: Path) -> None:
    config, operations, calls, _ = _fixture(tmp_path)
    first = runner.run(config, operations)
    assert first["state"] == "PUBLIC_COMPLETE" and calls.execute == 1
    config, recovery, recovery_calls, _ = _fixture_existing(config, tmp_path)
    second = runner.run(config, recovery)
    assert second == first
    _no_private_operations(recovery_calls)


def test_terminal_cleanup_deletes_exact_initial_state_residue_without_private_read(tmp_path: Path) -> None:
    config, operations, _, _ = _fixture(tmp_path)
    terminal = runner.run(config, operations)
    identities = runner._governance_gate(config)
    base = runner._base_state(config, identities)
    initial_pending = tmp_path / config.state_initial_pending
    _write(initial_pending, _canonical({**base, "state": "STARTED"}))
    config, recovery, calls, _ = _fixture_existing(config, tmp_path)
    assert runner.run(config, recovery) == terminal
    assert not initial_pending.exists()
    _no_private_operations(calls)


@pytest.mark.parametrize("residue", [b"conflict\n", _canonical({"state": "STARTED"})])
def test_terminal_cleanup_hard_fails_on_conflicting_initial_state_residue(
    tmp_path: Path, residue: bytes
) -> None:
    config, operations, _, _ = _fixture(tmp_path)
    assert runner.run(config, operations)["state"] == "PUBLIC_COMPLETE"
    _write(tmp_path / config.state_initial_pending, residue)
    config, recovery, calls, _ = _fixture_existing(config, tmp_path)
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV1Error):
        runner.run(config, recovery)
    assert (tmp_path / config.state_initial_pending).exists()
    _no_private_operations(calls)


def test_no_retry_after_failed_terminal_even_when_private_inputs_change(tmp_path: Path) -> None:
    config, operations, calls, _ = _fixture(tmp_path)
    operations = runner.Operations(**{**operations.__dict__, "execute": lambda _value: (_ for _ in ()).throw(ValueError())})
    assert runner.run(config, operations)["state"] == "PUBLIC_FAILED"
    (tmp_path / config.panel_path).write_bytes(b"replacement")
    config, recovery, recovery_calls, _ = _fixture_existing(config, tmp_path)
    assert runner.run(config, recovery)["state"] == "PUBLIC_FAILED"
    _no_private_operations(recovery_calls)


def test_failed_terminal_rejects_stray_private_ledger_without_retry(tmp_path: Path) -> None:
    config, operations, _, _ = _fixture(tmp_path)
    operations = runner.Operations(
        **{
            **operations.__dict__,
            "execute": lambda _value: (_ for _ in ()).throw(ValueError()),
        }
    )
    assert runner.run(config, operations)["state"] == "PUBLIC_FAILED"
    _write(tmp_path / config.ledger_final, b"stray private ledger\n")
    config, recovery, calls, _ = _fixture_existing(config, tmp_path)
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV1Error):
        runner.run(config, recovery)
    _no_private_operations(calls)


def _rewrite_state(path: Path, mutate) -> None:
    value = json.loads(path.read_bytes())
    mutate(value)
    _write(path, _canonical(value))


def test_ledger_pending_state_rejects_non_lowercase_hex_ledger_hash_without_deleting_evidence(
    tmp_path: Path,
) -> None:
    config, operations, _, ledger_raw = _fixture(
        tmp_path,
        checkpoint=lambda name: (_ for _ in ()).throw(Crash())
        if name == "state_adopted:LEDGER_PENDING"
        else None,
    )
    with pytest.raises(Crash):
        runner.run(config, operations)
    _rewrite_state(
        tmp_path / config.state_final,
        lambda value: value.__setitem__("ledger_sha256", "A" * 64),
    )
    config, recovery, calls, _ = _fixture_existing(config, tmp_path)
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV1Error):
        runner.run(config, recovery)
    assert (tmp_path / config.ledger_pending).read_bytes() == ledger_raw
    _no_private_operations(calls)


def test_receipt_pending_rejects_non_hex_ledger_hash_even_with_recomputed_receipt_hash(
    tmp_path: Path,
) -> None:
    config, operations, _, _ = _fixture(
        tmp_path,
        checkpoint=lambda name: (_ for _ in ()).throw(Crash())
        if name == "state_adopted:RECEIPT_PENDING"
        else None,
    )
    with pytest.raises(Crash):
        runner.run(config, operations)

    def corrupt(value):
        value["expected_receipt"]["ledger_sha256"] = "g" * 64
        value["expected_receipt_sha256"] = _hash(
            _canonical(value["expected_receipt"])
        )

    _rewrite_state(tmp_path / config.state_final, corrupt)
    config, recovery, calls, _ = _fixture_existing(config, tmp_path)
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV1Error):
        runner.run(config, recovery)
    _no_private_operations(calls)


def test_terminal_complete_state_rejects_non_hex_ledger_hash_without_private_read(
    tmp_path: Path,
) -> None:
    config, operations, _, _ = _fixture(tmp_path)
    assert runner.run(config, operations)["state"] == "PUBLIC_COMPLETE"
    _rewrite_state(
        tmp_path / config.state_final,
        lambda value: value.__setitem__("ledger_sha256", "-" * 64),
    )
    config, recovery, calls, _ = _fixture_existing(config, tmp_path)
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV1Error):
        runner.run(config, recovery)
    _no_private_operations(calls)


def test_identity_formulas_are_canonical_and_exact(tmp_path: Path) -> None:
    config, _, _, _ = _fixture(tmp_path)
    identities = runner._governance_gate(config)
    reviewed = {
        relative: _hash((tmp_path / relative).read_bytes())
        for relative in sorted(config.implementation_paths)
    }
    assert identities["implementation_sha256"] == _hash(_canonical(reviewed))
    base = runner._base_state(config, identities)
    run_material = {
        "contract_review_sha256": config.contract_review_sha256,
        "contract_sha256": config.contract_sha256,
        "implementation_review_sha256": identities["implementation_review_sha256"],
        "implementation_sha256": identities["implementation_sha256"],
        "lineage_sha256": config.lineage_sha256,
        "panel_sha256": config.panel_sha256,
    }
    assert base["run_identity"] == _hash(_canonical(run_material))
