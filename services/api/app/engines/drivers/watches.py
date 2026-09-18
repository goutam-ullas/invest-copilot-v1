"""Watch series and driver watches (non-filing inputs, tiers 2 and 3, 2026-09-08).

A watch series is a named series with a source, a cadence and dated prints:
an official series pulled from FRED, or a market price or a Census line a
person records with its source until a feed exists. A driver watch is a
named question on one driver ("is data-center overcapacity a risk?") made of
conditions, each a rule over a series or over the cross-entity claims, each
answered with the last print and whether it fired. A series never becomes a
driver and never reaches the arithmetic; it is the condition under which a
trend would break, shown beside the driver in "What will tell us".
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

# The registry. `fetch` is how prints arrive: "fred" pulls the series by id;
# "manual" means a person records a dated print with a source reference.
SERIES: list[dict] = [
    {"series_id": "us_computer_electronics_new_orders", "label": "Manufacturers' new orders: computers and electronic products", "tier": 2,
     "source_name": "US Census Bureau via FRED", "source_url": "https://fred.stlouisfed.org/series/A34SNO", "unit": "USD millions", "cadence": "monthly",
     "fetch": "fred", "fetch_ref": "A34SNO"},
    {"series_id": "us_electric_power_output", "label": "Industrial production: electric power generation, transmission and distribution", "tier": 2,
     "source_name": "Federal Reserve via FRED", "source_url": "https://fred.stlouisfed.org/series/IPG2211S", "unit": "index 2017=100", "cadence": "monthly",
     "fetch": "fred", "fetch_ref": "IPG2211S"},
    {"series_id": "us_electric_power_capacity_utilisation", "label": "Capacity utilisation: electric power generation", "tier": 2,
     "source_name": "Federal Reserve via FRED", "source_url": "https://fred.stlouisfed.org/series/CAPUTLG2211S", "unit": "percent", "cadence": "monthly",
     "fetch": "fred", "fetch_ref": "CAPUTLG2211S"},
    {"series_id": "us_data_center_construction_spending", "label": "Construction spending: data centers (Census VIP)", "tier": 2,
     "source_name": "US Census Bureau, Value of Construction Put in Place", "source_url": "https://www.census.gov/construction/c30/c30index.html", "unit": "USD millions, SAAR", "cadence": "monthly",
     "fetch": "manual", "fetch_ref": None},
    {"series_id": "gpu_rental_h100_hourly", "label": "GPU rental rate, H100 SXM, per hour", "tier": 3,
     "source_name": "Ornn Compute Price Index (H100 SXM daily settle, executed compute trades)", "source_url": "https://data.ornn.com/preview",
     "unit": "USD per GPU-hour", "cadence": "daily settle, stored as the month's mean",
     "fetch": "ornn", "fetch_ref": "H100 SXM"},
    {"series_id": "dram_contract_price", "label": "DRAM contract price (DDR5 8Gb)", "tier": 3,
     "source_name": "memory price index (source to be chosen)", "source_url": None, "unit": "USD", "cadence": "monthly",
     "fetch": "manual", "fetch_ref": None},
]

# The first named watch: the question that prompted the tier plan.
DEFAULT_WATCHES: list[dict] = [
    {"symbol": "NVDA", "driver_id": "data_center_revenue_growth", "label": "Data-center overcapacity",
     "conditions": [
         {"id": "capex_guidance_down", "kind": "claims", "note": "Capex guidance turns down at two or more customers (tier 1)",
          "rule": {"claim_kind": "capex", "direction": "down", "guidance": True, "min_counterparties": 2, "days": 120}},
         {"id": "backlog_stalls", "kind": "claims", "note": "Customers' backlog or RPO stops growing (tier 1)",
          "rule": {"claim_kind": "backlog", "direction": "down_or_flat", "min_counterparties": 2, "days": 120}},
         {"id": "rental_rates_fall", "kind": "series", "series_id": "gpu_rental_h100_hourly", "note": "GPU rental rates down more than 30% year on year (tier 3)",
          "rule": {"metric": "yoy", "op": "<", "threshold": -0.30}},
         {"id": "dc_construction_falls", "kind": "series", "series_id": "us_data_center_construction_spending", "note": "Data-center construction spending down year on year (tier 2)",
          "rule": {"metric": "yoy", "op": "<", "threshold": 0.0}},
         {"id": "compute_orders_fall", "kind": "series", "series_id": "us_computer_electronics_new_orders", "note": "Computer and electronics new orders down year on year (tier 2)",
          "rule": {"metric": "yoy", "op": "<", "threshold": 0.0}},
     ]},
]


def seed(conn) -> dict[str, int]:
    """Idempotent: the registry rows and the default watches."""
    n_s = n_w = 0
    for s in SERIES:
        try:
            with conn.begin_nested():
                if conn.engine.dialect.name == "sqlite":
                    conn.execute(text("""INSERT OR IGNORE INTO watch_series (series_id, label, tier, source_name, source_url, unit, cadence, fetch_kind, fetch_ref)
                                         VALUES (:series_id, :label, :tier, :source_name, :source_url, :unit, :cadence, :fetch, :fetch_ref)"""), s)
                else:
                    conn.execute(text("""INSERT INTO watch_series (series_id, label, tier, source_name, source_url, unit, cadence, fetch_kind, fetch_ref)
                                         VALUES (:series_id, :label, :tier, :source_name, :source_url, :unit, :cadence, :fetch, :fetch_ref)
                                         ON CONFLICT (series_id) DO UPDATE SET label = EXCLUDED.label, source_name = EXCLUDED.source_name,
                                           source_url = EXCLUDED.source_url, unit = EXCLUDED.unit, cadence = EXCLUDED.cadence, fetch_kind = EXCLUDED.fetch_kind, fetch_ref = EXCLUDED.fetch_ref"""), s)
            n_s += 1
        except Exception as e:
            conn.rollback(); log.warning("seed series %s: %s", s["series_id"], e)
    for w in DEFAULT_WATCHES:
        try:
            with conn.begin_nested():
                p = {"s": w["symbol"], "r": "us", "d": w["driver_id"], "l": w["label"], "c": json.dumps(w["conditions"]), "by": "seed"}
                if conn.engine.dialect.name == "sqlite":
                    conn.execute(text("INSERT OR IGNORE INTO driver_watches (symbol, region, driver_id, label, conditions_json, created_by) VALUES (:s, :r, :d, :l, :c, :by)"), p)
                else:
                    conn.execute(text("""INSERT INTO driver_watches (symbol, region, driver_id, label, conditions_json, created_by) VALUES (:s, :r, :d, :l, :c, :by)
                                         ON CONFLICT (symbol, region, driver_id, label) DO UPDATE SET conditions_json = EXCLUDED.conditions_json"""), p)
            n_w += 1
        except Exception as e:
            conn.rollback(); log.warning("seed watch %s: %s", w["label"], e)
    conn.commit()
    return {"series": n_s, "watches": n_w}


def record_print(conn, series_id: str, period: str, value: float, *, source_ref: str | None, recorded_by: str | None) -> bool:
    """A dated print with its source. A print without a source is refused."""
    if not source_ref:
        return False
    try:
        with conn.begin_nested():
            if conn.engine.dialect.name == "sqlite":
                conn.execute(text("INSERT OR REPLACE INTO watch_series_prints (series_id, period, value, source_ref, recorded_by) VALUES (:s, :p, :v, :ref, :by)"),
                             {"s": series_id, "p": period, "v": float(value), "ref": source_ref, "by": recorded_by})
            else:
                conn.execute(text("""INSERT INTO watch_series_prints (series_id, period, value, source_ref, recorded_by) VALUES (:s, :p, :v, :ref, :by)
                                     ON CONFLICT (series_id, period) DO UPDATE SET value = EXCLUDED.value, source_ref = EXCLUDED.source_ref, recorded_by = EXCLUDED.recorded_by"""),
                             {"s": series_id, "p": period, "v": float(value), "ref": source_ref, "by": recorded_by})
        conn.commit()
        return True
    except Exception as e:
        conn.rollback(); log.warning("record_print %s %s: %s", series_id, period, e)
        return False


def refresh_fred(conn, series_id: str, *, months: int = 36, get=None) -> dict[str, Any]:
    """Pull a FRED-backed series' recent observations. `get(url, params)` is injectable."""
    s = next((x for x in SERIES if x["series_id"] == series_id), None)
    if not s or s.get("fetch") != "fred":
        return {"ok": False, "reason": "not a FRED series"}
    try:
        from ...core.config import settings
        key = (settings.FRED_API_KEY or "").strip()
        if not key:
            return {"ok": False, "reason": "no FRED key"}
        import requests
        start = (date.today() - timedelta(days=31 * months)).isoformat()
        params = {"series_id": s["fetch_ref"], "api_key": key, "file_type": "json", "observation_start": start}
        data = get(params) if get else requests.get("https://api.stlouisfed.org/fred/series/observations", params=params, timeout=30).json()
        n = 0
        for o in data.get("observations") or []:
            try:
                v = float(o["value"])
            except (TypeError, ValueError):
                continue
            if record_print(conn, series_id, str(o["date"])[:7], v, source_ref=f"FRED:{s['fetch_ref']}", recorded_by="fred"):
                n += 1
        return {"ok": True, "series_id": series_id, "prints": n}
    except Exception as e:
        return {"ok": False, "series_id": series_id, "error": str(e)[:120]}


ORNN_BASE = "https://api.ornnai.com"


def refresh_ornn(conn, series_id: str, *, months: int = 3, get=None) -> dict[str, Any]:
    """Pull an Ornn-backed series: the daily settles for the trailing window,
    stored as one print per month (the mean of that month's settles, so the
    current month moves until it closes). The public tier serves H100 SXM
    for three months without a key; ORNN_API_KEY, when set, extends the
    window. `get(url, params, headers)` is injectable. Register item 46."""
    s = next((x for x in SERIES if x["series_id"] == series_id), None)
    if not s or s.get("fetch") != "ornn":
        return {"ok": False, "reason": "not an Ornn series"}
    try:
        from ...core.config import settings
        key = (getattr(settings, "ORNN_API_KEY", "") or "").strip()
        headers = {"Accept": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        start = (date.today() - timedelta(days=31 * months)).isoformat()
        url = f"{ORNN_BASE}/api/gpu/{s['fetch_ref']}/index-history"
        params = {"startDate": start}
        if get:
            data = get(url, params, headers)
        else:
            import requests
            r = requests.get(url, params=params, headers=headers, timeout=30)
            if r.status_code != 200:
                return {"ok": False, "series_id": series_id, "error": f"HTTP {r.status_code}"}
            data = r.json()
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return {"ok": False, "series_id": series_id, "error": "no data rows"}
        by_month: dict[str, list[float]] = {}
        for o in rows:
            ts = str(o.get("timestamp") or o.get("date") or "")[:7]
            try:
                v = float(o.get("index_value") if o.get("index_value") is not None else o.get("value"))
            except (TypeError, ValueError):
                continue
            if len(ts) == 7 and v > 0:
                by_month.setdefault(ts, []).append(v)
        n = 0
        for period, vals in sorted(by_month.items()):
            mean = sum(vals) / len(vals)
            if record_print(conn, series_id, period, round(mean, 4), source_ref=f"ornn:{s['fetch_ref']}:{len(vals)} settles", recorded_by="ornn"):
                n += 1
        return {"ok": True, "series_id": series_id, "prints": n, "months": sorted(by_month), "access": data.get("access") if isinstance(data, dict) else None}
    except Exception as e:
        return {"ok": False, "series_id": series_id, "error": str(e)[:120]}


def refresh_all(conn, *, get=None, get_ornn=None) -> dict[str, Any]:
    seed(conn)
    out = {s["series_id"]: refresh_fred(conn, s["series_id"], get=get) for s in SERIES if s.get("fetch") == "fred"}
    out.update({s["series_id"]: refresh_ornn(conn, s["series_id"], get=get_ornn) for s in SERIES if s.get("fetch") == "ornn"})
    return out


def prints(conn, series_id: str, *, limit: int = 40) -> list[dict]:
    try:
        rows = conn.execute(text("SELECT period, value, source_ref FROM watch_series_prints WHERE series_id = :s ORDER BY period DESC LIMIT :n"),
                            {"s": series_id, "n": limit}).fetchall()
    except Exception:
        conn.rollback()
        return []
    return [{"period": r[0], "value": float(r[1]), "source_ref": r[2]} for r in rows]


def _yoy(ps: list[dict]) -> tuple[float | None, dict | None, dict | None]:
    """Year-on-year change of the newest print against the print twelve
    periods earlier (monthly) or the nearest period a year back."""
    if not ps:
        return None, None, None
    latest = ps[0]
    year_ago_period = _shift_period(latest["period"], -12)
    prior = next((p for p in ps if p["period"] == year_ago_period), None)
    if prior is None:
        # nearest period at least ~11 months back
        prior = next((p for p in ps if p["period"] <= _shift_period(latest["period"], -11)), None)
    if prior is None or prior["value"] == 0:
        return None, latest, prior
    return latest["value"] / prior["value"] - 1.0, latest, prior


def _shift_period(period: str, months: int) -> str:
    y, m = int(period[:4]), int(period[5:7]) if len(period) >= 7 else 1
    t = y * 12 + (m - 1) + months
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def _series_condition(conn, cond: dict) -> dict:
    sid = cond.get("series_id")
    meta = next((x for x in SERIES if x["series_id"] == sid), {})
    ps = prints(conn, sid)
    out = {"id": cond.get("id"), "kind": "series", "note": cond.get("note"), "series_id": sid, "label": meta.get("label"),
           "source_name": meta.get("source_name"), "source_url": meta.get("source_url"), "tier": meta.get("tier"), "rule": cond.get("rule")}
    if not ps:
        out.update({"status": "unsourced" if meta.get("fetch") == "manual" else "no prints", "fired": None, "last_print": None})
        return out
    rule = cond.get("rule") or {}
    if rule.get("metric") == "yoy":
        v, latest, prior = _yoy(ps)
        out["last_print"] = {"period": latest["period"], "value": latest["value"], "source_ref": latest.get("source_ref")}
        if v is None:
            out.update({"status": "too short", "fired": None, "value": None})
            return out
        thr = float(rule.get("threshold", 0.0)); op = rule.get("op", "<")
        fired = (v < thr) if op == "<" else (v > thr) if op == ">" else (v <= thr) if op == "<=" else (v >= thr)
        out.update({"status": "fired" if fired else "holding", "fired": fired, "value": v, "metric": "year on year",
                    "detail": f"{v:+.1%} year on year ({latest['period']} vs {prior['period']}); fires {op} {thr:+.0%}"})
        return out
    out.update({"status": "unknown rule", "fired": None})
    return out


def _claims_condition(conn, symbol: str, cond: dict, region: str = "us") -> dict:
    """Over the cross-entity claims of the symbol's counterparties."""
    from .cross_entity import claims_of, counterparties_of
    rule = cond.get("rule") or {}
    kind = rule.get("claim_kind"); want = rule.get("direction"); need = int(rule.get("min_counterparties", 1)); days = int(rule.get("days", 120))
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    hits, seen = [], {}
    for cp in counterparties_of(symbol, conn):
        for c in claims_of(conn, cp, region):
            if c.get("kind") != kind or not c.get("filed") or c["filed"] < cutoff:
                continue
            if rule.get("guidance") and not c.get("is_guidance"):
                continue
            seen.setdefault(cp, []).append(c)
            d = c.get("direction")
            ok = (d == "down") if want == "down" else (d in ("down", "flat")) if want == "down_or_flat" else (d == "up") if want == "up" else True
            if ok:
                hits.append({"counterparty": cp, "filed": c.get("filed"), "title": c.get("title"), "direction": d, "url": c.get("url")})
    cps = sorted({h["counterparty"] for h in hits})
    fired = len(cps) >= need
    latest = max((h["filed"] for h in hits), default=None)
    return {"id": cond.get("id"), "kind": "claims", "note": cond.get("note"), "tier": 1, "rule": rule,
            "status": "fired" if fired else ("holding" if seen else "no claims yet"), "fired": fired if seen else None,
            "detail": ((f"{len(cps)} of {len(seen)} counterparties with a {kind} statement in the last {days} days read '{want.replace('_', ' ')}'"
                        + (f": {', '.join(cps)}" if cps else ""))
                       if seen else f"no {kind} statements from the counterparties in the last {days} days"),
            "hits": hits[:6], "last_print": {"period": latest} if latest else None}


def _table_columns(conn, table: str) -> set[str]:
    try:
        if conn.engine.dialect.name == "sqlite":
            rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            return {str(r[1]) for r in rows}
        rows = conn.execute(text("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = :table
        """), {"table": table}).fetchall()
        return {str(r[0]) for r in rows}
    except Exception:
        conn.rollback()
        return set()


def _driver_print_condition(conn, watch: dict, cond: dict, region: str = "us") -> dict:
    """A generic next-print watch for any material driver.

    It is intentionally source-light: the condition is answered by the newest
    admitted driver KPI observation. That gives every top driver an observable
    "what would change the read" hook even when no sector-specific series or
    counterparty claim template exists yet.
    """
    did = str(watch.get("driver_id") or cond.get("driver_id") or "")
    out = {"id": cond.get("id"), "kind": "driver_print", "note": cond.get("note"),
           "driver_id": did, "rule": cond.get("rule")}
    if not did:
        out.update({"status": "missing driver", "fired": None, "last_print": None})
        return out
    cols = _table_columns(conn, "driver_kpi_observations")
    tie_breaker = "fetched_at" if "fetched_at" in cols else ("created_at" if "created_at" in cols else None)
    order = f"period_end DESC, {tie_breaker} DESC" if tie_breaker else "period_end DESC"
    try:
        row = conn.execute(text(f"""
            SELECT period_end, value, unit, source, source_ref
            FROM driver_kpi_observations
            WHERE symbol = :s AND region = :r AND driver_id = :d
            ORDER BY {order}
            LIMIT 1
        """), {"s": str(watch.get("symbol") or "").upper(), "r": region, "d": did}).fetchone()
    except Exception:
        conn.rollback()
        row = None
    if not row:
        out.update({"status": "no prints", "fired": None, "last_print": None})
        return out
    pe, value, unit, source, source_ref = row
    if value is None:
        out.update({"status": "no value", "fired": None, "last_print": None})
        return out
    last = {"period": str(pe)[:10] if pe else None, "value": float(value), "unit": unit,
            "source": source, "source_ref": source_ref}
    rule = cond.get("rule") or {}
    threshold = rule.get("threshold")
    op = str(rule.get("op") or "")
    if threshold is None or op not in {"<", "<=", ">", ">="}:
        out.update({"status": "observed", "fired": None, "last_print": last,
                    "detail": f"last print {last['value']:.1%} at {last['period']}"})
        return out
    thr = float(threshold)
    v = float(value)
    fired = (v < thr) if op == "<" else (v <= thr) if op == "<=" else (v > thr) if op == ">" else (v >= thr)
    out.update({"status": "fired" if fired else "holding", "fired": fired, "last_print": last,
                "value": v, "detail": f"{v:.1%} at {last['period']}; fires {op} {thr:.1%}"})
    return out


def evaluate(conn, watch: dict, region: str = "us") -> dict:
    conds = watch.get("conditions") or []
    out = []
    for c in conds:
        try:
            if c.get("kind") == "series":
                out.append(_series_condition(conn, c))
            elif c.get("kind") == "driver_print":
                out.append(_driver_print_condition(conn, watch, c, region))
            else:
                out.append(_claims_condition(conn, watch["symbol"], c, region))
        except Exception as e:
            log.debug("watch condition %s: %s", c.get("id"), e)
            out.append({"id": c.get("id"), "kind": c.get("kind"), "note": c.get("note"), "status": "error", "fired": None})
    fired = sum(1 for c in out if c.get("fired"))
    answered = sum(1 for c in out if c.get("fired") is not None)
    return {"id": watch.get("id"), "symbol": watch["symbol"], "driver_id": watch["driver_id"], "label": watch["label"],
            "conditions": out, "fired": fired, "answered": answered, "total": len(out),
            "summary": (f"{fired} of {answered} answerable conditions have fired; {len(out) - answered} have no print yet." if out else "no conditions")}


# A watch any supplier gets on first read, from its own pairs and sector: no
# name typed by hand. The claims conditions need two or more customers; the
# series condition follows the sector.
_SECTOR_SERIES = {
    "semiconductor": ("us_computer_electronics_new_orders", "Computer and electronics new orders down year on year (tier 2)"),
    "technology": ("us_computer_electronics_new_orders", "Computer and electronics new orders down year on year (tier 2)"),
}


def template_watch(conn, symbol: str, structure: dict | None, sector: str | None, industry: str | None) -> dict | None:
    from .cross_entity import counterparties_of
    from . import model as M
    pairs = counterparties_of(symbol, conn)
    customers = [cp for cp, m in pairs.items() if (m.get("role") or "customer") == "customer"]
    if len(customers) < 2 or not structure:
        return None
    growth = [d for d in M.all_drivers(structure) if (d.get("unit") or "pct") == "pct" and (d.get("kind") or "growth") != "rate"]
    if not growth:
        return None
    driver = growth[0]["id"]
    conds = [
        {"id": "capex_guidance_down", "kind": "claims", "note": "Capex guidance turns down at two or more customers (tier 1)",
         "rule": {"claim_kind": "capex", "direction": "down", "guidance": True, "min_counterparties": 2, "days": 120}},
        {"id": "backlog_stalls", "kind": "claims", "note": "Customers' backlog or RPO stops growing (tier 1)",
         "rule": {"claim_kind": "backlog", "direction": "down_or_flat", "min_counterparties": 2, "days": 120}},
    ]
    key = (industry or sector or "").lower()
    for k, (sid, note) in _SECTOR_SERIES.items():
        if k in key:
            conds.append({"id": "sector_series_falls", "kind": "series", "series_id": sid, "note": note, "rule": {"metric": "yoy", "op": "<", "threshold": 0.0}})
            break
    return {"symbol": symbol.upper(), "driver_id": driver, "label": "Customer spending turns", "conditions": conds}


def ensure_template(conn, symbol: str, region: str = "us", *, structure: dict | None = None, sector: str | None = None, industry: str | None = None) -> bool:
    """Create the template watch for a name that has none. Idempotent."""
    try:
        n = conn.execute(text("SELECT count(*) FROM driver_watches WHERE symbol = :s AND region = :r"), {"s": symbol.upper(), "r": region}).scalar()
    except Exception:
        conn.rollback()
        return False
    if n:
        return False
    w = template_watch(conn, symbol, structure, sector, industry)
    if not w:
        return False
    try:
        with conn.begin_nested():
            conn.execute(text("INSERT INTO driver_watches (symbol, region, driver_id, label, conditions_json, created_by) VALUES (:s, :r, :d, :l, :c, 'template')"),
                         {"s": w["symbol"], "r": region, "d": w["driver_id"], "l": w["label"], "c": json.dumps(w["conditions"])})
        conn.commit()
        return True
    except Exception as e:
        conn.rollback(); log.debug("ensure_template %s: %s", symbol, e)
        return False


def driver_watch_template(symbol: str, driver_id: str, row: dict | None = None) -> dict:
    row = row or {}
    label = row.get("label") or driver_id.replace("_", " ")
    unit = row.get("unit") or "pct"
    kind = str(row.get("kind") or "").lower()
    lower_is_better = kind == "cost" or any(w in str(label).lower() for w in ("expense", "cost", "tax rate", "dilution"))
    price_needs = (row.get("price_implied") or {}).get("value")
    trend = ((row.get("trend") or {}).get("path") or [None])[0]
    threshold = price_needs if price_needs is not None else trend
    op = "<=" if lower_is_better else ">="
    if threshold is None:
        note = f"Next reported {label} print"
        rule = {"metric": "latest_driver_print"}
    else:
        note = f"Next reported {label} print clears the read's bar"
        rule = {"metric": "latest_driver_print", "op": op, "threshold": threshold, "unit": unit}
    return {
        "symbol": symbol.upper(),
        "driver_id": driver_id,
        "label": f"Next {label} print",
        "conditions": [{
            "id": "latest_driver_print",
            "kind": "driver_print",
            "driver_id": driver_id,
            "note": note,
            "rule": rule,
        }],
    }


def ensure_driver_watch(conn, symbol: str, region: str, driver_id: str, row: dict | None = None,
                        *, created_by: str = "usefulness_repair") -> dict[str, Any]:
    """Create a deterministic watch for a specific driver if one is absent."""
    sym = symbol.upper()
    did = str(driver_id or "")
    if not did:
        return {"ok": False, "changed": False, "reason": "missing_driver_id"}
    try:
        n = conn.execute(text("""
            SELECT count(*) FROM driver_watches
            WHERE symbol = :s AND region = :r AND driver_id = :d
        """), {"s": sym, "r": region, "d": did}).scalar()
    except Exception as e:
        conn.rollback()
        return {"ok": False, "changed": False, "reason": "query_failed", "error": str(e)[:120]}
    if n:
        return {"ok": True, "changed": False, "reason": "already_exists", "driver_id": did}
    w = driver_watch_template(sym, did, row)
    try:
        with conn.begin_nested():
            conn.execute(text("""
                INSERT INTO driver_watches (symbol, region, driver_id, label, conditions_json, created_by)
                VALUES (:s, :r, :d, :l, :c, :by)
            """), {"s": sym, "r": region, "d": did, "l": w["label"],
                   "c": json.dumps(w["conditions"]), "by": created_by})
        conn.commit()
        return {"ok": True, "changed": True, "driver_id": did, "label": w["label"]}
    except Exception as e:
        conn.rollback()
        return {"ok": False, "changed": False, "reason": "insert_failed", "error": str(e)[:120]}


def watches_for(conn, symbol: str, region: str = "us") -> list[dict]:
    try:
        rows = conn.execute(text("SELECT id, symbol, region, driver_id, label, conditions_json FROM driver_watches WHERE symbol = :s AND region = :r ORDER BY id"),
                            {"s": symbol.upper(), "r": region}).fetchall()
    except Exception:
        conn.rollback()
        return []
    out = []
    for wid, sym, reg, did, label, cj in rows:
        conds = json.loads(cj) if isinstance(cj, str) else (cj or [])
        out.append(evaluate(conn, {"id": wid, "symbol": sym, "driver_id": did, "label": label, "conditions": conds}, reg))
    return out
