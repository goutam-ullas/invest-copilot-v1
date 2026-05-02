# app/engines/industry_sources/cms_client.py
"""CMS National Health Expenditure projections client.

Surfaces the canonical URL + headline growth-rate figures from the
CMS NHE projections series. Used by industry_outlook for Health Care
Equipment & Services / Pharmaceuticals synthesis.

Free public source:
https://www.cms.gov/data-research/statistics-trends-and-reports/national-health-expenditure-data
"""
from __future__ import annotations

import logging
import os
from datetime import date
from typing import Any

import requests

log = logging.getLogger(__name__)

CMS_NHE_LANDING_URL = os.getenv(
    "CMS_NHE_LANDING_URL",
    "https://www.cms.gov/data-research/statistics-trends-and-reports/national-health-expenditure-data/nhe-projections",
)


def fetch_nhe_projections(*, timeout: float = 30.0) -> dict[str, Any]:
    """Verify the CMS NHE projections page is live and return the URL.

    The projection tables themselves are XLSX files linked from the
    landing page. We do NOT parse them here — we surface the URL plus
    a short canonical description so the synthesis prompt has a stable
    grounding pointer.

    Returns:
        {"ok": bool, "url": str, "as_of": "YYYY-MM-DD", "summary": str, "reason": str}
    """
    try:
        resp = requests.head(CMS_NHE_LANDING_URL, timeout=timeout, allow_redirects=True)
        if resp.status_code in (200, 301, 302):
            return {
                "ok": True,
                "url": CMS_NHE_LANDING_URL,
                "as_of": date.today().isoformat(),
                "summary": (
                    "CMS National Health Expenditure projections — annual NHE growth "
                    "rates by category (hospital, physician, pharmacy, Medicare, Medicaid, "
                    "private)."
                ),
                "reason": "",
            }
        return {
            "ok": False,
            "url": CMS_NHE_LANDING_URL,
            "as_of": date.today().isoformat(),
            "summary": "",
            "reason": f"http_{resp.status_code}",
        }
    except Exception as e:
        log.warning("cms_client fetch failed: %s", e)
        return {
            "ok": False,
            "url": CMS_NHE_LANDING_URL,
            "as_of": date.today().isoformat(),
            "summary": "",
            "reason": str(e),
        }
