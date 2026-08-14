from __future__ import annotations

from datetime import date

import pytest

from app.fund_policy import alfred_research_acquisition_v1 as acquisition
from scripts.acquire_alfred_research_v1 import public_blocked_category, require_new_output_paths


def test_calendar_and_second_business_day_eligibility_are_frozen():
    assert date(2026, 1, 1) in acquisition.federal_reserve_holidays(2026)
    assert date(2026, 1, 19) in acquisition.federal_reserve_holidays(2026)
    assert date(2026, 6, 19) in acquisition.federal_reserve_holidays(2026)
    assert date(1971, 10, 25) in acquisition.federal_reserve_holidays(1971)
    assert acquisition.is_federal_reserve_business_day(date(2021, 12, 31)) is False
    assert acquisition.is_federal_reserve_business_day(date(2021, 6, 18)) is False
    assert acquisition.alfred_eligibility_timestamp("2021-12-29") == "2022-01-03T00:00:00-06:00"
    assert acquisition.alfred_eligibility_timestamp("2026-07-02") == "2026-07-07T00:00:00-05:00"
    assert len(acquisition.calendar_sha256()) == 64
    with pytest.raises(acquisition.AlfredAcquisitionError, match="1971"):
        acquisition.alfred_eligibility_timestamp("1970-12-31")


def test_endpoint_matrix_binds_all_output_modes_without_transformation():
    matrix = acquisition.endpoint_matrix()
    names = {row["name"] for row in matrix}
    assert {f"observations_output_type_{value}" for value in range(1, 5)} <= names
    output = next(row for row in matrix if row["name"] == "observations_output_type_2")
    assert output["parameters"]["units"] == "lin"
    assert output["parameters"]["frequency_parameter"] is None
    assert output["parameters"]["aggregation_method_parameter"] is None
    assert acquisition.monthly_research_decision_dates("2025-01-15", "2025-03-05") == [
        "2025-01-31",
        "2025-02-28",
        "2025-03-05",
    ]


def test_cross_output_reconciliation_reconstructs_states_and_initial_release():
    series = "TEST"
    vintages = ["2025-02-12", "2026-02-13"]
    outputs = {
        1: [
            {"date": "2025-01-01", "realtime_start": "2025-02-12", "realtime_end": "2025-02-12", "value": "100"},
            {"date": "2025-01-01", "realtime_start": "2026-02-13", "realtime_end": "2026-02-13", "value": "101"},
        ],
        2: [
            {"date": "2025-01-01", "TEST_20250212": "100", "TEST_20260213": "101"},
        ],
        3: [
            {"date": "2025-01-01", "TEST_20250212": "100", "TEST_20260213": "101"},
        ],
        4: [
            {"date": "2025-01-01", "realtime_start": "2025-02-12", "realtime_end": "9999-12-31", "value": "100"},
        ],
    }
    result = acquisition.reconcile_outputs(series, vintages, outputs)
    assert result["passed"] is True
    assert result["output2_state_checks"] == 2
    assert result["output4_initial_checks"] == 1
    assert result["output1_state_checks"] == 2


def test_cross_output_reconciliation_fails_on_state_mismatch():
    outputs = {
        1: [{"date": "2025-01-01", "realtime_start": "2025-02-12", "value": "100"}],
        2: [{"date": "2025-01-01", "TEST_20250212": "99"}],
        3: [{"date": "2025-01-01", "TEST_20250212": "100"}],
        4: [{"date": "2025-01-01", "realtime_start": "2025-02-12", "value": "100"}],
    }
    result = acquisition.reconcile_outputs("TEST", ["2025-02-12"], outputs)
    assert result["passed"] is False
    assert result["failure_count"] == 1


def test_cross_output_reconciliation_seeds_pre_archive_baseline():
    outputs = {
        1: [{"date": "2000-10-25", "realtime_start": "2014-03-01", "realtime_end": "2014-04-30", "value": "1.2"}],
        2: [{"date": "2000-10-25", "TEST_20140331": "1.2", "TEST_20140430": "1.2"}],
        3: [{"date": "2000-10-25", "TEST_20140401": "1.2"}],
        4: [{"date": "2000-10-25", "realtime_start": "2000-10-26", "value": "1.2"}],
    }
    result = acquisition.reconcile_outputs(
        "TEST",
        ["2014-03-01", "2014-04-01"],
        outputs,
        decision_dates=["2014-03-31", "2014-04-30"],
    )
    assert result["passed"] is True
    assert result["output2_state_checks"] == 2


def test_conflicting_rows_and_malformed_values_fail_closed():
    with pytest.raises(acquisition.AlfredAcquisitionError, match="conflicting dynamic"):
        acquisition._merge_observation_rows(
            [
                {"date": "2025-01-01", "TEST_20250201": "1"},
                {"date": "2025-01-01", "TEST_20250201": "2"},
            ],
            3,
        )
    with pytest.raises(acquisition.AlfredAcquisitionError, match="malformed numeric"):
        acquisition._numeric("not-a-number")


def test_empty_evidence_and_duplicate_or_disagreeing_initials_fail():
    empty = acquisition.reconcile_outputs("TEST", [], {1: [], 2: [], 3: [], 4: []})
    assert empty["passed"] is False
    assert empty["failures"] == ["empty_or_missing_required_evidence"]

    outputs = {
        1: [{"date": "2025-01-01", "realtime_start": "2025-02-01", "realtime_end": "2025-02-01", "value": "1"}],
        2: [{"date": "2025-01-01", "TEST_20250201": "1"}],
        3: [{"date": "2025-01-01", "TEST_20250201": "1"}],
        4: [
            {"date": "2025-01-01", "realtime_start": "2025-01-31", "realtime_end": "2025-01-31", "value": "2"},
            {"date": "2025-01-01", "realtime_start": "2025-02-01", "realtime_end": "2025-02-01", "value": "1"},
        ],
    }
    result = acquisition.reconcile_outputs("TEST", ["2025-02-01"], outputs)
    assert result["passed"] is False
    assert any(item.startswith("output4_duplicate_initial_release") for item in result["failures"])

    outputs[4] = [
        {"date": "2025-01-01", "realtime_start": "2025-02-01", "realtime_end": "2025-02-01", "value": "2"}
    ]
    disagreement = acquisition.reconcile_outputs("TEST", ["2025-02-01"], outputs)
    assert any(item.startswith("output4_initial_mismatch") for item in disagreement["failures"])


def test_sparse_count_mismatch_fails_closed(monkeypatch):
    client = acquisition.AlfredCaptureClient("secret", minimum_request_interval_seconds=0)
    monkeypatch.setattr(
        client,
        "_request",
        lambda *_args, **_kwargs: {"count": 2, "observations": [{"date": "2025-01-01"}]},
    )
    with pytest.raises(acquisition.AlfredAcquisitionError, match="row count"):
        client._sparse_observation_page({}, logical_prefix="test")


class _Response:
    def __init__(self, status_code, payload, headers=None):
        import json

        self.status_code = status_code
        self.content = json.dumps(payload).encode()
        self.headers = headers or {"content-type": "application/json"}

    def json(self):
        import json

        return json.loads(self.content)


class _SequenceSession:
    def __init__(self, responses):
        self.responses = iter(responses)

    def get(self, *_args, **_kwargs):
        return next(self.responses)


def test_retryable_http_is_archived_before_success(monkeypatch):
    monkeypatch.setattr(acquisition.time, "sleep", lambda _seconds: None)
    session = _SequenceSession(
        [
            _Response(429, {"error_message": "rate"}, {"content-type": "application/json", "Retry-After": "1"}),
            _Response(200, {"seriess": []}),
        ]
    )
    client = acquisition.AlfredCaptureClient(
        "secret", session=session, minimum_request_interval_seconds=0
    )
    assert client._request("series", {"series_id": "TEST"}, "test.json") == {"seriess": []}
    assert [item.response_metadata["status_code"] for item in client.captures] == [429, 200]


def test_public_errors_are_allowlisted_and_outputs_cannot_be_overwritten(tmp_path):
    assert public_blocked_category("provider secret HTTP 504 details") == "provider_server_error"
    assert public_blocked_category("provider pagination ended") == "provider_count_or_pagination_semantics"
    existing = tmp_path / "sealed.json"
    existing.write_text("sealed")
    with pytest.raises(SystemExit, match="refusing to overwrite"):
        require_new_output_paths((existing,))


class _MockClient:
    pass_number = 0

    def __init__(self, _api_key):
        type(self).pass_number += 1
        self.captures = []

    def acquire_series(self, series_id, _pass_name):
        return {
            "series_id": series_id,
            "status": "complete_pending_independent_dataset_review",
            "semantic_sha256": "a" * 64,
            "vintage_date_count": 1,
            "output_row_counts": {"1": 1, "2": 1, "3": 1, "4": 1},
            "first_vintage_date": "2025-01-02",
            "last_vintage_date": "2025-01-02",
            "first_eligibility_timestamp": "2025-01-06T00:00:00-06:00",
            "reconciliation": {"passed": True},
        }


class _BlockedMockClient:
    def __init__(self, _api_key):
        self.captures = []

    def acquire_series(self, series_id, _pass_name):
        raise acquisition.AlfredAcquisitionError(f"blocked:{series_id}")


def test_approved_acquisition_builds_zero_authority_archive():
    _MockClient.pass_number = 0
    manifest, entries, result = acquisition.acquire_approved_series(
        "secret",
        retrieval_batch_id="alfred-test-v1",
        duplicate_delay_seconds=0,
        sleep=lambda _seconds: None,
        client_factory=_MockClient,
    )
    assert _MockClient.pass_number == 2
    assert manifest["historical_pit_authority"] is False
    assert manifest["authority"]["calibration_authority"] is False
    assert len(entries) == 2
    assert result["summary"]["duplicate_semantic_match"] is True
    assert result["summary"]["duplicate_exact_raw_response_match"] is True
    assert result["summary"]["authority"]["feature_construction"] is False
    assert result["package"]["manifest"]["manifest_hash"] == manifest["manifest_hash"]


def test_identical_failed_passes_never_count_as_duplicate_success():
    _manifest, _entries, result = acquisition.acquire_approved_series(
        "secret",
        retrieval_batch_id="alfred-blocked-v1",
        duplicate_delay_seconds=0,
        sleep=lambda _seconds: None,
        client_factory=_BlockedMockClient,
    )
    assert result["summary"]["passes"][0]["all_series_complete"] is False
    assert result["summary"]["duplicate_semantic_match"] is False
    assert result["summary"]["duplicate_exact_raw_response_match"] is False
