from __future__ import annotations

import hashlib

import numpy as np
import pytest

from app.fund_policy import d1_v6_modern_risk as d1
from app.fund_policy import v6_modern_seven_point as v6


def _months(start_year: int, start_month: int, count: int) -> tuple[str, ...]:
    output = []
    year, month = start_year, start_month
    for _ in range(count):
        output.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year += 1
            month = 1
    return tuple(output)


LEDGER_SHA256 = hashlib.sha256(b"synthetic-v6-ledger").hexdigest()
SLEEVES = d1.SLEEVE_ORDER
POINT_IDS = ("R04", "R06", "R08", "R10", "R12", "R14", "R16")
ORIGINS = _months(2020, 1, 34)


@pytest.fixture(autouse=True)
def synthetic_ledger_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(v6, "POINT_IDS", POINT_IDS)
    monkeypatch.setattr(v6, "ORIGINS", ORIGINS)
    monkeypatch.setattr(v6, "validate_ledger", lambda _ledger: None)


def _path(point_id: str, variant: int, *, incomplete: bool = False) -> dict[str, object]:
    origins = ORIGINS
    offset = (variant - 67) / 100_000
    returns = [0.006 + offset + 0.012 * np.sin(index / 3) for index in range(len(origins))]
    returns[2] = -0.08 + offset
    returns[26] = -0.04 + offset
    equity = 0.20 + variant / 1_000
    weights = [[equity, 0.25, 0.15, 0.10, 0.05, 0.25 - variant / 1_000] for _ in origins]
    weights[-1] = [equity + 0.05, 0.20, 0.15, 0.10, 0.05, 0.25 - variant / 1_000]
    completed = len(origins) - 1 if incomplete else len(origins)
    return {
        "point_id": point_id,
        "variant_id": f"variant_{variant:03d}",
        "completed_origin_count": completed,
        "fund_returns": [f"{value:.12f}" for value in returns[:completed]],
        "target_weights": [[f"{value:.12f}" for value in row] for row in weights[:completed]],
        "turnovers": ["0.010000000000"] * completed,
        "trading_costs": ["0.000100000000"] * completed,
        "failure_origin": origins[-1] if incomplete else None,
        "failure_reason": "synthetic_failure" if incomplete else None,
    }


def _ledger(*, incomplete_point: str | None = None) -> v6.V6ModernLedger:
    records = []
    for point_id in POINT_IDS:
        records.extend(
            _path(point_id, variant, incomplete=point_id == incomplete_point and variant == 0)
            for variant in range(d1.VARIANT_COUNT)
        )
    return v6.V6ModernLedger({"sleeve_order": list(SLEEVES)}, tuple(records))


def test_distribution_summary_uses_required_linear_quantiles() -> None:
    values = np.arange(1, 136, dtype=np.float64)
    summary = d1.distribution_summary(values)
    assert summary == {
        "count": 135,
        "minimum": 1.0,
        "p05": pytest.approx(np.quantile(values, 0.05, method="linear")),
        "p25": 34.5,
        "median": 68.0,
        "p75": 101.5,
        "p95": pytest.approx(np.quantile(values, 0.95, method="linear")),
        "maximum": 135.0,
    }


def test_predecessor_metrics_fractional_tail_and_terminal_recovery() -> None:
    returns = np.zeros((2, 34), dtype=np.float64)
    returns[0, :2] = (-0.10, 1 / 9)
    returns[1, :2] = (0.10, -0.20)
    returns[1, -1] = -0.01
    zeros = np.zeros_like(returns)
    values = d1.metric_values(returns, zeros, zeros)
    assert values["longest_recovery_months"].tolist() == [2.0, 33.0]
    ordered = np.sort(returns[1])
    expected = -(ordered[0] + 0.7 * ordered[1]) / 1.7
    assert values["expected_shortfall_5pct"][1] == pytest.approx(expected)
    assert d1.recovery_diagnostic(returns[0].tolist()) == {
        "longest_recovery_months": 2,
        "terminal_censored": False,
        "terminal_underwater_months": 0,
    }


def test_seed_and_stationary_draws_are_hash_bound_and_reproducible() -> None:
    expected = int(hashlib.sha256(f"D1-V6|{LEDGER_SHA256}|6".encode("ascii")).hexdigest()[:16], 16)
    assert d1.bootstrap_seed(LEDGER_SHA256, 6) == expected
    first = d1.stationary_indices(34, 6, 5, LEDGER_SHA256)
    second = d1.stationary_indices(34, 6, 5, LEDGER_SHA256)
    assert np.array_equal(first, second)
    assert first.shape == (5, 34)
    assert bool(((first >= 0) & (first < 34)).all())


def test_bootstrap_reports_variant_median_and_conservative_reductions() -> None:
    rows = np.linspace(-0.001, 0.001, d1.VARIANT_COUNT)[:, None]
    returns = np.tile(np.linspace(-0.03, 0.04, 34), (d1.VARIANT_COUNT, 1)) + rows
    turnovers = np.abs(returns) / 2
    costs = turnovers / 1_000
    indices = d1.stationary_indices(34, 6, 12, LEDGER_SHA256)
    result = d1.bootstrap_sensitivity(returns, turnovers, costs, indices, batch_size=5)
    assert tuple(result) == d1.METRICS
    for metric in d1.METRICS:
        assert set(result[metric]) == {"variant_median", "conservative_reduction"}
        for reduction in result[metric].values():
            assert reduction["lower"] <= reduction["upper"]
    geometric = result["pre_tax_nominal_geometric_return"]
    assert geometric["conservative_reduction"]["upper"] <= geometric["variant_median"]["upper"]
    volatility = result["annualized_volatility"]
    assert volatility["conservative_reduction"]["lower"] >= volatility["variant_median"]["lower"]


def test_full_report_has_signed_shocks_windows_common_draws_and_no_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int, int, str]] = []
    original = d1.stationary_indices

    def tracked(length: int, block: int, replications: int, ledger_sha256: str) -> np.ndarray:
        calls.append((length, block, replications, ledger_sha256))
        return original(length, block, replications, ledger_sha256)

    monkeypatch.setattr(d1, "stationary_indices", tracked)
    result = d1.build_risk_report(_ledger(), ledger_sha256=LEDGER_SHA256, replications=6)
    assert calls == [(34, block, 6, LEDGER_SHA256) for block in d1.BLOCK_LENGTHS]
    assert [row["point_id"] for row in result["point_results"]] == list(POINT_IDS)
    assert all(row["status"] == "AVAILABLE_COMPLETE_135_VARIANTS" for row in result["point_results"])
    first = result["point_results"][0]
    assert len(first["variant_measurements"]) == 135
    variant = first["variant_measurements"][0]
    assert variant["variant_id"] == "variant_000"
    assert tuple(variant["metrics"]) == d1.METRICS
    assert set(variant["fixed_signed_shocks"]) == set(d1.SCENARIO_IDS)
    assert set(variant["historical_windows"]) == set(d1.WINDOWS)
    crash = first["fixed_signed_shocks"]["global_equity_crash"]
    latest = crash["latest_target_signed_return"]
    assert latest["distribution"]["maximum"] < 0
    assert [row["signed_return_line"] for row in latest["reference_rates"]] == list(d1.REFERENCE_LINES)
    assert 0 <= latest["reference_rates"][0]["share_less_than_or_equal"] <= 1
    assert first["historical_windows"]["pandemic"]["start"] == "2020-02"
    assert first["historical_windows"]["inflation_rate_shock"]["end"] == "2022-10"
    assert "survives" not in repr(result).lower()
    assert result["portfolio_authority"] == "none"
    assert result["allocation_deployment_orders_trades_authorized"] is False
    assert result["method"]["replications_per_block_length"] == 6
    assert result["method"]["production_replications_per_block_length"] == 10_000


def test_incomplete_point_is_retained_and_has_no_survivor_metrics() -> None:
    result = d1.build_risk_report(_ledger(incomplete_point="R10"), ledger_sha256=LEDGER_SHA256, replications=2)
    row = next(item for item in result["point_results"] if item["point_id"] == "R10")
    assert row == {
        "point_id": "R10",
        "status": "UNAVAILABLE_INCOMPLETE_PATHS",
        "complete_variant_count": 134,
        "expected_variant_count": 135,
        "unavailability": [{
            "variant_id": "variant_000",
            "completed_origin_count": 33,
            "failure_origin": "2022-10",
            "failure_reason": "synthetic_failure",
        }],
    }
    assert len(result["point_results"]) == 7


def test_invalid_hash_sleeves_and_replication_count_fail_closed() -> None:
    ledger = _ledger()
    with pytest.raises(d1.D1V6ModernRiskError, match="SHA-256"):
        d1.build_risk_report(ledger, ledger_sha256="bad", replications=1)
    with pytest.raises(d1.D1V6ModernRiskError, match="replication"):
        d1.build_risk_report(ledger, ledger_sha256=LEDGER_SHA256, replications=True)
    changed = v6.V6ModernLedger({"sleeve_order": list(reversed(SLEEVES))}, ledger.path_records)
    with pytest.raises(d1.D1V6ModernRiskError, match="sleeve"):
        d1.build_risk_report(changed, ledger_sha256=LEDGER_SHA256, replications=1)
