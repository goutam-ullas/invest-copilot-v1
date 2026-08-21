import importlib.util
from pathlib import Path


PATH = Path(__file__).parents[1] / "scripts/build_f11_prospective_ledger_baseline_v1.py"
SPEC = importlib.util.spec_from_file_location("f11_ledger", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_all_declared_sources_are_fixed_files():
    assert MODULE.SOURCES
    assert all(path.is_file() for path in MODULE.SOURCES.values())


def test_output_is_inside_prospective_ledger():
    assert MODULE.OUTPUT.parent.name == "f11-prospective-ledger"
