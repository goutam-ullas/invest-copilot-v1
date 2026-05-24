from __future__ import annotations

"""
Alt-demand web-signal integrations (Phase 3).

FREE, key-light, short-timeout wrappers:
  - Wikipedia pageviews (Wikimedia REST) — brand/product attention trend
  - GitHub activity (REST API)           — dev-mindshare for software cos

Returns dict | None; never raises. Called by the weekly alt-demand refresh
job, NOT per analysis.
"""

import datetime as _dt
import logging
import os

import requests

log = logging.getLogger(__name__)

_TIMEOUT = float(os.getenv("WEB_SIGNALS_TIMEOUT_SECONDS", "8"))
_UA = {"User-Agent": "dawo-research/1.0 (+https://dawo.ai)"}


def fetch_wikipedia_pageviews(title: str) -> dict | None:
    """Daily pageviews for an article over the last ~180d; returns the latest
    90d total and the fractional trend vs the prior 90d."""
    if not title:
        return None
    article = title.strip().replace(" ", "_")
    end = _dt.date.today()
    start = end - _dt.timedelta(days=181)
    url = (
        "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
        f"en.wikipedia.org/all-access/all-agents/{article}/daily/"
        f"{start:%Y%m%d}/{end:%Y%m%d}"
    )
    try:
        r = requests.get(url, headers=_UA, timeout=_TIMEOUT)
        if r.status_code == 404:
            return None  # no such article
        r.raise_for_status()
        items = (r.json() or {}).get("items") or []
        views = [int(it.get("views") or 0) for it in items]
        if len(views) < 120:
            return None
        recent = sum(views[-90:])
        prior = sum(views[-180:-90])
        trend = round((recent - prior) / prior, 3) if prior > 0 else None
        return {"wiki_pageviews_90d": recent, "wiki_pageview_trend_90d": trend}
    except Exception as e:
        log.debug("wikipedia pageviews failed (%s): %s", title, e)
        return None


def fetch_github_activity(org: str) -> dict | None:
    """Crude dev-mindshare trend: recent push events in the org's public
    activity. Uses the unauthenticated events API (rate-limited) unless a
    GITHUB_TOKEN is set. Returns a coarse trend or None."""
    if not org:
        return None
    headers = dict(_UA)
    tok = os.getenv("GITHUB_TOKEN")
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    try:
        # Recent public events (max 90, ~last few days). We use the count of
        # push/PR events as a coarse activity proxy. A richer time-series would
        # need the GH Archive; this is a v1 nowcast.
        r = requests.get(
            f"https://api.github.com/orgs/{org}/events",
            params={"per_page": 100}, headers=headers, timeout=_TIMEOUT,
        )
        if r.status_code in (403, 404):
            return None
        r.raise_for_status()
        events = r.json() or []
        if not isinstance(events, list) or not events:
            return None
        active = sum(1 for e in events if e.get("type") in
                     ("PushEvent", "PullRequestEvent", "ReleaseEvent"))
        # Express as a fraction of sampled events (0..1); not a true 90d trend
        # but a stable activity intensity for v1.
        intensity = round(active / max(len(events), 1), 3)
        return {"github_activity_trend_90d": intensity}
    except Exception as e:
        log.debug("github activity failed (%s): %s", org, e)
        return None
