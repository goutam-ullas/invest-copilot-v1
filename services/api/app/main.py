import os
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from .core.logging import setup_logging
from .core.config import settings

# Sentry — initialize before app creation so all errors are captured
if settings.SENTRY_DSN:
    try:
        import sentry_sdk

        # Pre-beta legal review B4 — scrub PII fields from events before
        # they leave our infra. send_default_pii=False handles common
        # cases; this hook covers the long tail (user_id, broker tokens
        # in stack frame locals, etc.).
        _PII_KEYS = {
            "email", "user_email", "auth_token", "access_token",
            "refresh_token", "secret", "user_secret", "user_secret_enc",
            "api_key", "password", "stripe_customer_id",
            "stripe_subscription_id", "snaptrade_user_id",
            "broker_account_ref", "authorization", "authorizationid",
            "x-dawo-key",  # per-user API key (plaintext bearer) — scrub from telemetry
        }
        _REDACTED = "[redacted]"

        def _scrub(value):
            if value is None:
                return value
            if isinstance(value, dict):
                return {
                    k: (_REDACTED if str(k).lower() in _PII_KEYS else _scrub(v))
                    for k, v in value.items()
                }
            if isinstance(value, list):
                return [_scrub(v) for v in value]
            if isinstance(value, tuple):
                return tuple(_scrub(v) for v in value)
            return value

        def _before_send(event, _hint):
            try:
                if event.get("user"):
                    uid = event["user"].get("id") or event["user"].get("user_id")
                    event["user"] = {"id": str(uid)} if uid else None
                if event.get("request", {}).get("headers"):
                    headers = event["request"]["headers"]
                    for k in list(headers.keys()):
                        if str(k).lower() in _PII_KEYS:
                            headers[k] = _REDACTED
                for key in ("extra", "contexts"):
                    if key in event:
                        event[key] = _scrub(event[key])
                if isinstance(event.get("breadcrumbs"), dict):
                    crumbs = event["breadcrumbs"].get("values") or []
                    for crumb in crumbs:
                        if isinstance(crumb, dict) and "data" in crumb:
                            crumb["data"] = _scrub(crumb["data"])
            except Exception:
                pass  # never block error reporting on filter failure
            return event

        sentry_sdk.init(
            dsn=settings.SENTRY_DSN,
            traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
            environment=os.getenv("FLY_APP_NAME", "local"),
            send_default_pii=False,
            before_send=_before_send,
        )
    except Exception:
        pass  # Sentry init failure should never block startup
from .routes.health import router as health_router
from .routes.engines import router as engines_router, public_router
from .routes.pfic_public import router as pfic_public_router
from .routes.workbench_public import router as workbench_public_router
from .routes.diagnostic_public import router as diagnostic_public_router
from .routes.symbol_extras import router as symbol_extras_router
from .routes.macro import router as macro_router
from .routes.news import router as news_router
from .routes.symbols import router as symbols_router
from .routes.advisor import router as advisor_router
from .routes.portfolio import router as portfolio_router
from .routes.auth import router as auth_router
from .routes.brokers import router as brokers_router
from .routes.billing import router as billing_router
from .routes.investigations import router as investigations_router
from .routes.feedback import router as feedback_router
from .routes.slack import router as slack_router
from .routes.track_record import router as track_record_router
from .routes.track_along import router as track_along_router
from .routes.unsubscribe import router as unsubscribe_router
from .routes.transition import router as transition_router
from .routes.reviews import router as reviews_router
from .migrations import run_migrations
from .workers.durable_jobs import reconcile_orphaned_running_jobs
from .workers.runner import start_embedded_worker_if_enabled, stop_embedded_worker

app = FastAPI(title="Invest Copilot API", version="0.1.0")

# Slowapi rate limiter — used by /stock/demo endpoint
from .routes.engines import _demo_limiter as _limiter
app.state.limiter = _limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
log = logging.getLogger(__name__)


def _cors_origins() -> list[str]:
    raw = os.getenv(
        "CORS_ALLOW_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,"
        "https://web-inky-tau-12.vercel.app,"
        "https://dawo.ai,https://www.dawo.ai",
    )
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    return origins or ["http://localhost:3000"]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key", "X-User-Id", "Idempotency-Key", "X-Dawo-Key"],
)

# 2026-05-18 — Idempotency middleware so retried POSTs from the frontend
# (after a transient TypeError / 5xx) dedupe server-side. Applies only
# when the request carries an `Idempotency-Key` header; otherwise it's
# a passthrough. See app/middleware/idempotency.py.
from .middleware.idempotency import IdempotencyMiddleware
# Pricing v2 opens the lab to anonymous callers; bound it. Only applies to
# unauthenticated requests on the transition surface — see the module docstring
# for why this is a per-process courtesy limit rather than a global budget.
from .core.anon_rate_limit import AnonRateLimitMiddleware
app.add_middleware(AnonRateLimitMiddleware)

app.add_middleware(IdempotencyMiddleware)

# Cookie-independent beta diagnostics: records minimal authenticated API
# activity so a denied PostHog consent banner does not erase "last seen /
# feature used" visibility. See app/middleware/activity.py for the privacy
# boundary (no bodies, query strings, raw IPs, or emails).
from .middleware.activity import ActivityMiddleware
app.add_middleware(ActivityMiddleware)

setup_logging()

# Routers already define their own prefixes
app.include_router(health_router)
app.include_router(public_router)   # public (no auth) — must come before engines_router
app.include_router(pfic_public_router)  # public (no auth) — PFIC calculator
app.include_router(workbench_public_router)  # public (no auth) — backtest workbench
app.include_router(diagnostic_public_router)  # cross-border diagnostic
app.include_router(engines_router)
# The hosted MCP server (connector plan, 2026-09-11): POST /mcp, the
# protected-resource metadata, and /mcp/health. Public discovery; tools need
# a Supabase access token. See app/mcp/server.py.
from .mcp.server import router as mcp_router
app.include_router(mcp_router)
app.include_router(symbol_extras_router)
app.include_router(macro_router)
app.include_router(news_router)
app.include_router(symbols_router)
app.include_router(advisor_router)
app.include_router(portfolio_router)
app.include_router(auth_router)
app.include_router(brokers_router)
app.include_router(billing_router)
app.include_router(investigations_router)
app.include_router(feedback_router)
app.include_router(slack_router)
# Phase 7.37 — public track-record page; no auth required.
app.include_router(track_record_router)
app.include_router(track_along_router)
# Pre-beta legal review B2 — public CAN-SPAM unsubscribe.
app.include_router(unsubscribe_router)
app.include_router(transition_router)  # the transition plan + century evidence
app.include_router(reviews_router)  # client-owned adviser review workspace


@app.on_event("startup")
def _startup():
    # Validate env at runtime (prevents import-time crash loops on Fly)
    settings.validate()

    if settings.ALLOW_INSECURE_USER_ID_HEADER:
        log.warning(
            "SECURITY: ALLOW_INSECURE_USER_ID_HEADER=true — any caller can set X-User-Id "
            "to any value without authentication. Disable this in production."
        )

    # Keep schema ahead of runtime usage (Alembic-style lightweight runner)
    run_migrations()

    # Instrument every Anthropic call so spend is cost-attributed in llm_usage.
    try:
        from .integrations.llm_usage import install_llm_usage_tracking
        install_llm_usage_tracking()
    except Exception:
        pass

    # Reconcile stale orphaned runs (heartbeat-aware) after process restart.
    try:
        reconciled = reconcile_orphaned_running_jobs()
        if reconciled:
            log.warning("Reconciled %s orphaned running durable job(s) after startup.", reconciled)
    except Exception:
        # Startup should continue even if reconciliation fails.
        pass

    # Optional embedded worker loop for non-inline queue execution.
    try:
        if start_embedded_worker_if_enabled():
            log.info("Embedded durable worker enabled.")
    except Exception:
        pass

    # Optional scheduler.
    # On Fly there is a dedicated `scheduler` process (scripts.run_scheduler)
    # that runs cron. The `app` process is `uvicorn --workers 2` across 2
    # machines = 4 processes; if each also started the scheduler we'd run every
    # cron job 4× (duplicate LLM spend) AND saturate each app process's DB pool
    # with universe-wide fan-out, starving customer reads. So: never start the
    # embedded scheduler inside a Fly process group other than `scheduler`.
    # Locally (FLY_PROCESS_GROUP unset) ENABLE_SCHEDULER behaves as before.
    if settings.ENABLE_SCHEDULER:
        _fpg = os.getenv("FLY_PROCESS_GROUP")
        if _fpg and _fpg != "scheduler":
            log.info(
                "Skipping embedded scheduler in Fly process group %r "
                "(dedicated scheduler process handles cron).", _fpg,
            )
        else:
            from .workers.scheduler import start_scheduler
            start_scheduler()

    # Backfill app_users for portfolio holders who don't have a row yet
    try:
        from .routes.auth import backfill_app_users
        backfill_app_users()
    except Exception as _e:
        log.warning("app_users backfill failed (non-fatal): %s", _e)

    # Bootstrap: if analyst_rankings is empty, trigger an immediate run so new
    # users see data without waiting for the next scheduled run (up to 24h away).
    import threading

    def _bootstrap_if_empty():
        try:
            from .db import get_engine
            from sqlalchemy import text
            with get_engine().connect() as conn:
                count = conn.execute(text("SELECT COUNT(*) FROM analyst_rankings")).scalar() or 0
            if count == 0:
                log.info("Bootstrap: analyst_rankings empty — triggering immediate screener + analyst run")
                from .workers.scheduler import job_screener, job_analyst
                job_screener()
                job_analyst()
            else:
                log.info("Bootstrap: analyst_rankings has %d rows — skipping bootstrap run", count)
        except Exception as _e:
            log.warning("Bootstrap check failed (non-fatal): %s", _e)

    threading.Thread(target=_bootstrap_if_empty, daemon=True, name="bootstrap").start()


@app.on_event("shutdown")
def _shutdown():
    try:
        stop_embedded_worker(timeout_seconds=2.0)
    except Exception:
        pass
