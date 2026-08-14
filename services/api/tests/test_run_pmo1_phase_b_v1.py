from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def test_launcher_is_dormant_without_execution_authority(capsys):
    path = Path(__file__).parents[1] / "scripts" / "run_pmo1_phase_b_v1.py"
    spec = importlib.util.spec_from_file_location("run_pmo1_phase_b_v1", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    assert module.EXECUTION_AUTHORIZATION_SHA256 is None
    assert module.REVIEWED_BINDINGS_SHA256 is None
    assert module.REVIEWED_EXECUTION_BINDINGS is None
    assert module.main() == 77
    assert "not authorized" in capsys.readouterr().err
    assert module.runner.V9_V13_CONSTRUCTION_ACCEPTANCE_SHA256 == (
        "58be4c74104c5c5b0c85043598229ba3c0bca777c7a38b99b07d37df3481f549")


def test_dormant_consumer_binds_exact_production_paths_and_reads_nothing(monkeypatch):
    path = Path(__file__).parents[1] / "scripts" / "run_pmo1_phase_b_v1.py"
    spec = importlib.util.spec_from_file_location("run_pmo1_phase_b_v1_paths", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    reads = {"count": 0}
    monkeypatch.setattr(module.runner, "read_bound_production_input", lambda *_args, **_kwargs: reads.__setitem__("count", reads["count"] + 1))
    bindings = module.ReviewedExecutionBindings("1" * 64, "2" * 64, "3" * 64,
        {item: "4" * 64 for item in module.runner.IMPLEMENTATION_PATHS}, "2026-08-12T00:00:00.000000Z")
    with pytest.raises(module.runner.PMO1PhaseBRunnerError):
        module.execute_reviewed(bindings)
    assert reads["count"] == 0
    assert module.runner.PREFIX_PANEL_PATH.is_absolute()
    assert module.runner.PREFIX_MANIFEST_PATH.is_absolute()
    assert module.runner.FORECAST_PANEL_PATH.is_absolute()
    assert module.runner.LINEAGE_DOCUMENT_PATH.is_absolute()
    assert module.runner.RUNNER_PRIVATE_ROOT.is_absolute()
    assert module.runner.RUNNER_STATE_ROOT.is_absolute()
    assert module.runner.RUNNER_PUBLIC_ROOT.is_absolute()
