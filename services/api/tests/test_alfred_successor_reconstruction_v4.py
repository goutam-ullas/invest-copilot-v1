from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.fund_policy import alfred_successor_reconstruction_v4 as successor


ROOT = Path(__file__).resolve().parents[3]


def test_exact_owner_governance_is_bound_and_zero_authority():
    acceptance = successor.require_accepted_governance(ROOT)
    assert acceptance["accepted_artifact"]["sha256"] == successor.DESIGN_SHA256
    assert tuple(acceptance["authorization"]["series"]) == successor.APPROVED_SERIES
    assert all(acceptance["authorization"][key] is False for key in successor.FORBIDDEN_AUTHORITY)


def test_vintage_universe_is_positive_unique_ordered_and_cut_off():
    assert successor.validate_vintage_universe(
        ["2025-01-01", "2026-08-08", "2026-08-09"]
    ) == ("2025-01-01", "2026-08-08")
    with pytest.raises(successor.SuccessorReconstructionError, match="nonempty"):
        successor.validate_vintage_universe([])
    with pytest.raises(successor.SuccessorReconstructionError, match="unique and ordered"):
        successor.validate_vintage_universe(["2025-02-01", "2025-01-01"])


def test_cell_state_distinguishes_absent_missing_numeric_and_rejects_bad_values():
    assert successor.cell_state({}, "x").kind == "U"
    assert successor.cell_state({"x": "."}, "x").kind == "M"
    assert successor.cell_state({"x": "1.25"}, "x") == successor.CellState("N", 1.25)
    with pytest.raises(successor.SuccessorReconstructionError, match="malformed"):
        successor.cell_state({"x": "bad"}, "x")
    with pytest.raises(successor.SuccessorReconstructionError, match="non-finite"):
        successor.cell_state({"x": "nan"}, "x")


@pytest.mark.parametrize(
    ("previous", "current", "expected"),
    [
        (successor.UNAVAILABLE, successor.UNAVAILABLE, "no_event"),
        (successor.UNAVAILABLE, successor.MISSING, "first_availability_missing"),
        (successor.UNAVAILABLE, successor.CellState("N", 1), "first_availability_numeric"),
        (successor.MISSING, successor.MISSING, "no_event"),
        (successor.MISSING, successor.CellState("N", 1), "availability_or_reappearance"),
        (successor.CellState("N", 1), successor.CellState("N", 1), "no_event"),
        (successor.CellState("N", 1), successor.CellState("N", 2), "revision"),
        (successor.CellState("N", 1), successor.MISSING, "explicit_missing_or_deletion"),
        (successor.MISSING, successor.UNAVAILABLE, "withdrawal"),
        (successor.CellState("N", 1), successor.UNAVAILABLE, "withdrawal"),
    ],
)
def test_every_v4_transition_is_classified(previous, current, expected):
    assert successor.classify_transition(previous, current) == expected


def _valid_outputs():
    return {
        1: [
            {
                "date": "2024-12-01",
                "realtime_start": "2025-01-10",
                "realtime_end": "2025-02-09",
                "value": "1.0",
            },
            {
                "date": "2024-12-01",
                "realtime_start": "2025-02-10",
                "realtime_end": "9999-12-31",
                "value": "2.0",
            },
        ],
        2: [
            {
                "date": "2024-12-01",
                "BAA10Y_20250110": "1.0",
                "BAA10Y_20250210": "2.0",
            }
        ],
        3: [
            {
                "date": "2024-12-01",
                "BAA10Y_20250110": "1.0",
                "BAA10Y_20250210": "2.0",
            }
        ],
        4: [
            {"date": "2024-12-01", "realtime_start": "2025-01-10", "value": "1.0"}
        ],
    }


def test_all_vintage_reconciliation_passes_and_retains_zero_authority():
    result = successor.reconcile_series(
        "BAA10Y", ["2025-01-10", "2025-02-10"], _valid_outputs()
    )
    assert result["passed"] is True
    assert result["state_checks"] == 2
    assert result["transition_counts"] == {"first_availability_numeric": 1, "revision": 1}
    assert all(value is False for value in result["authority"].values())


def test_output2_missing_marker_is_jointly_resolved_as_unavailable():
    outputs = _valid_outputs()
    outputs[1] = [
        {
            "date": "2024-12-01",
            "realtime_start": "2025-02-10",
            "realtime_end": "9999-12-31",
            "value": "2.0",
        }
    ]
    outputs[2][0]["BAA10Y_20250110"] = "."
    outputs[3][0]["BAA10Y_20250110"] = "."
    outputs[4][0] = {
        "date": "2024-12-01",
        "realtime_start": "2025-02-10",
        "value": "2.0",
    }
    result = successor.reconcile_series(
        "BAA10Y", ["2025-01-10", "2025-02-10"], outputs
    )
    assert result["passed"] is False
    assert "output1_event_universe_missing:1" in result["failures"]


def test_reconciliation_rejects_state_sparse_event_and_initial_mismatches():
    outputs = _valid_outputs()
    outputs[2][0]["BAA10Y_20250210"] = "3.0"
    result = successor.reconcile_series(
        "BAA10Y", ["2025-01-10", "2025-02-10"], outputs
    )
    assert result["passed"] is False
    assert any("output1_output2_state_mismatch" in item for item in result["failures"])
    assert any("missing_or_mismatched_output3_event" in item for item in result["failures"])


def test_output3_only_observation_and_unknown_vintage_column_fail_closed():
    outputs = _valid_outputs()
    outputs[3].append(
        {
            "date": "2024-11-01",
            "BAA10Y_20250110": "9.0",
            "BAA10Y_20250210": ".",
        }
    )
    result = successor.reconcile_series(
        "BAA10Y", ["2025-01-10", "2025-02-10"], outputs
    )
    assert result["passed"] is False
    assert any("unexpected_output3_event" in item for item in result["failures"])
    outputs = _valid_outputs()
    outputs[3][0]["BAA10Y_20990101"] = "3.0"
    with pytest.raises(successor.SuccessorReconstructionError, match="unexpected columns"):
        successor.reconcile_series(
            "BAA10Y", ["2025-01-10", "2025-02-10"], outputs
        )


def test_pre_archive_baseline_does_not_claim_earlier_eligibility():
    outputs = _valid_outputs()
    outputs[1] = [
        {
            "date": "2024-12-01",
            "realtime_start": "2024-01-01",
            "realtime_end": "9999-12-31",
            "value": "1.0",
        }
    ]
    outputs[2][0]["BAA10Y_20250210"] = "1.0"
    outputs[3][0]["BAA10Y_20250210"] = "."
    outputs[4][0] = {
        "date": "2024-12-01",
        "realtime_start": "2024-01-01",
        "value": "1.0",
    }
    result = successor.reconcile_series(
        "BAA10Y", ["2025-01-10", "2025-02-10"], outputs
    )
    assert result["pre_archive_baseline_count"] == 1
    assert result["passed"] is False
    assert "output1_event_universe_missing:2" in result["failures"]


def test_output4_boundary_duplicate_is_exact_and_deterministic():
    row = {"date": "2025-01-01", "realtime_start": "2025-02-01", "value": "1"}
    chunks = [
        {"vintage_dates": ["2025-01-01", "2025-02-01"], "rows": [row]},
        {"vintage_dates": ["2025-02-01", "2025-03-01"], "rows": [dict(row)]},
    ]
    assert successor.deduplicate_output4_chunks(chunks) == [row]
    changed = json.loads(json.dumps(chunks))
    changed[1]["rows"][0]["value"] = "2"
    with pytest.raises(successor.SuccessorReconstructionError, match="differ"):
        successor.deduplicate_output4_chunks(changed)
    unbound = json.loads(json.dumps(chunks))
    unbound[1]["rows"][0]["realtime_start"] = "2025-01-31"
    with pytest.raises(successor.SuccessorReconstructionError, match="differ"):
        successor.deduplicate_output4_chunks(unbound)


def test_duplicate_gate_requires_two_post_divergence_captures():
    a = "a" * 64
    b = "b" * 64
    assert successor.duplicate_capture_gate([a, a]) is True
    assert successor.duplicate_capture_gate([a, b]) is False
    assert successor.duplicate_capture_gate([a, b, b]) is False
    assert successor.duplicate_capture_gate([a, b, b, b]) is True
    assert successor.duplicate_capture_gate([a, b, b, b, a]) is False


def test_adaptive_partition_proofs_are_exact():
    assert successor.split_vintage_dates(["1", "2", "3", "4", "5"]) == (
        ("1", "2"),
        ("3", "4", "5"),
    )
    assert successor.split_observation_interval("2025-01-01", "2025-01-04") == (
        ("2025-01-01", "2025-01-02"),
        ("2025-01-03", "2025-01-04"),
    )
    partitions = successor.decade_partitions("1999-01-04", "2026-08-08")
    assert partitions[0] == ("1999-01-04", "2008-12-31")
    assert partitions[-1] == ("2019-01-01", "2026-08-08")


def test_private_staging_is_write_once_and_permissioned(tmp_path):
    store = successor.PrivateStagingStore(tmp_path / "stage")
    first = store.write_once("unit-1", b"payload", {"request": "safe"})
    second = store.write_once("unit-1", b"payload", {"request": "safe"})
    assert first == second
    assert (store.root.stat().st_mode & 0o777) == 0o700
    assert ((store.root / "unit-1.response").stat().st_mode & 0o777) == 0o600
    with pytest.raises(successor.SuccessorReconstructionError, match="cannot be overwritten"):
        store.write_once("unit-1", b"different", {"request": "safe"})
