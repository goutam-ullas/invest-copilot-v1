from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.reanalysis_queue as rq


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path}/test.db")
    run_migrations(engine=eng)
    monkeypatch.setattr(rq, "get_engine", lambda: eng)
    return eng


def test_enqueue_and_list(db_engine):
    r = rq.enqueue_candidates(
        ["AAPL", "MSFT"],
        {"new_filing": ["AAPL"], "price_move": ["AAPL", "MSFT"]},
        source="event_driven",
    )
    assert r["ok"] and r["enqueued"] == 2

    listed = rq.list_queue(status="pending")
    assert listed["ok"] and listed["count"] == 2
    by_sym = {i["symbol"]: i for i in listed["items"]}
    assert set(by_sym) == {"AAPL", "MSFT"}
    # AAPL fired two triggers; MSFT one
    assert set(by_sym["AAPL"]["trigger_names"]) == {"new_filing", "price_move"}
    assert by_sym["MSFT"]["trigger_names"] == ["price_move"]
    assert by_sym["AAPL"]["status"] == "pending"


def test_enqueue_dedups_pending(db_engine):
    rq.enqueue_candidates(["AAPL"], {"price_move": ["AAPL"]}, source="event_driven")
    # Re-detect AAPL with a different trigger — should UPDATE the open row,
    # not create a second pending row.
    r2 = rq.enqueue_candidates(["AAPL"], {"earnings": ["AAPL"]}, source="event_driven")
    assert r2["ok"] and r2["updated"] == 1 and r2["enqueued"] == 0

    listed = rq.list_queue(status="pending")
    assert listed["count"] == 1
    assert listed["items"][0]["trigger_names"] == ["earnings"]


def test_dismiss(db_engine):
    rq.enqueue_candidates(["NVDA"], {"rating_change": ["NVDA"]}, source="event_driven")
    qid = rq.list_queue(status="pending")["items"][0]["id"]
    d = rq.dismiss(qid, operator="tester")
    assert d["ok"] and d["status"] == "dismissed"
    assert rq.list_queue(status="pending")["count"] == 0
    assert rq.list_queue(status="dismissed")["count"] == 1


def test_dismiss_nonpending_fails(db_engine):
    rq.enqueue_candidates(["NVDA"], {}, source="event_driven")
    qid = rq.list_queue(status="pending")["items"][0]["id"]
    assert rq.dismiss(qid)["ok"]
    # second dismiss on the now-dismissed row should fail
    assert rq.dismiss(qid)["ok"] is False


def test_approve_enqueues_run_without_executing_la(db_engine, monkeypatch):
    rq.enqueue_candidates(["TSLA"], {"earnings": ["TSLA"]}, source="event_driven")
    qid = rq.list_queue(status="pending")["items"][0]["id"]

    # Stub the durable queue so no real LA job runs; capture the submission.
    captured = {}

    class _FakeState:
        run_id = "run-xyz"

    class _FakeQueue:
        def submit(self, *, job_name, fn, payload=None, max_attempts=1, idempotency_key=None):
            captured["job_name"] = job_name
            captured["payload"] = payload
            captured["idempotency_key"] = idempotency_key
            return _FakeState()

    import app.workers.durable_jobs as dj
    monkeypatch.setattr(dj, "queue", _FakeQueue())

    res = rq.approve(qid, model="sonnet", operator="tester")
    assert res["ok"] and res["symbol"] == "TSLA"
    assert res["model"] == "sonnet"
    assert res["model_string"] == rq._MODEL_SONNET
    assert res["run_id"] == "run-xyz"
    assert captured["job_name"] == "reanalysis.approved"
    assert captured["payload"]["symbol"] == "TSLA"
    assert captured["idempotency_key"] == f"reanalysis-{qid}"

    # Row left the pending list and is now running with the model recorded.
    assert rq.list_queue(status="pending")["count"] == 0
    running = rq.list_queue(status="running")["items"]
    assert len(running) == 1 and running[0]["model_used"] == "sonnet"


def test_approve_rejects_nonpending(db_engine):
    assert rq.approve(99999, model="opus")["ok"] is False


def test_resolve_model_labels():
    assert rq._resolve_model("opus") == ("opus", rq._MODEL_OPUS)
    assert rq._resolve_model("sonnet") == ("sonnet", rq._MODEL_SONNET)
    assert rq._resolve_model(None) == ("opus", rq._MODEL_OPUS)
    assert rq._resolve_model("garbage") == ("opus", rq._MODEL_OPUS)
