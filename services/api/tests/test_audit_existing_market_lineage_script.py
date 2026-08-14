"""Static safety checks for the read-only market-lineage audit command."""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.audit_existing_market_lineage import _factor_symbols


REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "services/api/scripts/audit_existing_market_lineage.py"
BINDING = REPO_ROOT / "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-v2.json"


def test_bound_market_symbols_are_discovered_without_substitution():
    assert _factor_symbols(BINDING) == ["SPY", "USO", "XLK"]


def test_audit_imports_no_market_provider_client_and_contains_no_write_sql():
    source = SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert not imported.intersection({"yfinance", "fmp", "polygon", "ibapi", "requests", "urllib"})
    upper = source.upper()
    assert "SET TRANSACTION READ ONLY" in upper
    for statement in ("INSERT INTO", "UPDATE ", "DELETE FROM", "CREATE TABLE", "ALTER TABLE", "DROP TABLE"):
        assert statement not in upper
