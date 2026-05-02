# app/engines/industry_sources/usda_client.py
"""USDA WASDE (World Agricultural Supply & Demand Estimates) fetcher.

Surfaces the URL pointer to the latest WASDE PDF. Used by
industry_outlook for Food, Beverage & Tobacco / Household Products
synthesis grounding.

Free public source: https://www.usda.gov/oce/commodity/wasde
The PDF URL pattern:
    https://www.usda.gov/sites/default/files/documents/wasde<MMYY>.pdf
"""
from __future__ import annotations

import logging
import os
from datetime import date
from typing import Any

import requests

log = logging.getLogger(__name__)

USDA_WASDE_BASE = os.getenv(
    "USDA_WASDE_BASE",
    "https://www.usda.gov/sites/default/files/documents",
)


def fetch_wasde(
    *,
    year: int | None = None,
    month: int | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Probe up to 6 recent monthly WASDE PDFs and return any found.

    Returns:
        {"ok": bool, "wasde_url": str | None, "as_of": "YYYY-MM-DD", "reason": str}
    """
    today = date.today()
    yr = year or today.year
    mo = month or today.month

    # Walk back up to 6 months looking for a reachable WASDE PDF.
    for offset in range(0, 6):
        m = mo - offset
        y = yr
        while m <= 0:
            m += 12
            y -= 1
        mmyy = f"{m:02d}{y % 100:02d}"
        url = f"{USDA_WASDE_BASE}/wasde{mmyy}.pdf"
        try:
            resp = requests.head(url, timeout=timeout, allow_redirects=True)
            if resp.status_code in (200, 301, 302):
                return {
                    "ok": True,
                    "wasde_url": url,
                    "as_of": f"{y:04d}-{m:02d}-15",
                    "reason": "",
                }
        except Exception as e:
            log.debug("usda head %s failed: %s", url, e)
            continue

    return {"ok": False, "wasde_url": None, "as_of": today.isoformat(), "reason": "no_pdf_found"}
