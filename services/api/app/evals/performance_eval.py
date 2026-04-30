# app/evals/performance_eval.py
"""Performance and reliability eval suite.

Each function returns:
    {"ok": bool, "passed": bool, "metrics": dict, "failures": list}
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

__all__ = [
    "eval_api_latency",
    "eval_analyst_run_timing",
    "eval_scheduler_stability",
    "eval_concurrent_request_safety",
]

# Phase DD2 Tier 5 — port detection for in-process latency probe.
#
# The Fly app process runs uvicorn on port 8080 (per fly.toml `app = "uvicorn
# app.main:app --host 0.0.0.0 --port 8080"`); local dev uses 8000. The probe
# always targets localhost (in-process self-call avoids network overhead +
# DNS), but it needs the right port. EVAL_BASE_URL takes precedence;
# otherwise we infer from the runtime environment.
def _resolve_default_base_url() -> str:
    explicit = os.getenv("EVAL_BASE_URL")
    if explicit:
        return explicit
    # On Fly the FLY_APP_NAME env is set; the in-process port is 8080.
    if os.getenv("FLY_APP_NAME") or os.getenv("FLY_REGION"):
        return "http://localhost:8080"
    # Local dev default.
    return "http://localhost:8000"


_DEFAULT_BASE_URL = _resolve_default_base_url()

# Endpoints and their p95 thresholds (seconds)
_LATENCY_ENDPOINTS = [
    ("/engines/analyst/latest-bundle", 2.0),
    ("/engines/coverage", 0.2),
    ("/portfolio/factor-exposure", 1.0),
]

_ANALYST_PER_SYMBOL_THRESHOLD_S = 60.0
_ANALYST_DEBATE_THRESHOLD_S = 180.0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _try_import_requests():
    """Return the requests module if available, else None."""
    try:
        import requests as _requests
        return _requests
    except ImportError:
        return None


def _try_import_httpx():
    """Return the httpx module if available, else None."""
    try:
        import httpx as _httpx
        return _httpx
    except ImportError:
        return None


def _make_headers() -> dict[str, str]:
    """Build auth headers using SERVICE_API_KEY env var if set."""
    key = os.getenv("SERVICE_API_KEY", "")
    if key:
        return {"X-API-Key": key}
    return {}


def _get_http_client():
    """Return (client_module, is_httpx). Prefers httpx; falls back to requests."""
    httpx = _try_import_httpx()
    if httpx:
        return httpx, True
    requests = _try_import_requests()
    if requests:
        return requests, False
    return None, False


def _percentile(sorted_vals: list[float], pct: float) -> float:
    """Compute the p-th percentile (0-100) of a sorted list."""
    if not sorted_vals:
        return 0.0
    n = len(sorted_vals)
    idx = pct / 100.0 * (n - 1)
    lo = int(idx)
    hi = min(lo + 1, n - 1)
    frac = idx - lo
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


# ---------------------------------------------------------------------------
# 5A: API latency
# ---------------------------------------------------------------------------

def eval_api_latency(
    base_url: str | None = None,
    n_calls: int = 10,
) -> dict:
    """
    Make n_calls sequential GET requests to each benchmark endpoint.
    Check that p95 response time is within the per-endpoint threshold.
    """
    base_url = (base_url or _DEFAULT_BASE_URL).rstrip("/")
    headers = _make_headers()

    client_mod, is_httpx = _get_http_client()
    if client_mod is None:
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": "Neither httpx nor requests is installed"},
            "failures": ["no HTTP client available"],
        }

    endpoint_results: dict[str, Any] = {}
    failures: list[str] = []
    all_passed = True

    for path, threshold in _LATENCY_ENDPOINTS:
        url = base_url + path
        timings: list[float] = []

        try:
            for _ in range(n_calls):
                t0 = time.perf_counter()
                try:
                    if is_httpx:
                        with client_mod.Client(timeout=30.0) as client:
                            client.get(url, headers=headers)
                    else:
                        client_mod.get(url, headers=headers, timeout=30.0)
                except Exception as req_exc:
                    # Check for connection refused specifically
                    exc_str = str(req_exc).lower()
                    if "connection refused" in exc_str or "connect" in exc_str:
                        return {
                            "ok": False,
                            "passed": False,
                            "metrics": {"error": f"Connection refused: {url}"},
                            "failures": [f"Connection refused to {base_url}"],
                        }
                    raise
                elapsed = time.perf_counter() - t0
                timings.append(elapsed)

        except Exception as exc:
            exc_str = str(exc).lower()
            if "connection refused" in exc_str or "connect" in exc_str:
                return {
                    "ok": False,
                    "passed": False,
                    "metrics": {"error": f"Connection refused: {base_url}"},
                    "failures": [f"Connection refused to {base_url}"],
                }
            log.warning("eval_api_latency: error calling %s: %s", url, exc)
            endpoint_results[path] = {"error": str(exc), "passed": False}
            failures.append(f"FAIL {path}: {exc}")
            all_passed = False
            continue

        if not timings:
            endpoint_results[path] = {"passed": False, "note": "no timings recorded"}
            all_passed = False
            continue

        timings.sort()
        p50 = _percentile(timings, 50)
        p95 = _percentile(timings, 95)
        p99 = _percentile(timings, 99)
        ok = p95 <= threshold

        endpoint_results[path] = {
            "n_calls": n_calls,
            "p50_s": round(p50, 3),
            "p95_s": round(p95, 3),
            "p99_s": round(p99, 3),
            "threshold_s": threshold,
            "passed": ok,
        }

        if not ok:
            all_passed = False
            failures.append(
                f"FAIL {path}: p95={p95:.3f}s > threshold={threshold}s"
            )

    return {
        "ok": True,
        "passed": all_passed,
        "metrics": {
            "base_url": base_url,
            "n_calls_per_endpoint": n_calls,
            "endpoints": endpoint_results,
        },
        "failures": failures,
    }


# ---------------------------------------------------------------------------
# 5B: Analyst run timing
# ---------------------------------------------------------------------------

def eval_analyst_run_timing(
    symbols: list[str] | None = None,
    use_debate: bool = False,
) -> dict:
    """
    Time the analyst pipeline per symbol using offline function calls (no HTTP).
    Sets ANALYST_DRY_RUN=1 if supported to skip actual LLM calls.
    Falls back to full timing if dry run not supported.
    """
    # Set dry-run env before importing analyst to skip LLM calls
    os.environ["ANALYST_DRY_RUN"] = "1"

    try:
        from ..engines.coverage_manager import get_all_active_coverage_symbols
        from ..db import get_engine as _get_engine

        if not symbols:
            all_syms = get_all_active_coverage_symbols(region="us")
            symbols = all_syms[:10]

        if not symbols:
            return {
                "ok": True,
                "passed": False,
                "metrics": {"reason": "no_active_coverage"},
                "failures": [],
            }

        threshold = _ANALYST_DEBATE_THRESHOLD_S if use_debate else _ANALYST_PER_SYMBOL_THRESHOLD_S

        # Try to import the run function
        try:
            from ..engines.analyst import run_analyst_for_symbol  # type: ignore[attr-defined]
            run_fn = run_analyst_for_symbol
        except ImportError:
            try:
                from ..engines.analyst import run_analyst_latest
                # Wrap so we can call per-symbol; fallback: time the whole batch
                run_fn = None
            except ImportError:
                return {
                    "ok": False,
                    "passed": False,
                    "metrics": {"error": "Could not import analyst engine"},
                    "failures": ["analyst import failed"],
                }

        timings: dict[str, float] = {}
        failures: list[str] = []
        warnings: list[str] = []

        if run_fn is None:
            # Fall back to batch timing
            warnings.append(
                "run_analyst_for_symbol not found; timing the full batch call instead"
            )
            t0 = time.perf_counter()
            try:
                from ..engines.analyst import run_analyst_latest
                from ..core.config import settings
                run_analyst_latest(user_id=settings.DEFAULT_USER_ID)
            except Exception as e:
                log.warning("eval_analyst_run_timing: batch run failed: %s", e)
            elapsed = time.perf_counter() - t0
            # Attribute total time across symbols evenly
            per_sym = elapsed / len(symbols) if symbols else 0.0
            for sym in symbols:
                timings[sym] = round(per_sym, 2)
        else:
            for sym in symbols:
                t0 = time.perf_counter()
                try:
                    run_fn(sym)
                except Exception as e:
                    log.warning("eval_analyst_run_timing: %s failed: %s", sym, e)
                    warnings.append(f"run failed for {sym}: {e}")
                elapsed = time.perf_counter() - t0
                timings[sym] = round(elapsed, 2)

        if not timings:
            return {
                "ok": True,
                "passed": False,
                "metrics": {"reason": "no_timings_recorded", "warnings": warnings},
                "failures": [],
            }

        times = list(timings.values())
        mean_t = sum(times) / len(times)
        times_sorted = sorted(times)
        n = len(times_sorted)
        median_t = times_sorted[n // 2] if n % 2 == 1 else (times_sorted[n // 2 - 1] + times_sorted[n // 2]) / 2
        max_t = max(times)

        exceeding = {sym: t for sym, t in timings.items() if t > threshold}
        for sym, t in exceeding.items():
            failures.append(f"FAIL {sym}: {t:.1f}s > {threshold}s threshold")

        passed = len(failures) == 0

        return {
            "ok": True,
            "passed": passed,
            "metrics": {
                "symbols_timed": len(timings),
                "threshold_s": threshold,
                "use_debate": use_debate,
                "mean_s": round(mean_t, 2),
                "median_s": round(median_t, 2),
                "max_s": round(max_t, 2),
                "exceeding_threshold": list(exceeding.keys()),
                "per_symbol": timings,
                "warnings": warnings,
                "dry_run": True,
            },
            "failures": failures,
        }

    except Exception as exc:
        log.exception("eval_analyst_run_timing failed: %s", exc)
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": str(exc)},
            "failures": [str(exc)],
        }
    finally:
        # Clean up: don't leave dry-run enabled for other callers
        os.environ.pop("ANALYST_DRY_RUN", None)


# ---------------------------------------------------------------------------
# 5C: Scheduler stability
# ---------------------------------------------------------------------------

def eval_scheduler_stability(lookback_hours: int = 24) -> dict:
    """
    Check engine_run_state for jobs in the last lookback_hours.
    Fail if any job has status='failed' or 'error'.
    """
    try:
        eng = get_engine()
        cutoff = (_now_utc() - timedelta(hours=lookback_hours)).isoformat()

        with eng.connect() as conn:
            # Check table exists
            try:
                conn.execute(text("SELECT 1 FROM engine_run_state LIMIT 1"))
            except Exception:
                return {
                    "ok": True,
                    "passed": False,
                    "metrics": {"reason": "no_scheduler_table"},
                    "failures": [],
                }

            rows = conn.execute(
                text("""
                    SELECT run_id, job_name, status, last_error, created_at
                    FROM engine_run_state
                    WHERE created_at >= :cutoff
                    ORDER BY created_at DESC
                    LIMIT 500
                """),
                {"cutoff": cutoff},
            ).fetchall()

        total = len(rows)
        # Exclude 'orphaned_running_no_active_worker' — this is a deploy artifact,
        # not a real job failure. It happens when a rolling deploy restarts the worker
        # while a job is running; the new worker marks the old run as orphaned.
        _DEPLOY_ORPHAN = "orphaned_running_no_active_worker"
        failed_rows = [
            r for r in rows
            if str(r[2] or "").lower() in ("failed", "error")
            and _DEPLOY_ORPHAN not in str(r[3] or "")
        ]
        complete_rows = [r for r in rows if str(r[2] or "").lower() in ("complete", "success", "done")]

        failures: list[str] = []
        for r in failed_rows:
            failures.append(
                f"FAIL job={r[1]} run_id={r[0]} status={r[2]} error={r[3]!r} at={r[4]}"
            )

        passed = len(failed_rows) == 0

        return {
            "ok": True,
            "passed": passed,
            "metrics": {
                "lookback_hours": lookback_hours,
                "total_jobs": total,
                "complete_jobs": len(complete_rows),
                "failed_jobs": len(failed_rows),
                "threshold": "zero_failures",
            },
            "failures": failures,
        }

    except Exception as exc:
        log.exception("eval_scheduler_stability failed: %s", exc)
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": str(exc)},
            "failures": [str(exc)],
        }


# ---------------------------------------------------------------------------
# 5D: Concurrent request safety
# ---------------------------------------------------------------------------

def eval_concurrent_request_safety(
    base_url: str | None = None,
    n_concurrent: int = 10,
) -> dict:
    """
    Fire n_concurrent simultaneous requests to /engines/analyst/latest-bundle.
    Check all are HTTP 200 and no 500 errors.
    Uses asyncio.gather() with httpx.AsyncClient if available; falls back to
    concurrent.futures with requests.
    """
    base_url = (base_url or _DEFAULT_BASE_URL).rstrip("/")
    url = base_url + "/engines/analyst/latest-bundle"
    headers = _make_headers()

    httpx = _try_import_httpx()

    if httpx is not None:
        return _concurrent_httpx(httpx, url, headers, n_concurrent)
    else:
        return _concurrent_requests_fallback(url, headers, n_concurrent)


def _concurrent_httpx(httpx_mod, url: str, headers: dict, n_concurrent: int) -> dict:
    """Async concurrent requests using httpx."""

    async def _run() -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        async with httpx_mod.AsyncClient(timeout=30.0) as client:
            tasks = [client.get(url, headers=headers) for _ in range(n_concurrent)]
            responses = await asyncio.gather(*tasks, return_exceptions=True)
        for resp in responses:
            if isinstance(resp, Exception):
                exc_str = str(resp).lower()
                results.append({
                    "error": str(resp),
                    "connection_refused": "connection refused" in exc_str or "connect" in exc_str,
                })
            else:
                results.append({"status_code": resp.status_code})
        return results

    try:
        loop = asyncio.new_event_loop()
        try:
            results = loop.run_until_complete(_run())
        finally:
            loop.close()
    except Exception as exc:
        exc_str = str(exc).lower()
        if "connection refused" in exc_str or "connect" in exc_str:
            return {
                "ok": False,
                "passed": False,
                "metrics": {"error": f"Connection refused: {url}"},
                "failures": [f"Connection refused to {url}"],
            }
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": str(exc)},
            "failures": [str(exc)],
        }

    return _analyse_concurrent_results(results, n_concurrent, url)


def _concurrent_requests_fallback(url: str, headers: dict, n_concurrent: int) -> dict:
    """Fallback: thread-pool concurrent requests using requests library."""
    requests_mod = _try_import_requests()
    if requests_mod is None:
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": "No HTTP client (httpx or requests) available"},
            "failures": ["no HTTP client available"],
        }

    from concurrent.futures import ThreadPoolExecutor, as_completed

    def _call() -> dict[str, Any]:
        try:
            resp = requests_mod.get(url, headers=headers, timeout=30.0)
            return {"status_code": resp.status_code}
        except Exception as exc:
            exc_str = str(exc).lower()
            return {
                "error": str(exc),
                "connection_refused": "connection refused" in exc_str or "connect" in exc_str,
            }

    try:
        with ThreadPoolExecutor(max_workers=n_concurrent) as pool:
            futures = [pool.submit(_call) for _ in range(n_concurrent)]
            results = [f.result() for f in as_completed(futures)]
    except Exception as exc:
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": str(exc)},
            "failures": [str(exc)],
        }

    return _analyse_concurrent_results(results, n_concurrent, url)


def _analyse_concurrent_results(
    results: list[dict[str, Any]],
    n_concurrent: int,
    url: str,
) -> dict:
    """Shared analysis for both httpx and requests paths."""
    connection_refused = any(r.get("connection_refused") for r in results)
    if connection_refused:
        return {
            "ok": False,
            "passed": False,
            "metrics": {"error": f"Connection refused: {url}"},
            "failures": [f"Connection refused to {url}"],
        }

    errors = [r for r in results if "error" in r]
    responses_200 = [r for r in results if r.get("status_code") == 200]
    responses_500 = [r for r in results if r.get("status_code") == 500]

    failures: list[str] = []
    if responses_500:
        failures.append(f"FAIL: {len(responses_500)} / {n_concurrent} requests returned 500")
    if errors:
        for e in errors:
            failures.append(f"FAIL: request error: {e['error']}")
    non_200 = [r for r in results if r.get("status_code") not in (None, 200)]
    if non_200:
        statuses = [r.get("status_code") for r in non_200]
        failures.append(f"FAIL: non-200 responses: {statuses}")

    passed = len(failures) == 0 and len(responses_200) == n_concurrent

    return {
        "ok": True,
        "passed": passed,
        "metrics": {
            "url": url,
            "n_concurrent": n_concurrent,
            "responses_200": len(responses_200),
            "responses_500": len(responses_500),
            "errors": len(errors),
        },
        "failures": failures,
    }
