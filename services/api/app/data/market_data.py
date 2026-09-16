# app/data/market_data.py
from __future__ import annotations

import os
import time
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..integrations import finnhub, alphavantage, polygon, stooq, fmp
from .exchange_registry import fmp_supports_symbol, get_currency_for_symbol, get_exchange_info, is_international

_HISTORY_CACHE: dict[str, dict[str, Any]] = {}
_HISTORY_TTL_SECONDS = int((__import__("os").getenv("MARKET_HISTORY_TTL_SECONDS", "900") or "900"))
_CONSENSUS_CACHE: dict[str, dict[str, Any]] = {}
_CONSENSUS_TTL_SECONDS = int((__import__("os").getenv("MARKET_CONSENSUS_TTL_SECONDS", "900") or "900"))
_QUOTE_CACHE: dict[str, dict[str, Any]] = {}
_QUOTE_TTL_SECONDS = int((__import__("os").getenv("MARKET_QUOTE_TTL_SECONDS", "30") or "30"))
_SEARCH_CACHE: dict[str, dict[str, Any]] = {}
_SEARCH_TTL_SECONDS = int((__import__("os").getenv("MARKET_SEARCH_TTL_SECONDS", "900") or "900"))
_OPTIONS_FLOW_CACHE: dict[str, dict[str, Any]] = {}
_OPTIONS_FLOW_TTL_SECONDS = int(os.getenv("OPTIONS_FLOW_TTL_SECONDS", "900"))
_NEWS_SENTIMENT_CACHE: dict[str, dict[str, Any]] = {}
_NEWS_SENTIMENT_TTL_SECONDS = int(os.getenv("NEWS_SENTIMENT_TTL_SECONDS", "3600"))
_PRICE_PROVIDERS = (os.getenv("MARKET_PRICE_PROVIDERS", "finnhub,alphavantage,stooq") or "")
_MARKET_DATA_POLICY = (os.getenv("MARKET_DATA_POLICY", "primary_plus_thin_us") or "primary_plus_thin_us").strip().lower()
_MARKET_DATA_THIN_VENDOR = (os.getenv("MARKET_DATA_THIN_VENDOR", "polygon") or "polygon").strip().lower()
_MARKET_DATA_US_ONLY = (os.getenv("MARKET_DATA_US_ONLY", "1") or "1").strip().lower() in {"1", "true", "yes", "on"}
_MARKET_DATA_ENABLE_DELAYED_FALLBACK = (
    os.getenv("MARKET_DATA_ENABLE_DELAYED_FALLBACK", "0") or "0"
).strip().lower() in {"1", "true", "yes", "on"}
_MARKET_DATA_ENABLE_SELL_SIDE_CONSENSUS = (
    os.getenv("MARKET_DATA_ENABLE_SELL_SIDE_CONSENSUS", "1") or "1"
).strip().lower() in {"1", "true", "yes", "on"}
_MARKET_DATA_DB_CACHE_ENABLED = (os.getenv("MARKET_DATA_DB_CACHE_ENABLED", "1") or "1").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
_MARKET_DATA_DB_MIN_ROWS = int((os.getenv("MARKET_DATA_DB_MIN_ROWS", "30") or "30"))
# The store may hold enough rows in the window and still be a week behind
# (Apple through August 28 while the sync kept answering "from store"): a
# stored history is current only if its newest row is within this many days.
_MARKET_DATA_DB_MAX_STALE_DAYS = int((os.getenv("MARKET_DATA_DB_MAX_STALE_DAYS", "4") or "4"))
logger = logging.getLogger(__name__)
_PRICE_STORE_READY = False


@dataclass
class PriceSnapshot:
    price: float
    asof_ts: str
    source: str
    currency: str | None = None


def _ensure_price_store() -> bool:
    global _PRICE_STORE_READY
    if not _MARKET_DATA_DB_CACHE_ENABLED:
        return False
    if _PRICE_STORE_READY:
        return True
    try:
        engine = get_engine()
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS market_price_daily (
                      symbol TEXT NOT NULL,
                      region TEXT NOT NULL,
                      ts TIMESTAMPTZ NOT NULL,
                      close DOUBLE PRECISION NOT NULL,
                      volume DOUBLE PRECISION,
                      source TEXT,
                      created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                      updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                      PRIMARY KEY (symbol, region, ts)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE INDEX IF NOT EXISTS idx_market_price_daily_symbol_region_ts
                    ON market_price_daily (symbol, region, ts DESC)
                    """
                )
            )
        _PRICE_STORE_READY = True
        return True
    except Exception as exc:
        logger.warning("market_data failed to ensure market_price_daily store err=%s", exc)
        return False


def _history_from_store(sym: str, region_key: str, from_ts: int, to_ts: int) -> list[dict[str, Any]]:
    if not _ensure_price_store():
        return []
    try:
        engine = get_engine()
        from_dt = datetime.fromtimestamp(int(from_ts), tz=timezone.utc)
        to_dt = datetime.fromtimestamp(int(to_ts), tz=timezone.utc)
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT ts, close, volume, open, high, low
                    FROM market_price_daily
                    WHERE symbol = :symbol
                      AND region = :region
                      AND ts >= :from_dt
                      AND ts <= :to_dt
                    ORDER BY ts ASC
                    """
                ),
                {"symbol": sym, "region": region_key, "from_dt": from_dt, "to_dt": to_dt},
            ).mappings().all()
    except Exception as exc:
        logger.warning("market_data store history read failed symbol=%s err=%s", sym, exc)
        return []

    out: list[dict[str, Any]] = []
    for row in rows:
        raw_ts = row.get("ts")
        raw_close = row.get("close")
        if raw_ts is None or raw_close is None:
            continue
        try:
            if isinstance(raw_ts, datetime):
                ts = raw_ts.astimezone(timezone.utc).isoformat()
            else:
                ts = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
            rec: dict[str, Any] = {"ts": ts, "close": float(raw_close)}
            raw_vol = row.get("volume")
            if raw_vol is not None:
                rec["volume"] = float(raw_vol)
            # Carry OHLC so high/low-dependent indicators (stochastic, pivot,
            # volume-climax) compute on stored history — not just fresh fetches.
            for ohlc_field in ("open", "high", "low"):
                raw_val = row.get(ohlc_field)
                if raw_val is not None:
                    rec[ohlc_field] = float(raw_val)
            out.append(rec)
        except Exception:
            continue
    return out


def _get_ipo_cutoff(sym: str) -> datetime | None:
    """IPO date for `sym` if it is in the ipo_calendar (non-withdrawn), else None.

    Used to drop pre-IPO price rows at ingestion: a freshly-listed ticker often
    reuses a delisted company's symbol and the providers backfill that prior
    holder's history (e.g. SPCX → a ~$22 company back to 2021). Any close dated
    before the IPO date is not this company; it pollutes the chart/52w/technicals
    and otherwise re-appears after manual deletion. Region-agnostic by design (a
    ticker is a single company). Never raises.
    """
    try:
        engine = get_engine()
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT ipo_date FROM ipo_calendar "
                    "WHERE symbol = :s AND status != 'withdrawn' "
                    "AND ipo_date IS NOT NULL ORDER BY ipo_date DESC LIMIT 1"
                ),
                {"s": sym.upper()},
            ).fetchone()
        if not row or not row[0]:
            return None
        return datetime.fromisoformat(str(row[0])[:10]).replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _drop_pre_ipo_rows(sym: str, payload: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop price rows dated before the symbol's IPO date (ticker-collision guard).

    No-op for symbols not in the ipo_calendar. Runs on every ingestion so it is
    durable — it survives the provider re-fetch that previously undid manual
    deletions of the polluted pre-IPO history.
    """
    cutoff = _get_ipo_cutoff(sym)
    if cutoff is None or not payload:
        return payload
    kept = [r for r in payload if r.get("ts") is not None and r["ts"] >= cutoff]
    dropped = len(payload) - len(kept)
    if dropped:
        logger.info(
            "market_data: dropped %d pre-IPO rows for %s (ipo_date %s)",
            dropped, sym, cutoff.date(),
        )
    return kept


def _upsert_history_rows(sym: str, region_key: str, source: str, rows: list[dict[str, Any]]) -> None:
    if not rows or not _ensure_price_store():
        return
    payload: list[dict[str, Any]] = []
    for row in rows:
        raw_ts = row.get("ts")
        raw_close = row.get("close")
        if raw_ts is None or raw_close is None:
            continue
        try:
            ts_dt = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00")).astimezone(timezone.utc)
            rec: dict[str, Any] = {
                "symbol": sym,
                "region": region_key,
                "ts": ts_dt,
                "close": float(raw_close),
                "volume": None,
                "source": source,
                "open": None,
                "high": None,
                "low": None,
            }
            raw_vol = row.get("volume")
            if raw_vol is not None:
                rec["volume"] = float(raw_vol)
            for ohlc_field in ("open", "high", "low"):
                raw_val = row.get(ohlc_field)
                if raw_val is not None:
                    rec[ohlc_field] = float(raw_val)
            payload.append(rec)
        except Exception:
            continue

    # Pre-IPO guard (ticker-collision) — this is the chokepoint every provider
    # funnels through, so filtering here keeps the polluted prior-holder history
    # out durably, even after the provider re-fetches it.
    payload = _drop_pre_ipo_rows(sym, payload)

    if not payload:
        return
    try:
        engine = get_engine()
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO market_price_daily
                      (symbol, region, ts, close, volume, source, open, high, low)
                    VALUES
                      (:symbol, :region, :ts, :close, :volume, :source, :open, :high, :low)
                    ON CONFLICT(symbol, region, ts) DO UPDATE
                    SET close = EXCLUDED.close,
                        volume = COALESCE(EXCLUDED.volume, market_price_daily.volume),
                        source = COALESCE(EXCLUDED.source, market_price_daily.source),
                        open = COALESCE(EXCLUDED.open, market_price_daily.open),
                        high = COALESCE(EXCLUDED.high, market_price_daily.high),
                        low = COALESCE(EXCLUDED.low, market_price_daily.low),
                        updated_at = now()
                    """
                ),
                payload,
            )
    except Exception as exc:
        logger.warning("market_data store history upsert failed symbol=%s rows=%s err=%s", sym, len(payload), exc)


def _snapshot_from_store(symbol: str, region_key: str, currency: str | None) -> PriceSnapshot | None:
    if not _ensure_price_store():
        return None
    try:
        engine = get_engine()
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT ts, close
                    FROM market_price_daily
                    WHERE symbol = :symbol
                      AND region = :region
                    ORDER BY ts DESC
                    LIMIT 1
                    """
                ),
                {"symbol": symbol, "region": region_key},
            ).mappings().first()
        if not row:
            return None
        raw_ts = row.get("ts")
        raw_close = row.get("close")
        if raw_ts is None or raw_close is None:
            return None
        if isinstance(raw_ts, datetime):
            asof_dt = raw_ts.astimezone(timezone.utc)
        else:
            asof_dt = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00")).astimezone(timezone.utc)
        return PriceSnapshot(
            price=float(raw_close),
            asof_ts=asof_dt.isoformat(),
            source="market_price_daily",
            currency=currency,
        )
    except Exception as exc:
        logger.warning("market_data store snapshot read failed symbol=%s err=%s", symbol, exc)
        return None


def _now_ts() -> int:
    return int(time.time())


def _cache_get(key: str) -> dict[str, Any] | None:
    item = _HISTORY_CACHE.get(key)
    if not item:
        return None
    if (_now_ts() - int(item.get("ts") or 0)) > _HISTORY_TTL_SECONDS:
        _HISTORY_CACHE.pop(key, None)
        return None
    return item.get("data")


def _cache_set(key: str, data: dict[str, Any]) -> None:
    _HISTORY_CACHE[key] = {"ts": _now_ts(), "data": data}


def _consensus_cache_get(key: str) -> dict[str, Any] | None:
    item = _CONSENSUS_CACHE.get(key)
    if not item:
        return None
    if (_now_ts() - int(item.get("ts") or 0)) > _CONSENSUS_TTL_SECONDS:
        _CONSENSUS_CACHE.pop(key, None)
        return None
    return item.get("data")


def _consensus_cache_set(key: str, data: dict[str, Any]) -> None:
    _CONSENSUS_CACHE[key] = {"ts": _now_ts(), "data": data}


def _quote_cache_get(key: str) -> dict[str, Any] | None:
    item = _QUOTE_CACHE.get(key)
    if not item:
        return None
    if (_now_ts() - int(item.get("ts") or 0)) > _QUOTE_TTL_SECONDS:
        _QUOTE_CACHE.pop(key, None)
        return None
    return item.get("data")


def _quote_cache_set(key: str, data: dict[str, Any]) -> None:
    _QUOTE_CACHE[key] = {"ts": _now_ts(), "data": data}


def _search_cache_get(key: str) -> list[dict[str, Any]] | None:
    item = _SEARCH_CACHE.get(key)
    if not item:
        return None
    if (_now_ts() - int(item.get("ts") or 0)) > _SEARCH_TTL_SECONDS:
        _SEARCH_CACHE.pop(key, None)
        return None
    rows = item.get("data")
    return list(rows) if isinstance(rows, list) else None


def _search_cache_set(key: str, rows: list[dict[str, Any]]) -> None:
    _SEARCH_CACHE[key] = {"ts": _now_ts(), "data": list(rows)}


def _normalize_region(region: str | None) -> str:
    return (region or "us").strip().lower() or "us"


def _is_us_region(region: str | None) -> bool:
    return _normalize_region(region) in {"us", "usa", "united_states", "united-states"}


def _region_allowed(region: str | None) -> bool:
    if not _MARKET_DATA_US_ONLY:
        return True
    return _is_us_region(region)


def _legacy_provider_list() -> list[str]:
    raw = _PRICE_PROVIDERS
    providers = [p.strip().lower() for p in raw.split(",") if p.strip()]
    return providers or ["finnhub"]


def _thin_vendor() -> str:
    vendor = (_MARKET_DATA_THIN_VENDOR or "polygon").strip().lower()
    return vendor if vendor in {"finnhub", "polygon", "alphavantage", "stooq", "fmp"} else "polygon"


def _provider_list(region: str | None = None) -> list[str]:
    if not _region_allowed(region):
        return []
    if _MARKET_DATA_POLICY == "legacy":
        return _legacy_provider_list()
    providers: list[str] = [_thin_vendor()]
    if _MARKET_DATA_ENABLE_DELAYED_FALLBACK and "stooq" not in providers:
        providers.append("stooq")
    # Always add FMP as ultimate fallback if not already present
    if "fmp" not in providers:
        providers.append("fmp")
    return providers


def active_source_config(region: str | None = None) -> dict[str, Any]:
    providers = _provider_list(region=region)
    consensus_enabled = (
        _MARKET_DATA_ENABLE_SELL_SIDE_CONSENSUS
        and _region_allowed(region)
        and ("finnhub" in providers or _MARKET_DATA_POLICY == "legacy")
    )
    return {
        "policy": _MARKET_DATA_POLICY,
        "region_scope": "us_only" if _MARKET_DATA_US_ONLY else "multi_region",
        "thin_vendor": _thin_vendor(),
        "delayed_fallback_enabled": bool(_MARKET_DATA_ENABLE_DELAYED_FALLBACK),
        "market_price": providers,
        "consensus": ["finnhub"] if consensus_enabled else [],
    }


def _consensus_label(rec: dict[str, Any] | None) -> str | None:
    if not rec:
        return None
    def n(key: str) -> int:
        try:
            return int(rec.get(key) or 0)
        except Exception:
            return 0
    strong_buy = n("strongBuy")
    buy = n("buy")
    hold = n("hold")
    sell = n("sell")
    strong_sell = n("strongSell")
    score = (2 * strong_buy + buy) - (2 * strong_sell + sell)
    if score >= max(1, hold):
        return "BUY"
    if score <= -max(1, hold):
        return "SELL"
    return "HOLD"


def fetch_sell_side_consensus(symbol: str, *, region: str | None = None) -> dict[str, Any] | None:
    if not _region_allowed(region):
        return None
    if not _MARKET_DATA_ENABLE_SELL_SIDE_CONSENSUS:
        return None
    providers = _provider_list(region=region)
    if "finnhub" not in providers and _MARKET_DATA_POLICY != "legacy":
        return None
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    cache_key = f"{_normalize_region(region)}:{sym}"
    cached = _consensus_cache_get(cache_key)
    if cached:
        return cached

    try:
        rec = finnhub.get_recommendation(sym) or {}
    except Exception as exc:
        logger.warning("market_data consensus recommendation fetch failed symbol=%s err=%s", sym, exc)
        rec = {}
    try:
        target = finnhub.get_price_target(sym) or {}
    except Exception as exc:
        logger.warning("market_data consensus target fetch failed symbol=%s err=%s", sym, exc)
        target = {}
    if not rec and not target:
        return None

    last_updated = target.get("lastUpdated") if isinstance(target, dict) else None
    if isinstance(last_updated, (int, float)):
        try:
            last_updated = datetime.fromtimestamp(int(last_updated), tz=timezone.utc).isoformat()
        except Exception:
            last_updated = None

    consensus = {
        "source": "finnhub",
        "rating": _consensus_label(rec if isinstance(rec, dict) else None),
        "counts": {
            "strong_buy": rec.get("strongBuy") if isinstance(rec, dict) else None,
            "buy": rec.get("buy") if isinstance(rec, dict) else None,
            "hold": rec.get("hold") if isinstance(rec, dict) else None,
            "sell": rec.get("sell") if isinstance(rec, dict) else None,
            "strong_sell": rec.get("strongSell") if isinstance(rec, dict) else None,
        },
        "target_mean": target.get("targetMean") if isinstance(target, dict) else None,
        "target_low": target.get("targetLow") if isinstance(target, dict) else None,
        "target_high": target.get("targetHigh") if isinstance(target, dict) else None,
        "target_median": target.get("targetMedian") if isinstance(target, dict) else None,
        "last_updated": last_updated,
    }

    _consensus_cache_set(cache_key, consensus)

    # Enrich with DB-backed consensus signals (Phase 1A: revision momentum + beat streak)
    try:
        from ..engines.consensus_engine import fetch_consensus_signals
        db_signals = fetch_consensus_signals(sym)
        if isinstance(db_signals, dict):
            consensus["ntm_eps_est"] = db_signals.get("ntm_eps_est")
            consensus["ntm_rev_est"] = db_signals.get("ntm_rev_est")
            consensus["num_analysts"] = db_signals.get("num_analysts")
            consensus["revision_momentum_90d"] = db_signals.get("revision_momentum_90d")
            consensus["beat_streak"] = db_signals.get("beat_streak")
            consensus["beat_rate_8q"] = db_signals.get("beat_rate_8q")
    except Exception as exc:
        logger.debug("market_data consensus_engine enrich failed symbol=%s err=%s", sym, exc)

    return consensus


def fetch_earnings_quality(symbol: str, *, region: str | None = None) -> dict[str, Any] | None:
    """Beat rate + trend over last 4-8 quarters. US-only.

    Primary path: reads from earnings_actuals DB table populated by the consensus engine
    (Phase 1A) — no Finnhub call needed, works on the free Finnhub tier.
    Fallback: calls Finnhub live.
    """
    reg = _normalize_region(region)
    if reg not in ("us", ""):
        return None
    sym = (symbol or "").strip().upper()
    if not sym:
        return None

    # --- Primary path: DB (earnings_actuals) ---
    try:
        eng = get_engine()
        with eng.connect() as conn:
            db_rows = conn.execute(text("""
                SELECT surprise_dir, surprise_pct
                FROM earnings_actuals
                WHERE symbol = :sym AND surprise_dir IS NOT NULL
                ORDER BY period_end DESC LIMIT 8
            """), {"sym": sym}).fetchall()
        if db_rows and len(db_rows) >= 2:
            recent = db_rows[:4]
            beat_rate = sum(1 for r in recent if r[0] in ("beat", "in_line")) / len(recent)
            if len(db_rows) >= 4:
                new_b = sum(1 for r in db_rows[:2] if r[0] in ("beat", "in_line"))
                old_b = sum(1 for r in db_rows[2:4] if r[0] in ("beat", "in_line"))
                trend = "improving" if new_b > old_b else "deteriorating" if new_b < old_b else "stable"
            else:
                trend = "stable"
            surp_vals = [float(r[1]) for r in db_rows[:4] if r[1] is not None]
            last_surprise = float(db_rows[0][1]) if db_rows[0][1] is not None else None
            avg_surprise_pct = round(sum(surp_vals) / len(surp_vals), 2) if surp_vals else None
            if len(surp_vals) >= 4:
                newer_avg = (surp_vals[0] + surp_vals[1]) / 2
                older_avg = (surp_vals[2] + surp_vals[3]) / 2
                magnitude_trend = ("expanding" if newer_avg > older_avg + 1.0
                                   else "shrinking" if newer_avg < older_avg - 1.0
                                   else "stable")
            else:
                magnitude_trend = "stable"
            if len(surp_vals) >= 4:
                beat_acceleration_pct = round((surp_vals[0] + surp_vals[1]) / 2.0
                                              - (surp_vals[2] + surp_vals[3]) / 2.0, 2)
            elif len(surp_vals) == 3:
                beat_acceleration_pct = round(surp_vals[0] - surp_vals[2], 2)
            else:
                beat_acceleration_pct = None
            return {
                "beat_rate": round(beat_rate, 3),
                "trend": trend,
                "last_surprise_pct": last_surprise,
                "quarters_analyzed": len(recent),
                "avg_surprise_pct": avg_surprise_pct,
                "magnitude_trend": magnitude_trend,
                "beat_acceleration_pct": beat_acceleration_pct,
                "source": "db",
            }
    except Exception:
        pass

    # --- Fallback: Finnhub live ---
    try:
        rows = finnhub.get_earnings_surprises(sym, limit=8)
        if not rows:
            return None
        recent = rows[:4]
        beat_rate = sum(
            1 for r in recent
            if (r.get("actual") is not None) and (r.get("estimate") is not None)
            and float(r.get("actual") or 0) >= float(r.get("estimate") or 0)
        ) / len(recent)
        if len(rows) >= 4:
            new_b = sum(1 for r in rows[:2]
                        if (r.get("actual") is not None) and (r.get("estimate") is not None)
                        and float(r.get("actual") or 0) >= float(r.get("estimate") or 0))
            old_b = sum(1 for r in rows[2:4]
                        if (r.get("actual") is not None) and (r.get("estimate") is not None)
                        and float(r.get("actual") or 0) >= float(r.get("estimate") or 0))
            trend = "improving" if new_b > old_b else "deteriorating" if new_b < old_b else "stable"
        else:
            trend = "stable"
        last_surprise = rows[0].get("surprisePercent") if rows else None
        surp_vals = [float(r.get("surprisePercent") or 0) for r in rows[:4]
                     if r.get("surprisePercent") is not None]
        avg_surprise_pct = round(sum(surp_vals) / len(surp_vals), 2) if surp_vals else None
        if len(surp_vals) >= 4:
            newer_avg = (surp_vals[0] + surp_vals[1]) / 2
            older_avg = (surp_vals[2] + surp_vals[3]) / 2
            magnitude_trend = ("expanding" if newer_avg > older_avg + 1.0
                               else "shrinking" if newer_avg < older_avg - 1.0
                               else "stable")
        else:
            magnitude_trend = "stable"
        recent_surprises = [r.get("surprisePercent") for r in rows if r.get("surprisePercent") is not None]
        if len(recent_surprises) >= 4:
            new_avg = (recent_surprises[0] + recent_surprises[1]) / 2.0
            old_avg = (recent_surprises[2] + recent_surprises[3]) / 2.0
            beat_acceleration_pct = round(new_avg - old_avg, 2)
        elif len(recent_surprises) == 3:
            beat_acceleration_pct = round(float(recent_surprises[0]) - float(recent_surprises[2]), 2)
        else:
            beat_acceleration_pct = None
        return {
            "beat_rate": round(beat_rate, 3),
            "trend": trend,
            "last_surprise_pct": last_surprise,
            "quarters_analyzed": len(recent),
            "avg_surprise_pct": avg_surprise_pct,
            "magnitude_trend": magnitude_trend,
            "beat_acceleration_pct": beat_acceleration_pct,
            "source": "finnhub",
        }
    except Exception:
        return None


def fetch_forward_estimates(symbol: str, *, region: str | None = None) -> dict[str, Any] | None:
    """Forward EPS growth rate from consensus estimates. US-only.

    Primary path: reads from consensus_estimates + earnings_actuals DB tables populated by the
    consensus engine (Phase 1A) — no Finnhub call needed, works on the free Finnhub tier.
    Fallback: calls Finnhub live (requires premium for reliable data).
    """
    reg = _normalize_region(region)
    if reg not in ("us", ""):
        return None
    sym = (symbol or "").strip().upper()
    if not sym:
        return None

    # --- Primary path: DB (consensus_estimates + earnings_actuals) ---
    try:
        from ..engines.consensus_engine import fetch_consensus_signals
        signals = fetch_consensus_signals(sym)
        if signals and signals.get("ntm_eps_est") is not None:
            fwd_eps = float(signals["ntm_eps_est"])
            num_analysts = int(signals.get("num_analysts") or 0)
            eng = get_engine()
            with eng.connect() as conn:
                hist_rows = conn.execute(text("""
                    SELECT actual_eps FROM earnings_actuals
                    WHERE symbol = :sym AND actual_eps IS NOT NULL
                    ORDER BY period_end DESC LIMIT 4
                """), {"sym": sym}).fetchall()
            hist_actuals = [
                float(r[0]) for r in hist_rows
                if r[0] is not None and float(r[0]) != 0
            ]
            if hist_actuals:
                hist_eps = sum(hist_actuals[:2]) / min(2, len(hist_actuals))
                if hist_eps != 0:
                    fwd_growth_pct = round((fwd_eps / hist_eps - 1) * 100, 1)
                    return {
                        "fwd_eps_avg": round(fwd_eps, 3),
                        "hist_eps_avg": round(hist_eps, 3),
                        "fwd_growth_pct": fwd_growth_pct,
                        "num_analysts": num_analysts,
                        "source": "db",
                    }
    except Exception:
        pass

    # --- Fallback: Finnhub live (requires premium tier for reliable coverage) ---
    try:
        from datetime import date as _date
        today_str = str(_date.today())
        rows = finnhub.get_eps_estimates(sym, freq="quarterly")
        if not rows:
            return None
        future = [r for r in rows if r.get("period") and str(r["period"]) > today_str]
        if not future:
            return None
        fwd_vals = [float(r.get("epsAvg") or 0) for r in future[:2] if r.get("epsAvg") is not None]
        if not fwd_vals:
            return None
        fwd_eps = sum(fwd_vals) / len(fwd_vals)
        num_analysts = int(future[0].get("numberAnalyst") or 0)
        hist = finnhub.get_earnings_surprises(sym, limit=4)
        hist_actuals = [float(r.get("actual") or 0) for r in (hist or [])[:2]
                        if r.get("actual") is not None and float(r.get("actual") or 0) != 0]
        if not hist_actuals:
            return None
        hist_eps = sum(hist_actuals) / len(hist_actuals)
        if hist_eps == 0:
            return None
        fwd_growth_pct = round((fwd_eps / hist_eps - 1) * 100, 1)
        return {
            "fwd_eps_avg": round(fwd_eps, 3),
            "hist_eps_avg": round(hist_eps, 3),
            "fwd_growth_pct": fwd_growth_pct,
            "num_analysts": num_analysts,
            "source": "finnhub",
        }
    except Exception:
        return None


def fetch_short_interest_signal(symbol: str, *, region: str | None = None) -> dict[str, Any] | None:
    """Short interest % of float + trend over last 90 days. US-only (Finnhub coverage)."""
    reg = _normalize_region(region)
    if reg not in ("us", ""):
        return None
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        raw = finnhub.get_short_interest(sym)
        if not raw or not isinstance(raw, dict):
            return None
        rows = raw.get("data") or []
        if not isinstance(rows, list) or not rows:
            return None
        # Sort oldest-first so trend direction is clear
        rows_sorted = sorted(rows, key=lambda r: str(r.get("date") or ""))
        pct_vals = [float(r.get("shortPercentOfFloat") or 0) for r in rows_sorted
                    if r.get("shortPercentOfFloat") is not None]
        if not pct_vals:
            return None
        current_pct = pct_vals[-1]  # most recent
        # Trend: compare most recent vs earliest available
        trend = "flat"
        if len(pct_vals) >= 2:
            older_pct = pct_vals[0]
            if current_pct > older_pct * 1.15:
                trend = "rising"
            elif current_pct < older_pct * 0.85:
                trend = "falling"
        # Classify
        if current_pct >= 0.20 and trend == "rising":
            label, conf = "bearish", 0.85
        elif current_pct >= 0.15:
            label, conf = "bearish", 0.70
        elif current_pct < 0.05 or (current_pct < 0.10 and trend == "falling"):
            label, conf = "bullish", 0.65
        else:
            label, conf = "neutral", 0.50
        return {
            "short_pct": round(current_pct * 100, 1),
            "trend": trend,
            "label": label,
            "confidence": conf,
        }
    except Exception:
        return None


def fetch_upgrade_downgrade_signal(symbol: str, *, region: str | None = None) -> dict[str, Any] | None:
    """Analyst upgrade/downgrade net score over last 60 days. US-only (Finnhub coverage)."""
    reg = _normalize_region(region)
    if reg not in ("us", ""):
        return None
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        rows = finnhub.get_upgrade_downgrade(sym, lookback_days=90)
        if not rows:
            return None
        cutoff = (datetime.utcnow() - timedelta(days=60)).strftime("%Y-%m-%d")
        recent = [r for r in rows if r.get("date") and str(r["date"]) >= cutoff]
        upgrades = 0
        downgrades = 0
        _up_grades = {"buy", "strong buy", "outperform", "overweight", "outperformer", "positive"}
        _dn_grades = {"sell", "strong sell", "underperform", "underweight", "underperformer", "negative"}
        for r in recent:
            to_grade = str(r.get("toGrade") or "").strip().lower()
            if any(g in to_grade for g in _up_grades):
                upgrades += 1
            elif any(g in to_grade for g in _dn_grades):
                downgrades += 1
        net_score = upgrades - downgrades
        if net_score >= 3:
            label = "strong_positive"
        elif net_score >= 1:
            label = "positive"
        elif net_score == 0:
            label = "neutral"
        elif net_score >= -2:
            label = "negative"
        else:
            label = "strong_negative"
        return {"upgrades": upgrades, "downgrades": downgrades, "net_score": net_score, "label": label}
    except Exception:
        return None


def fetch_insider_sentiment(symbol: str, *, region: str | None = None) -> dict[str, Any] | None:
    """Insider buying/selling sentiment via MSPR (Monthly Share Purchase Ratio). US-only."""
    reg = _normalize_region(region)
    if reg not in ("us", ""):
        return None
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        rows = finnhub.get_insider_sentiment(sym)
        if not rows:
            return None
        mspr_vals = [float(r.get("mspr") or 0) for r in rows if r.get("mspr") is not None]
        if not mspr_vals:
            return None
        avg_mspr = sum(mspr_vals) / len(mspr_vals)
        months = len(mspr_vals)
        if avg_mspr > 0.5:
            label, conf = "buying", 0.70
        elif avg_mspr < -0.5:
            label, conf = "selling", 0.70
        else:
            label, conf = "neutral", 0.50
        return {"mspr": round(avg_mspr, 3), "months": months, "label": label, "confidence": conf}
    except Exception:
        return None


_SECTOR_ETF_MAP: dict[str, str] = {
    "technology": "XLK",
    "information technology": "XLK",
    "health care": "XLV",
    "healthcare": "XLV",
    "financials": "XLF",
    "energy": "XLE",
    "consumer discretionary": "XLY",
    "industrials": "XLI",
    "utilities": "XLU",
    "materials": "XLB",
    "communication services": "XLC",
    "real estate": "XLRE",
    "consumer staples": "XLP",
}


def fetch_sector_momentum_signal(
    stock_mom_3m: float | None,
    sector: str | None,
    *,
    region: str | None = None,
) -> dict[str, Any] | None:
    """Relative momentum: stock 3m return minus sector ETF 3m return. US-only.

    Returns:
        {"relative_mom_pct": float, "sector_etf": str, "stock_mom_pct": float,
         "etf_mom_pct": float, "label": "outperforming"|"inline"|"underperforming",
         "confidence": float}
    """
    reg = _normalize_region(region)
    if reg not in ("us", ""):
        return None
    if stock_mom_3m is None or sector is None:
        return None
    etf = _SECTOR_ETF_MAP.get(str(sector).strip().lower())
    if not etf:
        return None
    try:
        etf_history = fetch_daily_history(etf, lookback_days=100, region="us")
        if not etf_history:
            return None
        etf_signals = compute_price_signals(etf_history)
        etf_mom_3m = etf_signals.get("price_momentum_3m")
        if etf_mom_3m is None:
            return None
        relative = stock_mom_3m - etf_mom_3m
        if relative >= 0.05:
            label, conf = "outperforming", 0.70
        elif relative <= -0.05:
            label, conf = "underperforming", 0.70
        else:
            label, conf = "inline", 0.50
        return {
            "relative_mom_pct": round(relative * 100, 1),
            "stock_mom_pct": round(stock_mom_3m * 100, 1),
            "etf_mom_pct": round(etf_mom_3m * 100, 1),
            "sector_etf": etf,
            "label": label,
            "confidence": conf,
        }
    except Exception:
        return None


def search_symbols(query: str, *, limit: int = 8, region: str | None = None) -> list[dict[str, Any]]:
    if not _region_allowed(region):
        return []
    q = (query or "").strip()
    if not q:
        return []
    lim = max(1, int(limit))
    cache_key = f"{_normalize_region(region)}:{q.lower()}:{lim}"
    cached = _search_cache_get(cache_key)
    if cached is not None:
        return cached

    providers = _provider_list(region=region)
    rows: list[dict[str, Any]] = []
    if "finnhub" in providers or _MARKET_DATA_POLICY == "legacy":
        try:
            raw = finnhub.search_symbol(q, limit=lim)
        except Exception as exc:
            logger.warning("market_data symbol search failed query=%s err=%s", q, exc)
            raw = []
        if isinstance(raw, list):
            for item in raw:
                if not isinstance(item, dict):
                    continue
                sym = str(item.get("symbol") or "").upper().strip()
                if not sym:
                    continue
                if _is_us_region(region) and sym.endswith(".NS"):
                    continue
                rows.append(item)
                if len(rows) >= lim:
                    break
    if len(rows) < lim and "polygon" in providers:
        try:
            raw_poly = polygon.search_tickers(q, limit=lim - len(rows))
        except Exception as exc:
            logger.warning("market_data polygon symbol search failed query=%s err=%s", q, exc)
            raw_poly = []
        if isinstance(raw_poly, list):
            seen = {str(item.get("symbol") or "").upper().strip() for item in rows if isinstance(item, dict)}
            for item in raw_poly:
                if not isinstance(item, dict):
                    continue
                sym = str(item.get("symbol") or "").upper().strip()
                if not sym or sym in seen:
                    continue
                if _is_us_region(region) and sym.endswith(".NS"):
                    continue
                rows.append(item)
                seen.add(sym)
                if len(rows) >= lim:
                    break

    _search_cache_set(cache_key, rows)
    return rows


def _snapshot_from_finnhub(symbol: str, currency: str | None) -> PriceSnapshot | None:
    quote = finnhub.get_quote(symbol)
    if not quote:
        return None
    last_px = quote.get("c")
    if last_px is None:
        return None
    try:
        price = float(last_px)
    except Exception:
        return None
    ts = quote.get("t") or _now_ts()
    asof_dt = datetime.fromtimestamp(int(ts), tz=timezone.utc)
    return PriceSnapshot(
        price=price,
        asof_ts=asof_dt.isoformat(),
        source="finnhub",
        currency=currency,
    )


def _snapshot_from_polygon(symbol: str, currency: str | None) -> PriceSnapshot | None:
    trade = polygon.get_last_trade(symbol)
    if isinstance(trade, dict):
        raw_price = trade.get("p")
        raw_ts = trade.get("t")
        if raw_price is not None:
            try:
                price = float(raw_price)
                if raw_ts is not None:
                    asof_dt = datetime.fromtimestamp(float(raw_ts) / 1_000_000_000.0, tz=timezone.utc)
                else:
                    asof_dt = datetime.fromtimestamp(_now_ts(), tz=timezone.utc)
                return PriceSnapshot(
                    price=price,
                    asof_ts=asof_dt.isoformat(),
                    source="polygon",
                    currency=currency,
                )
            except Exception:
                pass

    prev = polygon.get_previous_close(symbol)
    if not isinstance(prev, dict):
        return None
    raw_price = prev.get("c")
    if raw_price is None:
        return None
    try:
        price = float(raw_price)
    except Exception:
        return None
    raw_ts = prev.get("t")
    try:
        asof_dt = datetime.fromtimestamp(float(raw_ts) / 1000.0, tz=timezone.utc)
    except Exception:
        asof_dt = datetime.fromtimestamp(_now_ts(), tz=timezone.utc)
    return PriceSnapshot(
        price=price,
        asof_ts=asof_dt.isoformat(),
        source="polygon_delayed",
        currency=currency,
    )


def _snapshot_from_alphavantage(symbol: str, currency: str | None) -> PriceSnapshot | None:
    quote = alphavantage.get_global_quote(symbol)
    if not quote:
        return None
    last_px = quote.get("05. price")
    if last_px is None:
        return None
    try:
        price = float(last_px)
    except Exception:
        return None
    day = quote.get("07. latest trading day")
    if isinstance(day, str) and day:
        try:
            asof_dt = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
        except Exception:
            asof_dt = datetime.fromtimestamp(_now_ts(), tz=timezone.utc)
    else:
        asof_dt = datetime.fromtimestamp(_now_ts(), tz=timezone.utc)
    return PriceSnapshot(
        price=price,
        asof_ts=asof_dt.isoformat(),
        source="alphavantage",
        currency=currency,
    )


def _snapshot_from_stooq(symbol: str, currency: str | None) -> PriceSnapshot | None:
    row = stooq.get_latest_quote(symbol)
    if not row:
        return None
    last_px = row.get("Close") or row.get("close")
    if last_px is None:
        return None
    try:
        price = float(last_px)
    except Exception:
        return None
    date_val = row.get("Date") or row.get("date")
    time_val = row.get("Time") or row.get("time") or "00:00:00"
    dt_str = f"{date_val} {time_val}".strip()
    try:
        asof_dt = datetime.fromisoformat(dt_str).replace(tzinfo=timezone.utc)
    except Exception:
        asof_dt = datetime.fromtimestamp(_now_ts(), tz=timezone.utc)
    return PriceSnapshot(
        price=price,
        asof_ts=asof_dt.isoformat(),
        source="stooq_delayed",
        currency=currency,
    )


def _snapshot_from_fmp_quote(sym: str, currency: str | None = None) -> PriceSnapshot | None:
    """Fetch price via FMP only when the configured entitlement serves the symbol."""
    try:
        from ..integrations.fmp import get_quote
        q = get_quote(sym)
        if q and q.get("price"):
            return PriceSnapshot(
                price=float(q["price"]),
                asof_ts=datetime.now(timezone.utc).isoformat(),
                source="fmp",
                currency=currency or q.get("currency") or "USD",
            )
    except Exception as exc:
        logger.warning("fmp quote failed for %s: %s", sym, exc)
    return None


def fetch_price_snapshot(
    symbol: str,
    *,
    currency: str | None = None,
    region: str | None = None,
    max_stored_age_hours: int | None = None,
    allow_stale_store_fallback: bool = False,
) -> PriceSnapshot | None:
    """Fetch a price snapshot for a US / international symbol.

    Resolution order (US symbols):
      1. process-level 30s quote cache
      2. `market_price_daily` store — but ONLY if the stored row is
         younger than `max_stored_age_hours` (default 96h / 4 days).
         Callers that need an intraday-fresh quote (e.g. the
         research-hero /engines/price-snapshot endpoint) should pass
         a tight value like 1 or 2 so the function falls through to a
         live provider instead of serving a stale EOD close.
      3. live providers (Finnhub → Polygon → AlphaVantage → Stooq).

    `allow_stale_store_fallback` (opt-in, default off): when every provider
    fails, return the stored row anyway rather than None. A tight
    `max_stored_age_hours` means "prefer a live quote", not "rather nothing
    than the close we already have" — but that is what returning None
    produced, because callers then substitute their OWN fallback, which is
    invariably older. The Lead Analyst batch fell back to
    `screen_results.price`, a weekly snapshot: for MSFT that was $418.57
    against a stored close of $505.43 and a live quote of $505.06. The guard
    meant to prevent stale pricing was guaranteeing a far staler one.

    Callers that genuinely must have a live quote (the price-snapshot
    endpoint) leave this off and keep getting None.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    store_age_cap = 96 if max_stored_age_hours is None else max(0, int(max_stored_age_hours))

    # The provider may return reference data for international symbols while
    # withholding quote/history data under the configured plan.
    if is_international(sym):
        intl_ccy = currency or get_currency_for_symbol(sym)
        exchange = get_exchange_info(sym)
        region_key = _normalize_region(region) if region else exchange.region_code
        cache_key = f"intl:{sym}"
        cached = _quote_cache_get(cache_key)
        if cached:
            return PriceSnapshot(
                price=float(cached.get("price")),
                asof_ts=str(cached.get("asof_ts")),
                source=str(cached.get("source")),
                currency=cached.get("currency"),
            )
        stored = _snapshot_from_store(sym, region_key, intl_ccy)
        if stored and not price_is_stale(stored.asof_ts, stale_hours=store_age_cap):
            _quote_cache_set(cache_key, {
                "price": stored.price,
                "asof_ts": stored.asof_ts,
                "source": stored.source,
                "currency": stored.currency,
            })
            return stored
        snapshot = _snapshot_from_fmp_quote(sym, intl_ccy) if fmp_supports_symbol(sym) else None
        if snapshot:
            _quote_cache_set(cache_key, {
                "price": snapshot.price,
                "asof_ts": snapshot.asof_ts,
                "source": snapshot.source,
                "currency": snapshot.currency,
            })
        return snapshot

    if not _region_allowed(region):
        return None
    if not sym:
        return None
    region_key = _normalize_region(region)
    cache_key = f"{region_key}:{sym}"
    cached = _quote_cache_get(cache_key)
    if cached:
        return PriceSnapshot(
            price=float(cached.get("price")),
            asof_ts=str(cached.get("asof_ts")),
            source=str(cached.get("source")),
            currency=cached.get("currency"),
        )

    stored = _snapshot_from_store(sym, region_key, currency)
    stored_but_stale = stored if stored else None
    if stored and not price_is_stale(stored.asof_ts, stale_hours=store_age_cap):
        _quote_cache_set(
            cache_key,
            {
                "price": stored.price,
                "asof_ts": stored.asof_ts,
                "source": stored.source,
                "currency": stored.currency,
            },
        )
        return stored

    providers = _provider_list(region=region)
    for provider in providers:
        snapshot = None
        try:
            if provider == "finnhub":
                snapshot = _snapshot_from_finnhub(sym, currency)
            elif provider == "polygon":
                snapshot = _snapshot_from_polygon(sym, currency)
            elif provider == "alphavantage":
                snapshot = _snapshot_from_alphavantage(sym, currency)
            elif provider == "stooq":
                snapshot = _snapshot_from_stooq(sym, currency)
        except Exception as exc:
            logger.warning("market_data provider failed symbol=%s provider=%s err=%s", sym, provider, exc)
            snapshot = None
        if snapshot:
            _upsert_history_rows(
                sym,
                region_key,
                snapshot.source,
                [{"ts": snapshot.asof_ts, "close": snapshot.price}],
            )
            _quote_cache_set(
                cache_key,
                {
                    "price": snapshot.price,
                    "asof_ts": snapshot.asof_ts,
                    "source": snapshot.source,
                    "currency": snapshot.currency,
                },
            )
            return snapshot

    if allow_stale_store_fallback and stored_but_stale is not None:
        logger.warning(
            "market_data: every provider failed for symbol=%s; using the "
            "stored close from %s rather than returning None (caller's own "
            "fallback is older still)",
            sym, stored_but_stale.asof_ts,
        )
        return stored_but_stale
    return None


def _history_from_finnhub(sym: str, from_ts: int, to_ts: int) -> list[dict[str, Any]]:
    def _rows_for_window(start_ts: int, end_ts: int) -> list[dict[str, Any]]:
        data = finnhub.get_candles(sym, resolution="D", from_ts=start_ts, to_ts=end_ts)
        if not data:
            return []
        closes = data.get("c") or []
        times = data.get("t") or []
        volumes = data.get("v") or []
        rows: list[dict[str, Any]] = []
        for i, (t, c) in enumerate(zip(times, closes)):
            try:
                ts = datetime.fromtimestamp(int(t), tz=timezone.utc).isoformat()
                row = {"ts": ts, "close": float(c)}
                if i < len(volumes):
                    v = volumes[i]
                    if v is not None:
                        row["volume"] = float(v)
                rows.append(row)
            except Exception:
                continue
        return rows

    # Primary requested window.
    rows = _rows_for_window(int(from_ts), int(to_ts))
    if rows:
        return rows

    # Fallback windows for thin-vendor tiers that can reject larger ranges.
    for days in (365, 330, 300, 252):
        alt_from = int(to_ts) - int(days) * 86400
        if alt_from >= int(to_ts):
            continue
        rows = _rows_for_window(alt_from, int(to_ts))
        if rows:
            logger.info(
                "market_data finnhub history fallback symbol=%s days=%s rows=%s",
                sym,
                days,
                len(rows),
            )
            return rows
    return []


def _history_from_polygon(sym: str, from_ts: int, to_ts: int) -> list[dict[str, Any]]:
    rows_raw = polygon.get_daily_aggs(sym, from_ts=from_ts, to_ts=to_ts, adjusted=True)
    rows: list[dict[str, Any]] = []
    for row in rows_raw:
        try:
            raw_ts = row.get("t")
            raw_close = row.get("c")
            if raw_ts is None or raw_close is None:
                continue
            ts = datetime.fromtimestamp(float(raw_ts) / 1000.0, tz=timezone.utc).isoformat()
            out = {"ts": ts, "close": float(raw_close)}
            raw_vol = row.get("v")
            if raw_vol is not None:
                out["volume"] = float(raw_vol)
            for ohlc_key, ohlc_field in [("o", "open"), ("h", "high"), ("l", "low")]:
                raw_val = row.get(ohlc_key)
                if raw_val is not None:
                    out[ohlc_field] = float(raw_val)
            rows.append(out)
        except Exception:
            continue
    return rows


def _history_from_stooq(sym: str, from_ts: int, to_ts: int) -> list[dict[str, Any]]:
    rows_raw = stooq.get_daily_history(sym)
    if not rows_raw:
        return []
    start = int(from_ts)
    end = int(to_ts)
    rows: list[dict[str, Any]] = []
    for row in rows_raw:
        try:
            ts_str = str(row.get("ts") or "")
            close = row.get("close")
            if not ts_str or close is None:
                continue
            dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            ts = int(dt.timestamp())
            if ts < start or ts > end:
                continue
            out: dict[str, Any] = {"ts": dt.isoformat(), "close": float(close)}
            raw_vol = row.get("volume")
            if raw_vol is not None:
                out["volume"] = float(raw_vol)
            rows.append(out)
        except Exception:
            continue
    rows.sort(key=lambda x: str(x.get("ts") or ""))
    return rows


def _history_from_fmp(sym: str, from_ts: int, to_ts: int) -> list[dict[str, Any]]:
    """Fetch daily OHLCV for symbols covered by the configured FMP entitlement."""
    raw = fmp.get_historical_daily(sym, limit=600)
    if not raw:
        return []
    start = int(from_ts)
    end = int(to_ts)
    rows: list[dict[str, Any]] = []
    for row in raw:
        try:
            date_str = row.get("date")
            close = row.get("close") or row.get("adjClose")
            if not date_str or close is None:
                continue
            dt = datetime.fromisoformat(date_str).replace(tzinfo=timezone.utc)
            ts_epoch = int(dt.timestamp())
            if ts_epoch < start or ts_epoch > end:
                continue
            out: dict[str, Any] = {"ts": dt.isoformat(), "close": float(close)}
            raw_vol = row.get("volume")
            if raw_vol is not None:
                out["volume"] = float(raw_vol)
            rows.append(out)
        except Exception:
            continue
    rows.sort(key=lambda x: str(x.get("ts") or ""))
    return rows


# ── Staleness threshold for stored price data (days) ───────────────────────
_STALE_DAYS = int(os.getenv("MARKET_DATA_STALE_DAYS", "3"))


_SYMBOL_ALIASES: dict[str, str] = {"GOOG": "GOOGL", "BRK.B": "BRK-B", "BF.B": "BF-B"}


def fetch_daily_history_with_source(
    symbol: str,
    *,
    lookback_days: int = 400,
    region: str | None = None,
) -> tuple[list[dict[str, Any]], str | None]:
    if lookback_days <= 0:
        return [], None
    sym = (symbol or "").strip().upper()
    if not sym:
        return [], None
    exchange = get_exchange_info(sym) if is_international(sym) else None
    if not _region_allowed(region) and not (exchange is not None and fmp_supports_symbol(sym)):
        return [], None
    region_key = _normalize_region(region)
    providers = _provider_list(region=region)
    if not providers and exchange is not None and fmp_supports_symbol(sym):
        providers = ["fmp"]
    providers_key = ",".join(providers) if providers else "none"
    key = f"{region_key}:{sym}:D:{lookback_days}:{providers_key}"
    cached = _cache_get(key)
    if cached:
        return cached.get("rows", []), cached.get("source")

    to_ts = _now_ts()
    from_ts = to_ts - int(lookback_days) * 86400
    stored_rows = _history_from_store(sym, region_key, from_ts, to_ts)

    # If no stored data under original symbol, try known alias (e.g. GOOG→GOOGL)
    alias = _SYMBOL_ALIASES.get(sym)
    if len(stored_rows) < 2 and alias:
        alias_rows = _history_from_store(alias, region_key, from_ts, to_ts)
        if len(alias_rows) > len(stored_rows):
            stored_rows = alias_rows
            sym = alias  # use alias for subsequent external provider calls

    # Check if stored data is stale (latest row older than _STALE_DAYS)
    _stored_is_stale = False
    if len(stored_rows) >= 2:
        try:
            latest_ts_str = str(stored_rows[-1].get("ts") or "")
            if latest_ts_str:
                latest_dt = datetime.fromisoformat(latest_ts_str.replace("Z", "+00:00"))
                age_days = (datetime.now(timezone.utc) - latest_dt).days
                if age_days > _STALE_DAYS:
                    _stored_is_stale = True
                    logger.info(
                        "market_data stored data stale for %s: latest=%s age=%dd threshold=%dd",
                        sym, latest_ts_str[:10], age_days, _STALE_DAYS,
                    )
        except Exception:
            pass

    if len(stored_rows) >= 2 and not _stored_is_stale:
        _cache_set(key, {"rows": stored_rows, "source": "market_price_daily"})
        return stored_rows, "market_price_daily"

    for provider in providers:
        try:
            if provider == "finnhub":
                rows = _history_from_finnhub(sym, from_ts, to_ts)
            elif provider == "polygon":
                rows = _history_from_polygon(sym, from_ts, to_ts)
            elif provider == "stooq":
                rows = _history_from_stooq(sym, from_ts, to_ts)
            elif provider == "fmp" and (exchange is None or fmp_supports_symbol(sym)):
                rows = _history_from_fmp(sym, from_ts, to_ts)
            else:
                rows = []
        except Exception as exc:
            logger.warning("market_data history fetch failed symbol=%s provider=%s err=%s", sym, provider, exc)
            rows = []
        if rows:
            _upsert_history_rows(sym, region_key, provider, rows)
            _cache_set(key, {"rows": rows, "source": provider})
            return rows, provider
    if stored_rows:
        _cache_set(key, {"rows": stored_rows, "source": "market_price_daily"})
        return stored_rows, "market_price_daily"
    logger.warning("market_data: no history found for %s (region=%s, stored=%d, providers=%s)",
                    sym, region_key, len(stored_rows), providers_key)
    return [], None


def fetch_daily_history(symbol: str, *, lookback_days: int = 400, region: str | None = None) -> list[dict[str, Any]]:
    rows, _ = fetch_daily_history_with_source(symbol, lookback_days=lookback_days, region=region)
    return rows


def _store_is_current(rows: list[dict[str, Any]], to_ts: int) -> bool:
    """The newest stored row is within _MARKET_DATA_DB_MAX_STALE_DAYS of now.
    Row counts alone let a week-old history pass as fresh."""
    newest = 0
    for row in rows or []:
        raw = row.get("ts")
        try:
            if isinstance(raw, (int, float)):
                t = int(raw)
            else:
                t = int(datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp())
        except Exception:
            continue
        newest = max(newest, t)
    return newest > 0 and (int(to_ts) - newest) <= max(1, _MARKET_DATA_DB_MAX_STALE_DAYS) * 86400


def sync_daily_history(
    symbol: str,
    *,
    lookback_days: int = 400,
    region: str | None = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "reason": "empty_symbol", "rows": 0, "source": None}

    # International symbols use stored data first and only call FMP when entitled.
    if is_international(sym):
        intl_ccy = get_currency_for_symbol(sym)
        exchange = get_exchange_info(sym)
        region_key = _normalize_region(region) if region else exchange.region_code
        stored_rows = _history_from_store(
            sym,
            region_key,
            _now_ts() - max(1, int(lookback_days or 400)) * 86400,
            _now_ts(),
        )
        if stored_rows and not force_refresh and _store_is_current(stored_rows, _now_ts()):
            return {
                "ok": True,
                "rows": len(stored_rows),
                "source": "market_price_daily",
                "from_store": True,
                "international": True,
            }
        snapshot = _snapshot_from_fmp_quote(sym, intl_ccy) if fmp_supports_symbol(sym) else None
        if snapshot:
            _upsert_history_rows(sym, region_key, "fmp", [{"ts": snapshot.asof_ts, "close": snapshot.price}])
            return {"ok": True, "rows": 1, "source": "fmp", "international": True}
        if stored_rows:
            return {
                "ok": True,
                "rows": len(stored_rows),
                "source": "market_price_daily",
                "from_store": True,
                "international": True,
            }
        reason = "fmp_not_entitled" if exchange and not fmp_supports_symbol(sym) else "fmp_fetch_failed"
        return {"ok": False, "reason": reason, "rows": 0, "source": None}

    if not _region_allowed(region):
        return {"ok": False, "reason": "region_not_allowed", "rows": 0, "source": None}
    region_key = _normalize_region(region)
    days = max(1, int(lookback_days or 400))
    to_ts = _now_ts()
    from_ts = to_ts - days * 86400

    stored_rows = _history_from_store(sym, region_key, from_ts, to_ts)
    if not force_refresh and len(stored_rows) >= max(1, _MARKET_DATA_DB_MIN_ROWS) and _store_is_current(stored_rows, to_ts):
        return {
            "ok": True,
            "rows": len(stored_rows),
            "source": "market_price_daily",
            "from_store": True,
        }

    providers = _provider_list(region=region)
    for provider in providers:
        try:
            if provider == "finnhub":
                rows = _history_from_finnhub(sym, from_ts, to_ts)
            elif provider == "polygon":
                rows = _history_from_polygon(sym, from_ts, to_ts)
            elif provider == "stooq":
                rows = _history_from_stooq(sym, from_ts, to_ts)
            elif provider == "fmp":
                rows = _history_from_fmp(sym, from_ts, to_ts)
            else:
                rows = []
        except Exception as exc:
            logger.warning("market_data sync history fetch failed symbol=%s provider=%s err=%s", sym, provider, exc)
            rows = []
        if rows:
            _upsert_history_rows(sym, region_key, provider, rows)
            return {"ok": True, "rows": len(rows), "source": provider, "from_store": False}

    if stored_rows:
        return {
            "ok": True,
            "rows": len(stored_rows),
            "source": "market_price_daily",
            "from_store": True,
        }
    return {"ok": False, "reason": "no_history", "rows": 0, "source": None}


def compute_price_signals(history: list[dict[str, Any]]) -> dict[str, Any]:
    if not history:
        return {"available": False}
    closes = [r.get("close") for r in history if isinstance(r, dict) and r.get("close") is not None]
    volumes = [r.get("volume") for r in history if isinstance(r, dict) and r.get("close") is not None]
    if len(closes) < 5:
        return {"available": False}

    latest = closes[-1]
    one_month = closes[-21] if len(closes) >= 21 else None
    three_month = closes[-63] if len(closes) >= 63 else None
    six_month = closes[-126] if len(closes) >= 126 else None
    twelve_month = closes[-252] if len(closes) >= 252 else None
    high_52w = max(closes[-252:]) if len(closes) >= 252 else max(closes)
    low_52w = min(closes[-252:]) if len(closes) >= 252 else min(closes)

    def pct(a: float | None, b: float | None) -> float | None:
        if a is None or b is None or b == 0:
            return None
        return (a / b) - 1.0

    mom_1m = pct(latest, one_month)
    mom_3m = pct(latest, three_month)
    mom_6m = pct(latest, six_month)
    mom_12m = pct(latest, twelve_month)
    drawdown_52w = pct(latest, high_52w)

    # RSI(14) — Wilder's smoothed RSI
    def _rsi14(c: list[float]) -> float | None:
        if len(c) < 15:
            return None
        deltas = [c[i] - c[i - 1] for i in range(1, len(c))]
        last14 = deltas[-14:]
        avg_gain = sum(max(d, 0.0) for d in last14) / 14.0
        avg_loss = sum(-min(d, 0.0) for d in last14) / 14.0
        if avg_loss == 0:
            return 100.0
        return round(100.0 - 100.0 / (1.0 + avg_gain / avg_loss), 1)

    rsi_14 = _rsi14(closes)
    rsi_signal = "neutral"
    if rsi_14 is not None:
        if rsi_14 < 30:
            rsi_signal = "oversold"
        elif rsi_14 > 70:
            rsi_signal = "overbought"

    # 50/200 day moving average crossover
    ma50 = (sum(closes[-50:]) / 50.0) if len(closes) >= 50 else None
    ma200 = (sum(closes[-200:]) / 200.0) if len(closes) >= 200 else None
    if ma50 is not None and ma200 is not None:
        ma_cross = ("golden_cross" if ma50 > ma200 * 1.01
                    else "death_cross" if ma50 < ma200 * 0.99
                    else "neutral")
    else:
        ma_cross = "neutral"

    # Days since last MA cross (look back up to 120 days)
    ma_cross_days: int | None = None
    if len(closes) >= 200 and ma50 is not None and ma200 is not None:
        for i in range(1, min(120, len(closes) - 200)):
            prev_ma50 = sum(closes[-(50 + i):-(i)]) / 50.0 if len(closes) >= 50 + i else None
            prev_ma200 = sum(closes[-(200 + i):-(i)]) / 200.0 if len(closes) >= 200 + i else None
            if prev_ma50 is not None and prev_ma200 is not None:
                cur_above = ma50 > ma200
                prev_above = prev_ma50 > prev_ma200
                if cur_above != prev_above:
                    ma_cross_days = i
                    break

    # Mean reversion z-score: (price - SMA50) / std_20d
    mean_reversion_z: float | None = None
    if ma50 is not None and len(closes) >= 20:
        recent = closes[-20:]
        mean_r = sum(recent) / len(recent)
        std_20d = (sum((c - mean_r) ** 2 for c in recent) / len(recent)) ** 0.5
        if std_20d > 0:
            mean_reversion_z = round((latest - ma50) / std_20d, 2)

    # Volume analysis: current volume vs 20-day average
    volume_ratio_20d: float | None = None
    volume_signal = "normal"
    valid_volumes = [v for v in volumes if v is not None and v > 0]
    if len(valid_volumes) >= 20:
        avg_vol_20d = sum(valid_volumes[-20:]) / 20.0
        current_vol = valid_volumes[-1] if valid_volumes else None
        if current_vol and avg_vol_20d > 0:
            volume_ratio_20d = round(current_vol / avg_vol_20d, 2)
            if volume_ratio_20d > 2.0:
                # High volume + price up = accumulation, price down = distribution
                if mom_1m is not None and mom_1m > 0:
                    volume_signal = "unusual_accumulation"
                else:
                    volume_signal = "unusual_distribution"

    # Annualised volatility + beta proxy (vs. market assumed vol of ~16%)
    beta: float | None = None
    ann_vol: float | None = None
    if len(closes) >= 63:
        rets = [closes[i] / closes[i - 1] - 1.0 for i in range(max(1, len(closes) - 252), len(closes))]
        if len(rets) >= 20:
            mean_r = sum(rets) / len(rets)
            variance = sum((r - mean_r) ** 2 for r in rets) / len(rets)
            ann_vol = round((variance ** 0.5) * (252 ** 0.5), 4)
            market_vol = 0.16
            beta = round(min(ann_vol / market_vol, 4.0), 2) if market_vol > 0 else None

    # VaR(95%) and CVaR(95%) — 1-day, historical simulation
    var_95_1d: float | None = None
    cvar_95_1d: float | None = None
    if len(closes) >= 63:
        rets = [closes[i] / closes[i - 1] - 1.0 for i in range(max(1, len(closes) - 252), len(closes))]
        if len(rets) >= 30:
            sorted_rets = sorted(rets)
            idx_5pct = max(0, int(len(sorted_rets) * 0.05) - 1)
            var_95_1d = round(-sorted_rets[idx_5pct], 4)
            tail = sorted_rets[:idx_5pct + 1]
            cvar_95_1d = round(-sum(tail) / len(tail), 4) if tail else var_95_1d

    # Downside/upside capture ratio (approximate: fraction of down/up days)
    downside_capture: float | None = None
    upside_capture: float | None = None
    if len(closes) >= 126:
        rets = [closes[i] / closes[i - 1] - 1.0 for i in range(max(1, len(closes) - 252), len(closes))]
        if len(rets) >= 60:
            up_rets = [r for r in rets if r > 0]
            down_rets = [r for r in rets if r < 0]
            # Compare avg magnitude of stock's up/down moves to market assumption (~0.6% daily)
            mkt_avg_daily = 0.006
            if up_rets:
                upside_capture = round((sum(up_rets) / len(up_rets)) / mkt_avg_daily, 2)
            if down_rets:
                downside_capture = round((sum(down_rets) / len(down_rets)) / (-mkt_avg_daily), 2)

    # Tail risk: % of days with moves > 2 standard deviations
    tail_risk_pct: float | None = None
    if len(closes) >= 63:
        rets = [closes[i] / closes[i - 1] - 1.0 for i in range(max(1, len(closes) - 252), len(closes))]
        if len(rets) >= 30:
            mean_r = sum(rets) / len(rets)
            std_r = (sum((r - mean_r) ** 2 for r in rets) / len(rets)) ** 0.5
            if std_r > 0:
                tail_days = sum(1 for r in rets if abs(r - mean_r) > 2 * std_r)
                tail_risk_pct = round(tail_days / len(rets), 4)

    # --- Advanced technicals (Phase 3A) ---

    # MACD(12,26,9)
    macd_line: float | None = None
    macd_signal_line: float | None = None
    macd_histogram: float | None = None
    macd_signal_str: str | None = None
    if len(closes) >= 35:
        def _ema(data: list[float], span: int) -> list[float]:
            k = 2.0 / (span + 1)
            out = [data[0]]
            for i in range(1, len(data)):
                out.append(data[i] * k + out[-1] * (1 - k))
            return out

        ema12 = _ema(closes, 12)
        ema26 = _ema(closes, 26)
        macd_series = [ema12[i] - ema26[i] for i in range(len(closes))]
        signal_series = _ema(macd_series[25:], 9)  # signal from index 25 onward

        if signal_series:
            macd_line = round(macd_series[-1], 4)
            macd_signal_line = round(signal_series[-1], 4)
            macd_histogram = round(macd_line - macd_signal_line, 4)
            if len(signal_series) >= 2:
                prev_hist = macd_series[-2] - signal_series[-2]
                if prev_hist <= 0 < macd_histogram:
                    macd_signal_str = "bullish_cross"
                elif prev_hist >= 0 > macd_histogram:
                    macd_signal_str = "bearish_cross"
                else:
                    macd_signal_str = "bullish" if macd_histogram > 0 else "bearish"

    # Bollinger Bands(20,2)
    bb_upper: float | None = None
    bb_lower: float | None = None
    bb_pct_b: float | None = None
    bb_squeeze: bool | None = None
    if len(closes) >= 20:
        sma20 = sum(closes[-20:]) / 20.0
        std20 = (sum((c - sma20) ** 2 for c in closes[-20:]) / 20.0) ** 0.5
        bb_upper = round(sma20 + 2 * std20, 2)
        bb_lower = round(sma20 - 2 * std20, 2)
        bw = bb_upper - bb_lower
        if bw > 0:
            bb_pct_b = round((latest - bb_lower) / bw, 3)
        # Squeeze: bandwidth < 20th percentile of last 120 days
        if len(closes) >= 120:
            bandwidths = []
            for j in range(120):
                idx = len(closes) - 120 + j
                if idx >= 20:
                    _s = closes[idx - 20:idx]
                    _m = sum(_s) / 20.0
                    _sd = (sum((c - _m) ** 2 for c in _s) / 20.0) ** 0.5
                    bandwidths.append(4 * _sd / _m if _m > 0 else 0)
            if bandwidths:
                cur_bw = bw / sma20 if sma20 > 0 else 0
                sorted_bw = sorted(bandwidths)
                pctl_20 = sorted_bw[max(0, int(len(sorted_bw) * 0.2))]
                bb_squeeze = cur_bw < pctl_20

    # OBV (On-Balance Volume)
    obv_trend: str | None = None
    obv_divergence: bool | None = None
    if len(closes) >= 20 and len(valid_volumes) >= 20:
        obv = [0.0]
        for i in range(1, len(closes)):
            vol = volumes[i] if i < len(volumes) and volumes[i] else 0
            if closes[i] > closes[i - 1]:
                obv.append(obv[-1] + vol)
            elif closes[i] < closes[i - 1]:
                obv.append(obv[-1] - vol)
            else:
                obv.append(obv[-1])
        obv_20ago = obv[-20] if len(obv) >= 20 else obv[0]
        if obv[-1] > obv_20ago * 1.01:
            obv_trend = "rising"
        elif obv[-1] < obv_20ago * 0.99:
            obv_trend = "falling"
        else:
            obv_trend = "flat"
        # Volume-price divergence
        if mom_3m is not None:
            if mom_3m > 0.05 and obv_trend == "falling":
                obv_divergence = True
            elif mom_3m < -0.05 and obv_trend == "rising":
                obv_divergence = True
            else:
                obv_divergence = False

    # Per-bar aligned OHLC triples — bars missing high/low/close are skipped
    # TOGETHER. Filtering highs/lows independently of closes (the prior code)
    # misaligned the arrays on production history where only recent rows carry
    # OHLC, so the rolling windows below ran off the end and raised max([]).
    ohlc_bars = [
        (r["high"], r["low"], r["close"])
        for r in history
        if isinstance(r, dict)
        and r.get("high") is not None
        and r.get("low") is not None
        and r.get("close") is not None
    ]

    # Volume climax: volume > 3x 20d avg AND reversal candle
    volume_climax: str | None = None
    if len(valid_volumes) >= 20 and ohlc_bars:
        avg_vol = sum(valid_volumes[-20:]) / 20.0
        cur_vol = valid_volumes[-1] if valid_volumes else 0
        if avg_vol > 0 and cur_vol > 3 * avg_vol:
            h, l, c = ohlc_bars[-1]
            rng = h - l if h > l else 1.0
            close_pos = (c - l) / rng
            if close_pos < 0.25:
                volume_climax = "climax_bottom"
            elif close_pos > 0.75:
                volume_climax = "climax_top"

    # Stochastic(14,3) — over the aligned OHLC series.
    stoch_k: float | None = None
    stoch_d: float | None = None
    stoch_signal: str | None = None
    if len(ohlc_bars) >= 14:
        highs_a = [b[0] for b in ohlc_bars]
        lows_a = [b[1] for b in ohlc_bars]
        closes_a = [b[2] for b in ohlc_bars]
        k_values = []
        for i in range(14, len(ohlc_bars) + 1):
            h14 = max(highs_a[i - 14:i])
            l14 = min(lows_a[i - 14:i])
            rng = h14 - l14
            k_values.append((closes_a[i - 1] - l14) / rng * 100 if rng > 0 else 50.0)
        if k_values:
            stoch_k = round(k_values[-1], 1)
            if len(k_values) >= 3:
                stoch_d = round(sum(k_values[-3:]) / 3, 1)
            stoch_signal = (
                "overbought" if stoch_k > 80
                else "oversold" if stoch_k < 20
                else "neutral"
            )

    # Pivot support/resistance (classic: P=(H+L+C)/3) — latest full-OHLC bar.
    pivot: float | None = None
    pivot_s1: float | None = None
    pivot_r1: float | None = None
    if ohlc_bars:
        h_prev, l_prev, c_prev = ohlc_bars[-1]
        pivot = round((h_prev + l_prev + c_prev) / 3, 2)
        pivot_s1 = round(2 * pivot - h_prev, 2)
        pivot_r1 = round(2 * pivot - l_prev, 2)

    return {
        "available": True,
        "price_momentum_1m": mom_1m,
        "price_momentum_3m": mom_3m,
        "price_momentum_6m": mom_6m,
        "price_momentum_12m": mom_12m,
        "drawdown_from_52w_high": drawdown_52w,
        "high_52w": high_52w,
        "low_52w": low_52w,
        "beta": beta,
        "ann_vol": ann_vol,
        "rsi_14": rsi_14,
        "rsi_signal": rsi_signal,
        "ma50": ma50,
        "ma200": ma200,
        "ma_cross": ma_cross,
        "ma_cross_days": ma_cross_days,
        "mean_reversion_z": mean_reversion_z,
        "volume_ratio_20d": volume_ratio_20d,
        "volume_signal": volume_signal,
        "var_95_1d": var_95_1d,
        "cvar_95_1d": cvar_95_1d,
        "downside_capture": downside_capture,
        "upside_capture": upside_capture,
        "tail_risk_pct": tail_risk_pct,
        # Phase 3A — advanced technicals
        "macd_line": macd_line,
        "macd_signal": macd_signal_line,
        "macd_histogram": macd_histogram,
        "macd_signal_str": macd_signal_str,
        "bb_upper": bb_upper,
        "bb_lower": bb_lower,
        "bb_pct_b": bb_pct_b,
        "bb_squeeze": bb_squeeze,
        "obv_trend": obv_trend,
        "obv_divergence": obv_divergence,
        "volume_climax": volume_climax,
        "stoch_k": stoch_k,
        "stoch_d": stoch_d,
        "stoch_signal": stoch_signal,
        "pivot": pivot,
        "pivot_s1": pivot_s1,
        "pivot_r1": pivot_r1,
    }


def price_is_stale(asof_ts: str | None, *, stale_hours: int = 48) -> bool:
    if not asof_ts:
        return True
    try:
        asof = datetime.fromisoformat(asof_ts.replace("Z", "+00:00"))
    except Exception:
        return True
    age = datetime.now(timezone.utc) - asof
    return age.total_seconds() > float(stale_hours) * 3600.0


def fetch_options_flow_signal(symbol: str, *, region: str | None = None) -> dict[str, Any] | None:
    """Unusual options activity signal via Polygon.io options chain snapshot.

    Scans near-term contracts (≤90 days to expiry) for unusual flow: contracts where
    today's volume is ≥3× open interest (or ≥10 000 contracts absolute). Sums the
    dollar premium for unusual calls vs puts. Returns a directional label:
      - "bullish_flow"  — unusual call premium dominates (call/put ≥ 1.5×)
      - "bearish_flow"  — unusual put premium dominates (put/call ≥ 1.5×)
      - "neutral"       — mixed or below $500K total unusual flow

    US-only (Polygon options coverage). Returns None on missing API key or errors.
    """
    reg = _normalize_region(region)
    if reg not in ("us", ""):
        return None
    sym = (symbol or "").strip().upper()
    if not sym:
        return None

    now = time.time()
    cached = _OPTIONS_FLOW_CACHE.get(sym)
    if cached and (now - cached.get("_ts", 0)) < _OPTIONS_FLOW_TTL_SECONDS:
        return {k: v for k, v in cached.items() if k != "_ts"} or None

    try:
        contracts = polygon.get_options_snapshot(sym, limit=250, expiry_within_days=90)
        if not contracts:
            return None

        call_unusual_prem = 0.0
        put_unusual_prem = 0.0
        call_vol_total = 0
        put_vol_total = 0
        unusual_count = 0

        for c in contracts:
            details = c.get("details") or {}
            contract_type = str(details.get("contract_type") or "").lower()
            if contract_type not in ("call", "put"):
                continue
            day = c.get("day") or {}
            volume = int(day.get("volume") or 0)
            vwap = float(day.get("vwap") or 0.0)
            oi = int(c.get("open_interest") or 0)
            if volume == 0:
                continue

            if contract_type == "call":
                call_vol_total += volume
            else:
                put_vol_total += volume

            # Unusual: vol ≥ 3× OI, or absolute vol ≥ 10 000 contracts
            if not ((oi > 0 and volume >= oi * 3) or volume >= 10_000):
                continue

            premium = volume * vwap * 100.0  # dollars (100 shares/contract)
            unusual_count += 1
            if contract_type == "call":
                call_unusual_prem += premium
            else:
                put_unusual_prem += premium

        total_unusual_prem = call_unusual_prem + put_unusual_prem
        MIN_FLOW_USD = 500_000.0

        if total_unusual_prem < MIN_FLOW_USD:
            label, confidence = "neutral", 0.40
        elif call_unusual_prem >= put_unusual_prem * 1.5:
            label, confidence = "bullish_flow", 0.70
        elif put_unusual_prem >= call_unusual_prem * 1.5:
            label, confidence = "bearish_flow", 0.70
        else:
            label, confidence = "neutral", 0.45

        # Strengthen confidence when the ratio is very lopsided
        if total_unusual_prem >= MIN_FLOW_USD:
            denom = min(call_unusual_prem, put_unusual_prem) + 1.0
            ratio = max(call_unusual_prem, put_unusual_prem) / denom
            if ratio >= 5.0:
                confidence = min(confidence + 0.10, 0.85)

        pc_ratio = round(put_vol_total / call_vol_total, 2) if call_vol_total > 0 else None
        result: dict[str, Any] = {
            "label": label,
            "confidence": round(confidence, 2),
            "call_unusual_prem_usd": round(call_unusual_prem),
            "put_unusual_prem_usd": round(put_unusual_prem),
            "unusual_contract_count": unusual_count,
            "put_call_volume_ratio": pc_ratio,
        }
        _OPTIONS_FLOW_CACHE[sym] = {**result, "_ts": now}
        return result
    except Exception:
        return None


def fetch_news_sentiment_signal(symbol: str, *, region: str | None = None) -> dict[str, Any] | None:
    """News sentiment signal from Polygon.io news articles (last 14 days).

    Aggregates the per-ticker sentiment in each article's `insights` field.
    Scores are decay-weighted so fresher articles count more (half-life ~4 days).
    Returns a directional label:
      - "positive_news"  — weighted positive sentiment dominates
      - "negative_news"  — weighted negative sentiment dominates
      - "neutral"        — mixed or fewer than 3 articles with sentiment

    US-only (Polygon news coverage). Returns None on missing API key or errors.
    """
    reg = _normalize_region(region)
    if reg not in ("us", ""):
        return None
    sym = (symbol or "").strip().upper()
    if not sym:
        return None

    now = time.time()
    cached = _NEWS_SENTIMENT_CACHE.get(sym)
    if cached and (now - cached.get("_ts", 0)) < _NEWS_SENTIMENT_TTL_SECONDS:
        return {k: v for k, v in cached.items() if k != "_ts"} or None

    try:
        articles = polygon.get_ticker_news(sym, limit=50, lookback_days=14)
        if not articles:
            return None

        pos_score = 0.0
        neg_score = 0.0
        articles_with_sentiment = 0

        for article in articles:
            # Decay weight: articles published closer to today count more
            pub_str = str(article.get("published_utc") or "")
            weight = 1.0
            if pub_str:
                try:
                    pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                    age_days = (datetime.now(timezone.utc) - pub_dt).total_seconds() / 86400.0
                    weight = max(0.1, 2 ** (-age_days / 4.0))  # half-life 4 days
                except Exception:
                    weight = 1.0

            insights = article.get("insights") or []
            for insight in insights:
                if not isinstance(insight, dict):
                    continue
                if str(insight.get("ticker") or "").upper() != sym:
                    continue
                sentiment = str(insight.get("sentiment") or "").lower()
                if sentiment == "positive":
                    pos_score += weight
                    articles_with_sentiment += 1
                elif sentiment == "negative":
                    neg_score += weight
                    articles_with_sentiment += 1
                # neutral — neither direction, skip

        if articles_with_sentiment < 3:
            label, confidence = "neutral", 0.35
        else:
            total = pos_score + neg_score + 0.001
            pos_ratio = pos_score / total
            if pos_ratio >= 0.65:
                label = "positive_news"
                confidence = min(0.50 + pos_ratio * 0.30, 0.75)
            elif pos_ratio <= 0.35:
                label = "negative_news"
                confidence = min(0.50 + (1 - pos_ratio) * 0.30, 0.75)
            else:
                label, confidence = "neutral", 0.40

        result: dict[str, Any] = {
            "label": label,
            "confidence": round(confidence, 2),
            "pos_score": round(pos_score, 2),
            "neg_score": round(neg_score, 2),
            "articles_with_sentiment": articles_with_sentiment,
            "total_articles": len(articles),
        }
        _NEWS_SENTIMENT_CACHE[sym] = {**result, "_ts": now}
        return result
    except Exception:
        return None
