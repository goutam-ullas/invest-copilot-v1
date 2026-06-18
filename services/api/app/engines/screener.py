from __future__ import annotations
import logging
import time
import json
import math
import os
import requests
import pandas as pd
import numpy as np
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional, Dict, List, Tuple
from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings
from ..core.user_scope import normalize_user_id
from ..data import market_data
from .screener_modules import math_utils as screener_math

log = logging.getLogger(__name__)

# ----------------------------
# Constants
# ----------------------------

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_REVENUE_KEYS = [
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
]
SEC_NET_INCOME_KEYS = ["NetIncomeLoss", "ProfitLoss"]
SEC_EQUITY_KEYS = [
    "StockholdersEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
]
SEC_SHARES_KEYS = ["CommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding"]
SEC_OPERATING_INCOME_KEYS = ["OperatingIncomeLoss"]
SEC_LT_DEBT_KEYS = ["LongTermDebt", "LongTermDebtNoncurrent"]
SEC_ST_DEBT_KEYS = ["ShortTermBorrowings", "DebtCurrent"]
SEC_CASH_KEYS = [
    "CashAndCashEquivalentsAtCarryingValue",
    "CashCashEquivalentsAndShortTermInvestments",
]

# Universe gates (Discovery)
MIN_PRICE = 5.0
MIN_MARKET_CAP = 500_000_000
MIN_DOLLAR_VOL_90D = 5_000_000
MIN_HISTORY_DAYS = 252  # ~1y trading days
DISCOVERY_HISTORY_LOOKBACK_DAYS = 550

# Universe size cap (Hybrid)
MAX_UNIVERSE_ROWS = int(os.getenv("SCREENER_MAX_UNIVERSE_ROWS", "2500") or "2500")
TOP_K_RESULTS = int(os.getenv("SCREENER_TOP_K_RESULTS", str(MAX_UNIVERSE_ROWS)) or str(MAX_UNIVERSE_ROWS))
TOP_K_SCORE_ROWS = MAX_UNIVERSE_ROWS
SCREENER_SKIP_HISTORY_ENRICH = os.getenv("SCREENER_SKIP_HISTORY_ENRICH", "1").lower() in {"1", "true", "yes"}
SCREENER_SKIP_SEC_FACTS = os.getenv("SCREENER_SKIP_SEC_FACTS", "1").lower() in {"1", "true", "yes"}

# A2 retention (2026-05-22) — screen_scores accumulates ~2,500 rows per
# daily run with no built-in cleanup. At default settings that's ~900K
# rows/year; user_screener_rankings is self-pruning (DELETE + INSERT
# per user) so it doesn't accumulate. The retention window covers
# our entire audit/debug needs and keeps row count bounded at ~2.5K *
# SCREENER_RETENTION_DAYS = ~75K rows steady-state at the default 30d.
# Set to 0 to disable pruning (testing / staging).
SCREENER_RETENTION_DAYS = int(os.getenv("SCREENER_RETENTION_DAYS", "30"))

# A-i / A-iii data-quality clamps (2026-05-22). ROE/margin clamps stop
# thin-equity accounting artifacts (e.g. distressed airlines) from blowing
# out the quality factor; the momentum clamp stops unadjusted-split / bad
# base-price symbols (e.g. a reported 5,000% 1y return) from contaminating
# the universe-wide z-score. All are tunable; defaults cover any
# legitimate value.
SCREENER_ROE_CLAMP = float(os.getenv("SCREENER_ROE_CLAMP", "100.0"))       # ±100% ROE (percentage points)
SCREENER_MARGIN_CLAMP = float(os.getenv("SCREENER_MARGIN_CLAMP", "100.0")) # ±100% margin (percentage points)
SCREENER_MOM_CLAMP_HI = float(os.getenv("SCREENER_MOM_CLAMP_HI", "5.0")) # +500% 1y return ceiling
SCREENER_DB_INSERT_CHUNK_SIZE = max(50, min(int(os.getenv("SCREENER_DB_INSERT_CHUNK_SIZE", "200") or "200"), 1000))
SCREENER_FINNHUB_ENRICH = os.getenv("SCREENER_FINNHUB_ENRICH", "1").lower() in {"1", "true", "yes"}
SCREENER_FINNHUB_ENRICH_MAX = int(os.getenv("SCREENER_FINNHUB_ENRICH_MAX", "500") or "500")

# Winsorization
WINSOR_P_LO = 0.05
WINSOR_P_HI = 0.95

# Momentum / trend
DMA_WINDOW = 200

# Risk blend
RISK_ALPHA_VOL = 0.5
RISK_ALPHA_DD = 0.5

# Rate limiting
SEC_MIN_INTERVAL_S = 0.25

# Screener modes
MODE_MARKET_LEADERS = "market_leaders"
MODE_CATEGORY_WINNERS = "category_winners"

MODE_LABELS = {
    MODE_MARKET_LEADERS: "Market Leaders",
    MODE_CATEGORY_WINNERS: "Category Winners",
}

DEFAULT_CONFIG = {
    "mode": MODE_CATEGORY_WINNERS,
    "mode_label": MODE_LABELS[MODE_CATEGORY_WINNERS],
    "region": "us",
    "w_growth": 0.2857,
    "w_mom": 0.1429,
    "w_value": 0.2857,
    "w_quality": 0.1429,
    "w_risk": 0.1429,
    "rationale": "Default configuration.",
    "only_sec_filings": False,  # kept for compatibility with your config table
}


# ----------------------------
# Utility: rate limiter
# ----------------------------

class _RateLimiter:
    def __init__(self, min_interval_s: float):
        self.min_interval_s = float(min_interval_s)
        self._last = 0.0

    def wait(self):
        now = time.time()
        dt = now - self._last
        if dt < self.min_interval_s:
            time.sleep(self.min_interval_s - dt)
        self._last = time.time()


sec_limiter = _RateLimiter(SEC_MIN_INTERVAL_S)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _to_float(x: Any) -> Optional[float]:
    return screener_math.to_float(x)


def _compute_peg(pe: Optional[float], eps_cagr_dec: Optional[float]) -> Optional[float]:
    """PEG = forward P/E ÷ EPS growth %. eps_cagr_dec is a decimal CAGR
    (0.15 = 15%). Undefined for non-positive P/E or non-positive growth
    (PEG is only meaningful for growing, profitable names) → return None."""
    if pe is None or eps_cagr_dec is None:
        return None
    if pe <= 0 or eps_cagr_dec <= 0:
        return None
    try:
        return round(pe / (eps_cagr_dec * 100.0), 4)
    except Exception:
        return None


def _coalesce_growth(fwd: Optional[float], rev_cagr: Optional[float]) -> Optional[float]:
    """Prefer forward EPS growth; fall back to revenue 3y CAGR."""
    return fwd if fwd is not None else rev_cagr


def _fetch_forward_eps_growth(engine, region: str = "us") -> dict:
    """Forward EPS growth per symbol = (FY2 − FY1) / |FY1| from the two
    nearest forward annual consensus EPS estimates (latest snapshot per
    period). The theoretically-correct PEG growth input (forward-looking,
    captures margins/dilution) — vs trailing revenue CAGR. Returns
    {symbol: growth_decimal}; growth is undefined for non-positive FY1
    earnings (omitted → caller falls back to rev_cagr_3y). Postgres SQL;
    empty dict on any error (graceful fallback)."""
    out: dict[str, float] = {}
    try:
        with engine.connect() as conn:
            today = conn.execute(text("SELECT to_char(now(),'YYYY-MM-DD')")).scalar()
            rows = conn.execute(text("""
                WITH dedup AS (
                    SELECT DISTINCT ON (symbol, period_end) symbol, period_end, eps_est_mean
                    FROM consensus_estimates
                    WHERE eps_est_mean IS NOT NULL AND period_end >= :today
                      AND region = :region
                    ORDER BY symbol, period_end, fetched_at DESC
                ),
                ranked AS (
                    SELECT symbol, period_end, eps_est_mean,
                           ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY period_end ASC) rn
                    FROM dedup
                )
                SELECT symbol,
                       MAX(CASE WHEN rn = 1 THEN eps_est_mean END) AS fy1,
                       MAX(CASE WHEN rn = 2 THEN eps_est_mean END) AS fy2
                FROM ranked WHERE rn <= 2 GROUP BY symbol
            """), {"today": today, "region": region}).fetchall()
            for sym, fy1, fy2 in rows:
                if fy1 is None or fy2 is None:
                    continue
                f1, f2 = float(fy1), float(fy2)
                if f1 > 0:
                    out[sym] = round((f2 - f1) / f1, 4)
    except Exception as e:
        log.warning("forward eps growth fetch failed: %s", e)
    return out


def resolve_market_cap(
    symbol: str,
    primary: Optional[float] = None,
    price: Optional[float] = None,
    shares_outstanding: Optional[float] = None,
) -> Optional[float]:
    """F2 — resilient market cap resolver.

    Try (in order):
      1. `primary` — whatever upstream extraction (FMP profile mktCap) found.
      2. FMP key-metrics `marketCap` field.
      3. Computed `price × shares_outstanding` (from caller, typically SEC
         company_facts shares_outstanding × the latest price).
      4. Prior `screen_results` row's `market_cap` if non-null. The previous
         pass's resolved value is a better default than NULL — concentration
         flags and screening filters should not silently drop a holding.

    Returns float (always > 0) or None when every path fails.
    """
    if primary is not None and primary > 0:
        return float(primary)

    # Step 2 — FMP key-metrics fallback. FMP profile sometimes returns null
    # for mktCap during regimes where one endpoint is stale; key-metrics is
    # a different endpoint that frequently has fresh values.
    try:
        from ..integrations import fmp as _fmp
        km = _fmp.get_market_cap_from_key_metrics(symbol)
        if km is not None and km > 0:
            return float(km)
    except Exception:
        pass

    # Step 3 — computed from supplied price × shares.
    if (price is not None and price > 0
            and shares_outstanding is not None and shares_outstanding > 0):
        return float(price) * float(shares_outstanding)

    # Step 4 — prior persisted screen_results row.
    try:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT market_cap FROM screen_results "
                "WHERE symbol = :sym AND market_cap IS NOT NULL "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"sym": symbol.upper()}).fetchone()
            if row and row[0] is not None and row[0] > 0:
                return float(row[0])
    except Exception:
        pass

    return None


def _safe_div(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return screener_math.safe_div(a, b)


def _safe_zscore(s: pd.Series) -> pd.Series:
    return screener_math.safe_zscore(s)


def _winsorize(s: pd.Series, p_lo=WINSOR_P_LO, p_hi=WINSOR_P_HI) -> pd.Series:
    return screener_math.winsorize(s, p_lo=p_lo, p_hi=p_hi)


def normalize_mode(mode: Optional[str]) -> str:
    m = (mode or "").strip().lower()
    if m in (MODE_MARKET_LEADERS, MODE_CATEGORY_WINNERS):
        return m
    return MODE_CATEGORY_WINNERS


def normalize_region(region: Optional[str]) -> str:
    r = (region or "").strip().lower()
    if r in ("us", "india"):
        return r
    return "us"


def _risk_band(vol_1y: Any) -> str:
    return screener_math.risk_band(vol_1y)


def _chunked_rows(rows: list[dict], chunk_size: int) -> list[list[dict]]:
    if not rows:
        return []
    n = max(1, int(chunk_size or 1))
    return [rows[i : i + n] for i in range(0, len(rows), n)]


def _table_columns(table: str) -> set[str]:
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema='public' AND table_name=:t
                """
            ),
            {"t": table},
        ).fetchall()
    return {r[0] for r in rows}


def _has_unique_index_for_columns(table: str, columns: list[str]) -> bool:
    """
    True when a unique/primary-key index exists for the exact ordered column list.
    Needed before using ON CONFLICT(column_list), which requires an inferable index.
    """
    target = [str(c).lower() for c in columns]
    engine = get_engine()
    with engine.connect() as conn:
        if engine.dialect.name == "sqlite":
            try:
                idx_rows = conn.execute(text(f"PRAGMA index_list({table})")).mappings().all()
            except Exception:
                return False
            for idx in idx_rows:
                if not bool(idx.get("unique")):
                    continue
                idx_name = str(idx.get("name") or "").strip()
                if not idx_name:
                    continue
                try:
                    info_rows = conn.execute(text(f"PRAGMA index_info({idx_name})")).mappings().all()
                except Exception:
                    continue
                cols = [str(r.get("name") or "").lower() for r in info_rows]
                if cols == target:
                    return True
            return False

        try:
            rows = conn.execute(
                text(
                    """
                    SELECT
                      ix.indisunique AS is_unique,
                      array_agg(a.attname ORDER BY k.n) AS cols
                    FROM pg_class t
                    JOIN pg_namespace ns
                      ON ns.oid = t.relnamespace
                    JOIN pg_index ix
                      ON ix.indrelid = t.oid
                    JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY AS k(attnum, n)
                      ON TRUE
                    JOIN pg_attribute a
                      ON a.attrelid = t.oid AND a.attnum = k.attnum
                    WHERE ns.nspname = 'public'
                      AND t.relname = :t
                    GROUP BY ix.indexrelid, ix.indisunique
                    """
                ),
                {"t": table},
            ).mappings().all()
        except Exception:
            return False

        for r in rows:
            if not bool(r.get("is_unique")):
                continue
            cols = [str(c).lower() for c in (r.get("cols") or [])]
            if cols == target:
                return True
        return False


def _ensure_screener_config_region_column() -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text("ALTER TABLE screener_config ADD COLUMN IF NOT EXISTS region TEXT")
        )
        conn.execute(
            text("ALTER TABLE screener_config ADD COLUMN IF NOT EXISTS user_id TEXT")
        )
        conn.execute(
            text("UPDATE screener_config SET region = :region WHERE region IS NULL OR region = ''"),
            {"region": "us"},
        )
        conn.execute(
            text("UPDATE screener_config SET user_id = :user_id WHERE user_id IS NULL OR user_id = ''"),
            {"user_id": normalize_user_id(None)},
        )


def _ensure_screener_runs_region_column() -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text("ALTER TABLE screener_runs ADD COLUMN IF NOT EXISTS region TEXT")
        )
        conn.execute(
            text("ALTER TABLE screener_runs ADD COLUMN IF NOT EXISTS user_id TEXT")
        )
        conn.execute(
            text("UPDATE screener_runs SET region = :region WHERE region IS NULL OR region = ''"),
            {"region": "us"},
        )
        conn.execute(
            text("UPDATE screener_runs SET user_id = :user_id WHERE user_id IS NULL OR user_id = ''"),
            {"user_id": normalize_user_id(None)},
        )
        conn.execute(text("ALTER TABLE screener_runs ADD COLUMN IF NOT EXISTS symbols_total INTEGER"))
        conn.execute(text("ALTER TABLE screener_runs ADD COLUMN IF NOT EXISTS symbols_processed INTEGER"))
        conn.execute(text("ALTER TABLE screener_runs ADD COLUMN IF NOT EXISTS enrich_failures INTEGER"))
        conn.execute(text("ALTER TABLE screener_runs ADD COLUMN IF NOT EXISTS last_symbol TEXT"))
        conn.execute(text("ALTER TABLE screener_runs ADD COLUMN IF NOT EXISTS heartbeat_at TIMESTAMPTZ"))
        conn.execute(text("ALTER TABLE screener_runs ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ"))


def _ensure_screen_results_region_column() -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text("ALTER TABLE screen_results ADD COLUMN IF NOT EXISTS region TEXT")
        )
        conn.execute(
            text("ALTER TABLE screen_results ADD COLUMN IF NOT EXISTS user_id TEXT")
        )
        conn.execute(
            text("UPDATE screen_results SET region = :region WHERE region IS NULL OR region = ''"),
            {"region": "us"},
        )
        conn.execute(
            text("UPDATE screen_results SET user_id = :user_id WHERE user_id IS NULL OR user_id = ''"),
            {"user_id": normalize_user_id(None)},
        )
        conn.execute(text("ALTER TABLE screen_results ADD COLUMN IF NOT EXISTS price DOUBLE PRECISION"))
        conn.execute(text("ALTER TABLE screen_results ADD COLUMN IF NOT EXISTS dollar_vol_90d DOUBLE PRECISION"))
        conn.execute(text("ALTER TABLE screen_results ADD COLUMN IF NOT EXISTS eligibility_status TEXT"))
        conn.execute(text("ALTER TABLE screen_results ADD COLUMN IF NOT EXISTS eligibility_reason TEXT"))
        # 2026-05-23 — row_kind separator (A2) + literal GARP metrics (B).
        conn.execute(text("ALTER TABLE screen_results ADD COLUMN IF NOT EXISTS row_kind TEXT DEFAULT 'factor'"))
        conn.execute(text("ALTER TABLE screen_results ADD COLUMN IF NOT EXISTS peg DOUBLE PRECISION"))
        conn.execute(text("ALTER TABLE screen_results ADD COLUMN IF NOT EXISTS roic DOUBLE PRECISION"))
        conn.execute(text("ALTER TABLE screen_results ADD COLUMN IF NOT EXISTS eps_growth DOUBLE PRECISION"))


def _ensure_screen_scores_table() -> None:
    """
    Persist broader hybrid rankings so advisor can ground ticker questions even when
    symbols are outside the top-K shortlist written to screen_results.
    """
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS screen_scores (
                    run_ts TIMESTAMPTZ NOT NULL,
                    user_id TEXT NOT NULL,
                    region TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    name TEXT,
                    sector TEXT,
                    industry TEXT,
                    country TEXT,
                    currency TEXT,
                    market_cap DOUBLE PRECISION,
                    pe_fwd DOUBLE PRECISION,
                    ps_fwd DOUBLE PRECISION,
                    ev_ebitda DOUBLE PRECISION,
                    rev_cagr_3y DOUBLE PRECISION,
                    eps_cagr_3y DOUBLE PRECISION,
                    ebitda_margin DOUBLE PRECISION,
                    roe DOUBLE PRECISION,
                    net_debt_ebitda DOUBLE PRECISION,
                    vol_1y DOUBLE PRECISION,
                    drawdown_1y DOUBLE PRECISION,
                    div_yield DOUBLE PRECISION,
                    mom_12m DOUBLE PRECISION,
                    score_value DOUBLE PRECISION,
                    score_growth DOUBLE PRECISION,
                    score_quality DOUBLE PRECISION,
                    score_risk DOUBLE PRECISION,
                    score_momentum DOUBLE PRECISION,
                    score_total DOUBLE PRECISION,
                    risk_band TEXT,
                    style_value DOUBLE PRECISION,
                    style_growth DOUBLE PRECISION,
                    style_quality DOUBLE PRECISION,
                    style_momentum DOUBLE PRECISION,
                    notes TEXT,
                    net_income DOUBLE PRECISION,
                    cik TEXT,
                    score_sector_neutral_value DOUBLE PRECISION,
                    score_sector_neutral_mom DOUBLE PRECISION,
                    mode TEXT,
                    mode_label TEXT,
                    w_growth DOUBLE PRECISION,
                    w_mom DOUBLE PRECISION,
                    w_value DOUBLE PRECISION,
                    w_quality DOUBLE PRECISION,
                    w_risk DOUBLE PRECISION,
                    rationale TEXT,
                    rank INTEGER,
                    universe_run_ts TIMESTAMPTZ,
                    data_cutoff TIMESTAMPTZ,
                    PRIMARY KEY (run_ts, user_id, region, symbol)
                )
                """
            )
        )
        conn.execute(text("ALTER TABLE screen_scores ADD COLUMN IF NOT EXISTS user_id TEXT"))
        conn.execute(
            text("UPDATE screen_scores SET user_id = :user_id WHERE user_id IS NULL OR user_id = ''"),
            {"user_id": normalize_user_id(None)},
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_screen_scores_region_run ON screen_scores(region, run_ts DESC)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_screen_scores_user_region_run ON screen_scores(user_id, region, run_ts DESC)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_screen_scores_symbol_run ON screen_scores(symbol, run_ts DESC)"))


# A3 emergency-fallback universe (2026-05-22) — last-resort seed list
# of US mega-caps used when `screen_universe` is empty (upstream
# discovery failed / table truncated). Without this fallback the
# screener silently produced zero rows, which then drained every
# downstream surface — Opportunities UI, scenario_prior, LA candidate
# pool — with no alert beyond the "screen_universe empty" log line.
# We pick names that are universally tradable so the screener always
# produces SOMETHING; the discovery step's next successful run will
# replace this with its full ~2,500-symbol universe.
_EMERGENCY_FALLBACK_US_SEED: tuple[str, ...] = (
    "AAPL", "MSFT", "GOOGL", "GOOG", "AMZN", "NVDA", "META", "TSLA",
    "BRK-B", "AVGO", "JPM", "LLY", "UNH", "V", "XOM", "WMT", "MA",
    "JNJ", "PG", "HD", "ORCL", "COST", "ABBV", "BAC", "MRK", "CRM",
    "CVX", "NFLX", "KO", "ADBE", "PEP", "AMD", "TMO", "MCD", "CSCO",
    "ABT", "ACN", "WFC", "LIN", "DIS", "INTC", "VZ", "QCOM", "TXN",
    "IBM", "NEE", "BMY", "PM", "AMGN", "RTX",
)


def _emergency_fallback_universe(region: str) -> "pd.DataFrame":
    """Return a static seed of US mega-caps when screen_universe is
    empty. Returns empty DataFrame for non-US regions (we don't
    maintain a static India fallback). Caller still has to do the
    OHLC enrichment + factor scoring; this just provides a non-empty
    starting point so the screener doesn't silently produce zero rows."""
    if normalize_region(region) != "us":
        return pd.DataFrame()
    return pd.DataFrame([
        {"symbol": s, "country": "United States", "currency": "USD"}
        for s in _EMERGENCY_FALLBACK_US_SEED
    ])


# B2 (2026-05-22) — sector-neutral z-score with global-cohort fallback
# for symbols whose sector is "Unknown" or whose sector cohort is too
# small to compute a stable z. Pre-fix, `.groupby("Unknown").transform(_safe_zscore)`
# treated each Unknown-sector symbol as a 1-element group → std=NaN →
# z=NaN → fillna(0). That silently de-weighted micro-caps, ADRs, and
# recent IPOs that FMP couldn't classify.
# `safe_zscore` returns all-zeros for cohorts smaller than this size
# (see screener_modules/math_utils.py). We mirror that threshold here
# so the fallback kicks in BEFORE safe_zscore silently collapses a
# small-cohort symbol's z to 0.
_MIN_SECTOR_COHORT_FOR_Z = 5


def _rank_normal(s: "pd.Series") -> "pd.Series":
    """B-i (2026-05-22) — van der Waerden rank-normal score.

    Maps each value's rank-percentile through the inverse-normal CDF.
    Robust to outliers (like winsorize) BUT preserves tail ordering
    (unlike winsorize+zscore, which clips the top ~5% to a single value
    so the best growth names become indistinguishable — observed:
    20 symbols all at score_growth=3.1216).

    Returns 0 for cohorts smaller than the z-score min sample so the
    behavior matches `safe_zscore` for degenerate groups.
    """
    import numpy as _np
    from statistics import NormalDist as _NormalDist

    vals = pd.to_numeric(s, errors="coerce")
    n = int(vals.notna().sum())
    if n < _MIN_SECTOR_COHORT_FOR_Z:
        return pd.Series(_np.zeros(len(s)), index=s.index)
    ranks = vals.rank(method="average", na_option="keep")
    pct = ((ranks - 0.5) / n).clip(lower=0.001, upper=0.999)
    nd = _NormalDist()
    return pct.apply(lambda p: nd.inv_cdf(float(p)) if pd.notna(p) else _np.nan)


def _sector_score_with_global_fallback(
    series: "pd.Series", sectors: "pd.Series", scorer=None,
) -> "pd.Series":
    """Compute a sector-neutral score; fall back to global score for
    rows where the sector cohort is degenerate.

    `scorer` is the per-cohort transform (default `_safe_zscore`; pass
    `_rank_normal` for the growth factor to avoid the winsorize tie
    pile-up). Both scorers return 0 for sub-_MIN_SECTOR_COHORT_FOR_Z
    cohorts, so the fallback condition is identical.

    Two failure modes trigger the global fallback:
      - sector score is NaN (the cohort's std was NaN — all-missing inputs)
      - sector cohort has fewer than 5 members

    Pure-function; safe to call multiple times on the same inputs.
    """
    fn = scorer or _safe_zscore
    sector_v = series.groupby(sectors).transform(fn)
    global_v = fn(series)
    sector_sizes = sectors.groupby(sectors).transform("size")
    use_global = sector_v.isna() | (sector_sizes < _MIN_SECTOR_COHORT_FOR_Z)
    return sector_v.where(~use_global, global_v)


# Back-compat alias — existing callers pass no scorer (defaults to z-score).
def _sector_z_with_global_fallback(
    series: "pd.Series", sectors: "pd.Series",
) -> "pd.Series":
    return _sector_score_with_global_fallback(series, sectors, scorer=_safe_zscore)


def _load_universe_from_table(table: str, symbol_col: str) -> list[dict[str, Any]]:
    cols = _table_columns(table)
    selectable = [f"{symbol_col} AS symbol"]
    optional = ["name", "sector", "industry", "country", "currency", "market_cap"]
    selectable.extend([c for c in optional if c in cols])
    select_sql = ",\n                  ".join(selectable)
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT
                  {select_sql}
                FROM {table}
                WHERE {symbol_col} IS NOT NULL AND {symbol_col} <> ''
                """
            )
        ).mappings().all()
    return [dict(r) for r in rows]


def _region_universe_filter_sql(region: str, universe_cols: set[str]) -> tuple[str, dict[str, Any]]:
    """
    Build a defensive region filter for shared screen_universe reads.
    US runs must not ingest India (.NS) symbols; India runs should include them.
    """
    has_country = "country" in universe_cols
    has_symbol = "symbol" in universe_cols
    r = normalize_region(region)

    clauses: list[str] = []
    params: dict[str, Any] = {}

    if r == "india":
        if has_country and has_symbol:
            clauses.append(
                "(UPPER(COALESCE(country, '')) = 'INDIA' OR UPPER(symbol) LIKE :india_suffix)"
            )
            params["india_suffix"] = "%.NS"
        elif has_country:
            clauses.append("UPPER(COALESCE(country, '')) = 'INDIA'")
        elif has_symbol:
            clauses.append("UPPER(symbol) LIKE :india_suffix")
            params["india_suffix"] = "%.NS"
    else:
        if has_country:
            clauses.append("UPPER(COALESCE(country, '')) <> 'INDIA'")
        if has_symbol:
            clauses.append("UPPER(symbol) NOT LIKE :india_suffix")
            params["india_suffix"] = "%.NS"

    if not clauses:
        return "", {}
    return " WHERE " + " AND ".join(clauses), params


def _normalize_india_symbol(symbol: str) -> str:
    s = (symbol or "").strip().upper()
    if not s:
        return s
    if "." in s:
        return s
    return f"{s}.NS"


def _row_matches_region(symbol: str, country: str | None, region: str) -> bool:
    sym = str(symbol or "").upper().strip()
    ctry = str(country or "").upper().strip()
    if normalize_region(region) == "india":
        return ctry == "INDIA" or sym.endswith(".NS")
    return (ctry != "INDIA") and (not sym.endswith(".NS"))


# ----------------------------
# DB config helpers
# ----------------------------

def _insert_screener_run_start(
    run_ts: datetime,
    mode: str,
    mode_label: str,
    region: str,
    user_id: str,
    universe_run_ts: datetime | None,
    data_cutoff: datetime,
    w_growth: float,
    w_mom: float,
    w_value: float,
    w_quality: float,
    w_risk: float,
    rationale: str,
    symbols_total: int | None = None,
):
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO screener_runs
                  (run_ts, mode, mode_label, region, user_id, status, started_at, universe_run_ts, data_cutoff,
                   w_growth, w_mom, w_value, w_quality, w_risk, rationale,
                   symbols_total, symbols_processed, enrich_failures, last_symbol, heartbeat_at, updated_at)
                VALUES
                  (:run_ts, :mode, :mode_label, :region, :user_id, 'running', now(), :universe_run_ts, :data_cutoff,
                   :w_growth, :w_mom, :w_value, :w_quality, :w_risk, :rationale,
                   :symbols_total, 0, 0, NULL, now(), now())
                ON CONFLICT (run_ts) DO NOTHING
                """
            ),
            {
                "run_ts": run_ts,
                "mode": mode,
                "mode_label": mode_label,
                "region": region,
                "user_id": normalize_user_id(user_id),
                "universe_run_ts": universe_run_ts,
                "data_cutoff": data_cutoff,
                "w_growth": w_growth,
                "w_mom": w_mom,
                "w_value": w_value,
                "w_quality": w_quality,
                "w_risk": w_risk,
                "rationale": rationale,
                "symbols_total": int(symbols_total) if symbols_total is not None else None,
            },
        )


def _update_screener_run_complete(
    run_ts: datetime,
    user_id: str,
    rows_written: int,
    top_symbol: str | None,
    top_name: str | None,
    top_score: float | None,
    top_risk_band: str | None,
    symbols_processed: int | None = None,
    symbols_total: int | None = None,
    enrich_failures: int | None = None,
    last_symbol: str | None = None,
):
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE screener_runs
                SET status='complete',
                    completed_at=now(),
                    rows_written=:rows_written,
                    top_symbol=:top_symbol,
                    top_name=:top_name,
                    top_score=:top_score,
                    top_risk_band=:top_risk_band,
                    symbols_processed=COALESCE(:symbols_processed, symbols_processed),
                    symbols_total=COALESCE(:symbols_total, symbols_total),
                    enrich_failures=COALESCE(:enrich_failures, enrich_failures),
                    last_symbol=COALESCE(:last_symbol, last_symbol),
                    heartbeat_at=now(),
                    updated_at=now()
                WHERE run_ts=:run_ts
                  AND user_id=:user_id
                """
            ),
            {
                "run_ts": run_ts,
                "user_id": normalize_user_id(user_id),
                "rows_written": rows_written,
                "top_symbol": top_symbol,
                "top_name": top_name,
                "top_score": top_score,
                "top_risk_band": top_risk_band,
                "symbols_processed": symbols_processed,
                "symbols_total": symbols_total,
                "enrich_failures": enrich_failures,
                "last_symbol": last_symbol,
            },
        )


def _update_screener_run_failed(
    run_ts: datetime,
    user_id: str,
    err: str,
    *,
    symbols_processed: int | None = None,
    symbols_total: int | None = None,
    enrich_failures: int | None = None,
    last_symbol: str | None = None,
):
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE screener_runs
                SET status='failed',
                    completed_at=now(),
                    error=:error,
                    symbols_processed=COALESCE(:symbols_processed, symbols_processed),
                    symbols_total=COALESCE(:symbols_total, symbols_total),
                    enrich_failures=COALESCE(:enrich_failures, enrich_failures),
                    last_symbol=COALESCE(:last_symbol, last_symbol),
                    heartbeat_at=now(),
                    updated_at=now()
                WHERE run_ts=:run_ts
                  AND user_id=:user_id
                """
            ),
            {
                "run_ts": run_ts,
                "user_id": normalize_user_id(user_id),
                "error": err[:2000],
                "symbols_processed": symbols_processed,
                "symbols_total": symbols_total,
                "enrich_failures": enrich_failures,
                "last_symbol": last_symbol,
            },
        )


def _heartbeat_screener_run(
    run_ts: datetime,
    user_id: str,
    *,
    symbols_processed: int,
    symbols_total: int | None = None,
    enrich_failures: int | None = None,
    last_symbol: str | None = None,
) -> None:
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE screener_runs
                SET symbols_processed=:symbols_processed,
                    symbols_total=COALESCE(:symbols_total, symbols_total),
                    enrich_failures=COALESCE(:enrich_failures, enrich_failures),
                    last_symbol=COALESCE(:last_symbol, last_symbol),
                    heartbeat_at=now(),
                    updated_at=now()
                WHERE run_ts=:run_ts
                  AND user_id=:user_id
                  AND status='running'
                """
            ),
            {
                "run_ts": run_ts,
                "user_id": normalize_user_id(user_id),
                "symbols_processed": int(max(0, symbols_processed)),
                "symbols_total": int(symbols_total) if symbols_total is not None else None,
                "enrich_failures": int(max(0, enrich_failures)) if enrich_failures is not None else None,
                "last_symbol": last_symbol,
            },
        )


def get_screener_latest_meta(region: str | None = None, user_id: str | None = None):
    """Return latest screener run meta (running/complete/failed)."""
    engine = get_engine()
    with engine.connect() as conn:
        params: dict[str, Any] = {"user_id": normalize_user_id(user_id), "region": normalize_region(region) if region else None}
        where = ["user_id = :user_id"]
        if region:
            where.append("region = :region")
        where_sql = f"WHERE {' AND '.join(where)}"
        row = conn.execute(
            text(
                """
                SELECT *
                FROM screener_runs
                """
                + where_sql
                + """
                ORDER BY started_at DESC
                LIMIT 1
                """
            ),
            params,
        ).mappings().first()
    return dict(row) if row else None


def get_active_config_db(user_id: str | None = None, region: str | None = None) -> dict:
    _ensure_screener_config_region_column()
    cols = _table_columns("screener_config")
    if not cols:
        return dict(DEFAULT_CONFIG)

    uid = normalize_user_id(user_id)
    reg = normalize_region(region) if region else None

    with get_engine().connect() as conn:
        row = None
        if "user_id" in cols:
            if reg and "region" in cols:
                row = conn.execute(
                    text(
                        """
                        SELECT *
                        FROM screener_config
                        WHERE user_id = :user_id
                          AND region = :region
                        ORDER BY updated_at DESC NULLS LAST, id DESC
                        LIMIT 1
                        """
                    ),
                    {"user_id": uid, "region": reg},
                ).mappings().first()
            if not row:
                row = conn.execute(
                    text(
                        """
                        SELECT *
                        FROM screener_config
                        WHERE user_id = :user_id
                        ORDER BY updated_at DESC NULLS LAST, id DESC
                        LIMIT 1
                        """
                    ),
                    {"user_id": uid},
                ).mappings().first()
        if not row and "id" in cols:
            row = conn.execute(text("SELECT * FROM screener_config WHERE id=1")).mappings().first()
        if not row:
            row = conn.execute(text("SELECT * FROM screener_config ORDER BY updated_at DESC NULLS LAST, id DESC LIMIT 1")).mappings().first()
        if not row:
            return dict(DEFAULT_CONFIG)
        out = dict(row)

    # Merge defaults + normalize
    cfg = dict(DEFAULT_CONFIG)
    cfg.update({k: out.get(k) for k in cfg.keys() if k in out})
    cfg["mode"] = normalize_mode(cfg.get("mode"))
    cfg["mode_label"] = MODE_LABELS.get(cfg["mode"], "Market Leaders")
    cfg["region"] = normalize_region(cfg.get("region"))
    return cfg


def set_active_config_db(config: dict, user_id: str | None = None) -> dict:
    _ensure_screener_config_region_column()
    cols = _table_columns("screener_config")
    if not cols:
        return dict(DEFAULT_CONFIG)

    cfg = dict(DEFAULT_CONFIG)
    cfg.update(config or {})
    cfg["mode"] = normalize_mode(cfg.get("mode"))
    cfg["mode_label"] = MODE_LABELS.get(cfg["mode"], "Market Leaders")
    cfg["region"] = normalize_region(cfg.get("region"))
    cfg["user_id"] = normalize_user_id(user_id)
    cfg["updated_at"] = _now_utc()

    with get_engine().begin() as conn:
        existing = None
        if "user_id" in cols and "region" in cols:
            existing = conn.execute(
                text(
                    """
                    SELECT *
                    FROM screener_config
                    WHERE user_id = :user_id
                      AND region = :region
                    ORDER BY updated_at DESC NULLS LAST, id DESC
                    LIMIT 1
                    """
                ),
                {"user_id": cfg["user_id"], "region": cfg["region"]},
            ).mappings().first()

        write_keys = [k for k in cfg.keys() if k in cols]
        if existing:
            row_id = existing.get("id")
            update_keys = [k for k in write_keys if k != "id"]
            set_sql = ", ".join([f"{k}=:{k}" for k in update_keys])
            sql = f"UPDATE screener_config SET {set_sql} WHERE id = :id"
            payload = {k: cfg[k] for k in update_keys}
            payload["id"] = row_id
            conn.execute(text(sql), payload)
            row = conn.execute(text("SELECT * FROM screener_config WHERE id = :id"), {"id": row_id}).mappings().first()
        else:
            payload = {k: cfg[k] for k in write_keys}
            if "id" in cols:
                next_id = conn.execute(text("SELECT COALESCE(MAX(id), 0) + 1 AS id FROM screener_config")).mappings().first()
                payload["id"] = int((next_id or {}).get("id") or 1)
                if "id" not in write_keys:
                    write_keys.append("id")
            insert_cols = ", ".join(write_keys)
            insert_vals = ", ".join([f":{k}" for k in write_keys])
            conn.execute(text(f"INSERT INTO screener_config ({insert_cols}) VALUES ({insert_vals})"), payload)
            if "id" in payload:
                row = conn.execute(text("SELECT * FROM screener_config WHERE id = :id"), {"id": payload["id"]}).mappings().first()
            else:
                row = conn.execute(
                    text(
                        """
                        SELECT *
                        FROM screener_config
                        WHERE user_id = :user_id AND region = :region
                        ORDER BY updated_at DESC NULLS LAST, id DESC
                        LIMIT 1
                        """
                    ),
                    {"user_id": cfg["user_id"], "region": cfg["region"]},
                ).mappings().first()

    return dict(row) if row else dict(cfg)


# ----------------------------
# SEC helpers
# ----------------------------

def _sec_headers() -> dict:
    # SEC strongly prefers an identifiable UA; set one in env if you want.
    # Keeping a conservative default that usually passes.
    return {"User-Agent": "stock-screener/1.0 (contact: contact@example.com)"}


def _load_sec_tickers() -> dict:
    sec_limiter.wait()
    r = requests.get(SEC_TICKERS_URL, headers=_sec_headers(), timeout=30)
    r.raise_for_status()
    data = r.json()
    # data is dict of { "0": {cik_str, ticker, title}, ... }
    tick_to_cik = {str(v["ticker"]).upper(): str(v["cik_str"]).zfill(10) for v in data.values()}
    tick_to_name = {str(v["ticker"]).upper(): str(v.get("title") or "").strip() for v in data.values()}
    return {"tick_to_cik": tick_to_cik, "tick_to_name": tick_to_name}


def _fetch_company_facts(cik10: str) -> Optional[dict]:
    try:
        sec_limiter.wait()
        url = SEC_COMPANYFACTS_URL.format(cik=cik10)
        r = requests.get(url, headers=_sec_headers(), timeout=30)
        if r.status_code != 200:
            return None
        return r.json()
    except Exception:
        return None


def _sec_last_annual_series_value(facts: dict, us_gaap_key: str) -> Optional[float]:
    """Get most recent annual (FY) value from companyfacts for a given us-gaap key."""
    try:
        units = facts["facts"]["us-gaap"][us_gaap_key]["units"]
        # pick a unit (USD preferred, otherwise first available)
        unit = "USD" if "USD" in units else next(iter(units.keys()))
        arr = units[unit]
        # annual values often have "fy" and "fp"=="FY"
        annual = [x for x in arr if str(x.get("fp")).upper() == "FY" and x.get("val") is not None]
        if not annual:
            return None
        annual.sort(key=lambda x: x.get("end") or "")
        return _to_float(annual[-1].get("val"))
    except Exception:
        return None


def _sec_last_annual_series_value_any(facts: dict, keys: list[str]) -> Optional[float]:
    for key in keys:
        v = _sec_last_annual_series_value(facts, key)
        if v is not None and np.isfinite(v):
            return v
    return None


def _sec_rev_cagr_3y(facts: dict) -> Optional[float]:
    """
    Compute revenue CAGR over ~3 years using annual us-gaap revenue series.
    CAGR = (rev_t / rev_{t-3})^(1/3) - 1
    """
    for key in SEC_REVENUE_KEYS:
        try:
            units = facts["facts"]["us-gaap"][key]["units"]
            unit = "USD" if "USD" in units else next(iter(units.keys()))
            arr = units[unit]
            annual = [x for x in arr if str(x.get("fp")).upper() == "FY" and x.get("val") is not None]
            if len(annual) < 4:
                continue
            annual.sort(key=lambda x: x.get("end") or "")
            v0 = _to_float(annual[-4].get("val"))
            v1 = _to_float(annual[-1].get("val"))
            if v0 is None or v1 is None or v0 <= 0 or v1 <= 0:
                continue
            return (v1 / v0) ** (1.0 / 3.0) - 1.0
        except Exception:
            continue
    return None


# ----------------------------
# Enrichment failure persistence
# ----------------------------

def ensure_enrich_errors_table():
    cols = _table_columns("screen_enrich_errors")
    if cols:
        return
    # create table if missing
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS screen_enrich_errors (
                  id BIGSERIAL PRIMARY KEY,
                  run_ts TIMESTAMPTZ NOT NULL,
                  symbol TEXT NOT NULL,
                  stage TEXT NOT NULL DEFAULT 'market_history',
                  error_type TEXT NOT NULL,
                  error_message TEXT NOT NULL,
                  context_json JSONB,
                  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                );
                CREATE INDEX IF NOT EXISTS idx_screen_enrich_errors_run_ts ON screen_enrich_errors (run_ts DESC);
                CREATE INDEX IF NOT EXISTS idx_screen_enrich_errors_symbol ON screen_enrich_errors (symbol);
                """
            )
        )


def _persist_enrich_errors(run_ts: datetime, errors: list[dict]):
    if not errors:
        return
    ensure_enrich_errors_table()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO screen_enrich_errors
                  (run_ts, symbol, stage, error_type, error_message, context_json)
                VALUES
                  (:run_ts, :symbol, :stage, :error_type, :error_message, CAST(:context_json AS jsonb))
                """
            ),
            errors,
        )


# ----------------------------
# Step 1: Discovery (build/refresh screen_universe)
# ----------------------------

def discovery_task(limit: int = 10_000, region: str | None = None) -> dict:
    """
    Builds/updates screen_universe with investable symbols and price-derived features.
    Uses universe tables + SEC tickers list for metadata and CIK mapping.
    Uses unified market-data providers for history/liquidity features.
    """
    run_ts = _now_utc()

    region = normalize_region(region)
    market_cfg = market_data.active_source_config(region=region)
    if not (market_cfg.get("market_price") or []):
        return {
            "ok": False,
            "error": f"market_data not enabled for region={region}",
            "market_data_policy": market_cfg,
        }

    tick_to_cik: dict[str, str] = {}
    tick_to_name: dict[str, str] = {}
    universe_rows: list[dict[str, Any]] = []
    universe_map: dict[str, dict[str, Any]] = {}
    universe_table = settings.UNIVERSE_INDIA_TABLE if region == "india" else settings.UNIVERSE_US_TABLE
    symbol_col = settings.UNIVERSE_SYMBOL_COL

    try:
        universe_rows = _load_universe_from_table(universe_table, symbol_col)
    except Exception:
        universe_rows = []

    if region != "india":
        # SEC mapping is the source of truth for US CIK linkage.
        sec_map = _load_sec_tickers()
        tick_to_cik = sec_map["tick_to_cik"]
        tick_to_name = sec_map["tick_to_name"]
    filtered_rows: list[dict[str, Any]] = []
    for r in universe_rows:
        raw_sym = str(r.get("symbol") or "").strip()
        if not raw_sym:
            continue
        sym = _normalize_india_symbol(raw_sym) if region == "india" else raw_sym.upper()
        if not _row_matches_region(sym, r.get("country"), region):
            continue
        row = dict(r)
        row["symbol"] = sym
        filtered_rows.append(row)
    universe_rows = filtered_rows
    universe_map = {
        str(r.get("symbol")).upper().strip(): r
        for r in universe_rows if r.get("symbol")
    }

    universe_cols = _table_columns("screen_universe")
    if not universe_cols:
        return {"ok": False, "error": "screen_universe table not found"}

    existing_map: dict[str, dict[str, Any]] = {}
    if "symbol" in universe_cols:
        read_cols = [c for c in ["symbol", "name", "sector", "industry", "country", "currency", "market_cap", "cik"] if c in universe_cols]
        if read_cols:
            where_sql, where_params = _region_universe_filter_sql(region, universe_cols)
            sql = f"SELECT {', '.join(read_cols)} FROM screen_universe{where_sql}"
            with get_engine().connect() as conn:
                rows = conn.execute(text(sql), where_params).mappings().all()
            for r in rows:
                sym = str(r.get("symbol") or "").upper().strip()
                if sym:
                    existing_map[sym] = dict(r)

    inserted = 0
    skipped = 0
    failures = 0

    # Prefer curated universe table per region. Fallback to SEC tickers for US.
    if universe_rows:
        symbols = [str(r.get("symbol")).upper().strip() for r in universe_rows if r.get("symbol")][: int(limit)]
    elif region == "india":
        symbols = []
    else:
        symbols = list(tick_to_cik.keys())[: int(limit)]

    payload = []
    for sym in symbols:
        try:
            history_rows, history_source = market_data.fetch_daily_history_with_source(
                sym,
                lookback_days=DISCOVERY_HISTORY_LOOKBACK_DAYS,
                region=region,
            )
            if not history_rows or len(history_rows) < MIN_HISTORY_DAYS:
                skipped += 1
                continue

            hist = pd.DataFrame(history_rows)
            if hist.empty or "close" not in hist.columns:
                skipped += 1
                continue
            hist["close"] = pd.to_numeric(hist["close"], errors="coerce")
            if "volume" in hist.columns:
                hist["volume"] = pd.to_numeric(hist["volume"], errors="coerce").fillna(0.0).clip(lower=0.0)
            else:
                hist["volume"] = 0.0
            hist = hist.dropna(subset=["close"])
            if hist.empty or len(hist) < MIN_HISTORY_DAYS:
                skipped += 1
                continue

            close = hist["close"].reset_index(drop=True)

            last_price = float(close.iloc[-1])
            if last_price < MIN_PRICE:
                skipped += 1
                continue

            # Dollar volume 90d median
            dv = (hist["close"] * hist["volume"]).dropna()
            dv = dv[dv > 0]
            if dv.empty:
                skipped += 1
                continue
            dv90 = float(dv.tail(90).median()) if len(dv) >= 20 else float(dv.median())
            if dv90 < MIN_DOLLAR_VOL_90D:
                skipped += 1
                continue

            # vol_1y and drawdown_1y
            rets = np.log(close).diff().dropna()
            vol_1y = float(rets.std() * np.sqrt(252)) if len(rets) > 30 else None

            running_max = close.cummax()
            dd = ((running_max - close) / running_max).max()
            drawdown_1y = float(dd) if dd is not None and np.isfinite(dd) else None

            # mom_12m (12-1 style): approx 252d back to 21d back
            if len(close) >= 260:
                p12 = float(close.iloc[-252])
                p1 = float(close.iloc[-21])
                mom_12m = (p1 / p12) - 1.0 if p12 > 0 else None
            else:
                mom_12m = None

            row_meta = universe_map.get(sym, {}) if universe_map else {}
            existing_meta = existing_map.get(sym, {}) if existing_map else {}
            market_cap = _to_float(row_meta.get("market_cap"))
            if market_cap is None:
                market_cap = _to_float(existing_meta.get("market_cap"))
            if market_cap is not None and market_cap < MIN_MARKET_CAP:
                skipped += 1
                continue

            # Minimal metadata
            name = row_meta.get("name") or existing_meta.get("name") or tick_to_name.get(sym) or sym
            cik = tick_to_cik.get(sym) or existing_meta.get("cik")
            sector = row_meta.get("sector") or existing_meta.get("sector")
            industry = row_meta.get("industry") or existing_meta.get("industry")
            # Apply GICS override for known misclassified symbols
            from app.data.sector_overrides import apply_sector_override
            sector, industry = apply_sector_override(sym, sector, industry)
            country = row_meta.get("country") or existing_meta.get("country") or ("India" if region == "india" else "United States")
            currency = row_meta.get("currency") or existing_meta.get("currency") or ("INR" if region == "india" else "USD")

            row = {
                "symbol": sym,
                "name": name,
                "sector": sector,
                "industry": industry,
                "country": country,
                "currency": currency,
                "market_cap": market_cap,
                "vol_1y": vol_1y,
                "drawdown_1y": drawdown_1y,
                "mom_12m": mom_12m,
                "price": last_price,
                "dollar_vol_90d": dv90,
                "cik": cik,
                "run_ts": run_ts,  # store universe refresh timestamp if column exists
                "updated_at": run_ts,
                "price_source": history_source,
            }

            payload.append(row)
            inserted += 1

        except Exception as e:
            failures += 1
            if failures <= 25 or failures % 50 == 0:
                log.warning("Discovery failed sym=%s err=%r", sym, e)

    # Upsert into screen_universe, writing only existing cols
    if payload:
        cols = universe_cols
        write_cols = [c for c in payload[0].keys() if c in cols]
        if not write_cols:
            return {"ok": False, "error": "screen_universe has no expected columns"}

        insert_cols = ", ".join(write_cols)
        insert_vals = ", ".join([f":{c}" for c in write_cols])
        # conflict key: symbol is typical; if missing, fallback to plain insert
        on_conflict = ""
        if "symbol" in cols:
            updates = ", ".join([f"{c}=EXCLUDED.{c}" for c in write_cols if c != "symbol"])
            on_conflict = f" ON CONFLICT (symbol) DO UPDATE SET {updates}"

        sql = f"INSERT INTO screen_universe ({insert_cols}) VALUES ({insert_vals}){on_conflict}"

        with get_engine().begin() as conn:
            conn.execute(text(sql), payload)

    log.info("Discovery complete run_ts=%s inserted=%s skipped=%s failures=%s",
             run_ts.isoformat(), inserted, skipped, failures)

    return {
        "ok": True,
        "run_ts": run_ts.isoformat(),
        "inserted": inserted,
        "skipped": skipped,
        "failures": failures,
    }


# ----------------------------
# Step 2: Hybrid Run (rank -> screen_results)
# ----------------------------

def run_hybrid_screener_configurable(
    config: dict | None = None,
    mode: str | None = None,
    user_id: str | None = None,
    screener_mode: str = "long",  # "long" or "short" — short inverts quality/momentum factors
) -> pd.DataFrame:
    """
    Hybrid screener:
    - reads top liquid symbols from screen_universe
    - enriches from SEC companyfacts + unified market-data providers
    - computes factor scores with winsorization + safe z-scoring
    - risk uses both vol + drawdown
    - momentum includes trend consistency
    - writes top 300 into screen_results (your current schema)
    - persists enrich errors into screen_enrich_errors
    - writes meta to screener_runs (running/complete/failed)
    """
    engine = get_engine()
    run_ts = _now_utc()
    data_cutoff = run_ts

    _ensure_screener_runs_region_column()
    _ensure_screen_results_region_column()
    _ensure_screen_scores_table()

    # Track run status: if we crash after inserting "running", mark failed.
    try:
        scope_user_id = normalize_user_id((config or {}).get("user_id") if isinstance(config, dict) else user_id)
        active = dict(config) if config else get_active_config_db(user_id=scope_user_id)
        active_mode = normalize_mode(mode or active.get("mode"))
        active["mode"] = active_mode
        active["mode_label"] = MODE_LABELS.get(active_mode, "Market Leaders")
        region = normalize_region(active.get("region"))
        active["user_id"] = scope_user_id

        w_growth = float(active.get("w_growth", DEFAULT_CONFIG["w_growth"]))
        w_mom = float(active.get("w_mom", DEFAULT_CONFIG["w_mom"]))
        w_value = float(active.get("w_value", DEFAULT_CONFIG["w_value"]))
        w_quality = float(active.get("w_quality", DEFAULT_CONFIG["w_quality"]))
        w_risk = float(active.get("w_risk", DEFAULT_CONFIG["w_risk"]))
        rationale = active.get("rationale") or ""

        universe_cols = _table_columns("screen_universe")
        if not universe_cols:
            log.warning("Hybrid run aborted: screen_universe missing.")
            # record failure in meta table (best-effort)
            try:
                _insert_screener_run_start(
                    run_ts=run_ts,
                    mode=active_mode,
                    mode_label=active["mode_label"],
                    region=region,
                    user_id=scope_user_id,
                    universe_run_ts=None,
                    data_cutoff=data_cutoff,
                    w_growth=w_growth,
                    w_mom=w_mom,
                    w_value=w_value,
                    w_quality=w_quality,
                    w_risk=w_risk,
                    rationale=rationale,
                )
                _update_screener_run_failed(run_ts, scope_user_id, "screen_universe missing")
            except Exception:
                pass
            return pd.DataFrame()

        # Load universe, capped by liquidity if available
        order_col = "dollar_vol_90d" if "dollar_vol_90d" in universe_cols else "market_cap"
        where_sql, where_params = _region_universe_filter_sql(region, universe_cols)
        sql = f"SELECT * FROM screen_universe{where_sql}"
        sql += f" ORDER BY {order_col} DESC NULLS LAST LIMIT :lim"
        q_params: dict[str, Any] = {"lim": MAX_UNIVERSE_ROWS}
        q_params.update(where_params)
        with engine.connect() as conn:
            df = pd.read_sql(
                text(sql),
                conn,
                params=q_params,
            )

        if df.empty:
            # A3 (2026-05-22) — screen_universe empty (discovery failed
            # or table truncated). Instead of bailing with zero rows,
            # fall back to a static seed of mega-caps so the screener
            # produces SOMETHING rather than draining every downstream
            # surface (Opportunities UI, scenario_prior, LA pool).
            log.warning(
                "screen_universe empty — falling back to static mega-cap seed "
                "(region=%s, %d symbols)",
                region, len(_EMERGENCY_FALLBACK_US_SEED),
            )
            df = _emergency_fallback_universe(region)

        if df.empty:
            log.warning("Hybrid run aborted: no eligible symbols and no fallback for region=%s.", region)
            # record failure in meta table (best-effort)
            try:
                _insert_screener_run_start(
                    run_ts=run_ts,
                    mode=active_mode,
                    mode_label=active["mode_label"],
                    region=region,
                    user_id=scope_user_id,
                    universe_run_ts=None,
                    data_cutoff=data_cutoff,
                    w_growth=w_growth,
                    w_mom=w_mom,
                    w_value=w_value,
                    w_quality=w_quality,
                    w_risk=w_risk,
                    rationale=rationale,
                )
                _update_screener_run_failed(run_ts, scope_user_id, "screen_universe empty and no fallback")
            except Exception:
                pass
            return pd.DataFrame()

        # Determine universe_run_ts (for meta + screen_results)
        universe_run_ts = None
        if "run_ts" in universe_cols:
            try:
                run_ts_sql = f"SELECT MAX(run_ts) FROM screen_universe{where_sql}"
                with engine.connect() as conn:
                    universe_run_ts = conn.execute(text(run_ts_sql), where_params).scalar()
            except Exception:
                universe_run_ts = None

        # Insert run start meta (best-effort)
        total_symbols = int(len(df))
        try:
            _insert_screener_run_start(
                run_ts=run_ts,
                mode=active_mode,
                mode_label=active["mode_label"],
                region=region,
                user_id=scope_user_id,
                universe_run_ts=universe_run_ts,
                data_cutoff=data_cutoff,
                w_growth=w_growth,
                w_mom=w_mom,
                w_value=w_value,
                w_quality=w_quality,
                w_risk=w_risk,
                rationale=rationale,
                symbols_total=total_symbols,
            )
        except Exception as e:
            log.warning("Failed to insert screener_runs start row: %r", e)

        ensure_enrich_errors_table()
        enrich_errors: list[dict] = []
        processed_symbols = 0
        last_symbol: str | None = None
        heartbeat_every = 25
        history_cfg = market_data.active_source_config(region=region)

        # Enrich each symbol; NEVER drop, missing fundamentals => NaN (neutral after z-scoring)
        rows: list[dict] = []
        for _, r in df.iterrows():
            sym = str(r.get("symbol") or "").upper().strip()
            if not sym:
                continue
            last_symbol = sym

            cik = str(r.get("cik") or "").strip()
            if cik and len(cik) < 10:
                cik = cik.zfill(10)

            # Defaults
            market_cap = _to_float(r.get("market_cap"))
            name = r.get("name")
            sector = r.get("sector") or "Unknown"
            industry = r.get("industry")
            country = r.get("country")
            currency = r.get("currency")

            vol_1y = _to_float(r.get("vol_1y"))
            drawdown_1y = _to_float(r.get("drawdown_1y"))
            mom_12m = _to_float(r.get("mom_12m"))
            price_last = _to_float(r.get("price"))
            dollar_vol_90d = _to_float(r.get("dollar_vol_90d"))

            # Fundamentals (raw)
            pe_fwd = np.nan
            ps_fwd = np.nan
            ev_ebitda = np.nan
            rev_cagr_3y = np.nan
            eps_cagr_3y = np.nan
            ebitda_margin = np.nan
            roe = np.nan
            net_debt_ebitda = np.nan
            div_yield = np.nan
            net_income = np.nan

            # Momentum trend consistency (% days above 200DMA)
            trend_pct = np.nan

            # --- SEC facts (best-effort) ---
            facts = None
            revenue_last = None
            equity_last = None
            shares_outstanding = None
            if cik and not SCREENER_SKIP_SEC_FACTS:
                facts = _fetch_company_facts(cik)
            if facts:
                rev_cagr = _sec_rev_cagr_3y(facts)
                if rev_cagr is not None and np.isfinite(rev_cagr):
                    rev_cagr_3y = rev_cagr

                revenue_last = _sec_last_annual_series_value_any(facts, SEC_REVENUE_KEYS)
                equity_last = _sec_last_annual_series_value_any(facts, SEC_EQUITY_KEYS)
                shares_outstanding = _sec_last_annual_series_value_any(facts, SEC_SHARES_KEYS)

                ni = _sec_last_annual_series_value_any(facts, SEC_NET_INCOME_KEYS)
                if ni is not None and np.isfinite(ni):
                    net_income = ni

                if equity_last is not None and equity_last > 0 and np.isfinite(net_income):
                    roe_v = _safe_div(net_income, equity_last)
                    if roe_v is not None:
                        roe = roe_v * 100.0

                # Prefer operating income (EBIT ≈ EBITDA proxy) over net income for margin
                op_income = _sec_last_annual_series_value_any(facts, SEC_OPERATING_INCOME_KEYS)
                if op_income is not None and np.isfinite(op_income) and revenue_last is not None and revenue_last > 0:
                    margin_v = _safe_div(op_income, revenue_last)
                    if margin_v is not None:
                        ebitda_margin = margin_v * 100.0
                elif revenue_last is not None and revenue_last > 0 and np.isfinite(net_income):
                    # Fall back to net margin if no operating income
                    margin_v = _safe_div(net_income, revenue_last)
                    if margin_v is not None:
                        ebitda_margin = margin_v * 100.0

                # Net Debt / EBIT (operating income as EBITDA proxy)
                lt_debt = _sec_last_annual_series_value_any(facts, SEC_LT_DEBT_KEYS)
                st_debt = _sec_last_annual_series_value_any(facts, SEC_ST_DEBT_KEYS)
                cash = _sec_last_annual_series_value_any(facts, SEC_CASH_KEYS)
                if op_income is not None and np.isfinite(op_income) and op_income > 0:
                    _nd_val = (lt_debt or 0) + (st_debt or 0) - (cash or 0)
                    nd_ratio = _safe_div(_nd_val, op_income)
                    if nd_ratio is not None:
                        net_debt_ebitda = nd_ratio

            # --- Market-data enrichment (primary + thin vendor) ---
            if not SCREENER_SKIP_HISTORY_ENRICH:
                try:
                    history_rows, history_source = market_data.fetch_daily_history_with_source(
                        sym,
                        lookback_days=400,
                        region=region,
                    )
                    if history_rows:
                        closes = pd.Series(
                            [float(x.get("close")) for x in history_rows if x.get("close") is not None]
                        ).dropna()
                        if not closes.empty:
                            last_price = float(closes.iloc[-1])
                            price_last = last_price
                            if (mom_12m is None) and len(closes) >= 260:
                                p12 = float(closes.iloc[-252])
                                p1 = float(closes.iloc[-21])
                                if p12 > 0:
                                    mom_12m = (p1 / p12) - 1.0
                            if (vol_1y is None) and len(closes) > 30:
                                rets = np.log(closes).diff().dropna()
                                if len(rets) > 30:
                                    vol_1y = float(rets.std() * np.sqrt(252))
                            if drawdown_1y is None:
                                running_max = closes.cummax()
                                dd = ((running_max - closes) / running_max).max()
                                if dd is not None and np.isfinite(dd):
                                    drawdown_1y = float(dd)
                            if len(closes) >= DMA_WINDOW + 10:
                                sma200 = closes.rolling(DMA_WINDOW).mean()
                                above = (closes > sma200).dropna()
                                if len(above) > 0:
                                    trend_pct = float(above.mean())
                        if not name:
                            name = sym
                        if not sector:
                            sector = "Unknown"
                    else:
                        enrich_errors.append(
                            {
                                "run_ts": run_ts,
                                "symbol": sym,
                                "stage": "market_history",
                                "error_type": "NoHistory",
                                "error_message": "No market history from configured providers",
                                "context_json": json.dumps(
                                    {
                                        "cik": cik,
                                        "region": region,
                                        "market_data_policy": history_cfg.get("policy"),
                                        "providers_attempted": history_cfg.get("market_price"),
                                    }
                                ),
                            }
                        )
                except Exception as e:
                    enrich_errors.append(
                        {
                            "run_ts": run_ts,
                            "symbol": sym,
                            "stage": "market_history",
                            "error_type": type(e).__name__,
                            "error_message": str(e)[:900],
                            "context_json": json.dumps({"cik": cik, "region": region}),
                        }
                    )
            processed_symbols += 1
            if processed_symbols % heartbeat_every == 0 or processed_symbols == total_symbols:
                try:
                    _heartbeat_screener_run(
                        run_ts=run_ts,
                        user_id=scope_user_id,
                        symbols_processed=processed_symbols,
                        symbols_total=total_symbols,
                        enrich_failures=len(enrich_errors),
                        last_symbol=last_symbol,
                    )
                except Exception:
                    pass
                if processed_symbols % (heartbeat_every * 2) == 0 or processed_symbols == total_symbols:
                    log.info(
                        "SCREENER progress %s/%s last=%s enrich_failures=%s",
                        processed_symbols,
                        total_symbols,
                        last_symbol,
                        len(enrich_errors),
                    )

            # SEC-derived valuation proxies (thin-vendor compatible).
            if market_cap is None and shares_outstanding is not None and shares_outstanding > 0:
                px = _to_float(r.get("price"))
                if px is not None and px > 0:
                    market_cap = shares_outstanding * px
            if market_cap is not None and market_cap > 0:
                if (pe_fwd is None or np.isnan(pe_fwd)) and np.isfinite(net_income) and net_income > 0:
                    pe_fwd = market_cap / net_income
                if (ps_fwd is None or np.isnan(ps_fwd)) and revenue_last is not None and revenue_last > 0:
                    ps_fwd = market_cap / revenue_last

            # --- Finnhub basic-financials enrichment ---
            if SCREENER_FINNHUB_ENRICH and processed_symbols <= SCREENER_FINNHUB_ENRICH_MAX:
                _needs_fh = (
                    (pe_fwd is None or (isinstance(pe_fwd, float) and np.isnan(pe_fwd)))
                    or (ev_ebitda is None or (isinstance(ev_ebitda, float) and np.isnan(ev_ebitda)))
                )
                if _needs_fh:
                    try:
                        from ..integrations import finnhub as _fh

                        _bm = _fh.get_basic_financials(sym)
                        if _bm:
                            if pe_fwd is None or (isinstance(pe_fwd, float) and np.isnan(pe_fwd)):
                                _v = _to_float(_bm.get("forwardPE")) or _to_float(_bm.get("peNormalizedAnnual"))
                                if _v is not None:
                                    pe_fwd = _v
                            if ev_ebitda is None or (isinstance(ev_ebitda, float) and np.isnan(ev_ebitda)):
                                _v = _to_float(_bm.get("evEbitdaTTM"))
                                if _v is not None:
                                    ev_ebitda = _v
                            if ps_fwd is None or (isinstance(ps_fwd, float) and np.isnan(ps_fwd)):
                                _v = _to_float(_bm.get("psTTM"))
                                if _v is not None:
                                    ps_fwd = _v
                            if div_yield is None or (isinstance(div_yield, float) and np.isnan(div_yield)):
                                _v = _to_float(_bm.get("currentDividendYieldTTM"))
                                if _v is not None:
                                    # Finnhub returns percentage (e.g. 1.35 = 1.35%).
                                    # Always convert to fraction for consistent storage.
                                    div_yield = _v / 100.0
                            if roe is None or (isinstance(roe, float) and np.isnan(roe)):
                                _v = _to_float(_bm.get("roeTTM"))
                                if _v is not None:
                                    # 2026-05-17 — Finnhub returns ROE in
                                    # percentage points (15.2 for 15.2%).
                                    # The previous `/ 100 if > 2` line
                                    # converted to decimal fraction (0.152),
                                    # but the frontend filters `roe > 1` and
                                    # formats as `${roe.toFixed(1)}%` — i.e.
                                    # expects percentage points. Store as-is.
                                    # Defensive: if upstream gave decimal,
                                    # promote it to percentage points so the
                                    # frontend filter passes.
                                    roe = _v * 100.0 if abs(_v) < 2.0 else _v
                            if ebitda_margin is None or (isinstance(ebitda_margin, float) and np.isnan(ebitda_margin)):
                                _v = _to_float(_bm.get("operatingMarginTTM"))
                                if _v is not None:
                                    # Same convention as roe — store as
                                    # percentage points (e.g. 25 for 25%).
                                    ebitda_margin = _v * 100.0 if abs(_v) < 2.0 else _v
                    except Exception as e:
                        log.debug("screener finnhub enrich failed for %s: %s", sym, e)

            # Ensure label fields are never null-ish.
            name = name or sym
            sector = sector or "Unknown"
            # Apply GICS override for known misclassified symbols
            from app.data.sector_overrides import apply_sector_override
            sector, industry = apply_sector_override(sym, sector, industry)

            rows.append(
                {
                    "symbol": sym,
                    "name": name,
                    "sector": sector,
                    "industry": industry,
                    "country": country,
                    "currency": currency,
                    "market_cap": market_cap,
                    "pe_fwd": pe_fwd,
                    "ps_fwd": ps_fwd,
                    "ev_ebitda": ev_ebitda,
                    "rev_cagr_3y": rev_cagr_3y,
                    "eps_cagr_3y": eps_cagr_3y,
                    "ebitda_margin": ebitda_margin,
                    "roe": roe,
                    "net_debt_ebitda": net_debt_ebitda,
                    "vol_1y": vol_1y,
                    "drawdown_1y": drawdown_1y,
                    "div_yield": div_yield,
                    "mom_12m": mom_12m,
                    "price": price_last,
                    "dollar_vol_90d": dollar_vol_90d,
                    "trend_pct": trend_pct,
                    "net_income": net_income,
                    "cik": cik,
                }
            )

        res = pd.DataFrame(rows)
        if res.empty:
            log.warning("Hybrid run produced no rows.")
            try:
                _update_screener_run_failed(run_ts, scope_user_id, "Hybrid run produced no rows")
            except Exception:
                pass
            return pd.DataFrame()

        # ----------------------------
        # A-ii (2026-05-22) — re-apply the market-cap floor AFTER the
        # per-symbol enrichment loop. The top-of-loop filter (line ~1203)
        # only sees market_cap from row_meta/existing_meta; symbols with a
        # NULL value there pass through, then get a market_cap computed
        # from shares×price later in the loop (line ~1616). That late fill
        # was never re-checked, so sub-floor micro-caps (e.g. BMNR at
        # $4.6M) leaked into the ranked output. Drop confirmed-below-floor
        # rows here; KEEP NULL-market_cap rows (a data gap isn't proof the
        # name is too small — those degrade gracefully to score=0 on
        # mcap-derived factors).
        if "market_cap" in res.columns:
            _mc = pd.to_numeric(res["market_cap"], errors="coerce")
            _before = len(res)
            res = res[(_mc.isna()) | (_mc >= MIN_MARKET_CAP)].reset_index(drop=True)
            _dropped = _before - len(res)
            if _dropped > 0:
                log.info(
                    "screener: dropped %d sub-$%.0fM rows after late market_cap fill",
                    _dropped, MIN_MARKET_CAP / 1e6,
                )

        # ----------------------------
        # Factor construction
        # ----------------------------

        # VALUE: higher is better (cheaper). Use inverse multiples where possible.
        # earnings_yield ~= 1/forwardPE; sales_yield ~= 1/PS; ev_yield ~= 1/EV/EBITDA
        res["earnings_yield"] = res["pe_fwd"].apply(lambda x: (1.0 / x) if pd.notna(x) and x and x > 0 else np.nan)
        res["sales_yield"] = res["ps_fwd"].apply(lambda x: (1.0 / x) if pd.notna(x) and x and x > 0 else np.nan)
        res["ev_ebitda_yield"] = res["ev_ebitda"].apply(lambda x: (1.0 / x) if pd.notna(x) and x and x > 0 else np.nan)

        # GROWTH: prefer rev CAGR if SEC present; else fall back to eps_cagr_3y.
        # 2026-05-22 — when SCREENER_SKIP_SEC_FACTS is on (production default)
        # both rev_cagr_3y and eps_cagr_3y come back NaN universe-wide, which
        # poisons score_growth = 0 for every symbol after safe_zscore. The
        # fillna(0) on each component keeps the blend deterministic when one
        # source is unavailable; the downstream safe_zscore still treats the
        # all-zero universe correctly (returns zeros) without the silent
        # mid-pipeline NaN cascade that masks the problem from operators.
        _rev_cagr = pd.to_numeric(res["rev_cagr_3y"], errors="coerce")
        _eps_cagr = pd.to_numeric(res["eps_cagr_3y"], errors="coerce")
        res["growth_raw"] = _rev_cagr.fillna(_eps_cagr)

        # QUALITY: ROE + EBITDA margin (both higher better), mild penalty for high net debt/ebitda.
        # Clip leverage ratio to [-2, 4] so utilities (5-8x) aren't crushed and
        # net-cash companies don't get an outsized bonus.
        # A-i (2026-05-22) — clamp ROE + margin to [-1, 1] BEFORE the blend.
        # ROE = net_income / equity explodes to absurd values for companies
        # with near-zero or negative book equity (distressed airlines like
        # AAL post-COVID). Pre-fix this artifact ranked AAL #3 with
        # score_quality=+8.8σ. A >100% ROE is virtually always an accounting
        # artifact, not real quality; clamping the INPUTS (not just the
        # post-blend winsorize) keeps a single distorted ROE from blowing
        # out the sector-relative z-score. The post-blend winsorize below
        # remains as a second line of defense.
        _roe = pd.to_numeric(res["roe"], errors="coerce").clip(
            lower=-SCREENER_ROE_CLAMP, upper=SCREENER_ROE_CLAMP,
        )
        _margin = pd.to_numeric(res["ebitda_margin"], errors="coerce").clip(
            lower=-SCREENER_MARGIN_CLAMP, upper=SCREENER_MARGIN_CLAMP,
        )
        _nd_penalty = pd.to_numeric(res["net_debt_ebitda"], errors="coerce").clip(lower=-2.0, upper=4.0)
        res["quality_raw"] = (
            0.6 * _roe
            + 0.4 * _margin
            - 0.2 * _nd_penalty
        )

        # MOMENTUM: 12m momentum + trend consistency (light)
        # 2026-05-22 — trend_pct is filled only under
        # SCREENER_SKIP_HISTORY_ENRICH=0 (production default is ON, so
        # trend_pct is NaN universe-wide). Without fillna(0) on the
        # trend term, pandas propagates NaN through the linear blend
        # (0.85·x + 0.15·NaN = NaN) and the entire momentum_raw column
        # collapses to NaN → safe_zscore returns all zeros → score_momentum
        # is universally 0 in production. mom_12m is computed earlier in
        # the screener path (see line ~1118) and IS populated; the
        # fillna(0) keeps that primary signal flowing when the optional
        # trend_pct enrich is off.
        # A-iii (2026-05-22) — clamp mom_12m to [-0.95, SCREENER_MOM_CLAMP_HI]
        # before blending. Raw mom_12m = (price_now / price_252d_ago) - 1;
        # values like AXTI's 51.06 (a 5,106% return) are almost always
        # unadjusted splits or bad historical base prices. 23 symbols had
        # >300% reported 1y returns. Even after winsorize these contaminate
        # the universe-wide z-score; clamping the raw input first caps the
        # damage. -95%..+500% covers any legitimate 1y move.
        _mom = pd.to_numeric(res["mom_12m"], errors="coerce").clip(
            lower=-0.95, upper=SCREENER_MOM_CLAMP_HI,
        )
        res["momentum_raw"] = (
            0.85 * _mom
            + 0.15 * pd.to_numeric(res["trend_pct"], errors="coerce").fillna(0.0)
        )

        # RISK: blend vol + drawdown (both "higher worse")
        vol = pd.to_numeric(res["vol_1y"], errors="coerce")
        dd = pd.to_numeric(res["drawdown_1y"], errors="coerce")
        z_vol = _safe_zscore(_winsorize(vol))
        z_dd = _safe_zscore(_winsorize(dd))
        res["risk_raw"] = (RISK_ALPHA_VOL * z_vol) + (RISK_ALPHA_DD * z_dd)

        # ----------------------------
        # Winsorize then z-score per policy
        # ----------------------------

        # Winsorize raw factor inputs.
        # B-i (2026-05-22) — growth_raw is INTENTIONALLY excluded here.
        # Winsorizing growth clipped the top ~5% to a single value, so 20
        # of the best growth names all scored exactly 3.1216 and became
        # indistinguishable. Growth now uses a rank-normal transform
        # (below) which is outlier-robust without the tie pile-up.
        for col in ["earnings_yield", "sales_yield", "ev_ebitda_yield", "quality_raw", "momentum_raw"]:
            res[col] = _winsorize(res[col])

        # Sector-neutral Value and Quality (always sector-relative)
        # B2 (2026-05-22) — _sector_z_with_global_fallback handles the
        # Unknown-sector case (single-element groups) by falling back
        # to a global z-score so micro-caps/ADRs/recent IPOs that FMP
        # can't classify still get a meaningful value/quality signal
        # instead of being silently zeroed.
        res["score_sector_neutral_value"] = _sector_z_with_global_fallback(
            res["earnings_yield"], res["sector"]
        ).fillna(0.0)
        # Blend in sales_yield and ev yield by averaging their sector-z where present
        z_sales = _sector_z_with_global_fallback(res["sales_yield"], res["sector"])
        z_ev = _sector_z_with_global_fallback(res["ev_ebitda_yield"], res["sector"])
        res["score_sector_neutral_value"] = (
            0.5 * res["score_sector_neutral_value"]
            + 0.25 * z_sales.fillna(0.0)
            + 0.25 * z_ev.fillna(0.0)
        )

        res["score_quality"] = _sector_z_with_global_fallback(
            res["quality_raw"], res["sector"]
        ).fillna(0.0)

        # Forensic quality adjustment: Beneish M-score and Piotroski F-score
        try:
            from .forensic_signals import fetch_forensic_signals as _fetch_forensic

            def _forensic_quality_adj(symbol: str) -> float:
                try:
                    forensic = _fetch_forensic(symbol)
                    if not forensic:
                        return 0.0
                    adj = 0.0
                    if forensic.get("beneish_flag"):
                        adj -= 0.5
                    piotroski = forensic.get("piotroski_f")
                    if piotroski is not None:
                        adj += (piotroski - 4.5) / 15.0
                    return adj
                except Exception:
                    return 0.0

            res["score_quality"] = res["score_quality"] + res["symbol"].apply(_forensic_quality_adj)
        except Exception as _fe:
            log.warning("forensic quality adjustment skipped: %s", _fe)

        # Growth and Momentum: sector-relative for category_winners; global otherwise
        # B2 (2026-05-22) — same Unknown-sector global fallback as
        # value/quality above, so the CATEGORY_WINNERS mode doesn't
        # silently zero out micro-cap growth/momentum signals.
        # B-i (2026-05-22) — growth uses the rank-normal scorer (preserves
        # tail ordering); momentum keeps the z-score scorer.
        if active_mode == MODE_CATEGORY_WINNERS:
            res["score_growth"] = _sector_score_with_global_fallback(
                res["growth_raw"], res["sector"], scorer=_rank_normal
            ).fillna(0.0)
            res["score_sector_neutral_mom"] = _sector_z_with_global_fallback(
                res["momentum_raw"], res["sector"]
            ).fillna(0.0)
            res["score_momentum"] = res["score_sector_neutral_mom"].fillna(0.0)
            res["style_growth"] = res["score_growth"]
            res["style_momentum"] = res["score_momentum"]
        else:
            res["score_growth"] = _rank_normal(res["growth_raw"]).fillna(0.0)
            res["score_momentum"] = _safe_zscore(res["momentum_raw"]).fillna(0.0)
            # still store sector-neutral mom for debugging/analysis
            res["score_sector_neutral_mom"] = _sector_z_with_global_fallback(
                res["momentum_raw"], res["sector"]
            ).fillna(0.0)
            res["style_growth"] = res["score_growth"]
            res["style_momentum"] = res["score_momentum"]

        # Value uses the blended sector-neutral score above
        res["score_value"] = res["score_sector_neutral_value"].fillna(0.0)
        res["style_value"] = res["score_value"]

        # Risk score (higher = riskier). We zscore risk_raw again for stability.
        res["score_risk"] = _safe_zscore(_winsorize(res["risk_raw"])).fillna(0.0)

        # Total score — in short mode, invert quality/growth/momentum/value so
        # the worst longs (deteriorating fundamentals) rank highest as short candidates.
        if screener_mode == "short":
            res["score_total"] = (
                -(w_growth * res["score_growth"])
                - (w_mom * res["score_momentum"])
                - (w_value * res["score_value"])
                - (w_quality * res["score_quality"])
                + (w_risk * res["score_risk"])
            )
        else:
            res["score_total"] = (
                (w_growth * res["score_growth"])
                + (w_mom * res["score_momentum"])
                + (w_value * res["score_value"])
                + (w_quality * res["score_quality"])
                - (w_risk * res["score_risk"])
            )

        # Risk band
        res["risk_band"] = res["vol_1y"].apply(_risk_band)

        # Mode fields
        res["mode"] = active_mode
        res["mode_label"] = active["mode_label"]

        # Short mode: apply market-cap eligibility filter before ranking
        if screener_mode == "short":
            _short_min_cap = float(os.getenv("SHORT_MIN_MARKET_CAP", "500000000") or "500000000")
            _cap_col = pd.to_numeric(res.get("market_cap"), errors="coerce")
            _eligible_mask = (_cap_col.fillna(0) > _short_min_cap)
            if _eligible_mask.any():
                res = res[_eligible_mask].copy()
            else:
                log.warning("short mode: no symbols pass market_cap > %.0f filter", _short_min_cap)

        # Rank and sort
        # B6 (2026-05-22) — deterministic tie-breaking. score_total alone
        # leaves ties resolved by DataFrame insertion order (non-stable
        # across runs). Adding market_cap DESC as the secondary key
        # makes ranking idempotent: same factor scores → same rank,
        # always. Tertiary sort on symbol ASC handles the rare case
        # where market_cap also ties (zero-mcap rows or missing data).
        res = res.sort_values(
            ["score_total", "market_cap", "symbol"],
            ascending=[False, False, True],
            na_position="last",
        ).reset_index(drop=True)
        res["rank"] = np.arange(1, len(res) + 1)

        # Notes: include small debug summary
        res["notes"] = res.apply(
            lambda x: f"trend_pct={x.get('trend_pct'):.2f}" if pd.notna(x.get("trend_pct")) else None,
            axis=1,
        )

        # Persist enrich errors (best-effort)
        try:
            _persist_enrich_errors(run_ts, enrich_errors)
        except Exception as e:
            log.warning("Failed to persist enrich errors: %r", e)

        # ----------------------------
        # Persist broader ranked scores (top 2500) for advisor grounding
        # ----------------------------
        score_rows = res.head(TOP_K_SCORE_ROWS).copy()
        score_payload: list[dict] = []
        for _, r in score_rows.iterrows():
            score_payload.append(
                {
                    "run_ts": run_ts,
                    "user_id": scope_user_id,
                    "region": region,
                    "symbol": r.get("symbol"),
                    "name": r.get("name"),
                    "sector": r.get("sector"),
                    "industry": r.get("industry"),
                    "country": r.get("country"),
                    "currency": r.get("currency"),
                    "market_cap": _to_float(r.get("market_cap")),
                    "pe_fwd": _to_float(r.get("pe_fwd")),
                    "ps_fwd": _to_float(r.get("ps_fwd")),
                    "ev_ebitda": _to_float(r.get("ev_ebitda")),
                    "rev_cagr_3y": _to_float(r.get("rev_cagr_3y")),
                    "eps_cagr_3y": _to_float(r.get("eps_cagr_3y")),
                    "ebitda_margin": _to_float(r.get("ebitda_margin")),
                    "roe": _to_float(r.get("roe")),
                    "net_debt_ebitda": _to_float(r.get("net_debt_ebitda")),
                    "vol_1y": _to_float(r.get("vol_1y")),
                    "drawdown_1y": _to_float(r.get("drawdown_1y")),
                    "div_yield": _to_float(r.get("div_yield")),
                    "mom_12m": _to_float(r.get("mom_12m")),
                    "price": _to_float(r.get("price")),
                    "dollar_vol_90d": _to_float(r.get("dollar_vol_90d")),
                    "score_value": _to_float(r.get("score_value")),
                    "score_growth": _to_float(r.get("score_growth")),
                    "score_quality": _to_float(r.get("score_quality")),
                    "score_risk": _to_float(r.get("score_risk")),
                    "score_momentum": _to_float(r.get("score_momentum")),
                    "score_total": _to_float(r.get("score_total")),
                    "risk_band": r.get("risk_band"),
                    "style_value": _to_float(r.get("style_value")),
                    "style_growth": _to_float(r.get("style_growth")),
                    "style_quality": _to_float(r.get("score_quality")),
                    "style_momentum": _to_float(r.get("style_momentum")),
                    "notes": r.get("notes"),
                    "net_income": _to_float(r.get("net_income")),
                    "cik": r.get("cik"),
                    "score_sector_neutral_value": _to_float(r.get("score_sector_neutral_value")),
                    "score_sector_neutral_mom": _to_float(r.get("score_sector_neutral_mom")),
                    "mode": active_mode,
                    "mode_label": active["mode_label"],
                    "w_growth": w_growth,
                    "w_mom": w_mom,
                    "w_value": w_value,
                    "w_quality": w_quality,
                    "w_risk": w_risk,
                    "rationale": rationale,
                    "rank": int(r.get("rank")),
                    "universe_run_ts": universe_run_ts,
                    "data_cutoff": data_cutoff,
                }
            )
        if score_payload:
            score_table_cols = _table_columns("screen_scores")
            score_payload = [{k: v for k, v in row.items() if k in score_table_cols} for row in score_payload]
            score_cols = list(score_payload[0].keys())
            score_insert_cols = ", ".join(score_cols)
            score_insert_vals = ", ".join([f":{c}" for c in score_cols])
            has_score_user = "user_id" in score_table_cols
            conflict_clause = ""
            if has_score_user and _has_unique_index_for_columns(
                "screen_scores", ["run_ts", "user_id", "region", "symbol"]
            ):
                conflict_clause = "ON CONFLICT (run_ts, user_id, region, symbol) DO NOTHING"
            elif _has_unique_index_for_columns("screen_scores", ["run_ts", "region", "symbol"]):
                conflict_clause = "ON CONFLICT (run_ts, region, symbol) DO NOTHING"
            else:
                # Legacy environments may have drifted schema/indexes; avoid hard failure.
                log.warning(
                    "screen_scores has no matching unique index for ON CONFLICT target; inserting without conflict clause."
                )
            score_sql = (
                f"INSERT INTO screen_scores ({score_insert_cols}) VALUES ({score_insert_vals}) "
                + conflict_clause
            )
            with engine.begin() as conn:
                for chunk in _chunked_rows(score_payload, SCREENER_DB_INSERT_CHUNK_SIZE):
                    conn.execute(text(score_sql), chunk)

            # A2 retention (2026-05-22) — prune old screen_scores rows
            # AFTER the new run lands successfully, so we never delete
            # data without a replacement. Bounded at SCREENER_RETENTION_DAYS;
            # 0 disables the sweep (staging/testing).
            if SCREENER_RETENTION_DAYS > 0:
                try:
                    with engine.begin() as conn:
                        result = conn.execute(
                            text(
                                "DELETE FROM screen_scores "
                                "WHERE run_ts < now() - (:days || ' days')::interval "
                                "  AND region = :region"
                            ),
                            {"days": str(SCREENER_RETENTION_DAYS), "region": region},
                        )
                        deleted = int(getattr(result, "rowcount", 0) or 0)
                        if deleted > 0:
                            log.info(
                                "screener retention: pruned %d screen_scores rows "
                                "older than %d days (region=%s)",
                                deleted, SCREENER_RETENTION_DAYS, region,
                            )
                except Exception as _prune_err:
                    # Pruning failure must never block the screener — log + continue
                    log.warning("screener retention sweep failed: %s", _prune_err)

        # ----------------------------
        # Write top 300 to screen_results (long mode only — short mode skips to avoid overwrite)
        # ----------------------------

        if screener_mode == "short":
            # Short mode: skip screen_results write; return sorted DataFrame to caller.
            log.info("short screener run complete: %d candidates (skipping screen_results write)", len(res))
            _update_screener_run_complete(
                run_ts=run_ts,
                user_id=scope_user_id,
                rows_written=0,
                top_symbol=str(res.iloc[0].get("symbol")) if len(res) > 0 else None,
                top_name=str(res.iloc[0].get("name")) if len(res) > 0 else None,
                top_score=float(res.iloc[0].get("score_total")) if len(res) > 0 else None,
                top_risk_band=str(res.iloc[0].get("risk_band")) if len(res) > 0 else None,
                symbols_processed=processed_symbols,
                symbols_total=total_symbols,
                enrich_failures=len(enrich_errors),
                last_symbol=last_symbol,
            )
            return res.head(TOP_K_RESULTS)

        results_cols = _table_columns("screen_results")
        if not results_cols:
            log.warning("screen_results table missing.")
            try:
                _update_screener_run_failed(run_ts, scope_user_id, "screen_results table missing")
            except Exception:
                pass
            return res.head(TOP_K_RESULTS)

        top = res.head(TOP_K_RESULTS).copy()

        # Forward EPS growth from consensus (one bulk query) — the preferred
        # PEG/growth input; rev_cagr_3y is the fallback when consensus is thin.
        fwd_eps_growth = _fetch_forward_eps_growth(engine, region=region)

        # Prepare payload rows with only columns present in screen_results schema
        payload: list[dict] = []
        for _, r in top.iterrows():
            row = {
                "run_ts": run_ts,
                "user_id": scope_user_id,
                "region": region,
                "symbol": r.get("symbol"),
                "name": r.get("name"),
                "sector": r.get("sector"),
                "industry": r.get("industry"),
                "country": r.get("country"),
                "currency": r.get("currency"),
                # F2 — resilient resolver. Never write NULL when a prior
                # screen_results row has a non-null mcap or when FMP
                # key-metrics returns one. Without this, NULL-mcap symbols
                # silently fall out of downstream filters (concentration
                # flags, batch scripts that drop on `if mcap and mcap > 0`).
                "market_cap": resolve_market_cap(
                    str(r.get("symbol") or "").upper(),
                    primary=_to_float(r.get("market_cap")),
                    price=_to_float(r.get("price")),
                ),
                "pe_fwd": _to_float(r.get("pe_fwd")),
                "ps_fwd": _to_float(r.get("ps_fwd")),
                "ev_ebitda": _to_float(r.get("ev_ebitda")),
                "rev_cagr_3y": _to_float(r.get("rev_cagr_3y")),
                "eps_cagr_3y": _to_float(r.get("eps_cagr_3y")),
                "ebitda_margin": _to_float(r.get("ebitda_margin")),
                "roe": _to_float(r.get("roe")),
                # GARP literals (B): eps_growth = forward EPS growth from
                # consensus (preferred), else rev_cagr_3y (revenue CAGR) since
                # eps_cagr_3y is empty universe-wide in the XBRL pipeline.
                # peg = pe_fwd ÷ that growth%. roic has no invested-capital
                # source yet → NULL (NL screener uses the quality proxy).
                "row_kind": "factor",
                "eps_growth": _coalesce_growth(
                    fwd_eps_growth.get(str(r.get("symbol"))), _to_float(r.get("rev_cagr_3y"))
                ),
                "peg": _compute_peg(
                    _to_float(r.get("pe_fwd")),
                    _coalesce_growth(
                        fwd_eps_growth.get(str(r.get("symbol"))), _to_float(r.get("rev_cagr_3y"))
                    ),
                ),
                "net_debt_ebitda": _to_float(r.get("net_debt_ebitda")),
                "vol_1y": _to_float(r.get("vol_1y")),
                "drawdown_1y": _to_float(r.get("drawdown_1y")),
                "div_yield": _to_float(r.get("div_yield")),
                "mom_12m": _to_float(r.get("mom_12m")),
                "price": _to_float(r.get("price")),
                "dollar_vol_90d": _to_float(r.get("dollar_vol_90d")),
                "score_value": _to_float(r.get("score_value")),
                "score_growth": _to_float(r.get("score_growth")),
                "score_quality": _to_float(r.get("score_quality")),
                "score_risk": _to_float(r.get("score_risk")),
                "score_momentum": _to_float(r.get("score_momentum")),
                "score_total": _to_float(r.get("score_total")),
                "risk_band": r.get("risk_band"),
                "style_value": _to_float(r.get("style_value")),
                "style_growth": _to_float(r.get("style_growth")),
                "style_quality": _to_float(r.get("score_quality")),
                "style_momentum": _to_float(r.get("style_momentum")),
                "notes": r.get("notes"),
                "net_income": _to_float(r.get("net_income")),
                "cik": r.get("cik"),
                "score_sector_neutral_value": _to_float(r.get("score_sector_neutral_value")),
                "score_sector_neutral_mom": _to_float(r.get("score_sector_neutral_mom")),
                "mode": active_mode,
                "mode_label": active["mode_label"],
                "w_growth": w_growth,
                "w_mom": w_mom,
                "w_value": w_value,
                "w_quality": w_quality,
                "w_risk": w_risk,
                "rationale": rationale,
                "rank": int(r.get("rank")),
                "universe_run_ts": universe_run_ts,
                "data_cutoff": data_cutoff,
                "eligibility_status": "eligible",
                "eligibility_reason": None,
            }

            payload.append({k: v for k, v in row.items() if k in results_cols})

        if payload:
            cols = list(payload[0].keys())
            insert_cols = ", ".join(cols)
            insert_vals = ", ".join([f":{c}" for c in cols])

            sql = f"INSERT INTO screen_results ({insert_cols}) VALUES ({insert_vals})"
            with engine.begin() as conn:
                for chunk in _chunked_rows(payload, SCREENER_DB_INSERT_CHUNK_SIZE):
                    conn.execute(text(sql), chunk)

        # Mark run complete (best-effort)
        try:
            top_symbol = payload[0].get("symbol") if payload else None
            top_name = payload[0].get("name") if payload else None
            top_score = payload[0].get("score_total") if payload else None
            top_risk = payload[0].get("risk_band") if payload else None
            _update_screener_run_complete(
                run_ts=run_ts,
                user_id=scope_user_id,
                rows_written=len(payload),
                top_symbol=top_symbol,
                top_name=top_name,
                top_score=float(top_score) if top_score is not None else None,
                top_risk_band=top_risk,
                symbols_processed=processed_symbols,
                symbols_total=total_symbols,
                enrich_failures=len(enrich_errors),
                last_symbol=last_symbol,
            )
        except Exception as e:
            log.warning("Failed to update screener_runs complete row: %r", e)

        log.info(
            "Hybrid run complete: wrote %s rows to screen_results (run_ts=%s). enrich_failures=%s",
            len(payload),
            run_ts.isoformat(),
            len(enrich_errors),
        )

        return top

    except Exception as e:
        # Record failure meta (best-effort) and re-raise so logs show full traceback
        try:
            _update_screener_run_failed(
                run_ts,
                scope_user_id,
                repr(e),
                symbols_processed=locals().get("processed_symbols"),
                symbols_total=locals().get("total_symbols"),
                enrich_failures=len(locals().get("enrich_errors") or []),
                last_symbol=locals().get("last_symbol"),
            )
        except Exception:
            pass
        raise

# Convenience wrapper (some routes call hybrid-run)
def hybrid_run(mode: str | None = None, user_id: str | None = None) -> dict:
    df = run_hybrid_screener_configurable(mode=mode, user_id=user_id)
    if df is None or df.empty:
        return {"ok": False, "error": "Hybrid run produced no results."}
    return {"ok": True, "run_ts": _now_utc().isoformat(), "rows": int(len(df))}
