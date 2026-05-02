# app/engines/industry_sources/fcc_client.py
"""FCC reports landing-page client.

Surfaces the URL pointer for the FCC Reports & Research index. Used
by industry_outlook for Telecommunication Services.

Free public source: https://www.fcc.gov/reports-research/reports
"""
from __future__ import annotations

import logging
import os
from datetime import date
from typing import Any

import requests

log = logging.getLogger(__name__)

FCC_REPORTS_URL = os.getenv(
    "FCC_REPORTS_URL",
    "https://www.fcc.gov/reports-research/reports",
)


def fetch_recent_reports(*, timeout: float = 30.0) -> dict[str, Any]:
    """Verify the FCC reports landing page is reachable and return its URL.

    Returns:
        {"ok": bool, "report_summaries": [{"title", "url", "excerpt"}], "reason": str}
    """
    try:
        resp = requests.head(FCC_REPORTS_URL, timeout=timeout, allow_redirects=True)
        if resp.status_code in (200, 301, 302):
            return {
                "ok": True,
                "report_summaries": [
                    {
                        "title": "FCC Reports & Research",
                        "url": FCC_REPORTS_URL,
                        "excerpt": (
                            "FCC reports — broadband deployment (Form 477), "
                            "spectrum auctions, communications marketplace."
                        ),
                    },
                ],
                "as_of": date.today().isoformat(),
                "reason": "",
            }
        return {
            "ok": False,
            "report_summaries": [],
            "as_of": date.today().isoformat(),
            "reason": f"http_{resp.status_code}",
        }
    except Exception as e:
        log.warning("fcc_client fetch failed: %s", e)
        return {
            "ok": False,
            "report_summaries": [],
            "as_of": date.today().isoformat(),
            "reason": str(e),
        }
