"""
Portfolio X-Ray — instant portfolio-manager-level intelligence.

Computes concentration risk, sector breakdown, style profile, valuation,
quality/income metrics, and auto-generated risk flags by joining
portfolio_positions with screen_results.  No new engine runs needed;
works immediately after CSV upload.
"""
from __future__ import annotations

import json
import logging
import os
import time
from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings
from ..data.exchange_registry import is_international, get_country_for_symbol
from ..data.sector_overrides import normalize_sector

log = logging.getLogger(__name__)

PORTFOLIO_XRAY_ENABLED = os.getenv("PORTFOLIO_XRAY_ENABLED", "1").lower() in ("1", "true", "yes")
_MAX_ETF_COUNTRY_FETCH = int(os.getenv("XRAY_MAX_ETF_COUNTRY_FETCH", "5"))

# S&P 500 benchmark values (update quarterly)
SP500_BENCHMARKS: dict[str, float] = {
    "pe_fwd": 21.5,
    "ev_ebitda": 14.2,
    "ps_fwd": 2.8,
    "div_yield": 1.35,
    "roe": 18.0,
    "ebitda_margin": 22.0,
}

# Standard GICS sectors for gap detection
GICS_SECTORS = {
    "Technology", "Healthcare", "Financial Services", "Consumer Cyclical",
    "Communication Services", "Industrials", "Consumer Defensive",
    "Energy", "Utilities", "Real Estate", "Basic Materials",
}

# Market cap buckets (USD)
_MEGA = 200_000_000_000   # 200B+
_LARGE = 10_000_000_000   # 10B-200B
_MID = 2_000_000_000      # 2B-10B

# ---------------------------------------------------------------------------
# Process-level TTL cache
# ---------------------------------------------------------------------------
_XRAY_CACHE: dict[str, tuple[float, dict]] = {}
_XRAY_CACHE_TTL = 120  # seconds


def _xray_cache_get(key: str) -> dict | None:
    entry = _XRAY_CACHE.get(key)
    if entry and (time.monotonic() - entry[0]) < _XRAY_CACHE_TTL:
        return entry[1]
    return None


def _xray_cache_set(key: str, value: dict) -> None:
    _XRAY_CACHE[key] = (time.monotonic(), value)


def invalidate_xray_cache(user_id: str | None = None) -> None:
    if user_id:
        prefix = f"{user_id}:"
        keys = [k for k in _XRAY_CACHE if k.startswith(prefix)]
        for k in keys:
            _XRAY_CACHE.pop(k, None)
    else:
        _XRAY_CACHE.clear()


def _table_exists(conn, table_name: str) -> bool:
    """Check if a table exists in the database."""
    try:
        if conn.engine.dialect.name == "sqlite":
            row = conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=:t"
            ), {"t": table_name}).first()
        else:
            row = conn.execute(text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema='public' AND table_name=:t LIMIT 1"
            ), {"t": table_name}).first()
        return bool(row)
    except Exception:
        return False


def _fetch_etf_country_weights_batch(conn, etf_symbols: list[str]) -> dict[str, list[dict]]:
    """Fetch ETF country weight breakdowns from etf_analysis table.

    Returns dict keyed by symbol → list of {"country": str, "weight_pct": float}.
    Uses latest run_ts per symbol.  Returns empty dict on failure.
    """
    if not etf_symbols:
        return {}
    try:
        if not _table_exists(conn, "etf_analysis"):
            return {}
        # Build parameterised IN clause
        placeholders = ", ".join(f":s{i}" for i in range(len(etf_symbols)))
        params = {f"s{i}": sym.upper() for i, sym in enumerate(etf_symbols)}
        is_sqlite = conn.engine.dialect.name == "sqlite"
        if is_sqlite:
            # SQLite doesn't support DISTINCT ON — use GROUP BY with MAX
            rows = conn.execute(text(f"""
                SELECT symbol, country_weights_json
                FROM etf_analysis
                WHERE UPPER(symbol) IN ({placeholders})
                  AND country_weights_json IS NOT NULL
                ORDER BY run_ts DESC
            """), params).fetchall()
        else:
            rows = conn.execute(text(f"""
                SELECT DISTINCT ON (symbol) symbol, country_weights_json
                FROM etf_analysis
                WHERE UPPER(symbol) IN ({placeholders})
                  AND country_weights_json IS NOT NULL
                ORDER BY symbol, run_ts DESC
            """), params).fetchall()
        result: dict[str, list[dict]] = {}
        for r in rows:
            sym = r[0]
            if sym in result:
                continue  # already have latest for this symbol
            raw = r[1]
            if isinstance(raw, str):
                try:
                    parsed = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    continue
            elif isinstance(raw, list):
                parsed = raw
            else:
                continue
            if parsed and isinstance(parsed, list):
                result[sym] = parsed
        return result
    except Exception as e:
        log.warning("_fetch_etf_country_weights_batch failed: %s", e)
        return {}


# Phase 7.34/Bug 5 — Geographic exposure showed both "US" and
# "United States" as separate buckets because vendors return
# inconsistent country naming (FMP ETF holdings use "US", individual
# position country fields use "United States"). Normalize at the
# bucketing seam so the same place is one entry, not two.
_COUNTRY_ALIASES: dict[str, str] = {
    "US": "United States",
    "USA": "United States",
    "U.S.": "United States",
    "U.S.A.": "United States",
    "UNITED STATES": "United States",
    "UNITED STATES OF AMERICA": "United States",
    "AMERICA": "United States",
    "UK": "United Kingdom",
    "U.K.": "United Kingdom",
    "GREAT BRITAIN": "United Kingdom",
    "BRITAIN": "United Kingdom",
    "UNITED KINGDOM": "United Kingdom",
    "HK": "Hong Kong",
    "HONG KONG": "Hong Kong",
    "PRC": "China",
    "MAINLAND CHINA": "China",
    "CHINA": "China",
    "ROC": "Taiwan",
    "TAIWAN": "Taiwan",
    "REPUBLIC OF KOREA": "South Korea",
    "SOUTH KOREA": "South Korea",
    "KOREA": "South Korea",
    "RUSSIAN FEDERATION": "Russia",
    "UAE": "United Arab Emirates",
    "U.A.E.": "United Arab Emirates",
}


def _normalize_country(c: str | None) -> str:
    """Canonicalise a country label so "US", "USA", "U.S.", and
    "United States" all bucket together. Unknown / empty → "Unknown"."""
    if not c:
        return "Unknown"
    s = str(c).strip()
    if not s:
        return "Unknown"
    canonical = _COUNTRY_ALIASES.get(s.upper())
    if canonical:
        return canonical
    return s


def _safe_float(v, default: float = 0.0) -> float:
    if v is None:
        return default
    try:
        f = float(v)
        return f if f == f else default  # NaN check
    except (ValueError, TypeError):
        return default


def get_effective_hhi(user_id: str, region: str = "us") -> int:
    """Return look-through HHI for a user's portfolio, falling back to raw.

    Consumers that need concentration awareness (action plans, strategy,
    new-money allocator) should call this instead of recomputing raw HHI
    from position weights, which ignores ETF decomposition.

    Returns 0 if xray computation fails or the portfolio is empty.
    """
    try:
        xray = compute_portfolio_xray(user_id, region=region)
        conc = xray.get("xray", {}).get("concentration", {})
        lt = conc.get("look_through") or {}
        return lt.get("effective_hhi") or conc.get("hhi", 0)
    except Exception:
        return 0


def compute_portfolio_xray(
    user_id: str,
    account_id: str | None = None,
    region: str = "us",
    display_currency: str = "USD",
    skip_cache: bool = False,
) -> dict:
    """
    Compute portfolio X-Ray: concentration, sector breakdown, style profile,
    valuation vs benchmarks, quality/income metrics, and risk flags.

    Returns {"ok": True, "xray": {...}} on success.
    Returns {"ok": True, "xray": None, "reason": ...} when no data.
    Never raises.
    """
    if not PORTFOLIO_XRAY_ENABLED:
        return {"ok": True, "xray": None, "reason": "feature_disabled"}

    uid = (user_id or "").strip()
    if not uid:
        return {"ok": True, "xray": None, "reason": "no_user_id"}

    cache_key = f"{uid}:{account_id or ''}:{region}"
    if not skip_cache:
        cached = _xray_cache_get(cache_key)
        if cached is not None:
            log.info("xray cache hit for %s", cache_key)
            return cached

    try:
        eng = get_engine()
        with eng.connect() as conn:
            # --- Load positions from portfolio_positions ---
            rows = [
                dict(r) for r in conn.execute(text("""
                    SELECT p.symbol, p.qty, p.mkt_value, p.mkt_price,
                           p.exchange_suffix, p.local_currency
                    FROM portfolio_positions p
                    WHERE (p.user_id = :uid OR p.user_id IS NULL)
                      AND COALESCE(p.qty, 0) <> 0
                    ORDER BY COALESCE(p.mkt_value, 0) DESC
                """), {"uid": uid}).mappings().all()
            ]

        if not rows:
            return {"ok": True, "xray": None, "reason": "no_positions"}

        # --- Dedup + enrich via centralized enrichment layer ---
        seen: set[str] = set()
        positions: list[dict] = []
        for r in rows:
            sym = str(r.get("symbol") or "").upper().strip()
            if sym and sym not in seen:
                seen.add(sym)
                positions.append(dict(r))

        # Phase 7.24/Bug 3 hotfix — strip crypto tickers (BTC/ETH/ADA/…)
        # at read time so x-ray never considers them. They leaked in from
        # historical CSV uploads and the equity quote API prices them as
        # ~$21 ETH / $32 BTC. Ingest guard blocks new rows; this closes
        # the loop on any pre-existing pollution that survived cleanup.
        try:
            from ..integrations.csv_import import _is_crypto_symbol
            positions = [p for p in positions if not _is_crypto_symbol(p.get("symbol") or "")]
        except Exception:
            pass

        # Batch enrichment: replaces screen_results JOIN + etf_reference JOIN
        # + sector fallback + GICS override + country fallback + div_yield fallback
        from .symbol_enrichment import get_enriched_symbols
        syms_all = [str(p.get("symbol") or "").upper().strip() for p in positions]
        enriched = get_enriched_symbols(syms_all, region=region, skip_cache=skip_cache)

        # Demo user override: inject static enrichment data directly.
        # screen_results INSERT fails in production (missing columns like
        # roe, ebitda_margin etc.), so detect demo users and overlay static
        # data from _DEMO_SCREEN_DATA with highest priority.
        try:
            from .demo_seeder import _DEMO_SCREEN_DATA, TEMPLATES
            _port_syms = set(syms_all)
            _is_demo = any(
                _port_syms == {h["symbol"] for h in tpl}
                for tpl in TEMPLATES.values()
            )
            if _is_demo:
                log.info("xray: detected demo portfolio, injecting enrichment overrides")
                for sym in syms_all:
                    demo_d = _DEMO_SCREEN_DATA.get(sym)
                    if demo_d:
                        if sym not in enriched:
                            enriched[sym] = {}
                        for k, v in demo_d.items():
                            if v is not None:
                                enriched[sym][k] = v
        except Exception as _de:
            log.warning("xray demo enrichment override failed: %s", _de)

        for pos in positions:
            sym = str(pos.get("symbol") or "").upper().strip()
            enr = enriched.get(sym, {})
            for field in ("sector", "industry", "country", "asset_class",
                          "pe_fwd", "ps_fwd", "ev_ebitda", "market_cap", "price",
                          "roe", "ebitda_margin", "div_yield", "expense_ratio",
                          "rev_cagr_3y", "mom_12m", "vol_1y", "drawdown_1y", "beta",
                          "score_value", "score_growth", "score_quality",
                          "score_momentum", "score_risk"):
                if pos.get(field) is None and enr.get(field) is not None:
                    pos[field] = enr[field]
            # Map enrichment asset_class to etf_asset_class for downstream ETF detection
            if enr.get("asset_class") and not pos.get("etf_asset_class"):
                ac = enr["asset_class"]
                # Normalize equity_etf → equity so downstream checks work
                if ac and str(ac).lower().strip() in ("equity_etf", "equity_etfs"):
                    ac = "equity"
                pos["etf_asset_class"] = ac

        # --- Price fallback for CSV-uploaded positions ---
        # CSV uploads store mkt_value=0 and mkt_price=0; use screen_results.price
        # or market_price_daily as fallback (same pattern as enrich_holdings).
        for p in positions:
            mv = _safe_float(p.get("mkt_value"))
            if mv <= 0:
                qty = _safe_float(p.get("qty"))
                price = _safe_float(p.get("mkt_price"))
                if price <= 0:
                    price = _safe_float(p.get("price"))  # screen_results.price
                if qty > 0 and price > 0:
                    p["mkt_value"] = round(qty * price, 2)

        # Tier 2: market_price_daily fallback for symbols still at zero
        syms_needing_price = [
            str(p.get("symbol") or "").upper().strip()
            for p in positions
            if _safe_float(p.get("mkt_value")) <= 0 and _safe_float(p.get("qty")) > 0
        ]
        if syms_needing_price:
            try:
                from .portfolio_metrics import _latest_price_by_symbol
                price_fb = _latest_price_by_symbol(region, syms_needing_price)
                for p in positions:
                    if _safe_float(p.get("mkt_value")) <= 0:
                        sym = str(p.get("symbol") or "").upper().strip()
                        if sym in price_fb:
                            p["mkt_value"] = round(_safe_float(p.get("qty")) * price_fb[sym], 2)
            except Exception as e:
                log.warning("xray price fallback from market_price_daily failed: %s", e)

        # --- Convert mkt_value to display_currency ---
        if display_currency and display_currency != "USD":
            from ..data.fx_rates import convert_currency
            for p in positions:
                local_ccy = (p.get("local_currency") or "USD").upper()
                mv = _safe_float(p.get("mkt_value"))
                if mv and local_ccy != display_currency:
                    converted = convert_currency(mv, local_ccy, display_currency)
                    if converted is not None:
                        p["mkt_value"] = converted

        # --- Compute total value and weights ---
        total_value = sum(_safe_float(p.get("mkt_value")) for p in positions)
        if total_value <= 0:
            return {"ok": True, "xray": None, "reason": "zero_portfolio_value"}

        for p in positions:
            p["weight"] = _safe_float(p.get("mkt_value")) / total_value

        # Re-sort by weight after price fallback (CSV uploads start with mkt_value=0)
        positions.sort(key=lambda p: p["weight"], reverse=True)

        # --- Concentration ---
        weights_sorted = sorted([p["weight"] for p in positions], reverse=True)
        top_5_weight = round(sum(weights_sorted[:5]) * 100, 1)
        top_10_weight = round(sum(weights_sorted[:10]) * 100, 1)
        hhi = round(sum(w ** 2 for w in weights_sorted) * 10000)
        max_pos = positions[0]  # sorted by weight desc after fallback
        # Phase 7.35 — match the canonical retail-portfolio ladder used
        # by the frontend `concentrationLabel()` helper. Was 1000/1500/2500
        # ("Very High / High / Moderate / Low") which disagreed with the
        # frontend (Phase 7.34's 1500/2500). Now both sides use the
        # 1000/2000/3000 ladder so Berkshire (HHI ≈ 1185) reads
        # "Moderate" everywhere — not "low" on one card and "moderately
        # concentrated" on another.
        def _hhi_label(h: int) -> str:
            return ("Very High" if h >= 3000 else "High" if h >= 2000
                    else "Moderate" if h >= 1000 else "Low")

        concentration = {
            "hhi": hhi,
            "hhi_label": _hhi_label(hhi),
            "top_5_weight": top_5_weight,
            "top_10_weight": top_10_weight,
            "max_single": {
                "symbol": str(max_pos.get("symbol") or ""),
                "weight": round(max_pos["weight"] * 100, 1),
            },
            "position_count": len(positions),
        }

        # --- Look-through concentration (decompose ETFs) ---
        try:
            from .portfolio_overlap import fetch_etf_constituents, _get_common_etf_data
            _seed_data = _get_common_etf_data()
            effective_weights: dict[str, float] = {}
            total_underlying = 0  # sum of total_holdings across all equity ETFs
            _etf_total_holdings: dict[str, int] = {}
            for p in positions:
                sym = str(p.get("symbol") or "").upper().strip()
                w = p.get("weight", 0)
                etf_ac = str(p.get("etf_asset_class") or "").lower().strip()
                if etf_ac in ("equity", "equities"):
                    constituents = fetch_etf_constituents(sym)
                    # Fallback to seed data if DB has no constituents
                    if not constituents and sym in _seed_data:
                        constituents = [
                            {"symbol": csym, "weight_pct": cw}
                            for csym, cw in _seed_data[sym]
                        ]
                    if constituents:
                        total_cw = sum(float(c.get("weight_pct") or 0) for c in constituents)
                        if total_cw > 0:
                            for c in constituents:
                                csym = str(c.get("symbol") or "").upper().strip()
                                cw = float(c.get("weight_pct") or 0)
                                if csym and cw > 0:
                                    effective_weights[csym] = effective_weights.get(csym, 0) + w * (cw / total_cw)
                            continue
                # Stock or ETF without constituents → keep as-is
                effective_weights[sym] = effective_weights.get(sym, 0) + w

            # Look up total_holdings from etf_reference for accurate count
            try:
                _etf_syms_for_count = [
                    str(p.get("symbol") or "").upper().strip()
                    for p in positions
                    if str(p.get("etf_asset_class") or "").lower() in ("equity", "equities")
                ]
                if _etf_syms_for_count:
                    eng2 = get_engine()
                    with eng2.connect() as conn2:
                        ph = ", ".join(f":s{i}" for i in range(len(_etf_syms_for_count)))
                        pm = {f"s{i}": s for i, s in enumerate(_etf_syms_for_count)}
                        rows2 = conn2.execute(
                            text(f"SELECT symbol, total_holdings FROM etf_reference WHERE symbol IN ({ph})"),
                            pm,
                        ).fetchall()
                        for r in rows2:
                            if r[1] is not None:
                                _etf_total_holdings[r[0]] = int(r[1])
                                total_underlying += int(r[1])
            except Exception as e2:
                log.warning("look-through total_holdings fetch failed: %s", e2)

            # Add non-ETF positions to total underlying count
            non_etf_count = sum(1 for p in positions
                                if str(p.get("etf_asset_class") or "").lower() not in ("equity", "equities"))
            total_underlying += non_etf_count

            eff_weights_sorted = sorted(effective_weights.values(), reverse=True)
            eff_hhi = round(sum(w ** 2 for w in eff_weights_sorted) * 10000)
            eff_top = sorted(effective_weights.items(), key=lambda x: -x[1])[:5]
            concentration["look_through"] = {
                "effective_hhi": eff_hhi,
                "effective_hhi_label": _hhi_label(eff_hhi),
                "effective_top_holdings": [
                    {"symbol": s, "weight_pct": round(w * 100, 2)} for s, w in eff_top
                ],
                "effective_position_count": len(effective_weights),
                "total_underlying_estimate": total_underlying if total_underlying > 0 else None,
                "etf_holdings_breakdown": _etf_total_holdings if _etf_total_holdings else None,
                "note": "effective_position_count covers top-weighted holdings only; total_underlying_estimate reflects full ETF holdings",
            }
        except Exception as e:
            log.warning("look-through concentration failed: %s", e)

        # --- Sector breakdown (with ETF look-through) ---
        # Build sector lookup for constituent symbols from screen_results
        from .portfolio_overlap import resolve_etf_sector_weights
        _constituent_sector_map: dict[str, str] = {}
        for p in positions:
            sym = str(p.get("symbol") or "").upper().strip()
            sec = str(p.get("sector") or "").strip()
            if sym and sec:
                _constituent_sector_map[sym] = sec
        # Also load sectors for ETF constituent symbols not in the portfolio
        _etf_syms = [
            str(p.get("symbol") or "").upper().strip()
            for p in positions
            if p.get("etf_asset_class") and str(p.get("etf_asset_class")).lower() in ("equity", "equities")
        ]
        if _etf_syms:
            try:
                eng2 = get_engine()
                with eng2.connect() as conn2:
                    # Gather all constituent symbols for portfolio ETFs
                    _all_csyms: set[str] = set()
                    for es in _etf_syms:
                        crows = conn2.execute(text(
                            "SELECT constituent_symbol FROM etf_constituents "
                            "WHERE etf_symbol = :etf AND constituent_symbol NOT LIKE '\\_%' ESCAPE '\\'"
                        ), {"etf": es}).all()
                        _all_csyms.update(str(r[0]).upper() for r in crows)
                    # Remove symbols we already have sector data for
                    _missing = _all_csyms - set(_constituent_sector_map.keys())
                    if _missing:
                        # Use centralized enrichment for constituent sectors
                        _csym_enriched = get_enriched_symbols(list(_missing), region=region)
                        for s, edata in _csym_enriched.items():
                            sec = edata.get("sector")
                            if sec:
                                _constituent_sector_map[s] = sec
            except Exception as e:
                log.warning("ETF look-through constituent sector lookup failed: %s", e)

        etfs_decomposed: list[str] = []
        sector_map: dict[str, float] = {}
        for p in positions:
            sym = str(p.get("symbol") or "").upper().strip()
            w = p["weight"]
            etf_ac = str(p.get("etf_asset_class") or "").lower()

            if etf_ac in ("equity", "equities"):
                # Phase 7.24/Bug 5 — normalize the ETF fallback so variants
                # like "Health Care" roll up to "Healthcare" and don't leak
                # a non-canonical sector into the rollup.
                fallback = normalize_sector(p.get("sector"))
                etf_sectors = resolve_etf_sector_weights(
                    sym, _constituent_sector_map, fallback_sector=fallback,
                )
                # Only count as decomposed if we got real sector data (not just fallback)
                if len(etf_sectors) > 1 or (len(etf_sectors) == 1 and fallback not in etf_sectors):
                    etfs_decomposed.append(sym)
                for sector, frac in etf_sectors.items():
                    # Normalize every sector key coming out of ETF look-through
                    # too — the constituent sector map is populated by
                    # enrichment that may still carry FMP-raw labels.
                    norm = normalize_sector(sector)
                    sector_map[norm] = sector_map.get(norm, 0.0) + w * frac
            else:
                # Phase 7.24/Bug 5 — canonicalise per-symbol sectors before
                # aggregating. `portfolio_positions.sector` can carry any of
                # {"Healthcare", "Health Care", "Financial Services",
                # "Financials", "Information Technology", …} depending on
                # the provider that wrote it. Without normalization the
                # GICS_SECTORS set-difference mislabels covered sectors as
                # "missing" (user reported: 4 healthcare names held, but
                # "missing Healthcare" still fired).
                sector = normalize_sector(p.get("sector"))
                sector_map[sector] = sector_map.get(sector, 0.0) + w
        # S&P 500 approximate sector weights (March 2026)
        SECTOR_BENCHMARK = {
            "Technology": 31.0, "Healthcare": 12.5, "Financial Services": 13.0,
            "Consumer Cyclical": 10.5, "Communication Services": 9.0,
            "Industrials": 8.5, "Consumer Defensive": 6.0, "Energy": 3.5,
            "Utilities": 2.5, "Real Estate": 2.5, "Basic Materials": 2.0,
        }
        sector_weights = [
            {"sector": s, "weight": round(w * 100, 1)}
            for s, w in sorted(sector_map.items(), key=lambda x: -x[1])
        ]
        present_sectors = {s["sector"] for s in sector_weights if s["weight"] > 1.0}
        missing_sectors = sorted(GICS_SECTORS - present_sectors - {"Unknown"})

        # Sector details with benchmark comparison and top holdings
        sector_details = {}
        # Build per-sector holdings list (with ETF look-through)
        sector_holdings: dict[str, list[dict]] = {}
        for p in positions:
            sym = str(p.get("symbol") or "").upper().strip()
            w = p["weight"]
            etf_ac = str(p.get("etf_asset_class") or "").lower()

            if etf_ac in ("equity", "equities") and sym in etfs_decomposed:
                # Phase 7.24/Bug 5 — normalize here too so sector_holdings
                # keys match the canonical sector_map keys used above.
                fallback = normalize_sector(p.get("sector"))
                etf_sectors = resolve_etf_sector_weights(
                    sym, _constituent_sector_map, fallback_sector=fallback,
                )
                for sector, frac in etf_sectors.items():
                    sec_norm = normalize_sector(sector)
                    if sec_norm not in sector_holdings:
                        sector_holdings[sec_norm] = []
                    sector_holdings[sec_norm].append({
                        "symbol": sym,
                        "weight_pct": round(w * frac * 100, 1),
                        "via_etf": True,
                    })
            else:
                sec = normalize_sector(p.get("sector"))
                if sec not in sector_holdings:
                    sector_holdings[sec] = []
                sector_holdings[sec].append({
                    "symbol": p.get("symbol", ""),
                    "weight_pct": round(w * 100, 1),
                })
        for sw in sector_weights:
            sec = sw["sector"]
            bench = SECTOR_BENCHMARK.get(sec, 0.0)
            delta = round(sw["weight"] - bench, 1)
            top_h = sorted(
                sector_holdings.get(sec, []),
                key=lambda x: -x["weight_pct"],
            )[:3]
            sector_details[sec] = {
                "weight_pct": sw["weight"],
                "benchmark_pct": bench,
                "delta_pct": delta,
                "top_holdings": top_h,
            }
        # Add missing sectors
        for ms in missing_sectors:
            bench = SECTOR_BENCHMARK.get(ms, 0.0)
            sector_details[ms] = {
                "weight_pct": 0.0,
                "benchmark_pct": bench,
                "delta_pct": round(-bench, 1),
                "top_holdings": [],
            }

        # --- Geography breakdown (ETF look-through) ---
        # For ETFs, decompose into constituent countries using etf_analysis data.
        # For stocks, use position-level country from screen_results/etf_reference.
        etf_syms = [p["symbol"] for p in positions if p.get("etf_asset_class")]
        etf_country_map: dict[str, list[dict]] = {}
        if etf_syms:
            # Open a fresh connection — the original `conn` from positions query is closed
            with eng.connect() as geo_conn:
                etf_country_map = _fetch_etf_country_weights_batch(geo_conn, etf_syms)

        # On-demand FMP fetch for ETFs missing from DB (capped)
        missing_etfs = [s for s in etf_syms if s not in etf_country_map]
        if missing_etfs:
            try:
                from .etf_analysis_engine import _fetch_country_weights
                for sym in missing_etfs[:_MAX_ETF_COUNTRY_FETCH]:
                    cw = _fetch_country_weights(sym)
                    if cw:
                        etf_country_map[sym] = cw
            except Exception as e:
                log.warning("on-demand ETF country fetch failed: %s", e)

        country_map: dict[str, float] = {}
        for p in positions:
            sym = p["symbol"]
            w = p["weight"]
            if sym in etf_country_map and etf_country_map[sym]:
                # Decompose ETF weight across constituent countries
                cw = etf_country_map[sym]
                total_pct = sum(_safe_float(c.get("weight_pct")) for c in cw)
                if total_pct > 0:
                    for c in cw:
                        # Phase 7.34/Bug 5 — normalize aliases (US/USA/U.S./
                        # United States) to one canonical bucket per country.
                        ctry = _normalize_country(c.get("country"))
                        frac = _safe_float(c["weight_pct"]) / total_pct
                        country_map[ctry] = country_map.get(ctry, 0.0) + w * frac
                else:
                    country = _normalize_country(p.get("country"))
                    country_map[country] = country_map.get(country, 0.0) + w
            else:
                # Stock or ETF without country data — use position-level country
                country = _normalize_country(p.get("country"))
                country_map[country] = country_map.get(country, 0.0) + w
        geography_weights = sorted(
            [{"country": c, "weight_pct": round(w * 100, 1)} for c, w in country_map.items()],
            key=lambda x: -x["weight_pct"],
        )

        # --- Theme exposure ---
        theme_weights = _compute_theme_exposure(positions)

        # --- Asset class breakdown ---
        asset_class_weights = _compute_asset_class(positions)

        # --- Market cap distribution ---
        cap_buckets = {"mega": 0.0, "large": 0.0, "mid": 0.0, "small": 0.0}
        cap_covered_weight = 0.0
        for p in positions:
            mc = _safe_float(p.get("market_cap"))
            w = p["weight"]
            if mc > 0:
                cap_covered_weight += w
                if mc >= _MEGA:
                    cap_buckets["mega"] += w
                elif mc >= _LARGE:
                    cap_buckets["large"] += w
                elif mc >= _MID:
                    cap_buckets["mid"] += w
                else:
                    cap_buckets["small"] += w
        # Normalize to 100% of covered portion (largest-remainder rounding)
        if cap_covered_weight > 0:
            import math as _math
            _raw = {k: v / cap_covered_weight * 100 for k, v in cap_buckets.items() if v > 0}
            _floored = {k: _math.floor(v * 10) / 10 for k, v in _raw.items()}
            _remainder = round(100.0 - sum(_floored.values()), 1)
            for _k in sorted(_raw, key=lambda _k: (_raw[_k] * 10) % 1, reverse=True):
                if _remainder < 0.05:
                    break
                _floored[_k] = round(_floored[_k] + 0.1, 1)
                _remainder = round(_remainder - 0.1, 1)
            cap_buckets = {b: _floored.get(b, 0.0) for b in cap_buckets}

        # --- Weighted aggregates ---
        def _weighted_avg(field: str, max_sane: float | None = None, precision: int = 2) -> float | None:
            total_w = 0.0
            acc = 0.0
            for p in positions:
                v = _safe_float(p.get(field), default=float("nan"))
                if v != v:  # NaN
                    continue
                if max_sane is not None and abs(v) > max_sane:
                    continue  # skip clearly corrupt values
                w = p["weight"]
                acc += v * w
                total_w += w
            return round(acc / total_w, precision) if total_w > 0.05 else None

        valuation = {
            "pe": _weighted_avg("pe_fwd"),
            "ev_ebitda": _weighted_avg("ev_ebitda"),
            "ps": _weighted_avg("ps_fwd"),
        }
        # 2026-05-17 — convention change: screen_results.roe + ebitda_margin
        # now stored as PERCENTAGE POINTS (e.g. 15.0 for 15%, see screener.py
        # + analyst.py + portfolio.py writers all aligned to this).
        # Previously this code multiplied by 100 assuming decimal-fraction
        # storage; that doubled the unit and produced 4622% ROEs.
        # div_yield retains the decimal-fraction convention (0.013 = 1.3%).
        _roe_raw = _weighted_avg("roe")
        _margin_raw = _weighted_avg("ebitda_margin")
        _yield_raw = _weighted_avg("div_yield", max_sane=0.25, precision=6)
        quality = {
            "roe": round(_roe_raw, 1) if _roe_raw is not None else None,
            "ebitda_margin": round(_margin_raw, 1) if _margin_raw is not None else None,
        }
        income = {
            "div_yield": round(_yield_raw * 100, 2) if _yield_raw is not None else None,
        }
        style = {
            "growth": _weighted_avg("score_growth"),
            "value": _weighted_avg("score_value"),
            "momentum": _weighted_avg("score_momentum"),
            "quality_score": _weighted_avg("score_quality"),
        }
        growth_metrics = {
            "rev_cagr_3y": _weighted_avg("rev_cagr_3y"),
            "mom_12m": _weighted_avg("mom_12m"),
        }
        risk_profile = {
            "vol_1y": _weighted_avg("vol_1y"),
            "drawdown_1y": _weighted_avg("drawdown_1y"),
            "beta": _weighted_avg("beta"),
        }

        # --- Coverage ---
        covered = sum(1 for p in positions if p.get("sector") and str(p.get("sector")).strip() not in ("", "Unknown"))
        coverage_pct = round(covered / len(positions) * 100, 1)

        # --- Risk flags ---
        risk_flags = _compute_risk_flags(
            positions=positions,
            concentration=concentration,
            sector_weights=sector_weights,
            missing_sectors=missing_sectors,
            valuation=valuation,
            quality=quality,
            income=income,
            geography_weights=geography_weights,
        )

        xray = {
            "concentration": concentration,
            "sector_weights": sector_weights,
            "sector_details": sector_details,
            "sector_look_through": {
                "enabled": len(etfs_decomposed) > 0,
                "etfs_decomposed": etfs_decomposed,
            },
            # Tell the LLM exactly what `benchmark_pct` and `delta_pct`
            # in sector_details mean. Previously the model treated the
            # delta as "deficit to fix" — index-matching by default.
            # This meta explicitly labels the benchmark as reference,
            # not target, and lists when the gap actually matters.
            "sector_benchmark_meta": {
                "benchmark_source": "S&P 500 (approximate March 2026 weights)",
                "purpose": "reference_only",
                "interpretation": (
                    "Delta vs S&P 500 is reference data, NOT a target to converge to. "
                    "A deliberate growth/value/sector portfolio will show large negative "
                    "deltas by design. Do not flag a missing sector as a 'gap to fill' "
                    "unless the user's stated goal/thesis would benefit from it."
                ),
            },
            "missing_sectors": missing_sectors,
            "geography_weights": geography_weights,
            "theme_weights": theme_weights,
            "asset_class_weights": asset_class_weights,
            "market_cap_distribution": cap_buckets,
            "valuation": valuation,
            "quality": quality,
            "income": income,
            "style": style,
            "growth_metrics": growth_metrics,
            "risk_profile": risk_profile,
            "benchmarks": SP500_BENCHMARKS,
            "risk_flags": risk_flags,
            "coverage_pct": coverage_pct,
        }

        result = {"ok": True, "xray": xray}
        # Don't cache degraded responses (empty/unknown sectors) — they'd lock
        # bad data for 120s and prevent the frontend retry from getting fresh data
        sw = xray.get("sector_weights", [])
        is_degraded = not sw or all(
            s.get("sector") == "Unknown" for s in sw
        )
        if not is_degraded:
            _xray_cache_set(cache_key, result)
        return result

    except Exception as e:
        log.exception("compute_portfolio_xray failed: %s", e)
        return {"ok": False, "error": str(e)}


def _compute_asset_class(positions: list[dict]) -> list[dict]:
    """Classify holdings into asset classes: Equities, Fixed Income, Cash, Alternatives.

    Uses etf_asset_class from etf_reference (DB-driven) when available,
    falls back to hardcoded symbol sets for ETFs not in the reference table.
    """
    # Fallback sets for ETFs not in etf_reference
    _BOND_ETFS = {
        "BND", "AGG", "BNDX", "TLT", "IEF", "SHY", "TIP", "LQD", "HYG",
        "JNK", "MUB", "VCIT", "VCSH", "VGIT", "VGSH", "VGLT", "SCHZ",
        "SCHO", "SCHR", "BSV", "BIV", "BLV", "GOVT", "MBB", "VMBS",
        "FLOT", "SHV", "IGSB", "IGIB", "USIG", "SUSC", "TOTL", "BOND",
        "FBND", "FIXD", "JPST", "MINT", "NEAR", "GSY",
    }
    _CASH_ETFS = {
        "BIL", "SGOV", "SHV", "USFR", "TFLO", "GBIL", "CSHI",
        "PULS", "ICSH", "SPAXX", "FDRXX", "VMFXX", "SWVXX",
    }
    _ALT_ETFS = {
        "GLD", "IAU", "SLV", "GLDM", "PDBC", "DJP", "GSG", "DBC",
        "BITO", "IBIT", "FBTC", "ARKB", "BITB",
        "VNQ", "VNQI", "XLRE", "IYR", "SCHH",
    }
    _BOND_INDUSTRIES = {"bond", "fixed income", "treasury", "municipal"}

    # DB asset_class mapping: 'fixed_income' → 'Fixed Income', etc.
    _AC_MAP = {
        "fixed_income": "Fixed Income",
        "cash": "Cash",
        "alternatives": "Alternatives",
        "equity": "Equities",
        "equity_etf": "Equities",       # belt-and-suspenders for unnormalized data
        "equity_etfs": "Equities",
    }

    classes: dict[str, float] = {"Equities": 0.0, "Fixed Income": 0.0, "Cash": 0.0, "Alternatives": 0.0}

    for p in positions:
        sym = str(p.get("symbol") or "").upper().strip()
        industry = str(p.get("industry") or "").lower().strip()
        w = p["weight"]

        # Priority 1: DB-driven etf_asset_class from etf_reference JOIN
        db_ac = str(p.get("etf_asset_class") or "").strip().lower()
        if db_ac and db_ac in _AC_MAP:
            classes[_AC_MAP[db_ac]] += w
            continue

        # Priority 2: Hardcoded fallback sets
        if sym in _CASH_ETFS:
            classes["Cash"] += w
        elif sym in _BOND_ETFS or any(kw in industry for kw in _BOND_INDUSTRIES):
            classes["Fixed Income"] += w
        elif sym in _ALT_ETFS:
            classes["Alternatives"] += w
        else:
            classes["Equities"] += w

    return [
        {"asset_class": ac, "weight_pct": round(w * 100, 1)}
        for ac, w in classes.items()
        if w > 0.001
    ]


def _compute_theme_exposure(positions: list[dict]) -> list[dict]:
    """Map holdings to investment themes based on industry + score/yield data."""
    # Theme rules: industry keyword matching + quantitative thresholds
    _INDUSTRY_THEMES: dict[str, list[str]] = {
        "AI & Semiconductors": ["Semiconductor", "Artificial Intelligence"],
        "Cloud & Software": ["Software", "Cloud", "SaaS", "Information Technology Services"],
        "Clean Energy": ["Solar", "Wind", "Renewable", "Clean Energy"],
        "Healthcare Innovation": ["Biotech", "Biotechnology", "Genomics", "Medical Devices"],
        "Fintech & Payments": ["Fintech", "Payment", "Digital Payments", "Financial Technology"],
        "E-Commerce & Digital": ["E-Commerce", "Internet Retail", "Online"],
        "Cybersecurity": ["Cybersecurity", "Security Software"],
    }
    # Known AI-heavy symbols (supplements industry matching)
    _AI_SYMBOLS = {"NVDA", "AMD", "AVGO", "MRVL", "ARM", "SMCI", "PLTR", "AI", "SNOW", "MU"}

    theme_map: dict[str, float] = {}
    theme_holdings: dict[str, list[str]] = {}

    for p in positions:
        sym = str(p.get("symbol") or "").upper().strip()
        industry = str(p.get("industry") or "").strip()
        sector = str(p.get("sector") or "").strip()
        w = p["weight"]

        matched_themes: set[str] = set()

        # Industry keyword matching
        for theme, keywords in _INDUSTRY_THEMES.items():
            for kw in keywords:
                if kw.lower() in industry.lower():
                    matched_themes.add(theme)
                    break

        # AI symbol override
        if sym in _AI_SYMBOLS:
            matched_themes.add("AI & Semiconductors")

        # Healthcare Innovation: sector = Healthcare + biotech industry
        if sector == "Healthcare" and "Healthcare Innovation" not in matched_themes:
            for kw in ["Biotech", "Biotechnology", "Genomics", "Medical Devices", "Diagnostics"]:
                if kw.lower() in industry.lower():
                    matched_themes.add("Healthcare Innovation")
                    break

        # Quantitative themes
        div_yield = _safe_float(p.get("div_yield"))
        if div_yield > 2.5:
            matched_themes.add("Dividend & Income")
        score_growth = _safe_float(p.get("score_growth"))
        if score_growth > 70:
            matched_themes.add("High Growth")
        score_value = _safe_float(p.get("score_value"))
        if score_value > 70:
            matched_themes.add("Deep Value")

        for t in matched_themes:
            theme_map[t] = theme_map.get(t, 0.0) + w
            theme_holdings.setdefault(t, []).append(sym)

    result = []
    for t, w in sorted(theme_map.items(), key=lambda x: -x[1]):
        result.append({
            "theme": t,
            "weight_pct": round(w * 100, 1),
            "top_holdings": theme_holdings[t][:5],
        })
    return result


def _compute_risk_flags(
    positions: list[dict],
    concentration: dict,
    sector_weights: list[dict],
    missing_sectors: list[str],
    valuation: dict,
    quality: dict,
    income: dict,
    geography_weights: list[dict] | None = None,
) -> list[dict]:
    """Generate prioritized risk/opportunity flags."""
    flags: list[dict] = []

    # --- Concentration flags ---
    # Build ETF set from positions for skipping single-stock warnings on funds
    _etf_syms = {
        str(p.get("symbol") or "").upper().strip()
        for p in positions
        if p.get("etf_asset_class")
    }

    max_sym = concentration["max_single"]["symbol"]
    max_w = concentration["max_single"]["weight"]
    max_is_etf = max_sym.upper() in _etf_syms
    if max_w > 20 and not max_is_etf:
        flags.append({
            "level": "red",
            "category": "concentration",
            "message": f"{max_sym} is {max_w}% of portfolio — extreme single-stock risk",
        })
    elif max_w > 10 and not max_is_etf:
        flags.append({
            "level": "yellow",
            "category": "concentration",
            "message": f"{max_sym} is {max_w}% — consider trimming for diversification",
        })

    # Additional large positions (>15%) — skip the max and ETFs
    for p in positions:
        sym = str(p.get("symbol") or "").upper().strip()
        if sym == max_sym:
            continue
        if p.get("etf_asset_class"):
            continue  # ETFs are inherently diversified
        w = round(p["weight"] * 100, 1)
        if w > 15:
            flags.append({
                "level": "yellow",
                "category": "concentration",
                "message": f"{sym} is {w}% — large single position",
            })

    # --- Look-through aware concentration flags (industry standard) ---
    # Institutional risk systems (Bloomberg PORT, MSCI Barra, FactSet) use
    # look-through decomposition as the primary concentration metric for
    # ETF-containing portfolios. Raw position-level HHI is kept for
    # transparency but risk flags are based on underlying exposure.
    lt = concentration.get("look_through") or {}
    has_lt = bool(lt.get("effective_hhi"))
    eff_hhi = lt.get("effective_hhi", 0) if has_lt else 0
    eff_pos_count = lt.get("effective_position_count", 0) if has_lt else 0

    # Top-5 weight: use effective top holdings when look-through is available
    raw_top5 = concentration["top_5_weight"]
    if has_lt and lt.get("effective_top_holdings"):
        eff_top5 = round(sum(h.get("weight_pct", 0) for h in lt["effective_top_holdings"][:5]), 1)
    else:
        eff_top5 = raw_top5

    if has_lt and raw_top5 > 70 and eff_top5 < 40:
        # Raw looks concentrated but underlying is well spread — informational
        flags.append({
            "level": "green",
            "category": "concentration",
            "message": f"Top 5 positions are {raw_top5}% but diversified through ETFs — effective top-5 is {eff_top5}%",
        })
    elif eff_top5 > 70:
        flags.append({
            "level": "red",
            "category": "concentration",
            "message": f"Top 5 holdings are {eff_top5}% — highly concentrated"
                + (" (even after ETF decomposition)" if has_lt else ""),
        })
    elif eff_top5 > 55:
        flags.append({
            "level": "yellow",
            "category": "concentration",
            "message": f"Top 5 holdings are {eff_top5}% — moderately concentrated"
                + (" (after ETF decomposition)" if has_lt else ""),
        })

    # HHI flag: use look-through HHI when available
    raw_hhi = concentration["hhi"]
    primary_hhi = eff_hhi if has_lt else raw_hhi

    if has_lt and raw_hhi > 2500 and eff_hhi < 1000:
        # Wrapper-concentrated but underlying is well diversified
        flags.append({
            "level": "green",
            "category": "concentration",
            "message": f"{concentration['position_count']} positions diversified through ETFs into ~{eff_pos_count} underlying holdings (effective HHI: {eff_hhi})",
        })
    elif primary_hhi > 2500:
        flags.append({
            "level": "red",
            "category": "concentration",
            "message": f"HHI of {primary_hhi:,} — portfolio needs more diversification"
                + (" (even after ETF look-through)" if has_lt else ""),
        })
    elif primary_hhi > 1500:
        flags.append({
            "level": "yellow",
            "category": "concentration",
            "message": f"HHI of {primary_hhi:,} — moderate concentration",
        })

    # --- Sector flags ---
    for sw in sector_weights:
        if sw["sector"] == "Unknown":
            continue
        if sw["weight"] > 40:
            flags.append({
                "level": "red",
                "category": "sector",
                "message": f"{sw['sector']} is {sw['weight']}% — severe sector concentration",
            })
        elif sw["weight"] > 25:
            flags.append({
                "level": "yellow",
                "category": "sector",
                "message": f"{sw['sector']} is {sw['weight']}% — notable sector tilt",
            })

    # "Missing" sectors are flagged at INFO level (not yellow). Absence
    # of an S&P 500 sector is not by itself a risk — many deliberate
    # portfolios (growth-focused, value-focused, dividend-focused,
    # sector-bet) intentionally exclude entire S&P sectors. The LLM
    # gets to see the gap and decide whether it matters; we don't
    # pre-judge it as a yellow-level concern. Single-stock and
    # single-sector CONCENTRATION (>40% sector, >20% single position)
    # remain yellow/red because those are real risks regardless of
    # the user's stance.
    if len(missing_sectors) >= 5:
        sectors_str = ", ".join(missing_sectors[:4])
        if len(missing_sectors) > 4:
            sectors_str += f" +{len(missing_sectors) - 4} more"
        flags.append({
            "level": "info",
            "category": "diversification",
            "message": f"No exposure to {sectors_str} (may be intentional)",
        })

    # --- Valuation flags ---
    pe = valuation.get("pe")
    bench_pe = SP500_BENCHMARKS["pe_fwd"]
    if pe is not None and pe > 0:
        ratio = pe / bench_pe
        if ratio > 2.0:
            flags.append({
                "level": "yellow",
                "category": "valuation",
                "message": f"Portfolio P/E of {pe:.0f}× is {ratio:.1f}× the market — priced for perfection",
            })
        elif ratio > 1.5:
            flags.append({
                "level": "yellow",
                "category": "valuation",
                "message": f"Portfolio P/E of {pe:.0f}× vs {bench_pe:.0f}× market — growth premium",
            })
        elif ratio < 0.7:
            flags.append({
                "level": "green",
                "category": "valuation",
                "message": f"Portfolio P/E of {pe:.0f}× — trading at a discount to market",
            })

    # --- Income flags ---
    dy = income.get("div_yield")
    bench_dy = SP500_BENCHMARKS["div_yield"]
    if dy is not None:
        if dy < 0.5:
            flags.append({
                "level": "yellow",
                "category": "income",
                "message": f"Dividend yield {dy:.1f}% vs {bench_dy:.1f}% market — minimal income",
            })
        elif dy > bench_dy * 1.5:
            flags.append({
                "level": "green",
                "category": "income",
                "message": f"Strong yield of {dy:.1f}% — {dy / bench_dy:.1f}× the market average",
            })

    # --- Quality flags ---
    roe = quality.get("roe")
    bench_roe = SP500_BENCHMARKS["roe"]
    if roe is not None and roe > bench_roe:
        flags.append({
            "level": "green",
            "category": "quality",
            "message": f"Strong quality tilt — weighted ROE of {roe:.0f}% vs {bench_roe:.0f}% market",
        })

    margin = quality.get("ebitda_margin")
    bench_margin = SP500_BENCHMARKS["ebitda_margin"]
    if margin is not None and margin > bench_margin * 1.3:
        flags.append({
            "level": "green",
            "category": "quality",
            "message": f"High-margin portfolio — {margin:.0f}% EBITDA margin vs {bench_margin:.0f}% market",
        })

    # --- ETF expense drag ---
    # expense_ratio from etf_reference is stored as percentage (0.03 = 0.03%)
    # Convert to basis points: 0.03% = 3 bps
    etf_expense_bps = 0.0
    for p in positions:
        if p.get("etf_asset_class"):
            er = p.get("expense_ratio")
            if er is not None and er > 0:
                # etf_reference stores as percentage (0.03 = 0.03%)
                # Convert to bps: 0.03% * 100 = 3 bps, weight-adjusted
                er_bps = er * 100 if er < 1 else er  # Handle both formats
                etf_expense_bps += er_bps * p.get("weight", 0)
    etf_expense_bps = round(etf_expense_bps, 1)
    if etf_expense_bps > 50:
        flags.append({
            "level": "yellow",
            "category": "cost",
            "message": f"ETF expense drag: {etf_expense_bps:.0f} bps/year ({etf_expense_bps / 100:.2f}%) — consider lower-cost alternatives",
        })
    elif etf_expense_bps > 0 and etf_expense_bps <= 10:
        flags.append({
            "level": "green",
            "category": "cost",
            "message": f"Low ETF expense drag: {etf_expense_bps:.0f} bps/year — cost efficient",
        })

    # --- Geography concentration flags ---
    if geography_weights:
        us_weight = 0.0
        for gw in geography_weights:
            country = str(gw.get("country") or "").strip()
            if country in ("United States", "US", "USA"):
                us_weight = _safe_float(gw.get("weight_pct"))
                break
        if us_weight > 95:
            flags.append({
                "level": "yellow",
                "category": "geography",
                "message": f"{us_weight:.0f}% US exposure — consider international diversification",
            })
        elif us_weight > 85:
            flags.append({
                "level": "yellow",
                "category": "geography",
                "message": f"{us_weight:.0f}% US exposure — limited international diversification",
            })

    return flags
