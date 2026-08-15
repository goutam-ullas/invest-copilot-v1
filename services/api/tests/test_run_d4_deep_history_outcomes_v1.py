from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from scripts import run_d4_deep_history_outcomes_v1 as d4


pytestmark = pytest.mark.unit


def test_runner_is_one_self_contained_economic_implementation():
    tree = ast.parse(Path(d4.__file__).read_text())
    imported = {
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    } | {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert imported <= {
        "__future__", "collections", "csv", "datetime", "hashlib", "io",
        "json", "math", "numpy", "openpyxl", "os", "pathlib", "typing",
    }


def test_seven_year_hurdles_use_compounded_wealth():
    rows = {}
    for year in range(2000, 2007):
        row = {"equity": 0.08, "bond": 0.08, "bill_rate_proxy": 0.01, "inflation": 0.02}
        for name, weights in d4.COMPARATORS.items():
            row[name] = weights[0] * row["equity"] + weights[1] * row["bond"] + weights[2] * row["bill_rate_proxy"]
        rows[year] = row
    windows = d4.seven_year_windows({"AAA": rows})
    balanced = next(item for item in windows if item["comparator"] == "A2_balanced")
    assert balanced["INFLATION_PLUS_3_SUCCESS"] is True
    assert balanced["BILL_RATE_PROXY_PLUS_2_5_SUCCESS"] is True


def test_nonconsecutive_years_never_form_a_window():
    row = {"equity": 0.05, "bond": 0.02, "bill_rate_proxy": 0.01, "inflation": 0.02}
    for name, weights in d4.COMPARATORS.items():
        row[name] = weights[0] * row["equity"] + weights[1] * row["bond"] + weights[2] * row["bill_rate_proxy"]
    years = [2000, 2001, 2002, 2004, 2005, 2006, 2007]
    assert d4.seven_year_windows({"AAA": {year: dict(row) for year in years}}) == []


def test_exhaustive_recovery_and_terminal_censoring_are_exact():
    completed = d4.exhaustive_metrics({2000: -0.20, 2001: 0.25})
    assert completed["deepest_drawdown"]["drawdown"] == pytest.approx(-0.20)
    assert completed["longest_completed_recovery"]["duration_years"] == 1
    assert completed["longest_including_censored"]["terminal_censored"] is False
    censored = d4.exhaustive_metrics({2000: -0.20, 2001: 0.10})
    assert censored["longest_including_censored"] == {
        "duration_years": 2, "peak_year": 1999, "recovery_year": None,
        "terminal_censored": True,
    }


def test_episode_drawdown_includes_initial_wealth():
    result = d4.episode_metrics({1994: -0.10}, (1994,))
    assert result is not None
    assert result["maximum_drawdown"] == pytest.approx(-0.10)


def test_level_change_requires_preceding_december_and_twelve_months():
    levels = {(1999, 12): 100.0}
    for month in range(1, 13):
        levels[(2000, month)] = 100.0 + month
    annual = d4.annual_level_changes(levels)
    assert annual[2000] == pytest.approx(112.0 / 100.0 - 1.0)
    del levels[(2000, 6)]
    assert 2000 not in d4.annual_level_changes(levels)


def _bootstrap_entries():
    entries = []
    for country_index in range(5):
        country = f"C{country_index}"
        for end_year in range(1900, 1930):
            entries.append({
                "country": country,
                "end_year": end_year,
                "comparator": "A2_balanced",
                "INFLATION_PLUS_3_SUCCESS": (end_year + country_index) % 3 != 0,
                "BILL_RATE_PROXY_PLUS_2_5_SUCCESS": True,
            })
    return entries


def test_bootstrap_is_deterministic_and_uses_same_eligible_population():
    entries = _bootstrap_entries()
    first = d4.bootstrap_interval(entries, "A2_balanced", "INFLATION_PLUS_3_SUCCESS", replicates=100)
    second = d4.bootstrap_interval(entries, "A2_balanced", "INFLATION_PLUS_3_SUCCESS", replicates=100)
    assert first == second
    assert first["eligible_countries"] == ["C0", "C1", "C2", "C3", "C4"]


def test_one_shot_marker_precedes_retry_and_binds_runner(monkeypatch, tmp_path: Path):
    root = tmp_path / "private"
    monkeypatch.setattr(d4, "PRIVATE_ROOT", root)
    monkeypatch.setattr(d4, "MARKER", root / "attempt-consumed.json")
    monkeypatch.setattr(d4, "PUBLIC_RECEIPT", tmp_path / "public.json")
    monkeypatch.setattr(d4, "PUBLIC_MEMO", tmp_path / "memo.md")
    d4._create_marker("a" * 64)
    marker = json.loads((root / "attempt-consumed.json").read_text())
    assert marker["status"] == "consumed_before_input_open"
    assert marker["runner_sha256"] == "a" * 64
    with pytest.raises(FileExistsError, match="retry prohibited"):
        d4._create_marker("a" * 64)


def test_invalid_return_fails_closed():
    with pytest.raises(ValueError, match="invalid return"):
        d4.compound([0.1, -1.0])
