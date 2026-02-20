from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from . import run_state


@dataclass
class QueuedRun:
    run_id: str
    job_name: str
    max_attempts: int = 1


def execute(q: QueuedRun, fn: Callable[[], Any]) -> Any:
    run_state.mark_running(q.run_id)
    try:
        out = fn()
        run_state.mark_success(q.run_id, out)
        return out
    except Exception as e:
        cur = run_state.get_run(q.run_id) or {}
        attempt = int(cur.get("attempt_count") or 1)
        retry = attempt < int(q.max_attempts)
        run_state.mark_error(q.run_id, e, retry=retry)
        raise
