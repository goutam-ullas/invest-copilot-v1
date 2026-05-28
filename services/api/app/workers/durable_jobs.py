from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import text

from ..core.ops_control import get_ops_control_config
from ..db import get_engine
from ..migrations import require_table


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_dt().isoformat()


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


@dataclass
class RunState:
    run_id: str
    job_name: str
    status: str
    attempt_count: int
    max_attempts: int
    retryable: bool
    created_at: str
    started_at: str | None
    finished_at: str | None
    updated_at: str
    last_error: str | None
    payload_json: dict[str, Any] | None
    result_json: dict[str, Any] | None
    worker_id: str | None
    lease_expires_at: str | None
    last_heartbeat_at: str | None
    idempotency_key: str | None


class DurableJobQueue:
    _ops_cfg_cache: dict[str, Any] | None = None
    _ops_cfg_cache_ts: datetime | None = None
    _column_cache: dict[tuple[str, str], bool] = {}

    @classmethod
    def _ops_cfg(cls) -> dict[str, Any]:
        now = _now_dt()
        if cls._ops_cfg_cache is not None and cls._ops_cfg_cache_ts is not None:
            age = (now - cls._ops_cfg_cache_ts).total_seconds()
            if age <= 10:
                return cls._ops_cfg_cache
        try:
            cfg = get_ops_control_config() or {}
        except Exception:
            cfg = {}
        cls._ops_cfg_cache = cfg
        cls._ops_cfg_cache_ts = now
        return cfg

    @staticmethod
    def _is_sqlite() -> bool:
        return get_engine().dialect.name == "sqlite"

    @staticmethod
    def _sql_now_expr() -> str:
        return "CURRENT_TIMESTAMP" if DurableJobQueue._is_sqlite() else "now()"

    @staticmethod
    def _sql_fragments() -> tuple[str, str, str, str]:
        # (json cast suffix, timestamptz cast suffix, bool true, bool false)
        if DurableJobQueue._is_sqlite():
            return (":{p}", ":{p}", "1", "0")
        return ("CAST(:{p} AS jsonb)", "CAST(:{p} AS timestamptz)", "TRUE", "FALSE")

    @classmethod
    def _has_column(cls, table: str, column: str) -> bool:
        key = (table.lower(), column.lower())
        if key in cls._column_cache:
            return cls._column_cache[key]

        eng = get_engine()
        with eng.connect() as conn:
            if eng.dialect.name == "sqlite":
                rows = conn.execute(text(f"PRAGMA table_info({table})")).mappings().all()
                ok = any(str(r.get("name") or "").lower() == column.lower() for r in rows)
            else:
                row = conn.execute(
                    text(
                        """
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_schema='public'
                          AND table_name=:t
                          AND column_name=:c
                        LIMIT 1
                        """
                    ),
                    {"t": table, "c": column},
                ).first()
                ok = bool(row)

        cls._column_cache[key] = ok
        return ok

    @classmethod
    def _supports_lease(cls) -> bool:
        return cls._has_column("engine_run_state", "lease_expires_at") and cls._has_column(
            "engine_run_state", "last_heartbeat_at"
        )

    @classmethod
    def _supports_worker_id(cls) -> bool:
        return cls._has_column("engine_run_state", "worker_id")

    @classmethod
    def _supports_idempotency(cls) -> bool:
        return cls._has_column("engine_run_state", "idempotency_key")

    @staticmethod
    def _default_lease_seconds() -> int:
        try:
            v = int(os.getenv("DURABLE_LEASE_SECONDS", "180") or "180")
            return max(30, v)
        except Exception:
            return 180

    @staticmethod
    def _default_heartbeat_seconds() -> int:
        try:
            v = int(os.getenv("DURABLE_HEARTBEAT_SECONDS", "30") or "30")
            return max(5, v)
        except Exception:
            return 30

    @classmethod
    def _stale_running_seconds(cls) -> int:
        default_secs = max(3 * cls._default_heartbeat_seconds(), 180)
        try:
            v = int(os.getenv("DURABLE_RUNNING_STALE_SECONDS", str(default_secs)) or str(default_secs))
            return max(30, v)
        except Exception:
            return default_secs

    @staticmethod
    def _inline_enabled() -> bool:
        raw = os.getenv("DURABLE_QUEUE_INLINE_EXECUTION", "1").strip().lower()
        return raw in {"1", "true", "yes", "on"}

    @staticmethod
    def _timeout_minutes_for(job_name: str) -> int | None:
        """
        Timeout policy (minutes) for running jobs.

        Resolution order:
        1) Job-specific ops config for known jobs
        2) Global ops config
        3) Job-specific env by normalized name
        4) Legacy env for docloader
        5) Global env default

        <= 0 means disabled.
        """
        cfg = DurableJobQueue._ops_cfg()

        def _cfg_int(k: str) -> int | None:
            v = cfg.get(k)
            if v is None:
                return None
            try:
                iv = int(v)
                return None if iv <= 0 else iv
            except Exception:
                return None

        jn = (job_name or "").strip()
        # Phase 7.15b: docloader.scheduled and docloader.run_latest both do the
        # same thing — ingest SEC filings — and both routinely exceed 30 min
        # on nightly runs (~150 symbols × ~6 filings × SEC rate limits).
        # Treat them under the same budget.
        if jn == "docloader.run_latest" or jn == "docloader.scheduled":
            v = _cfg_int("durable_docloader_timeout_minutes")
            if v is not None:
                return v
            return 120  # 2 hours: enough headroom for a full nightly crawl
        if jn == "analyst.pipeline":
            v = _cfg_int("durable_analyst_pipeline_timeout_minutes")
            if v is not None:
                return v
        if jn.startswith("analyst.batch"):
            v = _cfg_int("durable_analyst_batch_timeout_minutes")
            if v is not None:
                return v
            return 120  # 2 hours for batched analyst runs

        v_global = _cfg_int("durable_global_timeout_minutes")
        if v_global is not None:
            return v_global

        normalized = jn.upper().replace(".", "_")
        job_key = f"DURABLE_RUN_MAX_MINUTES_{normalized}"
        raw_job = os.getenv(job_key)
        if raw_job is not None:
            try:
                val = int(raw_job)
                return None if val <= 0 else val
            except Exception:
                pass

        if jn == "docloader.run_latest":
            raw_doc = os.getenv("DURABLE_RUN_MAX_MINUTES_DOCLOADER")
            if raw_doc is None:
                return None
            try:
                val = int(raw_doc)
                return None if val <= 0 else val
            except Exception:
                return None

        try:
            global_default = int(os.getenv("DURABLE_RUN_MAX_MINUTES", "30") or "30")
        except Exception:
            global_default = 30
        return None if global_default <= 0 else global_default

    def _heartbeat_ref(self, state: RunState) -> datetime | None:
        return (
            _parse_dt(state.last_heartbeat_at)
            or _parse_dt(state.updated_at)
            or _parse_dt(state.started_at)
            or _parse_dt(state.created_at)
        )

    def _is_timeout_exceeded(self, state: RunState, max_minutes: int | None) -> bool:
        if max_minutes is None or int(max_minutes) <= 0:
            return False
        if state.status != "running":
            return False
        # Enforce wall-clock runtime, not heartbeat staleness.
        # Heartbeat freshness is already covered by orphan/stale reconciliation.
        ref = _parse_dt(state.started_at) or _parse_dt(state.created_at)
        if not ref:
            return False
        age_min = (_now_dt() - ref).total_seconds() / 60.0
        return age_min > max_minutes

    def _reconcile_timeout_guards(self) -> int:
        require_table("engine_run_state")
        with get_engine().connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT run_id, job_name, status, attempt_count, max_attempts, retryable,
                           created_at, started_at, finished_at, updated_at,
                           last_error, payload_json, result_json,
                           worker_id, lease_expires_at, last_heartbeat_at, idempotency_key
                    FROM engine_run_state
                    WHERE status='running'
                    """
                )
            ).mappings().all()

        stale_ids: list[tuple[str, int]] = []
        for r in rows:
            state = self._to_state(dict(r))
            max_minutes = self._timeout_minutes_for(state.job_name)
            if self._is_timeout_exceeded(state, max_minutes):
                stale_ids.append((state.run_id, int(max_minutes or 0)))

        if not stale_ids:
            return 0

        updated = 0
        now_expr = self._sql_now_expr()
        with get_engine().begin() as conn:
            for run_id, max_minutes in stale_ids:
                res = conn.execute(
                    text(
                        f"""
                        UPDATE engine_run_state
                        SET status='error', retryable=FALSE,
                            finished_at={now_expr},
                            updated_at={now_expr},
                            last_error=:err
                        WHERE run_id=:run_id AND status='running'
                        """
                    ),
                    {
                        "run_id": run_id,
                        "err": f"timeout_guard_exceeded_{max_minutes}m",
                    },
                )
                updated += int(getattr(res, "rowcount", 0) or 0)
        return updated

    def reconcile_orphaned_running_jobs(
        self,
        *,
        reason: str = "orphaned_running_no_active_worker",
        stale_seconds: int | None = None,
    ) -> int:
        """
        Reconcile stale `running` rows only.

        This avoids clobbering active work during rolling restarts where another
        process is still heartbeating the same run.
        """
        require_table("engine_run_state")
        stale_after = max(30, int(stale_seconds or self._stale_running_seconds()))
        cutoff = (_now_dt() - timedelta(seconds=stale_after)).isoformat()
        now_expr = self._sql_now_expr()
        _, ts_tpl, _, _ = self._sql_fragments()

        if self._supports_lease():
            ref_expr = "COALESCE(last_heartbeat_at, updated_at, started_at, created_at)"
        else:
            ref_expr = "COALESCE(updated_at, started_at, created_at)"

        sql = f"""
            UPDATE engine_run_state
            SET status='error',
                retryable=FALSE,
                finished_at={now_expr},
                updated_at={now_expr},
                last_error=:reason
            WHERE status='running'
              AND {ref_expr} <= {ts_tpl.format(p='cutoff')}
        """
        with get_engine().begin() as conn:
            res = conn.execute(text(sql), {"reason": str(reason)[:500], "cutoff": cutoff})
        return int(getattr(res, "rowcount", 0) or 0)

    def _reconcile_runtime_guards(self) -> None:
        self.reconcile_orphaned_running_jobs(reason="orphaned_running_no_active_worker")
        self._reconcile_timeout_guards()

    def enqueue(
        self,
        *,
        job_name: str,
        payload: dict[str, Any] | None = None,
        max_attempts: int = 1,
        idempotency_key: str | None = None,
    ) -> RunState:
        require_table("engine_run_state")
        now_iso = _now_iso()
        json_tpl, ts_tpl, bool_true, _ = self._sql_fragments()

        supports_idempotency = self._supports_idempotency()
        idem_key = (idempotency_key or "").strip() or None

        if supports_idempotency and idem_key:
            with get_engine().connect() as conn:
                row = conn.execute(
                    text(
                        """
                        SELECT *
                        FROM engine_run_state
                        WHERE job_name=:job_name
                          AND idempotency_key=:idempotency_key
                          AND status IN ('queued','running')
                        ORDER BY created_at DESC
                        LIMIT 1
                        """
                    ),
                    {"job_name": job_name, "idempotency_key": idem_key},
                ).mappings().first()
            if row:
                return self._to_state(dict(row))

        run_id = str(uuid.uuid4())
        cols = [
            "run_id",
            "job_name",
            "status",
            "attempt_count",
            "max_attempts",
            "retryable",
            "payload_json",
            "created_at",
            "updated_at",
        ]
        vals = [
            ":run_id",
            ":job_name",
            "'queued'",
            "0",
            ":max_attempts",
            bool_true,
            json_tpl.format(p="payload_json"),
            ts_tpl.format(p="created_at"),
            ts_tpl.format(p="updated_at"),
        ]
        params: dict[str, Any] = {
            "run_id": run_id,
            "job_name": job_name,
            "max_attempts": max(1, int(max_attempts)),
            "payload_json": json.dumps(payload or {}, ensure_ascii=True),
            "created_at": now_iso,
            "updated_at": now_iso,
        }

        if supports_idempotency:
            cols.append("idempotency_key")
            vals.append(":idempotency_key")
            params["idempotency_key"] = idem_key

        sql = f"INSERT INTO engine_run_state ({', '.join(cols)}) VALUES ({', '.join(vals)})"
        with get_engine().begin() as conn:
            conn.execute(text(sql), params)
        state = self.get(run_id)
        if not state:
            raise RuntimeError("failed_to_enqueue_run")
        return state

    def get(self, run_id: str) -> RunState | None:
        require_table("engine_run_state")
        self._reconcile_runtime_guards()
        with get_engine().connect() as conn:
            row = conn.execute(text("SELECT * FROM engine_run_state WHERE run_id=:run_id"), {"run_id": run_id}).mappings().first()
        return self._to_state(dict(row)) if row else None

    def list_recent(self, *, limit: int = 25) -> list[RunState]:
        require_table("engine_run_state")
        self._reconcile_runtime_guards()
        lim = max(1, min(int(limit), 200))
        with get_engine().connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT *
                    FROM engine_run_state
                    ORDER BY COALESCE(updated_at, created_at) DESC
                    LIMIT :lim
                    """
                ),
                {"lim": lim},
            ).mappings().all()
        return [self._to_state(dict(r)) for r in rows]

    def mark_running(self, run_id: str, *, worker_id: str | None = None, lease_seconds: int | None = None) -> None:
        now_iso = _now_iso()
        _, ts_tpl, _, _ = self._sql_fragments()
        sets = [
            "status='running'",
            "attempt_count=attempt_count + 1",
            f"started_at=COALESCE(started_at, {ts_tpl.format(p='now')})",
            f"updated_at={ts_tpl.format(p='now')}",
        ]
        params: dict[str, Any] = {"run_id": run_id, "now": now_iso}

        if self._supports_lease():
            lease_sec = int(lease_seconds or self._default_lease_seconds())
            lease_iso = (_now_dt() + timedelta(seconds=max(30, lease_sec))).isoformat()
            sets.append(f"last_heartbeat_at={ts_tpl.format(p='now')}")
            sets.append(f"lease_expires_at={ts_tpl.format(p='lease_expires_at')}")
            params["lease_expires_at"] = lease_iso

        if self._supports_worker_id():
            sets.append("worker_id=:worker_id")
            params["worker_id"] = worker_id

        sql = f"UPDATE engine_run_state SET {', '.join(sets)} WHERE run_id=:run_id"
        with get_engine().begin() as conn:
            conn.execute(text(sql), params)

    def mark_heartbeat(self, run_id: str, *, worker_id: str | None = None, lease_seconds: int | None = None) -> None:
        """
        Refresh liveness signals for a running job.
        """
        now_iso = _now_iso()
        _, ts_tpl, _, _ = self._sql_fragments()
        sets = [f"updated_at={ts_tpl.format(p='now')}"]
        params: dict[str, Any] = {"run_id": run_id, "now": now_iso}

        if self._supports_lease():
            lease_sec = int(lease_seconds or self._default_lease_seconds())
            lease_iso = (_now_dt() + timedelta(seconds=max(30, lease_sec))).isoformat()
            sets.append(f"last_heartbeat_at={ts_tpl.format(p='now')}")
            sets.append(f"lease_expires_at={ts_tpl.format(p='lease_expires_at')}")
            params["lease_expires_at"] = lease_iso

        where = ["run_id=:run_id", "status='running'"]
        if self._supports_worker_id() and worker_id:
            where.append("worker_id=:worker_id")
            params["worker_id"] = worker_id

        sql = f"UPDATE engine_run_state SET {', '.join(sets)} WHERE {' AND '.join(where)}"
        with get_engine().begin() as conn:
            conn.execute(text(sql), params)

    def mark_success(self, run_id: str, result: Any, *, worker_id: str | None = None) -> None:
        now_iso = _now_iso()
        json_tpl, ts_tpl, _, bool_false = self._sql_fragments()
        sets = [
            "status='success'",
            f"result_json={json_tpl.format(p='result_json')}",
            f"retryable={bool_false}",
            f"finished_at={ts_tpl.format(p='now')}",
            f"updated_at={ts_tpl.format(p='now')}",
        ]
        params: dict[str, Any] = {
            "run_id": run_id,
            "result_json": json.dumps(result, default=str, ensure_ascii=True),
            "now": now_iso,
        }
        where = ["run_id=:run_id"]
        if self._supports_worker_id() and worker_id:
            where.append("worker_id=:worker_id")
            params["worker_id"] = worker_id

        if self._supports_lease():
            sets.append("lease_expires_at=NULL")
            sets.append("last_heartbeat_at=NULL")
        if self._supports_worker_id():
            sets.append("worker_id=NULL")

        sql = f"UPDATE engine_run_state SET {', '.join(sets)} WHERE {' AND '.join(where)}"
        with get_engine().begin() as conn:
            conn.execute(text(sql), params)

    def mark_error(self, run_id: str, error: Exception | str, *, worker_id: str | None = None) -> None:
        err = str(error)[:500]
        now_iso = _now_iso()
        _, ts_tpl, bool_true, bool_false = self._sql_fragments()

        # Phase 7.50 — pull payload_json so we can auto-refund wallet
        # debits when retries exhaust. Refund logic runs after the
        # status-update commits so a refund failure can't corrupt the
        # job-state transition.
        payload_for_refund: dict | None = None
        with get_engine().begin() as conn:
            row = conn.execute(
                text("SELECT attempt_count, max_attempts, payload_json FROM engine_run_state WHERE run_id=:run_id"),
                {"run_id": run_id},
            ).mappings().first()
            attempts = int((row or {}).get("attempt_count") or 0)
            max_attempts = int((row or {}).get("max_attempts") or 1)
            exhausted = attempts >= max_attempts
            if exhausted and row:
                payload_raw = row.get("payload_json")
                if isinstance(payload_raw, str):
                    try:
                        payload_for_refund = json.loads(payload_raw)
                    except Exception:
                        payload_for_refund = None
                elif isinstance(payload_raw, dict):
                    payload_for_refund = payload_raw

            sets = [
                "status=:status",
                "last_error=:last_error",
                "retryable=:retryable",
                f"updated_at={ts_tpl.format(p='now')}",
            ]
            params: dict[str, Any] = {
                "run_id": run_id,
                "status": "error" if exhausted else "queued",
                "last_error": err,
                "retryable": False if exhausted else True,
                "now": now_iso,
            }
            if exhausted:
                sets.append(f"finished_at={ts_tpl.format(p='now')}")
            else:
                sets.append("finished_at=NULL")

            if self._supports_lease():
                sets.append("lease_expires_at=NULL")
                sets.append("last_heartbeat_at=NULL")
            if self._supports_worker_id():
                sets.append("worker_id=NULL")

            where = ["run_id=:run_id"]
            if self._supports_worker_id() and worker_id:
                where.append("worker_id=:worker_id")
                params["worker_id"] = worker_id

            sql = f"UPDATE engine_run_state SET {', '.join(sets)} WHERE {' AND '.join(where)}"
            conn.execute(text(sql), params)

        # Phase 7.50 — auto-refund wallet debits when retries exhaust.
        # Runs AFTER the status update commits, so a refund-side error
        # can't leave the job stuck in some inconsistent state. The
        # underlying refund_debit() is idempotent (matches existing
        # refund_error ledger row by ref_id) so even if mark_error gets
        # called twice via a race, refunds don't double.
        if exhausted and payload_for_refund:
            user_id = payload_for_refund.get("user_id")
            debit_refs = payload_for_refund.get("wallet_debit_refs") or []
            if user_id and debit_refs:
                try:
                    from ..engines.wallet import refund_debit
                except Exception as _imp_e:
                    log.warning("auto-refund import failed: %s", _imp_e)
                    refund_debit = None  # type: ignore
                if refund_debit:
                    for ref_id in debit_refs:
                        try:
                            result = refund_debit(
                                user_id=user_id,
                                ref_id=str(ref_id),
                                reason="refund_error",
                                metadata={"run_id": run_id, "error": err},
                            )
                            log.info(
                                "auto-refund run_id=%s ref=%s result=%s",
                                run_id, ref_id, result,
                            )
                        except Exception as _re:
                            log.exception(
                                "auto-refund failed run_id=%s ref=%s: %s",
                                run_id, ref_id, _re,
                            )

    def claim_next(
        self,
        *,
        worker_id: str,
        job_names: list[str] | None = None,
        lease_seconds: int | None = None,
    ) -> RunState | None:
        require_table("engine_run_state")
        self._reconcile_runtime_guards()

        jnames = [str(j or "").strip() for j in (job_names or []) if str(j or "").strip()]
        params: dict[str, Any] = {}
        where = ["status='queued'"]
        if jnames:
            ph = []
            for i, name in enumerate(jnames):
                key = f"j{i}"
                params[key] = name
                ph.append(f":{key}")
            where.append(f"job_name IN ({', '.join(ph)})")

        select_sql = f"""
            SELECT run_id
            FROM engine_run_state
            WHERE {' AND '.join(where)}
            ORDER BY created_at ASC
            LIMIT 1
        """

        with get_engine().begin() as conn:
            picked = conn.execute(text(select_sql), params).mappings().first()
            if not picked:
                return None
            run_id = str(picked.get("run_id") or "")
            if not run_id:
                return None

            now_iso = _now_iso()
            _, ts_tpl, _, _ = self._sql_fragments()
            sets = [
                "status='running'",
                "attempt_count=attempt_count + 1",
                f"started_at=COALESCE(started_at, {ts_tpl.format(p='now')})",
                f"updated_at={ts_tpl.format(p='now')}",
            ]
            upd_params: dict[str, Any] = {"run_id": run_id, "now": now_iso}

            if self._supports_lease():
                lease_sec = int(lease_seconds or self._default_lease_seconds())
                lease_iso = (_now_dt() + timedelta(seconds=max(30, lease_sec))).isoformat()
                sets.append(f"last_heartbeat_at={ts_tpl.format(p='now')}")
                sets.append(f"lease_expires_at={ts_tpl.format(p='lease_expires_at')}")
                upd_params["lease_expires_at"] = lease_iso
            if self._supports_worker_id():
                sets.append("worker_id=:worker_id")
                upd_params["worker_id"] = worker_id

            res = conn.execute(
                text(f"UPDATE engine_run_state SET {', '.join(sets)} WHERE run_id=:run_id AND status='queued'"),
                upd_params,
            )
            if int(getattr(res, "rowcount", 0) or 0) <= 0:
                return None

            row = conn.execute(text("SELECT * FROM engine_run_state WHERE run_id=:run_id"), {"run_id": run_id}).mappings().first()
            return self._to_state(dict(row)) if row else None

    def execute_claimed(
        self,
        *,
        run_id: str,
        worker_id: str,
        fn: Callable[[], Any],
        lease_seconds: int | None = None,
        heartbeat_seconds: int | None = None,
    ) -> RunState | None:
        hb_interval = max(2, int(heartbeat_seconds or self._default_heartbeat_seconds()))
        stop_heartbeat = threading.Event()

        def _heartbeat() -> None:
            while not stop_heartbeat.wait(timeout=float(hb_interval)):
                try:
                    self.mark_heartbeat(run_id, worker_id=worker_id, lease_seconds=lease_seconds)
                except Exception:
                    pass

        hb_thread = threading.Thread(target=_heartbeat, daemon=True)
        hb_thread.start()
        try:
            out = fn()
            stop_heartbeat.set()
            self.mark_success(run_id, out, worker_id=worker_id)
        except Exception as e:
            stop_heartbeat.set()
            self.mark_error(run_id, e, worker_id=worker_id)
        finally:
            try:
                hb_thread.join(timeout=0.2)
            except Exception:
                pass
        return self.get(run_id)

    def run_once(
        self,
        *,
        job_handlers: dict[str, Callable[[dict[str, Any]], Any]],
        worker_id: str | None = None,
        lease_seconds: int | None = None,
    ) -> RunState | None:
        wid = worker_id or f"worker-{uuid.uuid4().hex[:10]}"
        state = self.claim_next(worker_id=wid, job_names=list(job_handlers.keys()), lease_seconds=lease_seconds)
        if not state:
            return None

        handler = job_handlers.get(state.job_name)
        if handler is None:
            self.mark_error(state.run_id, f"unsupported_job:{state.job_name}", worker_id=wid)
            return self.get(state.run_id)

        payload = state.payload_json or {}
        return self.execute_claimed(
            run_id=state.run_id,
            worker_id=wid,
            fn=lambda: handler(payload),
            lease_seconds=lease_seconds,
        )

    def submit(
        self,
        *,
        job_name: str,
        fn: Callable[[], Any] | None,
        payload: dict[str, Any] | None = None,
        max_attempts: int = 1,
        idempotency_key: str | None = None,
    ) -> RunState:
        state = self.enqueue(
            job_name=job_name,
            payload=payload,
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
        )

        if fn is None or not self._inline_enabled():
            return state

        def _target() -> None:
            while True:
                wid = f"inline-{uuid.uuid4().hex[:10]}"
                self.mark_running(state.run_id, worker_id=wid)
                stop_heartbeat = threading.Event()

                def _heartbeat() -> None:
                    while not stop_heartbeat.wait(timeout=float(self._default_heartbeat_seconds())):
                        try:
                            self.mark_heartbeat(state.run_id, worker_id=wid)
                        except Exception:
                            pass

                hb_thread = threading.Thread(target=_heartbeat, daemon=True)
                hb_thread.start()
                # 2026-05-20 Phase B — set thread-local run_id so the
                # Lead Analyst loop (and any downstream engine) can emit
                # stage progress without needing the run_id threaded
                # through every intermediate function call. Safe-import
                # so jobs that don't use the progress system still work
                # if analyst_progress isn't on the path.
                try:
                    from ..engines.analyst_progress import set_current_run_id as _set_run_id
                except Exception:
                    _set_run_id = None  # type: ignore[assignment]
                if _set_run_id is not None:
                    try:
                        _set_run_id(state.run_id)
                    except Exception:
                        pass
                # 2026-05-20 Phase C.1 — also set thread-local user_id
                # so the Lead Analyst completion hook can emit an
                # in-app notification without threading user_id through
                # every intermediate signature. Reads user_id from the
                # job payload (analysis_eligibility writes it there).
                try:
                    from ..engines.notifications import set_current_user_id as _set_uid
                except Exception:
                    _set_uid = None  # type: ignore[assignment]
                _payload_uid: str | None = None
                if payload and isinstance(payload, dict):
                    _payload_uid = payload.get("user_id") or None
                if _set_uid is not None and _payload_uid:
                    try:
                        _set_uid(_payload_uid)
                    except Exception:
                        pass
                try:
                    out = fn()
                    stop_heartbeat.set()
                    # 2026-05-25 — defensively close the analyst progress row
                    # when the job ends. run_lead_analyst marks the row
                    # complete/failed internally, but if a run finishes via a
                    # path that doesn't reach those hooks (force-accept return,
                    # lost thread-local, etc.) the row leaks as 'running' and
                    # the "N running" pill stays lit until the 30-min cap.
                    # mark_complete is idempotent and no-ops for non-analyst
                    # jobs (UPDATE matches 0 rows). Only fires when the row is
                    # still non-terminal.
                    if _set_run_id is not None:
                        try:
                            from ..engines.analyst_progress import (
                                get_progress as _get_prog,
                                mark_complete as _mc,
                            )
                            _p = _get_prog(state.run_id)
                            if _p and _p.get("status") in ("queued", "running"):
                                _mc(state.run_id)
                        except Exception:
                            pass
                    self.mark_success(state.run_id, out, worker_id=wid)
                    return
                except Exception as e:
                    stop_heartbeat.set()
                    if _set_run_id is not None:
                        try:
                            from ..engines.analyst_progress import (
                                get_progress as _get_prog,
                                mark_failed as _mf,
                            )
                            _p = _get_prog(state.run_id)
                            if _p and _p.get("status") in ("queued", "running"):
                                _mf(state.run_id, f"job error: {e}")
                        except Exception:
                            pass
                    self.mark_error(state.run_id, e, worker_id=wid)
                    cur = self.get(state.run_id)
                    if not cur or cur.status != "queued" or not cur.retryable:
                        return
                    time.sleep(0.2)
                finally:
                    try:
                        hb_thread.join(timeout=0.2)
                    except Exception:
                        pass
                    if _set_uid is not None:
                        try:
                            _set_uid(None)
                        except Exception:
                            pass
                    if _set_run_id is not None:
                        try:
                            _set_run_id(None)
                        except Exception:
                            pass

        threading.Thread(target=_target, daemon=True).start()
        return self.get(state.run_id) or state

    def record_skipped(
        self,
        *,
        job_name: str,
        reason: str,
        payload: dict[str, Any] | None = None,
    ) -> RunState:
        """Phase 7.17c: insert a terminal `skipped` row without running anything.

        Used by scheduler jobs that hit a toggle-disabled short-circuit. The
        dashboard pipeline tile treats `skipped` as amber — pipeline is not
        producing data but the cron fired cleanly.
        """
        require_table("engine_run_state")
        now_iso = _now_iso()
        json_tpl, ts_tpl, _, bool_false = self._sql_fragments()

        run_id = str(uuid.uuid4())
        cols = [
            "run_id",
            "job_name",
            "status",
            "attempt_count",
            "max_attempts",
            "retryable",
            "payload_json",
            "last_error",
            "created_at",
            "updated_at",
            "finished_at",
        ]
        vals = [
            ":run_id",
            ":job_name",
            "'skipped'",
            "0",
            "1",
            bool_false,
            json_tpl.format(p="payload_json"),
            ":last_error",
            ts_tpl.format(p="created_at"),
            ts_tpl.format(p="updated_at"),
            ts_tpl.format(p="finished_at"),
        ]
        params: dict[str, Any] = {
            "run_id": run_id,
            "job_name": job_name,
            "payload_json": json.dumps(payload or {"skipped_reason": reason}, ensure_ascii=True),
            "last_error": str(reason)[:500],
            "created_at": now_iso,
            "updated_at": now_iso,
            "finished_at": now_iso,
        }
        sql = f"INSERT INTO engine_run_state ({', '.join(cols)}) VALUES ({', '.join(vals)})"
        with get_engine().begin() as conn:
            conn.execute(text(sql), params)
        state = self.get(run_id)
        if not state:
            raise RuntimeError("failed_to_record_skipped")
        return state

    @staticmethod
    def _to_state(row: dict[str, Any]) -> RunState:
        def _parse_json(v: Any) -> dict[str, Any] | None:
            if v is None:
                return None
            if isinstance(v, dict):
                return v
            if isinstance(v, str):
                try:
                    obj = json.loads(v)
                    return obj if isinstance(obj, dict) else {"value": obj}
                except Exception:
                    return {"raw": v}
            return {"value": v}

        return RunState(
            run_id=str(row.get("run_id")),
            job_name=str(row.get("job_name") or ""),
            status=str(row.get("status") or "queued"),
            attempt_count=int(row.get("attempt_count") or 0),
            max_attempts=int(row.get("max_attempts") or 1),
            retryable=bool(row.get("retryable")),
            created_at=str(row.get("created_at")),
            started_at=str(row.get("started_at")) if row.get("started_at") else None,
            finished_at=str(row.get("finished_at")) if row.get("finished_at") else None,
            updated_at=str(row.get("updated_at")),
            last_error=str(row.get("last_error")) if row.get("last_error") else None,
            payload_json=_parse_json(row.get("payload_json")),
            result_json=_parse_json(row.get("result_json")),
            worker_id=str(row.get("worker_id")) if row.get("worker_id") else None,
            lease_expires_at=str(row.get("lease_expires_at")) if row.get("lease_expires_at") else None,
            last_heartbeat_at=str(row.get("last_heartbeat_at")) if row.get("last_heartbeat_at") else None,
            idempotency_key=str(row.get("idempotency_key")) if row.get("idempotency_key") else None,
        )


queue = DurableJobQueue()


# ---------------------------------------------------------------------------
# Phase 5B event monitor job handlers
# ---------------------------------------------------------------------------

log = logging.getLogger(__name__)


def _run_targeted_analyst(payload: dict) -> dict:
    """Run the Lead Analyst on a SINGLE symbol, triggered by a material
    8-K event or 5%+ price move.

    Pre-S2 this called run_analyst_latest() which ran the full universe
    batch on every trigger (180 symbols × ~$2.50 = ~$450 per fire). That
    cost-explosion bug was the reason EVENT_MONITOR_ENABLED was off in
    prod. S2 reroutes to scripts/run_lead_analyst_batch.py --symbols=X
    in a subprocess so we run exactly one symbol with a 15-minute hard
    timeout. The same env-vars / flags / model selection apply.

    The subprocess isolation is also defensive: a bug in the LA loop
    can't crash the durable-job worker."""
    import os
    import subprocess
    import sys

    symbol = payload.get("symbol")
    region = payload.get("region", "us")
    if not symbol:
        return {"ok": False, "error": "symbol required"}

    # Resolve the project root so subprocess can find the batch script
    # whether the worker is running from /app (Fly) or services/api (local).
    candidates = [
        "/app/scripts/run_lead_analyst_batch.py",
        os.path.join(os.getcwd(), "scripts/run_lead_analyst_batch.py"),
    ]
    script_path = next((p for p in candidates if os.path.isfile(p)), None)
    if not script_path:
        return {"ok": False, "error": "run_lead_analyst_batch.py not found"}
    project_root = os.path.dirname(os.path.dirname(script_path))  # /app or services/api

    env = {**os.environ}
    env["PYTHONPATH"] = project_root + ":" + (env.get("PYTHONPATH") or "")

    try:
        result = subprocess.run(
            [sys.executable, "-u", script_path, f"--symbols={symbol.upper()}"],
            cwd=project_root,
            env=env,
            timeout=900,        # 15-min hard cap per single-symbol LA run
            check=False,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired:
        log.warning("_run_targeted_analyst(%s) timed out after 900s", symbol)
        return {"ok": False, "symbol": symbol, "error": "subprocess_timeout"}
    except Exception as e:
        log.exception("_run_targeted_analyst(%s) failed to launch: %s", symbol, e)
        return {"ok": False, "error": str(e)}

    # Surface a tail of stdout for observability without bloating the
    # durable_jobs row payload. The batch script prints a SUMMARY block at
    # the end which is the most useful slice.
    return {
        "ok": result.returncode == 0,
        "symbol": symbol,
        "region": region,
        "returncode": result.returncode,
        "stdout_tail": (result.stdout or "")[-800:],
        "stderr_tail": (result.stderr or "")[-400:] if result.returncode != 0 else "",
    }


def _run_earnings_review(payload: dict) -> dict:
    """Triggered when an earnings 8-K is detected for a covered symbol."""
    symbol = payload.get("symbol")
    report_date = payload.get("report_date")
    if not symbol:
        return {"ok": False, "error": "symbol required"}
    log.info("earnings_review triggered for %s on %s", symbol, report_date)
    # Auto-parsing of actual EPS/revenue from earnings press release is a future task.
    return {"ok": True, "symbol": symbol, "status": "review_queued"}


# Map job names to handlers (for use with queue.run_once)
EVENT_MONITOR_JOB_HANDLERS: dict[str, Any] = {
    "targeted_analyst_refresh": _run_targeted_analyst,
    "earnings_review_job": _run_earnings_review,
}


def reconcile_orphaned_running_jobs(
    reason: str = "orphaned_running_no_active_worker",
    stale_seconds: int | None = None,
) -> int:
    """
    Mark stale running jobs as failed after process restart/worker loss.
    """
    return queue.reconcile_orphaned_running_jobs(reason=reason, stale_seconds=stale_seconds)
