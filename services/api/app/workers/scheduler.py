import logging
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from ..core.config import settings
from ..engines.screener import run_hybrid_screener_configurable
from ..engines.docloader import run_doc_loader_latest, get_doc_ingestion_enabled
from ..engines.analyst import run_analyst_latest
from .durable_jobs import queue

log = logging.getLogger(__name__)
_scheduler: BackgroundScheduler | None = None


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

    sched.start()
    _scheduler = sched

    log.info("Weekly scheduler started (Sunday run).")
    return sched
