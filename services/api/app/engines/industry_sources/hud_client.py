# app/engines/industry_sources/hud_client.py
"""HUD housing market commentary client.

Surfaces the URL pointer to the most recent HUD US Housing Market
Conditions commentary. Used by industry_outlook for Real Estate and
parts of Consumer Discretionary (Homebuilders).

Free public source:
https://www.huduser.gov/portal/ushmc/quarterly_commentary.html
"""
from __future__ import annotations

import logging
import os
from datetime import date
from typing import Any

import requests

log = logging.getLogger(__name__)

HUD_USHMC_URL = os.getenv(
    "HUD_USHMC_URL",
    "https://www.huduser.gov/portal/ushmc/quarterly_commentary.html",
)


def fetch_starts_and_prices(*, timeout: float = 30.0) -> dict[str, Any]:
    """Verify the HUD USHMC page is reachable and return its URL.

    We don't try to parse the rotating commentary; the synthesis prompt
    treats this purely as a grounding pointer.

    Returns:
        {"ok": bool, "url": str, "as_of": "YYYY-MM-DD", "summary": str, "reason": str}
    """
    try:
        resp = requests.head(HUD_USHMC_URL, timeout=timeout, allow_redirects=True)
        if resp.status_code in (200, 301, 302):
            return {
                "ok": True,
                "url": HUD_USHMC_URL,
                "as_of": date.today().isoformat(),
                "summary": (
                    "HUD US Housing Market Conditions — quarterly commentary on "
                    "housing starts, completions, sales, and price indices."
                ),
                "reason": "",
            }
        return {
            "ok": False,
            "url": HUD_USHMC_URL,
            "as_of": date.today().isoformat(),
            "summary": "",
            "reason": f"http_{resp.status_code}",
        }
    except Exception as e:
        log.warning("hud_client fetch failed: %s", e)
        return {
            "ok": False,
            "url": HUD_USHMC_URL,
            "as_of": date.today().isoformat(),
            "summary": "",
            "reason": str(e),
        }
