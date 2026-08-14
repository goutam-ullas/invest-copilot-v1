from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from app.fund_policy import canonical_managed_futures_proxy_executor_v1 as executor


SCRIPT = Path(__file__).parents[1] / "scripts" / "run_canonical_managed_futures_proxy_v1.py"
SPEC = importlib.util.spec_from_file_location("run_canonical_managed_futures_proxy_v1", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
runner = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = runner
SPEC.loader.exec_module(runner)


class Crash(BaseException):
    pass


@dataclass
class Calls:
    private: int = 0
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


def _summary():
    return (
        {candidate: {"complete": 135, "ineligible": 0} for candidate in executor.CANDIDATE_IDS},
        {candidate: None for candidate in executor.CANDIDATE_IDS},
    )


def _clean_review(artifact: str, path: str, sha256: str) -> bytes:
    return _canonical({
        "artifact": artifact,
        "findings": [],
        "reviewed_contract": {"path": path, "sha256": sha256},
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    })


def _fixture(tmp_path: Path, *, checkpoint=None):
    contract_path = "gov/contract.json"
    contract_raw = _canonical({"artifact": "canonical_strategic_managed_futures_research_contract_v6_final_binding"})
    contract_hash = _hash(contract_raw)
    contract_review_path = "gov/contract-review.json"
    contract_review_raw = _clean_review(
        "canonical_strategic_managed_futures_research_contract_v6_independent_review",
        contract_path,
        contract_hash,
    )
    comparison_path = "gov/comparison.json"
    comparison_raw = _canonical({"artifact": "canonical_strategic_managed_futures_matched_risk_comparison_prereg_v1"})
    comparison_hash = _hash(comparison_raw)
    comparison_review_path = "gov/comparison-review.json"
    comparison_review_raw = _clean_review(
        "canonical_strategic_managed_futures_matched_risk_comparison_prereg_v1_independent_review",
        comparison_path,
        comparison_hash,
    )
    for relative, raw in (
        (contract_path, contract_raw),
        (contract_review_path, contract_review_raw),
        (comparison_path, comparison_raw),
        (comparison_review_path, comparison_review_raw),
    ):
        _write(tmp_path / relative, raw)

    implementation_paths = tuple(f"implementation/file-{index}.py" for index in range(8))
    implementation_hashes = {}
    for index, relative in enumerate(implementation_paths):
        raw = f"synthetic managed futures implementation {index}\n".encode()
        _write(tmp_path / relative, raw)
        implementation_hashes[relative] = _hash(raw)
    implementation_review_path = "gov/implementation-review.json"
    implementation_review_raw = _canonical({
        "artifact": "canonical_strategic_managed_futures_proxy_v1_implementation_independent_review",
        "comparison_prereg_review_sha256": _hash(comparison_review_raw),
        "comparison_prereg_sha256": comparison_hash,
        "contract_review_sha256": _hash(contract_review_raw),
        "contract_sha256": contract_hash,
        "findings": [],
        "reviewed_files": dict(sorted(implementation_hashes.items())),
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    })
    _write(tmp_path / implementation_review_path, implementation_review_raw)

    lineage, panel = b"synthetic lineage\n", b"synthetic panel\n"
    _write(tmp_path / "private/lineage", lineage)
    _write(tmp_path / "private/panel", panel)
    config = runner.RunnerConfig(
        root=tmp_path,
        governance_bindings={},
        contract_path=contract_path,
        contract_sha256=contract_hash,
        contract_review_path=contract_review_path,
        contract_review_sha256=_hash(contract_review_raw),
        comparison_prereg_path=comparison_path,
        comparison_prereg_sha256=comparison_hash,
        comparison_prereg_review_path=comparison_review_path,
        comparison_prereg_review_sha256=_hash(comparison_review_raw),
        implementation_paths=implementation_paths,
        implementation_review_path=implementation_review_path,
        compatibility_fingerprint=runner._runtime_fingerprint(),
        lineage_path="private/lineage",
        lineage_sha256=_hash(lineage),
        lineage_bytes=len(lineage),
        panel_path="private/panel",
        panel_sha256=_hash(panel),
        panel_bytes=len(panel),
        ledger_final="output/ledger.jsonl",
        ledger_pending="output/ledger.jsonl.pending",
        receipt_final="output/receipt.json",
        receipt_pending="output/receipt.json.pending",
    )
    calls = Calls()
    ledger_raw = b"synthetic managed futures canonical ledger\n"

    def adapt(panel_bytes, lineage_bytes):
        assert panel_bytes == panel and lineage_bytes == lineage
        calls.private += 1
        return "adapted"

    def execute(value):
        assert value == "adapted"
        calls.execute += 1
        return "ledger"

    def parse(raw):
        calls.parse += 1
        if raw != ledger_raw:
            raise ValueError("invalid synthetic ledger")
        return "parsed"

    operations = runner.Operations(
        adapt=adapt,
        execute=execute,
        serialize=lambda _value: ledger_raw,
        parse=parse,
        summarize=lambda _value: _summary(),
        checkpoint=checkpoint or (lambda _name: None),
    )
    return config, operations, calls, ledger_raw


def _recovery(ledger_raw: bytes, calls: Calls | None = None):
    calls = calls or Calls()

    def forbidden(*_args):
        calls.private += 1
        raise AssertionError("private source read or execution occurred during recovery")

    def parse(raw):
        calls.parse += 1
        if raw != ledger_raw:
            raise ValueError("invalid synthetic ledger")
        return "parsed"

    return runner.Operations(
        adapt=forbidden,
        execute=forbidden,
        serialize=lambda _value: ledger_raw,
        parse=parse,
        summarize=lambda _value: _summary(),
    )


def test_fresh_execution_publishes_exact_receipt_and_reuses_without_private_reads(tmp_path: Path):
    config, operations, calls, ledger_raw = _fixture(tmp_path)
    receipt = runner._run_synthetic(config, operations)
    assert receipt["status"] == "completed"
    assert receipt["authority"] == runner.AUTHORITY
    assert receipt["written_path_records"] == 810
    assert (tmp_path / config.ledger_final).read_bytes() == ledger_raw
    assert calls.private == calls.execute == 1
    recovery_calls = Calls()
    assert runner._run_synthetic(config, _recovery(ledger_raw, recovery_calls)) == receipt
    assert recovery_calls.private == 0


def test_every_gate_precedes_private_reads(tmp_path: Path):
    config, operations, calls, _ = _fixture(tmp_path)
    (tmp_path / config.contract_path).write_bytes(b"changed\n")
    with pytest.raises(runner.CanonicalManagedFuturesProxyRunnerV1Error, match="contract hash"):
        runner._run_synthetic(config, operations)
    assert calls.private == calls.execute == 0

    config, operations, calls, _ = _fixture(tmp_path / "runtime")
    bad = dict(config.compatibility_fingerprint)
    bad["math_sqrt_2_hex"] = "0x0.0p+0"
    with pytest.raises(runner.CanonicalManagedFuturesProxyRunnerV1Error, match="fingerprint"):
        runner._run_synthetic(replace(config, compatibility_fingerprint=bad), operations)
    assert calls.private == calls.execute == 0


def test_governance_gate_hashes_code_bindings_and_parses_only_json(tmp_path: Path):
    config, operations, calls, _ = _fixture(tmp_path)
    code_path = "gov/bound-runtime.py"
    code_raw = b"def governed_runtime():\n    return 1\n"
    json_path = "gov/bound-artifact.json"
    json_raw = _canonical({"artifact": "synthetic_governance_binding"})
    _write(tmp_path / code_path, code_raw)
    _write(tmp_path / json_path, json_raw)
    bindings = {code_path: _hash(code_raw), json_path: _hash(json_raw)}
    receipt = runner._run_synthetic(replace(config, governance_bindings=bindings), operations)
    assert receipt["status"] == "completed"
    assert calls.private == calls.execute == 1

    config, operations, calls, _ = _fixture(tmp_path / "tampered")
    _write(tmp_path / "tampered" / code_path, code_raw)
    with pytest.raises(runner.CanonicalManagedFuturesProxyRunnerV1Error, match="governance binding differs"):
        runner._run_synthetic(
            replace(config, governance_bindings={code_path: "0" * 64}),
            operations,
        )
    assert calls.private == calls.execute == 0

def test_hard_link_crashes_reconcile_byte_identical_pending_without_replay(tmp_path: Path):
    def checkpoint(name: str):
        if name == "ledger_final_linked":
            raise Crash()

    config, operations, calls, ledger_raw = _fixture(tmp_path, checkpoint=checkpoint)
    with pytest.raises(Crash):
        runner._run_synthetic(config, operations)
    assert (tmp_path / config.ledger_final).read_bytes() == ledger_raw
    assert (tmp_path / config.ledger_pending).read_bytes() == ledger_raw
    recovery_calls = Calls()
    receipt = runner._run_synthetic(config, _recovery(ledger_raw, recovery_calls))
    assert receipt["status"] == "completed"
    assert not (tmp_path / config.ledger_pending).exists()
    assert recovery_calls.private == 0


def test_receipt_hard_link_crash_recovers_without_private_replay(tmp_path: Path):
    def checkpoint(name: str):
        if name == "receipt_final_linked":
            raise Crash()

    config, operations, calls, ledger_raw = _fixture(tmp_path, checkpoint=checkpoint)
    with pytest.raises(Crash):
        runner._run_synthetic(config, operations)
    assert (tmp_path / config.receipt_final).exists()
    assert (tmp_path / config.receipt_pending).exists()
    recovery_calls = Calls()
    receipt = runner._run_synthetic(config, _recovery(ledger_raw, recovery_calls))
    assert receipt["status"] == "completed"
    assert not (tmp_path / config.receipt_pending).exists()
    assert recovery_calls.private == 0


def test_valid_pending_ledger_publishes_without_source_read(tmp_path: Path):
    config, _, _, ledger_raw = _fixture(tmp_path)
    _write(tmp_path / config.ledger_pending, ledger_raw)
    calls = Calls()
    receipt = runner._run_synthetic(config, _recovery(ledger_raw, calls))
    assert receipt["status"] == "completed"
    assert (tmp_path / config.ledger_final).read_bytes() == ledger_raw
    assert calls.private == 0


def test_invalid_pending_files_are_removed_before_fresh_execution(tmp_path: Path):
    config, operations, calls, _ = _fixture(tmp_path)
    _write(tmp_path / config.ledger_pending, b"invalid ledger\n")
    _write(tmp_path / config.receipt_pending, b"invalid receipt\n")
    receipt = runner._run_synthetic(config, operations)
    assert receipt["status"] == "completed"
    assert calls.private == calls.execute == 1
    assert not (tmp_path / config.ledger_pending).exists()
    assert not (tmp_path / config.receipt_pending).exists()


def test_receipt_recovery_and_conflict_precedence(tmp_path: Path):
    config, operations, _, ledger_raw = _fixture(tmp_path)
    receipt = runner._run_synthetic(config, operations)
    receipt_raw = (tmp_path / config.receipt_final).read_bytes()

    (tmp_path / config.receipt_final).unlink()
    _write(tmp_path / config.receipt_pending, receipt_raw)
    calls = Calls()
    assert runner._run_synthetic(config, _recovery(ledger_raw, calls)) == receipt
    assert calls.private == 0

    _write(tmp_path / config.ledger_pending, b"conflict\n")
    with pytest.raises(runner.CanonicalManagedFuturesProxyRunnerV1Error, match="ledger pending conflicts"):
        runner._run_synthetic(config, _recovery(ledger_raw))


def test_final_receipt_without_ledger_and_output_type_or_mode_conflicts_fail_closed(tmp_path: Path):
    config, operations, calls, _ = _fixture(tmp_path)
    _write(tmp_path / config.receipt_final, b"orphan\n")
    with pytest.raises(runner.CanonicalManagedFuturesProxyRunnerV1Error, match="without final ledger"):
        runner._run_synthetic(config, operations)
    assert calls.private == 0

    config, operations, calls, _ = _fixture(tmp_path / "symlink")
    target = tmp_path / "target"
    target.write_text("target")
    path = tmp_path / "symlink" / config.ledger_pending
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(target)
    with pytest.raises(runner.CanonicalManagedFuturesProxyRunnerV1Error, match="type conflicts"):
        runner._run_synthetic(config, operations)
    assert calls.private == 0

    config, operations, calls, _ = _fixture(tmp_path / "mode")
    _write(tmp_path / "mode" / config.ledger_pending, b"pending\n", mode=0o644)
    with pytest.raises(runner.CanonicalManagedFuturesProxyRunnerV1Error, match="mode conflicts"):
        runner._run_synthetic(config, operations)
    assert calls.private == 0


def test_production_namespace_and_authority_are_exact():
    config = runner.PRODUCTION_CONFIG
    assert config.contract_sha256 == runner.CONTRACT_SHA256
    assert config.contract_review_sha256 == runner.CONTRACT_REVIEW_SHA256
    assert config.comparison_prereg_sha256 == runner.COMPARISON_PREREG_SHA256
    assert config.comparison_prereg_review_sha256 == runner.COMPARISON_PREREG_REVIEW_SHA256
    assert len(config.implementation_paths) == 8
    assert config.ledger_final.endswith("canonical-strategic-managed-futures-proxy-v1-ledger.jsonl")
    assert config.receipt_final.endswith("canonical-strategic-managed-futures-proxy-v1-public-receipt-2026-08-11.json")
    assert runner.AUTHORITY == {
        "sealed_method_private_proxy_research": True,
        "comparison_execution": False,
        "candidate_admission": False,
        "managed_futures_weight": False,
        "funded_vehicle_selection": False,
        "derivatives_approval": False,
        "allocation": False,
        "deployment": False,
        "orders": False,
        "trades": False,
    }


def test_production_entry_rejects_injection_and_governance_mappings_are_immutable(tmp_path: Path):
    config, operations, _, _ = _fixture(tmp_path)
    with pytest.raises(TypeError):
        runner.run(config, operations)
    with pytest.raises(runner.CanonicalManagedFuturesProxyRunnerV1Error, match="rejects the production root"):
        runner._run_synthetic(replace(config, root=runner.ROOT), operations)
    with pytest.raises(TypeError):
        runner.AUTHORITY["trades"] = True
    with pytest.raises(TypeError):
        runner.COMPATIBILITY_FINGERPRINT["python_version"] = "attacked"
    with pytest.raises(TypeError):
        runner.GOVERNANCE_BINDINGS["attacked"] = "0" * 64


@pytest.mark.parametrize("ledger_final", [False, True])
@pytest.mark.parametrize("ledger_pending", [False, True])
@pytest.mark.parametrize("receipt_final", [False, True])
@pytest.mark.parametrize("receipt_pending", [False, True])
def test_all_four_path_presence_states_are_deterministic(
    tmp_path: Path,
    ledger_final: bool,
    ledger_pending: bool,
    receipt_final: bool,
    receipt_pending: bool,
):
    config, operations, calls, ledger_raw = _fixture(tmp_path)
    runner._run_synthetic(config, operations)
    receipt_raw = (tmp_path / config.receipt_final).read_bytes()
    for relative in (config.ledger_final, config.ledger_pending, config.receipt_final, config.receipt_pending):
        path = tmp_path / relative
        if path.exists():
            path.unlink()
    for present, relative, raw in (
        (ledger_final, config.ledger_final, ledger_raw),
        (ledger_pending, config.ledger_pending, ledger_raw),
        (receipt_final, config.receipt_final, receipt_raw),
        (receipt_pending, config.receipt_pending, receipt_raw),
    ):
        if present:
            _write(tmp_path / relative, raw)

    before_private = calls.private
    if receipt_final and not (ledger_final or ledger_pending):
        with pytest.raises(runner.CanonicalManagedFuturesProxyRunnerV1Error, match="without final ledger"):
            runner._run_synthetic(config, operations)
        assert calls.private == before_private
    else:
        receipt = runner._run_synthetic(config, operations)
        assert receipt["status"] == "completed"
        assert (tmp_path / config.ledger_final).read_bytes() == ledger_raw
        assert (tmp_path / config.receipt_final).read_bytes() == receipt_raw
        assert not (tmp_path / config.ledger_pending).exists()
        assert not (tmp_path / config.receipt_pending).exists()
