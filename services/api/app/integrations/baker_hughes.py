from __future__ import annotations

"""Baker Hughes North America Rig Count integration (Tier B3.b).

Baker Hughes publishes a free weekly North America Rig Count every Friday
(the most-watched leading indicator for upstream activity). Their public
landing page surfaces the latest week's total + week-over-week delta in
a structured table on `https://rigcount.bakerhughes.com/na-rig-count`.

There is no documented JSON API, but the page is small and the rig-count
numbers are emitted as plain digits inside known-class HTML anchors. We
parse just the top "Count" / "Change" / "Date" row.

All functions return dict | None and never raise. Best-effort — if the page
markup shifts, the engine downgrades gracefully (rig_count_na becomes NULL,
the briefing block omits the rig row).
"""

import datetime as _dt
import logging
import os
import re
from typing import Optional

import requests

log = logging.getLogger(__name__)

_TIMEOUT = float(os.getenv("BAKER_HUGHES_TIMEOUT_SECONDS", "10"))
_UA = {"User-Agent": "dawo-research/1.0 (+https://dawo.ai)"}
_BASE = "https://rigcount.bakerhughes.com/na-rig-count"


# Match patterns like "Total U.S. Rotary Rig Count" / "U.S. Rotary Rig Count"
# followed by a digit cluster. The page uses different wrappers across builds;
# we extract by paragraph-text adjacency rather than by CSS class.
_TOTAL_LABEL_RE = re.compile(
    r"(?:Total\s+U\.?S\.?|U\.?S\.?\s+Rotary)[^0-9<]{0,200}?(\d{3,4})",
    re.IGNORECASE | re.DOTALL,
)
_DATE_RE = re.compile(
    r"\b(\d{1,2})\s+(January|February|March|April|May|June|July|"
    r"August|September|October|November|December)\s+(\d{4})\b",
    re.IGNORECASE,
)
_MONTH_MAP = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}


def _strip_html(s: str) -> str:
    s = re.sub(r"<script\b[^>]*>.*?</script>", " ", s, flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r"<style\b[^>]*>.*?</style>", " ", s, flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def fetch_latest_us_rig_count() -> Optional[dict]:
    """Fetch the most-recent weekly US rig count from the Baker Hughes
    public page. Returns dict shape:
      {"rig_count": int, "as_of": "YYYY-MM-DD" | None, "source_url": str}

    Returns None on transport failure or when no integer can be extracted —
    callers must tolerate the None path."""
    try:
        r = requests.get(_BASE, headers=_UA, timeout=_TIMEOUT)
    except Exception as e:
        log.warning("baker_hughes fetch failed: %s", e)
        return None
    if r.status_code != 200 or not r.text:
        log.warning("baker_hughes non-200: %s", r.status_code)
        return None

    text = _strip_html(r.text)
    m = _TOTAL_LABEL_RE.search(text)
    if not m:
        log.debug("baker_hughes: no Total U.S. label-digit match")
        return None
    try:
        count = int(m.group(1))
    except (TypeError, ValueError):
        return None
    # Sanity range — the US rig count has been in [200, 2200] for decades.
    if count < 100 or count > 3000:
        log.debug("baker_hughes: out-of-range count %d, dropping", count)
        return None

    as_of: Optional[str] = None
    dm = _DATE_RE.search(text)
    if dm:
        try:
            day = int(dm.group(1))
            mon = _MONTH_MAP[dm.group(2).lower()]
            yr = int(dm.group(3))
            as_of = _dt.date(yr, mon, day).isoformat()
        except (ValueError, KeyError):
            pass

    return {
        "rig_count": count,
        "as_of": as_of,
        "source_url": _BASE,
    }
