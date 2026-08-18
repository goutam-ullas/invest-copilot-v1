from datetime import date

from app.fund_policy.transition_aware_allocation_t1_labels import (
    STATE_ORDER, aggregate_census, classify_origin, month_end, resolve_state,
    resolve_states_for_snapshot, shift_month,
)
from scripts import run_transition_label_census_v1 as runner


def test_month_arithmetic_and_resolution_cutoff():
    assert shift_month("2025-08", 11) == "2026-07"
    assert month_end("2025-08", 11) == date(2026, 7, 31)


def _series(values):
    return [(date.fromisoformat(f"{month}-01"), date(1900, 1, 1), date(9999, 12, 31), value) for month, value in values.items()]


def test_state_is_mece_and_zero_maps_to_falling():
    months = {shift_month("2020-12", -offset): 100.0 for offset in range(19)}
    flat = resolve_state(_series(months), _series(months), state_month="2020-12")
    assert flat["state"] == "growth_falling__inflation_falling"
    growth = dict(months)
    growth["2020-12"] = 110.0
    inflation = dict(months)
    inflation["2020-12"] = 120.0
    both = resolve_state(_series(growth), _series(inflation), state_month="2020-12")
    assert both["state"] == "growth_rising__inflation_rising"


def test_missing_label_input_abstains():
    result = resolve_state([], [], state_month="2020-12")
    assert result == {"resolved": False, "reason": "missing_growth_label_input", "state_month": "2020-12", "cutoff": "2021-03-31"}


def test_state_cutoff_must_elapse_even_when_values_exist():
    months = {shift_month("2020-12", -offset): 100.0 for offset in range(19)}
    blocked = resolve_states_for_snapshot(
        _series(months), _series(months), state_months=["2020-12"],
        snapshot=date(2021, 3, 30),
    )
    assert blocked == [{
        "resolved": False, "reason": "state_resolution_cutoff_not_elapsed",
        "state_month": "2020-12", "cutoff": "2021-03-31",
    }]
    admitted = resolve_states_for_snapshot(
        _series(months), _series(months), state_months=["2020-12"],
        snapshot=date(2021, 3, 31),
    )
    assert admitted[0]["resolved"] is True


def test_first_persistent_successor_wins_and_noise_does_not():
    origin = "2020-01"
    labels = {shift_month(origin, offset): STATE_ORDER[0] for offset in range(9)}
    labels[shift_month(origin, 1)] = STATE_ORDER[1]
    labels[shift_month(origin, 3)] = STATE_ORDER[2]
    labels[shift_month(origin, 4)] = STATE_ORDER[2]
    labels[shift_month(origin, 5)] = STATE_ORDER[2]
    result = classify_origin(origin, labels)
    assert result["transition_start_offset"] == 3
    assert result["successor_state"] == STATE_ORDER[2]


def test_no_persistent_change_is_no_transition():
    origin = "2020-01"
    labels = {shift_month(origin, offset): STATE_ORDER[offset % 2] for offset in range(9)}
    result = classify_origin(origin, labels)
    assert result["resolved"] is True
    assert result["transition"] is False


def test_missing_state_month_makes_origin_unresolved():
    result = classify_origin("2020-01", {"2020-01": STATE_ORDER[0]})
    assert result["resolved"] is False
    assert len(result["missing_months"]) == 8


def test_aggregate_gates_are_exact():
    rows = []
    for index in range(120):
        origin = STATE_ORDER[index % 4]
        destination = STATE_ORDER[(index + 1) % 4]
        rows.append({"resolved": True, "transition": index < 60, "origin_state": origin, "successor_state": destination if index < 60 else None})
    result = aggregate_census(rows, current_state_resolved_count=120)
    assert result["gates"]["minimum_120_resolved_current_state_origins"] is True
    assert result["gates"]["minimum_60_successor_rows"] is True
    assert result["gates"]["minimum_8_successors_from_each_origin_state"] is True
    assert result["gates"]["minimum_8_successors_to_each_destination_state"] is True


def test_one_shot_runner_refuses_existing_output(tmp_path, monkeypatch):
    output = tmp_path / "census.json"
    output.write_text("existing", encoding="ascii")
    monkeypatch.setattr(runner, "OUTPUT", output)
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", tmp_path / "receipt.json")
    try:
        runner.main()
    except ValueError as exc:
        assert "one-shot" in str(exc)
    else:
        raise AssertionError("runner overwrote an existing one-shot output")
