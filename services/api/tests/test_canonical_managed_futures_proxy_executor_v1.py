from __future__ import annotations

import json
from copy import deepcopy
from decimal import Decimal

import numpy as np
import pytest

from app.fund_policy import canonical_managed_futures_proxy_executor_v1 as subject
from app.fund_policy import canonical_strategic_runtime_v5 as runtime


def _panel() -> runtime.AdaptedPanel:
    values = np.empty(runtime.CANONICAL_SHAPE, dtype=np.float64)
    for month in range(runtime.CANONICAL_MONTH_COUNT):
        cycle = ((month % 9) - 4) * 0.00035
        for sleeve in range(6):
            values[:, month, sleeve] = 0.0015 + sleeve * 0.0002 + cycle
    values.setflags(write=False)
    return runtime.AdaptedPanel(
        "value_blind_canonical_panel",
        runtime.PRIVATE_PANEL_SHA256,
        runtime.CANONICAL_VARIANT_IDS,
        runtime.CANONICAL_MONTHS,
        runtime.POLICY_SLEEVES,
        values,
    )


@pytest.fixture(scope="module")
def ledger() -> subject.ManagedFuturesProxyLedgerV1:
    return subject.execute_managed_futures_proxy(_panel())


def test_exact_order_dimensions_roundtrip_and_summary(ledger):
    assert len(subject.ORIGINS) == 167
    assert subject.ORIGINS == runtime.CANONICAL_MONTHS[60:]
    assert len(ledger.path_records) == 810
    assert [p["candidate_id"] for p in ledger.path_records[::135]] == list(subject.CANDIDATE_IDS)
    assert [p["variant_id"] for p in ledger.path_records[:135]] == list(runtime.CANONICAL_VARIANT_IDS)
    raw = subject.canonical_ledger_bytes(ledger)
    assert raw.endswith(b"\n") and len(raw.splitlines()) == 811
    parsed = subject.parse_canonical_ledger_bytes(raw)
    assert subject.canonical_ledger_bytes(parsed) == raw
    summary, failures = subject.completion_summary(parsed)
    assert all(value == {"complete": 135, "ineligible": 0} for value in summary.values())
    assert all(value is None for value in failures.values())


def test_full_turnover_cost_equivalence_and_collateral_recurrence(ledger):
    paths = [ledger.path_records[index * 135] for index in range(3)]
    assert paths[0]["turnovers"][0] == "1.000000000000"
    for key in ("signal_signs", "notionals", "gross_returns", "turnovers"):
        assert paths[0][key] == paths[1][key] == paths[2][key]
    assert Decimal(paths[0]["trading_costs"][0]) == Decimal("0.001000000000")
    assert Decimal(paths[1]["trading_costs"][0]) == Decimal("0.002500000000")
    assert Decimal(paths[2]["trading_costs"][0]) == Decimal("0.005000000000")
    assert Decimal(paths[1]["net_returns"][0]) == Decimal(paths[1]["gross_returns"][0]) - Decimal(paths[1]["trading_costs"][0])


def test_origin_return_cannot_change_origin_signal_or_notional():
    panel = _panel()
    baseline = subject._family_path(panel, 0, "blended_3_6_12", 25)
    changed = panel.returns.copy()
    changed[0, 60, :5] = (0.4, -0.3, 0.2, -0.1, 0.3)
    changed.setflags(write=False)
    attacked = runtime.AdaptedPanel(panel.dataset_kind, panel.dataset_id, panel.variant_ids, panel.months, panel.sleeve_order, changed)
    result = subject._family_path(attacked, 0, "blended_3_6_12", 25)
    assert result["signal_signs"][0] == baseline["signal_signs"][0]
    assert result["notionals"][0] == baseline["notionals"][0]
    assert result["gross_returns"][0] != baseline["gross_returns"][0]


def test_twelve_one_excludes_latest_completed_month_from_signal():
    panel = _panel()
    baseline = subject._family_path(panel, 0, "12_1", 25)
    changed = panel.returns.copy()
    changed[0, 59, :5] = -0.8
    changed.setflags(write=False)
    attacked = runtime.AdaptedPanel(panel.dataset_kind, panel.dataset_id, panel.variant_ids, panel.months, panel.sleeve_order, changed)
    result = subject._family_path(attacked, 0, "12_1", 25)
    assert result["signal_signs"][0] == baseline["signal_signs"][0]


def test_failure_precedence_and_completed_prefix(monkeypatch):
    panel = _panel()
    flat = panel.returns.copy()
    flat[0, :60, :5] = 0.0
    flat.setflags(write=False)
    flat_panel = runtime.AdaptedPanel(panel.dataset_kind, panel.dataset_id, panel.variant_ids, panel.months, panel.sleeve_order, flat)
    record = subject._family_path(flat_panel, 0, "blended_3_6_12", 10)
    assert (record["completed_origin_count"], record["failure_origin"], record["failure_reason"]) == (0, "2012-09", "nonpositive_trailing_volatility")

    monkeypatch.setattr(subject, "_signal", lambda _values, _family: 0)
    record = subject._family_path(panel, 0, "blended_3_6_12", 10)
    assert record["failure_reason"] == "zero_total_signal_notional"
    short = runtime.AdaptedPanel(panel.dataset_kind, panel.dataset_id, panel.variant_ids, panel.months[:12], panel.sleeve_order, panel.returns[:, :12])
    record = subject._family_path(short, 0, "blended_3_6_12", 10)
    assert record["failure_reason"] == "insufficient_predecision_history"


def test_binary64_operation_order_and_halfway_formatter():
    values = [0.123456789, -0.017, 0.003, 0.008, -0.002, 0.004, 0.001, 0.006, -0.005, 0.002, 0.007, -0.001]
    expected = 1.0
    for value in values:
        expected = expected * (1.0 + value)
    assert subject._compound(values) == expected - 1.0
    assert runtime.canonical_decimal_12(0.0000000000005) == format(0.0000000000005, ".12f")
    assert runtime.canonical_decimal_12(-0.0) == "0.000000000000"


def test_validator_rejects_reordering_cost_drift_sum_boundary_and_duplicate_keys(ledger):
    reordered = subject.ManagedFuturesProxyLedgerV1(ledger.manifest, (ledger.path_records[1], ledger.path_records[0], *ledger.path_records[2:]))
    with pytest.raises(subject.CanonicalManagedFuturesProxyExecutorV1Error, match="order"):
        subject.validate_ledger(reordered)

    records = list(deepcopy(ledger.path_records))
    records[135]["gross_returns"][0] = "0.123000000000"
    records[135]["net_returns"][0] = str(
        Decimal(records[135]["gross_returns"][0])
        - Decimal(records[135]["trading_costs"][0])
    )
    with pytest.raises(subject.CanonicalManagedFuturesProxyExecutorV1Error, match="cost candidates"):
        subject.validate_ledger(subject.ManagedFuturesProxyLedgerV1(deepcopy(ledger.manifest), tuple(records)))

    records = list(deepcopy(ledger.path_records))
    records[0]["notionals"][0] = ["0.200000000001"] * 5
    with pytest.raises(subject.CanonicalManagedFuturesProxyExecutorV1Error, match="notional sum"):
        subject.validate_ledger(subject.ManagedFuturesProxyLedgerV1(deepcopy(ledger.manifest), tuple(records)))

    raw = subject.canonical_ledger_bytes(ledger)
    first, remainder = raw.split(b"\n", 1)
    duplicate = first[:-1] + b',"artifact":"duplicate"}\n' + remainder
    with pytest.raises(subject.CanonicalManagedFuturesProxyExecutorV1Error, match="duplicate"):
        subject.parse_canonical_ledger_bytes(duplicate)


def test_validator_recomputes_turnover_cost_and_signal_notional_recurrences(ledger):
    records = list(deepcopy(ledger.path_records))
    records[0]["turnovers"][0] = "0.900000000000"
    with pytest.raises(subject.CanonicalManagedFuturesProxyExecutorV1Error, match="turnover recurrence"):
        subject.validate_ledger(subject.ManagedFuturesProxyLedgerV1(deepcopy(ledger.manifest), tuple(records)))

    records = list(deepcopy(ledger.path_records))
    records[0]["trading_costs"][0] = "0.000200000000"
    records[0]["net_returns"][0] = str(
        Decimal(records[0]["gross_returns"][0]) - Decimal(records[0]["trading_costs"][0])
    )
    with pytest.raises(subject.CanonicalManagedFuturesProxyExecutorV1Error, match="cost recurrence"):
        subject.validate_ledger(subject.ManagedFuturesProxyLedgerV1(deepcopy(ledger.manifest), tuple(records)))

    records = list(deepcopy(ledger.path_records))
    records[0]["signal_signs"][0][0] *= -1
    with pytest.raises(subject.CanonicalManagedFuturesProxyExecutorV1Error, match="signal and notional"):
        subject.validate_ledger(subject.ManagedFuturesProxyLedgerV1(deepcopy(ledger.manifest), tuple(records)))


def test_manifest_and_path_schemas_are_exact(ledger):
    assert set(ledger.manifest) == subject._MANIFEST_KEYS
    assert ledger.manifest["contract_sha256"] == subject.CONTRACT_SHA256
    assert set(ledger.path_records[0]) == subject._PATH_KEYS
    value = deepcopy(ledger.path_records[0])
    value["unknown"] = None
    records = (value, *ledger.path_records[1:])
    with pytest.raises(subject.CanonicalManagedFuturesProxyExecutorV1Error, match="schema"):
        subject.validate_ledger(subject.ManagedFuturesProxyLedgerV1(ledger.manifest, records))
