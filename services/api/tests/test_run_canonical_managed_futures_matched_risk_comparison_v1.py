from __future__ import annotations

import hashlib
import importlib.util
import inspect
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parents[1] / "scripts" / "run_canonical_managed_futures_matched_risk_comparison_v1.py"
SPEC = importlib.util.spec_from_file_location("run_canonical_managed_futures_matched_risk_comparison_v1", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
runner = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = runner
SPEC.loader.exec_module(runner)


@dataclass
class Calls:
    source_reads: int = 0
    execute: int = 0


@dataclass(frozen=True)
class DummyLedger:
    terminal_record: dict


def _canonical(value) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _write(path: Path, raw: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(mode)


def _review(artifact: str, path: str, sha256: str) -> bytes:
    return _canonical({
        "artifact": artifact, "findings": [], "reviewed_contract": {"path": path, "sha256": sha256},
        "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "verdict": "pass",
    })


def _terminal(positive: bool = True) -> dict:
    return {
        "balanced_gate": positive, "frontier_breadth_gate": positive,
        "funded_vehicle_diligence_supported": positive,
        "mechanism_priority_disposition": "mechanism_priority_positive" if positive else "mechanism_priority_not_established",
        "optimizer_pass_count": 4 if positive else 0, "prospective_shadow_supported": positive,
        "record_type": "comparison_terminal", "sensitivity_veto": positive,
        "static_frontier_pass_count": 5 if positive else 0,
    }


def _fixture(tmp_path: Path, monkeypatch, *, checkpoint=None):
    contract_path = "governance/v4-contract.json"
    contract = _canonical({"artifact": "canonical_strategic_managed_futures_matched_risk_comparison_execution_contract_v4_binary64_closure"})
    contract_hash = _sha(contract)
    request_path = "governance/v4-request.json"
    request = _canonical({
        "artifact": "canonical_strategic_managed_futures_matched_risk_comparison_execution_contract_v4_independent_review_request",
        "authority": {"allocation": False, "comparison_execution": False, "deployment": False, "independent_contract_review": True, "orders": False, "private_read": False, "trades": False},
        "required_review": {"artifact": "canonical_strategic_managed_futures_matched_risk_comparison_execution_contract_v4_independent_review", "findings": [], "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "verdict": "pass"},
        "review_target": {"path": contract_path, "sha256": contract_hash}, "schema_version": "1.0",
    })
    review_path = "governance/v4-review.json"
    review = _review("canonical_strategic_managed_futures_matched_risk_comparison_execution_contract_v4_independent_review", contract_path, contract_hash)
    _write(tmp_path / contract_path, contract)
    _write(tmp_path / request_path, request)
    _write(tmp_path / review_path, review)

    predecessors = []
    for index in range(3):
        path = f"governance/predecessor-{index}.json"
        value = {"artifact": f"synthetic_predecessor_{index}"}
        if index:
            value["composition"] = {"predecessor": {"status": "never_activated_replaced"}}
        raw = _canonical(value)
        _write(tmp_path / path, raw)
        predecessors.append((path, _sha(raw)))

    prereg_path = "governance/prereg.json"
    prereg = _canonical({"artifact": "canonical_strategic_managed_futures_matched_risk_comparison_prereg_v1"})
    prereg_hash = _sha(prereg)
    prereg_review_path = "governance/prereg-review.json"
    prereg_review = _review("canonical_strategic_managed_futures_matched_risk_comparison_prereg_v1_independent_review", prereg_path, prereg_hash)
    _write(tmp_path / prereg_path, prereg)
    _write(tmp_path / prereg_review_path, prereg_review)

    public_bindings = []
    for index in range(4):
        path = f"governance/public-{index}.json"
        raw = _canonical({"artifact": f"synthetic_public_{index}"})
        _write(tmp_path / path, raw)
        public_bindings.append((path, _sha(raw)))

    implementation_paths = tuple(f"implementation/file-{index}.py" for index in range(11))
    reviewed_files = {}
    for index, relative in enumerate(implementation_paths):
        raw = f"synthetic implementation {index}\n".encode("ascii")
        _write(tmp_path / relative, raw)
        reviewed_files[relative] = _sha(raw)
    implementation_review_path = "governance/implementation-review.json"
    implementation_review = _canonical({
        "artifact": "canonical_strategic_managed_futures_matched_risk_comparison_v1_implementation_independent_review",
        "contract_review_sha256": _sha(review), "contract_sha256": contract_hash,
        "findings": [], "preregistration_review_sha256": _sha(prereg_review),
        "preregistration_sha256": prereg_hash, "reviewed_files": dict(sorted(reviewed_files.items())),
        "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "verdict": "pass",
    })
    _write(tmp_path / implementation_review_path, implementation_review)

    source_values = (b"synthetic static\n", b"synthetic proxy\n", b"synthetic panel\n", b"synthetic lineage\n")
    source_names = ("static_optimizer_ledger", "managed_futures_proxy_ledger", "authenticated_panel", "authenticated_lineage")
    sources = []
    for index, (name, raw) in enumerate(zip(source_names, source_values)):
        relative = f"private/source-{index}"
        _write(tmp_path / relative, raw)
        sources.append(runner._SourceSpec(name, relative, _sha(raw), len(raw)))
    bound = {key: str(index + 1) * 64 for index, key in enumerate((
        "static_receipt_sha256", "static_terminal_review_sha256", "proxy_receipt_sha256",
        "proxy_terminal_review_sha256", "panel_authentication_receipt_sha256",
        "panel_authentication_review_sha256",
    ))}
    fingerprint = {"synthetic_runtime": "v1"}
    monkeypatch.setattr(runner, "_runtime_fingerprint", lambda: dict(fingerprint))
    config = runner.SyntheticRunnerConfig(
        root=tmp_path, contract_path=contract_path, contract_sha256=contract_hash,
        request_path=request_path, request_sha256=_sha(request), contract_review_path=review_path,
        contract_review_sha256=_sha(review), preregistration_path=prereg_path,
        preregistration_sha256=prereg_hash, preregistration_review_path=prereg_review_path,
        preregistration_review_sha256=_sha(prereg_review), predecessor_bindings=tuple(predecessors),
        public_bindings=tuple(public_bindings), implementation_paths=implementation_paths,
        implementation_review_path=implementation_review_path, compatibility_fingerprint=fingerprint,
        sources=tuple(sources), bound_public_hashes=bound, ledger_final="output/ledger.jsonl",
        ledger_pending="output/ledger.jsonl.pending", receipt_final="output/receipt.json",
        receipt_pending="output/receipt.json.pending",
    )
    calls = Calls()
    ledger_raw = b"synthetic source-recomputed comparison ledger\n"
    ledger = DummyLedger(_terminal())

    def source_read(raw, expected):
        calls.source_reads += 1
        assert raw == expected
        return expected

    def execute(static, proxy, panel, identity):
        assert static == source_values[0] and proxy == source_values[1]
        assert panel == (source_values[2], source_values[3])
        assert identity.run_identity
        calls.execute += 1
        return ledger

    operations = runner.SyntheticOperations(
        parse_static=lambda raw: source_read(raw, source_values[0]), serialize_static=lambda value: value,
        parse_proxy=lambda raw: source_read(raw, source_values[1]), serialize_proxy=lambda value: value,
        adapt_panel=lambda panel, lineage: (source_read(panel, source_values[2]), source_read(lineage, source_values[3])),
        execute=execute,
        serialize_comparison=lambda value, _identity: ledger_raw if value == ledger else (_ for _ in ()).throw(AssertionError("ledger differs")),
        parse_comparison=lambda raw, _identity: ledger if raw == ledger_raw else (_ for _ in ()).throw(ValueError("invalid comparison ledger")),
        checkpoint=checkpoint or (lambda _name: None),
    )
    return config, operations, calls, ledger_raw


def _identities(config):
    identity, _ = runner._gate(config)
    ledger = DummyLedger(_terminal())
    raw = b"synthetic source-recomputed comparison ledger\n"
    receipt = runner._canonical(runner._receipt(config, identity, raw, ledger.terminal_record))
    return identity, raw, receipt


def _seed_state(config, state: str, ledger_raw: bytes, receipt_raw: bytes):
    paths = runner._output_paths(config)
    for final_index, pending_index, raw in ((0, 1, ledger_raw), (2, 3, receipt_raw)):
        final_bit, pending_bit = state[final_index], state[pending_index]
        if final_bit == "1" and pending_bit == "1":
            _write(paths[pending_index], raw)
            paths[final_index].parent.mkdir(parents=True, exist_ok=True)
            os.link(paths[pending_index], paths[final_index])
        elif final_bit == "1":
            _write(paths[final_index], raw)
        elif pending_bit == "1":
            _write(paths[pending_index], raw)


@pytest.mark.parametrize("state", [f"{value:04b}" for value in range(16)])
def test_all_sixteen_publication_states(tmp_path, monkeypatch, state):
    config, operations, calls, ledger_raw = _fixture(tmp_path, monkeypatch)
    _, _, receipt_raw = _identities(config)
    _seed_state(config, state, ledger_raw, receipt_raw)
    if state in ("0010", "0011"):
        with pytest.raises(runner.CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error, match="receipt exists without ledger"):
            runner.run_synthetic(config, operations)
        assert calls.source_reads == 0
        return
    receipt = runner.run_synthetic(config, operations)
    assert receipt["status"] == "completed"
    assert runner._classify(config)[0] == "1010"
    assert calls.source_reads == 4 and calls.execute == 1


@pytest.mark.parametrize("checkpoint", [
    "ledger_pending_written", "ledger_final_linked", "ledger_pending_unlinked",
    "receipt_pending_written", "receipt_final_linked", "receipt_pending_unlinked",
])
def test_every_publication_crash_window_recovers_once(tmp_path, monkeypatch, checkpoint):
    fired = False
    def crash(name):
        nonlocal fired
        if name == checkpoint and not fired:
            fired = True
            raise RuntimeError(f"crash at {name}")
    config, operations, _, _ = _fixture(tmp_path, monkeypatch, checkpoint=crash)
    receipt = runner.run_synthetic(config, operations)
    assert fired and receipt["status"] == "completed"
    assert runner._classify(config)[0] == "1010"


def test_gate_and_runtime_fail_before_output_or_private_reads(tmp_path, monkeypatch):
    config, operations, calls, _ = _fixture(tmp_path, monkeypatch)
    ledger_final = runner._output_paths(config)[0]
    ledger_final.parent.mkdir(parents=True, exist_ok=True)
    ledger_final.symlink_to(tmp_path / "elsewhere")
    _write(tmp_path / config.implementation_review_path, b"{}\n")
    with pytest.raises(runner.CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error, match="implementation review"):
        runner.run_synthetic(config, operations)
    assert calls.source_reads == 0

    ledger_final.unlink()
    config, operations, calls, _ = _fixture(tmp_path / "runtime", monkeypatch)
    monkeypatch.setattr(runner, "_runtime_fingerprint", lambda: {"wrong": True})
    with pytest.raises(runner.CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error, match="runtime fingerprint"):
        runner.run_synthetic(config, operations)
    assert calls.source_reads == 0


def test_modes_symlinks_aliases_and_nonpublication_hardlinks_fail_closed(tmp_path, monkeypatch):
    config, operations, calls, ledger_raw = _fixture(tmp_path / "mode", monkeypatch)
    _write(runner._output_paths(config)[0], ledger_raw, 0o644)
    with pytest.raises(runner.CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error, match="mode"):
        runner.run_synthetic(config, operations)
    assert calls.source_reads == 0

    config, operations, calls, ledger_raw = _fixture(tmp_path / "separate", monkeypatch)
    _, _, receipt_raw = _identities(config)
    _write(runner._output_paths(config)[0], ledger_raw)
    _write(runner._output_paths(config)[1], ledger_raw)
    with pytest.raises(runner.CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error, match="hard-link pair"):
        runner.run_synthetic(config, operations)
    assert calls.source_reads == 0

    config, operations, calls, ledger_raw = _fixture(tmp_path / "alias", monkeypatch)
    ledger_final, _, receipt_final, _ = runner._output_paths(config)
    _write(ledger_final, ledger_raw)
    receipt_final.parent.mkdir(parents=True, exist_ok=True)
    os.link(ledger_final, receipt_final)
    with pytest.raises(runner.CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error, match="cross-artifact"):
        runner.run_synthetic(config, operations)
    assert calls.source_reads == 0


def test_invalid_pending_rules_and_final_immutability(tmp_path, monkeypatch):
    config, operations, _, ledger_raw = _fixture(tmp_path / "pending", monkeypatch)
    _, _, receipt_raw = _identities(config)
    _write(runner._output_paths(config)[1], b"invalid pending\n")
    _write(runner._output_paths(config)[3], b"invalid receipt\n")
    assert runner.run_synthetic(config, operations)["status"] == "completed"
    assert runner._read(runner._output_paths(config)[0], mode_0600=True) == ledger_raw

    config, operations, _, _ = _fixture(tmp_path / "final", monkeypatch)
    _write(runner._output_paths(config)[0], b"invalid final\n")
    with pytest.raises(runner.CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error, match="source recomputation"):
        runner.run_synthetic(config, operations)
    assert runner._read(runner._output_paths(config)[0], mode_0600=True) == b"invalid final\n"

    config, operations, _, _ = _fixture(tmp_path / "pending-final-receipt", monkeypatch)
    _, _, receipt_raw = _identities(config)
    _write(runner._output_paths(config)[1], b"invalid pending\n")
    _write(runner._output_paths(config)[2], receipt_raw)
    with pytest.raises(runner.CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error, match="invalid pending ledger"):
        runner.run_synthetic(config, operations)
    assert runner._output_paths(config)[2].exists()


def test_source_identity_order_roundtrip_and_nofollow(tmp_path, monkeypatch):
    config, operations, calls, _ = _fixture(tmp_path, monkeypatch)
    source = runner._path(config, config.sources[0].path)
    source.unlink()
    source.symlink_to(tmp_path / "missing")
    with pytest.raises(runner.CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error, match="cannot open"):
        runner.run_synthetic(config, operations)
    assert calls.source_reads == 0


def test_receipt_is_value_free_and_authority_closed(tmp_path, monkeypatch):
    config, operations, _, _ = _fixture(tmp_path, monkeypatch)
    receipt = runner.run_synthetic(config, operations)
    assert receipt["authority"] == dict(runner.AUTHORITY)
    assert receipt["mechanism_evidence"] == {key: _terminal()[key] for key in (
        "mechanism_priority_disposition", "balanced_gate", "static_frontier_pass_count",
        "frontier_breadth_gate", "optimizer_pass_count", "sensitivity_veto",
        "funded_vehicle_diligence_supported", "prospective_shadow_supported",
    )}
    assert not ({"returns", "volatility", "drawdown", "expected_shortfall", "turnover", "costs", "scales"} & set(receipt))


def test_synthetic_harness_rejects_root_and_production_is_argument_free(tmp_path, monkeypatch):
    config, operations, _, _ = _fixture(tmp_path, monkeypatch)
    rejected = runner.SyntheticRunnerConfig(**{**config.__dict__, "root": runner.ROOT})
    with pytest.raises(runner.CanonicalManagedFuturesMatchedRiskComparisonRunnerV1Error, match="production root"):
        runner.run_synthetic(rejected, operations)
    assert len(inspect.signature(runner.run_production).parameters) == 0
    with pytest.raises(TypeError):
        runner.run_production(config)
    with pytest.raises(TypeError):
        runner.AUTHORITY["allocation"] = True


def test_production_runtime_fingerprint_matches_exact_binding():
    assert runner._runtime_fingerprint() == dict(runner.COMPATIBILITY_FINGERPRINT)
