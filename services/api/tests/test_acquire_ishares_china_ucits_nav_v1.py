from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parents[1] / "scripts/acquire_ishares_china_ucits_nav_v1.py"
SPEC = spec_from_file_location("acquire_ishares_china_ucits_nav_v1", SCRIPT)
MODULE = module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_parse_performance_data_enforces_calendar_and_start_value():
    cells = ",".join(
        f"{{x:Date.UTC(2020,{index // 28},{index % 28 + 1}),y:Number(({10000 + index}).toFixed(2))}}"
        for index in range(280)
    )
    rows = MODULE.parse_performance_data(f"prefix var performanceData = [{cells}]; suffix")
    assert len(rows) == 280
    assert rows[0] == {"date": "2020-01-01", "growth_of_10000_usd": 10000.0}


def test_parse_performance_data_rejects_wrong_start_value():
    cells = ",".join(
        f"{{x:Date.UTC(2020,{index // 28},{index % 28 + 1}),y:Number(({9999 + index}).toFixed(2))}}"
        for index in range(280)
    )
    with pytest.raises(ValueError):
        MODULE.parse_performance_data(f"var performanceData = [{cells}];")
