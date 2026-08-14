from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as executor


SCRIPT = Path(__file__).parents[1] / "scripts" / "run_canonical_strategic_static_optimizer_v2.py"
SPEC = importlib.util.spec_from_file_location("run_canonical_strategic_static_optimizer_v2", SCRIPT)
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


def _fixture(tmp_path: Path, *, checkpoint=None):
    contract_path, review_path = "gov/contract.json", "gov/review.json"
    contract = _canonical({"artifact": "synthetic_v10_contract"})
    contract_hash = _hash(contract)
    review = _canonical({
        "artifact": "canonical_strategic_static_optimizer_ledger_contract_v10_independent_review",
        "findings": [],
        "reviewed_contract": {"path": contract_path, "sha256": contract_hash},
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    })
    _write(tmp_path / contract_path, contract)
    _write(tmp_path / review_path, review)
    implementation_paths = tuple(f"implementation/file-{index}.py" for index in range(11))
    hashes = {}
    for index, relative in enumerate(implementation_paths):
        raw = f"synthetic V2 implementation {index}\n".encode()
        _write(tmp_path / relative, raw)
        hashes[relative] = _hash(raw)
    implementation_review_path = "gov/implementation-review.json"
    implementation_review = _canonical({
        "artifact": "canonical_strategic_static_optimizer_v2_implementation_independent_review",
        "contract_review_sha256": _hash(review),
        "contract_sha256": contract_hash,
        "findings": [],
        "reviewed_files": dict(sorted(hashes.items())),
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "pass",
    })
    _write(tmp_path / implementation_review_path, implementation_review)
    lineage, panel = b"synthetic lineage\n", b"synthetic panel\n"
    _write(tmp_path / "private/lineage", lineage)
    _write(tmp_path / "private/panel", panel)
    config = runner.RunnerConfig(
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
        ledger_final="v2/ledger.jsonl",
        ledger_pending="v2/ledger.jsonl.pending",
        receipt_final="v2/receipt.json",
        receipt_pending="v2/receipt.json.pending",
        state_final="v2/state.json",
        state_initial_pending="v2/state.json.pending",
        state_next="v2/state.json.next",
    )
    calls = Calls()
    ledger_raw = b"synthetic V2 canonical ledger\n"

    def adapt(panel_bytes, lineage_bytes):
        calls.private += 1
        return "adapted"

    def execute(value):
        calls.execute += 1
        return "ledger"

    def serialize(value):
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


def _recovery(calls: Calls, ledger_raw: bytes):
    def forbidden(*_args):
        calls.private += 1
        raise AssertionError("V2 private execution in recovery")

    return runner.Operations(
        adapt=forbidden,
        execute=forbidden,
        serialize=lambda value: ledger_raw,
        parse=lambda raw: (
            "parsed"
            if raw == ledger_raw
            else (_ for _ in ()).throw(
                executor.CanonicalStrategicStaticOptimizerExecutorV2Error(
                    "synthetic invalid ledger"
                )
            )
        ),
        summarize=lambda value: _summary(),
    )


def test_fresh_v2_completes_in_exact_successor_namespace(tmp_path: Path) -> None:
    config, operations, calls, ledger_raw = _fixture(tmp_path)
    state = runner.run(config, operations)
    assert state["state"] == "PUBLIC_COMPLETE"
    assert state["artifact"] == "canonical_strategic_static_optimizer_v2_run_state"
    assert state["schema_version"] == "2.0"
    receipt = json.loads((tmp_path / config.receipt_final).read_bytes())
    assert receipt["artifact"] == "canonical_strategic_static_optimizer_v2_public_receipt"
    assert receipt["schema_version"] == "2.0"
    assert (tmp_path / config.ledger_final).read_bytes() == ledger_raw
    assert calls.execute == 1


def test_production_config_is_exact_v10_namespace_gate_and_predecessor_binding() -> None:
    config = runner.PRODUCTION_CONFIG
    assert config.contract_path == (
        "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v10-root-import-closure-2026-08-11.json"
    )
    assert config.contract_sha256 == (
        "24aacec099ec4c2cede1e87c2eaac309194693ca9ba9ec9eb51a9efe33b0e3d3"
    )
    assert config.contract_review_path == (
        "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v10-independent-review-2026-08-11.json"
    )
    assert config.contract_review_sha256 == (
        "3ab3da318045c9f45f4a6cff1f7dacc4b4cb9c5145b77e2e7f7db4440257fdd4"
    )
    assert config.implementation_paths == (
        "services/api/app/__init__.py",
        "services/api/app/fund_policy/__init__.py",
        "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
        "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py",
        "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py",
        "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v2.py",
        "services/api/scripts/run_canonical_strategic_static_optimizer_v2.py",
        "services/api/tests/test_canonical_strategic_runtime_v5.py",
        "services/api/tests/test_canonical_strategic_runtime_v5_boundaries.py",
        "services/api/tests/test_canonical_strategic_static_optimizer_executor_v2.py",
        "services/api/tests/test_run_canonical_strategic_static_optimizer_v2.py",
    )
    assert (runner.ROOT / "services/api/app/__init__.py").read_bytes() == b""
    assert (
        config.ledger_final,
        config.ledger_pending,
        config.receipt_final,
        config.receipt_pending,
        config.state_final,
        config.state_initial_pending,
        config.state_next,
    ) == (
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v2.jsonl",
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-primary-ledger-v2.jsonl.pending",
        "docs/fund/canonical-strategic-static-optimizer-v2-public-receipt-2026-08-11.json",
        "docs/fund/canonical-strategic-static-optimizer-v2-public-receipt-2026-08-11.json.pending",
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-v2.run-state.json",
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-v2.run-state.json.pending",
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund/canonical-strategic-static-optimizer-v2.run-state.json.next",
    )
    required = {
        "docs/fund/canonical-strategic-static-optimizer-v1-public-receipt-2026-08-11.json",
        "docs/fund/canonical-strategic-static-optimizer-v1-terminal-failure-independent-review-2026-08-11.json",
        "docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-v1-public-result-2026-08-11.json",
        "docs/fund/canonical-strategic-static-optimizer-failure-diagnostic-v1-terminal-independent-review-2026-08-11.json",
        "docs/fund/canonical-strategic-static-path-validator-diagnostic-v1-public-result-2026-08-11.json",
        "docs/fund/canonical-strategic-static-path-validator-diagnostic-v1-terminal-independent-review-2026-08-11.json",
        "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v8-dependency-closure-2026-08-11.json",
        "docs/fund/canonical-strategic-static-optimizer-ledger-contract-v9-import-closure-2026-08-11.json",
        config.contract_path,
        config.contract_review_path,
    }
    assert required <= set(config.governance_bindings)


def test_fund_policy_lazy_exports_preserve_api_and_cache_values() -> None:
    code = r'''
import importlib
import sys

import app.fund_policy as package

expected = [
    "MandateInputs", "PolicySnapshot", "ValidationIssue", "build_policy_snapshot",
    "policy_for_aum", "validate_policy_definition", "DeploymentInputs",
    "DeploymentPlan", "build_deployment_plan", "evaluate_allocation_regret",
    "TournamentCandidate", "TournamentConfig", "default_candidates",
    "run_tournament", "DEFAULT_OWNER_PROFILE_PATH", "OwnerProfile",
    "load_owner_profile", "validate_owner_profile",
    "DEFAULT_MEASUREMENT_PROFILE_PATH", "MeasurementProfile",
    "assess_measurement_profile", "load_measurement_profile",
    "measurement_profile_from_payload", "validate_measurement_profile",
]
sources = {
    **{name: "policy" for name in expected[:6]},
    **{name: "deployment" for name in expected[6:10]},
    **{name: "tournament" for name in expected[10:14]},
    **{name: "owner_config" for name in expected[14:18]},
    **{name: "measurement_config" for name in expected[18:]},
}
assert package.__all__ == expected
for name in expected:
    first = getattr(package, name)
    source = importlib.import_module(f"app.fund_policy.{sources[name]}")
    assert first is getattr(source, name)
    assert package.__dict__[name] is first
    assert getattr(package, name) is first
try:
    package.not_an_export
except AttributeError as exc:
    assert "not_an_export" in str(exc)
else:
    raise AssertionError("unknown package attribute was accepted")
'''
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_canonical_import_graph_does_not_load_unrelated_policy_modules() -> None:
    code = r'''
import importlib
import importlib.util
import pathlib
import sys

forbidden = {
    "app.fund_policy.policy",
    "app.fund_policy.deployment",
    "app.fund_policy.tournament",
    "app.fund_policy.owner_config",
    "app.fund_policy.measurement_config",
}
modules = (
    "app.fund_policy.canonical_strategic_runtime_v5",
    "app.fund_policy.canonical_strategic_private_adapter_v1",
    "app.fund_policy.canonical_strategic_static_optimizer_executor_v1",
    "app.fund_policy.canonical_strategic_static_optimizer_executor_v2",
)
for module in modules:
    importlib.import_module(module)
    assert forbidden.isdisjoint(sys.modules), (module, forbidden & set(sys.modules))

script = pathlib.Path.cwd() / "scripts/run_canonical_strategic_static_optimizer_v2.py"
spec = importlib.util.spec_from_file_location("synthetic_v10_runner_import", script)
assert spec is not None and spec.loader is not None
runner_module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = runner_module
spec.loader.exec_module(runner_module)
assert forbidden.isdisjoint(sys.modules), forbidden & set(sys.modules)
'''
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_v2_namespace_does_not_read_mutate_or_block_on_v1_output_names(tmp_path: Path) -> None:
    config, operations, _, _ = _fixture(tmp_path)
    v1_files = [
        tmp_path / "v1/ledger.jsonl",
        tmp_path / "v1/receipt.json",
        tmp_path / "v1/state.json",
    ]
    for path in v1_files:
        _write(path, b"immutable V1 terminal evidence\n")
    before = {path: path.read_bytes() for path in v1_files}
    assert runner.run(config, operations)["state"] == "PUBLIC_COMPLETE"
    assert {path: path.read_bytes() for path in v1_files} == before


@pytest.mark.parametrize(
    "point,terminal",
    [
        ("initial_pending_written", "PUBLIC_FAILED"),
        ("started_published", "PUBLIC_FAILED"),
        ("private_lineage_read", "PUBLIC_FAILED"),
        ("private_panel_read", "PUBLIC_FAILED"),
        ("ledger_pending_written", "PUBLIC_COMPLETE"),
        ("state_next_written:LEDGER_PENDING", "PUBLIC_COMPLETE"),
        ("state_adopted:LEDGER_PENDING", "PUBLIC_COMPLETE"),
        ("ledger_published", "PUBLIC_COMPLETE"),
        ("state_next_written:LEDGER_COMPLETE", "PUBLIC_COMPLETE"),
        ("state_adopted:LEDGER_COMPLETE", "PUBLIC_COMPLETE"),
        ("receipt_pending_written", "PUBLIC_COMPLETE"),
        ("state_next_written:RECEIPT_PENDING", "PUBLIC_COMPLETE"),
        ("state_adopted:RECEIPT_PENDING", "PUBLIC_COMPLETE"),
        ("receipt_published", "PUBLIC_COMPLETE"),
        ("state_next_written:PUBLIC_COMPLETE", "PUBLIC_COMPLETE"),
        ("state_adopted:PUBLIC_COMPLETE", "PUBLIC_COMPLETE"),
    ],
)
def test_full_v4_crash_windows_recover_without_retry(
    tmp_path: Path, point: str, terminal: str
) -> None:
    def crash(name):
        if name == point:
            raise Crash

    config, operations, initial_calls, ledger_raw = _fixture(tmp_path, checkpoint=crash)
    with pytest.raises(Crash):
        runner.run(config, operations)
    recovery_calls = Calls()
    state = runner.run(config, _recovery(recovery_calls, ledger_raw))
    assert state["state"] == terminal
    assert recovery_calls.private == recovery_calls.execute == 0
    assert initial_calls.execute <= 1


def test_post_ledger_ordinary_exception_rereads_authoritative_state(tmp_path: Path) -> None:
    raised = False

    def interrupt(name):
        nonlocal raised
        if name == "state_adopted:LEDGER_PENDING" and not raised:
            raised = True
            raise RuntimeError("after authoritative ledger pending")

    config, operations, calls, _ = _fixture(tmp_path, checkpoint=interrupt)
    assert runner.run(config, operations)["state"] == "PUBLIC_COMPLETE"
    assert calls.execute == 1


def test_execution_failure_is_terminal_and_never_retried(tmp_path: Path) -> None:
    config, operations, calls, ledger_raw = _fixture(tmp_path)

    def fail(_value):
        calls.execute += 1
        raise ValueError("synthetic")

    operations = runner.Operations(**{**operations.__dict__, "execute": fail})
    assert runner.run(config, operations)["state"] == "PUBLIC_FAILED"
    recovery_calls = Calls()
    assert runner.run(config, _recovery(recovery_calls, ledger_raw))["state"] == "PUBLIC_FAILED"
    assert recovery_calls.private == recovery_calls.execute == 0
    assert not (tmp_path / config.ledger_final).exists()


def test_valid_pending_ledger_is_recovered_and_invalid_pending_fails(tmp_path: Path) -> None:
    config, operations, _, ledger_raw = _fixture(
        tmp_path,
        checkpoint=lambda name: (_ for _ in ()).throw(Crash())
        if name == "ledger_pending_written"
        else None,
    )
    with pytest.raises(Crash):
        runner.run(config, operations)
    calls = Calls()
    assert runner.run(config, _recovery(calls, ledger_raw))["state"] == "PUBLIC_COMPLETE"
    assert calls.private == 0

    other = tmp_path / "invalid"
    config, operations, _, ledger_raw = _fixture(
        other,
        checkpoint=lambda name: (_ for _ in ()).throw(Crash())
        if name == "started_published"
        else None,
    )
    with pytest.raises(Crash):
        runner.run(config, operations)
    _write(other / config.ledger_pending, b"invalid\n")
    calls = Calls()
    assert runner.run(config, _recovery(calls, ledger_raw))["state"] == "PUBLIC_FAILED"
    assert calls.private == 0


def test_conflicting_publications_and_invalid_next_fail_closed(tmp_path: Path) -> None:
    config, operations, _, ledger_raw = _fixture(
        tmp_path,
        checkpoint=lambda name: (_ for _ in ()).throw(Crash())
        if name == "state_adopted:LEDGER_PENDING"
        else None,
    )
    with pytest.raises(Crash):
        runner.run(config, operations)
    _write(tmp_path / config.state_next, _canonical({"state": "forged"}))
    _write(tmp_path / config.ledger_final, b"conflict\n")
    calls = Calls()
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV2Error):
        runner.run(config, _recovery(calls, ledger_raw))
    assert not (tmp_path / config.state_next).exists()
    assert calls.private == 0


def test_gate_precedes_private_read_and_binds_eleven_files(tmp_path: Path) -> None:
    config, operations, calls, _ = _fixture(tmp_path)
    assert len(config.implementation_paths) == 11
    (tmp_path / config.implementation_paths[0]).write_text("changed\n")
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV2Error):
        runner.run(config, operations)
    assert calls.private == calls.execute == 0


def test_gate_rejects_duplicate_paths_and_malformed_bound_governance(
    tmp_path: Path,
) -> None:
    config, operations, calls, _ = _fixture(tmp_path)
    duplicated = replace(
        config,
        implementation_paths=(
            config.implementation_paths[0],
            *config.implementation_paths[:10],
        ),
    )
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV2Error):
        runner.run(duplicated, operations)
    assert calls.private == calls.execute == 0

    relative = next(iter(config.governance_bindings))
    malformed = _canonical({"artifact": "synthetic", "schema_version": 2})
    _write(tmp_path / relative, malformed)
    bindings = dict(config.governance_bindings)
    bindings[relative] = _hash(malformed)
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV2Error):
        runner.run(replace(config, governance_bindings=bindings), operations)
    assert calls.private == calls.execute == 0


def test_hash_bound_pretty_governance_is_accepted_but_duplicate_keys_fail(tmp_path: Path) -> None:
    config, operations, calls, _ = _fixture(tmp_path)
    relative = "gov/pretty.json"
    pretty = b'{\n  "artifact": "synthetic_pretty",\n  "schema_version": "1.0"\n}\n'
    _write(tmp_path / relative, pretty)
    bindings = {**config.governance_bindings, relative: _hash(pretty)}
    assert runner.run(replace(config, governance_bindings=bindings), operations)["state"] == "PUBLIC_COMPLETE"
    assert calls.execute == 1

    other = tmp_path / "duplicate"
    duplicate_config, duplicate_operations, duplicate_calls, _ = _fixture(other)
    duplicate = b'{"artifact":"first","artifact":"second"}\n'
    duplicate_relative = "gov/duplicate.json"
    _write(other / duplicate_relative, duplicate)
    duplicate_bindings = {
        **duplicate_config.governance_bindings,
        duplicate_relative: _hash(duplicate),
    }
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV2Error):
        runner.run(
            replace(duplicate_config, governance_bindings=duplicate_bindings),
            duplicate_operations,
        )
    assert duplicate_calls.private == duplicate_calls.execute == 0


def test_started_state_rejects_preexisting_receipt_even_with_valid_ledger(
    tmp_path: Path,
) -> None:
    config, operations, _, ledger_raw = _fixture(
        tmp_path,
        checkpoint=lambda name: (_ for _ in ()).throw(Crash())
        if name == "ledger_pending_written"
        else None,
    )
    with pytest.raises(Crash):
        runner.run(config, operations)
    _write(tmp_path / config.receipt_final, b"conflicting receipt\n")
    calls = Calls()
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV2Error):
        runner.run(config, _recovery(calls, ledger_raw))
    assert calls.private == calls.execute == 0


def test_terminal_receipt_ledger_bytes_must_match_terminal_state(tmp_path: Path) -> None:
    config, operations, _, ledger_raw = _fixture(tmp_path)
    runner.run(config, operations)
    receipt_path = tmp_path / config.receipt_final
    state_path = tmp_path / config.state_final
    receipt = json.loads(receipt_path.read_bytes())
    state = json.loads(state_path.read_bytes())
    receipt["ledger_bytes"] += 1
    receipt_raw = _canonical(receipt)
    state["public_receipt_sha256"] = _hash(receipt_raw)
    receipt_path.write_bytes(receipt_raw)
    state_path.write_bytes(_canonical(state))
    calls = Calls()
    with pytest.raises(runner.CanonicalStrategicStaticOptimizerRunnerV2Error):
        runner.run(config, _recovery(calls, ledger_raw))
    assert calls.private == calls.execute == 0


def test_terminal_recovery_is_idempotent_and_cleans_exact_residue(tmp_path: Path) -> None:
    config, operations, _, ledger_raw = _fixture(tmp_path)
    terminal = runner.run(config, operations)
    identities = runner._governance_gate(config)
    base = runner._base(config, identities)
    _write(tmp_path / config.receipt_pending, (tmp_path / config.receipt_final).read_bytes())
    _write(tmp_path / config.state_initial_pending, _canonical({**base, "state": "STARTED"}))
    calls = Calls()
    assert runner.run(config, _recovery(calls, ledger_raw)) == terminal
    assert not (tmp_path / config.receipt_pending).exists()
    assert not (tmp_path / config.state_initial_pending).exists()
    assert calls.private == 0


def test_fixed_private_read_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, operations, _, _ = _fixture(tmp_path)
    events = []
    original = runner._read

    def capture(path, **kwargs):
        if path == tmp_path / config.lineage_path:
            events.append("lineage")
        elif path == tmp_path / config.panel_path:
            events.append("panel")
        return original(path, **kwargs)

    monkeypatch.setattr(runner, "_read", capture)
    runner.run(config, operations)
    assert events == ["lineage", "panel"]
