"""Cheap, scalable stock-idea discovery.

This engine is intentionally upstream of the full Lead Analyst pipeline. It
uses existing structured data, deterministic scoring, and explicit gates to
surface names worth investigating without spending LLM budget per symbol.
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import bindparam, text

from ..core.user_scope import normalize_user_id
from ..db import get_engine

log = logging.getLogger(__name__)

IDEAS_ENGINE_V2_ENABLED = os.getenv("IDEAS_ENGINE_V2_ENABLED", "1").lower() in ("1", "true", "yes", "on")
IDEAS_ENGINE_V2_MODEL_VERSION = "ideas_engine:v2.1"
IDEAS_ENGINE_CACHE_HOURS = float(os.getenv("IDEAS_ENGINE_CACHE_HOURS", "12"))
IDEAS_ENGINE_STALE_DAYS = float(os.getenv("IDEAS_ENGINE_STALE_DAYS", "10"))
IDEAS_ENGINE_MIN_MARKET_CAP = float(os.getenv("IDEAS_ENGINE_MIN_MARKET_CAP", "300000000"))

WEIGHTS = {
    "portfolio_fit": 0.25,
    "quality": 0.20,
    "valuation": 0.15,
    "growth": 0.15,
    "momentum": 0.10,
    "risk_control": 0.10,
    "freshness": 0.05,
}

SCREEN_COLUMNS = [
    "symbol", "region", "run_ts", "sector", "industry", "market_cap", "price",
    "pe_fwd", "ps_fwd", "ev_ebitda", "div_yield", "peg", "eps_growth", "roe",
    "vol_1y", "beta", "score_value", "score_quality", "score_growth",
    "score_momentum", "score_risk", "score_total", "mom_12m",
]

CHANNEL_LABELS = {
    "portfolio_fit": "Portfolio fit",
    "quality_pullback": "Quality pullback",
    "revision_inflection": "Revision inflection",
    "garp": "GARP",
    "peer_dislocation": "Peer dislocation",
    "income_quality": "Income quality",
    "owned_under_review": "Owned under review",
    "balanced": "Balanced candidate",
}


def _json_safe(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return obj


def _dumps(obj: Any) -> str:
    return json.dumps(_json_safe(obj), separators=(",", ":"), sort_keys=True)


def _loads(v: Any, default: Any = None) -> Any:
    if v is None:
        return default
    if isinstance(v, (dict, list)):
        return v
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return default
    return default


def _json_param(name: str) -> str:
    return f":{name}" if get_engine().dialect.name == "sqlite" else f"CAST(:{name} AS JSONB)"


def _safe_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def _parse_dt(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if not v:
        return None
    s = str(v).replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _age_days(v: Any) -> float | None:
    dt = _parse_dt(v)
    if not dt:
        return None
    return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0)


def _table_exists(table_name: str) -> bool:
    eng = get_engine()
    try:
        with eng.connect() as conn:
            if eng.dialect.name == "sqlite":
                row = conn.execute(
                    text("SELECT 1 FROM sqlite_master WHERE type='table' AND name=:t LIMIT 1"),
                    {"t": table_name},
                ).first()
                return bool(row)
            row = conn.execute(
                text("""
                    SELECT 1 FROM information_schema.tables
                    WHERE table_schema='public' AND table_name=:t
                    LIMIT 1
                """),
                {"t": table_name},
            ).first()
            return bool(row)
    except Exception:
        return False


def _table_has_column(table_name: str, column_name: str) -> bool:
    eng = get_engine()
    try:
        with eng.connect() as conn:
            if eng.dialect.name == "sqlite":
                rows = conn.execute(text(f"PRAGMA table_info({table_name})")).mappings().all()
                return any(str(r.get("name") or "").lower() == column_name.lower() for r in rows)
            row = conn.execute(
                text("""
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema='public' AND table_name=:t AND column_name=:c
                    LIMIT 1
                """),
                {"t": table_name, "c": column_name},
            ).first()
            return bool(row)
    except Exception:
        return False


def _latest_screener_run(region: str) -> Any | None:
    if not _table_exists("screen_results"):
        return None
    has_region = _table_has_column("screen_results", "region")
    where = "score_total IS NOT NULL"
    params: dict[str, Any] = {}
    if has_region:
        where += " AND region = :region"
        params["region"] = region
    try:
        with get_engine().connect() as conn:
            return conn.execute(text(f"SELECT MAX(run_ts) FROM screen_results WHERE {where}"), params).scalar()
    except Exception as exc:
        log.warning("ideas_v2 latest screener run failed: %s", exc)
        return None


def _load_screen_rows(region: str, max_rows: int = 2500) -> tuple[Any | None, list[dict[str, Any]]]:
    run_ts = _latest_screener_run(region)
    if not run_ts:
        return None, []
    cols = [c for c in SCREEN_COLUMNS if _table_has_column("screen_results", c)]
    if "symbol" not in cols:
        return run_ts, []
    select_cols = ", ".join(cols)
    has_region = "region" in cols
    has_mcap = "market_cap" in cols
    where = ["run_ts = :run_ts", "symbol IS NOT NULL", "score_total IS NOT NULL"]
    params: dict[str, Any] = {"run_ts": run_ts, "limit": max_rows}
    if has_region:
        where.append("region = :region")
        params["region"] = region
    if has_mcap:
        where.append("(market_cap IS NULL OR market_cap >= :min_market_cap)")
        params["min_market_cap"] = IDEAS_ENGINE_MIN_MARKET_CAP
    order = "score_total DESC NULLS LAST" if get_engine().dialect.name != "sqlite" else "score_total DESC"
    sql = f"""
        SELECT {select_cols}
        FROM screen_results
        WHERE {" AND ".join(where)}
        ORDER BY {order}
        LIMIT :limit
    """
    try:
        with get_engine().connect() as conn:
            rows = conn.execute(text(sql), params).mappings().all()
        return run_ts, [dict(r) for r in rows]
    except Exception as exc:
        log.warning("ideas_v2 screen rows failed: %s", exc)
        return run_ts, []


def _percentile_values(rows: list[dict[str, Any]], field: str, invert: bool = False) -> dict[str, float]:
    pairs: list[tuple[str, float]] = []
    for r in rows:
        sym = str(r.get("symbol") or "").upper()
        v = _safe_float(r.get(field))
        if sym and v is not None:
            pairs.append((sym, v))
    if len(pairs) < 2:
        return {str(r.get("symbol") or "").upper(): 0.5 for r in rows if r.get("symbol")}
    pairs.sort(key=lambda p: p[1])
    n = len(pairs) - 1
    out: dict[str, float] = {}
    for idx, (sym, _v) in enumerate(pairs):
        pct = idx / n
        out[sym] = 1.0 - pct if invert else pct
    return out


def _dividend_norm(v: Any) -> float:
    y = _safe_float(v)
    if y is None:
        return 0.0
    # screen_results stores decimal yields when available.
    if y > 1.0:
        y = y / 100.0
    return _clamp(y / 0.06)


def _load_company_names(symbols: list[str]) -> dict[str, str]:
    if not symbols or not _table_exists("universe_us") or not _table_has_column("universe_us", "name"):
        return {}
    try:
        stmt = text("SELECT symbol, name FROM universe_us WHERE symbol IN :syms").bindparams(bindparam("syms", expanding=True))
        with get_engine().connect() as conn:
            rows = conn.execute(stmt, {"syms": symbols}).fetchall()
        return {str(r[0]).upper(): str(r[1]) for r in rows if r[1]}
    except Exception:
        return {}


def _load_full_read_symbols(symbols: list[str], region: str) -> set[str]:
    if not symbols:
        return set()
    tables = [t for t in ("analyst_research", "analyst_rankings") if _table_exists(t)]
    found: set[str] = set()
    for table in tables:
        try:
            has_region = _table_has_column(table, "region")
            region_clause = "AND region = :region" if has_region else ""
            col = "symbol"
            stmt = text(f"SELECT DISTINCT {col} FROM {table} WHERE {col} IN :syms {region_clause}").bindparams(
                bindparam("syms", expanding=True)
            )
            params: dict[str, Any] = {"syms": symbols}
            if has_region:
                params["region"] = region
            with get_engine().connect() as conn:
                rows = conn.execute(stmt, params).fetchall()
            found.update(str(r[0]).upper() for r in rows if r[0])
        except Exception:
            continue
    return found


def _load_feedback(user_id: str, region: str) -> dict[str, set[str]]:
    if not _table_exists("idea_user_feedback"):
        return {"dismissed": set(), "saved": set()}
    try:
        with get_engine().connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT symbol, action
                    FROM idea_user_feedback
                    WHERE (user_id = :uid OR user_id IS NULL) AND region = :region
                    ORDER BY created_at DESC
                """),
                {"uid": user_id, "region": region},
            ).fetchall()
        latest: dict[str, str] = {}
        for sym, action in rows:
            s = str(sym or "").upper()
            if s and s not in latest:
                latest[s] = str(action or "")
        return {
            "dismissed": {s for s, a in latest.items() if a == "dismissed"},
            "saved": {s for s, a in latest.items() if a == "saved"},
        }
    except Exception:
        return {"dismissed": set(), "saved": set()}


def _load_portfolio_context(user_id: str, sector_by_symbol: dict[str, str]) -> dict[str, Any]:
    if not _table_exists("portfolio_positions"):
        return {"has_portfolio": False, "held_symbols": set(), "held_sectors": {}, "missing_sectors": [], "underweight_sectors": [], "hhi": 0.0}
    has_user = _table_has_column("portfolio_positions", "user_id")
    has_value = _table_has_column("portfolio_positions", "mkt_value")
    if not _table_has_column("portfolio_positions", "symbol"):
        return {"has_portfolio": False, "held_symbols": set(), "held_sectors": {}, "missing_sectors": [], "underweight_sectors": [], "hhi": 0.0}
    value_expr = "mkt_value" if has_value else "0"
    where = "symbol IS NOT NULL"
    params: dict[str, Any] = {}
    if has_user:
        where += " AND (user_id = :uid OR user_id IS NULL)"
        params["uid"] = user_id
    try:
        with get_engine().connect() as conn:
            rows = conn.execute(
                text(f"SELECT symbol, {value_expr} AS mkt_value FROM portfolio_positions WHERE {where}"),
                params,
            ).fetchall()
    except Exception:
        rows = []
    if not rows:
        return {"has_portfolio": False, "held_symbols": set(), "held_sectors": {}, "missing_sectors": [], "underweight_sectors": [], "hhi": 0.0}

    held_symbols = {str(r[0]).upper() for r in rows if r[0]}
    total = sum(max(0.0, _safe_float(r[1]) or 0.0) for r in rows)
    held_sectors: dict[str, float] = {}
    if total > 0:
        for sym, value in rows:
            s = str(sym or "").upper()
            sector = sector_by_symbol.get(s) or "Unknown"
            held_sectors[sector] = held_sectors.get(sector, 0.0) + max(0.0, _safe_float(value) or 0.0) / total
    all_sectors = {v for v in sector_by_symbol.values() if v and v != "Unknown"}
    missing = sorted(all_sectors - set(held_sectors))
    underweight = sorted(s for s, w in held_sectors.items() if s != "Unknown" and w < 0.07)
    hhi = sum((w * 100.0) ** 2 for w in held_sectors.values())
    return {
        "has_portfolio": True,
        "held_symbols": held_symbols,
        "held_sectors": held_sectors,
        "missing_sectors": missing,
        "underweight_sectors": underweight,
        "hhi": hhi,
    }


def _portfolio_fit(row: dict[str, Any], portfolio: dict[str, Any]) -> tuple[float, list[str]]:
    sym = str(row.get("symbol") or "").upper()
    sector = row.get("sector") or "Unknown"
    if sym in portfolio.get("held_symbols", set()):
        return 0.45, ["already owned; useful for review rather than new exposure"]
    if not portfolio.get("has_portfolio"):
        return 0.50, ["generic fit; no portfolio loaded"]
    if sector in portfolio.get("missing_sectors", []):
        return 0.90, [f"fills missing {sector} exposure"]
    if sector in portfolio.get("underweight_sectors", []):
        return 0.75, [f"adds to underweight {sector} exposure"]
    sector_weight = float(portfolio.get("held_sectors", {}).get(sector, 0.0))
    if sector_weight > 0.25:
        return 0.30, [f"adds to already-heavy {sector} exposure"]
    if sector_weight == 0.0 and portfolio.get("hhi", 0.0) > 1500:
        return 0.70, ["adds diversification away from current concentration"]
    return 0.55, ["fits without materially increasing concentration"]


def _assign_channel(row: dict[str, Any], f: dict[str, float], held: bool) -> str:
    eps_growth = _safe_float(row.get("eps_growth"))
    growth_is_plausibly_positive = eps_growth is None or eps_growth >= 0
    if held:
        return "owned_under_review"
    if f["portfolio_fit"] >= 0.78:
        return "portfolio_fit"
    if f["quality"] >= 0.70 and f["valuation"] >= 0.52 and f["momentum"] <= 0.55:
        return "quality_pullback"
    if growth_is_plausibly_positive and f["growth"] >= 0.65 and f["momentum"] >= 0.60:
        return "revision_inflection"
    if growth_is_plausibly_positive and f["growth"] >= 0.62 and f["valuation"] >= 0.48 and f["quality"] >= 0.55:
        return "garp"
    if _dividend_norm(row.get("div_yield")) >= 0.35 and f["risk_control"] >= 0.45:
        return "income_quality"
    if f["valuation"] >= 0.72 and f["quality"] >= 0.45:
        return "peer_dislocation"
    return "balanced"


def _percentile_label(v: float) -> str:
    pct = int(round(_clamp(v) * 100))
    if pct >= 90:
        return f"top {100 - pct + 1}%"
    if pct >= 60:
        return f"{pct}th percentile"
    if pct >= 50:
        return "above median"
    return f"{pct}th percentile"


def _fmt_multiple(v: Any) -> str | None:
    n = _safe_float(v)
    if n is None or n <= 0:
        return None
    return f"{n:.0f}x" if n >= 100 else f"{n:.1f}x"


def _fmt_growth(v: Any) -> str | None:
    n = _safe_float(v)
    if n is None:
        return None
    pct = n * 100.0 if abs(n) <= 2 else n
    return f"{pct:+.0f}%" if abs(pct) >= 100 else f"{pct:+.1f}%"


def _reason_label(row: dict[str, Any], key: str, score: float, fit_notes: list[str]) -> str | None:
    pct = _percentile_label(score)
    if key == "portfolio_fit":
        return fit_notes[0] if fit_notes else "fits the portfolio exposure gap"
    if key == "quality":
        return f"quality score ranks {pct}"
    if key == "valuation":
        pe = _fmt_multiple(row.get("pe_fwd"))
        if pe:
            return f"forward P/E {pe}; value score ranks {pct}"
        return f"value score ranks {pct}"
    if key == "growth":
        eps = _safe_float(row.get("eps_growth"))
        if eps is not None and eps < 0:
            return None
        growth = _fmt_growth(eps)
        if growth:
            return f"EPS growth {growth}; growth score ranks {pct}"
        return f"growth score ranks {pct}"
    if key == "momentum":
        return f"momentum score ranks {pct}"
    if key == "risk_control":
        beta = _safe_float(row.get("beta"))
        vol = _safe_float(row.get("vol_1y"))
        if beta is not None and beta > 0:
            return f"risk-control score ranks {pct} (beta {beta:.2f})"
        if vol is not None and vol > 0:
            vol_pct = vol * 100.0 if abs(vol) <= 2 else vol
            return f"risk-control score ranks {pct} (1Y vol {vol_pct:.0f}%)"
        return f"risk-control score ranks {pct}"
    return key


def _reason_codes(row: dict[str, Any], f: dict[str, float], fit_notes: list[str], channel: str) -> list[dict[str, Any]]:
    parts = sorted(
        [(k, v) for k, v in f.items() if k not in ("freshness",)],
        key=lambda item: item[1],
        reverse=True,
    )
    out: list[dict[str, Any]] = [{"code": "channel", "label": CHANNEL_LABELS.get(channel, channel), "value": channel}]
    for key, val in parts[:3]:
        if val >= 0.52 or key == "portfolio_fit":
            label = _reason_label(row, key, val, fit_notes)
            if label:
                out.append({"code": key, "label": label, "score": round(val * 100, 1)})
    return out[:4]


def _caveat(row: dict[str, Any], f: dict[str, float]) -> str:
    eps_growth = _safe_float(row.get("eps_growth"))
    if eps_growth is not None and eps_growth < 0:
        growth = _fmt_growth(eps_growth) or "negative"
        return f"EPS growth is {growth}; treat any growth signal as a revision-watch item until the full read proves the turn."
    if f["risk_control"] < 0.30:
        return "Risk screen is weak, so a full read should check balance-sheet, volatility, and forensic flags first."
    if f["valuation"] < 0.35:
        return "The idea does not screen as cheap; the full read needs to justify why growth or quality offsets valuation."
    if f["quality"] < 0.35:
        return "Quality is below average, so this may be a value trap rather than a clean opportunity."
    if f["momentum"] < 0.25:
        return "Momentum is still weak; this may need a catalyst before it deserves full research time."
    return "Next check: open the full read to test the driver math, valuation bridge, and evidence behind the screen."


def _integrity_gate(row: dict[str, Any], f: dict[str, float], reasons: list[dict[str, Any]], caveat: str, run_ts: Any) -> tuple[str, list[str]]:
    blockers: list[str] = []
    warnings: list[str] = []
    if not row.get("symbol"):
        blockers.append("missing_symbol")
    price = _safe_float(row.get("price"))
    if price is None or price <= 0:
        blockers.append("missing_price")
    mcap = _safe_float(row.get("market_cap"))
    if mcap is not None and mcap < IDEAS_ENGINE_MIN_MARKET_CAP:
        blockers.append("below_min_market_cap")
    coverage = sum(1 for k in ("quality", "valuation", "growth", "momentum", "risk_control") if abs(f.get(k, 0.5) - 0.5) > 0.03)
    if coverage < 3:
        blockers.append("insufficient_feature_coverage")
    if len(reasons) < 2:
        blockers.append("missing_reason_codes")
    if not caveat:
        blockers.append("missing_caveat")
    age = _age_days(run_ts)
    if age is None:
        warnings.append("unknown_screener_freshness")
    elif age > IDEAS_ENGINE_STALE_DAYS:
        warnings.append("stale_screener_run")
    if blockers:
        return "blocked", blockers + warnings
    if warnings:
        return "degraded", warnings
    return "pass", []


def _score_rows(rows: list[dict[str, Any]], run_ts: Any, user_id: str, region: str) -> list[dict[str, Any]]:
    symbols = [str(r.get("symbol") or "").upper() for r in rows if r.get("symbol")]
    names = _load_company_names(symbols)
    full_reads = _load_full_read_symbols(symbols, region)
    feedback = _load_feedback(user_id, region)
    dismissed = feedback.get("dismissed", set())
    sector_by_symbol = {str(r.get("symbol") or "").upper(): str(r.get("sector") or "Unknown") for r in rows if r.get("symbol")}
    portfolio = _load_portfolio_context(user_id, sector_by_symbol)

    percentiles = {
        "quality": _percentile_values(rows, "score_quality"),
        "valuation": _percentile_values(rows, "score_value"),
        "growth": _percentile_values(rows, "score_growth"),
        "momentum": _percentile_values(rows, "score_momentum"),
        "risk_control": _percentile_values(rows, "score_risk", invert=True),
    }
    if all(v == 0.5 for v in percentiles["momentum"].values()):
        percentiles["momentum"] = _percentile_values(rows, "mom_12m")

    age = _age_days(run_ts)
    freshness = 0.5 if age is None else _clamp(1.0 - (age / IDEAS_ENGINE_STALE_DAYS))
    candidates: list[dict[str, Any]] = []
    for row in rows:
        sym = str(row.get("symbol") or "").upper()
        if not sym or sym in dismissed:
            continue
        held = sym in portfolio.get("held_symbols", set())
        pf, fit_notes = _portfolio_fit(row, portfolio)
        f = {
            "portfolio_fit": pf,
            "quality": percentiles["quality"].get(sym, 0.5),
            "valuation": percentiles["valuation"].get(sym, 0.5),
            "growth": percentiles["growth"].get(sym, 0.5),
            "momentum": percentiles["momentum"].get(sym, 0.5),
            "risk_control": percentiles["risk_control"].get(sym, 0.5),
            "freshness": freshness,
        }
        channel = _assign_channel(row, f, held=held)
        reasons = _reason_codes(row, f, fit_notes, channel)
        caveat = _caveat(row, f)
        gate_status, gate_reasons = _integrity_gate(row, f, reasons, caveat, run_ts)
        score = round(sum(WEIGHTS[k] * f[k] for k in WEIGHTS) * 100.0, 1)
        raw_snapshot = {
            "price": _safe_float(row.get("price")),
            "market_cap": _safe_float(row.get("market_cap")),
            "pe_fwd": _safe_float(row.get("pe_fwd")),
            "ps_fwd": _safe_float(row.get("ps_fwd")),
            "ev_ebitda": _safe_float(row.get("ev_ebitda")),
            "div_yield": _safe_float(row.get("div_yield")),
            "eps_growth": _safe_float(row.get("eps_growth")),
            "vol_1y": _safe_float(row.get("vol_1y")),
            "score_total": _safe_float(row.get("score_total")),
            "score_quality": _safe_float(row.get("score_quality")),
            "score_value": _safe_float(row.get("score_value")),
            "score_growth": _safe_float(row.get("score_growth")),
            "score_momentum": _safe_float(row.get("score_momentum")),
            "score_risk": _safe_float(row.get("score_risk")),
        }
        candidates.append({
            "symbol": sym,
            "name": names.get(sym),
            "sector": row.get("sector"),
            "industry": row.get("industry"),
            "channel": channel,
            "channel_label": CHANNEL_LABELS.get(channel, channel),
            "idea_score": score,
            "score_breakdown": {k: round(v * 100.0, 1) for k, v in f.items()},
            "reason_codes": reasons,
            "why_surfaced": _why_surfaced(sym, reasons),
            "caveat": caveat,
            "freshness": {
                "source": "screen_results",
                "source_run_ts": str(run_ts) if run_ts is not None else None,
                "age_days": round(age, 1) if age is not None else None,
            },
            "feature_snapshot": raw_snapshot,
            "gate_status": gate_status,
            "gate_reasons": gate_reasons,
            "has_full_read": sym in full_reads,
            "held": held,
            "source": "cheap_ideas_engine",
            "data_depth": "candidate",
        })
    return candidates


def _why_surfaced(symbol: str, reasons: list[dict[str, Any]]) -> str:
    usable = [r for r in reasons if r.get("code") != "channel"]
    if not usable:
        return f"{symbol} screened as a candidate worth investigating."
    labels = [str(r.get("label") or "") for r in usable[:2] if r.get("label")]
    return f"{symbol} surfaced because " + " and ".join(labels) + "."


def _apply_usefulness_gate(candidates: list[dict[str, Any]], limit: int, channel: str | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    visible = [c for c in candidates if c.get("gate_status") in ("pass", "degraded")]
    if channel:
        visible = [c for c in visible if c.get("channel") == channel]
    visible.sort(key=lambda c: float(c.get("idea_score") or 0.0), reverse=True)

    selected: list[dict[str, Any]] = []
    channel_counts: dict[str, int] = {}
    sector_counts: dict[str, int] = {}
    for c in visible:
        ch = str(c.get("channel") or "balanced")
        sec = str(c.get("sector") or "Unknown")
        if not channel and channel_counts.get(ch, 0) >= 3 and len(selected) < min(limit, 12):
            continue
        if sector_counts.get(sec, 0) >= max(2, limit // 3) and len(selected) < min(limit, 12):
            continue
        selected.append(c)
        channel_counts[ch] = channel_counts.get(ch, 0) + 1
        sector_counts[sec] = sector_counts.get(sec, 0) + 1
        if len(selected) >= limit:
            break

    if len(selected) < limit:
        seen = {c["symbol"] for c in selected}
        for c in visible:
            if c["symbol"] in seen:
                continue
            selected.append(c)
            if len(selected) >= limit:
                break

    for i, c in enumerate(selected, start=1):
        c["rank"] = i

    channels: dict[str, list[str]] = {}
    for c in selected:
        channels.setdefault(str(c.get("channel") or "balanced"), []).append(c["symbol"])

    return selected, {
        "channels": channels,
        "suppressed_by_integrity_gate": sum(1 for c in candidates if c.get("gate_status") == "blocked"),
        "degraded_count": sum(1 for c in candidates if c.get("gate_status") == "degraded"),
        "candidate_pool_count": len(candidates),
    }


def _load_cached(user_id: str, region: str, limit: int, channel: str | None) -> dict[str, Any] | None:
    if not (_table_exists("idea_runs") and _table_exists("idea_candidates")):
        return None
    try:
        with get_engine().connect() as conn:
            run = conn.execute(
                text("""
                    SELECT run_id, generated_at, source_screener_run_ts, universe_count, candidate_count, passed_count, meta_json
                    FROM idea_runs
                    WHERE (user_id = :uid OR user_id IS NULL) AND region = :region AND model_version = :mv
                    ORDER BY generated_at DESC
                    LIMIT 1
                """),
                {"uid": user_id, "region": region, "mv": IDEAS_ENGINE_V2_MODEL_VERSION},
            ).mappings().first()
            if not run:
                return None
            generated_at = _parse_dt(run.get("generated_at"))
            if not generated_at or datetime.now(timezone.utc) - generated_at > timedelta(hours=IDEAS_ENGINE_CACHE_HOURS):
                return None
            params: dict[str, Any] = {"run_id": run["run_id"], "limit": limit}
            ch_clause = ""
            if channel:
                ch_clause = "AND channel = :channel"
                params["channel"] = channel
            rows = conn.execute(
                text(f"""
                    SELECT *
                    FROM idea_candidates
                    WHERE run_id = :run_id AND gate_status IN ('pass', 'degraded') {ch_clause}
                    ORDER BY rank ASC
                    LIMIT :limit
                """),
                params,
            ).mappings().all()
        candidates = [_candidate_from_row(dict(r)) for r in rows]
        channels: dict[str, list[str]] = {}
        for c in candidates:
            channels.setdefault(str(c.get("channel") or "balanced"), []).append(c["symbol"])
        return {
            "ok": True,
            "cached": True,
            "run_id": run["run_id"],
            "generated_at": str(run["generated_at"]),
            "source_screener_run_ts": str(run["source_screener_run_ts"]) if run["source_screener_run_ts"] is not None else None,
            "ideas": candidates,
            "channels": channels,
            "meta": _loads(run.get("meta_json"), {}) or {},
            "disclosure": _disclosure(),
        }
    except Exception as exc:
        log.debug("ideas_v2 cache read failed: %s", exc)
        return None


def _candidate_from_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "rank": row.get("rank"),
        "symbol": row.get("symbol"),
        "name": row.get("name"),
        "sector": row.get("sector"),
        "industry": row.get("industry"),
        "channel": row.get("channel"),
        "channel_label": CHANNEL_LABELS.get(str(row.get("channel")), str(row.get("channel"))),
        "idea_score": row.get("idea_score"),
        "score_breakdown": _loads(row.get("score_breakdown_json"), {}) or {},
        "reason_codes": _loads(row.get("reason_codes_json"), []) or [],
        "why_surfaced": _why_surfaced(str(row.get("symbol") or ""), _loads(row.get("reason_codes_json"), []) or []),
        "caveat": row.get("caveat"),
        "freshness": _loads(row.get("freshness_json"), {}) or {},
        "feature_snapshot": _loads(row.get("feature_snapshot_json"), {}) or {},
        "gate_status": row.get("gate_status"),
        "gate_reasons": _loads(row.get("gate_reasons_json"), []) or [],
        "has_full_read": bool(row.get("has_full_read")),
        "source": "cheap_ideas_engine",
        "data_depth": "candidate",
    }


def _persist_run(user_id: str, region: str, run_ts: Any, universe_count: int, all_candidates: list[dict[str, Any]], selected: list[dict[str, Any]], meta: dict[str, Any]) -> str | None:
    if not (_table_exists("idea_runs") and _table_exists("idea_candidates")):
        return None
    run_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    try:
        with get_engine().begin() as conn:
            conn.execute(
                text(f"""
                    INSERT INTO idea_runs (
                      run_id, user_id, region, model_version, source_screener_run_ts,
                      generated_at, universe_count, candidate_count, passed_count, meta_json
                    ) VALUES (
                      :run_id, :uid, :region, :mv, :source_ts,
                      :generated_at, :universe_count, :candidate_count, :passed_count, {_json_param("meta_json")}
                    )
                """),
                {
                    "run_id": run_id,
                    "uid": user_id,
                    "region": region,
                    "mv": IDEAS_ENGINE_V2_MODEL_VERSION,
                    "source_ts": run_ts,
                    "generated_at": now,
                    "universe_count": universe_count,
                    "candidate_count": len(all_candidates),
                    "passed_count": len(selected),
                    "meta_json": _dumps(meta),
                },
            )
            selected_symbols = {c["symbol"] for c in selected}
            persist_candidates = selected + [c for c in all_candidates if c.get("gate_status") == "blocked" and c["symbol"] not in selected_symbols][:100]
            for idx, c in enumerate(persist_candidates, start=1):
                conn.execute(
                    text(f"""
                        INSERT INTO idea_candidates (
                          run_id, user_id, region, rank, symbol, name, sector, industry,
                          channel, idea_score, score_breakdown_json, reason_codes_json,
                          caveat, freshness_json, feature_snapshot_json, gate_status,
                          gate_reasons_json, has_full_read
                        ) VALUES (
                          :run_id, :uid, :region, :rank, :symbol, :name, :sector, :industry,
                          :channel, :idea_score, {_json_param("score_breakdown_json")}, {_json_param("reason_codes_json")},
                          :caveat, {_json_param("freshness_json")}, {_json_param("feature_snapshot_json")}, :gate_status,
                          {_json_param("gate_reasons_json")}, :has_full_read
                        )
                    """),
                    {
                        "run_id": run_id,
                        "uid": user_id,
                        "region": region,
                        "rank": int(c.get("rank") or idx),
                        "symbol": c.get("symbol"),
                        "name": c.get("name"),
                        "sector": c.get("sector"),
                        "industry": c.get("industry"),
                        "channel": c.get("channel") or "balanced",
                        "idea_score": float(c.get("idea_score") or 0),
                        "score_breakdown_json": _dumps(c.get("score_breakdown") or {}),
                        "reason_codes_json": _dumps(c.get("reason_codes") or []),
                        "caveat": c.get("caveat"),
                        "freshness_json": _dumps(c.get("freshness") or {}),
                        "feature_snapshot_json": _dumps(c.get("feature_snapshot") or {}),
                        "gate_status": c.get("gate_status") or "pass",
                        "gate_reasons_json": _dumps(c.get("gate_reasons") or []),
                        "has_full_read": 1 if c.get("has_full_read") else 0,
                    },
                )
        return run_id
    except Exception as exc:
        log.warning("ideas_v2 persist failed: %s", exc)
        return None


def _disclosure() -> str:
    return "Cheap deterministic discovery candidates for investigation; not full Dawo reads and not investment advice."


def discover_ideas(
    user_id: str | None,
    region: str = "us",
    limit: int = 24,
    channel: str | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """Return cheap, cached idea candidates suitable for the Research tab."""
    if not IDEAS_ENGINE_V2_ENABLED:
        return {"ok": True, "ideas": [], "skipped": True, "reason": "disabled"}
    uid = normalize_user_id(user_id or "anonymous")
    lim = max(1, min(int(limit or 24), 50))
    ch = channel if channel in CHANNEL_LABELS else None

    if not refresh:
        cached = _load_cached(uid, region, lim, ch)
        if cached is not None:
            return cached

    run_ts, rows = _load_screen_rows(region)
    if not rows:
        return {
            "ok": True,
            "ideas": [],
            "channels": {},
            "meta": {"reason": "no_screen_results", "model_version": IDEAS_ENGINE_V2_MODEL_VERSION},
            "disclosure": _disclosure(),
        }
    all_candidates = _score_rows(rows, run_ts, uid, region)
    selected, gate_meta = _apply_usefulness_gate(all_candidates, lim, channel=ch)
    meta = {
        **gate_meta,
        "model_version": IDEAS_ENGINE_V2_MODEL_VERSION,
        "universe_count": len(rows),
        "source_screener_run_ts": str(run_ts) if run_ts is not None else None,
        "cheap": True,
        "llm_calls": 0,
    }
    run_id = _persist_run(uid, region, run_ts, len(rows), all_candidates, selected, meta)
    return {
        "ok": True,
        "cached": False,
        "run_id": run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_screener_run_ts": str(run_ts) if run_ts is not None else None,
        "ideas": selected,
        "channels": meta["channels"],
        "meta": meta,
        "disclosure": _disclosure(),
    }


def explain_idea(symbol: str, user_id: str | None, region: str = "us") -> dict[str, Any]:
    sym = str(symbol or "").upper().strip()
    if not sym:
        return {"ok": False, "error": "symbol required"}
    uid = normalize_user_id(user_id or "anonymous")
    data = discover_ideas(uid, region=region, limit=50, refresh=False)
    idea = next((c for c in data.get("ideas", []) if c.get("symbol") == sym), None)
    if not idea:
        data = discover_ideas(uid, region=region, limit=50, refresh=True)
        idea = next((c for c in data.get("ideas", []) if c.get("symbol") == sym), None)
    if not idea:
        return {"ok": False, "symbol": sym, "reason": "not_in_current_idea_set"}
    return {
        "ok": True,
        "symbol": sym,
        "idea": idea,
        "explanation": {
            "score": idea.get("idea_score"),
            "breakdown": idea.get("score_breakdown"),
            "reasons": idea.get("reason_codes"),
            "caveat": idea.get("caveat"),
            "freshness": idea.get("freshness"),
        },
        "disclosure": _disclosure(),
    }


def record_idea_feedback(
    user_id: str | None,
    symbol: str,
    action: str,
    region: str = "us",
    channel: str | None = None,
    run_id: str | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sym = str(symbol or "").upper().strip()
    if not sym:
        return {"ok": False, "error": "symbol required"}
    allowed = {"saved", "dismissed", "deep_dive_requested", "not_relevant", "opened"}
    if action not in allowed:
        return {"ok": False, "error": f"unsupported action: {action}"}
    uid = normalize_user_id(user_id or "anonymous")
    if not _table_exists("idea_user_feedback"):
        return {"ok": True, "stored": False, "symbol": sym, "action": action}
    try:
        with get_engine().begin() as conn:
            conn.execute(
                text(f"""
                    INSERT INTO idea_user_feedback (
                      user_id, region, symbol, action, channel, run_id, context_json
                    ) VALUES (
                      :uid, :region, :symbol, :action, :channel, :run_id, {_json_param("context_json")}
                    )
                """),
                {
                    "uid": uid,
                    "region": region,
                    "symbol": sym,
                    "action": action,
                    "channel": channel,
                    "run_id": run_id,
                    "context_json": _dumps(context or {}),
                },
            )
        return {"ok": True, "stored": True, "symbol": sym, "action": action}
    except Exception as exc:
        log.warning("ideas_v2 feedback failed: %s", exc)
        return {"ok": False, "error": str(exc), "symbol": sym, "action": action}


def promote_idea(symbol: str, user_id: str | None, region: str = "us", run_id: str | None = None) -> dict[str, Any]:
    """Mark user intent to spend full-read attention on a cheap idea.

    The UI can then open the symbol page, whose existing path owns the full
    analysis pipeline. This endpoint records the transition without starting an
    expensive background run from a stray hover/click.
    """
    sym = str(symbol or "").upper().strip()
    stored = record_idea_feedback(
        user_id=user_id,
        symbol=sym,
        action="deep_dive_requested",
        region=region,
        run_id=run_id,
        context={"source": "ideas_engine_v2"},
    )
    return {
        "ok": bool(stored.get("ok")),
        "symbol": sym,
        "next": "open_symbol_read",
        "promotion_path": "cheap_candidate_to_full_read",
        "feedback": stored,
    }
