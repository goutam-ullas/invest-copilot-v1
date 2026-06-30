"""IPO Prospectus Extraction Engine — parse S-1 filings via Haiku.

Fetches S-1 registration statements from SEC EDGAR, then uses Haiku
to extract structured sections: business description, risk factors,
use of proceeds, management team, financials, cap table, competitive
landscape, and key metrics.

Writes to `ipo_prospectus` table.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.config import settings
from ..db import get_engine

log = logging.getLogger(__name__)

IPO_ENGINE_ENABLED = settings.IPO_ENGINE_ENABLED
S1_EXTRACTION_MODEL = settings.IPO_S1_EXTRACTION_MODEL
# 200K chars (~50K tokens) so the Capitalization / "shares outstanding after
# this offering" section is in-window — it sits well past the old 80K cutoff in
# a full S-1 (e.g. SpaceX's was at offset ~106K+). Safe within Sonnet's 200K
# context; the per-call cost is bounded by the small number of real S-1s.
S1_MAX_INPUT_CHARS = int(os.getenv("IPO_S1_MAX_INPUT_CHARS", "200000"))


_SYSTEM_PROMPT = """You extract structured information from SEC S-1 registration
statements (IPO prospectuses). Your output feeds an IPO research pipeline that
evaluates upcoming offerings for retail investors.

Return a JSON object with these keys:

{
  "business_description": "2-3 paragraph summary of what the company does, its
    business model, revenue drivers, and competitive moat",
  "risk_factors": [
    {
      "title": "short risk title",
      "body": "1-2 sentence description",
      "severity": "HIGH | MEDIUM | LOW",
      "category": "execution | competition | regulatory | financial | market | key_person"
    }
  ],
  "use_of_proceeds": "How the company plans to use IPO proceeds — be specific
    about allocations (debt payoff %, R&D %, working capital %, etc.)",
  "management_team": [
    {
      "name": "Full Name",
      "title": "CEO / CFO / etc.",
      "background": "1 sentence — prior experience, notable achievements"
    }
  ],
  "financials_summary": {
    "revenue_latest_fy": null,
    "revenue_prior_fy": null,
    "revenue_growth_pct": null,
    "gross_margin_pct": null,
    "operating_margin_pct": null,
    "net_income_latest_fy": null,
    "cash_and_equivalents": null,
    "total_debt": null,
    "free_cash_flow": null,
    "arr_or_recurring_revenue": null,
    "fiscal_year_end": "YYYY-MM-DD or month name",
    "currency": "USD"
  },
  "cap_table_summary": {
    "offer_price": null,
    "shares_outstanding_pre_ipo": null,
    "shares_offered": null,
    "shares_outstanding_post_ipo": null,
    "public_float_pct": null,
    "founder_ownership_pct": null,
    "vc_ownership_pct": null,
    "employee_pool_pct": null,
    "lockup_period_days": 180,
    "lockup_expiry_date": null
  },
  "competitive_landscape": "2-3 sentence summary of key competitors, market
    position, and differentiation",
  "key_metrics": {
    "description of metric 1": "value",
    "description of metric 2": "value"
  }
}

Guidelines:
- Extract the TOP 10 most material risk factors, not all of them
- For financials, use the most recent reported period. Use null for unavailable data.
- Key metrics should capture company-specific KPIs (ARR, NRR, DAU, GMV, etc.)
- For lockup, note whether it's a standard 180-day or has staged expirations
- Extract `offer_price` from the cover page / pricing summary (price per share to the public, or the midpoint of the price range if not yet priced)
- Extract `shares_outstanding_post_ipo` from the capitalization table — the TOTAL shares outstanding AFTER the offering (labels: "shares outstanding after this offering", "pro forma as adjusted", "as adjusted for this offering"). This is the share count used to compute market cap, NOT the shares offered.
- Be factual — extract what's in the filing, don't editorialize
"""


# Schema hint for the structured extraction. Without this, _call_claude builds
# a forced json_result tool with an EMPTY input_schema, and the model returns
# {} — every cap-table and financial field came back null (the model only
# sometimes filled early prose fields). Mirrors the keys in _SYSTEM_PROMPT; all
# keys are marked required by _schema_hint_to_tool, so the model cannot silently
# drop the late nested objects (financials_summary, cap_table_summary) under
# token pressure.
_SCHEMA_HINT: dict[str, Any] = {
    "business_description": "2-3 paragraph summary of the business, model, revenue drivers, and competitive moat",
    "risk_factors": "list of {title, body, severity (HIGH|MEDIUM|LOW), category (execution|competition|regulatory|financial|market|key_person)} — the TOP 10 most material risks",
    "use_of_proceeds": "string — how the company plans to use IPO proceeds, with allocation percentages where stated",
    "management_team": "list of {name, title, background}",
    "financials_summary": "object with revenue_latest_fy (number), revenue_prior_fy (number), revenue_growth_pct (number), gross_margin_pct (number), operating_margin_pct (number), net_income_latest_fy (number), cash_and_equivalents (number), total_debt (number), free_cash_flow (number), arr_or_recurring_revenue (number), fiscal_year_end (string), currency (string); use null for unavailable",
    "cap_table_summary": "object with offer_price (number, the IPO price per share to the public, or the midpoint of the price range if not yet priced), shares_outstanding_pre_ipo (integer), shares_offered (integer, shares sold in this offering), shares_outstanding_post_ipo (integer, the TOTAL shares outstanding immediately AFTER the offering across ALL share classes), public_float_pct (number), founder_ownership_pct (number), vc_ownership_pct (number), employee_pool_pct (number), lockup_period_days (integer), lockup_expiry_date (string); use null for unavailable",
    "competitive_landscape": "2-3 sentence summary of competitors, market position, and differentiation",
    "key_metrics": "object mapping company-specific KPI names (ARR, NRR, DAU, GMV, etc.) to their values",
}


def extract_s1_prospectus(symbol: str, region: str = "us") -> dict[str, Any]:
    """Extract structured data from a symbol's S-1 filing.

    Returns {"ok": bool, "symbol": str, ...}.
    """
    sym = symbol.strip().upper()

    if not IPO_ENGINE_ENABLED:
        return {"ok": False, "symbol": sym, "reason": "ipo_engine_disabled"}

    # 1. Fetch S-1 from SEC EDGAR
    try:
        from ..integrations.sec_gov import fetch_recent_filings_us, download_filing_html
    except ImportError:
        return {"ok": False, "symbol": sym, "reason": "sec_gov_import_failed"}

    filings = fetch_recent_filings_us(sym, form_types=["S-1", "S-1/A"], max_n=1)
    if not filings:
        return {"ok": False, "symbol": sym, "reason": "no_s1_filing"}

    filing = filings[0]
    filing_url = filing.get("linkToHtml", "")
    filing_date = filing.get("filedAt")

    if not filing_url:
        return {"ok": False, "symbol": sym, "reason": "no_filing_url"}

    try:
        html = download_filing_html(filing_url)
    except Exception as e:
        log.warning("ipo_prospectus(%s): download failed: %s", sym, e)
        return {"ok": False, "symbol": sym, "reason": f"download_failed:{e}"}

    # 2. Clean HTML → text, truncate
    text_content = _html_to_text(html)
    if len(text_content) < 500:
        return {"ok": False, "symbol": sym, "reason": "filing_too_short"}

    input_text = text_content[:S1_MAX_INPUT_CHARS]

    # 3. Call Haiku for structured extraction
    prompt = (
        f"Extract structured information from this S-1 registration statement for {sym}.\n"
        f"Filing date: {filing_date or 'unknown'}\n\n"
        "BEGIN S-1 TEXT:\n"
        f"{input_text}\n"
        "END S-1 TEXT."
    )

    try:
        from ..integrations.openai_llm import complete_json
        raw = complete_json(
            "ipo_s1_extraction",
            system=_SYSTEM_PROMPT,
            user=prompt,
            schema_hint=_SCHEMA_HINT,
            model=S1_EXTRACTION_MODEL,
        )
    except Exception as e:
        log.warning("ipo_prospectus(%s): LLM extraction failed: %s", sym, e)
        return {"ok": False, "symbol": sym, "reason": f"llm_error:{e}"}

    if not isinstance(raw, dict):
        return {"ok": False, "symbol": sym, "reason": "llm_returned_non_dict"}

    # 4. Persist
    try:
        eng = get_engine()
        with eng.begin() as conn:
            _write_prospectus_row(conn, sym, region, filing_date, filing_url, raw)
        persisted = True
    except Exception as e:
        log.warning("ipo_prospectus(%s): persist failed: %s", sym, e)
        persisted = False

    return {
        "ok": True,
        "symbol": sym,
        "persisted": persisted,
        "filing_date": filing_date,
        "filing_url": filing_url,
        "sections_extracted": list(raw.keys()),
    }


def get_latest_prospectus(symbol: str, region: str = "us") -> dict[str, Any] | None:
    """Read the most recent extracted prospectus for a symbol."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT * FROM ipo_prospectus
                WHERE symbol = :sym AND region = :region
                ORDER BY extracted_at DESC
                LIMIT 1
            """), {"sym": symbol.upper(), "region": region}).fetchone()
        if not row:
            return None
        d = dict(row._mapping)
        for key in ("risk_factors", "management_team", "financials_summary",
                     "cap_table_summary", "key_metrics"):
            if isinstance(d.get(key), str):
                try:
                    d[key] = json.loads(d[key])
                except Exception:
                    pass
        return d
    except Exception as e:
        log.warning("get_latest_prospectus(%s) failed: %s", symbol, e)
        return None


def get_unextracted_ipo_symbols(region: str = "us") -> list[str]:
    """Return IPO symbols that have calendar entries but no prospectus extraction."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT ic.symbol
                FROM ipo_calendar ic
                LEFT JOIN ipo_prospectus ip
                    ON ic.symbol = ip.symbol AND ic.region = ip.region
                WHERE ic.region = :region
                  AND ic.status != 'withdrawn'
                  AND ip.id IS NULL
            """), {"region": region}).fetchall()
        return [r[0] for r in rows]
    except Exception as e:
        log.warning("get_unextracted_ipo_symbols failed: %s", e)
        return []


def run_s1_extraction_batch(region: str = "us") -> dict[str, Any]:
    """Extract S-1 data for all IPO symbols missing prospectus data."""
    if not IPO_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "ipo_engine_disabled"}

    symbols = get_unextracted_ipo_symbols(region)
    if not symbols:
        return {"ok": True, "count": 0, "reason": "none_pending"}

    results = []
    for sym in symbols:
        r = extract_s1_prospectus(sym, region)
        results.append({"symbol": sym, "ok": r.get("ok", False)})
        log.info("s1_extraction(%s): %s", sym, "ok" if r.get("ok") else r.get("reason"))

    succeeded = sum(1 for r in results if r["ok"])
    return {"ok": True, "count": len(symbols), "succeeded": succeeded, "results": results}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _html_to_text(html: str) -> str:
    """Strip HTML tags and normalize whitespace."""
    text_content = re.sub(r"<style[^>]*>.*?</style>", "", html, flags=re.DOTALL | re.IGNORECASE)
    text_content = re.sub(r"<script[^>]*>.*?</script>", "", text_content, flags=re.DOTALL | re.IGNORECASE)
    text_content = re.sub(r"<[^>]+>", " ", text_content)
    text_content = re.sub(r"&nbsp;", " ", text_content)
    text_content = re.sub(r"&amp;", "&", text_content)
    text_content = re.sub(r"&lt;", "<", text_content)
    text_content = re.sub(r"&gt;", ">", text_content)
    text_content = re.sub(r"&#?\w+;", " ", text_content)
    text_content = re.sub(r"\s+", " ", text_content).strip()
    return text_content


def _json_safe(val: Any) -> str | None:
    """Serialize to JSON string for DB storage, or None."""
    if val is None:
        return None
    if isinstance(val, str):
        return val
    try:
        return json.dumps(val, default=str)
    except Exception:
        return None


def _write_prospectus_row(
    conn,
    symbol: str,
    region: str,
    filing_date: str | None,
    filing_url: str | None,
    data: dict[str, Any],
) -> None:
    """Insert or update prospectus row."""
    now = datetime.now(timezone.utc).isoformat()

    conn.execute(text("""
        INSERT INTO ipo_prospectus (
            symbol, region, filing_date, filing_url,
            business_description, risk_factors, use_of_proceeds,
            management_team, financials_summary, cap_table_summary,
            competitive_landscape, key_metrics, extracted_at
        ) VALUES (
            :sym, :region, :filing_date, :filing_url,
            :biz, :risks, :proceeds,
            :mgmt, :financials, :cap_table,
            :competition, :metrics, :now
        )
    """), {
        "sym": symbol,
        "region": region,
        "filing_date": filing_date,
        "filing_url": filing_url,
        "biz": (data.get("business_description") or "")[:5000],
        "risks": _json_safe(data.get("risk_factors")),
        "proceeds": (data.get("use_of_proceeds") or "")[:3000],
        "mgmt": _json_safe(data.get("management_team")),
        "financials": _json_safe(data.get("financials_summary")),
        "cap_table": _json_safe(data.get("cap_table_summary")),
        "competition": (data.get("competitive_landscape") or "")[:3000],
        "metrics": _json_safe(data.get("key_metrics")),
        "now": now,
    })
