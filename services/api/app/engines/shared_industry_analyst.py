from __future__ import annotations

from typing import Any

from sqlalchemy import text

from ..core.config import settings
from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import has_table
from .research_factory_store import loads_json, normalize_region, normalize_symbol, table_has_column


def _latest_symbol_sector_industry(symbol: str, region: str, user_id: str) -> tuple[str | None, str | None]:
    if not has_table("screen_results"):
        return None, None
    has_region = table_has_column("screen_results", "region")
    has_industry = table_has_column("screen_results", "industry")
    has_user = table_has_column("screen_results", "user_id")

    sql = "SELECT sector, " + ("industry" if has_industry else "NULL AS industry") + " FROM screen_results WHERE symbol=:symbol"
    params: dict[str, Any] = {"symbol": symbol}
    if has_region:
        sql += " AND region=:region"
        params["region"] = region
    if has_user:
        sql += " AND user_id=:user_id"
        params["user_id"] = user_id
    sql += " ORDER BY run_ts DESC LIMIT 1"

    with get_engine().connect() as conn:
        row = conn.execute(text(sql), params).mappings().first()
    if not row:
        return None, None
    sector = str(row.get("sector") or "").strip() or None
    industry = str(row.get("industry") or "").strip() or None
    return sector, industry


def run_shared_industry_context(
    *,
    symbol: str,
    region: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    reg = normalize_region(region)
    uid = normalize_user_id(user_id or settings.DEFAULT_USER_ID)

    sector, industry = _latest_symbol_sector_industry(sym, reg, uid)

    if not has_table("industry_analyst_insights"):
        return {
            "symbol": sym,
            "region": reg,
            "sector": sector,
            "industry": industry,
            "stance": None,
            "summary": "No industry packet available.",
            "metrics": {},
            "evidence_refs": [],
            "claims": [],
        }

    sql = """
        SELECT run_ts, sector, industry, symbols_count, avg_score, avg_conviction,
               avg_upside_pct, positive_ratio, negative_ratio, stance, summary,
               top_symbols_json, metrics_json
        FROM industry_analyst_insights
        WHERE region=:region
    """
    params: dict[str, Any] = {"region": reg}
    if table_has_column("industry_analyst_insights", "user_id"):
        sql += " AND user_id=:user_id"
        params["user_id"] = uid
    if industry:
        sql += " AND LOWER(COALESCE(industry, '')) = :industry"
        params["industry"] = industry.lower()
    elif sector:
        sql += " AND LOWER(COALESCE(sector, '')) = :sector"
        params["sector"] = sector.lower()
    else:
        return {
            "symbol": sym,
            "region": reg,
            "sector": None,
            "industry": None,
            "stance": None,
            "summary": "No sector/industry context available for symbol.",
            "metrics": {},
            "evidence_refs": [],
            "claims": [],
        }
    sql += " ORDER BY run_ts DESC LIMIT 1"

    with get_engine().connect() as conn:
        row = conn.execute(text(sql), params).mappings().first()

    if not row:
        return {
            "symbol": sym,
            "region": reg,
            "sector": sector,
            "industry": industry,
            "stance": None,
            "summary": "No industry insight available for current sector mapping.",
            "metrics": {},
            "evidence_refs": [],
            "claims": [],
        }

    rec = dict(row)
    top_symbols = loads_json(rec.get("top_symbols_json"), default=[])
    metrics = loads_json(rec.get("metrics_json"), default={})
    stance = str(rec.get("stance") or "").strip() or None

    evidence_refs = [{"source_id": "industry_analyst_insights", "source_kind": "internal_packet"}]

    claims = [
        {
            "claim_type": "industry_regime",
            "claim_text": (
                f"{sym} sits in a {stance} industry regime ({rec.get('industry') or rec.get('sector')})."
                if stance
                else f"Industry regime for {sym} is currently not classified."
            ),
            "confidence": 0.62 if stance else 0.35,
            "evidence_refs": evidence_refs,
        }
    ]

    return {
        "symbol": sym,
        "region": reg,
        "sector": rec.get("sector") or sector,
        "industry": rec.get("industry") or industry,
        "stance": stance,
        "summary": str(rec.get("summary") or "").strip() or "Industry context available",
        "metrics": {
            "symbols_count": rec.get("symbols_count"),
            "avg_score": rec.get("avg_score"),
            "avg_conviction": rec.get("avg_conviction"),
            "avg_upside_pct": rec.get("avg_upside_pct"),
            "positive_ratio": rec.get("positive_ratio"),
            "negative_ratio": rec.get("negative_ratio"),
        },
        "top_symbols": top_symbols if isinstance(top_symbols, list) else [],
        "raw_metrics": metrics if isinstance(metrics, dict) else {},
        "asof_ts": rec.get("run_ts"),
        "evidence_refs": evidence_refs,
        "claims": claims,
    }
