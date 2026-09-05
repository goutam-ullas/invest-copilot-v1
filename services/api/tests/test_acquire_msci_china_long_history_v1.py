from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parents[1] / "scripts/acquire_msci_china_long_history_v1.py"
SPEC = spec_from_file_location("acquire_msci_china_long_history_v1", SCRIPT)
MODULE = module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_converted_csv_contract(tmp_path):
    path = tmp_path / "panel.csv"
    columns = ["Date"] + list(MODULE.INDEX_CODES)
    lines = [",,,", "Index Level :,Net", ",".join(columns)]
    lines.extend(f'"Jan 31, {2000 + index // 12}",' + ",".join(["100"] * len(MODULE.INDEX_CODES)) for index in range(260))
    lines.append("This information is the exclusive property of MSCI")
    path.write_text("\n".join(lines), encoding="utf-8")
    header, rows = MODULE.read_converted_csv(path)
    assert header == columns
    assert len(rows) == 260


def test_converted_csv_rejects_short_history(tmp_path):
    path = tmp_path / "short.csv"
    path.write_text("Date," + ",".join(MODULE.INDEX_CODES) + "\nJan 31, 2020,1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        MODULE.read_converted_csv(path)
