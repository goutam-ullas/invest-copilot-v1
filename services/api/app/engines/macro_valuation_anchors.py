"""Macro long-run valuation anchors — the mean-reversion layer (Macro Desk Phase 0b).

Phases 0a (`macro_history`) + 0c (`macro_regime_outcomes`) answer "where are we in
the cycle" and "what did buckets return conditioned on that regime". This engine
answers the other half of a credible macro read: **is the market cheap or expensive
relative to its own long-run history + the regime** — not just relative to today's
peers (which all reprice together and so can't tell you the whole tape is dear).

It builds four durable artifacts, all from REAL data:

  • CAPE (Shiller PE10) — the canonical mean-reversion anchor. Current value vs its
    ~150-year mean / median / p25 / p75, plus the current percentile. Sourced from
    Shiller's published monthly series (canonical `ie_data.xls` attempted first;
    machine-clean multpl.com Shiller-PE mirror as the robust fallback). If neither
    is reachable, CAPE is reported deferred — never stubbed.

  • EARNINGS YIELD — the cyclically-adjusted earnings yield (= 1 / CAPE, in %),
    current vs history / percentile. Internally consistent with CAPE and the ERP.

  • ERP by regime — a monthly proxy equity risk premium:
        ERP_t = earnings_yield_t (= 100 / CAPE_t)  −  real_10y_yield_t
    where the real 10y yield is FRED `DFII10` (10Y TIPS), falling back to
    `DGS10 − T10YIE` (nominal 10Y minus the 10Y breakeven). The monthly ERP series
    is then grouped by Phase-0a's historical regime labels → one `erp` row per
    regime (regime-conditional mean/median/percentile) PLUS an overall `erp` row
    (regime = NULL) with current vs full history. So the desk can say e.g.
    "current ERP sits below its late-cycle historical mean."

  • SECTOR P/E (best-effort) — sector multiple vs its own ~10-20y history,
    metric='sector_pe:<Sector>'. Only persisted when a clean source is reachable;
    otherwise reported in `deferred` (never stubbed).

`run_valuation_anchors(region)` is the batch entry; `get_valuation_anchor(metric,
regime, region)` is the per-read helper. Never raises; no-ops gracefully when the
flag is off or no source is reachable.
"""
from __future__ import annotations

import io
import logging
import os
import re
import statistics
from datetime import datetime
from typing import Any

from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)


# ── Feature flag (matches macro_history convention: default "1") ───────
MACRO_VALUATION_ANCHORS_ENABLED = os.getenv(
    "MACRO_VALUATION_ANCHORS_ENABLED", "1"
).lower() in ("1", "true", "yes")

# Canonical Shiller dataset (the monthly CAPE column lives here). Legacy BIFF8
# .xls — parsed only if xlrd is available; otherwise we fall through to the
# machine-clean multpl mirror below. Never stubbed.
_SHILLER_XLS_URL = os.getenv(
    "SHILLER_CAPE_XLS_URL", "http://www.econ.yale.edu/~shiller/data/ie_data.xls"
)
# Machine-readable Shiller-PE (CAPE) mirror — multpl publishes Shiller's exact
# monthly PE10 series as a clean HTML table back to 1871.
_MULTPL_CAPE_URL = os.getenv(
    "SHILLER_CAPE_MULTPL_URL", "https://www.multpl.com/shiller-pe/table/by-month"
)
_HTTP_TIMEOUT = float(os.getenv("VALUATION_ANCHORS_HTTP_TIMEOUT", "30.0"))
_HTTP_UA = os.getenv(
    "VALUATION_ANCHORS_HTTP_UA",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
)

# FRED real-yield series for the ERP proxy. DFII10 = 10Y TIPS (real) yield,
# directly the "risk-free real rate". Fallback = nominal DGS10 minus the 10Y
# breakeven T10YIE (Fisher decomposition of the real rate).
_FRED_REAL_10Y = "DFII10"
_FRED_NOMINAL_10Y = "DGS10"
_FRED_BREAKEVEN_10Y = "T10YIE"

# Best-effort sector P/E history depth (years). Kept conservative — only used
# when a clean sector-multiple source is actually reachable.
_SECTOR_PE_LOOKBACK_YEARS = float(os.getenv("VALUATION_ANCHORS_SECTOR_PE_YEARS", "15"))


# ── HTTP helper ────────────────────────────────────────────────────────


def _http_get(url: str) -> Any | None:
    """GET a URL with a browser UA. Returns the requests.Response or None on any
    failure (kept tiny so tests can monkeypatch a single seam)."""
    try:
        import requests  # local import keeps test boot light
        resp = requests.get(
            url, timeout=_HTTP_TIMEOUT, headers={"User-Agent": _HTTP_UA}
        )
        if resp.status_code != 200 or not resp.content:
            log.info("valuation_anchors: GET %s http %s", url, resp.status_code)
            return None
        return resp
    except Exception as e:
        log.info("valuation_anchors: GET %s failed: %s", url, e)
        return None


# ── CAPE source (Shiller xls → multpl mirror) ──────────────────────────


def _cape_from_shiller_xls() -> dict[str, float]:
    """Parse Shiller's canonical `ie_data.xls` 'Data' sheet → {`YYYY-MM`: CAPE}.

    The file is a legacy BIFF8 .xls (needs xlrd). If xlrd / the workbook is
    unavailable or unparseable we return {} and the caller falls back to the
    multpl mirror — we never synthesise CAPE. The 'Data' sheet's CAPE column is
    headed 'CAPE' (a.k.a. P/E10); the date column is a fractional year like
    1871.01 → Jan 1871, 2026.06 → Jun 2026.
    """
    resp = _http_get(_SHILLER_XLS_URL)
    if resp is None:
        return {}
    try:
        import pandas as pd  # available in prod; xls engine (xlrd) may not be
    except Exception as e:
        log.info("valuation_anchors: pandas unavailable for Shiller xls: %s", e)
        return {}
    try:
        # engine='xlrd' is required for legacy .xls; if it's missing this raises
        # and we fall back to the multpl mirror.
        xls = pd.ExcelFile(io.BytesIO(resp.content))
        sheet = next((s for s in xls.sheet_names if s.strip().lower() == "data"),
                     xls.sheet_names[0])
        df = xls.parse(sheet, header=None)
    except Exception as e:
        log.info("valuation_anchors: Shiller xls parse failed (xlrd missing?): %s", e)
        return {}

    try:
        # Locate the header row (the one containing a 'CAPE' cell) and its columns.
        date_col = cape_col = header_row = None
        for ridx in range(min(20, len(df))):
            cells = [str(c).strip() for c in df.iloc[ridx].tolist()]
            up = [c.upper() for c in cells]
            if "CAPE" in up or "P/E10" in up:
                header_row = ridx
                cape_col = up.index("CAPE") if "CAPE" in up else up.index("P/E10")
                # Shiller's date column is the first column ("Date").
                date_col = next(
                    (i for i, c in enumerate(up) if c == "DATE"), 0
                )
                break
        if header_row is None or cape_col is None:
            return {}

        out: dict[str, float] = {}
        for ridx in range(header_row + 1, len(df)):
            raw_date = df.iat[ridx, date_col]
            raw_cape = df.iat[ridx, cape_col]
            ym = _shiller_fracyear_to_ym(raw_date)
            if ym is None:
                continue
            try:
                v = float(raw_cape)
            except (TypeError, ValueError):
                continue
            if v <= 0 or v != v:  # skip non-positive / NaN
                continue
            out[ym] = v
        return out
    except Exception as e:
        log.info("valuation_anchors: Shiller xls extract failed: %s", e)
        return {}


def _shiller_fracyear_to_ym(raw: Any) -> str | None:
    """Shiller's fractional-year date (1871.01, 2026.1 == Oct, 2026.06 == Jun)
    → 'YYYY-MM'. The fractional part is .01..12 (zero-padded month). None on junk."""
    try:
        s = str(raw).strip()
        if not s or s.lower() in ("nan", "none"):
            return None
        # e.g. "1871.01" → year 1871, month 01; "2026.1" → month 10 (Shiller pads
        # to two decimals, so .1 means month 10, not month 1).
        if "." not in s:
            y = int(float(s))
            return f"{y}-01"
        ypart, mpart = s.split(".", 1)
        y = int(ypart)
        mpart = (mpart + "00")[:2]  # ".1" → "10", ".01" → "01"
        m = int(mpart)
        if m < 1 or m > 12:
            return None
        return f"{y}-{m:02d}"
    except Exception:
        return None


def _cape_from_multpl() -> dict[str, float]:
    """Parse multpl.com's Shiller-PE monthly table → {`YYYY-MM`: CAPE}.

    multpl republishes Shiller's exact monthly PE10 series as a clean HTML table
    (`<table id="datatable">`) with rows like ['Jun 1, 2026', '41.32'] back to
    1871. Robust to the leading partial current-day row (we prefer day==1).
    Returns {} on any failure — never synthesised.
    """
    resp = _http_get(_MULTPL_CAPE_URL)
    if resp is None:
        return {}
    try:
        html = resp.text
    except Exception:
        return {}
    return _parse_multpl_table(html)


def _parse_multpl_table(html: str) -> dict[str, float]:
    """Extract {`YYYY-MM`: value} from a multpl 'datatable' HTML table. Prefers
    the day==1 (month-start) row per month; ignores the partial current-day row."""
    try:
        m = re.search(
            r'<table[^>]*id="datatable"[^>]*>(.*?)</table>', html, re.S
        )
        body = m.group(1) if m else html
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S)
        by_month: dict[str, list[tuple[int, float]]] = {}
        for r in rows:
            cells = [
                re.sub(r"<[^>]+>", "", c).strip()
                for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)
            ]
            if len(cells) < 2:
                continue
            datestr, valstr = cells[0], cells[1]
            # Value cell carries entity/whitespace noise; keep the numeric token.
            valstr = valstr.replace("\xa0", " ").strip().split("\n")[-1]
            valstr = re.sub(r"[^0-9.\-]", "", valstr)
            try:
                v = float(valstr)
            except (TypeError, ValueError):
                continue
            if v <= 0:
                continue
            d = _parse_multpl_date(datestr)
            if d is None:
                continue
            day, ym = d
            by_month.setdefault(ym, []).append((day, v))
        out: dict[str, float] = {}
        for ym, lst in by_month.items():
            lst.sort()
            # Prefer the canonical month-start (day==1) row; else earliest day.
            chosen = next((v for day, v in lst if day == 1), lst[0][1])
            out[ym] = chosen
        return out
    except Exception as e:
        log.info("valuation_anchors: multpl table parse failed: %s", e)
        return {}


def _parse_multpl_date(datestr: str) -> tuple[int, str] | None:
    """'Jun 1, 2026' / 'June 1, 2026' → (day, 'YYYY-MM'). None on junk."""
    s = re.sub(r"<[^>]+>", "", datestr).strip()
    for fmt in ("%b %d, %Y", "%B %d, %Y"):
        try:
            d = datetime.strptime(s, fmt)
            return d.day, f"{d.year}-{d.month:02d}"
        except ValueError:
            continue
    return None


def _fetch_cape_series() -> tuple[dict[str, float], str]:
    """Best CAPE monthly series available, with its source tag.
    Returns ({`YYYY-MM`: CAPE}, source) where source ∈
    {'shiller_xls', 'multpl', 'none'}. ({}, 'none') when nothing is reachable."""
    series = _cape_from_shiller_xls()
    if series:
        return series, "shiller_xls"
    series = _cape_from_multpl()
    if series:
        return series, "multpl"
    return {}, "none"


# ── FRED real-yield series (for the ERP proxy) ─────────────────────────


def _fred_month_map(series_id: str, api_key: str | None) -> dict[str, float]:
    """Fetch a FRED series → {`YYYY-MM`: last value in month}. {} on failure."""
    try:
        from .macro_sources import fred_client
    except Exception as e:
        log.warning("valuation_anchors: fred_client unavailable: %s", e)
        return {}
    resp = fred_client.fetch_series(
        series_id, start_date="1990-01-01", api_key=api_key
    )
    if not resp.get("ok"):
        log.info(
            "valuation_anchors: FRED %s failed: %s", series_id, resp.get("reason")
        )
        return {}
    by_month: dict[str, tuple[str, float]] = {}
    for ob in resp.get("observations") or []:
        try:
            d = str(ob["date"])
            ym = d[:7]
            day = d[:10]
            prev = by_month.get(ym)
            if prev is None or day >= prev[0]:
                by_month[ym] = (day, float(ob["value"]))
        except Exception:
            continue
    return {ym: v for ym, (_d, v) in by_month.items()}


def _real_10y_month_map(api_key: str | None) -> dict[str, float]:
    """Monthly real 10Y yield (%). DFII10 (TIPS) primary; for months DFII10 lacks
    but both DGS10 and T10YIE exist, derive real = nominal − breakeven."""
    real = _fred_month_map(_FRED_REAL_10Y, api_key)
    nominal = _fred_month_map(_FRED_NOMINAL_10Y, api_key)
    breakeven = _fred_month_map(_FRED_BREAKEVEN_10Y, api_key)
    out: dict[str, float] = dict(real)
    for ym in set(nominal) & set(breakeven):
        if ym not in out:
            out[ym] = nominal[ym] - breakeven[ym]
    return out


# ── Distribution stats ─────────────────────────────────────────────────


def _percentile_of(values: list[float], x: float) -> float | None:
    """Percentile rank of x within values (fraction ≤ x), as a 0-100 number."""
    if not values:
        return None
    below = sum(1 for v in values if v <= x)
    return round(100.0 * below / len(values), 2)


def _pct(sorted_vals: list[float], p: float) -> float | None:
    """p-quantile (0..1) via nearest-rank on a pre-sorted list."""
    n = len(sorted_vals)
    if n == 0:
        return None
    if n == 1:
        return round(float(sorted_vals[0]), 6)
    idx = min(n - 1, max(0, int(round(p * (n - 1)))))
    return round(float(sorted_vals[idx]), 6)


def _anchor_row(
    metric: str,
    month_map: dict[str, float],
    *,
    regime: str | None = None,
    current_value: float | None = None,
) -> dict[str, Any] | None:
    """Build one anchor row (current vs history) from a {month: value} map.

    `current_value` defaults to the latest month's value; pass it explicitly for
    regime-conditional rows where "current" is the live reading, not the latest
    in-regime historical month. Returns None when there's no data.
    """
    if not month_map:
        return None
    months = sorted(month_map)
    vals = [month_map[m] for m in months]
    if not vals:
        return None
    cur = current_value if current_value is not None else month_map[months[-1]]
    svals = sorted(vals)
    try:
        first_y = int(months[0][:4])
        last_y = int(months[-1][:4])
        lookback_years = round(
            (datetime.strptime(months[-1], "%Y-%m")
             - datetime.strptime(months[0], "%Y-%m")).days / 365.25, 1
        )
    except Exception:
        first_y = last_y = None
        lookback_years = None
    return {
        "metric": metric,
        "regime": regime,
        "current_value": round(float(cur), 6) if cur is not None else None,
        "hist_mean": round(statistics.mean(vals), 6),
        "hist_median": round(statistics.median(vals), 6),
        "hist_p25": _pct(svals, 0.25),
        "hist_p75": _pct(svals, 0.75),
        "percentile_now": _percentile_of(vals, cur) if cur is not None else None,
        "lookback_years": lookback_years,
        "sample_n": len(vals),
    }


# ── Regime series (reuse Phase 0a) ─────────────────────────────────────


def _regime_month_map() -> dict[str, str]:
    """Reuse Phase 0a's regime series builder so labels match the macro_history /
    macro_regime_outcomes tables. Returns {`YYYY-MM`: regime}. {} on any failure."""
    try:
        from .macro_history import _build_regime_series
    except Exception as e:
        log.warning("valuation_anchors: macro_history unavailable: %s", e)
        return {}
    try:
        api_key = _fred_api_key()
        series, _usrec = _build_regime_series(api_key)
    except Exception as e:
        log.warning("valuation_anchors: regime series build failed: %s", e)
        return {}
    return {ym: regime for ym, regime in (series or [])}


def _fred_api_key() -> str | None:
    return (
        settings.FRED_API_KEY
        if hasattr(settings, "FRED_API_KEY")
        else os.getenv("FRED_API_KEY")
    )


# ── Best-effort sector P/E history ─────────────────────────────────────


def _build_sector_pe_anchors() -> tuple[list[dict[str, Any]], bool]:
    """Best-effort sector P/E vs own history.

    There is no cleanly-reachable free monthly sector-index P/E series, and
    reconstructing one from `company_facts` over 10-20y is neither clean nor
    reliable. Per the Phase-0b spec we therefore do the market-level anchors
    solidly and DEFER sector multiples (reported, not stubbed) until a clean
    source is wired. Returns ([], included=False).

    The seam stays here so a future clean source (sector-index P/E vendor, or a
    validated `company_facts` aggregation) drops in without touching the batch
    entry — it just returns rows + True.
    """
    return [], False


# ── Persistence (idempotent: delete + reinsert per region) ─────────────


def _persist(conn, region: str, rows: list[dict[str, Any]]) -> None:
    reg = region.lower()
    conn.execute(
        text("DELETE FROM macro_valuation_anchors WHERE region = :r"), {"r": reg}
    )
    for row in rows:
        conn.execute(text("""
            INSERT INTO macro_valuation_anchors
              (region, metric, regime, current_value, hist_mean, hist_median,
               hist_p25, hist_p75, percentile_now, lookback_years, sample_n)
            VALUES
              (:region, :metric, :regime, :cur, :mean, :median,
               :p25, :p75, :pct, :lb, :n)
        """), {
            "region": reg,
            "metric": row["metric"],
            "regime": row.get("regime"),
            "cur": row.get("current_value"),
            "mean": row.get("hist_mean"),
            "median": row.get("hist_median"),
            "p25": row.get("hist_p25"),
            "p75": row.get("hist_p75"),
            "pct": row.get("percentile_now"),
            "lb": row.get("lookback_years"),
            "n": int(row.get("sample_n") or 0),
        })


# ── Public batch entry ─────────────────────────────────────────────────


def run_valuation_anchors(region: str = "us") -> dict:
    """Batch entry. Builds the long-run valuation mean-reversion anchors:
    CAPE + earnings yield (market level), ERP overall + by regime, and (best
    effort) sector multiples. Persists idempotently for `region`.

    Returns {ok, anchors, deferred}. Never raises. No-ops gracefully
    ({ok: False, ...}) when the flag is off or no anchor source is reachable.
    """
    if not MACRO_VALUATION_ANCHORS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        rows: list[dict[str, Any]] = []
        deferred: list[str] = []

        # ── CAPE + earnings yield (market level) ──
        cape_map, cape_source = _fetch_cape_series()
        ey_map: dict[str, float] = {}
        if cape_map:
            cape_row = _anchor_row("cape", cape_map)
            if cape_row:
                rows.append(cape_row)
            # Cyclically-adjusted earnings yield = 100 / CAPE (percent).
            ey_map = {
                ym: (100.0 / v) for ym, v in cape_map.items() if v and v > 0
            }
            ey_row = _anchor_row("earnings_yield", ey_map)
            if ey_row:
                rows.append(ey_row)
        else:
            deferred.append("cape")
            deferred.append("earnings_yield")
            log.warning("valuation_anchors: CAPE source unreachable — deferred")

        # ── ERP overall + by regime ──
        if ey_map:
            api_key = _fred_api_key()
            real10 = _real_10y_month_map(api_key)
            if real10:
                # ERP_t = earnings_yield_t (%) − real_10y_t (%), where months exist
                # in both series.
                erp_map = {
                    ym: ey_map[ym] - real10[ym]
                    for ym in (set(ey_map) & set(real10))
                }
                if erp_map:
                    erp_overall = _anchor_row("erp", erp_map)  # regime NULL
                    if erp_overall:
                        rows.append(erp_overall)
                    # Regime-conditional ERP: group the monthly ERP by Phase-0a's
                    # regime labels; "current" for each regime row is the live
                    # overall reading so we can compare today vs that regime's mean.
                    regime_by_month = _regime_month_map()
                    if regime_by_month:
                        cur_erp = erp_map[max(erp_map)]
                        by_regime: dict[str, dict[str, float]] = {}
                        for ym, erp in erp_map.items():
                            reg_label = regime_by_month.get(ym)
                            if reg_label:
                                by_regime.setdefault(reg_label, {})[ym] = erp
                        for reg_label, m in by_regime.items():
                            r = _anchor_row(
                                "erp", m, regime=reg_label, current_value=cur_erp
                            )
                            if r:
                                rows.append(r)
                    else:
                        deferred.append("erp_by_regime")
                else:
                    deferred.append("erp")
            else:
                deferred.append("erp")
                log.info("valuation_anchors: real 10Y yield unreachable — ERP deferred")
        elif "earnings_yield" not in deferred:
            deferred.append("erp")

        # ── Sector multiples (best-effort) ──
        sector_rows, sector_included = _build_sector_pe_anchors()
        if sector_rows:
            rows.extend(sector_rows)
        else:
            deferred.append("sector_pe")

        if not rows:
            log.warning("valuation_anchors: no anchor source reachable, skipping")
            return {"ok": False, "reason": "no_anchor_source", "anchors": 0,
                    "deferred": deferred}

        from ..db import get_engine
        with get_engine().connect() as conn:
            _persist(conn, region, rows)
            try:
                conn.commit()
            except Exception:
                pass

        log.info(
            "valuation_anchors: %s — %d anchor rows (cape_source=%s) deferred=%s",
            region, len(rows), cape_source, deferred,
        )
        return {
            "ok": True,
            "anchors": len(rows),
            "deferred": deferred,
            "cape_source": cape_source,
            "sector_included": sector_included,
        }
    except Exception as e:
        log.exception("valuation_anchors: run failed: %s", e)
        return {"ok": False, "error": str(e)}


# ── Per-read helper (dict | None, never raise) ─────────────────────────


def get_valuation_anchor(
    metric: str,
    regime: str | None = None,
    region: str = "us",
) -> dict | None:
    """Look up a single valuation anchor by (metric, regime).

    `regime=None` returns the overall/market row (the one stored with a NULL
    regime); pass a regime label to get the regime-conditional row (e.g. ERP in
    'late_cycle'). Returns
      {metric, regime, region, current_value, hist_mean, hist_median, hist_p25,
       hist_p75, percentile_now, lookback_years, sample_n}
    or None on miss / error.
    """
    try:
        from ..db import get_engine
        params: dict[str, Any] = {"r": region.lower(), "m": metric}
        sql = """
            SELECT metric, regime, current_value, hist_mean, hist_median,
                   hist_p25, hist_p75, percentile_now, lookback_years, sample_n
            FROM macro_valuation_anchors
            WHERE region = :r AND metric = :m
        """
        if regime is None:
            sql += " AND regime IS NULL"
        else:
            sql += " AND regime = :reg"
            params["reg"] = regime
        sql += " ORDER BY id DESC LIMIT 1"
        with get_engine().connect() as conn:
            row = conn.execute(text(sql), params).fetchone()
        if not row:
            return None
        return {
            "metric": row[0],
            "regime": row[1],
            "region": region.lower(),
            "current_value": float(row[2]) if row[2] is not None else None,
            "hist_mean": float(row[3]) if row[3] is not None else None,
            "hist_median": float(row[4]) if row[4] is not None else None,
            "hist_p25": float(row[5]) if row[5] is not None else None,
            "hist_p75": float(row[6]) if row[6] is not None else None,
            "percentile_now": float(row[7]) if row[7] is not None else None,
            "lookback_years": float(row[8]) if row[8] is not None else None,
            "sample_n": int(row[9]) if row[9] is not None else None,
        }
    except Exception as e:
        log.debug("get_valuation_anchor(%s, %s) failed: %s", metric, regime, e)
        return None
