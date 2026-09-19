from __future__ import annotations

from app.engines.drivers.proof_contract import classify_sources, proof_label


def test_point_in_time_sources_are_publishable_backtest():
    out = classify_sources(
        "2026-09-17T00:00:00Z",
        [
            {"source_id": "filing", "available_at": "2026-08-29T12:00:00Z", "point_in_time": True},
            {"source_id": "price", "available_at": "2026-09-16T21:00:00Z", "point_in_time": True},
        ],
    )

    assert out["status"] == "point_in_time_backtest"
    assert out["publishable_as_backtest"] is True
    assert out["blockers"] == []
    assert proof_label(out) == "Point-in-time backtest"


def test_future_or_current_snapshot_sources_are_retrospective_replay():
    out = classify_sources(
        "2026-09-17",
        [
            {"source_id": "consensus", "available_at": "2026-09-18T00:00:00Z", "point_in_time": True},
            {"source_id": "current_fundamentals", "available_at": "2026-09-01", "point_in_time": False, "current_snapshot": True},
        ],
    )

    assert out["status"] == "retrospective_replay"
    assert out["publishable_as_backtest"] is False
    reasons = {b["reason"] for b in out["blockers"]}
    assert {"available_after_anchor", "current_snapshot_replay"} <= reasons
    assert proof_label(out) == "Retrospective replay"


def test_missing_source_metadata_is_not_publishable_backtest():
    out = classify_sources("2026-09-17", [{"source_id": "transcript"}])

    assert out["status"] == "insufficient_metadata"
    assert out["publishable_as_backtest"] is False
    assert out["blockers"] == [{"source_id": "transcript", "reason": "missing_available_at"}]
    assert proof_label(out) == "Insufficient point-in-time metadata"
