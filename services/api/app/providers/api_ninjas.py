"""API Ninjas provider — earnings call transcripts.

Endpoint: https://api.api-ninjas.com/v1/earningstranscript

Developer tier ($39/mo) provides the full `transcript` text. Premium
fields (`transcript_split`, `participants`, `summary`, `guidance`,
`risk_factors`, `overall_sentiment`) are gated to higher tiers — this
provider module does NOT rely on them. Our own Haiku extractor
derives the structured fields we care about (forward_guidance,
qna_concerns, secular_narrative, confidence_signals, raised_topics)
from the raw transcript text, so the cheapest API Ninjas tier is
sufficient.

Auth: X-Api-Key header, value from `API_NINJAS_API_KEY` env.
Rate limit: 100k calls/mo on Developer tier; no per-minute cap.

Defensive posture: every function returns None / empty on failure.
Never raises. Transcripts don't change post-release — aggressively
cache in the DB to avoid re-paying for the same transcript.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Optional

import requests

log = logging.getLogger(__name__)

_API_NINJAS_BASE = "https://api.api-ninjas.com/v1"
_API_NINJAS_TIMEOUT_SEC = int(os.getenv("API_NINJAS_TIMEOUT_SEC", "30"))

# Circuit breaker: if we see N consecutive 4xx/5xx in a short window,
# stop calling for the rest of the session. Prevents runaway spend
# if the key is invalid or their service is down.
_consecutive_failures = 0
_MAX_CONSECUTIVE_FAILURES = 5
_last_error: dict[str, Any] | None = None


def _record_error(code: str, message: str, *, status_code: int | None = None) -> None:
    global _last_error
    _last_error = {
        "provider": "API Ninjas",
        "code": code,
        "message": message[:500],
        **({"status_code": int(status_code)} if status_code is not None else {}),
    }


def last_error() -> dict[str, Any] | None:
    return dict(_last_error) if _last_error else None


def _api_key() -> Optional[str]:
    k = os.getenv("API_NINJAS_API_KEY", "").strip()
    return k or None


def get_earnings_transcript(
    ticker: str,
    year: int | None = None,
    quarter: int | None = None,
) -> Optional[dict[str, Any]]:
    """Fetch one earnings call transcript. If year+quarter omitted,
    returns the latest available transcript for the ticker.

    Returns the raw API response dict with at minimum:
        date, timestamp, ticker, cik, year, quarter, transcript
    or None on any failure (no key, HTTP error, empty response).
    """
    global _consecutive_failures, _last_error

    key = _api_key()
    if not key:
        log.debug("api_ninjas: API_NINJAS_API_KEY not set, skipping")
        _record_error("missing_api_key", "API_NINJAS_API_KEY is not set")
        return None
    if _consecutive_failures >= _MAX_CONSECUTIVE_FAILURES:
        log.warning(
            "api_ninjas: circuit breaker open after %d failures, skipping",
            _consecutive_failures,
        )
        _record_error("circuit_breaker_open", f"API Ninjas circuit breaker open after {_consecutive_failures} failures")
        return None

    sym = ticker.strip().upper()
    if not sym:
        return None

    params: dict[str, Any] = {"ticker": sym}
    if year is not None and quarter is not None:
        params["year"] = int(year)
        params["quarter"] = int(quarter)

    try:
        resp = requests.get(
            f"{_API_NINJAS_BASE}/earningstranscript",
            headers={"X-Api-Key": key},
            params=params,
            timeout=_API_NINJAS_TIMEOUT_SEC,
        )
    except Exception as e:
        _consecutive_failures += 1
        _record_error("request_failed", str(e))
        log.warning("api_ninjas: request failed for %s: %s", sym, e)
        return None

    if resp.status_code == 429:
        _consecutive_failures += 1
        _record_error("rate_limited", "API Ninjas returned HTTP 429", status_code=429)
        log.warning("api_ninjas: 429 rate-limited on %s", sym)
        return None
    if resp.status_code == 401 or resp.status_code == 403:
        # Invalid key — open the circuit for the session to avoid
        # hammering their auth layer.
        _consecutive_failures = _MAX_CONSECUTIVE_FAILURES
        _record_error("authorization_failed", f"API Ninjas returned HTTP {resp.status_code}; check API_NINJAS_API_KEY", status_code=resp.status_code)
        log.error("api_ninjas: %d authorization failure — check API_NINJAS_API_KEY", resp.status_code)
        return None
    if resp.status_code >= 400:
        _consecutive_failures += 1
        _record_error("http_error", resp.text[:200], status_code=resp.status_code)
        log.warning(
            "api_ninjas: HTTP %d for %s — body: %s",
            resp.status_code, sym, resp.text[:200],
        )
        return None

    try:
        data = resp.json()
    except Exception as e:
        _consecutive_failures += 1
        _record_error("json_parse_failed", str(e))
        log.warning("api_ninjas: JSON parse failed for %s: %s", sym, e)
        return None

    # API returns {} when no transcript exists for the ticker/period.
    if not data or not isinstance(data, dict):
        _record_error("no_data", f"No transcript returned for {sym}")
        return None
    if not data.get("transcript"):
        # No transcript text — not a failure per se, just no data.
        _record_error("no_transcript_text", f"No transcript text returned for {sym}")
        return None

    _consecutive_failures = 0  # success resets the breaker
    _last_error = None
    return data


def get_recent_transcripts(
    ticker: str,
    n_quarters: int = 4,
) -> list[dict[str, Any]]:
    """Fetch the latest N quarterly transcripts for a symbol.

    Strategy: the API returns the latest when year+quarter omitted, so
    we first fetch the latest to learn the calendar, then iterate
    backwards by quarter, skipping quarters where no transcript is
    available.

    Returns up to N transcript dicts ordered newest-first. Empty list
    on any failure (API key missing, symbol not covered, etc.).
    """
    if n_quarters <= 0:
        return []

    out: list[dict[str, Any]] = []
    latest = get_earnings_transcript(ticker)
    if not latest:
        return out
    out.append(latest)

    year = int(latest.get("year") or 0)
    quarter = int(latest.get("quarter") or 0)
    if not year or not quarter:
        return out

    fetched = {(year, quarter)}
    for _ in range(n_quarters - 1):
        # Step back one quarter
        quarter -= 1
        if quarter < 1:
            quarter = 4
            year -= 1
        if year < 2000 or (year, quarter) in fetched:
            break
        fetched.add((year, quarter))

        t = get_earnings_transcript(ticker, year=year, quarter=quarter)
        if t:
            out.append(t)
        # Continue the walk even on miss — some quarters may be gapped
        # (company IPO, delisted periods) but earlier ones may exist.

    return out
