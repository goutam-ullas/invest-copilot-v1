from __future__ import annotations

import ast
import json
import os
from datetime import date, timedelta
from pathlib import Path

import openpyxl
import pytest

from scripts import run_d4_deep_history_outcomes_v4 as d4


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


def test_named_episode_recovery_cannot_absorb_later_unrelated_loss():
    result = d4.episode_recovery({1993: 0.10, 1994: 0.05, 1995: -0.20, 1996: 0.30}, (1994,))
    assert result == {"status": "NO_UNDERWATER_EPISODE", "duration_years": 0, "recovery_year": 1994}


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


def test_marker_modes_ignore_restrictive_umask(monkeypatch, tmp_path: Path):
    root = tmp_path / "private"
    monkeypatch.setattr(d4, "PRIVATE_ROOT", root)
    monkeypatch.setattr(d4, "MARKER", root / "attempt-consumed.json")
    monkeypatch.setattr(d4, "PUBLIC_RECEIPT", tmp_path / "public.json")
    monkeypatch.setattr(d4, "PUBLIC_MEMO", tmp_path / "memo.md")
    previous = os.umask(0o277)
    try:
        d4._create_marker("b" * 64)
    finally:
        os.umask(previous)
    assert root.stat().st_mode & 0o777 == 0o700
    assert (root / "attempt-consumed.json").stat().st_mode & 0o777 == 0o600


def test_visible_marker_failure_writes_both_receipts(monkeypatch, tmp_path: Path):
    root = tmp_path / "private"
    monkeypatch.setattr(d4, "PRIVATE_ROOT", root)
    monkeypatch.setattr(d4, "MARKER", root / "attempt-consumed.json")
    monkeypatch.setattr(d4, "PRIVATE_RECEIPT", root / "terminal-receipt.json")
    monkeypatch.setattr(d4, "PRIVATE_RESULT", root / "result.json")
    monkeypatch.setattr(d4, "PUBLIC_RECEIPT", tmp_path / "public.json")
    monkeypatch.setattr(d4, "PUBLIC_MEMO", tmp_path / "memo.md")
    monkeypatch.setattr(d4, "_validate_contract", lambda: "c" * 64)
    real_fsync = d4.os.fsync
    calls = {"count": 0}

    def fail_parent_once(descriptor):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("synthetic parent fsync failure")
        return real_fsync(descriptor)

    monkeypatch.setattr(d4.os, "fsync", fail_parent_once)
    assert d4.main() == 1
    assert (root / "attempt-consumed.json").exists()
    assert (root / "terminal-receipt.json").exists()
    assert (tmp_path / "public.json").exists()


def test_atomic_write_never_overwrites(tmp_path: Path):
    path = tmp_path / "receipt.json"
    d4.atomic_write(path, b"first")
    with pytest.raises(FileExistsError):
        d4.atomic_write(path, b"second")
    assert path.read_bytes() == b"first"


def test_estr_index_must_reconstruct_from_prior_rate_and_act_360():
    dates = [date(2020, 1, 2), date(2020, 1, 3), date(2020, 1, 8)]
    rates = [(dates[0], 1.0), (dates[1], 2.0), (dates[2], 3.0)]
    first = 100.0
    second = first * (1 + 0.01 / 360)
    third = second * (1 + 0.02 * 5 / 360)
    indexes = [(dates[0], first), (dates[1], second), (dates[2], third)]
    assert d4.validate_estr_compounding(rates, indexes)["validated_compounding_steps"] == 2
    indexes[-1] = (dates[-1], third + 0.01)
    with pytest.raises(ValueError, match="does not reproduce"):
        d4.validate_estr_compounding(rates, indexes)


def test_late_publication_failure_recovers_consistent_completed_receipts(monkeypatch, tmp_path: Path):
    root = tmp_path / "private"
    monkeypatch.setattr(d4, "PRIVATE_ROOT", root)
    monkeypatch.setattr(d4, "MARKER", root / "attempt-consumed.json")
    monkeypatch.setattr(d4, "PRIVATE_RECEIPT", root / "terminal-receipt.json")
    monkeypatch.setattr(d4, "PRIVATE_RESULT", root / "result.json")
    monkeypatch.setattr(d4, "PUBLIC_RECEIPT", tmp_path / "public.json")
    monkeypatch.setattr(d4, "PUBLIC_MEMO", tmp_path / "memo.md")
    monkeypatch.setattr(d4, "_validate_contract", lambda: "d" * 64)
    monkeypatch.setattr(d4, "calculate", lambda: ({"result": "synthetic"}, {"base_rates": {}}))
    real_atomic_write = d4.atomic_write
    failed = {"once": False}

    def fail_first_public_receipt(path, body, mode=0o600):
        if path == d4.PUBLIC_RECEIPT and not failed["once"]:
            failed["once"] = True
            raise OSError("synthetic late publication failure")
        return real_atomic_write(path, body, mode)

    monkeypatch.setattr(d4, "atomic_write", fail_first_public_receipt)
    assert d4.main() == 0
    private_body = (root / "terminal-receipt.json").read_bytes()
    private = json.loads(private_body)
    public = json.loads((tmp_path / "public.json").read_text())
    assert private["terminal_status"] == public["terminal_status"] == "completed"
    assert public["private_terminal_receipt_sha256"] == d4.sha256_bytes(private_body)
    assert public["publication_recovered_without_economic_rerun"] is True


def test_ken_french_total_return_arithmetic_is_verified():
    rows = ["month,mkt_rf,rf,market_total_return"]
    for year in range(2000, 2001):
        for month in range(1, 13):
            rows.append(f"{year}-{month:02d},0.01,0.001,0.011")
    body = ("\n".join(rows) + "\n").encode("ascii")
    with pytest.raises(ValueError, match="coverage differs"):
        d4.load_ken_french(body)
    bad = body.replace(b",0.011\n", b",0.012\n", 1)
    with pytest.raises(ValueError, match="arithmetic differs"):
        d4.load_ken_french(bad)


def test_correlation_states_exclude_year_without_outcome_and_group_comparators():
    assets = {"AAA": {}}
    common = {"AAA": {}}
    for offset, year in enumerate(range(2000, 2020)):
        row = {"equity": 0.01 * ((offset % 5) - 2), "bond": 0.005 * (((offset * 2) % 7) - 3), "bill_rate_proxy": 0.01, "inflation": 0.02}
        for name, weights in d4.COMPARATORS.items():
            row[name] = weights[0] * row["equity"] + weights[1] * row["bond"] + weights[2] * row["bill_rate_proxy"]
        assets["AAA"][year] = dict(row)
        common["AAA"][year] = dict(row)
    windows = d4.seven_year_windows(common)
    result = d4.correlation_regimes(common, assets, windows)
    assert sum(result["state_counts"].values()) == 10
    for state in ("NON_POSITIVE_CORRELATION", "POSITIVE_CORRELATION"):
        assert set(result["window_hurdle_rates"][state]) == set(d4.COMPARATORS)


def test_stress_reports_missing_fields_and_recomputes_common_episode_sample():
    years = [1929, 1930, 1931, 1932, 1945, 1946, 1947, 1948, 1972, 1973, 1974, 1993, 1994]
    common = {}
    assets = {}
    for country in ["A", "B", "C", "D", "E", "F"]:
        common[country] = {}
        assets[country] = {}
        for year in years:
            if country == "F" and year == 1931:
                continue
            row = {"equity": 0.03, "bond": 0.01, "bill_rate_proxy": 0.005, "inflation": 0.02}
            for name, weights in d4.COMPARATORS.items():
                row[name] = weights[0] * row["equity"] + weights[1] * row["bond"] + weights[2] * row["bill_rate_proxy"]
            common[country][year] = dict(row)
            assets[country][year] = dict(row)
    result = d4.panel_a_stress(common, assets)
    item = result["named_episodes"]["A2_balanced__COMMON_COMPARATOR"]["DEFLATION_1931"]
    assert item["exclusion_reasons"]["F"] == ["1931:A2_balanced_or_inflation_absent"]
    sensitivity = result["common_episode_country_sensitivity"]["A2_balanced__COMMON_COMPARATOR"]
    assert sensitivity["status"] == "AVAILABLE"
    assert sensitivity["countries"] == ["A", "B", "C", "D", "E"]
    assert sensitivity["episode_statistics"]["BOND_SHOCK_1994"]["country_count"] == 5


def test_panel_b_results_carry_source_labels_and_completeness():
    result = d4.panel_b_stress({"world_bank_usd_gold_price_change": {1973: 0.10, 1974: 0.20}})
    episode = result["named_episodes"]["world_bank_usd_gold_price_change"]["STAGFLATION_1973_74"]
    assert episode["status"] == "COMPLETE"
    assert episode["unit"] == "decimal_USD_spot_price_change"
    assert "no ETC" in episode["construction"]


def test_invalid_return_fails_closed():
    with pytest.raises(ValueError, match="invalid return"):
        d4.compound([0.1, -1.0])


def test_jst_bill_rate_is_already_decimal_and_not_divided_again():
    countries = {
        "AAA": {
            1999: {"eq_tr": 0.0, "bond_tr": 0.0, "bill_rate": 0.01, "cpi": 100.0},
            2000: {"eq_tr": 0.08, "bond_tr": 0.04, "bill_rate": 0.0216, "cpi": 102.0},
        }
    }
    common, assets = d4.build_panel_a(countries)
    assert assets["AAA"][2000]["bill_rate_proxy"] == pytest.approx(0.0216)
    assert common["AAA"][2000]["A0_bill_rate_proxy"] == pytest.approx(0.0216)


def test_normalized_ken_french_decimals_are_not_divided_again():
    rows = ["month,mkt_rf,rf,market_total_return"]
    year, month = 1926, 7
    for _ in range(1200):
        rows.append(f"{year}-{month:02d},0.01,0.001,0.011")
        month += 1
        if month == 13:
            year += 1
            month = 1
    annual = d4.load_ken_french(("\n".join(rows) + "\n").encode("ascii"))
    assert annual[1927] == pytest.approx((1.011 ** 12) - 1.0)


def _write_aqr_workbook(path: Path, overrides: dict[tuple[int, int], float] | None = None):
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Commodities for the Long Run"
    sheet.cell(11, 2).value = "Excess return of equal-weight commodities portfolio"
    year, month = 1877, 2
    for row in range(12, 12 + 1780):
        sheet.cell(row, 1).value = date(year, month, 1)
        sheet.cell(row, 2).value = (overrides or {}).get((year, month), 0.0)
        month += 1
        if month == 13:
            year += 1
            month = 1
    workbook.save(path)


def test_aqr_signed_monthly_excess_returns_compound_complete_years(tmp_path: Path):
    path = tmp_path / "aqr.xlsx"
    _write_aqr_workbook(path, {(1877, 2): -0.20, (1878, 1): 0.10, (1878, 2): -0.10})
    annual = d4.load_aqr(path)
    assert 1877 not in annual
    assert annual[1878] == pytest.approx(-0.01)


def test_aqr_return_at_or_below_minus_one_fails_closed(tmp_path: Path):
    path = tmp_path / "aqr.xlsx"
    _write_aqr_workbook(path, {(1900, 1): -1.0})
    with pytest.raises(ValueError, match="monthly excess return is invalid"):
        d4.load_aqr(path)


def test_marker_binds_semantic_sanity_and_convention_controls(monkeypatch, tmp_path: Path):
    root = tmp_path / "private"
    monkeypatch.setattr(d4, "PRIVATE_ROOT", root)
    monkeypatch.setattr(d4, "MARKER", root / "attempt-consumed.json")
    monkeypatch.setattr(d4, "PUBLIC_RECEIPT", tmp_path / "public.json")
    monkeypatch.setattr(d4, "PUBLIC_MEMO", tmp_path / "memo.md")
    d4._create_marker("e" * 64)
    marker = json.loads((root / "attempt-consumed.json").read_text())
    assert marker["content_sanity_sha256"] == d4.CONTENT_SANITY_SHA
    assert marker["content_sanity_review_sha256"] == d4.CONTENT_SANITY_REVIEW_SHA
    assert marker["return_convention_gate_sha256"] == d4.CONVENTION_GATE_SHA
    assert marker["return_convention_gate_review_sha256"] == d4.CONVENTION_GATE_REVIEW_SHA



def _ecb_csv(key: str, unit_field: str, unit: str, count: int, start: date, value: float) -> bytes:
    rows = [f"KEY,{unit_field},TIME_PERIOD,OBS_VALUE"]
    for offset in range(count):
        rows.append(f"{key},{unit},{(start + timedelta(days=offset)).isoformat()},{value}")
    return ("\n".join(rows) + "\n").encode("ascii")


def test_ecb_distinct_eonia_and_estr_unit_schemas_validate_end_to_end():
    eonia = _ecb_csv("EON.D.EONIA_TO.RATE", "UNIT", "PC", 5311, date(1999, 1, 4), 0.0)
    estr = _ecb_csv("EST.B.EU000A2X2A25.WT", "UNIT_MEASURE", "PC", 1751, date(2019, 10, 1), 0.0)
    index = _ecb_csv("EST.B.EU000A2QQF08.CI", "UNIT_MEASURE", "IX", 1751, date(2019, 10, 1), 100.0)
    result = d4.validate_ecb(eonia, estr, index)
    assert result["eonia"]["observations"] == 5311
    assert result["estr"]["observations"] == 1751
    assert result["estr_index"]["observations"] == 1751
    assert result["estr_index"]["maximum_absolute_reconstruction_error"] == 0.0

