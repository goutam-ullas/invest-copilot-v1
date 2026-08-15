from __future__ import annotations

import csv
import hashlib

import pytest

from app.fund_policy import strategic_measurement_d7_benchmarks as d7b
from scripts import construct_d7_gross_benchmark_panel as panel_runner


def _write(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("date", "value"))
        writer.writerows(rows)


def test_manifest_forces_value_and_unit_sanity(tmp_path):
    path = tmp_path / "source.csv"
    _write(path, [("2026-01-01", 100), ("2026-01-02", 101), ("2026-01-03", 99)])
    manifest = d7b.source_manifest(
        path,
        source_id="test",
        units_interpretation="positive total-return index level",
        return_convention="total_return",
        rights_label="owner_private_research",
        sample_size=2,
    )
    assert manifest["period"]["observation_count"] == 3
    assert manifest["content_sanity"]["first_observations"][0]["value"] == 100
    assert manifest["content_sanity"]["sign_distribution"] == {"negative": 0, "zero": 0, "positive": 3}
    assert manifest["content_sanity"]["reviewer_must_countersign_values_and_units"] is True


def test_exact_date_eur_monthly_and_balanced_construction():
    usd = [("2026-01-30", 110), ("2026-02-27", 121), ("2026-03-31", 133.1)]
    fx = [("2026-01-30", 1.1), ("2026-02-27", 1.1), ("2026-03-31", 1.1)]
    equity = d7b.monthly_returns(d7b.exact_date_divide(usd, fx))
    bonds = [("2026-02", 0.0), ("2026-03", 0.05)]
    assert [month for month, _ in equity] == ["2026-02", "2026-03"]
    assert [value for _, value in equity] == pytest.approx([0.1, 0.1])
    balanced = d7b.balanced_60_40(equity, bonds)
    assert [month for month, _ in balanced] == ["2026-02", "2026-03"]
    assert [value for _, value in balanced] == pytest.approx([0.06, 0.08])


def test_common_date_month_end_never_combines_different_anchor_dates():
    left = [("2026-01-29", 1), ("2026-01-30", 2), ("2026-02-27", 3)]
    right = [("2026-01-29", 10), ("2026-01-31", 20), ("2026-02-27", 30)]
    assert d7b.common_date_month_end_levels(left, right) == [
        ("2026-01-29", [1, 10]), ("2026-02-27", [3, 30]),
    ]


def test_volatility_match_uses_only_prior_months_and_never_leverages():
    months = [(f"2024-{month:02d}", (month % 3 - 1) / 100) for month in range(1, 13)]
    months += [(f"2025-{month:02d}", (month % 3 - 1) / 100) for month in range(1, 13)]
    months += [("2026-01", 0.02)]
    sp = [(month, value * 2) for month, value in months]
    cash = [(month, 0.001) for month, _ in months]
    result = d7b.volatility_matched_context(months, sp, cash, minimum_history=24)
    assert len(result) == 1
    assert result[0]["multiplier"] == pytest.approx(0.5)
    assert result[0]["return"] == pytest.approx(0.0205)


def test_decision_regret_is_bounded_to_frozen_alternatives():
    result = d7b.decision_regret(
        decision_id="D-1",
        chosen_id="R08",
        alternatives={"R08": [0.01, 0.01], "R10": [0.03, 0.01]},
        start_month="2026-09",
        end_month="2026-10",
    )
    assert result["admissible_alternative_ids"] == ["R08", "R10"]
    assert result["regret_percentage_points"] > 0
    assert result["authority"]["trades"] is False


def test_sources_reject_nonpositive_or_duplicate_levels(tmp_path):
    path = tmp_path / "bad.csv"
    _write(path, [("2026-01-01", 1), ("2026-01-01", 0)])
    with pytest.raises(ValueError):
        d7b.load_daily_levels(path)


def test_panel_consumer_authenticates_source_bytes_before_use(tmp_path):
    source = tmp_path / "source.csv"
    source.write_bytes(b"date,value\n2026-01-01,1\n")
    package = {"sources": [{
        "source_id": "source",
        "source_path": str(source),
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
    }]}
    assert panel_runner.verified_source_paths(package) == {"source": source}
    source.write_bytes(b"date,value\n2026-01-01,2\n")
    with pytest.raises(RuntimeError, match="source bytes differ"):
        panel_runner.verified_source_paths(package)


def test_panel_repeats_all_closed_authority_fields():
    assert panel_runner.PANEL_AUTHORITY == {
        "selection": False,
        "ranking": False,
        "metric_admission": False,
        "automatic_portfolio_use": False,
        "allocation": False,
        "deployment": False,
        "orders": False,
        "trades": False,
    }
