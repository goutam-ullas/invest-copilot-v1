"""Phase 7.26/F1 — Citation URL health check.

Nightly eval that samples `source_url` entries from
`checklist_json.bull_champion.items[]` + `adversarial_challenge.items[]`
and HEAD-checks each one. If too many return 4xx/5xx the EDGAR URL
format has shifted (or our accession-to-URL builder is wrong) and ops
needs to regenerate. Fails silently without blocking — the Research
card still renders citations even if their external links break, but
the credibility claim behind them goes with them.

Runs via the scheduler at Sun 04:10 UTC (right after the weekly
risk_factors / opportunities refreshes so we're validating the
freshest URLs).

Alert threshold: >5% failure rate in a 50-URL sample. The eval stores
the raw result set in `citation_health_runs` (a new table; auto-created
if absent) so ops can diff between runs.
"""
from __future__ import annotations

import logging
import os
import random
import time
from datetime import datetime, timezone
from typing import Any

import requests
from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

CITATION_HEALTH_ENABLED = os.getenv("CITATION_HEALTH_ENABLED", "1").lower() in ("1", "true", "yes")

# Tunables.
_SAMPLE_SIZE = int(os.getenv("CITATION_HEALTH_SAMPLE", "50"))
_REQUEST_TIMEOUT = float(os.getenv("CITATION_HEALTH_TIMEOUT_S", "5"))
_FAILURE_THRESHOLD = float(os.getenv("CITATION_HEALTH_THRESHOLD", "0.05"))  # 5%
_MIN_RUN_TS = os.getenv("CITATION_HEALTH_MIN_RUN_TS", "2026-04-19")


def _collect_candidate_urls(limit: int) -> list[dict[str, Any]]:
    """Gather (symbol, url, source_line, kind) tuples from recent rows.
    Reaches into bull_champion + adversarial_challenge items where
    source_url is populated. Returns at most `limit` URLs sampled
    uniformly across the recent cohort."""
    eng = get_engine()
    rows: list[dict[str, Any]] = []
    try:
        with eng.connect() as conn:
            result = conn.execute(
                text(
                    """
                    SELECT symbol,
                           checklist_json->'bull_champion'->'items' AS bull,
                           checklist_json->'adversarial_challenge'->'items' AS bear
                    FROM analyst_research
                    WHERE model_version = 'lead_analyst:v1'
                      AND run_ts >= :min_ts
                      AND checklist_json IS NOT NULL
                    ORDER BY run_ts DESC
                    LIMIT 200
                    """
                ),
                {"min_ts": _MIN_RUN_TS},
            ).mappings().all()
    except Exception as e:
        log.warning("citation_health: candidate query failed: %s", e)
        return []

    candidates: list[dict[str, Any]] = []
    for r in result:
        for side, items in (("bull", r.get("bull")), ("bear", r.get("bear"))):
            if not isinstance(items, list):
                continue
            for it in items:
                if not isinstance(it, dict):
                    continue
                url = it.get("source_url")
                if not isinstance(url, str) or not url.startswith("http"):
                    continue
                candidates.append({
                    "symbol": r.get("symbol"),
                    "url": url,
                    "source_line": it.get("source_line"),
                    "kind": f"filing_{side}",
                })

    if not candidates:
        return []

    # Sample rather than HEAD-checking everything — 200 rows × 8 items
    # can be 1600 URLs, way too many.
    sample_size = min(limit, len(candidates))
    return random.sample(candidates, sample_size)


def _check_url(url: str) -> tuple[bool, int | None]:
    """HEAD-check a URL. Returns (ok, status_code). SEC EDGAR sometimes
    returns 403 to HEAD but 200 to GET; fall back to a lightweight GET
    on 403/405."""
    try:
        resp = requests.head(
            url,
            timeout=_REQUEST_TIMEOUT,
            allow_redirects=True,
            headers={"User-Agent": "dawo-citation-health/1.0"},
        )
        if resp.status_code in (403, 405):
            resp = requests.get(
                url,
                timeout=_REQUEST_TIMEOUT,
                allow_redirects=True,
                stream=True,
                headers={"User-Agent": "dawo-citation-health/1.0"},
            )
            # Don't read the body — we just want the status code.
            resp.close()
        ok = 200 <= resp.status_code < 400
        return ok, resp.status_code
    except requests.RequestException as e:
        log.debug("citation_health: %s failed: %s", url, e)
        return False, None


def _ensure_history_table(conn) -> None:
    """Create the history table on first run. Simple shape; no
    migration needed since this is an ops-only artifact."""
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS citation_health_runs (
                run_ts TIMESTAMP WITH TIME ZONE PRIMARY KEY,
                sample_size INTEGER NOT NULL,
                failures INTEGER NOT NULL,
                failure_rate REAL NOT NULL,
                threshold REAL NOT NULL,
                alert BOOLEAN NOT NULL,
                failed_urls JSONB
            )
            """
        )
    )


def run_citation_health_eval() -> dict[str, Any]:
    """Main entry point. Returns a summary dict with pass/fail."""
    if not CITATION_HEALTH_ENABLED:
        return {"ok": True, "skipped": True, "reason": "flag_off"}

    t0 = time.monotonic()
    candidates = _collect_candidate_urls(_SAMPLE_SIZE)
    if not candidates:
        return {
            "ok": True,
            "skipped": True,
            "reason": "no_urls_on_file",
            "sample_size": 0,
        }

    failures: list[dict[str, Any]] = []
    passed = 0
    for c in candidates:
        ok, status = _check_url(c["url"])
        if ok:
            passed += 1
        else:
            failures.append({
                "symbol": c.get("symbol"),
                "url": c["url"],
                "source_line": c.get("source_line"),
                "status_code": status,
                "kind": c.get("kind"),
            })

    n = len(candidates)
    failure_rate = (n - passed) / n if n else 0.0
    alert = failure_rate > _FAILURE_THRESHOLD

    log.info(
        "citation_health: sample=%d passed=%d failed=%d rate=%.3f alert=%s elapsed=%.1fs",
        n, passed, len(failures), failure_rate, alert, time.monotonic() - t0,
    )

    # Persist for diff-over-time analysis.
    try:
        eng = get_engine()
        import json as _json
        with eng.begin() as conn:
            _ensure_history_table(conn)
            conn.execute(
                text(
                    """
                    INSERT INTO citation_health_runs
                        (run_ts, sample_size, failures, failure_rate, threshold, alert, failed_urls)
                    VALUES
                        (:ts, :n, :f, :r, :t, :a, CAST(:urls AS jsonb))
                    """
                ),
                {
                    "ts": datetime.now(timezone.utc),
                    "n": n,
                    "f": len(failures),
                    "r": float(failure_rate),
                    "t": float(_FAILURE_THRESHOLD),
                    "a": bool(alert),
                    "urls": _json.dumps(failures[:20]),  # cap to avoid JSONB bloat
                },
            )
    except Exception as e:
        log.warning("citation_health: persist failed: %s", e)

    return {
        "ok": True,
        "sample_size": n,
        "passed": passed,
        "failed": len(failures),
        "failure_rate": failure_rate,
        "threshold": _FAILURE_THRESHOLD,
        "alert": alert,
        "failed_urls": failures[:10],
    }
