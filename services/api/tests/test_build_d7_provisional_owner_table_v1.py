import importlib.util
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "services/api/scripts/build_d7_provisional_owner_table_v1.py"


def load_module():
    spec = importlib.util.spec_from_file_location("build_d7_provisional_owner_table_v1", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(module)
    return module


def test_builder_emits_non_selecting_four_point_view(tmp_path):
    module = load_module()
    module.OUT = tmp_path / "result.json"
    module.MEMO = tmp_path / "result.md"
    assert module.main() == 0
    result = json.loads(module.OUT.read_text())
    assert [row["point_id"] for row in result["points"]] == ["R08", "R10", "R12", "R14"]
    assert all(row["selection_status"] == "NOT_SELECTED" for row in result["points"])
    assert not any(result["authority"].values())
    assert all(row["modern_2012_2026"]["independent_ten_year_windows_maximum"] == 1 for row in result["points"])
    assert "broad_commodities" in result["points"][0]["provisional_entry_cost"]["missing_sleeves"]
    assert "no risk point selected" in module.MEMO.read_text()
