from __future__ import annotations

import ast
import pathlib

from app.fund_policy import pmo1_phase_a_v3_climatology_diagnostic_v1 as diagnostic
from scripts import run_pmo1_phase_a_v3_climatology_diagnostic_v1 as script


def test_script_is_thin_fixed_entrypoint(monkeypatch):
    calls = []
    monkeypatch.setattr(script.diagnostic, "main", lambda: calls.append(True) or 0)
    assert script.main() == 0
    assert calls == [True]


def test_script_uses_exact_isolated_runtime_import_root():
    assert pathlib.Path(script.__file__).resolve() == diagnostic.ROOT / "services/api/scripts/run_pmo1_phase_a_v3_climatology_diagnostic_v1.py"
    assert "${PROJECT_ROOT}/services/api" in script.sys.path


def test_implementation_has_no_network_database_feature_or_portfolio_capability():
    source = diagnostic.pathlib.Path(diagnostic.__file__).read_text()
    tree = ast.parse(source)
    forbidden_imports = {"asyncio", "http", "requests", "socket", "sqlalchemy", "subprocess", "urllib"}
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
    assert not imported & forbidden_imports
    for forbidden in ("feature-panel", "/positions", "/portfolio", "/accounts", "ibkr", "brokerage"):
        assert forbidden not in source.lower()
    assert '"orders": False' in source
    assert '"trades": False' in source


def test_exact_fixed_paths_and_snapshot_binding():
    assert diagnostic.SNAPSHOT_SHA256 == "d5b6736f2871b83576d98cc38d2e8575ddadc6603d5ad9689861382294ec1952"
    assert diagnostic.SNAPSHOT_BYTES == 156136
    assert diagnostic.OUTPUT.name == "PMO1-phase-A-v3-climatology-coverage-diagnostic-public-receipt-2026-08-12.json"
    assert [diagnostic.runner.relative_path(path) for path in diagnostic.IMPLEMENTATION_PATHS] == [
        "services/api/app/fund_policy/pmo1_phase_a_v3_climatology_diagnostic_v1.py",
        "services/api/scripts/run_pmo1_phase_a_v3_climatology_diagnostic_v1.py",
        "services/api/tests/test_pmo1_phase_a_v3_climatology_diagnostic_v1.py",
        "services/api/tests/test_run_pmo1_phase_a_v3_climatology_diagnostic_v1.py",
    ]
