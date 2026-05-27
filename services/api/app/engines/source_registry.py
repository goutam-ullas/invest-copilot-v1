from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..data import market_data
from ..db import get_engine
from ..migrations import has_table
from .research_factory_store import dumps_json, json_bind, loads_json, normalize_region, ts_bind


PRIMARY_PUBLIC = "primary_public"
THIN_PAID = "thin_paid"
FALLBACK_PUBLIC = "fallback_public"
INTERNAL_CACHE = "internal_cache"

MUST_HAVE_NOW = "must_have_now"
PHASE_2 = "phase_2"
NICE_TO_HAVE = "nice_to_have"

_PHASE_ORDER = {
    MUST_HAVE_NOW: 1,
    PHASE_2: 2,
    NICE_TO_HAVE: 3,
}


SOURCE_CATALOG: list[dict[str, Any]] = [
    {
        "source_id": "sec_edgar_submissions",
        "source_name": "SEC EDGAR Submissions API",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "filings",
        "regions": ["us"],
        "domains": ["filings", "management", "governance"],
        "primary_for": ["filings_discovery"],
        "requires_env": [],
        "modules": ["app.engines.docloader", "app.engines.screener"],
        "trust_score_default": 0.98,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "near_realtime_filing_feed",
        "coverage_scope": "US public company submissions",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "sec_edgar_archives",
        "source_name": "SEC EDGAR Archives",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "filings",
        "regions": ["us"],
        "domains": ["filings", "management", "news_events"],
        "primary_for": ["filing_text"],
        "requires_env": [],
        "modules": ["app.engines.docloader", "app.engines.analyst_deep_dive"],
        "trust_score_default": 0.97,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "near_realtime_on_filing_publish",
        "coverage_scope": "US filing narratives",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "sec_xbrl_companyfacts_api",
        "source_name": "SEC XBRL Company Facts API",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "fundamentals",
        "regions": ["us"],
        "domains": ["fundamentals", "valuation", "risk"],
        "primary_for": ["structured_facts"],
        "requires_env": [],
        "modules": ["app.engines.docloader", "app.engines.screener"],
        "trust_score_default": 0.98,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "minutes_to_hours_after_filing",
        "coverage_scope": "US XBRL fundamentals",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "sec_xbrl_companyfacts_bulk",
        "source_name": "SEC XBRL Company Facts Bulk ZIP",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "fundamentals",
        "regions": ["us"],
        "domains": ["fundamentals", "valuation"],
        "primary_for": ["baseline_backfill"],
        "requires_env": [],
        "modules": ["app.engines.docloader"],
        "trust_score_default": 0.97,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "periodic_bulk_release",
        "coverage_scope": "US historical XBRL baseline",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "nse_financial_results_api",
        "source_name": "NSE Financial Results APIs",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "filings",
        "regions": ["india"],
        "domains": ["filings", "news_events"],
        "primary_for": ["filings_discovery"],
        "requires_env": [],
        "modules": ["app.engines.docloader"],
        "trust_score_default": 0.95,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "near_realtime_exchange_posting",
        "coverage_scope": "India listed issuers filings",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "nse_xbrl_archives",
        "source_name": "NSE XBRL Archives",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "fundamentals",
        "regions": ["india"],
        "domains": ["fundamentals", "valuation"],
        "primary_for": ["structured_facts"],
        "requires_env": [],
        "modules": ["app.engines.docloader"],
        "trust_score_default": 0.94,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "same_day_to_next_day_posting",
        "coverage_scope": "India XBRL fundamentals",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "finnhub",
        "source_name": "Finnhub",
        "source_tier": THIN_PAID,
        "source_type": "market_data",
        "regions": ["us"],
        "domains": ["market_price", "consensus", "news_events"],
        "primary_for": ["thin_realtime_quotes", "sell_side_consensus"],
        "requires_env": ["FINNHUB_API_KEY"],
        "modules": ["app.data.market_data", "app.integrations.finnhub"],
        "trust_score_default": 0.82,
        "procurement_bucket": PHASE_2,
        "expected_latency": "subsecond_to_seconds",
        "coverage_scope": "US quotes + consensus overlay",
        "monthly_cost_band_usd": "~$50-$2,000",
        "implementation_status": "implemented",
    },
    {
        "source_id": "polygon",
        "source_name": "Polygon (Massive)",
        "source_tier": THIN_PAID,
        "source_type": "market_data",
        "regions": ["us"],
        "domains": ["market_price"],
        "primary_for": ["thin_realtime_quotes", "daily_aggregates"],
        "requires_env": ["POLYGON_API_KEY"],
        "modules": ["app.data.market_data", "app.integrations.polygon"],
        "trust_score_default": 0.86,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "subsecond_to_seconds",
        "coverage_scope": "US equities real-time + historical aggregates",
        "monthly_cost_band_usd": "~$29-$1,999",
        "implementation_status": "implemented",
    },
    {
        "source_id": "alphavantage",
        "source_name": "Alpha Vantage",
        "source_tier": THIN_PAID,
        "source_type": "market_data",
        "regions": ["us"],
        "domains": ["market_price"],
        "primary_for": ["quote_backup"],
        "requires_env": ["ALPHAVANTAGE_API_KEY"],
        "modules": ["app.data.market_data", "app.integrations.alphavantage"],
        "trust_score_default": 0.78,
        "procurement_bucket": PHASE_2,
        "expected_latency": "seconds_to_minutes",
        "coverage_scope": "US/global quote backup",
        "monthly_cost_band_usd": "~$0-$249",
        "implementation_status": "implemented",
    },
    {
        "source_id": "stooq",
        "source_name": "Stooq Delayed Quotes",
        "source_tier": FALLBACK_PUBLIC,
        "source_type": "market_data",
        "regions": ["us"],
        "domains": ["market_price"],
        "primary_for": ["public_delayed_fallback"],
        "requires_env": [],
        "modules": ["app.data.market_data", "app.integrations.stooq"],
        "trust_score_default": 0.64,
        "procurement_bucket": PHASE_2,
        "expected_latency": "delayed_end_of_day_or_delayed_intraday",
        "coverage_scope": "US delayed public fallback",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "marketaux",
        "source_name": "Marketaux News API",
        "source_tier": THIN_PAID,
        "source_type": "news",
        "regions": ["us", "india"],
        "domains": ["news_events", "industry"],
        "primary_for": ["news_cluster_feed"],
        "requires_env": ["MARKETAUX_API_TOKEN"],
        "modules": ["app.integrations.marketaux"],
        "trust_score_default": 0.74,
        "procurement_bucket": PHASE_2,
        "expected_latency": "minutes",
        "coverage_scope": "US/India normalized news feed",
        "monthly_cost_band_usd": "~$0-$500+",
        "implementation_status": "implemented",
    },
    {
        "source_id": "docloader_object_store",
        "source_name": "Docloader Object Store (S3/FS)",
        "source_tier": INTERNAL_CACHE,
        "source_type": "artifact_cache",
        "regions": ["us", "india"],
        "domains": ["filings", "evidence_cache"],
        "primary_for": ["artifact_reuse"],
        "requires_env": [],
        "modules": ["app.integrations.object_store", "app.engines.docloader"],
        "trust_score_default": 0.9,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "internal_low_latency_cache",
        "coverage_scope": "reused filing html/text artifacts",
        "monthly_cost_band_usd": "~$10-$500 (infra dependent)",
        "implementation_status": "implemented",
    },
]

PHASE1_EXTERNAL_CATALOG: list[dict[str, Any]] = [
    {
        "source_id": "sec_ticker_map",
        "source_name": "SEC Company Tickers",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "security_master",
        "regions": ["us"],
        "domains": ["security_master"],
        "primary_for": ["ticker_to_cik_mapping"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.96,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "daily_file_updates",
        "coverage_scope": "US ticker/CIK mapping",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "nasdaq_symbol_directory",
        "source_name": "Nasdaq Symbol Directory",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "security_master",
        "regions": ["us"],
        "domains": ["security_master"],
        "primary_for": ["symbol_reference_and_validation"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.93,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "daily_files",
        "coverage_scope": "US listing symbol metadata",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "finra_short_interest",
        "source_name": "FINRA Short Interest",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "market_structure",
        "regions": ["us"],
        "domains": ["risk", "market_structure"],
        "primary_for": ["short_interest_factor"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.92,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "bi_monthly_publication",
        "coverage_scope": "US short interest snapshots",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "finra_daily_short_volume",
        "source_name": "FINRA Daily Short Volume",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "market_structure",
        "regions": ["us"],
        "domains": ["risk", "market_structure"],
        "primary_for": ["daily_short_flow_signal"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.9,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "daily_end_of_day",
        "coverage_scope": "US reported short-sale volume",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "finra_ats_transparency",
        "source_name": "FINRA ATS / OTC Transparency",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "market_structure",
        "regions": ["us"],
        "domains": ["risk", "market_structure"],
        "primary_for": ["off_exchange_liquidity_signal"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.88,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "daily_to_weekly",
        "coverage_scope": "US ATS/OTC transparency data",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "sec_fails_to_deliver",
        "source_name": "SEC Fails-To-Deliver",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "market_structure",
        "regions": ["us"],
        "domains": ["risk", "market_structure"],
        "primary_for": ["settlement_stress_signal"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.89,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "semi_monthly_release",
        "coverage_scope": "US CNS fail positions",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "fred_api",
        "source_name": "FRED API",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "macro",
        "regions": ["us"],
        "domains": ["macro", "risk"],
        "primary_for": ["rates_growth_inflation_regime"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.94,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "daily_to_monthly_series_dependent",
        "coverage_scope": "US macro time series",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "bls_api",
        "source_name": "BLS Public Data API",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "macro",
        "regions": ["us"],
        "domains": ["macro", "risk"],
        "primary_for": ["labor_inflation_signals"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.93,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "monthly_and_high_frequency_releases",
        "coverage_scope": "US labor and CPI/PPI data",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "bea_api",
        "source_name": "BEA API",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "macro",
        "regions": ["us"],
        "domains": ["macro", "risk"],
        "primary_for": ["GDP_income_productivity_regime"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.92,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "monthly_to_quarterly",
        "coverage_scope": "US national accounts and GDP",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "treasury_fiscaldata_api",
        "source_name": "US Treasury FiscalData API",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "macro",
        "regions": ["us"],
        "domains": ["macro", "risk"],
        "primary_for": ["funding_liquidity_fiscal_context"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.9,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "daily_to_monthly",
        "coverage_scope": "US fiscal and debt series",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "cftc_cot",
        "source_name": "CFTC Commitments of Traders",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "macro",
        "regions": ["us"],
        "domains": ["macro", "risk"],
        "primary_for": ["positioning_regime"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.87,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "weekly",
        "coverage_scope": "futures positioning data",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
    {
        "source_id": "fed_h15",
        "source_name": "Federal Reserve H.15",
        "source_tier": PRIMARY_PUBLIC,
        "source_type": "macro",
        "regions": ["us"],
        "domains": ["macro", "risk"],
        "primary_for": ["benchmark_rate_curve"],
        "requires_env": [],
        "modules": [],
        "trust_score_default": 0.93,
        "procurement_bucket": MUST_HAVE_NOW,
        "expected_latency": "business_daily",
        "coverage_scope": "US treasury and benchmark rates",
        "monthly_cost_band_usd": "$0",
        "implementation_status": "implemented",
    },
]
_PHASE1_SOURCE_IDS = {str(s.get("source_id") or "").strip() for s in PHASE1_EXTERNAL_CATALOG}


# ── Lightweight by-id lookup for evidence vetting (Phase 1 evidence ledger) ──
# The evidence ledger tags each source with its credibility tier + trust score
# so the UI can show users WHICH sources are primary/independent vs thin. Built
# once from the static catalog; never raises.
_SOURCE_META_BY_ID: dict[str, dict[str, Any]] | None = None


# Public landing page per source — the honest "where this came from" link
# when no item-level URL exists (e.g. sell-side / consensus have no per-analyst
# URL). Surfaced as a last-resort provenance link on evidence pills.
_SOURCE_HOMEPAGE: dict[str, str] = {
    "sec_edgar_submissions": "https://www.sec.gov/cgi-bin/browse-edgar",
    "sec_edgar_archives": "https://www.sec.gov/edgar/searchedgar/companysearch",
    "sec_xbrl_companyfacts_api": "https://www.sec.gov/edgar/sec-api-documentation",
    "finnhub": "https://finnhub.io",
    "polygon": "https://polygon.io",
    "alphavantage": "https://www.alphavantage.co",
    "stooq": "https://stooq.com",
    "marketaux": "https://www.marketaux.com",
    "finra_short_interest": "https://www.finra.org/finra-data/browse-catalog/short-interest",
    "fred_api": "https://fred.stlouisfed.org",
}


def get_source_meta(source_id: str | None) -> dict[str, Any] | None:
    """Return {source_id, source_name, source_tier, source_type, trust_score,
    homepage_url} for a catalog source_id, or None when unknown. Cached."""
    global _SOURCE_META_BY_ID
    if _SOURCE_META_BY_ID is None:
        m: dict[str, dict[str, Any]] = {}
        for s in (SOURCE_CATALOG + PHASE1_EXTERNAL_CATALOG):
            sid = str(s.get("source_id") or "").strip()
            if sid:
                m[sid] = {
                    "source_id": sid,
                    "source_name": s.get("source_name"),
                    "source_tier": s.get("source_tier"),
                    "source_type": s.get("source_type"),
                    "trust_score": s.get("trust_score_default"),
                    "homepage_url": _SOURCE_HOMEPAGE.get(sid),
                }
        _SOURCE_META_BY_ID = m
    if not source_id:
        return None
    return _SOURCE_META_BY_ID.get(str(source_id).strip())


def _active_procurement_phase() -> str:
    raw = (os.getenv("RESEARCH_PROCUREMENT_PHASE", MUST_HAVE_NOW) or MUST_HAVE_NOW).strip().lower()
    return raw if raw in _PHASE_ORDER else MUST_HAVE_NOW


def _phase_bucket(source: dict[str, Any]) -> str:
    bucket = str(source.get("procurement_bucket") or PHASE_2).strip().lower()
    return bucket if bucket in _PHASE_ORDER else PHASE_2


def _phase_is_deferred(*, source_bucket: str, active_phase: str) -> bool:
    src_rank = _PHASE_ORDER.get(source_bucket, 99)
    active_rank = _PHASE_ORDER.get(active_phase, 1)
    return src_rank > active_rank


def _source_is_implemented(source: dict[str, Any]) -> bool:
    return str(source.get("implementation_status") or "implemented").strip().lower() == "implemented"


def _all_catalog_sources() -> list[dict[str, Any]]:
    # Keep stable order: currently integrated sources first, procurement backlog second.
    return list(SOURCE_CATALOG) + list(PHASE1_EXTERNAL_CATALOG)


def _env_present(name: str) -> bool:
    if not name:
        return True
    value = os.getenv(name)
    return bool(str(value or "").strip())


def _is_source_configured(source: dict[str, Any]) -> bool:
    req = source.get("requires_env")
    if not isinstance(req, list) or not req:
        return True
    # Backwards-compat for older env naming.
    if "MARKETAUX_API_TOKEN" in req:
        return bool(_env_present("MARKETAUX_API_TOKEN") or _env_present("MARKETAUX_API_KEY"))
    if "POLYGON_API_KEY" in req:
        return bool(_env_present("POLYGON_API_KEY") or _env_present("MASSIVE_API_KEY"))
    return all(_env_present(str(k)) for k in req)


def _is_source_enabled(source: dict[str, Any], *, region: str, market_cfg: dict[str, Any]) -> bool:
    source_id = str(source.get("source_id") or "")
    if not _source_is_implemented(source):
        return False
    if source_id in {"sec_edgar_submissions", "sec_edgar_archives", "sec_xbrl_companyfacts_api", "sec_xbrl_companyfacts_bulk"}:
        return region == "us"
    if source_id in {"nse_financial_results_api", "nse_xbrl_archives"}:
        return region == "india"
    if source_id in {"finnhub", "polygon", "alphavantage", "stooq"}:
        active_providers = list(market_cfg.get("market_price") or [])
        consensus_sources = list(market_cfg.get("consensus") or [])
        return source_id in active_providers or source_id in consensus_sources
    if source_id == "marketaux":
        return True
    if source_id == "docloader_object_store":
        return (os.getenv("DOCLOADER_OBJECT_STORE_ENABLED", "0") or "0").strip().lower() in {"1", "true", "yes", "on"}
    return True


def _source_region_match(source: dict[str, Any], *, region: str) -> bool:
    regions = source.get("regions")
    if not isinstance(regions, list) or not regions:
        return True
    return region in {str(r).strip().lower() for r in regions}


def _normalize_db_source(source: str, *, table_name: str) -> str | None:
    s = str(source or "").strip().lower()
    if not s:
        return None
    if table_name == "market_price_daily":
        if s.startswith("finnhub"):
            return "finnhub"
        if s.startswith("polygon"):
            return "polygon"
        if s.startswith("alphavantage"):
            return "alphavantage"
        if s.startswith("stooq"):
            return "stooq"
    if "sec_companyfacts_zip" in s:
        return "sec_xbrl_companyfacts_bulk"
    if s in {"sec", "sec_edgar", "edgar"}:
        return "sec_edgar_archives" if table_name == "company_docs" else "sec_xbrl_companyfacts_api"
    if s in {"nse", "nseindia"}:
        return "nse_financial_results_api" if table_name == "company_docs" else "nse_xbrl_archives"
    if s == "marketaux":
        return "marketaux"
    return None


def _as_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return str(value)


def _merge_stats(
    stats: dict[str, dict[str, Any]],
    *,
    source_id: str,
    rows: int,
    symbols: int,
    latest_at: Any,
    last_status: str | None = None,
) -> None:
    current = stats.get(source_id) or {"rows": 0, "symbols": 0, "latest_at": None}
    current["rows"] = int(current.get("rows") or 0) + int(rows or 0)
    current["symbols"] = max(int(current.get("symbols") or 0), int(symbols or 0))
    existing_latest = _as_iso(current.get("latest_at"))
    incoming_latest = _as_iso(latest_at)
    if not existing_latest or (incoming_latest and incoming_latest > existing_latest):
        current["latest_at"] = incoming_latest
    if last_status:
        current["last_status"] = str(last_status)
    stats[source_id] = current


def _collect_coverage_stats(region: str) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    eng = get_engine()
    with eng.connect() as conn:
        if has_table("company_docs"):
            has_source = _table_has_column("company_docs", "source")
            if has_source:
                has_region = _table_has_column("company_docs", "region")
                has_published = _table_has_column("company_docs", "published_at")
                has_ingested = _table_has_column("company_docs", "ingested_at")
                if has_published and has_ingested:
                    latest_expr = "COALESCE(published_at, ingested_at)"
                elif has_published:
                    latest_expr = "published_at"
                elif has_ingested:
                    latest_expr = "ingested_at"
                else:
                    latest_expr = "NULL"
                sql = f"SELECT source, COUNT(*) AS rows, COUNT(DISTINCT symbol) AS symbols, MAX({latest_expr}) AS latest_at FROM company_docs WHERE source IS NOT NULL"
                params: dict[str, Any] = {}
                if has_region:
                    sql += " AND region = :region"
                    params["region"] = region
                sql += " GROUP BY source"
                for row in conn.execute(text(sql), params).mappings().all():
                    source_id = _normalize_db_source(str(row.get("source") or ""), table_name="company_docs")
                    if source_id:
                        _merge_stats(
                            stats,
                            source_id=source_id,
                            rows=int(row.get("rows") or 0),
                            symbols=int(row.get("symbols") or 0),
                            latest_at=row.get("latest_at"),
                        )

        if has_table("company_facts"):
            has_source = _table_has_column("company_facts", "source")
            if has_source:
                has_region = _table_has_column("company_facts", "region")
                candidate_cols = [
                    "filed",
                    "target_run_ts",
                    "ingested_at",
                    "updated_at",
                    "created_at",
                ]
                max_col = next((c for c in candidate_cols if _table_has_column("company_facts", c)), None)
                max_expr = max_col if max_col else "NULL"
                sql = f"SELECT source, COUNT(*) AS rows, COUNT(DISTINCT symbol) AS symbols, MAX({max_expr}) AS latest_at FROM company_facts WHERE source IS NOT NULL"
                params = {}
                if has_region:
                    sql += " AND region = :region"
                    params["region"] = region
                sql += " GROUP BY source"
                for row in conn.execute(text(sql), params).mappings().all():
                    source_id = _normalize_db_source(str(row.get("source") or ""), table_name="company_facts")
                    if source_id:
                        _merge_stats(
                            stats,
                            source_id=source_id,
                            rows=int(row.get("rows") or 0),
                            symbols=int(row.get("symbols") or 0),
                            latest_at=row.get("latest_at"),
                        )

        if has_table("market_price_daily"):
            has_region = _table_has_column("market_price_daily", "region")
            sql = "SELECT source, COUNT(*) AS rows, COUNT(DISTINCT symbol) AS symbols, MAX(ts) AS latest_at FROM market_price_daily WHERE source IS NOT NULL"
            params = {}
            if has_region:
                sql += " AND region = :region"
                params["region"] = region
            sql += " GROUP BY source"
            for row in conn.execute(text(sql), params).mappings().all():
                source_id = _normalize_db_source(str(row.get("source") or ""), table_name="market_price_daily")
                if source_id:
                    _merge_stats(
                        stats,
                        source_id=source_id,
                        rows=int(row.get("rows") or 0),
                        symbols=int(row.get("symbols") or 0),
                        latest_at=row.get("latest_at"),
                    )
    return stats


def _collect_external_snapshot_stats(region: str) -> dict[str, dict[str, Any]]:
    if not has_table("external_source_snapshots"):
        return {}
    stats: dict[str, dict[str, Any]] = {}
    with get_engine().connect() as conn:
        latest_rows = conn.execute(
            text(
                """
                SELECT source_id, status, record_count, asof_ts
                FROM external_source_snapshots
                WHERE region = :region
                ORDER BY source_id, updated_at DESC, created_at DESC, asof_ts DESC
                """
            ),
            {"region": region},
        ).mappings().all()
        count_rows = conn.execute(
            text(
                """
                SELECT source_id, COUNT(*) AS n
                FROM external_source_snapshots
                WHERE region = :region
                GROUP BY source_id
                """
            ),
            {"region": region},
        ).mappings().all()
    count_by_source = {str(r.get("source_id") or ""): int(r.get("n") or 0) for r in count_rows}
    for row in latest_rows:
        source_id = str(row.get("source_id") or "").strip()
        if not source_id:
            continue
        if source_id in stats:
            continue
        _merge_stats(
            stats,
            source_id=source_id,
            rows=int(count_by_source.get(source_id) or 0),
            symbols=int(row.get("record_count") or 0),
            latest_at=row.get("asof_ts"),
            last_status=str(row.get("status") or "") or None,
        )
    return stats


def _table_has_column(table: str, column: str) -> bool:
    eng = get_engine()
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            rows = conn.execute(text(f"PRAGMA table_info({table})")).mappings().all()
            return any(str(r.get("name") or "").lower() == column.lower() for r in rows)
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema='public' AND table_name=:table_name AND column_name=:column_name
                LIMIT 1
                """
            ),
            {"table_name": table, "column_name": column},
        ).first()
        return bool(row)


def build_external_data_sources_map(
    *,
    region: str | None = None,
) -> dict[str, Any]:
    reg = normalize_region(region)
    active_phase = _active_procurement_phase()
    market_cfg = market_data.active_source_config(region=reg)
    coverage_stats: dict[str, dict[str, Any]] = {}
    try:
        coverage_stats = _collect_coverage_stats(reg)
        ext_stats = _collect_external_snapshot_stats(reg)
        for source_id, rec in ext_stats.items():
            _merge_stats(
                coverage_stats,
                source_id=source_id,
                rows=int((rec or {}).get("rows") or 0),
                symbols=int((rec or {}).get("symbols") or 0),
                latest_at=(rec or {}).get("latest_at"),
                last_status=(rec or {}).get("last_status"),
            )
    except Exception:
        coverage_stats = {}

    sources: list[dict[str, Any]] = []
    for base in _all_catalog_sources():
        if not _source_region_match(base, region=reg):
            continue
        source_id = str(base.get("source_id") or "")
        source_bucket = _phase_bucket(base)
        deferred_phase = _phase_is_deferred(source_bucket=source_bucket, active_phase=active_phase)
        configured = _is_source_configured(base)
        enabled = _is_source_enabled(base, region=reg, market_cfg=market_cfg)
        if deferred_phase:
            enabled = False
        coverage = coverage_stats.get(source_id) or {"rows": 0, "symbols": 0, "latest_at": None}
        if deferred_phase:
            status = "deferred_phase"
        elif not _source_is_implemented(base):
            status = "planned"
        elif configured and enabled:
            snap_status = str(coverage.get("last_status") or "").strip().lower()
            if source_id in _PHASE1_SOURCE_IDS and not coverage.get("latest_at"):
                status = "pending_sync"
            elif source_id in _PHASE1_SOURCE_IDS and snap_status in {"failed", "error"}:
                status = "degraded"
            elif source_id in _PHASE1_SOURCE_IDS and snap_status in {"no_internal_data", "missing"}:
                status = "pending_data"
            else:
                status = "active"
        elif configured:
            status = "configured_not_selected"
        else:
            status = "not_configured"
        row = {
            **base,
            "region": reg,
            "procurement_phase_active": active_phase,
            "procurement_bucket": source_bucket,
            "deferred_phase": deferred_phase,
            "configured": configured,
            "enabled": enabled,
            "status": status,
            "coverage": coverage,
        }
        sources.append(row)

    by_domain: dict[str, list[str]] = {}
    for src in sources:
        for domain in src.get("domains") or []:
            key = str(domain)
            by_domain.setdefault(key, [])
            by_domain[key].append(str(src.get("source_id")))
    for key in list(by_domain.keys()):
        by_domain[key] = sorted(set(by_domain[key]))

    procurement_matrix: dict[str, dict[str, Any]] = {
        MUST_HAVE_NOW: {"sources": [], "active_count": 0},
        PHASE_2: {"sources": [], "active_count": 0},
        NICE_TO_HAVE: {"sources": [], "active_count": 0},
    }
    for src in sources:
        bucket = _phase_bucket(src)
        procurement_matrix.setdefault(bucket, {"sources": [], "active_count": 0})
        procurement_matrix[bucket]["sources"].append(str(src.get("source_id")))
        if str(src.get("status") or "") == "active":
            procurement_matrix[bucket]["active_count"] = int(procurement_matrix[bucket]["active_count"] or 0) + 1

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "region": reg,
        "procurement_phase_active": active_phase,
        "routing_policy": {
            "principle": "primary_public_first_then_thin_paid_then_public_fallback",
            "market_data_policy": market_cfg,
            "reuse_policy": "prefer internal DB/object-store artifacts before external fetch",
        },
        "sources": sources,
        "by_domain": by_domain,
        "procurement_matrix": procurement_matrix,
    }


def sync_source_quality_registry(
    *,
    region: str | None = None,
) -> dict[str, Any]:
    reg = normalize_region(region)
    payload = build_external_data_sources_map(region=reg)
    sources = payload.get("sources") if isinstance(payload.get("sources"), list) else []

    if not has_table("source_quality_registry"):
        return {
            "ok": False,
            "region": reg,
            "reason": "source_quality_registry_missing",
            "sources_seen": len(sources),
            "sources_written": 0,
        }

    now_iso = datetime.now(timezone.utc).isoformat()
    written = 0
    with get_engine().begin() as conn:
        for src in sources:
            source_id = str(src.get("source_id") or "").strip()
            if not source_id:
                continue
            conn.execute(
                text(
                    f"""
                    INSERT INTO source_quality_registry (
                      source_id, source_name, source_tier, trust_score,
                      metadata_json, updated_at
                    ) VALUES (
                      :source_id, :source_name, :source_tier, :trust_score,
                      {json_bind('metadata_json')}, {ts_bind('updated_at')}
                    )
                    ON CONFLICT (source_id) DO UPDATE SET
                      source_name = EXCLUDED.source_name,
                      source_tier = EXCLUDED.source_tier,
                      trust_score = COALESCE(EXCLUDED.trust_score, source_quality_registry.trust_score),
                      metadata_json = EXCLUDED.metadata_json,
                      updated_at = EXCLUDED.updated_at
                    """
                ),
                {
                    "source_id": source_id,
                    "source_name": str(src.get("source_name") or source_id)[:200],
                    "source_tier": str(src.get("source_tier") or "unknown")[:80],
                    "trust_score": src.get("trust_score_default"),
                    "metadata_json": dumps_json(src),
                    "updated_at": now_iso,
                },
            )
            written += 1

    return {
        "ok": True,
        "region": reg,
        "sources_seen": len(sources),
        "sources_written": written,
        "updated_at": now_iso,
    }


def list_source_quality_registry(*, region: str | None = None) -> list[dict[str, Any]]:
    if not has_table("source_quality_registry"):
        return []
    reg = normalize_region(region)
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT source_id, source_name, source_tier, trust_score,
                       latency_ms_p50, failure_rate, metadata_json, updated_at
                FROM source_quality_registry
                ORDER BY source_tier, source_name
                """
            )
        ).mappings().all()
    out: list[dict[str, Any]] = []
    for row in rows:
        rec = dict(row)
        meta = loads_json(rec.get("metadata_json"), default={})
        if isinstance(meta, dict):
            regions = meta.get("regions")
            if isinstance(regions, list) and regions:
                regions_norm = {str(r).strip().lower() for r in regions}
                if reg not in regions_norm:
                    continue
            rec["metadata_json"] = meta
        out.append(rec)
    return out


def get_external_data_sources_report(
    *,
    region: str | None = None,
    sync_registry: bool = False,
) -> dict[str, Any]:
    reg = normalize_region(region)
    if sync_registry:
        sync_meta = sync_source_quality_registry(region=reg)
    else:
        sync_meta = None
    mapped = build_external_data_sources_map(region=reg)
    registry_rows = []
    try:
        registry_rows = list_source_quality_registry(region=reg)
    except Exception:
        registry_rows = []
    return {
        "region": reg,
        "map": mapped,
        "registry_rows": registry_rows,
        "registry_sync": sync_meta,
    }
