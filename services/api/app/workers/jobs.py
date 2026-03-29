from __future__ import annotations
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from .durable_jobs import queue


@dataclass
class Job:
    id: str
    name: str
    status: str  # queued|running|success|error
    created_at: str
    finished_at: str | None
    result: Any | None
    error: str | None


_JOBS: dict[str, Job] = {}
_LOCK = threading.Lock()


def _sync_memory(job: Job) -> None:
    with _LOCK:
        _JOBS[job.id] = job


def create_job(name: str) -> Job:
    jid = str(uuid.uuid4())
    job = Job(
        id=jid,
        name=name,
        status="queued",
        created_at=datetime.now(timezone.utc).isoformat(),
        finished_at=None,
        result=None,
        error=None,
    )
    _sync_memory(job)
    return job


def get_job(job_id: str) -> Job | None:
    state = queue.get(job_id)
    if state:
        return Job(
            id=state.run_id,
            name=state.job_name,
            status=state.status,
            created_at=state.created_at,
            finished_at=state.finished_at,
            result=state.result_json,
            error=state.last_error,
        )
    with _LOCK:
        return _JOBS.get(job_id)


def run_in_thread(job: Job, fn: Callable[[], Any]) -> None:
    # Backward-compatible API: now also persisted in engine_run_state.
    state = queue.submit(job_name=job.name, fn=fn, payload={"legacy_job_id": job.id}, max_attempts=1)
    _sync_memory(
        Job(
            id=state.run_id,
            name=state.job_name,
            status=state.status,
            created_at=state.created_at,
            finished_at=state.finished_at,
            result=state.result_json,
            error=state.last_error,
        )
    )
