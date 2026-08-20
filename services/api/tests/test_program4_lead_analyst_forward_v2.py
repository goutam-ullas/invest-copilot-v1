from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.fund_policy import program4_lead_analyst_forward_v2 as forward


def row(**changes):
    base = {
        "id": 30000,
        "run_ts": datetime(2026, 8, 19, 12, tzinfo=timezone.utc),
        "symbol": "AAPL", "region": "us", "view": "NEGATIVE",
        "conviction": 43, "model_version": "lead_analyst:v1",
        "screener_run_ts": datetime(2026, 8, 19, 11, tzinfo=timezone.utc),
        "evidence_ids": [3, 2, 2],
        "price_snapshot": {
            "price": 100.0, "source": "polygon_delayed",
            "asof_ts": "2026-08-19T11:30:00+00:00",
        },
        "checklist_json": {"citations": [2, 3]}, "permaticker": 123,
    }
    base.update(changes)
    return base


def test_all_directional_scores_enter_calibration_but_expression_gate_is_separate():
    expression, signal = forward.classify_row(row())
    assert expression == "exclusion_screen"
    assert signal["raw_conviction"] == 43
    assert signal["paper_expression_eligible"] is False
    assert signal["raw_conviction_semantics"] == "uncalibrated_model_score_not_probability"
    _, high = forward.classify_row(row(conviction=70, view="POSITIVE"))
    assert high["paper_expression_eligible"] is True


def test_source_health_distinguishes_empty_stale_and_live():
    now = datetime(2026, 8, 26, 12, tzinfo=timezone.utc)
    assert forward.source_health(
        now=now, total_rows=67, post_activation_rows=0,
        latest_run_ts=datetime(2026, 7, 1, tzinfo=timezone.utc),
    ) == "SOURCE_EMPTY_AFTER_ACTIVATION"
    assert forward.source_health(
        now=now, total_rows=68, post_activation_rows=1,
        latest_run_ts=datetime(2026, 8, 19, 11, tzinfo=timezone.utc),
    ) == "SOURCE_STALE"
    assert forward.source_health(
        now=now, total_rows=69, post_activation_rows=2,
        latest_run_ts=datetime(2026, 8, 26, 11, tzinfo=timezone.utc),
    ) == "LIVE"


@pytest.mark.parametrize("change,reason", [
    ({"view": "NEUTRAL"}, "directional_view_ineligible"),
    ({"conviction": -1}, "conviction_invalid"),
    ({"model_version": "hybrid:v1"}, "model_version_ineligible"),
    ({"run_ts": "2026-08-19T10:29:59+00:00"}, "historical_row"),
])
def test_structurally_ineligible_rows_still_fail_closed(change, reason):
    with pytest.raises(ValueError, match=reason):
        forward.classify_row(row(**change))
