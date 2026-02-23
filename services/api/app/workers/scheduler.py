import logging
import os
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from ..core.config import settings
from ..engines.screener import run_hybrid_screener_configurable
from ..engines.docloader import run_doc_loader_latest, get_doc_ingestion_enabled
from ..engines.analyst import run_analyst_latest
from ..engines.phase1_sources import run_phase1_sources_refresh
from ..engines.production_validation import run_production_validation
from ..engines.eval_recommendation import run_recommendation_eval
from ..engines.eval_calibration import run_calibration_eval
from ..engines.eval_outcomes_pit import run_outcomes_pit_materialization
from .durable_jobs import queue

log = logging.getLogger(__name__)
_scheduler: BackgroundScheduler | None = None
_DEFAULT_EVAL_MODEL_VERSION = str(os.getenv("EVAL_CONFIDENCE_MODEL_VERSION", "deterministic_action_v1") or "").strip() or "deterministic_action_v1"


def job_screener():
    return run_hybrid_screener_configurable(user_id=settings.DEFAULT_USER_ID)


def job_doc_loader():
    if not get_doc_ingestion_enabled():
        log.info("Skipping scheduled doc ingestion: toggle is disabled.")
        return {"ok": False, "skipped": True, "reason": "doc_ingestion_disabled"}
    state = queue.submit(job_name="docloader.scheduled", fn=lambda: run_doc_loader_latest(), max_attempts=2)
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_analyst():
    state = queue.submit(
        job_name="analyst.scheduled",
        fn=lambda: run_analyst_latest(user_id=settings.DEFAULT_USER_ID),
        max_attempts=2,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_reallocator():
    log.info("Reallocator scheduled job is currently disabled.")
    return {"ok": False, "skipped": True, "reason": "reallocator_not_configured"}


def job_phase1_sources():
    state = queue.submit(
        job_name="phase1.sources.refresh",
        payload={"region": "us", "allow_external": True, "strict": False},
        fn=lambda: run_phase1_sources_refresh(region="us", allow_external=True, strict=False),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_production_validation():
    state = queue.submit(
        job_name="validation.production.run",
        payload={"region": "us", "strict": True, "run_scope": "ops"},
        fn=lambda: run_production_validation(region="us", strict=True, run_scope="ops"),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_eval_shadow_recommendation():
    state = queue.submit(
        job_name="eval.recommendation.backtest",
        payload={"region": "us", "max_rows": 3000, "mode": "shadow", "confidence_model_version": _DEFAULT_EVAL_MODEL_VERSION},
        fn=lambda: run_recommendation_eval(
            region="us",
            max_rows=3000,
            mode="shadow",
            confidence_model_version=_DEFAULT_EVAL_MODEL_VERSION,
        ),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_eval_outcomes_materialize():
    state = queue.submit(
        job_name="eval.outcomes.materialize",
        payload={"region": "us", "max_rows": 50000, "lookback_days": 730, "mature_only": False},
        fn=lambda: run_outcomes_pit_materialization(
            region="us",
            max_rows=50000,
            lookback_days=730,
            mature_only=False,
        ),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def job_eval_shadow_calibration():
    state = queue.submit(
        job_name="eval.calibration.run",
        payload={"region": "us", "max_rows": 3000, "mode": "shadow", "confidence_model_version": _DEFAULT_EVAL_MODEL_VERSION},
        fn=lambda: run_calibration_eval(
            region="us",
            max_rows=3000,
            mode="shadow",
            confidence_model_version=_DEFAULT_EVAL_MODEL_VERSION,
        ),
        max_attempts=1,
    )
    return {"ok": True, "queued": True, "run_id": state.run_id, "status": state.status}


def start_scheduler():
    global _scheduler
    if _scheduler is not None:
        return _scheduler

    sched = BackgroundScheduler(timezone=settings.SCHEDULE_TZ)

    # Run once per week (Sunday early morning)
    # Change day_of_week if you want: mon, tue, wed, thu, fri, sat, sun
    sched.add_job(
        job_screener,
        CronTrigger(day_of_week="sat", hour=2, minute=0),
        id="screener",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    sched.add_job(
        job_doc_loader,
        CronTrigger(day_of_week="sun", hour=2, minute=0),
        id="doc_loader",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    sched.add_job(
        job_analyst,
        CronTrigger(day_of_week="sun", hour=3, minute=0),
        id="analyst",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    sched.add_job(
        job_reallocator,
        CronTrigger(day_of_week="sun", hour=4, minute=0),
        id="reallocator",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Keep external Phase-1 source caches warm for recommendation gating.
    sched.add_job(
        job_phase1_sources,
        CronTrigger(hour=1, minute=15),
        id="phase1_sources_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Run strict production validation after ingestion has landed.
    sched.add_job(
        job_production_validation,
        CronTrigger(hour=1, minute=45),
        id="production_validation",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Shadow evals run on live data but do not change user-facing recommendations.
    sched.add_job(
        job_eval_outcomes_materialize,
        CronTrigger(hour=2, minute=5),
        id="eval_outcomes_materialize",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    sched.add_job(
        job_eval_shadow_recommendation,
        CronTrigger(hour=2, minute=15),
        id="shadow_eval_recommendation",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    sched.add_job(
        job_eval_shadow_calibration,
        CronTrigger(hour=2, minute=25),
        id="shadow_eval_calibration",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    sched.start()
    _scheduler = sched

    log.info("Scheduler started (weekly core jobs + daily phase1 ingestion/validation + shadow evals).")
    return sched
