from __future__ import annotations
# app/engines/docloader.py
"""
Doc Loader (SEC EDGAR) — robust + memory-safe + smart-resume (Path A) + Dual-channel (Option 2).

DUAL-CHANNEL DESIGN (Option 2 + narrative):
1) Narrative channel (company_docs):
   - Ingest filing narrative as text (prose-oriented extraction)
   - Store ZERO embedding (VECTOR(1536)) for each inserted row (embedding NOT NULL safe)
   - Backfill embeddings later

2) Tabular facts channel (company_facts):
   - Ingest structured XBRL facts from SEC XBRL Company Facts API
   - Store as normalized rows (concept, label, unit, value, period_end, fy/fp, accn, filed)
   - These are used for deterministic trend signals (revenue/profitability/FCF, etc.)

Smart resume (version-aware):
- DOCLOADER_INGEST_VERSION=vN stamps BOTH company_docs.metadata_json.ingest_version and company_facts.ingest_version
- Resume skips a symbol if it already has:
    (a) at least 1 narrative doc for (target_run_ts, ingest_version) AND
    (b) at least 1 fact row for (target_run_ts, ingest_version)

SEC blocking mitigation:
- Realistic headers (SEC_USER_AGENT strongly recommended)
- Jitter + pacing + retries
- Detect block pages
- Optional fallback for filing HTML fetch
- FAIL-FAST on SEC cooldown

Environment variables (optional)
Core:
  DOCLOADER_TOP_N=100
  DOCLOADER_MAX_FILINGS_PER_SYMBOL=2
  DOCLOADER_RESUME=1
  DOCLOADER_FORMS=10-K,10-Q,20-F
  DOCLOADER_INGEST_VERSION=v2    # bump when changing extraction/facts logic

SEC:
  SEC_USER_AGENT="YourApp/1.0 (contact: contact@example.com)"
  DOCLOADER_SEC_SLEEP_SECONDS=1.8
  DOCLOADER_SEC_MAX_RETRIES=5
  DOCLOADER_SEC_BACKOFF_BASE_SECONDS=2.0
  DOCLOADER_SEC_COOLDOWN_SECONDS=1200
  DOCLOADER_SEC_COOLDOWN_MODE=failfast|sleep

Narrative extraction:
  DOCLOADER_MIN_CONTENT_CHARS=900
  DOCLOADER_MAX_CONTENT_CHARS=45000
  DOCLOADER_DB_CONTENT_MAX_CHARS=12000
  DOCLOADER_HTML_PARSER=html.parser
  DOCLOADER_GC_EVERY_N_FILINGS=2
  DOCLOADER_DETAILS_MAX=200

Object storage offload (optional):
  DOCLOADER_OBJECT_STORE_ENABLED=1
  DOCLOADER_OBJECT_STORE_BACKEND=s3|fs
  DOCLOADER_OBJECT_STORE_PREFIX=docloader
  DOCLOADER_OBJECT_STORE_STORE_HTML=1
  DOCLOADER_OBJECT_STORE_STORE_TEXT=1
  DOCLOADER_S3_BUCKET=your-bucket
  DOCLOADER_S3_REGION=us-east-1
  DOCLOADER_S3_ENDPOINT_URL=https://...
  DOCLOADER_S3_ACCESS_KEY_ID=...
  DOCLOADER_S3_SECRET_ACCESS_KEY=...
  DOCLOADER_OBJECT_STORE_FS_ROOT=/tmp/docloader-object-store

Facts ingestion:
  DOCLOADER_FACTS_ENABLED=1
  DOCLOADER_FACTS_YEARS_BACK=6
  DOCLOADER_FACTS_MAX_ROWS_PER_SYMBOL=4000
  DOCLOADER_FACTS_FORMS=10-K,10-Q,20-F,6-K,8-K         # optional filter by form on fact rows
  DOCLOADER_FACTS_CONCEPTS=Revenues,NetIncomeLoss,...   # optional allowlist
  DOCLOADER_FACTS_REQUIRE_ACCN=1                        # default: only rows with accn (ties facts to filings)
  DOCLOADER_SUBMISSIONS_MIN_PROBE_HOURS=6               # min re-probe cadence for known filers
  DOCLOADER_EMPTY_SUBMISSIONS_REPROBE_HOURS=72          # re-probe cadence when prior submission probe was empty
  DOCLOADER_FACTS_MIN_FETCH_HOURS=24                    # min facts re-fetch cadence for unchanged symbols
  DOCLOADER_NON_FILER_TTL_HOURS=2160                    # TTL for durable non-filer classification
  DOCLOADER_NON_FILER_NAME_HEURISTIC=1                  # classify obvious ETF/fund-like names early
  DOCLOADER_NON_FILER_NAME_HEURISTIC_TTL_HOURS=336      # shorter TTL for heuristic-only classification

Embeddings backfill (narrative only; facts are structured):
  DOCLOADER_EMBED_BACKFILL_BATCH=20
  DOCLOADER_EMBED_INPUT_CHARS=5000
  DOCLOADER_EMBED_SLEEP_SECONDS=0.25
"""

import csv
import gc
import hashlib
import io
import json
import logging
import os
import random
import re
import tempfile
import urllib.parse
import time
import traceback
import zipfile
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Optional

import bs4
import requests
import xml.etree.ElementTree as ET
from openai import OpenAI
from sqlalchemy import bindparam, text
from sqlalchemy.exc import OperationalError

from ..core.config import settings
from ..db import get_engine
from ..integrations import object_store
from ..migrations import has_table
from ..workers.durable_jobs import DurableJobQueue
from .docloader_modules import control as docloader_control
from .docloader_modules import parsing as docloader_parsing

log = logging.getLogger(__name__)

# -------------------------
# Tunables
# -------------------------

_SEC_SESSION: Optional[requests.Session] = None
_NSE_SESSION: Optional[requests.Session] = None
_SEC_NEXT_ALLOWED_AT: dict[str, float] = {"www": 0.0, "data": 0.0}
_SEC_COOLDOWN_SECONDS = float(os.getenv("DOCLOADER_SEC_COOLDOWN_SECONDS", "1200"))  # 20 min default
_SEC_COOLDOWN_SECONDS_WWW = float(os.getenv("DOCLOADER_SEC_COOLDOWN_SECONDS_WWW", str(max(30.0, _SEC_COOLDOWN_SECONDS))))
_SEC_COOLDOWN_SECONDS_DATA = float(os.getenv("DOCLOADER_SEC_COOLDOWN_SECONDS_DATA", str(max(30.0, min(_SEC_COOLDOWN_SECONDS, 300.0)))))
_SEC_MAX_RETRIES_ON_BLOCK = int(os.getenv("DOCLOADER_SEC_MAX_RETRIES_ON_BLOCK", "1"))  # fail fast
_SEC_COOLDOWN_MODE = (os.getenv("DOCLOADER_SEC_COOLDOWN_MODE", "failfast") or "failfast").strip().lower()

DOCLOADER_TOP_N = int(os.getenv("DOCLOADER_TOP_N", "100"))
MAX_FILINGS_PER_SYMBOL = int(os.getenv("DOCLOADER_MAX_FILINGS_PER_SYMBOL", "2"))

# Deep-history EDGAR backfill (research/backfill path only; the live loader is untouched).
# The live loop reads only `filings.recent` and breaks at MAX_FILINGS_PER_SYMBOL, which is why
# parsed Item 1A/MD&A sections only reach ~2025. `_fetch_all_filings` below walks the FULL
# submissions history (recent + the paginated `filings.files[]` shards).
DEEP_EDGAR_BACKFILL_ENABLED = os.getenv("DEEP_EDGAR_BACKFILL_ENABLED", "0").lower() in ("1", "true", "yes")
DEEP_EDGAR_MAX_FILINGS_PER_SYMBOL = int(os.getenv("DEEP_EDGAR_MAX_FILINGS_PER_SYMBOL", "400"))

SEC_SLEEP_SECONDS = float(os.getenv("DOCLOADER_SEC_SLEEP_SECONDS", "1.8"))
SEC_SLEEP_SECONDS_DATA = float(os.getenv("DOCLOADER_SEC_SLEEP_SECONDS_DATA", str(max(0.1, SEC_SLEEP_SECONDS))))
SEC_SLEEP_SECONDS_WWW = float(os.getenv("DOCLOADER_SEC_SLEEP_SECONDS_WWW", str(max(SEC_SLEEP_SECONDS, 2.5))))
SEC_MAX_RETRIES = int(os.getenv("DOCLOADER_SEC_MAX_RETRIES", "5"))
SEC_BACKOFF_BASE_SECONDS = float(os.getenv("DOCLOADER_SEC_BACKOFF_BASE_SECONDS", "2.0"))

MIN_CONTENT_CHARS = int(os.getenv("DOCLOADER_MIN_CONTENT_CHARS", "900"))
NEWS_MIN_CONTENT_CHARS = int(os.getenv("DOCLOADER_NEWS_MIN_CONTENT_CHARS", "200"))
MAX_CONTENT_CHARS = int(os.getenv("DOCLOADER_MAX_CONTENT_CHARS", "45000"))
HTML_PARSER = (os.getenv("DOCLOADER_HTML_PARSER", "html.parser").strip() or "html.parser")

GC_EVERY_N_FILINGS = int(os.getenv("DOCLOADER_GC_EVERY_N_FILINGS", "2"))
DOCLOADER_RESUME = os.getenv("DOCLOADER_RESUME", "1").lower() in ("1", "true", "yes")

DEFAULT_FORMS = {"10-K", "10-Q", "20-F"}
FORMS_ENV = os.getenv("DOCLOADER_FORMS", "").strip()
FORM_TYPES = {f.strip().upper() for f in FORMS_ENV.split(",") if f.strip()} if FORMS_ENV else DEFAULT_FORMS

MAX_6K_PER_SYMBOL = int(os.getenv("DOCLOADER_MAX_6K_PER_SYMBOL", "0"))
MAX_8K_PER_SYMBOL = int(os.getenv("DOCLOADER_MAX_8K_PER_SYMBOL", "0"))

DETAILS_MAX = int(os.getenv("DOCLOADER_DETAILS_MAX", "200"))
DOCLOADER_PROGRESS_HEARTBEAT_SECONDS = int(os.getenv("DOCLOADER_PROGRESS_HEARTBEAT_SECONDS", "30"))

# Backfill tunables (narrative embeddings only)
EMBED_BACKFILL_BATCH = int(os.getenv("DOCLOADER_EMBED_BACKFILL_BATCH", "20"))
EMBED_INPUT_CHARS = int(os.getenv("DOCLOADER_EMBED_INPUT_CHARS", "5000"))
EMBED_SLEEP_SECONDS = float(os.getenv("DOCLOADER_EMBED_SLEEP_SECONDS", "0.25"))

# Version-aware resume stamp (applies to docs + facts)
DOCLOADER_INGEST_VERSION = (os.getenv("DOCLOADER_INGEST_VERSION", "v2") or "v2").strip()

DOCLOADER_MODE_ALL = "all"
DOCLOADER_MODE_MISSING_ONLY = "missing_only"

DOCLOADER_OBJECT_STORE_ENABLED = object_store.object_store_enabled()
DOCLOADER_OBJECT_STORE_BACKEND = object_store.object_store_backend()
DOCLOADER_OBJECT_STORE_PREFIX = (os.getenv("DOCLOADER_OBJECT_STORE_PREFIX", "docloader") or "docloader").strip("/")
DOCLOADER_OBJECT_STORE_STORE_HTML = os.getenv("DOCLOADER_OBJECT_STORE_STORE_HTML", "1").lower() in ("1", "true", "yes")
DOCLOADER_OBJECT_STORE_STORE_TEXT = os.getenv("DOCLOADER_OBJECT_STORE_STORE_TEXT", "1").lower() in ("1", "true", "yes")
DOCLOADER_DB_CONTENT_MAX_CHARS = int(os.getenv("DOCLOADER_DB_CONTENT_MAX_CHARS", str(MAX_CONTENT_CHARS)))

# Item 1A Risk Factors extraction. When enabled, 10-K ingestion also
# writes a second company_docs row with section='ITEM_1A_RISK_FACTORS'
# containing the isolated Risk Factors section. Larger char budget than
# the main filing row because Item 1A alone can run 30-60k chars.
ITEM_1A_EXTRACTION_ENABLED = os.getenv(
    "DOCLOADER_ITEM_1A_EXTRACTION_ENABLED", "1"
).lower() in ("1", "true", "yes")
ITEM_1A_DB_CONTENT_MAX_CHARS = int(
    os.getenv("DOCLOADER_ITEM_1A_DB_CONTENT_MAX_CHARS", "60000")
)

# Item 7 MD&A + Item 1 Business extraction (Phase 2 bull-side pipeline).
# MD&A is the primary forward-looking management narrative — feeds the
# opportunities_engine exactly the way Item 1A feeds risk_factors_engine.
# Item 1 Business is secondary TAM + strategy context.
ITEM_7_EXTRACTION_ENABLED = os.getenv(
    "DOCLOADER_ITEM_7_EXTRACTION_ENABLED", "1"
).lower() in ("1", "true", "yes")
ITEM_7_DB_CONTENT_MAX_CHARS = int(
    os.getenv("DOCLOADER_ITEM_7_DB_CONTENT_MAX_CHARS", "80000")
)
ITEM_1_EXTRACTION_ENABLED = os.getenv(
    "DOCLOADER_ITEM_1_EXTRACTION_ENABLED", "1"
).lower() in ("1", "true", "yes")
ITEM_1_DB_CONTENT_MAX_CHARS = int(
    os.getenv("DOCLOADER_ITEM_1_DB_CONTENT_MAX_CHARS", "40000")
)

# Phase F (2026-05-16) — Item 8 Segment Information note extraction.
# Where Item 7 MD&A discusses segments narratively, Item 8's segment
# note contains the formal table (revenue + operating income + capex
# + assets per segment). Feeds segment_earnings_extractor.
ITEM_8_SEGMENT_EXTRACTION_ENABLED = os.getenv(
    "DOCLOADER_ITEM_8_SEGMENT_EXTRACTION_ENABLED", "1"
).lower() in ("1", "true", "yes")
ITEM_8_SEGMENT_DB_CONTENT_MAX_CHARS = int(
    os.getenv("DOCLOADER_ITEM_8_SEGMENT_DB_CONTENT_MAX_CHARS", "60000")
)

# Facts ingestion
FACTS_ENABLED = os.getenv("DOCLOADER_FACTS_ENABLED", "1").lower() in ("1", "true", "yes")
FACTS_YEARS_BACK = int(os.getenv("DOCLOADER_FACTS_YEARS_BACK", "6"))
FACTS_MAX_ROWS_PER_SYMBOL = int(os.getenv("DOCLOADER_FACTS_MAX_ROWS_PER_SYMBOL", "4000"))
FACTS_REQUIRE_ACCN = os.getenv("DOCLOADER_FACTS_REQUIRE_ACCN", "1").lower() in ("1", "true", "yes")
FACTS_INSERT_CHUNK_SIZE = int(os.getenv("DOCLOADER_FACTS_INSERT_CHUNK_SIZE", "120") or "120")
FACTS_CANONICAL_UPSERT_CHUNK_SIZE = int(os.getenv("DOCLOADER_FACTS_CANONICAL_UPSERT_CHUNK_SIZE", "80") or "80")

FACTS_FORMS_ENV = (os.getenv("DOCLOADER_FACTS_FORMS", "") or "").strip()
FACTS_FORMS = {x.strip().upper() for x in FACTS_FORMS_ENV.split(",") if x.strip()} if FACTS_FORMS_ENV else set()

FACTS_CONCEPTS_ENV = (os.getenv("DOCLOADER_FACTS_CONCEPTS", "") or "").strip()
FACTS_CONCEPTS_ALLOW = {x.strip() for x in FACTS_CONCEPTS_ENV.split(",") if x.strip()} if FACTS_CONCEPTS_ENV else set()

# Incremental probe strategy:
# 1) always cheap-probe submissions JSON
# 2) deep ingest only when changed or periodic refresh is due
DOCLOADER_INCREMENTAL_PROBE = os.getenv("DOCLOADER_INCREMENTAL_PROBE", "1").lower() in ("1", "true", "yes")
DOCLOADER_FORCE_REFRESH_HOURS = int(os.getenv("DOCLOADER_FORCE_REFRESH_HOURS", "168"))  # 7d
DOCLOADER_FACTS_404_RETRY_HOURS = int(os.getenv("DOCLOADER_FACTS_404_RETRY_HOURS", "720"))  # 30d
DOCLOADER_SUBMISSIONS_MIN_PROBE_HOURS = int(os.getenv("DOCLOADER_SUBMISSIONS_MIN_PROBE_HOURS", "6"))
DOCLOADER_EMPTY_SUBMISSIONS_REPROBE_HOURS = int(os.getenv("DOCLOADER_EMPTY_SUBMISSIONS_REPROBE_HOURS", "72"))
DOCLOADER_FACTS_MIN_FETCH_HOURS = int(os.getenv("DOCLOADER_FACTS_MIN_FETCH_HOURS", "24"))
DOCLOADER_NON_FILER_TTL_HOURS = int(os.getenv("DOCLOADER_NON_FILER_TTL_HOURS", "2160"))  # 90d
DOCLOADER_NON_FILER_NAME_HEURISTIC = os.getenv("DOCLOADER_NON_FILER_NAME_HEURISTIC", "1").lower() in ("1", "true", "yes")
DOCLOADER_NON_FILER_NAME_HEURISTIC_TTL_HOURS = int(os.getenv("DOCLOADER_NON_FILER_NAME_HEURISTIC_TTL_HOURS", "336"))  # 14d


def _ensure_doc_ingestion_control_table() -> None:
    docloader_control.ensure_doc_ingestion_control_table(settings.DOCS_INGESTION_ENABLED_DEFAULT)


def get_doc_ingestion_enabled() -> bool:
    return docloader_control.get_doc_ingestion_enabled(settings.DOCS_INGESTION_ENABLED_DEFAULT)


def set_doc_ingestion_enabled(enabled: bool) -> dict[str, Any]:
    return docloader_control.set_doc_ingestion_enabled(
        enabled,
        settings.DOCS_INGESTION_ENABLED_DEFAULT,
    )

NSE_INIT_URL = "https://www.nseindia.com/companies-listing/corporate-filings-financial-results"
NSE_HEADERS = {
    "User-Agent": os.getenv("NSE_USER_AGENT", "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"),
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": NSE_INIT_URL,
    "Origin": "https://www.nseindia.com",
    "Connection": "keep-alive",
    "Accept-Encoding": "identity",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Dest": "empty",
}
NSE_ENDPOINTS_ENV = (os.getenv("NSE_FIN_RESULTS_ENDPOINTS", "") or "").strip()
NSE_FIN_RESULTS_ENDPOINTS = (
    [u.strip() for u in NSE_ENDPOINTS_ENV.split(",") if u.strip()]
    if NSE_ENDPOINTS_ENV
    else [
        "https://www.nseindia.com/api/corporates-financial-results",
    ]
)
NSE_INDEX = (os.getenv("NSE_FIN_RESULTS_INDEX", "equities") or "equities").strip()
NSE_FACTS_MAX_ROWS = int(os.getenv("NSE_FACTS_MAX_ROWS", "1500"))
NSE_TIMEOUT_SECONDS = float(os.getenv("NSE_TIMEOUT_SECONDS", "30"))
NSE_MAX_RETRIES = int(os.getenv("NSE_MAX_RETRIES", "3"))
NSE_FACTS_CONCEPTS_ENV = (os.getenv("NSE_FACTS_CONCEPTS", "") or "").strip()
NSE_FACTS_CONCEPTS_ALLOW = (
    {x.strip() for x in NSE_FACTS_CONCEPTS_ENV.split(",") if x.strip()}
    if NSE_FACTS_CONCEPTS_ENV
    else {
        "Revenue",
        "Income",
        "TotalIncome",
        "InterestEarned",
        "InterestExpended",
        "RevenueFromOperations",
        "TotalRevenue",
        "OtherIncome",
        "TotalExpenses",
        "CostOfMaterialsConsumed",
        "PurchaseOfStockInTrade",
        "ChangesInInventories",
        "EmployeeBenefitExpense",
        "FinanceCosts",
        "DepreciationAndAmortisationExpense",
        "OtherExpenses",
        "ProfitLoss",
        "ProfitLossForThePeriod",
        "ProfitLossFromOrdinaryActivitiesBeforeTax",
        "ProfitLossFromOrdinaryActivitiesAfterTax",
        "ProfitLossFromContinuingOperations",
        "NetProfitLossForThePeriod",
        "TaxExpense",
        "OperatingProfitBeforeProvisionAndContingencies",
        "OperatingExpenses",
        "ExpenditureExcludingProvisionsAndContingencies",
        "ProfitBeforeTax",
        "ProfitAfterTax",
        "ProfitForThePeriod",
        "EarningsPerShareBasic",
        "EarningsPerShareDiluted",
        "BasicEarningsPerShare",
        "BasicEarningsPerShareBeforeExtraordinaryItems",
        "BasicEarningsPerShareAfterExtraordinaryItems",
        "DilutedEarningsPerShare",
        "DilutedEarningsPerShareBeforeExtraordinaryItems",
        "DilutedEarningsPerShareAfterExtraordinaryItems",
        "EquityShareCapital",
        "PaidUpValueOfEquityShareCapital",
        "ReservesAndSurplus",
        "OtherEquity",
        "TotalAssets",
        "TotalNonCurrentAssets",
        "TotalCurrentAssets",
        "TotalLiabilities",
        "TotalNonCurrentLiabilities",
        "TotalCurrentLiabilities",
        "TotalBorrowings",
        "ShortTermBorrowings",
        "LongTermBorrowings",
        "TradeReceivables",
        "Inventories",
        "CashAndCashEquivalents",
        "PropertyPlantAndEquipment",
        "Goodwill",
        "IntangibleAssets",
        "TotalEquity",
        "NetSegmentAssets",
        "NetSegmentLiabilities",
        "NetCashFlowFromOperatingActivities",
        "NetCashUsedInOperatingActivities",
        "NetCashFromOperatingActivities",
        "CashFlowsFromUsedInOperatingActivities",
        "NetCashFlowFromInvestingActivities",
        "NetCashFlowFromFinancingActivities",
        "CapitalExpenditure",
        "PurchaseOfPropertyPlantAndEquipment",
        "ProceedsFromSaleOfPropertyPlantAndEquipment",
    }
)

NSE_BOOTSTRAP_URLS_ENV = (os.getenv("NSE_BOOTSTRAP_URLS", "") or "").strip()
NSE_BOOTSTRAP_URLS = (
    [u.strip() for u in NSE_BOOTSTRAP_URLS_ENV.split(",") if u.strip()]
    if NSE_BOOTSTRAP_URLS_ENV
    else [
        "https://www.nseindia.com/api/marketStatus",
        "https://www.nseindia.com/api/quote-equity?symbol=RELIANCE",
    ]
)

NSE_XBRL_BASE = "https://nsearchives.nseindia.com/corporate/xbrl/"
NSE_INTEGRATED_FILINGS_ENDPOINT = (os.getenv("NSE_INTEGRATED_FILINGS_ENDPOINT") or "").strip() or (
    "https://www.nseindia.com/api/integrated-filing-results"
)
NSE_INTEGRATED_TYPE = (os.getenv("NSE_INTEGRATED_TYPE", "Integrated Filing- Financials") or "").strip()
NSE_INTEGRATED_INDEX = (os.getenv("NSE_INTEGRATED_INDEX", "equities") or "").strip()
NSE_INTEGRATED_DAYS_BACK = int(os.getenv("NSE_INTEGRATED_DAYS_BACK", "365"))
NSE_ANNUAL_XBRL_ENDPOINTS_ENV = (os.getenv("NSE_ANNUAL_XBRL_ENDPOINTS", "") or "").strip()
NSE_ANNUAL_XBRL_ENDPOINTS = (
    [u.strip() for u in NSE_ANNUAL_XBRL_ENDPOINTS_ENV.split(",") if u.strip()]
    if NSE_ANNUAL_XBRL_ENDPOINTS_ENV
    else [
        "https://www.nseindia.com/api/annual-reports-xbrl",
        "https://www.nseindia.com/api/corporate-filings-annual-reports-xbrl",
    ]
)

_XBRL_LIKE = re.compile(r"^[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+$")
_MOSTLY_SYMBOLS = re.compile(r"^[^A-Za-z]*$")
_ATTR_RE = re.compile(r'([A-Za-z_:][A-Za-z0-9_:\-\.]*)\s*=\s*([\"\'])(.*?)\2', re.DOTALL)
_IX_NONFRACTION_RE = re.compile(
    r"<ix:nonFraction\b([^>]*)>(.*?)</ix:nonFraction>",
    re.DOTALL | re.IGNORECASE,
)
_IX_CONTEXT_RE = re.compile(
    r"<xbrli:context\b[^>]*id=[\"\']([^\"\']+)[\"\'][^>]*>(.*?)</xbrli:context>",
    re.DOTALL | re.IGNORECASE,
)
_IX_UNIT_RE = re.compile(
    r"<xbrli:unit\b[^>]*id=[\"\']([^\"\']+)[\"\'][^>]*>(.*?)</xbrli:unit>",
    re.DOTALL | re.IGNORECASE,
)


def _safe_float(value: Any) -> float | None:
    return docloader_parsing.safe_float(value)

# Hard cap how much HTML we ever download into memory
SEC_MAX_RESPONSE_BYTES = int(os.getenv("DOCLOADER_SEC_MAX_RESPONSE_BYTES", str(3_500_000)))  # ~3.5MB
SEC_MAX_RESPONSE_BYTES_HARD = int(os.getenv("DOCLOADER_SEC_MAX_RESPONSE_BYTES_HARD", str(7_000_000)))  # absolute stop

# If a filing looks like inline XBRL / giant HTML, skip or fallback to index.json picking a smaller file
DOCLOADER_SKIP_IXBRL = os.getenv("DOCLOADER_SKIP_IXBRL", "1").lower() in ("1", "true", "yes")


# -------------------------
# SEC endpoints
# -------------------------
SEC_TICKER_MAP_URLS = [
    "https://www.sec.gov/files/company_tickers_exchange.json",
    "https://www.sec.gov/files/company_tickers.json",
]
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_COMPANYFACTS_BULK_URL = (
    os.getenv("SEC_COMPANYFACTS_BULK_URL", "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip")
    or ""
).strip()
SEC_BULK_MAX_ARCHIVE_BYTES = int(os.getenv("DOCLOADER_SEC_BULK_MAX_ARCHIVE_BYTES", str(2_500_000_000)))
SEC_BULK_MAX_ENTRY_BYTES = int(os.getenv("DOCLOADER_SEC_BULK_MAX_ENTRY_BYTES", str(35_000_000)))
DOCLOADER_BULK_PROGRESS_EVERY_FILES = int(os.getenv("DOCLOADER_BULK_PROGRESS_EVERY_FILES", "100"))

SEC_HEADERS = {
    "User-Agent": getattr(settings, "SEC_USER_AGENT", None)
    or os.getenv("SEC_USER_AGENT")
    or "InvestCopilot/1.0 (contact: contact@example.com)",
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
}

# OpenAI client (used ONLY by narrative embedding backfill)
_oai = OpenAI(api_key=getattr(settings, "OPENAI_API_KEY", None))

_TICKER_CIK: Optional[dict[str, str]] = None
_ZERO_EMBEDDING_1536: Optional[list[float]] = None

# Per-run cache for companyfacts to avoid refetching within a symbol while keeping memory bounded.
_COMPANYFACTS_CACHE: OrderedDict[str, Any] = OrderedDict()
_COMPANYFACTS_CACHE_MISS = object()
COMPANYFACTS_CACHE_MAX = int(os.getenv("DOCLOADER_COMPANYFACTS_CACHE_MAX", "32"))
_COMPANYFACTS_404_SYMBOLS: set[str] = set()
_COMPANY_FACTS_CANONICAL_AVAILABLE: bool | None = None
_DOC_INGESTION_STATE_AVAILABLE: bool | None = None
_DOC_NON_FILER_STATE_AVAILABLE: bool | None = None

_NON_FILER_NAME_HINT_RE = re.compile(
    r"\b(ETF|ETN|EXCHANGE TRADED FUND|INDEX FUND|MUTUAL FUND|CLOSED[- ]END FUND|ISHARES|SPDR|VANGUARD|PROSHARES|INVESCO|ARK ETF|BITCOIN ETF)\b",
    re.IGNORECASE,
)


def _companyfacts_cache_get(symbol: str) -> Any:
    val = _COMPANYFACTS_CACHE.get(symbol, _COMPANYFACTS_CACHE_MISS)
    if val is not _COMPANYFACTS_CACHE_MISS:
        _COMPANYFACTS_CACHE.move_to_end(symbol)
    return val


def _companyfacts_cache_set(symbol: str, value: Any) -> None:
    _COMPANYFACTS_CACHE[symbol] = value
    _COMPANYFACTS_CACHE.move_to_end(symbol)
    max_items = max(1, int(COMPANYFACTS_CACHE_MAX))
    while len(_COMPANYFACTS_CACHE) > max_items:
        _COMPANYFACTS_CACHE.popitem(last=False)


# -------------------------
# Helpers
# -------------------------
def _now_utc() -> datetime:
    return datetime.now(UTC)


def _table_has_column(table: str, column: str) -> bool:
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema='public'
                  AND table_name=:t
                  AND column_name=:c
                LIMIT 1
                """
            ),
            {"t": table, "c": column},
        ).first()
    return bool(row)


def _strip_nuls(s: str | None) -> str | None:
    if s is None:
        return None
    return s.replace("\x00", "")


def _safe_fromiso(s: str | None) -> datetime | None:
    if not s:
        return None
    s = s.strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None


def _safe_date(s: str | None) -> datetime | None:
    """
    Parse SEC date strings like '2025-09-30' into UTC datetime at midnight.
    """
    if not s:
        return None
    s = str(s).strip()
    if not s:
        return None
    try:
        # SEC date strings are typically YYYY-MM-DD
        return datetime.fromisoformat(s + "T00:00:00+00:00")
    except Exception:
        return None


def _truncate(s: str | None, n: int) -> str | None:
    if s is None:
        return None
    if len(s) <= n:
        return s
    return s[:n] + "…(truncated)"


def _hash_doc(symbol: str, doc_type: str, title: str, url: str, content: str) -> str:
    base = f"{symbol}|{doc_type}|{title}|{url}|{content}"
    return hashlib.sha256(base.encode("utf-8", "ignore")).hexdigest()


def _hash_fact(
    symbol: str,
    concept: str,
    unit: str,
    period_end: str,
    accn: str | None,
    value: Any,
    target_run_ts: datetime,
    ingest_version: str,
    context_identity: str | None = None,
) -> str:
    # Net-new fact identity across all historical runs.
    # Keep target_run_ts/ingest_version as stored attributes, but exclude from dedupe hash.
    base = f"{symbol}|{concept}|{unit}|{period_end}|{accn or ''}|{value}"
    if context_identity is not None:
        base += f"|{context_identity}"
    return hashlib.sha256(base.encode("utf-8", "ignore")).hexdigest()


def _hash_fact_canonical(
    symbol: str,
    concept: str,
    unit: str,
    period_end: str,
    fy: int | None,
    fp: str | None,
    form: str | None,
    target_run_ts: datetime,
    context_identity: str | None = None,
) -> str:
    base = f"{symbol}|{concept}|{unit}|{period_end}|{fy or ''}|{fp or ''}|{form or ''}|{target_run_ts.isoformat()}"
    if context_identity is not None:
        base += f"|{context_identity}"
    return hashlib.sha256(base.encode("utf-8", "ignore")).hexdigest()


def _zero_embedding() -> list[float]:
    global _ZERO_EMBEDDING_1536
    if _ZERO_EMBEDDING_1536 is None:
        _ZERO_EMBEDDING_1536 = [0.0] * 1536
    return _ZERO_EMBEDDING_1536


def _safe_store_key_part(raw: str | None, fallback: str = "na") -> str:
    s = (raw or "").strip().lower()
    s = re.sub(r"[^a-z0-9._-]+", "_", s)
    s = s.strip("._-")
    return s or fallback


def _docloader_object_store_key(
    *,
    symbol: str,
    form: str,
    accession_no: str | None,
    target_run_ts: datetime,
    kind: str,
) -> str:
    prefix = _safe_store_key_part(DOCLOADER_OBJECT_STORE_PREFIX, fallback="docloader")
    symbol_key = _safe_store_key_part(symbol, fallback="symbol")
    form_key = _safe_store_key_part(form, fallback="form")
    acc_key = _safe_store_key_part(accession_no, fallback="no_accession")
    kind_key = _safe_store_key_part(kind, fallback="payload")
    date_key = target_run_ts.date().isoformat()
    return f"{prefix}/sec/{date_key}/{symbol_key}/{form_key}/{acc_key}/{kind_key}.txt.gz"


def _docloader_tunables(*, top_n: int, run_mode: str) -> dict[str, Any]:
    return {
        "forms": sorted(list(FORM_TYPES)),
        "top_n": int(top_n),
        "max_filings_per_symbol": int(MAX_FILINGS_PER_SYMBOL),
        "min_content_chars": int(MIN_CONTENT_CHARS),
        "max_content_chars": int(MAX_CONTENT_CHARS),
        "db_content_max_chars": int(DOCLOADER_DB_CONTENT_MAX_CHARS),
        "sec_sleep_seconds": float(SEC_SLEEP_SECONDS),
        "sec_sleep_seconds_data": float(SEC_SLEEP_SECONDS_DATA),
        "sec_sleep_seconds_www": float(SEC_SLEEP_SECONDS_WWW),
        "sec_max_retries": int(SEC_MAX_RETRIES),
        "sec_cooldown_mode": _SEC_COOLDOWN_MODE,
        "sec_cooldown_seconds_www": float(_SEC_COOLDOWN_SECONDS_WWW),
        "sec_cooldown_seconds_data": float(_SEC_COOLDOWN_SECONDS_DATA),
        "html_parser": HTML_PARSER,
        "embeddings": "zero_only",
        "incremental_probe_enabled": bool(DOCLOADER_INCREMENTAL_PROBE),
        "submissions_min_probe_hours": int(DOCLOADER_SUBMISSIONS_MIN_PROBE_HOURS),
        "empty_submissions_reprobe_hours": int(DOCLOADER_EMPTY_SUBMISSIONS_REPROBE_HOURS),
        "facts_min_fetch_hours": int(DOCLOADER_FACTS_MIN_FETCH_HOURS),
        "force_refresh_hours": int(DOCLOADER_FORCE_REFRESH_HOURS),
        "facts_404_retry_hours": int(DOCLOADER_FACTS_404_RETRY_HOURS),
        "non_filer_ttl_hours": int(DOCLOADER_NON_FILER_TTL_HOURS),
        "non_filer_name_heuristic": bool(DOCLOADER_NON_FILER_NAME_HEURISTIC),
        "non_filer_name_heuristic_ttl_hours": int(DOCLOADER_NON_FILER_NAME_HEURISTIC_TTL_HOURS),
        "object_store_enabled": bool(DOCLOADER_OBJECT_STORE_ENABLED),
        "object_store_backend": DOCLOADER_OBJECT_STORE_BACKEND,
        "object_store_prefix": DOCLOADER_OBJECT_STORE_PREFIX,
        "object_store_store_html": bool(DOCLOADER_OBJECT_STORE_STORE_HTML),
        "object_store_store_text": bool(DOCLOADER_OBJECT_STORE_STORE_TEXT),
        "progress_heartbeat_seconds": int(DOCLOADER_PROGRESS_HEARTBEAT_SECONDS),
        "ingest_version": DOCLOADER_INGEST_VERSION,
        "mode": run_mode,
    }


def _looks_like_prose(s: str) -> bool:
    return docloader_parsing.looks_like_prose(s)


def _sec_sleep():
    base = max(0.0, SEC_SLEEP_SECONDS)
    time.sleep(base + random.uniform(0.0, base))


def _sec_channel_for_url(url: str) -> str:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").strip().lower()
    except Exception:
        host = ""
    return "data" if host == "data.sec.gov" else "www"


def _sec_sleep_for_url(url: str):
    ch = _sec_channel_for_url(url)
    if ch == "data":
        base = max(0.0, SEC_SLEEP_SECONDS_DATA)
    else:
        base = max(0.0, SEC_SLEEP_SECONDS_WWW)
    time.sleep(base + random.uniform(0.0, base))


def _sec_session() -> requests.Session:
    global _SEC_SESSION
    if _SEC_SESSION is None:
        s = requests.Session()
        s.headers.update(SEC_HEADERS)
        _SEC_SESSION = s
    return _SEC_SESSION


def _nse_session() -> requests.Session:
    global _NSE_SESSION
    if _NSE_SESSION is None:
        s = requests.Session()
        s.headers.update(NSE_HEADERS)
        try:
            s.get(NSE_INIT_URL, timeout=20)
            for url in NSE_BOOTSTRAP_URLS:
                try:
                    s.get(url, timeout=15)
                except Exception:
                    pass
        except Exception:
            pass
        _NSE_SESSION = s
    return _NSE_SESSION


def _nse_get_json(url: str, params: dict[str, Any] | None = None) -> Any:
    for attempt in range(max(1, NSE_MAX_RETRIES)):
        s = _nse_session()
        try:
            r = s.get(url, params=params, timeout=NSE_TIMEOUT_SECONDS)
        except Exception:
            if attempt + 1 >= max(1, NSE_MAX_RETRIES):
                raise
            time.sleep(0.5 * (attempt + 1))
            continue
        if r.status_code in (401, 403):
            global _NSE_SESSION
            _NSE_SESSION = None
            continue
        r.raise_for_status()
        try:
            return r.json()
        except Exception:
            snippet = (r.text or "").strip().replace("\n", " ")[:200]
            log.warning(
                "NSE non-JSON response url=%s status=%s enc=%s type=%s len=%s body=%s",
                url,
                r.status_code,
                r.headers.get("Content-Encoding"),
                r.headers.get("Content-Type"),
                len(r.content or b""),
                snippet,
            )
            return None
    return None


def _normalize_docloader_mode(mode: str | None) -> str:
    raw = (mode or "").strip().lower()
    if not raw:
        return DOCLOADER_MODE_ALL
    if raw in {"all", "as_is", "as-is", "default", "full"}:
        return DOCLOADER_MODE_ALL
    if raw in {"missing_only", "missing-only", "no_data_only", "no-data-only", "empty_only"}:
        return DOCLOADER_MODE_MISSING_ONLY
    raise ValueError(f"Unsupported doc loader mode: {mode}")


def _get_symbols_with_any_data(symbols: list[str], *, chunk_size: int = 500) -> set[str]:
    """
    Return symbols that already have at least one row in either company_docs or company_facts.
    """
    syms = sorted({(s or "").upper().strip() for s in (symbols or []) if (s or "").strip()})
    if not syms:
        return set()

    docs_stmt = text(
        """
        SELECT DISTINCT UPPER(TRIM(symbol)) AS sym
        FROM company_docs
        WHERE UPPER(TRIM(symbol)) IN :syms
        """
    ).bindparams(bindparam("syms", expanding=True))
    facts_stmt = text(
        """
        SELECT DISTINCT UPPER(TRIM(symbol)) AS sym
        FROM company_facts
        WHERE UPPER(TRIM(symbol)) IN :syms
        """
    ).bindparams(bindparam("syms", expanding=True))

    out: set[str] = set()
    with get_engine().connect() as conn:
        for i in range(0, len(syms), max(1, int(chunk_size))):
            batch = syms[i : i + max(1, int(chunk_size))]
            for row in conn.execute(docs_stmt, {"syms": batch}).mappings().all():
                sym = str(row.get("sym") or "").upper().strip()
                if sym:
                    out.add(sym)
            for row in conn.execute(facts_stmt, {"syms": batch}).mappings().all():
                sym = str(row.get("sym") or "").upper().strip()
                if sym:
                    out.add(sym)
    return out


def _nse_get_content(url: str) -> tuple[bytes, str | None]:
    for attempt in range(max(1, NSE_MAX_RETRIES)):
        s = _nse_session()
        try:
            r = s.get(url, timeout=NSE_TIMEOUT_SECONDS)
        except Exception:
            if attempt + 1 >= max(1, NSE_MAX_RETRIES):
                raise
            time.sleep(0.5 * (attempt + 1))
            continue
        if r.status_code in (401, 403):
            global _NSE_SESSION
            _NSE_SESSION = None
            continue
        r.raise_for_status()
        return (r.content or b""), r.headers.get("Content-Type")
    return (b"", None)


def _nse_get_content_with_params(url: str, params: dict[str, Any]) -> tuple[bytes, str | None]:
    for attempt in range(max(1, NSE_MAX_RETRIES)):
        s = _nse_session()
        try:
            r = s.get(url, params=params, timeout=NSE_TIMEOUT_SECONDS)
        except Exception:
            if attempt + 1 >= max(1, NSE_MAX_RETRIES):
                raise
            time.sleep(0.5 * (attempt + 1))
            continue
        if r.status_code in (401, 403):
            global _NSE_SESSION
            _NSE_SESSION = None
            continue
        r.raise_for_status()
        return (r.content or b""), r.headers.get("Content-Type")
    return (b"", None)


def _sec_is_in_cooldown(url: str) -> bool:
    ch = _sec_channel_for_url(url)
    return time.time() < float(_SEC_NEXT_ALLOWED_AT.get(ch, 0.0))


def _sec_enter_cooldown(reason: str, *, url: str):
    global _SEC_NEXT_ALLOWED_AT
    ch = _sec_channel_for_url(url)
    cooldown_s = _SEC_COOLDOWN_SECONDS_DATA if ch == "data" else _SEC_COOLDOWN_SECONDS_WWW
    until = time.time() + max(30.0, cooldown_s)
    _SEC_NEXT_ALLOWED_AT[ch] = max(float(_SEC_NEXT_ALLOWED_AT.get(ch, 0.0)), until)
    log.warning("SEC cooldown engaged channel=%s for %.0fs reason=%s", ch, until - time.time(), reason)


class SecBlockedError(RuntimeError):
    """Raised when SEC serves a block/anti-bot page OR when cooldown is active (fail-fast mode)."""


def _sec_wait_if_needed(url: str):
    ch = _sec_channel_for_url(url)
    if _sec_is_in_cooldown(url):
        sleep_for = float(_SEC_NEXT_ALLOWED_AT.get(ch, 0.0)) - time.time()
        if sleep_for <= 0:
            return
        if _SEC_COOLDOWN_MODE == "sleep":
            log.warning("SEC cooldown active channel=%s; sleeping %.1fs", ch, sleep_for)
            time.sleep(sleep_for)
            return
        raise SecBlockedError(f"SEC cooldown active for {sleep_for:.0f}s channel={ch}")


def _parse_retry_after_seconds(r: requests.Response) -> float | None:
    ra = r.headers.get("Retry-After")
    if not ra:
        return None
    try:
        return float(ra)
    except Exception:
        return None


# A real SEC/Akamai block page is a tiny error page. Any response larger than this is a genuine
# document — never a block. (Observed: real 10-Ks are 1.7-2.8 MB; SEC block pages are a few KB.)
_SEC_BLOCK_MAX_PAGE_BYTES = int(os.getenv("DOCLOADER_SEC_BLOCK_MAX_PAGE_BYTES", "200000"))
# Block pages put the notice at the very top; only inspect the head so body prose can't match.
_SEC_BLOCK_HEAD_CHARS = int(os.getenv("DOCLOADER_SEC_BLOCK_HEAD_CHARS", "8000"))

# Phrases specific enough that they cannot plausibly occur in filing prose.
_SEC_BLOCK_INDICATORS = (
    "your request has been blocked",
    "request rate threshold exceeded",
    "undeclared automated tool",
    "to protect the sec.gov website",
    "to allow for equitable access to all users",
    "your request originates from",
)


def _looks_like_sec_block(page_text: str) -> bool:
    """Detect a genuine SEC/Akamai block page.

    HARDENED (2026-07-20). The previous version matched bare substrings — "unusual traffic",
    "access denied", "akamai", "incident id", "reference id" — anywhere in the response, exempting
    only SGML-wrapped submissions. Modern iXBRL primary documents are plain .htm (no <SEC-DOCUMENT>
    wrapper), so ordinary filing prose matched. Real example that halted ingestion for 20 minutes:
    XPO's 10-K Item 1C cybersecurity section — "...monitors ... for unauthorized system access,
    cybersecurity incidents, indicators of compromise, and UNUSUAL TRAFFIC on our systems...".
    Item 1C became mandatory in Dec-2023, so this false positive is growing across the universe,
    and it surfaces in logs as "SEC cooldown ... reason=block_page_text" — indistinguishable from
    real rate limiting.

    Now: (1) anything large is a real document; (2) only the head is inspected; (3) indicators are
    restricted to phrases that cannot occur in filing prose.
    """
    if not page_text:
        return False
    if len(page_text) > _SEC_BLOCK_MAX_PAGE_BYTES:
        return False
    t = page_text[:_SEC_BLOCK_HEAD_CHARS].lower()
    if "<sec-document>" in t or "<document>" in t or "<type>" in t:
        return False
    return any(x in t for x in _SEC_BLOCK_INDICATORS)


def _sec_get_json(url: str, *, timeout: int = 45) -> Any:
    last = None
    block_tries = 0
    for attempt in range(SEC_MAX_RETRIES):
        _sec_wait_if_needed(url)
        _sec_sleep_for_url(url)
        try:
            r = _sec_session().get(url, timeout=timeout)

            if r.status_code == 429:
                ra = _parse_retry_after_seconds(r)
                wait = ra if ra is not None else SEC_BACKOFF_BASE_SECONDS * (2**attempt)
                log.warning("SEC 429 rate limited url=%s wait=%.1fs", url, wait)
                time.sleep(wait)
                continue

            r.raise_for_status()

            ct = (r.headers.get("Content-Type") or "").lower()
            txt = r.text if "application/json" not in ct else None

            if txt and _looks_like_sec_block(txt):
                block_tries += 1
                _sec_enter_cooldown("block_page_json", url=url)
                if block_tries >= max(1, _SEC_MAX_RETRIES_ON_BLOCK):
                    raise SecBlockedError("SEC block page detected (JSON endpoint)")
                continue

            return r.json()

        except SecBlockedError:
            raise
        except requests.HTTPError as e:
            code = int(getattr(getattr(e, "response", None), "status_code", 0) or 0)
            # 4xx (except timeout/rate-limit) are generally permanent for this request;
            # retrying only stalls long-running ingestion.
            if code == 403:
                _sec_enter_cooldown("http_403_json", url=url)
                raise SecBlockedError("SEC returned HTTP 403 for JSON endpoint")
            if 400 <= code < 500 and code not in (408, 429):
                log.warning("SEC GET JSON non-retryable url=%s status=%s err=%s", url, code, e)
                raise
            last = e
            backoff = SEC_BACKOFF_BASE_SECONDS * (2**attempt)
            log.warning(
                "SEC GET JSON failed url=%s attempt=%s/%s backoff=%.1fs err=%s",
                url,
                attempt + 1,
                SEC_MAX_RETRIES,
                backoff,
                e,
            )
            time.sleep(backoff)
        except Exception as e:
            last = e
            backoff = SEC_BACKOFF_BASE_SECONDS * (2**attempt)
            log.warning(
                "SEC GET JSON failed url=%s attempt=%s/%s backoff=%.1fs err=%s",
                url,
                attempt + 1,
                SEC_MAX_RETRIES,
                backoff,
                e,
            )
            time.sleep(backoff)
    raise last


def _sec_get_text(url: str, *, timeout: int = 60) -> str:
    last = None
    block_tries = 0

    for attempt in range(SEC_MAX_RETRIES):
        _sec_wait_if_needed(url)
        _sec_sleep_for_url(url)

        try:
            # STREAM to avoid downloading huge filings into memory
            with _sec_session().get(url, timeout=timeout, stream=True) as r:
                if r.status_code == 429:
                    ra = _parse_retry_after_seconds(r)
                    wait = ra if ra is not None else SEC_BACKOFF_BASE_SECONDS * (2**attempt)
                    log.warning("SEC 429 rate limited url=%s wait=%.1fs", url, wait)
                    time.sleep(wait)
                    continue

                r.raise_for_status()

                chunks: list[bytes] = []
                total = 0
                # Try to respect server declared length; if enormous, bail early
                try:
                    cl = r.headers.get("Content-Length")
                    if cl and int(cl) > SEC_MAX_RESPONSE_BYTES_HARD:
                        raise RuntimeError(f"SEC response too large (Content-Length={cl}) url={url}")
                except Exception:
                    pass

                for part in r.iter_content(chunk_size=64 * 1024):
                    if not part:
                        continue
                    chunks.append(part)
                    total += len(part)

                    # soft cap: stop reading further (keeps memory bounded)
                    if total >= SEC_MAX_RESPONSE_BYTES:
                        break
                    # hard cap: never exceed
                    if total >= SEC_MAX_RESPONSE_BYTES_HARD:
                        raise RuntimeError(f"SEC response exceeded hard cap bytes={SEC_MAX_RESPONSE_BYTES_HARD} url={url}")

                raw = b"".join(chunks)

            # Decode (requests.text would have buffered the whole response)
            txt = raw.decode(r.encoding or "utf-8", errors="ignore")

            if _looks_like_sec_block(txt):
                block_tries += 1
                _sec_enter_cooldown("block_page_text", url=url)
                if block_tries >= max(1, _SEC_MAX_RETRIES_ON_BLOCK):
                    raise SecBlockedError("SEC block page detected")
                continue

            return txt

        except SecBlockedError:
            raise
        except requests.HTTPError as e:
            code = int(getattr(getattr(e, "response", None), "status_code", 0) or 0)
            if code == 403:
                _sec_enter_cooldown("http_403_text", url=url)
                raise SecBlockedError("SEC returned HTTP 403 for text endpoint")
            if 400 <= code < 500 and code not in (408, 429):
                log.warning("SEC GET TEXT non-retryable url=%s status=%s err=%s", url, code, e)
                raise
            last = e
            backoff = SEC_BACKOFF_BASE_SECONDS * (2**attempt)
            log.warning(
                "SEC GET TEXT failed url=%s attempt=%s/%s backoff=%.1fs err=%s",
                url,
                attempt + 1,
                SEC_MAX_RETRIES,
                backoff,
                e,
            )
            time.sleep(backoff)

        except Exception as e:
            last = e
            backoff = SEC_BACKOFF_BASE_SECONDS * (2**attempt)
            log.warning(
                "SEC GET TEXT failed url=%s attempt=%s/%s backoff=%.1fs err=%s",
                url,
                attempt + 1,
                SEC_MAX_RETRIES,
                backoff,
                e,
            )
            time.sleep(backoff)

    raise last


def _sec_download_to_tempfile(url: str, *, timeout: int = 120, max_bytes: int | None = None) -> tuple[str, int]:
    """
    Stream SEC payload to a temp file to avoid memory spikes for bulk archives.
    Returns (temp_path, bytes_written).
    """
    last = None
    max_total = max(1, int(max_bytes or SEC_BULK_MAX_ARCHIVE_BYTES))
    for attempt in range(SEC_MAX_RETRIES):
        _sec_wait_if_needed(url)
        _sec_sleep_for_url(url)
        tmp = tempfile.NamedTemporaryFile(prefix="docloader-sec-bulk-", suffix=".zip", delete=False)
        tmp_path = tmp.name
        try:
            written = 0
            with _sec_session().get(url, timeout=timeout, stream=True) as r:
                if r.status_code == 429:
                    ra = _parse_retry_after_seconds(r)
                    wait = ra if ra is not None else SEC_BACKOFF_BASE_SECONDS * (2**attempt)
                    log.warning("SEC 429 rate limited bulk url=%s wait=%.1fs", url, wait)
                    time.sleep(wait)
                    tmp.close()
                    try:
                        os.unlink(tmp_path)
                    except Exception:
                        pass
                    continue
                r.raise_for_status()
                for part in r.iter_content(chunk_size=256 * 1024):
                    if not part:
                        continue
                    written += len(part)
                    if written > max_total:
                        raise RuntimeError(f"SEC bulk archive exceeded cap bytes={max_total} url={url}")
                    tmp.write(part)
            tmp.close()
            return (tmp_path, written)
        except Exception as e:
            last = e
            try:
                tmp.close()
            except Exception:
                pass
            try:
                os.unlink(tmp_path)
            except Exception:
                pass
            backoff = SEC_BACKOFF_BASE_SECONDS * (2**attempt)
            log.warning(
                "SEC bulk download failed url=%s attempt=%s/%s backoff=%.1fs err=%s",
                url,
                attempt + 1,
                SEC_MAX_RETRIES,
                backoff,
                e,
            )
            time.sleep(backoff)
    raise last


def _normalize_ticker_row_to_pair(row: Any) -> tuple[str, str] | None:
    if not isinstance(row, dict):
        return None
    t = (row.get("ticker") or row.get("symbol") or "").upper().strip()
    if not t:
        return None
    cik = row.get("cik")
    if cik is None:
        cik = row.get("cik_str")
    if cik is None:
        return None
    try:
        cik10 = str(int(str(cik))).zfill(10)
        return (t, cik10)
    except Exception:
        return None


def _load_ticker_cik_map() -> dict[str, str]:
    global _TICKER_CIK
    if _TICKER_CIK is not None:
        return _TICKER_CIK

    def parse_fields_data(fields: list[Any], data_rows: list[Any]) -> dict[str, str]:
        idx = {str(f).lower(): i for i, f in enumerate(fields)}
        if "ticker" not in idx or "cik" not in idx:
            return {}
        ti, ci = idx["ticker"], idx["cik"]
        m: dict[str, str] = {}
        for r in data_rows:
            if not isinstance(r, list) or len(r) <= max(ti, ci):
                continue
            ticker = str(r[ti] or "").upper().strip()
            if not ticker:
                continue
            try:
                cik10 = str(int(str(r[ci]))).zfill(10)
            except Exception:
                continue
            m[ticker] = cik10
        return m

    last_err = None
    for url in SEC_TICKER_MAP_URLS:
        try:
            log.info("Loading SEC ticker→CIK map from %s", url)
            data = _sec_get_json(url, timeout=60)

            if isinstance(data, dict):
                if isinstance(data.get("fields"), list) and isinstance(data.get("data"), list):
                    m = parse_fields_data(data["fields"], data["data"])
                    if m:
                        _TICKER_CIK = m
                        return m

                m_old: dict[str, str] = {}
                for _, row in data.items():
                    pair = _normalize_ticker_row_to_pair(row)
                    if pair:
                        t, cik10 = pair
                        m_old[t] = cik10
                if m_old:
                    _TICKER_CIK = m_old
                    return m_old

            if isinstance(data, list):
                m = {}
                for row in data:
                    pair = _normalize_ticker_row_to_pair(row)
                    if pair:
                        t, cik10 = pair
                        m[t] = cik10
                if m:
                    _TICKER_CIK = m
                    return m

            raise RuntimeError(f"Unrecognized ticker-map JSON shape type={type(data)}")
        except Exception as e:
            last_err = e
            log.warning("Failed loading ticker map from %s err=%s", url, e)

    raise RuntimeError(f"Unable to load SEC ticker map. last_err={last_err}")


def ticker_to_cik(ticker: str) -> Optional[str]:
    m = _load_ticker_cik_map()
    return m.get((ticker or "").upper().strip())

def extract_text_from_html(html: str) -> str:
    return docloader_parsing.extract_text_from_html(
        html,
        parser=HTML_PARSER,
        max_content_chars=MAX_CONTENT_CHARS,
        strip_nuls=_strip_nuls,
    )


@dataclass
class FilingRef:
    form: str
    accession_no: str
    filed_at: datetime | None
    primary_document: str | None


def _fetch_recent_filings(symbol: str) -> list[FilingRef]:
    cik = ticker_to_cik(symbol)
    if not cik:
        return []

    data = _sec_get_json(SUBMISSIONS_URL.format(cik=cik), timeout=60)
    recent = (((data or {}).get("filings") or {}).get("recent") or {})
    forms = recent.get("form") or []
    accs = recent.get("accessionNumber") or []
    filed = recent.get("filingDate") or []
    primary = recent.get("primaryDocument") or []

    out: list[FilingRef] = []
    count_6k = 0
    count_8k = 0

    for i in range(min(len(forms), len(accs), len(filed))):
        form = (forms[i] or "").strip().upper()
        if (
            form not in FORM_TYPES
            and not (form == "6-K" and MAX_6K_PER_SYMBOL > 0)
            and not (form == "8-K" and MAX_8K_PER_SYMBOL > 0)
        ):
            continue

        if form == "6-K":
            if count_6k >= MAX_6K_PER_SYMBOL:
                continue
            count_6k += 1
        if form == "8-K":
            if count_8k >= MAX_8K_PER_SYMBOL:
                continue
            count_8k += 1

        acc = (accs[i] or "").strip()
        dt = _safe_fromiso((filed[i] or "") + "T00:00:00+00:00")
        prim = primary[i] if i < len(primary) else None

        out.append(FilingRef(form=form, accession_no=acc, filed_at=dt, primary_document=prim))
        if len(out) >= MAX_FILINGS_PER_SYMBOL:
            break

    return out


def _parse_filing_arrays(
    block: dict,
    *,
    forms: set[str] | None = None,
    since: datetime | None = None,
) -> list[FilingRef]:
    """Parse SEC's parallel filing arrays into FilingRefs.

    Handles BOTH shapes, which are identical field-wise:
      - the `filings.recent` block of CIK##########.json
      - a paginated `filings.files[]` shard (arrays live at the shard's TOP level)
    No MAX_FILINGS_PER_SYMBOL cap here — that cap is what limits the live loader to
    the latest 1-2 filings; the deep path deliberately takes everything.
    """
    want = forms or FORM_TYPES
    f_forms = block.get("form") or []
    accs = block.get("accessionNumber") or []
    filed = block.get("filingDate") or []
    primary = block.get("primaryDocument") or []
    out: list[FilingRef] = []
    for i in range(min(len(f_forms), len(accs), len(filed))):
        form = (f_forms[i] or "").strip().upper()
        if form not in want:
            continue
        dt = _safe_fromiso((filed[i] or "") + "T00:00:00+00:00")
        if since is not None and dt is not None and dt < since:
            continue
        acc = (accs[i] or "").strip()
        if not acc:
            continue
        out.append(FilingRef(
            form=form,
            accession_no=acc,
            filed_at=dt,
            primary_document=(primary[i] if i < len(primary) else None),
        ))
    return out


def _fetch_all_filings(
    symbol: str,
    *,
    forms: set[str] | None = None,
    since: datetime | None = None,
    max_total: int | None = None,
) -> list[FilingRef]:
    """DEEP history: walk the FULL SEC submissions record, not just the latest 1-2.

    `_fetch_recent_filings` reads only `filings.recent` AND breaks at
    MAX_FILINGS_PER_SYMBOL (=2) — the structural reason parsed Item 1A/MD&A sections
    only reach ~2025. This reads `filings.recent` (up to 1,000 filings, which alone is
    deep history for most issuers) PLUS every paginated `filings.files[]` shard
    (`data.sec.gov/submissions/<name>.json`) for prolific filers whose `recent` window
    is short. Returns filed-date-DESCENDING FilingRefs.

    Additive + research-scoped: the live loader path is untouched.
    """
    cik = ticker_to_cik(symbol)
    if not cik:
        return []
    data = _sec_get_json(SUBMISSIONS_URL.format(cik=cik), timeout=60)
    fil = ((data or {}).get("filings") or {})
    out = _parse_filing_arrays(fil.get("recent") or {}, forms=forms, since=since)

    for shard in (fil.get("files") or []):
        if max_total is not None and len(out) >= max_total:
            break
        name = (shard or {}).get("name")
        if not name:
            continue
        # Skip a shard entirely when its whole window predates `since`.
        if since is not None:
            to_dt = _safe_fromiso(str((shard or {}).get("filingTo") or "") + "T00:00:00+00:00")
            if to_dt is not None and to_dt < since:
                continue
        try:
            sh = _sec_get_json(f"https://data.sec.gov/submissions/{name}", timeout=60)
        except SecBlockedError:
            raise
        except Exception as e:
            log.warning("deep filings: shard %s failed for %s: %s", name, symbol, e)
            continue
        out.extend(_parse_filing_arrays(sh or {}, forms=forms, since=since))

    out.sort(key=lambda f: (f.filed_at is None, f.filed_at), reverse=True)
    if max_total is not None:
        out = out[:max_total]
    return out


def _get_ingested_accessions_for_symbol(symbol: str) -> set[str]:
    """
    Strict net-new filter:
    skip filing accessions already ingested in any past run (docs or facts).
    """
    sym = (symbol or "").upper().strip()
    if not sym:
        return set()
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT DISTINCT UPPER(TRIM(COALESCE(metadata_json->>'accession_no', ''))) AS accn
                FROM company_docs
                WHERE UPPER(TRIM(symbol)) = :sym
                  AND COALESCE(metadata_json->>'accession_no', '') <> ''
                UNION
                SELECT DISTINCT UPPER(TRIM(COALESCE(accn, ''))) AS accn
                FROM company_facts
                WHERE UPPER(TRIM(symbol)) = :sym
                  AND COALESCE(accn, '') <> ''
                """
            ),
            {"sym": sym},
        ).mappings().all()
    out: set[str] = set()
    for r in rows:
        a = str(r.get("accn") or "").upper().strip()
        if a:
            out.add(a)
    return out


def _build_filing_url(symbol: str, accession_no: str, primary_doc: str | None) -> str | None:
    cik = ticker_to_cik(symbol)
    if not cik:
        return None
    acc_nodash = accession_no.replace("-", "")
    if not primary_doc:
        return f"{ARCHIVES_BASE}/{int(cik)}/{acc_nodash}/index.html"
    return f"{ARCHIVES_BASE}/{int(cik)}/{acc_nodash}/{primary_doc}"


def _build_accession_index_json_url(symbol: str, accession_no: str) -> str | None:
    cik = ticker_to_cik(symbol)
    if not cik:
        return None
    acc_nodash = accession_no.replace("-", "")
    return f"{ARCHIVES_BASE}/{int(cik)}/{acc_nodash}/index.json"


def _build_accession_index_html_url(symbol: str, accession_no: str) -> str | None:
    cik = ticker_to_cik(symbol)
    if not cik:
        return None
    acc_nodash = accession_no.replace("-", "")
    return f"{ARCHIVES_BASE}/{int(cik)}/{acc_nodash}/index.html"

def _is_probably_ixbrl(html: str) -> bool:
    h = (html or "")[:200_000].lower()  # sample only
    return ("ix:" in h or "inline xbrl" in h or "ixbrl" in h or "<ix:" in h)

def _try_fetch_filing_html_with_fallback(symbol: str, filing: FilingRef) -> tuple[str, str]:
    primary_url = _build_filing_url(symbol, filing.accession_no, filing.primary_document)
    if not primary_url:
        raise RuntimeError("Unable to build filing URL")

    try:
        html = _sec_get_text(primary_url, timeout=60)
        if DOCLOADER_SKIP_IXBRL and _is_probably_ixbrl(html):
            raise RuntimeError("Primary doc looks like ixbrl; using index.json fallback")
        return (html, primary_url)
    except SecBlockedError:
        # Preserve SEC cooldown semantics; do not trigger fallback SEC calls while blocked.
        raise
    except Exception:
        idx_json = _build_accession_index_json_url(symbol, filing.accession_no)
        if idx_json:
            try:
                j = _sec_get_json(idx_json, timeout=45)
                items = (((j or {}).get("directory") or {}).get("item") or [])

                best_htm: str | None = None
                best_htm_score = -10_000
                fallback_txt: str | None = None

                for it in items:
                    name = (it or {}).get("name")
                    if not name:
                        continue
                    lname = str(name).lower()

                    if "index" in lname and (lname.endswith(".htm") or lname.endswith(".html")):
                        continue

                    if lname.endswith(".txt") and fallback_txt is None:
                        fallback_txt = name

                    if lname.endswith(".htm") or lname.endswith(".html"):
                        score = 0
                        if filing.primary_document and lname == str(filing.primary_document).lower():
                            score += 1000
                        if "ixbrl" in lname or "inline" in lname:
                            score -= 400
                        if "xbrl" in lname or lname.endswith(".xml") or "/xbrl/" in lname:
                            score -= 500
                        for bad in ("cal", "def", "lab", "pre", "sch", "sd", "xsd"):
                            if f"_{bad}" in lname or f"-{bad}" in lname or f".{bad}." in lname:
                                score -= 200
                        for good in ("10k", "10-k", "10q", "10-q", "20f", "20-f", "form", "report", "main", "filing"):
                            if good in lname:
                                score += 120
                        if lname.endswith(".htm"):
                            score += 10
                        if score > best_htm_score:
                            best_htm_score = score
                            best_htm = name

                cik = ticker_to_cik(symbol)
                if not cik:
                    raise RuntimeError("Unable to resolve CIK for symbol")

                acc_nodash = filing.accession_no.replace("-", "")

                if best_htm:
                    url = f"{ARCHIVES_BASE}/{int(cik)}/{acc_nodash}/{best_htm}"
                    return (_sec_get_text(url, timeout=60), url)

                if fallback_txt:
                    url = f"{ARCHIVES_BASE}/{int(cik)}/{acc_nodash}/{fallback_txt}"
                    return (_sec_get_text(url, timeout=60), url)

            except SecBlockedError:
                raise
            except Exception:
                pass

        idx_html = _build_accession_index_html_url(symbol, filing.accession_no)
        if idx_html:
            return (_sec_get_text(idx_html, timeout=60), idx_html)

        raise


# -------------------------
# Facts channel (SEC Company Facts → company_facts)
# -------------------------
@dataclass
class FactRow:
    symbol: str
    cik10: str
    taxonomy: str
    concept: str
    label: str | None
    unit: str
    value: float | None
    period_end: datetime | None
    fy: int | None
    fp: str | None
    form: str | None
    filed: datetime | None
    accn: str | None
    frame: str | None
    source: str
    source_url: str
    fact_hash: str
    target_run_ts: datetime
    ingest_version: str
    metadata_json: dict[str, Any]


def _fetch_companyfacts(symbol: str) -> Any:
    """
    Fetch SEC XBRL Company Facts JSON and cache for duration of the run.
    """
    sym = (symbol or "").upper().strip()
    cached = _companyfacts_cache_get(sym)
    if cached is not _COMPANYFACTS_CACHE_MISS:
        return cached

    cik10 = ticker_to_cik(sym)
    if not cik10:
        _COMPANYFACTS_404_SYMBOLS.discard(sym)
        _companyfacts_cache_set(sym, None)
        return None

    url = COMPANYFACTS_URL.format(cik=cik10)
    try:
        data = _sec_get_json(url, timeout=60)
        _COMPANYFACTS_404_SYMBOLS.discard(sym)
    except requests.HTTPError as e:
        code = int(getattr(getattr(e, "response", None), "status_code", 0) or 0)
        # Many ETFs/funds do not expose companyfacts payloads. Treat as no-data, not a run error.
        if code == 404:
            log.info("SEC companyfacts missing symbol=%s cik=%s status=404", sym, cik10)
            _COMPANYFACTS_404_SYMBOLS.add(sym)
            data = None
        else:
            raise
    _companyfacts_cache_set(sym, data)
    return data


def _iter_companyfacts_rows(cf: Any) -> list[dict[str, Any]]:
    """
    Flatten SEC companyfacts JSON into dict rows:
    {taxonomy, concept, label, unit, val, start, end, fy, fp, form, filed,
     accn, frame, dimensions}
    """
    if not isinstance(cf, dict):
        return []
    facts = cf.get("facts")
    if not isinstance(facts, dict):
        return []

    out: list[dict[str, Any]] = []
    for taxonomy, tax_obj in facts.items():
        if not isinstance(tax_obj, dict):
            continue
        for concept, concept_obj in tax_obj.items():
            if not isinstance(concept_obj, dict):
                continue
            label = concept_obj.get("label")
            units = concept_obj.get("units")
            if not isinstance(units, dict):
                continue
            for unit, unit_rows in units.items():
                if not isinstance(unit_rows, list):
                    continue
                for r in unit_rows:
                    if not isinstance(r, dict):
                        continue
                    out.append(
                        {
                            "taxonomy": str(taxonomy),
                            "concept": str(concept),
                            "label": str(label) if label is not None else None,
                            "unit": str(unit),
                            "val": r.get("val"),
                            "start": r.get("start"),
                            "end": r.get("end"),
                            "fy": r.get("fy"),
                            "fp": r.get("fp"),
                            "form": r.get("form"),
                            "filed": r.get("filed"),
                            "accn": r.get("accn"),
                            "frame": r.get("frame"),
                            # Company Facts normally omits dimensions. Preserve
                            # them when a compatible archive/provider supplies
                            # either common representation; absence remains
                            # explicit rather than inferred from frame.
                            "dimensions": r.get("dimensions", r.get("segment")),
                        }
                    )
    return out


def _as_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        # sometimes val can be int/float/str
        return float(v)
    except Exception:
        return None


def _extract_fact_rows_from_companyfacts_payload(
    *,
    symbol: str,
    cik10: str,
    cf: Any,
    target_run_ts: datetime,
    source: str,
    source_url: str,
    years_back: int | None = None,
    max_rows_per_symbol: int | None = None,
    concepts_allow: set[str] | None = None,
    forms_allow: set[str] | None = None,
    require_accession: bool | None = None,
    as_of: datetime | None = None,
    preserve_context_identity: bool = False,
) -> list[FactRow]:
    if not isinstance(cf, dict):
        return []

    effective_years_back = FACTS_YEARS_BACK if years_back is None else int(years_back)
    effective_max_rows = FACTS_MAX_ROWS_PER_SYMBOL if max_rows_per_symbol is None else int(max_rows_per_symbol)
    effective_concepts = FACTS_CONCEPTS_ALLOW if concepts_allow is None else set(concepts_allow)
    effective_forms = FACTS_FORMS if forms_allow is None else {str(value).upper() for value in forms_allow}
    effective_require_accession = FACTS_REQUIRE_ACCN if require_accession is None else bool(require_accession)
    effective_as_of = as_of or _now_utc()
    cutoff = effective_as_of - timedelta(days=365 * max(1, effective_years_back))
    rows = _iter_companyfacts_rows(cf)

    filtered: list[dict[str, Any]] = []
    for r in rows:
        concept = r.get("concept")
        if not concept:
            continue
        if effective_concepts and str(concept) not in effective_concepts:
            continue

        accn = r.get("accn")
        if effective_require_accession and not accn:
            continue

        form = (r.get("form") or None)
        if effective_forms and form and str(form).upper() not in effective_forms:
            continue

        filed_dt = _safe_date(r.get("filed"))
        end_dt = _safe_date(r.get("end"))
        if end_dt and end_dt < cutoff:
            continue
        if end_dt and end_dt > effective_as_of:
            continue
        if filed_dt and filed_dt > effective_as_of:
            continue
        filtered.append(r)

    def sort_key(rr: dict[str, Any]):
        end_dt = _safe_date(rr.get("end"))
        filed_dt = _safe_date(rr.get("filed"))
        return (
            end_dt.timestamp() if end_dt else 0.0,
            filed_dt.timestamp() if filed_dt else 0.0,
        )

    filtered.sort(key=sort_key, reverse=True)

    sym = (symbol or "").upper().strip()
    out: list[FactRow] = []
    for r in filtered[: max(0, effective_max_rows)]:
        start_dt = _safe_date(r.get("start"))
        end_dt = _safe_date(r.get("end"))
        filed_dt = _safe_date(r.get("filed"))
        concept = str(r.get("concept"))
        unit = str(r.get("unit") or "pure")
        accn = str(r.get("accn")) if r.get("accn") else None
        val = _as_float(r.get("val"))
        fy = None
        try:
            fy = int(r.get("fy")) if r.get("fy") is not None else None
        except Exception:
            fy = None
        fp = str(r.get("fp")) if r.get("fp") is not None else None
        form = str(r.get("form")) if r.get("form") is not None else None
        taxonomy = str(r.get("taxonomy") or "")
        label = r.get("label")
        context_payload = {
            "start": start_dt.date().isoformat() if start_dt else None,
            "end": end_dt.date().isoformat() if end_dt else None,
            "fp": fp,
            "frame": r.get("frame"),
            "dimensions": r.get("dimensions"),
            "accession": accn,
            "filed": filed_dt.date().isoformat() if filed_dt else None,
            "form": form,
        }
        context_identity = (
            hashlib.sha256(
                json.dumps(context_payload, sort_keys=True, separators=(",", ":"), default=str).encode()
            ).hexdigest()
            if preserve_context_identity else None
        )

        fact_hash = _hash_fact(
            sym,
            concept,
            unit,
            (end_dt.date().isoformat() if end_dt else ""),
            accn,
            val,
            target_run_ts,
            DOCLOADER_INGEST_VERSION,
            context_identity,
        )

        md = {
            "embedding_status": "na",
            "ingest_version": DOCLOADER_INGEST_VERSION,
            "ingested_by": "docloader_facts_bulk_v1" if source == "SEC_BULK" else "docloader_facts_v2",
            "raw": context_payload,
            "context_identity_sha256": context_identity,
            "context_completeness": {
                "duration_start_preserved": start_dt is not None,
                "duration_end_preserved": end_dt is not None,
                "dimensions_preserved": r.get("dimensions") is not None,
                "amendment_identity_preserved": bool(accn and filed_dt and form),
            },
        }

        out.append(
            FactRow(
                symbol=sym,
                cik10=str(cik10).zfill(10),
                taxonomy=taxonomy,
                concept=concept,
                label=str(label) if label is not None else None,
                unit=unit,
                value=val,
                period_end=end_dt,
                fy=fy,
                fp=fp,
                form=form,
                filed=filed_dt,
                accn=accn,
                frame=str(r.get("frame")) if r.get("frame") is not None else None,
                source=source,
                source_url=source_url,
                fact_hash=fact_hash,
                target_run_ts=target_run_ts,
                ingest_version=DOCLOADER_INGEST_VERSION,
                metadata_json=md,
            )
        )
    return out


def _extract_fact_rows_for_symbol(symbol: str, *, target_run_ts: datetime) -> list[FactRow]:
    """
    Convert SEC companyfacts → FactRow list with filters:
      - years_back
      - optional allowlist of concepts
      - optional require accn
      - optional filter by form
      - cap max rows
    """
    sym = (symbol or "").upper().strip()
    cik10 = ticker_to_cik(sym)
    if not cik10:
        return []

    cf = _fetch_companyfacts(sym)
    if not cf:
        return []

    src_url = COMPANYFACTS_URL.format(cik=cik10)
    return _extract_fact_rows_from_companyfacts_payload(
        symbol=sym,
        cik10=cik10,
        cf=cf,
        target_run_ts=target_run_ts,
        source="SEC",
        source_url=src_url,
    )


def insert_company_facts(
    *,
    facts: list[FactRow],
) -> tuple[int, int]:
    """
    Insert facts in batch.
    Returns (inserted, duplicates_skipped).
    """
    if not facts:
        return (0, 0)

    inserted = 0
    dup = 0

    # Chunk inserts to avoid huge SQL payloads / oversized transactions.
    chunk_size = max(25, min(int(FACTS_INSERT_CHUNK_SIZE or 120), 1000))
    for i in range(0, len(facts), chunk_size):
        batch = facts[i : i + chunk_size]
        params_list = []
        for f in batch:
            params_list.append(
                {
                    "symbol": f.symbol,
                    "cik": f.cik10,
                    "taxonomy": f.taxonomy,
                    "concept": f.concept,
                    "label": f.label,
                    "unit": f.unit,
                    "value": f.value,
                    "period_end": f.period_end,
                    "fy": f.fy,
                    "fp": f.fp,
                    "form": f.form,
                    "filed": f.filed,
                    "accn": f.accn,
                    "frame": f.frame,
                    "source": f.source,
                    "source_url": f.source_url,
                    "fact_hash": f.fact_hash,
                    "target_run_ts": f.target_run_ts,
                    "ingest_version": f.ingest_version,
                    "metadata_json": json.dumps(f.metadata_json, default=str),
                }
            )

        with get_engine().begin() as conn:
            res = conn.execute(
                text(
                    """
                    INSERT INTO company_facts (
                      symbol, cik, taxonomy, concept, label,
                      unit, value, period_end,
                      fy, fp, form, filed, accn, frame,
                      source, source_url,
                      fact_hash, target_run_ts, ingest_version,
                      metadata_json, ingested_at
                    )
                    SELECT
                      x.symbol, x.cik, x.taxonomy, x.concept, x.label,
                      x.unit, x.value, x.period_end,
                      x.fy, x.fp, x.form, x.filed, x.accn, x.frame,
                      x.source, x.source_url,
                      x.fact_hash, x.target_run_ts, x.ingest_version,
                      CAST(x.metadata_json AS jsonb), now()
                    FROM json_to_recordset(CAST(:rows AS json)) AS x(
                      symbol text, cik text, taxonomy text, concept text, label text,
                      unit text, value double precision, period_end timestamptz,
                      fy int, fp text, form text, filed timestamptz, accn text, frame text,
                      source text, source_url text,
                      fact_hash text, target_run_ts timestamptz, ingest_version text,
                      metadata_json text
                    )
                    ON CONFLICT (fact_hash) DO NOTHING
                    """
                ),
                {"rows": json.dumps(params_list, default=str)},
            )
            # rowcount is number inserted for this statement
            c = int(getattr(res, "rowcount", 0) or 0)
            inserted += c
            dup += max(0, len(batch) - c)
            try:
                _upsert_company_facts_canonical(batch)
            except Exception:
                log.warning("Canonical facts upsert failed for batch symbols=%s", sorted({f.symbol for f in batch}), exc_info=True)

    return (inserted, dup)


def _upsert_company_facts_canonical(batch: list[FactRow]) -> None:
    if not batch:
        return
    if not _company_facts_canonical_available():
        return
    params_list: list[dict[str, Any]] = []
    now_ts = _now_utc()
    for f in batch:
        pe = f.period_end.date().isoformat() if isinstance(f.period_end, datetime) else ""
        canonical_hash = _hash_fact_canonical(
            f.symbol,
            f.concept,
            f.unit,
            pe,
            f.fy,
            f.fp,
            f.form,
            f.target_run_ts,
            f.metadata_json.get("context_identity_sha256") if isinstance(f.metadata_json, dict) else None,
        )
        params_list.append(
            {
                "canonical_hash": canonical_hash,
                "symbol": f.symbol,
                "target_run_ts": f.target_run_ts,
                "concept": f.concept,
                "label": f.label,
                "unit": f.unit,
                "value": f.value,
                "period_end": f.period_end,
                "fy": f.fy,
                "fp": f.fp,
                "form": f.form,
                "filed": f.filed,
                "accn": f.accn,
                "frame": f.frame,
                "source": f.source,
                "source_url": f.source_url,
                "ingest_version": f.ingest_version,
                "metadata_json": json.dumps(f.metadata_json, default=str),
                "updated_at": now_ts,
            }
        )

    stmt = text(
        """
        INSERT INTO company_facts_canonical (
          canonical_hash,
          symbol,
          target_run_ts,
          concept,
          label,
          unit,
          value,
          period_end,
          fy,
          fp,
          form,
          filed,
          accn,
          frame,
          source,
          source_url,
          ingest_version,
          metadata_json,
          updated_at
        )
        VALUES (
          :canonical_hash,
          :symbol,
          :target_run_ts,
          :concept,
          :label,
          :unit,
          :value,
          :period_end,
          :fy,
          :fp,
          :form,
          :filed,
          :accn,
          :frame,
          :source,
          :source_url,
          :ingest_version,
          :metadata_json,
          :updated_at
        )
        ON CONFLICT (canonical_hash) DO UPDATE SET
          label = EXCLUDED.label,
          value = CASE
            WHEN company_facts_canonical.filed IS NULL THEN EXCLUDED.value
            WHEN EXCLUDED.filed IS NULL THEN company_facts_canonical.value
            WHEN EXCLUDED.filed >= company_facts_canonical.filed THEN EXCLUDED.value
            ELSE company_facts_canonical.value
          END,
          filed = CASE
            WHEN company_facts_canonical.filed IS NULL THEN EXCLUDED.filed
            WHEN EXCLUDED.filed IS NULL THEN company_facts_canonical.filed
            WHEN EXCLUDED.filed >= company_facts_canonical.filed THEN EXCLUDED.filed
            ELSE company_facts_canonical.filed
          END,
          accn = CASE
            WHEN company_facts_canonical.filed IS NULL THEN EXCLUDED.accn
            WHEN EXCLUDED.filed IS NULL THEN company_facts_canonical.accn
            WHEN EXCLUDED.filed >= company_facts_canonical.filed THEN EXCLUDED.accn
            ELSE company_facts_canonical.accn
          END,
          frame = CASE
            WHEN company_facts_canonical.filed IS NULL THEN EXCLUDED.frame
            WHEN EXCLUDED.filed IS NULL THEN company_facts_canonical.frame
            WHEN EXCLUDED.filed >= company_facts_canonical.filed THEN EXCLUDED.frame
            ELSE company_facts_canonical.frame
          END,
          source = CASE
            WHEN company_facts_canonical.filed IS NULL THEN EXCLUDED.source
            WHEN EXCLUDED.filed IS NULL THEN company_facts_canonical.source
            WHEN EXCLUDED.filed >= company_facts_canonical.filed THEN EXCLUDED.source
            ELSE company_facts_canonical.source
          END,
          source_url = CASE
            WHEN company_facts_canonical.filed IS NULL THEN EXCLUDED.source_url
            WHEN EXCLUDED.filed IS NULL THEN company_facts_canonical.source_url
            WHEN EXCLUDED.filed >= company_facts_canonical.filed THEN EXCLUDED.source_url
            ELSE company_facts_canonical.source_url
          END,
          ingest_version = CASE
            WHEN company_facts_canonical.filed IS NULL THEN EXCLUDED.ingest_version
            WHEN EXCLUDED.filed IS NULL THEN company_facts_canonical.ingest_version
            WHEN EXCLUDED.filed >= company_facts_canonical.filed THEN EXCLUDED.ingest_version
            ELSE company_facts_canonical.ingest_version
          END,
          metadata_json = CASE
            WHEN company_facts_canonical.filed IS NULL THEN EXCLUDED.metadata_json
            WHEN EXCLUDED.filed IS NULL THEN company_facts_canonical.metadata_json
            WHEN EXCLUDED.filed >= company_facts_canonical.filed THEN EXCLUDED.metadata_json
            ELSE company_facts_canonical.metadata_json
          END,
          updated_at = EXCLUDED.updated_at
        """
    )

    def _exec_rows(rows: list[dict[str, Any]]) -> None:
        with get_engine().begin() as conn:
            conn.execute(stmt, rows)

    base_chunk = max(20, min(int(FACTS_CANONICAL_UPSERT_CHUNK_SIZE or 80), 500))
    for i in range(0, len(params_list), base_chunk):
        chunk = params_list[i : i + base_chunk]
        try:
            _exec_rows(chunk)
        except OperationalError:
            # Retry once by splitting to smaller chunks to reduce transaction pressure.
            if len(chunk) <= 20:
                raise
            mid = len(chunk) // 2
            _exec_rows(chunk[:mid])
            _exec_rows(chunk[mid:])


# -------------------------
# DB helpers (coverage + screener top list)
# -------------------------
def get_doc_coverage_top_screener(limit: int = 50, region: str | None = None) -> dict[str, Any]:
    """
    Coverage for the latest screener run:
    - Prefer latest completed screener_runs row
    - Fallback to MAX(run_ts) in screen_results
    Returns a UI-friendly shape with per-symbol rows + summary pct in 0..1.
    """
    limit = int(limit or 50)

    has_run_region = _table_has_column("screener_runs", "region")
    has_res_region = _table_has_column("screen_results", "region")
    with get_engine().connect() as conn:
        sql = """
            SELECT run_ts
            FROM screener_runs
            WHERE status='complete'
        """
        params: dict[str, Any] = {}
        if region and has_run_region:
            sql += " AND region = :region"
            params["region"] = region
        sql += " ORDER BY started_at DESC LIMIT 1"

        meta = conn.execute(text(sql), params).mappings().first()

        target_run_ts = meta["run_ts"] if meta and meta.get("run_ts") else None

        if not target_run_ts:
            fsql = "SELECT MAX(run_ts) AS run_ts FROM screen_results"
            fparams: dict[str, Any] = {}
            if region and has_res_region:
                fsql += " WHERE region = :region"
                fparams["region"] = region
            fallback = conn.execute(text(fsql), fparams).mappings().first()
            target_run_ts = fallback["run_ts"] if fallback and fallback.get("run_ts") else None

        if not target_run_ts:
            return {"ok": False, "error": "No screener run found (no screener_runs complete and no screen_results)."}

        region_filter = "AND region = :region" if region and has_res_region else ""
        top_rows = conn.execute(
            text(
                f"""
                SELECT symbol, MAX(name) AS name
                FROM screen_results
                WHERE run_ts = :rt
                  AND symbol IS NOT NULL AND symbol <> ''
                  {region_filter}
                GROUP BY symbol
                ORDER BY MAX(score_total) DESC
                LIMIT :lim
                """
            ),
            {"rt": target_run_ts, "lim": limit, "region": region},
        ).mappings().all()

        top_syms = [str(r["symbol"]).upper().strip() for r in top_rows if r.get("symbol")]
        top_name_map = {str(r["symbol"]).upper().strip(): r.get("name") for r in top_rows if r.get("symbol")}
        if not top_syms:
            return {
                "ok": True,
                "target_run_ts": target_run_ts,
                "limit": limit,
                "rows": [],
                "summary": {"symbols": 0, "with_docs": 0, "pct": 0.0},
            }

        coverage_rows = conn.execute(
            text(
                """
                SELECT
                  symbol,
                  COUNT(*) AS chunks,
                  MAX(published_at) AS latest_published_at,
                  ARRAY_AGG(DISTINCT doc_type) AS doc_types
                FROM company_docs
                WHERE target_run_ts = :t
                  AND symbol = ANY(:syms)
                GROUP BY symbol
                """
            ),
            {"t": target_run_ts, "syms": top_syms},
        ).mappings().all()

    coverage_map: dict[str, dict[str, Any]] = {}
    for r in coverage_rows:
        sym = str(r.get("symbol") or "").upper().strip()
        if not sym:
            continue
        coverage_map[sym] = dict(r)

    rows_out: list[dict[str, Any]] = []
    with_docs = 0
    for sym in top_syms:
        cr = coverage_map.get(sym)
        has_docs = bool(cr and (cr.get("chunks") or 0) > 0)
        if has_docs:
            with_docs += 1
        rows_out.append(
            {
                "symbol": sym,
                "name": top_name_map.get(sym),
                "chunks": int(cr.get("chunks") or 0) if cr else 0,
                "latest_published_at": cr.get("latest_published_at") if cr else None,
                "doc_types": [d for d in (cr.get("doc_types") or []) if d] if cr else [],
                "has_docs": has_docs,
            }
        )

    total = len(top_syms)
    pct = (with_docs / total) if total else 0.0

    return {
        "ok": True,
        "target_run_ts": target_run_ts,
        "limit": limit,
        "rows": rows_out,
        "summary": {"symbols": total, "with_docs": with_docs, "pct": round(pct, 4)},
    }


def _discovery_region_filter_sql(region: str | None) -> str:
    """
    screen_universe currently has no explicit region column.
    We infer region from country (preferred) and symbol suffix fallback.
    """
    has_country = _table_has_column("screen_universe", "country")
    r = (region or "us").strip().lower()

    if r == "india":
        if has_country:
            return "AND (UPPER(COALESCE(country, '')) = 'INDIA' OR UPPER(symbol) LIKE '%.NS')"
        return "AND UPPER(symbol) LIKE '%.NS'"

    # Default to US
    if has_country:
        return (
            "AND (UPPER(COALESCE(country, '')) = 'UNITED STATES' "
            "OR ((country IS NULL OR country = '') AND UPPER(symbol) NOT LIKE '%.NS'))"
        )
    return "AND UPPER(symbol) NOT LIKE '%.NS'"


def _get_latest_discovery_run_ts(region: str | None = None) -> datetime | None:
    has_run_ts = _table_has_column("screen_universe", "run_ts")
    if not has_run_ts:
        return None

    region_filter = _discovery_region_filter_sql(region)
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                f"""
                SELECT MAX(run_ts) AS run_ts
                FROM screen_universe
                WHERE symbol IS NOT NULL AND symbol <> ''
                {region_filter}
                """
            )
        ).mappings().first()
    return row["run_ts"] if row and row.get("run_ts") else None


def _count_discovery_symbols_for_run(target_run_ts: datetime | None, region: str | None = None) -> int:
    has_run_ts = _table_has_column("screen_universe", "run_ts")
    region_filter = _discovery_region_filter_sql(region)
    run_filter = "AND run_ts = :rt" if (has_run_ts and target_run_ts is not None) else ""
    sql = text(
        f"""
        SELECT COUNT(DISTINCT symbol) AS cnt
        FROM screen_universe
        WHERE symbol IS NOT NULL AND symbol <> ''
        {region_filter}
        {run_filter}
        """
    )
    with get_engine().connect() as conn:
        row = conn.execute(sql, {"rt": target_run_ts}).mappings().first()
    return int((row or {}).get("cnt") or 0)


def _get_discovery_symbols_for_run(
    target_run_ts: datetime | None,
    limit: int,
    region: str | None = None,
) -> list[dict[str, Any]]:
    has_run_ts = _table_has_column("screen_universe", "run_ts")
    has_name = _table_has_column("screen_universe", "name")
    has_dv = _table_has_column("screen_universe", "dollar_vol_90d")
    has_mc = _table_has_column("screen_universe", "market_cap")

    name_expr = "MAX(name) AS name" if has_name else "NULL AS name"
    region_filter = _discovery_region_filter_sql(region)
    run_filter = "AND run_ts = :rt" if (has_run_ts and target_run_ts is not None) else ""

    order_parts: list[str] = []
    if has_dv:
        order_parts.append("MAX(dollar_vol_90d) DESC NULLS LAST")
    if has_mc:
        order_parts.append("MAX(market_cap) DESC NULLS LAST")
    order_parts.append("symbol ASC")
    order_by = ", ".join(order_parts)

    sql = text(
        f"""
        SELECT symbol, {name_expr}
        FROM screen_universe
        WHERE symbol IS NOT NULL AND symbol <> ''
        {region_filter}
        {run_filter}
        GROUP BY symbol
        ORDER BY {order_by}
        LIMIT :lim
        """
    )
    with get_engine().connect() as conn:
        rows = conn.execute(
            sql,
            {"rt": target_run_ts, "lim": int(limit)},
        ).mappings().all()
    return [dict(r) for r in rows]


def _doc_ingestion_state_available() -> bool:
    global _DOC_INGESTION_STATE_AVAILABLE
    if _DOC_INGESTION_STATE_AVAILABLE is not None:
        return _DOC_INGESTION_STATE_AVAILABLE
    try:
        _DOC_INGESTION_STATE_AVAILABLE = bool(has_table("doc_ingestion_state"))
    except Exception:
        _DOC_INGESTION_STATE_AVAILABLE = False
    return _DOC_INGESTION_STATE_AVAILABLE


def _doc_non_filer_state_available() -> bool:
    global _DOC_NON_FILER_STATE_AVAILABLE
    if _DOC_NON_FILER_STATE_AVAILABLE is not None:
        return _DOC_NON_FILER_STATE_AVAILABLE
    try:
        _DOC_NON_FILER_STATE_AVAILABLE = bool(has_table("doc_non_filer_state"))
    except Exception:
        _DOC_NON_FILER_STATE_AVAILABLE = False
    return _DOC_NON_FILER_STATE_AVAILABLE


def _company_facts_canonical_available() -> bool:
    global _COMPANY_FACTS_CANONICAL_AVAILABLE
    if _COMPANY_FACTS_CANONICAL_AVAILABLE is not None:
        return _COMPANY_FACTS_CANONICAL_AVAILABLE
    try:
        _COMPANY_FACTS_CANONICAL_AVAILABLE = bool(has_table("company_facts_canonical"))
    except Exception:
        _COMPANY_FACTS_CANONICAL_AVAILABLE = False
    return _COMPANY_FACTS_CANONICAL_AVAILABLE


def _load_active_non_filer_state(symbols: list[str], region: str | None, *, as_of: datetime | None = None) -> dict[str, dict[str, Any]]:
    if not _doc_non_filer_state_available():
        return {}
    syms = sorted({(s or "").upper().strip() for s in symbols if (s or "").strip()})
    if not syms:
        return {}
    now_dt = as_of or _now_utc()
    r = (region or "us").strip().lower()
    eng = get_engine()
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            ph = []
            params: dict[str, Any] = {"region": r, "now_dt": now_dt}
            for i, sym in enumerate(syms):
                k = f"s{i}"
                ph.append(f":{k}")
                params[k] = sym
            rows = conn.execute(
                text(
                    f"""
                    SELECT symbol, reason, source, confidence, expires_at, metadata_json, updated_at
                    FROM doc_non_filer_state
                    WHERE region = :region
                      AND symbol IN ({", ".join(ph)})
                      AND (expires_at IS NULL OR expires_at > :now_dt)
                    """
                ),
                params,
            ).mappings().all()
        else:
            rows = conn.execute(
                text(
                    """
                    SELECT symbol, reason, source, confidence, expires_at, metadata_json, updated_at
                    FROM doc_non_filer_state
                    WHERE region = :region
                      AND symbol = ANY(:syms)
                      AND (expires_at IS NULL OR expires_at > :now_dt)
                    """
                ),
                {"region": r, "syms": syms, "now_dt": now_dt},
            ).mappings().all()
    out: dict[str, dict[str, Any]] = {}
    for rr in rows:
        sym = str(rr.get("symbol") or "").upper().strip()
        if not sym:
            continue
        row = dict(rr)
        md_raw = row.get("metadata_json")
        if isinstance(md_raw, str) and md_raw.strip():
            try:
                row["metadata_json"] = json.loads(md_raw)
            except Exception:
                row["metadata_json"] = {}
        elif not isinstance(md_raw, dict):
            row["metadata_json"] = {}
        out[sym] = row
    return out


def _upsert_non_filer_state(
    *,
    symbol: str,
    region: str | None,
    reason: str,
    source: str,
    confidence: int = 80,
    ttl_hours: int | None = None,
    metadata_json: dict[str, Any] | None = None,
) -> None:
    if not _doc_non_filer_state_available():
        return
    sym = (symbol or "").upper().strip()
    if not sym:
        return
    now_ts = _now_utc()
    ttl = int(DOCLOADER_NON_FILER_TTL_HOURS if ttl_hours is None else ttl_hours)
    expires_at = None if ttl <= 0 else (now_ts + timedelta(hours=ttl))
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO doc_non_filer_state (
                    symbol,
                    region,
                    reason,
                    source,
                    confidence,
                    first_seen_at,
                    last_seen_at,
                    expires_at,
                    metadata_json,
                    updated_at
                )
                VALUES (
                    :symbol,
                    :region,
                    :reason,
                    :source,
                    :confidence,
                    :now_ts,
                    :now_ts,
                    :expires_at,
                    :metadata_json,
                    :now_ts
                )
                ON CONFLICT (symbol, region) DO UPDATE SET
                    reason = EXCLUDED.reason,
                    source = EXCLUDED.source,
                    confidence = EXCLUDED.confidence,
                    last_seen_at = EXCLUDED.last_seen_at,
                    expires_at = EXCLUDED.expires_at,
                    metadata_json = EXCLUDED.metadata_json,
                    updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "symbol": sym,
                "region": (region or "us").strip().lower(),
                "reason": (reason or "").strip() or None,
                "source": (source or "").strip() or None,
                "confidence": int(max(0, min(100, confidence))),
                "now_ts": now_ts,
                "expires_at": expires_at,
                "metadata_json": json.dumps(metadata_json or {}, default=str),
            },
        )


def _delete_non_filer_state(symbol: str, region: str | None) -> None:
    if not _doc_non_filer_state_available():
        return
    sym = (symbol or "").upper().strip()
    if not sym:
        return
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                DELETE FROM doc_non_filer_state
                WHERE symbol = :symbol
                  AND region = :region
                """
            ),
            {
                "symbol": sym,
                "region": (region or "us").strip().lower(),
            },
        )


def _name_looks_non_filer_fund_like(name: str | None) -> bool:
    txt = " ".join(str(name or "").strip().split())
    if not txt:
        return False
    return bool(_NON_FILER_NAME_HINT_RE.search(txt))


def _coerce_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    dt = _safe_fromiso(str(value))
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _latest_filing_probe(filings: list[FilingRef]) -> tuple[str | None, datetime | None]:
    if not filings:
        return (None, None)
    newest = max(
        filings,
        key=lambda f: (
            f.filed_at.timestamp() if isinstance(f.filed_at, datetime) else 0.0,
            (f.accession_no or ""),
        ),
    )
    acc = (newest.accession_no or "").upper().strip() or None
    return (acc, newest.filed_at)


def _load_doc_ingestion_state(symbols: list[str], region: str | None) -> dict[str, dict[str, Any]]:
    if not _doc_ingestion_state_available():
        return {}
    syms = sorted({(s or "").upper().strip() for s in symbols if (s or "").strip()})
    if not syms:
        return {}
    r = (region or "us").strip().lower()
    eng = get_engine()
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            ph = []
            params: dict[str, Any] = {"region": r}
            for i, sym in enumerate(syms):
                k = f"s{i}"
                ph.append(f":{k}")
                params[k] = sym
            rows = conn.execute(
                text(
                    f"""
                    SELECT symbol,
                           last_submission_accession,
                           last_submission_filed_at,
                           last_facts_filed_at,
                           last_facts_404_at,
                           last_probe_at,
                           last_ingest_at
                    FROM doc_ingestion_state
                    WHERE region = :region
                      AND symbol IN ({", ".join(ph)})
                    """
                ),
                params,
            ).mappings().all()
        else:
            rows = conn.execute(
                text(
                    """
                    SELECT symbol,
                           last_submission_accession,
                           last_submission_filed_at,
                           last_facts_filed_at,
                           last_facts_404_at,
                           last_probe_at,
                           last_ingest_at
                    FROM doc_ingestion_state
                    WHERE region = :region
                      AND symbol = ANY(:syms)
                    """
                ),
                {"region": r, "syms": syms},
            ).mappings().all()
    out: dict[str, dict[str, Any]] = {}
    for rr in rows:
        sym = str(rr.get("symbol") or "").upper().strip()
        if not sym:
            continue
        out[sym] = dict(rr)
    return out


def _upsert_doc_ingestion_state(
    *,
    symbol: str,
    region: str | None,
    last_submission_accession: str | None,
    last_submission_filed_at: datetime | None,
    last_facts_filed_at: datetime | None,
    last_facts_404_at: datetime | None,
    last_probe_at: datetime | None,
    last_ingest_at: datetime | None,
) -> None:
    if not _doc_ingestion_state_available():
        return
    sym = (symbol or "").upper().strip()
    if not sym:
        return
    now_ts = _now_utc()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO doc_ingestion_state (
                    symbol,
                    region,
                    last_submission_accession,
                    last_submission_filed_at,
                    last_facts_filed_at,
                    last_facts_404_at,
                    last_probe_at,
                    last_ingest_at,
                    updated_at
                )
                VALUES (
                    :symbol,
                    :region,
                    :last_submission_accession,
                    :last_submission_filed_at,
                    :last_facts_filed_at,
                    :last_facts_404_at,
                    :last_probe_at,
                    :last_ingest_at,
                    :updated_at
                )
                ON CONFLICT (symbol, region) DO UPDATE SET
                    last_submission_accession = EXCLUDED.last_submission_accession,
                    last_submission_filed_at = EXCLUDED.last_submission_filed_at,
                    last_facts_filed_at = EXCLUDED.last_facts_filed_at,
                    last_facts_404_at = EXCLUDED.last_facts_404_at,
                    last_probe_at = EXCLUDED.last_probe_at,
                    last_ingest_at = EXCLUDED.last_ingest_at,
                    updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "symbol": sym,
                "region": (region or "us").strip().lower(),
                "last_submission_accession": last_submission_accession,
                "last_submission_filed_at": last_submission_filed_at,
                "last_facts_filed_at": last_facts_filed_at,
                "last_facts_404_at": last_facts_404_at,
                "last_probe_at": last_probe_at,
                "last_ingest_at": last_ingest_at,
                "updated_at": now_ts,
            },
        )


def _get_symbols_already_with_docs_and_facts(target_run_ts: datetime, ingest_version: str | None) -> set[str]:
    """
    Resume is dual-channel aware: require BOTH narrative docs and facts to exist for the symbol.
    """
    if not ingest_version:
        ingest_version = None

    with get_engine().connect() as conn:
        if ingest_version:
            doc_syms = conn.execute(
                text(
                    """
                    SELECT DISTINCT symbol
                    FROM company_docs
                    WHERE target_run_ts = :t
                      AND (metadata_json->>'ingest_version') = :v
                    """
                ),
                {"t": target_run_ts, "v": ingest_version},
            ).mappings().all()

            fact_syms = conn.execute(
                text(
                    """
                    SELECT DISTINCT symbol
                    FROM company_facts
                    WHERE target_run_ts = :t
                      AND ingest_version = :v
                    """
                ),
                {"t": target_run_ts, "v": ingest_version},
            ).mappings().all()
        else:
            doc_syms = conn.execute(
                text("SELECT DISTINCT symbol FROM company_docs WHERE target_run_ts = :t"),
                {"t": target_run_ts},
            ).mappings().all()

            fact_syms = conn.execute(
                text("SELECT DISTINCT symbol FROM company_facts WHERE target_run_ts = :t"),
                {"t": target_run_ts},
            ).mappings().all()

    have_docs = {str(r["symbol"]).upper().strip() for r in doc_syms if r.get("symbol")}
    have_facts = {str(r["symbol"]).upper().strip() for r in fact_syms if r.get("symbol")}
    return have_docs.intersection(have_facts)


def _get_symbols_already_with_docs(target_run_ts: datetime, ingest_version: str | None) -> set[str]:
    if not ingest_version:
        ingest_version = None
    with get_engine().connect() as conn:
        if ingest_version:
            doc_syms = conn.execute(
                text(
                    """
                    SELECT DISTINCT symbol
                    FROM company_docs
                    WHERE target_run_ts = :t
                      AND (metadata_json->>'ingest_version') = :v
                    """
                ),
                {"t": target_run_ts, "v": ingest_version},
            ).mappings().all()
        else:
            doc_syms = conn.execute(
                text(
                    """
                    SELECT DISTINCT symbol
                    FROM company_docs
                    WHERE target_run_ts = :t
                    """
                ),
                {"t": target_run_ts},
            ).mappings().all()
    return {str(r["symbol"]).upper().strip() for r in doc_syms if r.get("symbol")}


def _safe_parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return None


def _parse_nse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.strip()
    for fmt in (
        "%d-%b-%Y",
        "%d-%b-%Y %H:%M:%S",
        "%d-%b-%Y %H:%M:%S %p",
        "%d-%m-%Y",
        "%d-%m-%Y %H:%M:%S",
        "%d-%m-%Y %H:%M:%S %p",
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S %p",
        "%d/%m/%Y",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M:%S %p",
    ):
        try:
            return datetime.strptime(v, fmt).replace(tzinfo=UTC)
        except Exception:
            continue
    return _safe_parse_datetime(v)


def _nse_norm_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (key or "").lower())


def _nse_get(item: dict[str, Any], *names: str) -> Any:
    if not item:
        return None
    key_map: dict[str, Any] = {}
    for k, v in item.items():
        nk = _nse_norm_key(str(k))
        if nk and nk not in key_map:
            key_map[nk] = v
    for name in names:
        nk = _nse_norm_key(name)
        if nk in key_map:
            return key_map[nk]
    return None


def _nse_extract_list(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("data", "items", "results", "rows"):
            val = data.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
    return []


def _nse_extract_xbrl_url(item: dict[str, Any]) -> str | None:
    def is_placeholder_url(url: str) -> bool:
        u = url.strip()
        if not u:
            return True
        if u in {"-", "/-"}:
            return True
        lower = u.lower()
        return lower.endswith("/-") or lower.endswith("/xbrl/-") or lower.endswith("xbrl/-")

    def looks_like_xbrl(value: str) -> bool:
        v = value.strip()
        if not v or v == "-":
            return False
        lower = v.lower()
        if "xbrl" in lower or "/xbrl/" in lower:
            return True
        if "integrated_filing" in lower or "integrated filing" in lower:
            return True
        if ".xml" in lower:
            return True
        return False

    def maybe_url(value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        v = value.strip()
        if not v or v == "-":
            return None
        if looks_like_xbrl(v):
            url = _nse_build_xbrl_url(v)
            if url and not is_placeholder_url(url):
                return url
        return None

    for key in (
        "xbrl",
        "xbrlFile",
        "xbrlUrl",
        "xbrl_link",
        "xbrlLink",
        "xbrlFilePath",
        "xbrlFileURL",
        "xbrlFileUrl",
        "xbrl_url",
        "xbrl_file",
    ):
        url = maybe_url(item.get(key))
        if url:
            return url

    for key in (
        "xbrlFileName",
        "xbrl_filename",
        "xbrlFileNm",
        "fileName",
        "filename",
        "file",
        "xbrlFileNmWeb",
        "xbrlFileNameWeb",
    ):
        url = maybe_url(item.get(key))
        if url:
            return url

    attachments = item.get("attachments") or item.get("attachment") or item.get("files") or item.get("documents")
    if isinstance(attachments, list):
        for a in attachments:
            if isinstance(a, dict):
                for k in ("url", "link", "href", "fileName", "file", "filename"):
                    url = maybe_url(a.get(k))
                    if url:
                        return url
                mime = (a.get("mimeType") or a.get("type") or "").lower()
                if "xbrl" in mime or "xml" in mime:
                    url = maybe_url(a.get("url") or a.get("link") or a.get("fileName"))
                    if url:
                        return url
            else:
                url = maybe_url(a)
                if url:
                    return url

    # Fallback: scan shallow string values for XML-like names (e.g., integrated filings)
    for v in item.values():
        if isinstance(v, str):
            url = maybe_url(v)
            if url:
                return url
        if isinstance(v, dict):
            for vv in v.values():
                url = maybe_url(vv)
                if url:
                    return url
        if isinstance(v, list):
            for vv in v:
                url = maybe_url(vv)
                if url:
                    return url
    return None


def _nse_build_xbrl_url(value: str) -> str:
    v = value.strip()
    if not v:
        return v
    if v in {"-", "/-"}:
        return ""
    if v.startswith("//"):
        return f"https:{v}"
    if v.startswith("http://") or v.startswith("https://"):
        return v
    lower = v.lower()
    if "corporate/xbrl/" in lower:
        return f"https://nsearchives.nseindia.com/{v.lstrip('/')}"
    if "corporate/ixbrl/" in lower:
        return f"https://nsearchives.nseindia.com/{v.lstrip('/')}"
    if v.startswith("/"):
        if "/corporate/ixbrl/" in lower:
            return f"https://nsearchives.nseindia.com/{v.lstrip('/')}"
        return urllib.parse.urljoin(NSE_XBRL_BASE, v.lstrip("/"))
    if v.endswith(".xml") or ".xml?" in lower:
        return f"{NSE_XBRL_BASE}{v.lstrip('/')}"
    if v.endswith(".html") or "ixbrl" in lower:
        return f"https://nsearchives.nseindia.com/corporate/ixbrl/{v.lstrip('/')}"
    return v


def _nse_pick_period(item: dict[str, Any]) -> tuple[str | None, datetime | None, datetime | None]:
    start = _parse_nse_date(
        item.get("fromDate")
        or item.get("startDate")
        or item.get("periodStart")
        or item.get("periodStartDate")
        or _nse_get(item, "period start date", "start date", "from date", "period start")
    )
    end = _parse_nse_date(
        item.get("toDate")
        or item.get("endDate")
        or item.get("periodEnd")
        or item.get("periodEndDate")
        or item.get("quarterEndDate")
        or _nse_get(
            item,
            "period end date",
            "end date",
            "to date",
            "period end",
            "quarter end date",
            "quarter end",
            "period ended",
            "period ended date",
            "quarter ended",
        )
    )
    period = item.get("period") or item.get("periodType") or item.get("resultType") or _nse_get(
        item,
        "period",
        "period type",
        "result type",
        "type of submission",
    )
    if isinstance(period, str):
        p = period.lower()
        if "annual" in p or "year" in p:
            return ("annual", start, end)
        if "quarter" in p or "q" in p:
            return ("quarterly", start, end)
    if start and end:
        days = (end - start).days
        if days >= 300:
            return ("annual", start, end)
        if days >= 60:
            return ("quarterly", start, end)
    return (None, start, end)


def _nse_select_results(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    annual: list[tuple[datetime, dict[str, Any]]] = []
    quarterly: list[tuple[datetime, dict[str, Any]]] = []
    for item in rows:
        kind, _, end = _nse_pick_period(item)
        if not end:
            continue
        if kind == "annual":
            annual.append((end, item))
        elif kind == "quarterly":
            quarterly.append((end, item))
    annual.sort(key=lambda x: x[0], reverse=True)
    quarterly.sort(key=lambda x: x[0], reverse=True)
    out = [it for _, it in annual[:2]] + [it for _, it in quarterly[:4]]
    if out:
        return out

    dated: list[tuple[datetime, dict[str, Any]]] = []
    for item in rows:
        d = _parse_nse_date(
            item.get("publishDate")
            or item.get("filed")
            or item.get("date")
            or _nse_get(
                item,
                "publish date",
                "filed",
                "filing date",
                "filed date",
                "submission date",
                "date of submission",
                "date",
            )
        )
        if d:
            dated.append((d, item))
    dated.sort(key=lambda x: x[0], reverse=True)
    return [it for _, it in dated[:6]]


def _nse_fetch_financial_results(symbol: str) -> list[dict[str, Any]]:
    sym = (symbol or "").strip().upper()
    if sym.endswith(".NS"):
        sym = sym[: -3]
    if not sym:
        return []
    for endpoint in NSE_FIN_RESULTS_ENDPOINTS:
        url = endpoint.format(symbol=sym)
        params = None
        if "corporates-financial-results" in url and "index=" not in url:
            params = {"symbol": sym, "index": NSE_INDEX}
        try:
            data = _nse_get_json(url, params=params)
        except Exception as e:
            log.warning("NSE fetch failed url=%s err=%s", url, e)
            continue
        rows = _nse_extract_list(data)
        if rows:
            return rows
    return []


def _nse_fetch_integrated_filings(
    symbol: str,
    *,
    target_run_ts: datetime | None,
) -> list[dict[str, Any]]:
    sym = (symbol or "").strip().upper()
    if sym.endswith(".NS"):
        sym = sym[: -3]
    if not sym or not NSE_INTEGRATED_FILINGS_ENDPOINT:
        return []

    def fetch_with_params(params: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            data = _nse_get_json(NSE_INTEGRATED_FILINGS_ENDPOINT, params=params)
        except Exception as e:
            log.warning("NSE integrated filings fetch failed url=%s err=%s", NSE_INTEGRATED_FILINGS_ENDPOINT, e)
            return []
        return _nse_extract_list(data)

    def _norm_header(h: str) -> str:
        return re.sub(r"[^a-z0-9]", "", (h or "").lower())

    def _find_symbol_key(headers: list[str]) -> str | None:
        for h in headers:
            if _norm_header(h) == "symbol":
                return h
        return None

    def fetch_csv_with_params(params: dict[str, Any], *, filter_symbol: str | None = None) -> list[dict[str, Any]]:
        try:
            content, _ctype = _nse_get_content_with_params(NSE_INTEGRATED_FILINGS_ENDPOINT, params=params)
        except Exception as e:
            log.warning("NSE integrated filings CSV fetch failed url=%s err=%s", NSE_INTEGRATED_FILINGS_ENDPOINT, e)
            return []
        if not content:
            return []
        text = content.decode("utf-8", errors="ignore").strip()
        if not text:
            return []
        lower = text[:200].lower()
        if lower.startswith("<!doctype html") or "<html" in lower or "access denied" in lower:
            return []
        reader = csv.reader(text.splitlines())
        rows = list(reader)
        if not rows:
            return []
        headers = [h.strip().lstrip("\ufeff") for h in rows[0]]
        sym_key = _find_symbol_key(headers) if filter_symbol else None
        out: list[dict[str, Any]] = []
        for row in rows[1:]:
            if not row:
                continue
            item: dict[str, Any] = {}
            for idx, h in enumerate(headers):
                if not h:
                    continue
                item[h] = row[idx] if idx < len(row) else ""
            if filter_symbol and sym_key:
                raw_sym = str(item.get(sym_key) or "").strip().upper()
                if raw_sym != filter_symbol:
                    continue
            if item:
                out.append(item)
        return out

    type_val = NSE_INTEGRATED_TYPE
    type_candidates: list[str] = []
    if type_val:
        type_candidates.append(type_val)
        norm = type_val.lower().replace(" ", "").replace("-", "")
        if "integratedfilingfinancials" in norm:
            type_candidates.append("Integrated Filing- Financials")
        if "integratedfilinggovernance" in norm:
            type_candidates.append("Integrated Filing- Governance")
    else:
        type_candidates.extend(["Integrated Filing- Financials", "Integrated Filing- Governance"])

    index_candidates = []
    if NSE_INTEGRATED_INDEX:
        index_candidates.append(NSE_INTEGRATED_INDEX)
    for idx_val in ("equities", "equity", "sme"):
        if idx_val not in index_candidates:
            index_candidates.append(idx_val)

    for tval in type_candidates:
        for idx_val in index_candidates:
            base_params = {
                "symbol": sym,
                "type": tval,
                "index": idx_val,
            }
            rows = fetch_with_params(base_params)
            if rows:
                return rows

    if target_run_ts:
        end_dt = target_run_ts
    else:
        end_dt = datetime.now(UTC)
    start_dt = end_dt - timedelta(days=max(30, NSE_INTEGRATED_DAYS_BACK))
    date_params = {
        **base_params,
        "from_date": start_dt.strftime("%d-%m-%Y"),
        "to_date": end_dt.strftime("%d-%m-%Y"),
    }
    for tval in type_candidates:
        for idx_val in index_candidates:
            rows = fetch_with_params({**date_params, "type": tval, "index": idx_val})
            if rows:
                return rows

    alt_date_params = {
        "symbol": sym,
        "index": NSE_INTEGRATED_INDEX,
        "from_date": start_dt.strftime("%d-%b-%Y"),
        "to_date": end_dt.strftime("%d-%b-%Y"),
    }
    for tval in type_candidates:
        for idx_val in index_candidates:
            rows = fetch_with_params({**alt_date_params, "type": tval, "index": idx_val})
            if rows:
                return rows

    for tval in type_candidates:
        for idx_val in index_candidates:
            csv_params = {
                "symbol": sym,
                "type": tval,
                "index": idx_val,
                "csv": "true",
            }
            rows = fetch_csv_with_params(csv_params)
            if rows:
                return rows

            csv_params_no_symbol = {
                "type": tval,
                "index": idx_val,
                "csv": "true",
            }
            rows = fetch_csv_with_params(csv_params_no_symbol, filter_symbol=sym)
            if rows:
                return rows

    for tval in type_candidates:
        for idx_val in index_candidates:
            csv_date_params = {**date_params, "type": tval, "index": idx_val, "csv": "true"}
            rows = fetch_csv_with_params(csv_date_params)
            if rows:
                return rows
            csv_date_params_no_symbol = {
                "type": tval,
                "index": idx_val,
                "from_date": date_params.get("from_date"),
                "to_date": date_params.get("to_date"),
                "csv": "true",
            }
            rows = fetch_csv_with_params(csv_date_params_no_symbol, filter_symbol=sym)
            if rows:
                return rows

    for tval in type_candidates:
        for idx_val in index_candidates:
            csv_alt_date_params = {**alt_date_params, "type": tval, "index": idx_val, "csv": "true"}
            rows = fetch_csv_with_params(csv_alt_date_params)
            if rows:
                return rows
            csv_alt_date_params_no_symbol = {
                "type": tval,
                "index": idx_val,
                "from_date": alt_date_params.get("from_date"),
                "to_date": alt_date_params.get("to_date"),
                "csv": "true",
            }
            rows = fetch_csv_with_params(csv_alt_date_params_no_symbol, filter_symbol=sym)
            if rows:
                return rows

    return []


def _parse_xbrl_facts(
    *,
    xml_text: str,
    symbol: str,
    target_run_ts: datetime,
    source_url: str,
    filed_at: datetime | None,
    accn: str | None,
) -> list[FactRow]:
    facts: list[FactRow] = []
    if not xml_text:
        return facts
    try:
        root = ET.fromstring(xml_text)
    except Exception as e:
        log.warning("NSE XBRL parse failed err=%s", str(e)[:200])
        return facts

    contexts: dict[str, dict[str, datetime | None]] = {}
    for ctx in root.findall(".//{*}context"):
        cid = ctx.attrib.get("id")
        if not cid:
            continue
        period = ctx.find(".//{*}period")
        if period is None:
            continue
        start = period.findtext(".//{*}startDate")
        end = period.findtext(".//{*}endDate") or period.findtext(".//{*}instant")
        contexts[cid] = {"start": _safe_parse_datetime(start), "end": _safe_parse_datetime(end)}

    units: dict[str, str] = {}
    for unit in root.findall(".//{*}unit"):
        uid = unit.attrib.get("id")
        if not uid:
            continue
        measure = unit.findtext(".//{*}measure")
        units[uid] = measure or ""

    for elem in root.iter():
        cref = elem.attrib.get("contextRef")
        uref = elem.attrib.get("unitRef")
        if not cref or not uref:
            continue
        text = (elem.text or "").strip()
        if not text:
            continue
        val = _safe_float(text)
        if val is None:
            continue
        tag = elem.tag.split("}")[-1]
        if NSE_FACTS_CONCEPTS_ALLOW and tag not in NSE_FACTS_CONCEPTS_ALLOW:
            continue
        ctx = contexts.get(cref) or {}
        end_dt = ctx.get("end")
        start_dt = ctx.get("start")
        fp = None
        if start_dt and end_dt:
            days = (end_dt - start_dt).days
            fp = "FY" if days >= 300 else "Q"
        fy = end_dt.year if end_dt else None
        unit = units.get(uref) or uref
        fact_hash = _hash_fact(
            symbol,
            tag,
            unit,
            (end_dt.date().isoformat() if end_dt else ""),
            accn,
            val,
            target_run_ts,
            DOCLOADER_INGEST_VERSION,
        )
        facts.append(
            FactRow(
                symbol=symbol,
                cik10="",
                taxonomy="NSE_XBRL",
                concept=tag,
                label=tag,
                unit=unit,
                value=val,
                period_end=end_dt,
                fy=fy,
                fp=fp,
                form="NSE-XBRL",
                filed=filed_at,
                accn=accn,
                frame=None,
                source="NSE",
                source_url=source_url,
                fact_hash=fact_hash,
                target_run_ts=target_run_ts,
                ingest_version=DOCLOADER_INGEST_VERSION,
                metadata_json={"region": "india", "source": "NSE"},
            )
        )
        if len(facts) >= NSE_FACTS_MAX_ROWS:
            break
    return facts


def _looks_like_ixbrl(html: str) -> bool:
    h = (html or "").lower()
    return "<ix:" in h or "inline xbrl" in h or "ixbrl" in h


def _strip_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").strip()


def _parse_ixbrl_facts(
    *,
    html_text: str,
    symbol: str,
    target_run_ts: datetime,
    source_url: str,
    filed_at: datetime | None,
    accn: str | None,
) -> list[FactRow]:
    facts: list[FactRow] = []
    if not html_text:
        return facts

    contexts: dict[str, dict[str, datetime | None]] = {}
    for cid, ctx_body in _IX_CONTEXT_RE.findall(html_text):
        start = None
        end = None
        m_start = re.search(r"<xbrli:startDate>(.*?)</xbrli:startDate>", ctx_body, re.DOTALL | re.IGNORECASE)
        if m_start:
            start = _safe_parse_datetime(_strip_tags(m_start.group(1)))
        m_end = re.search(r"<xbrli:endDate>(.*?)</xbrli:endDate>", ctx_body, re.DOTALL | re.IGNORECASE)
        if m_end:
            end = _safe_parse_datetime(_strip_tags(m_end.group(1)))
        if end is None:
            m_inst = re.search(r"<xbrli:instant>(.*?)</xbrli:instant>", ctx_body, re.DOTALL | re.IGNORECASE)
            if m_inst:
                end = _safe_parse_datetime(_strip_tags(m_inst.group(1)))
        contexts[cid] = {"start": start, "end": end}

    units: dict[str, str] = {}
    for uid, unit_body in _IX_UNIT_RE.findall(html_text):
        m_measure = re.search(r"<xbrli:measure>(.*?)</xbrli:measure>", unit_body, re.DOTALL | re.IGNORECASE)
        measure = _strip_tags(m_measure.group(1)) if m_measure else ""
        units[uid] = measure or ""

    for attrs_raw, inner in _IX_NONFRACTION_RE.findall(html_text):
        attrs = {k: v for k, _, v in _ATTR_RE.findall(attrs_raw)}
        cref = attrs.get("contextRef")
        uref = attrs.get("unitRef")
        name = attrs.get("name") or ""
        if not cref or not uref or not name:
            continue
        text = _strip_tags(inner)
        if not text:
            continue
        val = _safe_float(text)
        if val is None:
            continue
        concept = name.split(":")[-1]
        if NSE_FACTS_CONCEPTS_ALLOW and concept not in NSE_FACTS_CONCEPTS_ALLOW:
            continue
        ctx = contexts.get(cref) or {}
        end_dt = ctx.get("end")
        start_dt = ctx.get("start")
        fp = None
        if start_dt and end_dt:
            days = (end_dt - start_dt).days
            fp = "FY" if days >= 300 else "Q"
        fy = end_dt.year if end_dt else None
        unit = units.get(uref) or uref
        fact_hash = _hash_fact(
            symbol,
            concept,
            unit,
            (end_dt.date().isoformat() if end_dt else ""),
            accn,
            val,
            target_run_ts,
            DOCLOADER_INGEST_VERSION,
        )
        facts.append(
            FactRow(
                symbol=symbol,
                cik10="",
                taxonomy="NSE_IXBRL",
                concept=concept,
                label=concept,
                unit=unit,
                value=val,
                period_end=end_dt,
                fy=fy,
                fp=fp,
                form="NSE-IXBRL",
                filed=filed_at,
                accn=accn,
                frame=None,
                source="NSE",
                source_url=source_url,
                fact_hash=fact_hash,
                target_run_ts=target_run_ts,
                ingest_version=DOCLOADER_INGEST_VERSION,
                metadata_json={"region": "india", "source": "NSE", "format": "ixbrl"},
            )
        )
        if len(facts) >= NSE_FACTS_MAX_ROWS:
            break
    return facts


def _run_doc_loader_india_nse(
    *,
    symbols: list[dict[str, Any]],
    target_run_ts: datetime,
    run_ts: datetime,
    run_mode: str = DOCLOADER_MODE_ALL,
    symbols_skipped_existing_data: int = 0,
) -> dict[str, Any]:
    already_done: set[str] = set()
    if DOCLOADER_RESUME:
        try:
            already_done = _get_symbols_already_with_docs(target_run_ts, DOCLOADER_INGEST_VERSION)
        except Exception as e:
            log.warning("India resume precheck failed; continuing without resume. err=%s", e)

    inserted_docs_total = 0
    duplicates_docs = 0
    too_short_docs = 0
    errors = 0
    skipped_already_done = 0
    processed = 0
    facts_inserted_total = 0
    facts_duplicates_total = 0
    errors_by_type: dict[str, int] = {}
    details: list[dict[str, Any]] = []

    for row in symbols:
        sym = (row.get("symbol") or "").upper().strip()
        name = (row.get("name") or "").strip()
        if not sym:
            continue
        log.info("NSE loader: fetching financial results symbol=%s", sym)
        if sym in already_done:
            skipped_already_done += 1
            continue

        results = _nse_fetch_financial_results(sym)
        log.info("NSE loader: results symbol=%s rows=%s", sym, len(results))
        if not results:
            errors_by_type["nse_no_results"] = errors_by_type.get("nse_no_results", 0) + 1
            continue

        selected = _nse_select_results(results)
        log.info("NSE loader: selected symbol=%s count=%s", sym, len(selected))
        if not selected:
            errors_by_type["nse_no_selected"] = errors_by_type.get("nse_no_selected", 0) + 1
            if results:
                log.info("NSE loader: sample keys symbol=%s keys=%s", sym, list(results[0].keys())[:12])
            continue
        has_xbrl = any(_nse_extract_xbrl_url(item) for item in selected)
        if not has_xbrl:
            integrated = _nse_fetch_integrated_filings(sym, target_run_ts=target_run_ts)
            if integrated:
                selected = _nse_select_results(integrated)
                if not selected:
                    selected = [it for it in integrated[:6]]
                    log.info(
                        "NSE loader: integrated fallback using raw rows symbol=%s rows=%s",
                        sym,
                        len(selected),
                    )
                else:
                    log.info(
                        "NSE loader: integrated filings fallback symbol=%s count=%s",
                        sym,
                        len(selected),
                    )
            else:
                log.info(
                    "NSE loader: integrated filings fallback empty symbol=%s",
                    sym,
                )

        for item in selected:
            end_dt = _parse_nse_date(item.get("toDate") or item.get("periodEnd") or item.get("endDate"))
            start_dt = _parse_nse_date(item.get("fromDate") or item.get("periodStart") or item.get("startDate"))
            period_label = item.get("period") or item.get("resultType") or "Financial Results"
            accn = str(item.get("xbrlId") or item.get("attachmentId") or item.get("seq") or "") or None
            xbrl_url = _nse_extract_xbrl_url(item)
            narrative = "\n".join(
                [
                    f"Company: {name or sym}",
                    f"Period: {period_label}",
                    f"Start: {start_dt.date().isoformat() if start_dt else ''}",
                    f"End: {end_dt.date().isoformat() if end_dt else ''}",
                    f"Standalone/Consolidated: {item.get('type') or item.get('consolidated') or ''}",
                    f"Audited: {item.get('audited') or ''}",
                    f"Remarks: {item.get('remarks') or item.get('description') or ''}",
                    "",
                    "Raw:",
                    json.dumps(item, default=str),
                ]
            ).strip()
            inserted, status = insert_company_doc_zero_embedding(
                symbol=sym,
                doc_type="financial_results",
                title=f"{sym} {period_label}",
                source_url=xbrl_url or "",
                published_at=_parse_nse_date(item.get("filed") or item.get("publishDate")),
                content=narrative,
                target_run_ts=target_run_ts,
                section="FINANCIALS",
                source="NSE",
                metadata_json={
                    "region": "india",
                    "provider": "nse",
                    "xbrl_url": xbrl_url,
                },
                min_chars=max(80, NEWS_MIN_CONTENT_CHARS),
            )
            if status == "inserted":
                inserted_docs_total += 1
            elif status == "duplicate":
                duplicates_docs += 1
            elif status == "too_short":
                too_short_docs += 1

            if not xbrl_url:
                errors_by_type["xbrl_missing"] = errors_by_type.get("xbrl_missing", 0) + 1
                log.info("NSE loader: xbrl missing symbol=%s", sym)
            if xbrl_url:
                try:
                    log.info("NSE loader: xbrl fetch symbol=%s url=%s", sym, xbrl_url)
                    content, ctype = _nse_get_content(xbrl_url)
                    head = content[:80]
                    head_str = head.decode("utf-8", errors="ignore").lower()
                    if head.startswith(b"%PDF"):
                        errors_by_type["xbrl_pdf"] = errors_by_type.get("xbrl_pdf", 0) + 1
                        log.info("NSE loader: xbrl pdf symbol=%s len=%s type=%s", sym, len(content), ctype)
                        continue
                    if head.startswith(b"PK"):
                        errors_by_type["xbrl_zip"] = errors_by_type.get("xbrl_zip", 0) + 1
                        log.info("NSE loader: xbrl zip symbol=%s len=%s type=%s", sym, len(content), ctype)
                        continue
                    if head_str.startswith("<!doctype html") or "<html" in head_str:
                        html_text = content.decode("utf-8", errors="ignore")
                        if _looks_like_ixbrl(html_text):
                            facts = _parse_ixbrl_facts(
                                html_text=html_text,
                                symbol=sym,
                                target_run_ts=target_run_ts,
                                source_url=xbrl_url,
                                filed_at=_parse_nse_date(item.get("filed") or item.get("publishDate")),
                                accn=accn,
                            )
                            if facts:
                                ins, dup = insert_company_facts(facts=facts)
                                facts_inserted_total += ins
                                facts_duplicates_total += dup
                            else:
                                errors_by_type["xbrl_ixbrl_no_facts"] = errors_by_type.get("xbrl_ixbrl_no_facts", 0) + 1
                                log.info("NSE loader: ixbrl no facts symbol=%s len=%s type=%s", sym, len(content), ctype)
                            continue
                        errors_by_type["xbrl_html"] = errors_by_type.get("xbrl_html", 0) + 1
                        log.info("NSE loader: xbrl html symbol=%s len=%s type=%s", sym, len(content), ctype)
                        continue
                    if head_str.startswith("{") or head_str.startswith("["):
                        errors_by_type["xbrl_json"] = errors_by_type.get("xbrl_json", 0) + 1
                        log.info("NSE loader: xbrl json symbol=%s len=%s type=%s", sym, len(content), ctype)
                        continue
                    if b"<" not in head and (ctype and "xml" not in ctype.lower()):
                        errors_by_type["xbrl_not_xml"] = errors_by_type.get("xbrl_not_xml", 0) + 1
                        log.info("NSE loader: xbrl not xml symbol=%s len=%s type=%s", sym, len(content), ctype)
                        continue
                    xbrl_text = content.decode("utf-8", errors="ignore")
                    facts = _parse_xbrl_facts(
                        xml_text=xbrl_text,
                        symbol=sym,
                        target_run_ts=target_run_ts,
                        source_url=xbrl_url,
                        filed_at=_parse_nse_date(item.get("filed") or item.get("publishDate")),
                        accn=accn,
                    )
                    if facts:
                        ins, dup = insert_company_facts(facts=facts)
                        facts_inserted_total += ins
                        facts_duplicates_total += dup
                        log.info(
                            "NSE loader: xbrl facts symbol=%s url=%s facts=%s inserted=%s dup=%s",
                            sym,
                            xbrl_url,
                            len(facts),
                            ins,
                            dup,
                        )
                    else:
                        log.info(
                            "NSE loader: xbrl no facts symbol=%s url=%s",
                            sym,
                            xbrl_url,
                        )
                except Exception as e:
                    errors += 1
                    errors_by_type["xbrl_parse"] = errors_by_type.get("xbrl_parse", 0) + 1
                    details.append({"symbol": sym, "error": str(e)[:200]})
                    log.warning(
                        "NSE loader: xbrl parse error symbol=%s url=%s err=%s",
                        sym,
                        xbrl_url,
                        str(e)[:200],
                    )

        processed += 1
        if processed % 3 == 0:
            _update_docloader_runs(
                run_ts,
                status="running",
                symbols_processed=processed,
                inserted_total=inserted_docs_total,
                error=None,
                breakdown={
                    "region": "india",
                    "path": "nse_xbrl",
                    "channels": ["narrative", "facts"],
                    "ingest_version": DOCLOADER_INGEST_VERSION,
                    "mode": run_mode,
                    "resume_enabled": bool(DOCLOADER_RESUME),
                    "symbols_skipped_already_done": int(skipped_already_done),
                    "symbols_skipped_existing_data": int(symbols_skipped_existing_data),
                    "too_short_skipped": int(too_short_docs),
                    "duplicates_skipped": int(duplicates_docs),
                    "errors": int(errors),
                    "errors_by_type": errors_by_type,
                    "facts": {
                        "inserted_total": int(facts_inserted_total),
                        "duplicates_total": int(facts_duplicates_total),
                    },
                },
            )

    breakdown = {
        "region": "india",
        "path": "nse_xbrl",
        "channels": ["narrative", "facts"],
        "ingest_version": DOCLOADER_INGEST_VERSION,
        "mode": run_mode,
        "resume_enabled": bool(DOCLOADER_RESUME),
        "symbols_skipped_already_done": int(skipped_already_done),
        "symbols_skipped_existing_data": int(symbols_skipped_existing_data),
        "too_short_skipped": int(too_short_docs),
        "duplicates_skipped": int(duplicates_docs),
        "errors": int(errors),
        "errors_by_type": errors_by_type,
        "docs_inserted_total": int(inserted_docs_total),
        "facts_inserted_total": int(facts_inserted_total),
        "facts_duplicates_total": int(facts_duplicates_total),
        "details_tail": details[-max(10, min(DETAILS_MAX, 20)) :],
    }

    _update_docloader_runs(
        run_ts,
        status="complete",
        symbols_processed=processed,
        inserted_total=inserted_docs_total,
        error=None,
        breakdown=breakdown,
    )

    return {
        "ok": True,
        "run_ts": run_ts.isoformat(),
        "target_run_ts": target_run_ts.isoformat(),
        "status": "complete",
        "mode": run_mode,
        "symbols_processed": processed,
        "docs_inserted_total": inserted_docs_total,
        "docs_too_short_skipped": too_short_docs,
        "docs_duplicates_skipped": duplicates_docs,
        "symbols_skipped_existing_data": int(symbols_skipped_existing_data),
        "facts_inserted_total": facts_inserted_total,
        "facts_duplicates_skipped": facts_duplicates_total,
        "region": "india",
    }


def insert_company_doc_zero_embedding(
    *,
    symbol: str,
    doc_type: str,
    title: str,
    source_url: str,
    published_at: datetime | None,
    content: str,
    target_run_ts: datetime,
    section: str = "FILING",
    source: str = "SEC",
    metadata_json: dict[str, Any] | None = None,
    min_chars: int | None = None,
    content_hash_text: str | None = None,
    max_chars: int | None = None,
) -> tuple[bool, str]:
    """
    Insert narrative doc with zero embedding (Path A).
    Returns (inserted_new, status) where status in: inserted|duplicate|too_short

    `max_chars`, when provided, overrides BOTH the global pre-hash cap
    (MAX_CONTENT_CHARS) and the DB persistence cap
    (DOCLOADER_DB_CONTENT_MAX_CHARS) for this single call. Section
    extractors (Item 1A: 60k, Item 7 MD&A: 80k, Item 1: 40k) pass
    larger budgets so the persisted content reflects the full section
    rather than the global FILING cap.
    """
    content = (content or "").strip().replace("\x00", "")

    min_len = MIN_CONTENT_CHARS if min_chars is None else int(min_chars)
    if len(content) < min_len:
        return (False, "too_short")

    pre_hash_cap = int(max_chars) if max_chars is not None else int(MAX_CONTENT_CHARS)
    if len(content) > pre_hash_cap:
        content = content[:pre_hash_cap]

    hash_text = content if content_hash_text is None else (content_hash_text or "").strip().replace("\x00", "")
    doc_hash = _hash_doc(symbol, doc_type, title, source_url, hash_text)

    md = dict(metadata_json or {})
    md["embedding_status"] = "zero"
    md["embedding_model"] = None
    md["embedding_backfilled_at"] = None
    md["ingest_version"] = DOCLOADER_INGEST_VERSION
    md["ingested_by"] = "docloader_path_a"
    md["channel"] = "narrative"

    persisted_content = content
    db_max = int(max_chars) if max_chars is not None else int(DOCLOADER_DB_CONTENT_MAX_CHARS)
    if db_max > 0 and len(persisted_content) > db_max:
        persisted_content = persisted_content[:db_max]
        md["db_content_trimmed"] = True
        md["db_content_chars"] = len(persisted_content)
    else:
        md["db_content_trimmed"] = False
        md["db_content_chars"] = len(persisted_content)

    with get_engine().begin() as conn:
        res = conn.execute(
            text(
                """
                INSERT INTO company_docs (
                    symbol, doc_type, section, title,
                    source, source_url,
                    published_at, ingested_at,
                    doc_hash, chunk_index,
                    content, embedding,
                    metadata_json, target_run_ts
                )
                VALUES (
                    :symbol, :doc_type, :section, :title,
                    :source, :source_url,
                    :published_at, now(),
                    :doc_hash, 0,
                    :content, :embedding,
                    CAST(:metadata_json AS jsonb), :target_run_ts
                )
                ON CONFLICT (doc_hash) DO NOTHING
                """
            ),
            {
                "symbol": symbol,
                "doc_type": doc_type,
                "section": section,
                "title": (title or "")[:240],
                "source": source,
                "source_url": source_url,
                "published_at": published_at,
                "doc_hash": doc_hash,
                "content": persisted_content,
                "embedding": _zero_embedding(),
                "metadata_json": json.dumps(md, default=str),
                "target_run_ts": target_run_ts,
            },
        )

    inserted = bool(getattr(res, "rowcount", 0) == 1)
    return (inserted, "inserted" if inserted else "duplicate")


# -------------------------
# Run tracking (docloader_runs)
# -------------------------
def _ensure_docloader_bulk_facts_runs_table() -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS docloader_bulk_facts_runs (
                  run_ts TIMESTAMPTZ PRIMARY KEY,
                  target_run_ts TIMESTAMPTZ NOT NULL,
                  region TEXT NOT NULL DEFAULT 'us',
                  status TEXT NOT NULL,
                  symbols_total INTEGER NOT NULL DEFAULT 0,
                  symbols_processed INTEGER NOT NULL DEFAULT 0,
                  facts_rows_seen INTEGER NOT NULL DEFAULT 0,
                  facts_inserted INTEGER NOT NULL DEFAULT 0,
                  facts_duplicates INTEGER NOT NULL DEFAULT 0,
                  error TEXT NULL,
                  breakdown_json JSONB NULL,
                  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
        )


def _upsert_docloader_bulk_facts_run(
    run_ts: datetime,
    *,
    target_run_ts: datetime,
    region: str,
    status: str,
    symbols_total: int,
    symbols_processed: int,
    facts_rows_seen: int,
    facts_inserted: int,
    facts_duplicates: int,
    error: str | None,
    breakdown: dict[str, Any],
) -> None:
    _ensure_docloader_bulk_facts_runs_table()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO docloader_bulk_facts_runs (
                  run_ts, target_run_ts, region, status,
                  symbols_total, symbols_processed,
                  facts_rows_seen, facts_inserted, facts_duplicates,
                  error, breakdown_json, updated_at
                ) VALUES (
                  :run_ts, :target_run_ts, :region, :status,
                  :symbols_total, :symbols_processed,
                  :facts_rows_seen, :facts_inserted, :facts_duplicates,
                  :error, CAST(:breakdown_json AS jsonb), now()
                )
                ON CONFLICT (run_ts) DO UPDATE SET
                  target_run_ts = EXCLUDED.target_run_ts,
                  region = EXCLUDED.region,
                  status = EXCLUDED.status,
                  symbols_total = EXCLUDED.symbols_total,
                  symbols_processed = EXCLUDED.symbols_processed,
                  facts_rows_seen = EXCLUDED.facts_rows_seen,
                  facts_inserted = EXCLUDED.facts_inserted,
                  facts_duplicates = EXCLUDED.facts_duplicates,
                  error = EXCLUDED.error,
                  breakdown_json = EXCLUDED.breakdown_json,
                  updated_at = now()
                """
            ),
            {
                "run_ts": run_ts,
                "target_run_ts": target_run_ts,
                "region": region,
                "status": status,
                "symbols_total": int(symbols_total),
                "symbols_processed": int(symbols_processed),
                "facts_rows_seen": int(facts_rows_seen),
                "facts_inserted": int(facts_inserted),
                "facts_duplicates": int(facts_duplicates),
                "error": _strip_nuls(error),
                "breakdown_json": json.dumps(breakdown, default=str),
            },
        )


def _extract_cik10_from_companyfacts_payload(cf: Any, filename: str | None = None) -> str | None:
    cik = None
    if isinstance(cf, dict):
        cik = cf.get("cik")
    if cik is None and filename:
        m = re.search(r"cik[_-]?0*([0-9]{1,10})", filename, flags=re.IGNORECASE)
        if m:
            cik = m.group(1)
    if cik is None:
        return None
    try:
        return str(int(str(cik))).zfill(10)
    except Exception:
        return None


def _iter_companyfacts_bulk_payloads_from_zip(path: str):
    with zipfile.ZipFile(path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            fname = info.filename or ""
            if not fname.lower().endswith(".json"):
                continue
            if info.file_size and int(info.file_size) > int(SEC_BULK_MAX_ENTRY_BYTES):
                log.warning("SEC bulk facts entry skipped filename=%s size=%s", fname, info.file_size)
                continue
            try:
                with zf.open(info, "r") as fh:
                    payload = json.load(io.TextIOWrapper(fh, encoding="utf-8", errors="ignore"))
            except Exception as e:
                log.warning("SEC bulk facts parse failed filename=%s err=%s", fname, e)
                continue

            # Typical shape: one companyfacts object per json file.
            if isinstance(payload, dict) and isinstance(payload.get("facts"), dict):
                cik10 = _extract_cik10_from_companyfacts_payload(payload, filename=fname)
                if cik10:
                    yield (cik10, payload, fname)
                continue

            # Fallback shape: dict keyed by cik -> companyfacts object.
            if isinstance(payload, dict):
                for k, v in payload.items():
                    if not isinstance(v, dict) or not isinstance(v.get("facts"), dict):
                        continue
                    cik10 = _extract_cik10_from_companyfacts_payload(v, filename=str(k))
                    if cik10:
                        yield (cik10, v, fname)
                continue

            # Fallback shape: list of companyfacts objects.
            if isinstance(payload, list):
                for item in payload:
                    if not isinstance(item, dict) or not isinstance(item.get("facts"), dict):
                        continue
                    cik10 = _extract_cik10_from_companyfacts_payload(item, filename=fname)
                    if cik10:
                        yield (cik10, item, fname)
                continue


def run_doc_loader_bulk_facts_baseline(
    *,
    region: str | None = None,
    limit_symbols: int | None = None,
    target_run_ts: str | None = None,
) -> dict[str, Any]:
    """
    Bulk baseline ingest for SEC companyfacts.
    This is baseline-only; per-symbol docloader remains the freshness/delta path.
    """
    reg = (region or "us").strip().lower() or "us"
    if reg != "us":
        return {"ok": False, "error": "bulk_facts_baseline currently supports region=us only"}
    if not get_doc_ingestion_enabled():
        return {"ok": False, "error": "Doc ingestion is disabled by toggle.", "ingestion_enabled": False}

    target = _safe_fromiso(target_run_ts) if target_run_ts else _get_latest_discovery_run_ts(region=reg)
    if not target:
        return {"ok": False, "error": "No discovery universe snapshot found. Run discovery first."}

    lim = int(limit_symbols) if (limit_symbols and int(limit_symbols) > 0) else _count_discovery_symbols_for_run(target, region=reg)
    universe = _get_discovery_symbols_for_run(target, lim, region=reg)
    if not universe:
        return {"ok": False, "error": "No symbols found in discovery shortlist for target run_ts/region."}
    if not SEC_COMPANYFACTS_BULK_URL:
        return {"ok": False, "error": "SEC_COMPANYFACTS_BULK_URL is not configured."}

    run_ts = _now_utc()
    symbols = [(r.get("symbol") or "").upper().strip() for r in universe if (r.get("symbol") or "").strip()]
    symbols = list(dict.fromkeys(symbols))
    symbol_set = set(symbols)

    cik_to_symbol: dict[str, str] = {}
    for sym in symbols:
        cik10 = ticker_to_cik(sym)
        if not cik10:
            continue
        cik_to_symbol[cik10] = sym

    symbols_processed = 0
    facts_rows_seen = 0
    facts_inserted = 0
    facts_duplicates = 0
    files_seen = 0
    matched_payloads = 0
    touched_symbols: set[str] = set()

    breakdown: dict[str, Any] = {
        "path": "bulk_baseline",
        "source": "sec_companyfacts_zip",
        "bulk_url": SEC_COMPANYFACTS_BULK_URL,
        "target_run_ts": target.isoformat(),
        "region": reg,
        "symbols_total": len(symbols),
        "symbols_with_cik": len(cik_to_symbol),
        "files_seen": 0,
        "matched_payloads": 0,
        "symbols_touched": 0,
    }

    _upsert_docloader_bulk_facts_run(
        run_ts,
        target_run_ts=target,
        region=reg,
        status="running",
        symbols_total=len(symbols),
        symbols_processed=0,
        facts_rows_seen=0,
        facts_inserted=0,
        facts_duplicates=0,
        error=None,
        breakdown=breakdown,
    )

    tmp_path: str | None = None
    try:
        tmp_path, bytes_written = _sec_download_to_tempfile(
            SEC_COMPANYFACTS_BULK_URL,
            timeout=180,
            max_bytes=SEC_BULK_MAX_ARCHIVE_BYTES,
        )
        breakdown["archive_bytes"] = int(bytes_written)

        for idx, (cik10, cf, fname) in enumerate(_iter_companyfacts_bulk_payloads_from_zip(tmp_path), start=1):
            files_seen = idx
            sym = cik_to_symbol.get(cik10)
            if not sym or sym not in symbol_set:
                continue
            matched_payloads += 1
            touched_symbols.add(sym)

            rows = _extract_fact_rows_from_companyfacts_payload(
                symbol=sym,
                cik10=cik10,
                cf=cf,
                target_run_ts=target,
                source="SEC_BULK",
                source_url=f"{SEC_COMPANYFACTS_BULK_URL}#{fname}",
            )
            facts_rows_seen += len(rows)
            symbols_processed += 1
            if rows:
                ins, dup = insert_company_facts(facts=rows)
                facts_inserted += int(ins)
                facts_duplicates += int(dup)

            if idx % max(1, DOCLOADER_BULK_PROGRESS_EVERY_FILES) == 0:
                breakdown.update(
                    {
                        "files_seen": int(idx),
                        "matched_payloads": int(matched_payloads),
                        "symbols_touched": int(len(touched_symbols)),
                    }
                )
                _upsert_docloader_bulk_facts_run(
                    run_ts,
                    target_run_ts=target,
                    region=reg,
                    status="running",
                    symbols_total=len(symbols),
                    symbols_processed=symbols_processed,
                    facts_rows_seen=facts_rows_seen,
                    facts_inserted=facts_inserted,
                    facts_duplicates=facts_duplicates,
                    error=None,
                    breakdown=breakdown,
                )

        breakdown.update(
            {
                "files_seen": int(files_seen),
                "matched_payloads": int(matched_payloads),
                "symbols_touched": int(len(touched_symbols)),
            }
        )
        _upsert_docloader_bulk_facts_run(
            run_ts,
            target_run_ts=target,
            region=reg,
            status="complete",
            symbols_total=len(symbols),
            symbols_processed=symbols_processed,
            facts_rows_seen=facts_rows_seen,
            facts_inserted=facts_inserted,
            facts_duplicates=facts_duplicates,
            error=None,
            breakdown=breakdown,
        )
        return {
            "ok": True,
            "run_ts": run_ts.isoformat(),
            "target_run_ts": target.isoformat(),
            "status": "complete",
            "region": reg,
            "symbols_total": len(symbols),
            "symbols_processed": symbols_processed,
            "facts_rows_seen": facts_rows_seen,
            "facts_inserted": facts_inserted,
            "facts_duplicates": facts_duplicates,
            "breakdown": breakdown,
        }
    except Exception as e:
        breakdown["error"] = str(e)
        _upsert_docloader_bulk_facts_run(
            run_ts,
            target_run_ts=target,
            region=reg,
            status="failed",
            symbols_total=len(symbols),
            symbols_processed=symbols_processed,
            facts_rows_seen=facts_rows_seen,
            facts_inserted=facts_inserted,
            facts_duplicates=facts_duplicates,
            error=str(e),
            breakdown=breakdown,
        )
        raise
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass


def get_docloader_bulk_facts_latest_meta() -> dict[str, Any] | None:
    _ensure_docloader_bulk_facts_runs_table()
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT run_ts, target_run_ts, region, status, symbols_total, symbols_processed,
                       facts_rows_seen, facts_inserted, facts_duplicates, error, breakdown_json, updated_at
                FROM docloader_bulk_facts_runs
                ORDER BY run_ts DESC
                LIMIT 1
                """
            )
        ).mappings().first()
    if not row:
        return None
    out = dict(row)
    bj = out.get("breakdown_json")
    if isinstance(bj, str):
        try:
            out["breakdown_json"] = json.loads(bj)
        except Exception:
            out["breakdown_json"] = {}
    elif not isinstance(bj, dict):
        out["breakdown_json"] = {}
    return out


def _ensure_docloader_runs_row(run_ts: datetime, target_run_ts: datetime):
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO docloader_runs (run_ts, target_run_ts, status, symbols_processed, inserted_total)
                VALUES (:run_ts, :target_run_ts, 'running', 0, 0)
                """
            ),
            {"run_ts": run_ts, "target_run_ts": target_run_ts},
        )


def _update_docloader_runs(
    run_ts: datetime,
    *,
    status: str,
    symbols_processed: int,
    inserted_total: int,
    error: str | None,
    breakdown: dict[str, Any],
):
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                UPDATE docloader_runs
                SET status=:status,
                    symbols_processed=:sp,
                    inserted_total=:ins,
                    error=:err,
                    breakdown_json=CAST(:bj AS jsonb)
                WHERE run_ts=:run_ts
                """
            ),
            {
                "status": status,
                "sp": int(symbols_processed),
                "ins": int(inserted_total),
                "err": error,
                "bj": json.dumps(breakdown, default=str),
                "run_ts": run_ts,
            },
        )


# -------------------------
# Public API: ingestion (narrative + facts)
# -------------------------
def run_doc_loader_latest(
    limit: int | None = None,
    target_run_ts: str | None = None,
    region: str | None = None,
    mode: str | None = None,
) -> dict[str, Any]:
    """
    Ingest:
      - Narrative filings → company_docs (zero embeddings)
      - Structured XBRL companyfacts → company_facts (rows)

    Incremental probe mode (default):
      - Probe SEC submissions cheaply for each symbol.
      - Skip deep ingest when unchanged unless periodic refresh is due.
      - Keep 404 cooldown for companyfacts to avoid repeated expensive retries.

    Legacy resume mode:
      - When incremental probe is off, skip symbols that already have BOTH channels
        for (target_run_ts, ingest_version).
    target_run_ts is discovery-aligned (screen_universe.run_ts), not strategy screener run_ts.
    """
    if not get_doc_ingestion_enabled():
        return {
            "ok": False,
            "error": "Doc ingestion is disabled by toggle.",
            "ingestion_enabled": False,
        }

    run_mode = _normalize_docloader_mode(mode)
    region = (region or "").strip().lower()
    target = _safe_fromiso(target_run_ts) if target_run_ts else _get_latest_discovery_run_ts(region=region)
    if not target:
        return {"ok": False, "error": "No discovery universe snapshot found. Run discovery first."}

    # Default behavior: ingest the full discovery shortlist for this run unless caller provides a limit.
    lim = int(limit) if (limit and int(limit) > 0) else _count_discovery_symbols_for_run(target, region=region)
    symbols = _get_discovery_symbols_for_run(target, lim, region=region)
    if not symbols:
        return {"ok": False, "error": "No symbols found in discovery shortlist for target run_ts/region."}

    symbols_skipped_existing_data = 0
    if run_mode == DOCLOADER_MODE_MISSING_ONLY:
        universe_syms = [(row.get("symbol") or "").upper().strip() for row in symbols]
        has_data = _get_symbols_with_any_data(universe_syms)
        if has_data:
            before = len(symbols)
            symbols = [row for row in symbols if ((row.get("symbol") or "").upper().strip() not in has_data)]
            symbols_skipped_existing_data = max(0, before - len(symbols))
            if symbols_skipped_existing_data:
                log.info(
                    "Doc loader mode=missing_only skipped symbols with existing docs/facts count=%s",
                    symbols_skipped_existing_data,
                )
        if not symbols:
            run_ts_empty = _now_utc()
            _ensure_docloader_runs_row(run_ts_empty, target)
            empty_breakdown = {
                "path": "A",
                "channels": ["narrative", "facts"],
                "resume_enabled": bool(DOCLOADER_RESUME),
                "incremental_probe_enabled": bool(DOCLOADER_INCREMENTAL_PROBE),
                "ingest_version": DOCLOADER_INGEST_VERSION,
                "symbols_skipped_existing_data": int(symbols_skipped_existing_data),
                "stage_counts": {
                    "symbols_total": 0,
                    "symbols_skipped_existing_data": int(symbols_skipped_existing_data),
                },
                "tunables": _docloader_tunables(top_n=lim, run_mode=run_mode),
            }
            _update_docloader_runs(
                run_ts_empty,
                status="complete",
                symbols_processed=0,
                inserted_total=0,
                error=None,
                breakdown=empty_breakdown,
            )
            return {
                "ok": True,
                "run_ts": run_ts_empty.isoformat(),
                "target_run_ts": target.isoformat(),
                "status": "complete",
                "mode": run_mode,
                "symbols_processed": 0,
                "docs_inserted_total": 0,
                "docs_too_short_skipped": 0,
                "docs_duplicates_skipped": 0,
                "facts_inserted_total": 0,
                "facts_rows_seen_total": 0,
                "facts_duplicates_total": 0,
                "no_filings": 0,
                "errors": 0,
                "symbols_skipped_already_done": 0,
                "symbols_skipped_existing_data": int(symbols_skipped_existing_data),
                "symbols_skipped_non_filer": 0,
                "symbols_marked_non_filer": 0,
                "symbols_skipped_unchanged": 0,
                "symbols_skipped_probe_window": 0,
                "symbols_skipped_empty_submissions_cooldown": 0,
                "facts_skipped_404_cooldown": 0,
                "facts_skipped_min_fetch_window": 0,
                "stage_counts": empty_breakdown["stage_counts"],
                "ingest_version": DOCLOADER_INGEST_VERSION,
                "incremental_probe_enabled": bool(DOCLOADER_INCREMENTAL_PROBE),
            }

    # Keep cache scoped to the current run so long-lived workers don't retain old payloads.
    _COMPANYFACTS_CACHE.clear()
    _COMPANYFACTS_404_SYMBOLS.clear()

    already_done: set[str] = set()
    if DOCLOADER_RESUME and not DOCLOADER_INCREMENTAL_PROBE:
        try:
            already_done = _get_symbols_already_with_docs_and_facts(target, DOCLOADER_INGEST_VERSION)
            log.info(
                "Smart resume enabled (dual-channel): %s symbols already have docs+facts for target_run_ts=%s ingest_version=%s",
                len(already_done),
                target,
                DOCLOADER_INGEST_VERSION,
            )
        except Exception as e:
            log.warning("Resume precheck failed; continuing without resume. err=%s", e)
            already_done = set()

    run_ts = _now_utc()
    _ensure_docloader_runs_row(run_ts, target)

    if region == "india":
        return _run_doc_loader_india_nse(
            symbols=symbols,
            target_run_ts=target,
            run_ts=run_ts,
            run_mode=run_mode,
            symbols_skipped_existing_data=symbols_skipped_existing_data,
        )

    inserted_docs_total = 0
    duplicates_docs = 0
    too_short_docs = 0
    no_filings = 0
    errors = 0
    skipped_already_done = 0
    processed = 0

    facts_inserted_total = 0
    facts_duplicates_total = 0
    facts_rows_seen_total = 0

    errors_by_stage: dict[str, int] = {}
    errors_by_type: dict[str, int] = {}
    facts_skipped_404_cooldown = 0
    facts_skipped_min_fetch_window = 0
    symbols_skipped_non_filer = 0
    symbols_marked_non_filer = 0

    state_by_symbol = _load_doc_ingestion_state(
        [(row.get("symbol") or "").upper().strip() for row in symbols],
        region=region,
    )
    non_filer_by_symbol = _load_active_non_filer_state(
        [(row.get("symbol") or "").upper().strip() for row in symbols],
        region=region,
        as_of=run_ts,
    )

    stage_counts = {
        "symbols_total": 0,
        "symbols_skipped_already_done": 0,
        "symbols_skipped_existing_data": int(symbols_skipped_existing_data),
        "symbols_skipped_non_filer": 0,
        "symbols_marked_non_filer": 0,
        "symbols_skipped_unchanged": 0,
        "symbols_skipped_probe_window": 0,
        "symbols_skipped_empty_submissions_cooldown": 0,
        "filings_total": 0,
        "filings_already_ingested": 0,
        "filings_net_new": 0,
        "filings_html_fetched": 0,
        "filings_extracted": 0,
        "inserts_attempted": 0,
        "facts_fetch_attempted": 0,
        "facts_skipped_404_cooldown": 0,
        "facts_skipped_min_fetch_window": 0,
        "facts_rows_seen": 0,
        "facts_inserts_attempted": 0,
        "object_store_upload_attempted": 0,
        "object_store_upload_success": 0,
        "object_store_upload_failed": 0,
    }

    details: list[dict[str, Any]] = []
    filing_i = 0
    last_progress_checkpoint = time.monotonic()

    def _push_detail(d: dict[str, Any]):
        details.append(d)
        if len(details) > max(20, DETAILS_MAX):
            details.pop(0)

    def _running_breakdown(current_symbol: str | None = None, current_stage: str | None = None) -> dict[str, Any]:
        return {
            "path": "A",
            "channels": ["narrative", "facts"],
            "resume_enabled": bool(DOCLOADER_RESUME),
            "incremental_probe_enabled": bool(DOCLOADER_INCREMENTAL_PROBE),
            "ingest_version": DOCLOADER_INGEST_VERSION,
            "symbols_skipped_already_done": int(skipped_already_done),
            "symbols_skipped_existing_data": int(symbols_skipped_existing_data),
            "symbols_skipped_non_filer": int(symbols_skipped_non_filer),
            "symbols_marked_non_filer": int(symbols_marked_non_filer),
            "symbols_skipped_unchanged": int(stage_counts.get("symbols_skipped_unchanged") or 0),
            "symbols_skipped_probe_window": int(stage_counts.get("symbols_skipped_probe_window") or 0),
            "symbols_skipped_empty_submissions_cooldown": int(
                stage_counts.get("symbols_skipped_empty_submissions_cooldown") or 0
            ),
            "facts_skipped_404_cooldown": int(facts_skipped_404_cooldown),
            "facts_skipped_min_fetch_window": int(facts_skipped_min_fetch_window),
            "no_filings": int(no_filings),
            "too_short_skipped": int(too_short_docs),
            "duplicates_skipped": int(duplicates_docs),
            "errors": int(errors),
            "errors_by_stage": errors_by_stage,
            "errors_by_type": errors_by_type,
            "stage_counts": stage_counts,
            "facts": {
                "enabled": bool(FACTS_ENABLED),
                "years_back": int(FACTS_YEARS_BACK),
                "max_rows_per_symbol": int(FACTS_MAX_ROWS_PER_SYMBOL),
                "require_accn": bool(FACTS_REQUIRE_ACCN),
                "forms_filter": sorted(list(FACTS_FORMS)) if FACTS_FORMS else None,
                "concepts_allowlist_count": len(FACTS_CONCEPTS_ALLOW),
            },
            "rollup": {
                "docs_inserted_total": int(inserted_docs_total),
                "facts_inserted_total": int(facts_inserted_total),
                "facts_rows_seen_total": int(facts_rows_seen_total),
            },
            "checkpoint": {
                "at": _now_utc().isoformat(),
                "symbol": current_symbol,
                "stage": current_stage,
            },
            "tunables": _docloader_tunables(top_n=lim, run_mode=run_mode),
        }

    def _emit_running_checkpoint(*, force: bool = False, current_symbol: str | None = None, current_stage: str | None = None):
        nonlocal last_progress_checkpoint
        now_mono = time.monotonic()
        if (
            not force
            and processed % 5 != 0
            and (now_mono - last_progress_checkpoint) < max(5, DOCLOADER_PROGRESS_HEARTBEAT_SECONDS)
        ):
            return
        _update_docloader_runs(
            run_ts,
            status="running",
            symbols_processed=processed,
            inserted_total=inserted_docs_total,
            error=None,
            breakdown=_running_breakdown(current_symbol=current_symbol, current_stage=current_stage),
        )
        last_progress_checkpoint = now_mono

    try:
        _emit_running_checkpoint(force=True, current_stage="initialized")
        for row in symbols:
            sym = (row.get("symbol") or "").upper().strip()
            sym_name = (row.get("name") or "").strip()
            if not sym:
                continue

            non_filer = non_filer_by_symbol.get(sym)
            if non_filer is None and DOCLOADER_NON_FILER_NAME_HEURISTIC and _name_looks_non_filer_fund_like(sym_name):
                try:
                    _upsert_non_filer_state(
                        symbol=sym,
                        region=region,
                        reason="name_heuristic_fund_like",
                        source="heuristic",
                        confidence=70,
                        ttl_hours=DOCLOADER_NON_FILER_NAME_HEURISTIC_TTL_HOURS,
                        metadata_json={"name": sym_name},
                    )
                    symbols_marked_non_filer += 1
                    stage_counts["symbols_marked_non_filer"] += 1
                    non_filer = {
                        "reason": "name_heuristic_fund_like",
                        "source": "heuristic",
                        "confidence": 70,
                        "metadata_json": {"name": sym_name},
                    }
                    non_filer_by_symbol[sym] = non_filer
                except Exception:
                    log.warning("Non-filer heuristic upsert failed symbol=%s", sym, exc_info=True)

            if DOCLOADER_RESUME and sym in already_done:
                skipped_already_done += 1
                stage_counts["symbols_skipped_already_done"] += 1
                _push_detail({"symbol": sym, "status": "already_done", "ingest_version": DOCLOADER_INGEST_VERSION})
                continue

            processed += 1
            stage_counts["symbols_total"] += 1
            _emit_running_checkpoint(force=(processed == 1), current_symbol=sym, current_stage="symbol_start")

            if non_filer is not None:
                symbols_skipped_non_filer += 1
                stage_counts["symbols_skipped_non_filer"] += 1
                _push_detail(
                    {
                        "symbol": sym,
                        "status": "non_filer_skip",
                        "reason": non_filer.get("reason"),
                        "source": non_filer.get("source"),
                        "confidence": non_filer.get("confidence"),
                        "ingest_version": DOCLOADER_INGEST_VERSION,
                    }
                )
                _emit_running_checkpoint(current_symbol=sym, current_stage="non_filer_skip")
                continue

            state = state_by_symbol.get(sym) or {}
            prev_submission_acc = str(state.get("last_submission_accession") or "").upper().strip() or None
            prev_submission_filed = _coerce_dt(state.get("last_submission_filed_at"))
            prev_facts_filed = _coerce_dt(state.get("last_facts_filed_at"))
            prev_facts_404_at = _coerce_dt(state.get("last_facts_404_at"))
            prev_probe_at = _coerce_dt(state.get("last_probe_at"))
            prev_last_ingest_at = _coerce_dt(state.get("last_ingest_at"))

            probe_at = _now_utc()
            probe_acc: str | None = None
            probe_filed: datetime | None = None
            current_facts_filed = prev_facts_filed
            current_facts_404_at = prev_facts_404_at
            current_last_ingest_at = prev_last_ingest_at

            if (
                DOCLOADER_INCREMENTAL_PROBE
                and prev_facts_404_at is not None
                and not prev_submission_acc
                and prev_submission_filed is None
            ):
                try:
                    _upsert_non_filer_state(
                        symbol=sym,
                        region=region,
                        reason="state_no_submissions_plus_companyfacts_404",
                        source="state",
                        confidence=90,
                        ttl_hours=DOCLOADER_NON_FILER_TTL_HOURS,
                        metadata_json={"name": sym_name},
                    )
                    symbols_marked_non_filer += 1
                    stage_counts["symbols_marked_non_filer"] += 1
                    symbols_skipped_non_filer += 1
                    stage_counts["symbols_skipped_non_filer"] += 1
                    non_filer_by_symbol[sym] = {
                        "reason": "state_no_submissions_plus_companyfacts_404",
                        "source": "state",
                        "confidence": 90,
                        "metadata_json": {"name": sym_name},
                    }
                    _push_detail(
                        {
                            "symbol": sym,
                            "status": "non_filer_skip",
                            "reason": "state_no_submissions_plus_companyfacts_404",
                            "source": "state",
                            "confidence": 90,
                            "ingest_version": DOCLOADER_INGEST_VERSION,
                        }
                    )
                    continue
                except Exception:
                    log.warning("Non-filer state upsert failed symbol=%s", sym, exc_info=True)

            stage = "start"
            try:
                # Adaptive SEC-probe throttling:
                # avoid re-probing symbols too frequently when recent state already exists.
                if DOCLOADER_INCREMENTAL_PROBE and prev_probe_at is not None:
                    elapsed_probe_hours = (probe_at - prev_probe_at).total_seconds() / 3600.0
                    has_previous_submission = bool(prev_submission_acc or prev_submission_filed)
                    min_probe_hours = max(0, int(DOCLOADER_SUBMISSIONS_MIN_PROBE_HOURS))
                    empty_reprobe_hours = max(0, int(DOCLOADER_EMPTY_SUBMISSIONS_REPROBE_HOURS))

                    if (not has_previous_submission) and empty_reprobe_hours > 0 and elapsed_probe_hours < empty_reprobe_hours:
                        stage_counts["symbols_skipped_empty_submissions_cooldown"] += 1
                        _push_detail(
                            {
                                "symbol": sym,
                                "status": "submissions_probe_skip",
                                "reason": "empty_submissions_cooldown",
                                "hours_since_probe": round(elapsed_probe_hours, 2),
                                "cooldown_hours": int(empty_reprobe_hours),
                                "ingest_version": DOCLOADER_INGEST_VERSION,
                            }
                        )
                        continue

                    if has_previous_submission and min_probe_hours > 0 and elapsed_probe_hours < min_probe_hours:
                        stage_counts["symbols_skipped_probe_window"] += 1
                        _push_detail(
                            {
                                "symbol": sym,
                                "status": "submissions_probe_skip",
                                "reason": "min_probe_window",
                                "hours_since_probe": round(elapsed_probe_hours, 2),
                                "min_probe_hours": int(min_probe_hours),
                                "ingest_version": DOCLOADER_INGEST_VERSION,
                            }
                        )
                        continue

                # -------------------------
                # Probe submissions (cheap) + Narrative channel
                # -------------------------
                stage = "submissions_probe"
                filings = _fetch_recent_filings(sym)
                probe_acc, probe_filed = _latest_filing_probe(filings)

                submission_changed = False
                if probe_acc and probe_acc != prev_submission_acc:
                    submission_changed = True
                elif probe_filed and (prev_submission_filed is None or probe_filed > prev_submission_filed):
                    submission_changed = True

                # Refresh behavior:
                # - refresh_hours <= 0: always force deep ingest
                # - refresh_hours > 0: force only when probe age exceeds threshold
                force_refresh_due = True
                refresh_hours = int(DOCLOADER_FORCE_REFRESH_HOURS)
                if refresh_hours > 0 and prev_probe_at is not None:
                    force_refresh_due = (probe_at - prev_probe_at).total_seconds() >= (refresh_hours * 3600)

                should_deep_ingest = (
                    not DOCLOADER_INCREMENTAL_PROBE
                    or submission_changed
                    or force_refresh_due
                    or (prev_submission_acc is None and prev_submission_filed is None)
                )

                if DOCLOADER_INCREMENTAL_PROBE and not should_deep_ingest:
                    stage_counts["symbols_skipped_unchanged"] += 1
                    _push_detail(
                        {
                            "symbol": sym,
                            "status": "unchanged_skip",
                            "reason": "no_new_submission_and_refresh_not_due",
                            "latest_accn": probe_acc,
                            "latest_filed_at": probe_filed.isoformat() if probe_filed else None,
                            "ingest_version": DOCLOADER_INGEST_VERSION,
                        }
                    )
                    _upsert_doc_ingestion_state(
                        symbol=sym,
                        region=region,
                        last_submission_accession=probe_acc or prev_submission_acc,
                        last_submission_filed_at=probe_filed or prev_submission_filed,
                        last_facts_filed_at=prev_facts_filed,
                        last_facts_404_at=prev_facts_404_at,
                        last_probe_at=probe_at,
                        last_ingest_at=prev_last_ingest_at,
                    )
                    state_by_symbol[sym] = {
                        "last_submission_accession": probe_acc or prev_submission_acc,
                        "last_submission_filed_at": probe_filed or prev_submission_filed,
                        "last_facts_filed_at": prev_facts_filed,
                        "last_facts_404_at": prev_facts_404_at,
                        "last_probe_at": probe_at,
                        "last_ingest_at": prev_last_ingest_at,
                    }
                    _emit_running_checkpoint(current_symbol=sym, current_stage="unchanged_skip")
                    continue

                if not filings:
                    no_filings += 1
                    _push_detail({"symbol": sym, "status": "no_filings"})
                    filings = []

                stage_counts["filings_total"] += len(filings)
                already_ingested_accessions = _get_ingested_accessions_for_symbol(sym)
                filings_before_filter = len(filings)
                filings = [
                    f
                    for f in filings
                    if (f.accession_no or "").upper().strip() not in already_ingested_accessions
                ]
                stage_counts["filings_already_ingested"] += max(0, filings_before_filter - len(filings))
                stage_counts["filings_net_new"] += len(filings)

                sym_ins = 0
                sym_dup = 0
                sym_short = 0

                for f in filings:
                    stage = "filing_fetch"
                    html, used_url = _try_fetch_filing_html_with_fallback(sym, f)
                    stage_counts["filings_html_fetched"] += 1

                    stage = "extract"
                    content = extract_text_from_html(html)
                    stage_counts["filings_extracted"] += 1

                    offload_payloads: dict[str, Any] = {}
                    if DOCLOADER_OBJECT_STORE_ENABLED:
                        store_meta = {
                            "symbol": sym,
                            "form": f.form,
                            "accession_no": f.accession_no or "",
                            "target_run_ts": target.isoformat(),
                        }
                        if DOCLOADER_OBJECT_STORE_STORE_HTML and html:
                            stage_counts["object_store_upload_attempted"] += 1
                            try:
                                html_key = _docloader_object_store_key(
                                    symbol=sym,
                                    form=f.form,
                                    accession_no=f.accession_no,
                                    target_run_ts=target,
                                    kind="html",
                                )
                                html_ref = object_store.put_gzip_text(
                                    key=html_key,
                                    text=html,
                                    content_type="text/html; charset=utf-8",
                                    metadata=store_meta,
                                )
                                offload_payloads["html"] = {
                                    "backend": html_ref.get("backend"),
                                    "uri": html_ref.get("uri"),
                                    "key": html_ref.get("key"),
                                    "bucket": html_ref.get("bucket"),
                                    "size_bytes": html_ref.get("size_bytes"),
                                    "raw_size_bytes": html_ref.get("raw_size_bytes"),
                                    "content_encoding": html_ref.get("content_encoding"),
                                }
                                stage_counts["object_store_upload_success"] += 1
                            except Exception as e:
                                stage_counts["object_store_upload_failed"] += 1
                                log.warning(
                                    "Docloader object-store upload failed symbol=%s accession=%s kind=html err=%s",
                                    sym,
                                    f.accession_no,
                                    e,
                                )
                        if DOCLOADER_OBJECT_STORE_STORE_TEXT and content:
                            stage_counts["object_store_upload_attempted"] += 1
                            try:
                                text_key = _docloader_object_store_key(
                                    symbol=sym,
                                    form=f.form,
                                    accession_no=f.accession_no,
                                    target_run_ts=target,
                                    kind="text",
                                )
                                text_ref = object_store.put_gzip_text(
                                    key=text_key,
                                    text=content,
                                    content_type="text/plain; charset=utf-8",
                                    metadata=store_meta,
                                )
                                offload_payloads["text"] = {
                                    "backend": text_ref.get("backend"),
                                    "uri": text_ref.get("uri"),
                                    "key": text_ref.get("key"),
                                    "bucket": text_ref.get("bucket"),
                                    "size_bytes": text_ref.get("size_bytes"),
                                    "raw_size_bytes": text_ref.get("raw_size_bytes"),
                                    "content_encoding": text_ref.get("content_encoding"),
                                }
                                stage_counts["object_store_upload_success"] += 1
                            except Exception as e:
                                stage_counts["object_store_upload_failed"] += 1
                                log.warning(
                                    "Docloader object-store upload failed symbol=%s accession=%s kind=text err=%s",
                                    sym,
                                    f.accession_no,
                                    e,
                                )

                    # Extract Risk Factors + MD&A + Business sections BEFORE
                    # releasing html. 10-K (Items 1A/7/1) and 20-F (Items 3.D/
                    # 5/4) both populate ITEM_1A_RISK_FACTORS / ITEM_7_MDA /
                    # ITEM_1_BUSINESS rows so downstream readers (risk_
                    # factors_engine, opportunities_engine) work uniformly
                    # across US-domestic and foreign-private-issuer filings.
                    # Failure in ANY of the three does NOT block the main
                    # filing insert or the other section extractions.
                    item_1a_text: str | None = None
                    item_7_text: str | None = None
                    item_1_text: str | None = None
                    item_8_segment_text: str | None = None
                    # A9 (2026-05-20) — 10-Q Part I Item 2 MD&A. Quarterly
                    # equivalent of 10-K Item 7. Until now docloader was
                    # 10-K + 20-F only, leaving 10-Q MD&A unparsed and
                    # opportunities_engine bound to annual cadence.
                    item_2_10q_text: str | None = None
                    if f.form in ("10-K", "20-F") and html:
                        try:
                            if f.form == "20-F":
                                from app.engines.sec_section_parser import (
                                    extract_item_3d_risk_factors_20f as _x_risk,
                                    extract_item_5_mda_20f as _x_mda,
                                    extract_item_4_business_20f as _x_biz,
                                    extract_item_18_segment_20f as _x_seg,
                                )
                                # Phase H3 (2026-05-16) — foreign filers have
                                # segment notes in Item 18 ("Financial
                                # Statements"). Same numeric-table-density
                                # extractor as 10-K Item 8; persisted under
                                # the same `section='ITEM_8_SEGMENT_INFORMATION'`
                                # so downstream readers don't branch on form.
                            else:
                                from app.engines.sec_section_parser import (
                                    extract_item_1a as _x_risk,
                                    extract_item_7 as _x_mda,
                                    extract_item_1 as _x_biz,
                                    extract_item_8_segment as _x_seg,
                                )
                            if ITEM_1A_EXTRACTION_ENABLED:
                                try:
                                    item_1a_text = _x_risk(html)
                                    if item_1a_text:
                                        stage_counts["item_1a_extracted"] = (
                                            stage_counts.get("item_1a_extracted", 0) + 1
                                        )
                                except Exception as e:
                                    log.warning(
                                        "Item 1A/3.D extraction failed symbol=%s form=%s accession=%s err=%s",
                                        sym, f.form, f.accession_no, e,
                                    )
                            if ITEM_7_EXTRACTION_ENABLED:
                                try:
                                    item_7_text = _x_mda(html)
                                    if item_7_text:
                                        stage_counts["item_7_extracted"] = (
                                            stage_counts.get("item_7_extracted", 0) + 1
                                        )
                                except Exception as e:
                                    log.warning(
                                        "Item 7/5 extraction failed symbol=%s form=%s accession=%s err=%s",
                                        sym, f.form, f.accession_no, e,
                                    )
                            if ITEM_1_EXTRACTION_ENABLED:
                                try:
                                    item_1_text = _x_biz(html)
                                    if item_1_text:
                                        stage_counts["item_1_extracted"] = (
                                            stage_counts.get("item_1_extracted", 0) + 1
                                        )
                                except Exception as e:
                                    log.warning(
                                        "Item 1/4 extraction failed symbol=%s form=%s accession=%s err=%s",
                                        sym, f.form, f.accession_no, e,
                                    )
                            # Phase F — Item 8 Segment Information note
                            # (10-K only; 20-F deferred to a later phase).
                            if ITEM_8_SEGMENT_EXTRACTION_ENABLED and _x_seg is not None:
                                try:
                                    item_8_segment_text = _x_seg(html)
                                    if item_8_segment_text:
                                        stage_counts["item_8_segment_extracted"] = (
                                            stage_counts.get("item_8_segment_extracted", 0) + 1
                                        )
                                except Exception as e:
                                    log.warning(
                                        "Item 8 segment extraction failed symbol=%s form=%s accession=%s err=%s",
                                        sym, f.form, f.accession_no, e,
                                    )
                        except ImportError as e:
                            log.warning("sec_section_parser import failed: %s", e)

                    # A9 (2026-05-20) — 10-Q Part I Item 2 MD&A. Same
                    # extractor path style as the 10-K block above but
                    # gated on form='10-Q'. The structured section row
                    # persisted below (section='ITEM_2_MDA_10Q') is the
                    # quarterly analog of 'ITEM_7_MDA' — opportunities_
                    # engine reads both, preferring the most recent.
                    if f.form == "10-Q" and html and ITEM_7_EXTRACTION_ENABLED:
                        try:
                            from app.engines.sec_section_parser import (
                                extract_item_2_mda_10q as _x_mda_10q,
                            )
                            try:
                                item_2_10q_text = _x_mda_10q(html)
                                if item_2_10q_text:
                                    stage_counts["item_2_10q_extracted"] = (
                                        stage_counts.get("item_2_10q_extracted", 0) + 1
                                    )
                            except Exception as e:
                                log.warning(
                                    "10-Q Item 2 MD&A extraction failed symbol=%s accession=%s err=%s",
                                    sym, f.accession_no, e,
                                )
                        except ImportError as e:
                            log.warning("sec_section_parser (10-Q) import failed: %s", e)

                    html = None  # release asap

                    stage = "insert"
                    stage_counts["inserts_attempted"] += 1
                    insert_md: dict[str, Any] = {
                        "accession_no": f.accession_no,
                        "primary_document": f.primary_document,
                        "used_url": used_url,
                        "ingest_version": DOCLOADER_INGEST_VERSION,
                    }
                    if offload_payloads:
                        insert_md["object_store"] = offload_payloads
                    inserted, status = insert_company_doc_zero_embedding(
                        symbol=sym,
                        doc_type=f.form,
                        title=f"{sym} {f.form} {f.accession_no}",
                        source_url=used_url,
                        published_at=f.filed_at,
                        content=content,
                        target_run_ts=target,
                        section="FILING",
                        source="SEC",
                        metadata_json=insert_md,
                        content_hash_text=content,
                    )
                    content = None  # release asap

                    # Second row: Item 1A Risk Factors (10-K only).
                    # Uses a larger char budget so the section isn't
                    # truncated mid-paragraph — Item 1A on large-cap
                    # filings commonly runs 30-60k chars.
                    if item_1a_text:
                        try:
                            item_1a_md = {
                                "accession_no": f.accession_no,
                                "primary_document": f.primary_document,
                                "used_url": used_url,
                                "ingest_version": DOCLOADER_INGEST_VERSION,
                                "item_1a_source_chars": len(item_1a_text),
                            }
                            # Honor the per-section char budget.
                            item_1a_persist = item_1a_text[:ITEM_1A_DB_CONTENT_MAX_CHARS]
                            if len(item_1a_text) > ITEM_1A_DB_CONTENT_MAX_CHARS:
                                item_1a_md["db_content_trimmed"] = True
                            insert_company_doc_zero_embedding(
                                symbol=sym,
                                doc_type=f.form,
                                title=f"{sym} {f.form} {f.accession_no} Item 1A",
                                source_url=used_url,
                                published_at=f.filed_at,
                                content=item_1a_persist,
                                target_run_ts=target,
                                section="ITEM_1A_RISK_FACTORS",
                                source="SEC",
                                metadata_json=item_1a_md,
                                content_hash_text=item_1a_persist,
                                max_chars=ITEM_1A_DB_CONTENT_MAX_CHARS,
                            )
                            stage_counts["item_1a_inserted"] = (
                                stage_counts.get("item_1a_inserted", 0) + 1
                            )
                        except Exception as e:
                            log.warning(
                                "Item 1A insert failed symbol=%s accession=%s err=%s",
                                sym, f.accession_no, e,
                            )
                        item_1a_text = None  # release

                    # Third row: Item 7 MD&A (10-K only). The primary
                    # forward-looking management narrative — consumed
                    # by opportunities_engine to produce structured
                    # bull-side signals. Larger char budget (80k) because
                    # MD&A on mature filers can exceed Item 1A in length.
                    if item_7_text:
                        try:
                            item_7_md = {
                                "accession_no": f.accession_no,
                                "primary_document": f.primary_document,
                                "used_url": used_url,
                                "ingest_version": DOCLOADER_INGEST_VERSION,
                                "item_7_source_chars": len(item_7_text),
                            }
                            item_7_persist = item_7_text[:ITEM_7_DB_CONTENT_MAX_CHARS]
                            if len(item_7_text) > ITEM_7_DB_CONTENT_MAX_CHARS:
                                item_7_md["db_content_trimmed"] = True
                            insert_company_doc_zero_embedding(
                                symbol=sym,
                                doc_type=f.form,
                                title=f"{sym} {f.form} {f.accession_no} Item 7 MD&A",
                                source_url=used_url,
                                published_at=f.filed_at,
                                content=item_7_persist,
                                target_run_ts=target,
                                section="ITEM_7_MDA",
                                source="SEC",
                                metadata_json=item_7_md,
                                content_hash_text=item_7_persist,
                                max_chars=ITEM_7_DB_CONTENT_MAX_CHARS,
                            )
                            stage_counts["item_7_inserted"] = (
                                stage_counts.get("item_7_inserted", 0) + 1
                            )
                        except Exception as e:
                            log.warning(
                                "Item 7 insert failed symbol=%s accession=%s err=%s",
                                sym, f.accession_no, e,
                            )
                        item_7_text = None  # release

                    # Fourth row: Item 1 Business (10-K only). Secondary
                    # forward-looking content — TAM + growth strategy.
                    # Smaller char budget since Item 1 is typically more
                    # concise than MD&A.
                    if item_1_text:
                        try:
                            item_1_md = {
                                "accession_no": f.accession_no,
                                "primary_document": f.primary_document,
                                "used_url": used_url,
                                "ingest_version": DOCLOADER_INGEST_VERSION,
                                "item_1_source_chars": len(item_1_text),
                            }
                            item_1_persist = item_1_text[:ITEM_1_DB_CONTENT_MAX_CHARS]
                            if len(item_1_text) > ITEM_1_DB_CONTENT_MAX_CHARS:
                                item_1_md["db_content_trimmed"] = True
                            insert_company_doc_zero_embedding(
                                symbol=sym,
                                doc_type=f.form,
                                title=f"{sym} {f.form} {f.accession_no} Item 1 Business",
                                source_url=used_url,
                                published_at=f.filed_at,
                                content=item_1_persist,
                                target_run_ts=target,
                                section="ITEM_1_BUSINESS",
                                source="SEC",
                                metadata_json=item_1_md,
                                content_hash_text=item_1_persist,
                                max_chars=ITEM_1_DB_CONTENT_MAX_CHARS,
                            )
                            stage_counts["item_1_inserted"] = (
                                stage_counts.get("item_1_inserted", 0) + 1
                            )
                        except Exception as e:
                            log.warning(
                                "Item 1 insert failed symbol=%s accession=%s err=%s",
                                sym, f.accession_no, e,
                            )
                        item_1_text = None  # release

                    # A9 (2026-05-20) — 10-Q Item 2 MD&A row. Quarterly
                    # bull/bear MD&A. Persisted with section='ITEM_2_MDA_10Q'
                    # so opportunities_engine can pick the most recent
                    # MD&A regardless of form (10-K Item 7 vs 10-Q Item 2).
                    # Same char budget as Item 7. doc_type stays '10-Q' so
                    # provenance is unambiguous downstream.
                    if item_2_10q_text:
                        try:
                            item_2_md = {
                                "accession_no": f.accession_no,
                                "primary_document": f.primary_document,
                                "used_url": used_url,
                                "ingest_version": DOCLOADER_INGEST_VERSION,
                                "item_2_10q_source_chars": len(item_2_10q_text),
                            }
                            item_2_persist = item_2_10q_text[:ITEM_7_DB_CONTENT_MAX_CHARS]
                            if len(item_2_10q_text) > ITEM_7_DB_CONTENT_MAX_CHARS:
                                item_2_md["db_content_trimmed"] = True
                            insert_company_doc_zero_embedding(
                                symbol=sym,
                                doc_type=f.form,
                                title=f"{sym} {f.form} {f.accession_no} Item 2 MD&A",
                                source_url=used_url,
                                published_at=f.filed_at,
                                content=item_2_persist,
                                target_run_ts=target,
                                section="ITEM_2_MDA_10Q",
                                source="SEC",
                                metadata_json=item_2_md,
                                content_hash_text=item_2_persist,
                                max_chars=ITEM_7_DB_CONTENT_MAX_CHARS,
                            )
                            stage_counts["item_2_10q_inserted"] = (
                                stage_counts.get("item_2_10q_inserted", 0) + 1
                            )
                        except Exception as e:
                            log.warning(
                                "Item 2 10-Q insert failed symbol=%s accession=%s err=%s",
                                sym, f.accession_no, e,
                            )
                        item_2_10q_text = None  # release

                    # Fifth row: Item 8 Segment Information note (10-K only).
                    # Phase F — feeds segment_earnings_extractor with the
                    # canonical revenue + operating income + capex table per
                    # segment. This is the section that has the structured
                    # data, in contrast to Item 7 MD&A's narrative discussion.
                    if item_8_segment_text:
                        try:
                            item_8_seg_md = {
                                "accession_no": f.accession_no,
                                "primary_document": f.primary_document,
                                "used_url": used_url,
                                "ingest_version": DOCLOADER_INGEST_VERSION,
                                "item_8_segment_source_chars": len(item_8_segment_text),
                            }
                            item_8_seg_persist = item_8_segment_text[:ITEM_8_SEGMENT_DB_CONTENT_MAX_CHARS]
                            if len(item_8_segment_text) > ITEM_8_SEGMENT_DB_CONTENT_MAX_CHARS:
                                item_8_seg_md["db_content_trimmed"] = True
                            insert_company_doc_zero_embedding(
                                symbol=sym,
                                doc_type=f.form,
                                title=f"{sym} {f.form} {f.accession_no} Item 8 Segment Info",
                                source_url=used_url,
                                published_at=f.filed_at,
                                content=item_8_seg_persist,
                                target_run_ts=target,
                                section="ITEM_8_SEGMENT_INFORMATION",
                                source="SEC",
                                metadata_json=item_8_seg_md,
                                content_hash_text=item_8_seg_persist,
                                max_chars=ITEM_8_SEGMENT_DB_CONTENT_MAX_CHARS,
                            )
                            stage_counts["item_8_segment_inserted"] = (
                                stage_counts.get("item_8_segment_inserted", 0) + 1
                            )
                        except Exception as e:
                            log.warning(
                                "Item 8 segment insert failed symbol=%s accession=%s err=%s",
                                sym, f.accession_no, e,
                            )
                        item_8_segment_text = None  # release

                    if status == "inserted":
                        inserted_docs_total += 1
                        sym_ins += 1
                    elif status == "duplicate":
                        duplicates_docs += 1
                        sym_dup += 1
                    elif status == "too_short":
                        too_short_docs += 1
                        sym_short += 1

                    filing_i += 1
                    if GC_EVERY_N_FILINGS > 0 and (filing_i % GC_EVERY_N_FILINGS == 0):
                        gc.collect()

                # -------------------------
                # Facts channel (once per symbol)
                # -------------------------
                facts_ins = 0
                facts_dup = 0
                facts_seen = 0
                facts_fetch_skipped_reason: str | None = None

                if FACTS_ENABLED:
                    skip_facts_404_cooldown = False
                    skip_facts_min_fetch_window = False
                    if DOCLOADER_INCREMENTAL_PROBE and prev_facts_404_at is not None:
                        retry_hours = int(DOCLOADER_FACTS_404_RETRY_HOURS)
                        if retry_hours > 0:
                            retry_due = (probe_at - prev_facts_404_at).total_seconds() >= (retry_hours * 3600)
                        else:
                            retry_due = True
                        skip_facts_404_cooldown = (not submission_changed) and (not force_refresh_due) and (not retry_due)

                    if (
                        DOCLOADER_INCREMENTAL_PROBE
                        and (not submission_changed)
                        and (not force_refresh_due)
                        and prev_facts_filed is not None
                        and prev_probe_at is not None
                    ):
                        min_facts_hours = max(0, int(DOCLOADER_FACTS_MIN_FETCH_HOURS))
                        if min_facts_hours > 0:
                            elapsed_probe_hours = (probe_at - prev_probe_at).total_seconds() / 3600.0
                            skip_facts_min_fetch_window = elapsed_probe_hours < min_facts_hours

                    if skip_facts_404_cooldown:
                        facts_fetch_skipped_reason = "facts_404_cooldown"
                        facts_skipped_404_cooldown += 1
                        stage_counts["facts_skipped_404_cooldown"] += 1
                    elif skip_facts_min_fetch_window:
                        facts_fetch_skipped_reason = "facts_min_fetch_window"
                        facts_skipped_min_fetch_window += 1
                        stage_counts["facts_skipped_min_fetch_window"] += 1
                    else:
                        # Append-only facts policy:
                        # always fetch current facts for the symbol and rely on dedupe/upsert
                        # at insert time so existing rows are not re-ingested.
                        stage = "facts_fetch"
                        stage_counts["facts_fetch_attempted"] += 1

                        facts = _extract_fact_rows_for_symbol(sym, target_run_ts=target)
                        facts_seen = len(facts)
                        facts_rows_seen_total += facts_seen
                        stage_counts["facts_rows_seen"] += facts_seen

                        if facts:
                            stage = "facts_insert"
                            stage_counts["facts_inserts_attempted"] += len(facts)
                            facts_ins, facts_dup = insert_company_facts(facts=facts)
                            facts_inserted_total += facts_ins
                            facts_duplicates_total += facts_dup
                            latest_facts_filed = max(
                                (fr.filed for fr in facts if isinstance(fr.filed, datetime)),
                                default=None,
                            )
                            if latest_facts_filed is not None and (
                                current_facts_filed is None or latest_facts_filed > current_facts_filed
                            ):
                                current_facts_filed = latest_facts_filed

                        if sym in _COMPANYFACTS_404_SYMBOLS:
                            current_facts_404_at = probe_at
                        else:
                            current_facts_404_at = None

                if sym_ins > 0 or facts_ins > 0:
                    current_last_ingest_at = probe_at

                has_filer_evidence = bool(filings_before_filter > 0 or facts_seen > 0)
                if has_filer_evidence and sym in non_filer_by_symbol:
                    try:
                        _delete_non_filer_state(sym, region=region)
                        non_filer_by_symbol.pop(sym, None)
                    except Exception:
                        log.warning("Non-filer state delete failed symbol=%s", sym, exc_info=True)

                if filings_before_filter == 0 and current_facts_404_at is not None:
                    already_marked = sym in non_filer_by_symbol
                    try:
                        _upsert_non_filer_state(
                            symbol=sym,
                            region=region,
                            reason="runtime_no_submissions_plus_companyfacts_404",
                            source="runtime",
                            confidence=95,
                            ttl_hours=DOCLOADER_NON_FILER_TTL_HOURS,
                            metadata_json={"name": sym_name},
                        )
                        non_filer_by_symbol[sym] = {
                            "reason": "runtime_no_submissions_plus_companyfacts_404",
                            "source": "runtime",
                            "confidence": 95,
                            "metadata_json": {"name": sym_name},
                        }
                        if not already_marked:
                            symbols_marked_non_filer += 1
                            stage_counts["symbols_marked_non_filer"] += 1
                    except Exception:
                        log.warning("Non-filer runtime upsert failed symbol=%s", sym, exc_info=True)

                _push_detail(
                    {
                        "symbol": sym,
                        "status": "ok" if filings else "no_net_new_filings",
                        "docs_inserted": sym_ins,
                        "docs_duplicates": sym_dup,
                        "docs_too_short": sym_short,
                        "filings_seen": filings_before_filter,
                        "filings_net_new": len(filings),
                        "facts_rows_seen": facts_seen,
                        "facts_inserted": facts_ins,
                        "facts_duplicates": facts_dup,
                        "facts_fetch_skipped": facts_fetch_skipped_reason,
                        "ingest_version": DOCLOADER_INGEST_VERSION,
                    }
                )

                _upsert_doc_ingestion_state(
                    symbol=sym,
                    region=region,
                    last_submission_accession=probe_acc or prev_submission_acc,
                    last_submission_filed_at=probe_filed or prev_submission_filed,
                    last_facts_filed_at=current_facts_filed,
                    last_facts_404_at=current_facts_404_at,
                    last_probe_at=probe_at,
                    last_ingest_at=current_last_ingest_at,
                )
                state_by_symbol[sym] = {
                    "last_submission_accession": probe_acc or prev_submission_acc,
                    "last_submission_filed_at": probe_filed or prev_submission_filed,
                    "last_facts_filed_at": current_facts_filed,
                    "last_facts_404_at": current_facts_404_at,
                    "last_probe_at": probe_at,
                    "last_ingest_at": current_last_ingest_at,
                }

            except SecBlockedError as e:
                errors += 1
                errors_by_stage[stage] = errors_by_stage.get(stage, 0) + 1
                errors_by_type["SecBlockedError"] = errors_by_type.get("SecBlockedError", 0) + 1
                _push_detail(
                    {
                        "symbol": sym,
                        "status": "error",
                        "error_stage": stage,
                        "error_type": "SecBlockedError",
                        "error": str(e),
                        "ingest_version": DOCLOADER_INGEST_VERSION,
                    }
                )
                # In fail-fast mode, abort the whole run immediately on SEC cooldown/block.
                # Continuing symbol-by-symbol only inflates error counts and burns compute.
                if _SEC_COOLDOWN_MODE != "sleep":
                    raise
                # In sleep mode, continue; the next SEC call will honor cooldown sleep.
                gc.collect()
                try:
                    _upsert_doc_ingestion_state(
                        symbol=sym,
                        region=region,
                        last_submission_accession=probe_acc or prev_submission_acc,
                        last_submission_filed_at=probe_filed or prev_submission_filed,
                        last_facts_filed_at=current_facts_filed,
                        last_facts_404_at=current_facts_404_at,
                        last_probe_at=probe_at,
                        last_ingest_at=current_last_ingest_at,
                    )
                except Exception:
                    pass
            except Exception as e:
                errors += 1
                errors_by_stage[stage] = errors_by_stage.get(stage, 0) + 1
                et = e.__class__.__name__
                errors_by_type[et] = errors_by_type.get(et, 0) + 1

                log.exception("Docloader error symbol=%s stage=%s err=%s", sym, stage, e)
                _push_detail(
                    {
                        "symbol": sym,
                        "status": "error",
                        "error_stage": stage,
                        "error_type": et,
                        "error": str(e),
                        "trace": _truncate(traceback.format_exc(), 2000),
                        "ingest_version": DOCLOADER_INGEST_VERSION,
                    }
                )
                gc.collect()
                try:
                    _upsert_doc_ingestion_state(
                        symbol=sym,
                        region=region,
                        last_submission_accession=probe_acc or prev_submission_acc,
                        last_submission_filed_at=probe_filed or prev_submission_filed,
                        last_facts_filed_at=current_facts_filed,
                        last_facts_404_at=current_facts_404_at,
                        last_probe_at=probe_at,
                        last_ingest_at=current_last_ingest_at,
                    )
                except Exception:
                    pass
            finally:
                # Symbols are processed once per run; release any cached payload immediately.
                _COMPANYFACTS_CACHE.pop(sym, None)
                _COMPANYFACTS_404_SYMBOLS.discard(sym)

            _emit_running_checkpoint(current_symbol=sym, current_stage=stage)

        breakdown = {
            "path": "A",
            "channels": ["narrative", "facts"],
            "resume_enabled": bool(DOCLOADER_RESUME),
            "incremental_probe_enabled": bool(DOCLOADER_INCREMENTAL_PROBE),
            "ingest_version": DOCLOADER_INGEST_VERSION,
            "symbols_skipped_already_done": int(skipped_already_done),
            "symbols_skipped_existing_data": int(symbols_skipped_existing_data),
            "symbols_skipped_non_filer": int(symbols_skipped_non_filer),
            "symbols_marked_non_filer": int(symbols_marked_non_filer),
            "symbols_skipped_unchanged": int(stage_counts.get("symbols_skipped_unchanged") or 0),
            "symbols_skipped_probe_window": int(stage_counts.get("symbols_skipped_probe_window") or 0),
            "symbols_skipped_empty_submissions_cooldown": int(
                stage_counts.get("symbols_skipped_empty_submissions_cooldown") or 0
            ),
            "facts_skipped_404_cooldown": int(facts_skipped_404_cooldown),
            "facts_skipped_min_fetch_window": int(facts_skipped_min_fetch_window),
            "no_filings": int(no_filings),
            "too_short_skipped": int(too_short_docs),
            "duplicates_skipped": int(duplicates_docs),
            "errors": int(errors),
            "errors_by_stage": errors_by_stage,
            "errors_by_type": errors_by_type,
            "stage_counts": stage_counts,
            "facts": {
                "enabled": bool(FACTS_ENABLED),
                "years_back": int(FACTS_YEARS_BACK),
                "max_rows_per_symbol": int(FACTS_MAX_ROWS_PER_SYMBOL),
                "require_accn": bool(FACTS_REQUIRE_ACCN),
                "forms_filter": sorted(list(FACTS_FORMS)) if FACTS_FORMS else None,
                "concepts_allowlist_count": len(FACTS_CONCEPTS_ALLOW),
            },
            "rollup": {
                "docs_inserted_total": int(inserted_docs_total),
                "facts_inserted_total": int(facts_inserted_total),
                "facts_duplicates_total": int(facts_duplicates_total),
                "facts_rows_seen_total": int(facts_rows_seen_total),
            },
            "tunables": _docloader_tunables(top_n=lim, run_mode=run_mode),
            "details_tail": details,
        }

        _update_docloader_runs(
            run_ts,
            status="complete",
            symbols_processed=processed,
            inserted_total=inserted_docs_total,
            error=None,
            breakdown=breakdown,
        )

        return {
            "ok": True,
            "run_ts": run_ts.isoformat(),
            "target_run_ts": target.isoformat(),
            "status": "complete",
            "mode": run_mode,
            "symbols_processed": processed,
            "docs_inserted_total": inserted_docs_total,
            "docs_too_short_skipped": too_short_docs,
            "docs_duplicates_skipped": duplicates_docs,
            "facts_inserted_total": facts_inserted_total,
            "facts_rows_seen_total": facts_rows_seen_total,
            "facts_duplicates_total": facts_duplicates_total,
            "no_filings": no_filings,
            "errors": errors,
            "symbols_skipped_already_done": skipped_already_done,
            "symbols_skipped_existing_data": int(symbols_skipped_existing_data),
            "symbols_skipped_non_filer": int(symbols_skipped_non_filer),
            "symbols_marked_non_filer": int(symbols_marked_non_filer),
            "symbols_skipped_unchanged": int(stage_counts.get("symbols_skipped_unchanged") or 0),
            "symbols_skipped_probe_window": int(stage_counts.get("symbols_skipped_probe_window") or 0),
            "symbols_skipped_empty_submissions_cooldown": int(
                stage_counts.get("symbols_skipped_empty_submissions_cooldown") or 0
            ),
            "facts_skipped_404_cooldown": int(facts_skipped_404_cooldown),
            "facts_skipped_min_fetch_window": int(facts_skipped_min_fetch_window),
            "stage_counts": stage_counts,
            "ingest_version": DOCLOADER_INGEST_VERSION,
            "incremental_probe_enabled": bool(DOCLOADER_INCREMENTAL_PROBE),
        }

    except Exception as e:
        breakdown = {
            "path": "A",
            "channels": ["narrative", "facts"],
            "resume_enabled": bool(DOCLOADER_RESUME),
            "incremental_probe_enabled": bool(DOCLOADER_INCREMENTAL_PROBE),
            "ingest_version": DOCLOADER_INGEST_VERSION,
            "symbols_skipped_already_done": int(skipped_already_done),
            "symbols_skipped_existing_data": int(symbols_skipped_existing_data),
            "symbols_skipped_non_filer": int(symbols_skipped_non_filer),
            "symbols_marked_non_filer": int(symbols_marked_non_filer),
            "symbols_skipped_unchanged": int(stage_counts.get("symbols_skipped_unchanged") or 0),
            "symbols_skipped_probe_window": int(stage_counts.get("symbols_skipped_probe_window") or 0),
            "symbols_skipped_empty_submissions_cooldown": int(
                stage_counts.get("symbols_skipped_empty_submissions_cooldown") or 0
            ),
            "facts_skipped_404_cooldown": int(facts_skipped_404_cooldown),
            "facts_skipped_min_fetch_window": int(facts_skipped_min_fetch_window),
            "no_filings": int(no_filings),
            "too_short_skipped": int(too_short_docs),
            "duplicates_skipped": int(duplicates_docs),
            "errors": int(errors),
            "errors_by_stage": errors_by_stage,
            "errors_by_type": errors_by_type,
            "stage_counts": stage_counts,
            "rollup": {
                "docs_inserted_total": int(inserted_docs_total),
                "facts_inserted_total": int(facts_inserted_total),
                "facts_rows_seen_total": int(facts_rows_seen_total),
            },
            "tunables": _docloader_tunables(top_n=lim, run_mode=run_mode),
            "details_tail": details,
        }
        _update_docloader_runs(
            run_ts,
            status="failed",
            symbols_processed=processed,
            inserted_total=inserted_docs_total,
            error=str(e),
            breakdown=breakdown,
        )
        raise


def get_docloader_latest_meta() -> dict[str, Any] | None:
    """
    Returns latest docloader run meta (docs coverage + facts coverage):
      - ingest_version
      - coverage_docs: version-specific if ingest_version exists, else all
      - coverage_facts: version-specific if ingest_version exists, else all
    """
    ingestion_enabled = get_doc_ingestion_enabled()

    with get_engine().connect() as conn:
        r = conn.execute(
            text(
                """
                SELECT run_ts, target_run_ts, status, symbols_processed, inserted_total, error, breakdown_json
                FROM docloader_runs
                ORDER BY run_ts DESC
                LIMIT 1
                """
            )
        ).mappings().first()

        if not r:
            return {"ingestion_enabled": bool(ingestion_enabled)}

        latest_job_state = conn.execute(
            text(
                """
                SELECT status, last_error, started_at, updated_at, created_at
                FROM engine_run_state
                WHERE job_name = 'docloader.run_latest'
                ORDER BY COALESCE(updated_at, created_at) DESC
                LIMIT 1
                """
            )
        ).mappings().first()
        docloader_running = conn.execute(
            text(
                """
                SELECT COUNT(*) AS c
                FROM engine_run_state
                WHERE job_name = 'docloader.run_latest'
                  AND status = 'running'
                """
            )
        ).mappings().first()
        analyst_pipeline_running = conn.execute(
            text(
                """
                SELECT COUNT(*) AS c
                FROM engine_run_state
                WHERE job_name = 'analyst.pipeline'
                  AND status = 'running'
                """
            )
        ).mappings().first()

        bj = r.get("breakdown_json") or {}
        ingest_version = None
        if isinstance(bj, dict):
            ingest_version = bj.get("ingest_version")
            if not ingest_version and isinstance(bj.get("tunables"), dict):
                ingest_version = bj["tunables"].get("ingest_version")

        # docs coverage (all + version)
        cov_docs_all = conn.execute(
            text(
                """
                SELECT COUNT(DISTINCT symbol) AS symbols_with_docs,
                       COUNT(*) AS chunks_total
                FROM company_docs
                WHERE target_run_ts = :t
                """
            ),
            {"t": r["target_run_ts"]},
        ).mappings().first()

        cov_docs_version = None
        if ingest_version:
            cov_docs_version = conn.execute(
                text(
                    """
                    SELECT COUNT(DISTINCT symbol) AS symbols_with_docs,
                           COUNT(*) AS chunks_total
                    FROM company_docs
                    WHERE target_run_ts = :t
                      AND (metadata_json->>'ingest_version') = :v
                    """
                ),
                {"t": r["target_run_ts"], "v": ingest_version},
            ).mappings().first()

        # facts coverage (all + version)
        cov_facts_all = conn.execute(
            text(
                """
                SELECT COUNT(DISTINCT symbol) AS symbols_with_facts,
                       COUNT(*) AS rows_total
                FROM company_facts
                WHERE target_run_ts = :t
                """
            ),
            {"t": r["target_run_ts"]},
        ).mappings().first()

        cov_facts_version = None
        if ingest_version:
            cov_facts_version = conn.execute(
                text(
                    """
                    SELECT COUNT(DISTINCT symbol) AS symbols_with_facts,
                           COUNT(*) AS rows_total
                    FROM company_facts
                    WHERE target_run_ts = :t
                      AND ingest_version = :v
                    """
                ),
                {"t": r["target_run_ts"], "v": ingest_version},
            ).mappings().first()

    meta: dict[str, Any] = {
        "ingestion_enabled": bool(ingestion_enabled),
        "run_ts": r["run_ts"],
        "target_run_ts": r["target_run_ts"],
        "status": r["status"],
        "symbols_processed": int(r.get("symbols_processed") or 0),
        "inserted_total": int(r.get("inserted_total") or 0),
        "error": r.get("error"),
        "ingest_version": ingest_version,
        "coverage_docs": (
            {
                "symbols_with_docs": int((cov_docs_version or {}).get("symbols_with_docs") or 0),
                "chunks_total": int((cov_docs_version or {}).get("chunks_total") or 0),
            }
            if ingest_version
            else {
                "symbols_with_docs": int((cov_docs_all or {}).get("symbols_with_docs") or 0),
                "chunks_total": int((cov_docs_all or {}).get("chunks_total") or 0),
            }
        ),
        "coverage_docs_all_versions": {
            "symbols_with_docs": int((cov_docs_all or {}).get("symbols_with_docs") or 0),
            "chunks_total": int((cov_docs_all or {}).get("chunks_total") or 0),
        },
        "coverage_facts": (
            {
                "symbols_with_facts": int((cov_facts_version or {}).get("symbols_with_facts") or 0),
                "rows_total": int((cov_facts_version or {}).get("rows_total") or 0),
            }
            if ingest_version
            else {
                "symbols_with_facts": int((cov_facts_all or {}).get("symbols_with_facts") or 0),
                "rows_total": int((cov_facts_all or {}).get("rows_total") or 0),
            }
        ),
        "coverage_facts_all_versions": {
            "symbols_with_facts": int((cov_facts_all or {}).get("symbols_with_facts") or 0),
            "rows_total": int((cov_facts_all or {}).get("rows_total") or 0),
        },
    }

    if isinstance(bj, dict):
        for k in [
            "no_filings",
            "too_short_skipped",
            "duplicates_skipped",
            "errors",
            "errors_by_stage",
            "errors_by_type",
            "stage_counts",
            "tunables",
            "symbols_skipped_already_done",
            "symbols_skipped_existing_data",
            "symbols_skipped_non_filer",
            "symbols_marked_non_filer",
            "symbols_skipped_unchanged",
            "symbols_skipped_probe_window",
            "symbols_skipped_empty_submissions_cooldown",
            "facts_skipped_404_cooldown",
            "facts_skipped_min_fetch_window",
            "incremental_probe_enabled",
            "facts",
            "rollup",
        ]:
            if k in bj:
                meta[k] = bj.get(k)

    # Reconcile stale docloader_runs state with durable job timeout guard.
    # If durable state has already timed out/failed but docloader_runs remains "running",
    # surface the durable failure and persist the corrected status.
    has_running_docloader_job = int((docloader_running or {}).get("c") or 0) > 0
    if (
        isinstance(latest_job_state, dict)
        and str(meta.get("status") or "").lower() == "running"
        and not has_running_docloader_job
    ):
        durable_status = str(latest_job_state.get("status") or "").lower()
        durable_error = str(latest_job_state.get("last_error") or "")

        run_ts_dt = meta.get("run_ts") if isinstance(meta.get("run_ts"), datetime) else _safe_fromiso(str(meta.get("run_ts") or ""))
        state_updated_dt = _safe_fromiso(str(latest_job_state.get("updated_at") or "")) or _safe_fromiso(str(latest_job_state.get("created_at") or ""))
        same_or_newer = bool(run_ts_dt and state_updated_dt and state_updated_dt >= run_ts_dt)

        should_fail = durable_status == "error"
        should_complete = durable_status == "success"

        if same_or_newer and (should_fail or should_complete):
            if should_fail:
                meta["status"] = "failed"
                meta["error"] = durable_error or "durable_job_error"
            elif should_complete:
                meta["status"] = "complete"
                meta["error"] = None

            try:
                with get_engine().begin() as wconn:
                    wconn.execute(
                        text(
                            """
                            UPDATE docloader_runs
                            SET status = :status, error = :err
                            WHERE run_ts = :run_ts
                              AND status = 'running'
                            """
                        ),
                        {
                            "status": meta["status"],
                            "err": meta.get("error"),
                            "run_ts": meta.get("run_ts"),
                        },
                    )
            except Exception:
                # Non-fatal: API response already reflects reconciled status.
                pass

    # Fallback reconciliation: a docloader run can remain "running" without a
    # matching/newer durable docloader row (e.g. after process restart paths).
    # Apply the same timeout policy used by durable jobs to prevent indefinite
    # stale "running" status.
    if str(meta.get("status") or "").lower() == "running" and not has_running_docloader_job:
        try:
            max_minutes = DurableJobQueue._timeout_minutes_for("docloader.run_latest")
        except Exception:
            max_minutes = None

        run_ts_dt = meta.get("run_ts") if isinstance(meta.get("run_ts"), datetime) else _safe_fromiso(str(meta.get("run_ts") or ""))
        if max_minutes is not None and int(max_minutes) > 0 and run_ts_dt:
            age_min = (datetime.now(UTC) - run_ts_dt).total_seconds() / 60.0
            if age_min > float(max_minutes):
                timeout_err = f"timeout_guard_exceeded_{int(max_minutes)}m"
                meta["status"] = "failed"
                meta["error"] = timeout_err
                try:
                    with get_engine().begin() as wconn:
                        wconn.execute(
                            text(
                                """
                                UPDATE docloader_runs
                                SET status = 'failed', error = :err
                                WHERE run_ts = :run_ts
                                  AND status = 'running'
                                """
                            ),
                            {"err": timeout_err, "run_ts": meta.get("run_ts")},
                        )
                except Exception:
                    pass

    # Orphaned-running reconciliation:
    # If docloader meta says "running" but there is no active owning worker
    # (neither a running docloader durable job nor a running analyst.pipeline),
    # mark as failed after a short grace period.
    if str(meta.get("status") or "").lower() == "running":
        run_ts_dt = meta.get("run_ts") if isinstance(meta.get("run_ts"), datetime) else _safe_fromiso(str(meta.get("run_ts") or ""))
        durable_running = has_running_docloader_job or (
            isinstance(latest_job_state, dict) and str(latest_job_state.get("status") or "").lower() == "running"
        )
        pipeline_running = int((analyst_pipeline_running or {}).get("c") or 0) > 0
        has_active_owner = bool(durable_running or pipeline_running)
        orphan_grace_minutes = int(os.getenv("DOCLOADER_ORPHAN_GRACE_MINUTES", "30") or "30")
        if run_ts_dt and not has_active_owner:
            age_min = (datetime.now(UTC) - run_ts_dt).total_seconds() / 60.0
            if age_min > float(max(1, orphan_grace_minutes)):
                orphan_err = "orphaned_running_no_active_worker"
                meta["status"] = "failed"
                meta["error"] = orphan_err
                try:
                    with get_engine().begin() as wconn:
                        wconn.execute(
                            text(
                                """
                                UPDATE docloader_runs
                                SET status = 'failed', error = :err
                                WHERE run_ts = :run_ts
                                  AND status = 'running'
                                """
                            ),
                            {"err": orphan_err, "run_ts": meta.get("run_ts")},
                        )
                except Exception:
                    pass

    return meta


# -------------------------
# Public API: embedding backfill (narrative docs only)
# -------------------------
def _embed_text(text_in: str) -> list[float]:
    if not getattr(settings, "OPENAI_API_KEY", None):
        raise RuntimeError("OPENAI_API_KEY not configured; cannot backfill embeddings.")
    inp = (text_in or "")[: max(1000, EMBED_INPUT_CHARS)]
    resp = _oai.embeddings.create(model=settings.EMBED_MODEL, input=inp)
    vec = resp.data[0].embedding
    if not isinstance(vec, list) or len(vec) != 1536:
        raise RuntimeError(
            f"Embedding length mismatch: got {len(vec) if isinstance(vec, list) else type(vec)}"
        )
    return [float(x) for x in vec]


def backfill_doc_embeddings(
    *,
    target_run_ts: str | None = None,
    batch: int | None = None,
) -> dict[str, Any]:
    t = _safe_fromiso(target_run_ts) if target_run_ts else None
    b = int(batch) if batch and int(batch) > 0 else EMBED_BACKFILL_BATCH

    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, symbol, content, metadata_json
                FROM company_docs
                WHERE (metadata_json->>'embedding_status') = 'zero'
                  AND (:t IS NULL OR target_run_ts = :t)
                ORDER BY ingested_at ASC
                LIMIT :lim
                """
            ),
            {"t": t, "lim": b},
        ).mappings().all()

    if not rows:
        return {"ok": True, "embedded": 0, "batch": b, "target_run_ts": t.isoformat() if t else None}

    embedded = 0
    failed = 0
    last_err = None

    for r in rows:
        doc_id = r["id"]
        content = r.get("content") or ""
        md = r.get("metadata_json") if isinstance(r.get("metadata_json"), dict) else {}

        try:
            vec = _embed_text(content)
            md = dict(md or {})
            md["embedding_status"] = "ok"
            md["embedding_model"] = settings.EMBED_MODEL
            md["embedding_backfilled_at"] = _now_utc().isoformat()

            with get_engine().begin() as conn:
                conn.execute(
                    text(
                        """
                        UPDATE company_docs
                        SET embedding = :embedding,
                            metadata_json = CAST(:md AS jsonb)
                        WHERE id = :id
                        """
                    ),
                    {"embedding": vec, "md": json.dumps(md, default=str), "id": doc_id},
                )

            embedded += 1
            time.sleep(max(0.0, EMBED_SLEEP_SECONDS))

        except Exception as e:
            failed += 1
            last_err = str(e)
            md = dict(md or {})
            md["embedding_status"] = "error"
            md["embedding_error"] = str(e)
            md["embedding_error_at"] = _now_utc().isoformat()

            with get_engine().begin() as conn:
                conn.execute(
                    text(
                        """
                        UPDATE company_docs
                        SET metadata_json = CAST(:md AS jsonb)
                        WHERE id = :id
                        """
                    ),
                    {"md": json.dumps(md, default=str), "id": doc_id},
                )

            log.warning("Embedding backfill failed id=%s symbol=%s err=%s", doc_id, r.get("symbol"), e)

    return {
        "ok": True,
        "batch": b,
        "target_run_ts": t.isoformat() if t else None,
        "attempted": len(rows),
        "embedded": embedded,
        "failed": failed,
        "last_error": last_err,
    }


# ---------------------------------------------------------------------------
# Phase P3.1 (2026-05-12) — Force per-symbol ingest entrypoint.
#
# Context: the main `run_doc_loader_latest()` iterates over the discovery
# universe at a target `run_ts`. Symbols that weren't in the discovery
# shortlist at the time of the last sweep, or that match a non-filer
# heuristic, or that hit the MISSING_ONLY-mode skip when they already
# have at least one document, get permanently bypassed. This caused
# AIG (only a 2401-char 10-Q ingested), BAC (zero docs), and TEM
# (missing Item 1A section) to stall in a partial-ingest state.
#
# This wrapper bypasses the discovery loop and runs a single symbol
# through the same fetch + section-extract + persist pipeline that the
# main function uses, reusing the smaller helpers (ticker_to_cik,
# _fetch_recent_filings, _try_fetch_filing_html_with_fallback,
# sec_section_parser.*, insert_company_doc_zero_embedding). Safe to
# call from an ad-hoc shell session or a scheduler job.
# ---------------------------------------------------------------------------


def force_ingest_symbol(
    symbol: str,
    region: str = "us",
    *,
    forms: tuple[str, ...] = ("10-K", "10-Q", "20-F"),
    max_filings_per_form: int = 2,
    filings_override: list[FilingRef] | None = None,
) -> dict[str, Any]:
    """Force-ingest a single symbol's recent SEC filings, bypassing the
    discovery-universe selection and MISSING_ONLY skip.

    Returns a structured result dict with one entry per filing attempted:

        {"ok": True, "symbol": "AIG", "filings": [
            {"form": "10-K", "accession": "…", "status": "inserted",
             "sections": {"FILING": "inserted",
                          "ITEM_1A_RISK_FACTORS": "inserted",
                          "ITEM_7_MDA": "inserted",
                          "ITEM_1_BUSINESS": "inserted"}},
            …
        ]}

    Skips iXBRL filings (matches the main loader's behavior) and respects
    the existing per-section char budgets (ITEM_1A_DB_CONTENT_MAX_CHARS,
    ITEM_7_DB_CONTENT_MAX_CHARS, ITEM_1_DB_CONTENT_MAX_CHARS).

    `max_filings_per_form` caps how many of each form to ingest. Default
    2 means: pick the latest 2 × 10-K + latest 2 × 10-Q. Set to 1 for
    "just the latest". Passed as a per-form filter against the chronologically-
    sorted list returned by `_fetch_recent_filings`.

    Returns `{"ok": False, "error": "…"}` if CIK resolution fails or
    no eligible filings are found.
    """
    sym = symbol.strip().upper()
    if not sym:
        return {"ok": False, "error": "empty symbol"}

    if not get_doc_ingestion_enabled():
        return {"ok": False, "error": "Doc ingestion is disabled by toggle.",
                "ingestion_enabled": False}

    # CIK resolution. ticker_to_cik already caches its result; if it
    # returns None the symbol is genuinely not in SEC's ticker map.
    cik = ticker_to_cik(sym)
    if not cik:
        return {"ok": False, "symbol": sym, "error": f"no CIK for {sym} in SEC ticker map"}

    # Pull recent submissions and filter by requested forms.
    # `filings_override` lets the DEEP-history backfill (`_fetch_all_filings`) supply the
    # full accession list and reuse this section-writing pipeline verbatim.
    try:
        all_filings = filings_override if filings_override is not None else _fetch_recent_filings(sym)
    except SecBlockedError as e:
        return {"ok": False, "symbol": sym, "error": f"SEC cooldown: {e}"}
    except Exception as e:
        return {"ok": False, "symbol": sym, "error": f"submissions fetch failed: {e}"}

    if not all_filings:
        return {"ok": False, "symbol": sym, "error": "no filings returned from SEC submissions"}

    # Group by form, take the most-recent `max_filings_per_form` of each
    # form we care about. SEC submissions are already filed-date-descending,
    # so the first N of each form is the latest N.
    by_form: dict[str, list[FilingRef]] = {f: [] for f in forms}
    for f in all_filings:
        if f.form in by_form and len(by_form[f.form]) < max_filings_per_form:
            by_form[f.form].append(f)

    target_run_ts = _now_utc()  # this run IS the target
    results: list[dict[str, Any]] = []

    for form_key in forms:
        for filing in by_form[form_key]:
            entry: dict[str, Any] = {
                "form": filing.form,
                "accession": filing.accession_no,
                "filed_at": filing.filed_at.isoformat() if filing.filed_at else None,
                "sections": {},
            }
            try:
                html, used_url = _try_fetch_filing_html_with_fallback(sym, filing)
            except SecBlockedError as e:
                entry["status"] = "sec_blocked"
                entry["error"] = str(e)
                results.append(entry)
                continue
            except Exception as e:
                entry["status"] = "fetch_failed"
                entry["error"] = str(e)
                results.append(entry)
                continue

            # Note: we deliberately DON'T re-check iXBRL here. The
            # helper `_try_fetch_filing_html_with_fallback` already
            # raises-and-falls-back when the primary doc is iXBRL; if
            # the fallback path returns iXBRL anyway (modern 10-Ks are
            # all iXBRL by default), we want to process it. The main
            # loader at line 4520-4525 calls extract_text_from_html on
            # whatever the helper returns — tag-stripping handles iXBRL
            # namespace markup fine and yields readable narrative text.

            # Strip-tags first so the FILING-section row carries the
            # bulk narrative content (same approach as the main loader).
            # Use the module-level wrapper at line 1184 which supplies
            # HTML_PARSER + MAX_CONTENT_CHARS + _strip_nuls defaults.
            try:
                content = extract_text_from_html(html)
            except Exception as e:
                entry["status"] = "html_parse_failed"
                entry["error"] = str(e)
                results.append(entry)
                continue

            # Section extraction for 10-K / 20-F. Each section is
            # independently best-effort — failure on one doesn't block
            # the others.
            item_1a_text: str | None = None
            item_7_text: str | None = None
            item_1_text: str | None = None
            if filing.form in ("10-K", "20-F"):
                try:
                    if filing.form == "20-F":
                        from .sec_section_parser import (
                            extract_item_3d_risk_factors_20f as _x_risk,
                            extract_item_5_mda_20f as _x_mda,
                            extract_item_4_business_20f as _x_biz,
                        )
                    else:
                        from .sec_section_parser import (
                            extract_item_1a as _x_risk,
                            extract_item_7 as _x_mda,
                            extract_item_1 as _x_biz,
                        )
                    if ITEM_1A_EXTRACTION_ENABLED:
                        try:
                            item_1a_text = _x_risk(html)
                        except Exception as e:
                            log.warning(
                                "force_ingest: Item 1A/3.D extract failed sym=%s acc=%s err=%s",
                                sym, filing.accession_no, e,
                            )
                    if ITEM_7_EXTRACTION_ENABLED:
                        try:
                            item_7_text = _x_mda(html)
                        except Exception as e:
                            log.warning(
                                "force_ingest: Item 7/5 extract failed sym=%s acc=%s err=%s",
                                sym, filing.accession_no, e,
                            )
                    if ITEM_1_EXTRACTION_ENABLED:
                        try:
                            item_1_text = _x_biz(html)
                        except Exception as e:
                            log.warning(
                                "force_ingest: Item 1/4 extract failed sym=%s acc=%s err=%s",
                                sym, filing.accession_no, e,
                            )
                except ImportError as e:
                    log.warning("force_ingest: sec_section_parser import failed: %s", e)

            html = None  # release ASAP

            # 1) FILING-section row (bulk narrative)
            try:
                inserted, status = insert_company_doc_zero_embedding(
                    symbol=sym,
                    doc_type=filing.form,
                    title=f"{sym} {filing.form} {filing.accession_no}",
                    source_url=used_url,
                    published_at=filing.filed_at,
                    content=content,
                    target_run_ts=target_run_ts,
                    section="FILING",
                    source="SEC",
                    metadata_json={
                        "accession_no": filing.accession_no,
                        "primary_document": filing.primary_document,
                        "used_url": used_url,
                        "ingest_version": DOCLOADER_INGEST_VERSION,
                        "ingested_by": "force_ingest_symbol",
                    },
                    content_hash_text=content,
                )
                entry["sections"]["FILING"] = status
                entry["status"] = "inserted" if inserted else status
            except Exception as e:
                entry["sections"]["FILING"] = f"insert_failed: {e}"
                entry["status"] = "filing_insert_failed"

            content = None  # release

            # 2-4) Section rows (Item 1A / 7 / 1) — only when extracted.
            for sec_text, sec_label, sec_budget in (
                (item_1a_text, "ITEM_1A_RISK_FACTORS", ITEM_1A_DB_CONTENT_MAX_CHARS),
                (item_7_text, "ITEM_7_MDA", ITEM_7_DB_CONTENT_MAX_CHARS),
                (item_1_text, "ITEM_1_BUSINESS", ITEM_1_DB_CONTENT_MAX_CHARS),
            ):
                if not sec_text:
                    entry["sections"][sec_label] = "not_extracted"
                    continue
                try:
                    persisted = sec_text[:sec_budget]
                    md = {
                        "accession_no": filing.accession_no,
                        "primary_document": filing.primary_document,
                        "used_url": used_url,
                        "ingest_version": DOCLOADER_INGEST_VERSION,
                        "ingested_by": "force_ingest_symbol",
                        "section_source_chars": len(sec_text),
                    }
                    if len(sec_text) > sec_budget:
                        md["db_content_trimmed"] = True
                    _ins, _stat = insert_company_doc_zero_embedding(
                        symbol=sym,
                        doc_type=filing.form,
                        title=f"{sym} {filing.form} {filing.accession_no} {sec_label}",
                        source_url=used_url,
                        published_at=filing.filed_at,
                        content=persisted,
                        target_run_ts=target_run_ts,
                        section=sec_label,
                        source="SEC",
                        metadata_json=md,
                        content_hash_text=persisted,
                        max_chars=sec_budget,
                    )
                    entry["sections"][sec_label] = _stat
                except Exception as e:
                    entry["sections"][sec_label] = f"insert_failed: {e}"

            results.append(entry)

    # Companyfacts (XBRL) — separate channel. Reuse the existing helper.
    try:
        cf = _fetch_companyfacts(sym)
        entry_cf = {"channel": "companyfacts", "fetched": bool(cf)}
    except Exception as e:
        entry_cf = {"channel": "companyfacts", "error": str(e)[:120]}

    inserted_total = sum(1 for r in results if r.get("status") == "inserted")
    return {
        "ok": True,
        "symbol": sym,
        "cik": cik,
        "filings_attempted": len(results),
        "filings_inserted": inserted_total,
        "filings": results,
        "companyfacts": entry_cf,
    }
