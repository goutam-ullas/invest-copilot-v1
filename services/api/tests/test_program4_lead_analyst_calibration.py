from datetime import datetime, timezone

from app.fund_policy.program4_lead_analyst_calibration import build_calibration_record


def test_neutral_is_calibration_observation_not_directional_expression():
    run_ts = datetime(2026, 8, 19, 12, 8, tzinfo=timezone.utc)
    row = {
        "id": 1, "run_ts": run_ts,
        "created_at": datetime(2026, 8, 19, 12, 12, tzinfo=timezone.utc),
        "symbol": "MSFT", "region": "us",
        "view": "NEUTRAL", "conviction": 55, "model_version": "lead_analyst:v1",
        "screener_run_ts": datetime(2026, 8, 2, tzinfo=timezone.utc),
        "evidence_ids": [1], "permaticker": 123,
        "price_snapshot": {"price": 100, "source": "test", "asof_ts": "2026-08-19T12:08:02+00:00"},
        "checklist_json": {"complete": True},
    }
    record = build_calibration_record(row, contract_sha256="a" * 64, previous_record_sha256=None)
    assert record["status"] == "ACCEPTED_CALIBRATION_OBSERVATION"
    assert record["expression"] == "no_action"
    assert record["signal"]["view"] == "NEUTRAL"
    assert record["signal"]["paper_expression_eligible"] is False
