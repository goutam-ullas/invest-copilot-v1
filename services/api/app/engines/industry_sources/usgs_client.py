# app/engines/industry_sources/usgs_client.py
"""USGS Mineral Commodity Summaries client.

Loads the annual Mineral Commodity Summaries publication (PDF text)
for canonical commodities (copper, lithium, cobalt, rare earths,
nickel, aluminum). Used by industry_outlook for Materials and parts
of Industrials and Technology Hardware.

Free public source: https://www.usgs.gov/centers/national-minerals-information-center/mineral-commodity-summaries

We don't try to parse the full PDF — we just surface the URL +
descriptive label for the synthesis prompt to ground on. Callers
that want the actual text can fetch the PDF themselves; the cost of
adding tabula/pdfplumber here outweighs the benefit when the LLM
doesn't need raw numbers (the macro_outlook block carries those).
"""
from __future__ import annotations

import logging
import os
from datetime import date
from typing import Any

import requests

log = logging.getLogger(__name__)

USGS_BASE_URL = os.getenv(
    "USGS_BASE_URL",
    "https://pubs.usgs.gov/periodicals/mcs",
)


_DEFAULT_COMMODITIES = (
    "copper",
    "lithium",
    "cobalt",
    "nickel",
    "aluminum",
    "rare-earths",
)


def fetch_minerals_summary(
    commodities: list[str] | None = None,
    *,
    year: int | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Return URL pointers to USGS Mineral Commodity Summaries.

    No PDF fetch is performed — we simply confirm the year directory
    exists (HEAD request) and surface URLs. Synthesis prompts include
    the URLs + commodity names as grounding evidence.

    Returns:
        {"ok": bool, "year": int, "summaries": [{"commodity", "url"}], "reason": str}
    """
    yr = year or date.today().year
    items = list(commodities or _DEFAULT_COMMODITIES)
    summaries: list[dict[str, str]] = []
    try:
        for c in items:
            url = f"{USGS_BASE_URL}{yr}/mcs{yr}-{c}.pdf"
            try:
                resp = requests.head(url, timeout=timeout, allow_redirects=True)
                if resp.status_code in (200, 301, 302):
                    summaries.append({"commodity": c, "url": url})
            except Exception as e:
                log.debug("usgs head %s failed: %s", url, e)
                continue
        return {"ok": True, "year": yr, "summaries": summaries, "reason": ""}
    except Exception as e:
        log.warning("usgs fetch_minerals_summary failed: %s", e)
        return {"ok": False, "year": yr, "summaries": [], "reason": str(e)}
