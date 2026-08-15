from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import run_d4_v6_deep_history as runner


pytestmark = pytest.mark.unit


def _redirect(monkeypatch, tmp_path: Path):
    root = tmp_path / "private"
    monkeypatch.setattr(runner, "PRIVATE_ROOT", root)
    monkeypatch.setattr(runner, "MARKER", root / "attempt-consumed.json")
    monkeypatch.setattr(runner, "PRIVATE_RESULT", root / "result.json")
    monkeypatch.setattr(runner, "PRIVATE_TERMINAL", root / "terminal-receipt.json")
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", tmp_path / "public.json")
    monkeypatch.setattr(runner, "PUBLIC_AGGREGATE", tmp_path / "aggregate.json")
    monkeypatch.setattr(runner, "PUBLIC_RESULT", tmp_path / "result.md")
    return root


def test_marker_is_consumed_before_input_and_retry_is_closed(monkeypatch, tmp_path: Path):
    root = _redirect(monkeypatch, tmp_path)
    runner.create_marker("a" * 64)
    marker = json.loads((root / "attempt-consumed.json").read_text())
    assert marker["status"] == "consumed_before_input_open"
    assert marker["runner_sha256"] == "a" * 64
    with pytest.raises(FileExistsError, match="retry prohibited"):
        runner.create_marker("a" * 64)


def test_atomic_write_never_overwrites(tmp_path: Path):
    path = tmp_path / "value.json"
    runner.atomic_write(path, b"first", 0o600)
    with pytest.raises(FileExistsError):
        runner.atomic_write(path, b"second", 0o600)
    assert path.read_bytes() == b"first"


def test_contract_binds_all_six_predecessors():
    assert len(runner.PUBLIC_BINDINGS) == 6
    assert {path.name for path, _ in runner.PUBLIC_BINDINGS} == {
        "master-plan-v6-risk-tolerance-agnostic-frontier-2026-08-15.md",
        "master-plan-v6-risk-tolerance-agnostic-frontier-independent-review-2026-08-15.md",
        "d4-deep-history-outcome-preregistration-2026-08-15.md",
        "d4-deep-history-outcome-v4-terminal-independent-review-2026-08-15.md",
        "d4-return-convention-reconciliation-gate-2026-08-15.md",
        "d4-source-content-sanity-v1-2026-08-15.md",
    }
    assert len(runner.V1_BINDINGS) == 3
    assert len(runner.V2_BINDINGS) == 7
    assert runner.ATTEMPT_ID.endswith("v3")
    assert "d4-v6-seven-point-v3" in str(runner.PRIVATE_ROOT)


def test_synthetic_main_writes_completed_outputs(monkeypatch, tmp_path: Path):
    root = _redirect(monkeypatch, tmp_path)
    source = tmp_path / "source.csv"
    source.write_bytes(b"synthetic")
    monkeypatch.setattr(runner, "SOURCE", source)
    monkeypatch.setattr(runner, "SOURCE_SHA", runner.sha256_path(source))
    monkeypatch.setattr(runner, "validate_public_contract", lambda: "b" * 64)
    aggregate = {
        "coverage": {"countries": ["AAA"], "source_country_count": 18, "analytical_country_count": 16, "eligible_country_years": 1, "seven_year_windows": 1, "ten_year_windows": 1},
        "base_rates": {
            str(horizon): {point: {
                "INFLATION_PLUS_3_CLEARANCE": {"equal_country_rate": 0.5},
                "BILL_RATE_PROXY_PLUS_2_5_CLEARANCE": {"equal_country_rate": 0.4},
            } for point in runner.kernel.POINTS} for horizon in (7, 10)
        },
    }
    monkeypatch.setattr(runner.kernel, "calculate", lambda _body: ({"private": True}, aggregate))
    assert runner.main() == 0
    assert (root / "result.json").exists()
    assert (tmp_path / "aggregate.json").exists()
    assert json.loads((tmp_path / "public.json").read_text())["terminal_status"] == "completed"
    memo = (tmp_path / "result.md").read_text()
    assert "- Source countries: 18" in memo
    assert "- Analytical countries: 16" in memo
    assert "R04" in memo


def test_failure_after_marker_writes_value_minimized_receipts(monkeypatch, tmp_path: Path):
    root = _redirect(monkeypatch, tmp_path)
    source = tmp_path / "source.csv"
    source.write_bytes(b"wrong")
    monkeypatch.setattr(runner, "SOURCE", source)
    monkeypatch.setattr(runner, "validate_public_contract", lambda: "c" * 64)
    assert runner.main() == 1
    private = json.loads((root / "terminal-receipt.json").read_text())
    public = json.loads((tmp_path / "public.json").read_text())
    assert private["terminal_status"] == public["terminal_status"] == "failed"
    assert "wrong" not in json.dumps(public)


def test_memo_publication_failure_cannot_leave_completed_public_receipt(monkeypatch, tmp_path: Path):
    _redirect(monkeypatch, tmp_path)
    source = tmp_path / "source.csv"
    source.write_bytes(b"synthetic")
    monkeypatch.setattr(runner, "SOURCE", source)
    monkeypatch.setattr(runner, "SOURCE_SHA", runner.sha256_path(source))
    monkeypatch.setattr(runner, "validate_public_contract", lambda: "d" * 64)
    aggregate = {
        "coverage": {"countries": ["AAA"], "source_country_count": 1, "analytical_country_count": 1, "eligible_country_years": 1, "seven_year_windows": 1, "ten_year_windows": 1},
        "base_rates": {str(horizon): {point: {
            "INFLATION_PLUS_3_CLEARANCE": {"equal_country_rate": 0.5},
            "BILL_RATE_PROXY_PLUS_2_5_CLEARANCE": {"equal_country_rate": 0.4},
        } for point in runner.kernel.POINTS} for horizon in (7, 10)},
    }
    monkeypatch.setattr(runner.kernel, "calculate", lambda _body: ({"private": True}, aggregate))
    real_write = runner.atomic_write

    def fail_memo(path, body, mode):
        if path == runner.PUBLIC_RESULT:
            raise OSError("synthetic memo failure")
        return real_write(path, body, mode)

    monkeypatch.setattr(runner, "atomic_write", fail_memo)
    assert runner.main() == 1
    receipt = json.loads((tmp_path / "public.json").read_text())
    assert receipt["terminal_status"] == "failed"


def test_final_receipt_failure_is_consistent_and_publication_only_recoverable(monkeypatch, tmp_path: Path):
    root = _redirect(monkeypatch, tmp_path)
    source = tmp_path / "source.csv"
    source.write_bytes(b"synthetic")
    monkeypatch.setattr(runner, "SOURCE", source)
    monkeypatch.setattr(runner, "SOURCE_SHA", runner.sha256_path(source))
    monkeypatch.setattr(runner, "validate_public_contract", lambda: "e" * 64)
    aggregate = {
        "coverage": {"countries": ["AAA"], "source_country_count": 1, "analytical_country_count": 1, "eligible_country_years": 1, "seven_year_windows": 1, "ten_year_windows": 1},
        "base_rates": {str(horizon): {point: {
            "INFLATION_PLUS_3_CLEARANCE": {"equal_country_rate": 0.5},
            "BILL_RATE_PROXY_PLUS_2_5_CLEARANCE": {"equal_country_rate": 0.4},
        } for point in runner.kernel.POINTS} for horizon in (7, 10)},
    }
    monkeypatch.setattr(runner.kernel, "calculate", lambda _body: ({"private": True}, aggregate))
    real_write = runner.atomic_write

    def fail_receipt(path, body, mode):
        if path == runner.PUBLIC_RECEIPT:
            raise OSError("synthetic final receipt failure")
        return real_write(path, body, mode)

    monkeypatch.setattr(runner, "atomic_write", fail_receipt)
    assert runner.main() == 1
    assert json.loads((root / "terminal-receipt.json").read_text())["terminal_status"] == "completed"
    assert not (tmp_path / "public.json").exists()

    monkeypatch.setattr(runner, "atomic_write", real_write)
    assert runner.recover_public_receipt() is True
    recovered = json.loads((tmp_path / "public.json").read_text())
    assert recovered["terminal_status"] == "completed"
    assert recovered["publication_recovered_without_economic_rerun"] is True


def test_publication_recovery_rejects_mutated_terminal_authority(monkeypatch, tmp_path: Path):
    root = _redirect(monkeypatch, tmp_path)
    runner_sha = "f" * 64
    monkeypatch.setattr(runner, "validate_public_contract", lambda: runner_sha)
    root.mkdir(mode=0o700)
    (root / "result.json").write_bytes(b"{}\n")
    (tmp_path / "aggregate.json").write_bytes(b"{}\n")
    (tmp_path / "result.md").write_bytes(b"result\n")
    terminal = runner.terminal_receipt(
        "completed", runner_sha,
        aggregate_sha256=runner.sha256_path(tmp_path / "aggregate.json"),
        private_result_sha256=runner.sha256_path(root / "result.json"),
        public_result_sha256=runner.sha256_path(tmp_path / "result.md"),
        source_sha256=runner.SOURCE_SHA,
    )
    terminal["authority"]["trades"] = True
    (root / "terminal-receipt.json").write_bytes(runner.canonical_json(terminal))
    with pytest.raises(ValueError, match="private terminal differs"):
        runner.recover_public_receipt()
    assert not (tmp_path / "public.json").exists()
