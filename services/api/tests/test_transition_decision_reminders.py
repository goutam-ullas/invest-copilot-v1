from __future__ import annotations

import json
from datetime import date, timedelta

from sqlalchemy import text

from app.engines.transition import reminders


def test_due_decision_emits_once_and_becomes_reviewable(db_engine, monkeypatch):
    created = (date.today() - timedelta(days=100)).isoformat()
    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO transition_ips
              (plan_id, user_id, version, decision_key, target_json, evidence_json,
               rationale, drift_band_pct, review_cadence, revisit_json, status, created_at)
            VALUES (3, 'u1', 1, 'single:META', :target, :evidence,
                    'Keep META intentional.', 5, 'quarterly', :revisit, 'recorded', :created)
        """), {
            "target": json.dumps({"weights": {"global_equity": 1.0}}),
            "evidence": json.dumps({
                "decision_scope": {"candidate_id": "single:META", "title": "META · 25%"},
                "live_decision_impact": {"symbol": "META"},
            }),
            "revisit": json.dumps(["Review META every quarter."]),
            "created": created,
        })

    sent = []
    monkeypatch.setattr(reminders, "get_engine", lambda: db_engine)
    monkeypatch.setattr(reminders.notifications, "enqueue", lambda user_id, kind, payload: sent.append((user_id, kind, payload)) or {"ok": True, "id": 1})

    first = reminders.enqueue_due_decision_notifications()
    second = reminders.enqueue_due_decision_notifications()

    assert first["emitted"] == 1
    assert second["emitted"] == 0 and second["skipped"] == 1
    assert sent[0][1] == "decision_due"
    assert sent[0][2]["decision_key"] == "single:META"
    with db_engine.connect() as conn:
        status = conn.execute(text(
            "SELECT status FROM transition_ips WHERE decision_key = 'single:META'"
        )).scalar_one()
        event_count = conn.execute(text(
            "SELECT COUNT(*) FROM transition_decision_events WHERE event_type = 'due_notified'"
        )).scalar_one()
    assert status == "needs_review"
    assert event_count == 1
