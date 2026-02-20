from __future__ import annotations

from app.workers import queue


def test_queue_execute_success(monkeypatch):
    calls: list[tuple[str, str]] = []

    monkeypatch.setattr(queue.run_state, "mark_running", lambda run_id: calls.append(("running", run_id)))
    monkeypatch.setattr(queue.run_state, "mark_success", lambda run_id, out=None: calls.append(("success", run_id)))
    monkeypatch.setattr(queue.run_state, "mark_error", lambda *args, **kwargs: calls.append(("error", args[0])))

    q = queue.QueuedRun(run_id="r1", job_name="j", max_attempts=1)
    out = queue.execute(q, lambda: {"ok": True})

    assert out == {"ok": True}
    assert calls == [("running", "r1"), ("success", "r1")]


def test_queue_execute_retries_then_error(monkeypatch):
    calls: list[tuple[str, str]] = []
    state = {"attempt": 1}

    monkeypatch.setattr(queue.run_state, "mark_running", lambda run_id: calls.append(("running", run_id)))
    monkeypatch.setattr(queue.run_state, "mark_success", lambda run_id, out=None: calls.append(("success", run_id)))

    def mark_error(run_id, error, retry=False):
        calls.append(("retry" if retry else "error", run_id))

    monkeypatch.setattr(queue.run_state, "mark_error", mark_error)
    monkeypatch.setattr(queue.run_state, "get_run", lambda run_id: dict(state))

    q = queue.QueuedRun(run_id="r2", job_name="j", max_attempts=2)

    try:
        queue.execute(q, lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    except RuntimeError:
        pass

    assert calls[0] == ("running", "r2")
    assert calls[1] == ("retry", "r2")
