from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.fund_policy import program4_lead_analyst_forward as forward


def row(**changes):
    base = {
        "id": 20000,
        "run_ts": datetime(2026, 8, 18, 18, tzinfo=timezone.utc),
        "symbol": "AAPL",
        "region": "us",
        "view": "NEGATIVE",
        "conviction": 75,
        "model_version": "lead_analyst:v1",
        "screener_run_ts": datetime(2026, 8, 18, 17, tzinfo=timezone.utc),
        "evidence_ids": [3, 2, 2],
        "price_snapshot": {
            "price": 100.0, "source": "polygon_delayed",
            "asof_ts": "2026-08-18T17:30:00+00:00",
        },
        "checklist_json": {"citations": [2, 3]},
        "permaticker": 123,
    }
    base.update(changes)
    return base


def test_negative_and_positive_signals_are_separate_and_sealed():
    expression, signal = forward.classify_row(row())
    assert expression == "exclusion_screen"
    assert signal["evidence_ids"] == [2, 3]
    assert len(signal["signal_sha256"]) == 64
    expression, _ = forward.classify_row(row(view="POSITIVE"))
    assert expression == "small_pick"


@pytest.mark.parametrize("change,reason", [
    ({"run_ts": "2026-08-18T15:50:15+00:00"}, "historical_row"),
    ({"model_version": "hybrid:v1"}, "model_version_ineligible"),
    ({"conviction": 69}, "conviction_ineligible"),
    ({"view": "NEUTRAL"}, "directional_view_ineligible"),
    ({"permaticker": None}, "identity_or_conviction_invalid"),
    ({"evidence_ids": []}, "evidence_ids_missing"),
])
def test_ineligible_rows_fail_closed(change, reason):
    with pytest.raises(ValueError, match=reason):
        forward.classify_row(row(**change))


def test_future_cutoff_and_stale_or_future_prices_fail():
    with pytest.raises(ValueError, match="cutoff_after"):
        forward.classify_row(row(screener_run_ts="2026-08-18T18:01:00+00:00"))
    with pytest.raises(ValueError, match="not_decision_time_fresh"):
        forward.classify_row(row(price_snapshot={
            "price": 100, "source": "x", "asof_ts": "2026-08-17T17:00:00+00:00",
        }))
    with pytest.raises(ValueError, match="not_decision_time_fresh"):
        forward.classify_row(row(price_snapshot={
            "price": 100, "source": "x", "asof_ts": "2026-08-18T18:01:00+00:00",
        }))


def test_rejections_are_recorded_without_signal_payload():
    record = forward.build_record(
        row(conviction=50), declaration_sha256="a" * 64,
        previous_record_sha256=None,
    )
    assert record["status"] == "REJECTED_SIGNAL"
    assert record["signal"] is None
    assert record["reason"] == "conviction_ineligible"
    assert not any(record["authority"][key] for key in (
        "model_calls", "outcome_access", "allocation", "deployment", "orders", "trades",
    ))
