from __future__ import annotations

from typing import Any

from .durable_jobs import queue


def get_run(run_id: str) -> dict[str, Any] | None:
    state = queue.get(run_id)
    if not state:
        return None
    return {
        "run_id": state.run_id,
        "job_name": state.job_name,
        "status": state.status,
        "attempt_count": state.attempt_count,
        "max_attempts": state.max_attempts,
        "retryable": state.retryable,
        "last_error": state.last_error,
        "result": state.result_json,
    }


def mark_running(run_id: str) -> None:
    queue.mark_running(run_id)


def mark_success(run_id: str, out: Any | None = None) -> None:
    queue.mark_success(run_id, out)


def mark_error(run_id: str, error: Exception | str, retry: bool = False) -> None:
    # retry flag kept for backward compatibility with older queue tests/callers.
    queue.mark_error(run_id, error)
