"""
track_record_engine — Phase 7.37 hit-rate aggregation.

Surfaces honest accuracy metrics for Dawo's directional research views
(POSITIVE / NEUTRAL / NEGATIVE) over user-readable horizons. Reads
the existing `analyst_predictions` table populated by `record_prediction`
+ `_fill_actual_prices` (weekly cron). Pure aggregation; no LLM cost.

Hit definitions are EXPLICIT and match the public methodology box on
/track-record. Changing them ships a copy update on the page too.

Schema refresher (analyst_predictions):
  id, symbol, region, run_ts, predicted_target, predicted_view,
  methodology_used (json), conviction, sector,
  actual_price_3m / 6m / 12m, error_3m / 6m / 12m, created_at

Note: no `entry_price` column. We join `market_price_daily.close` at
`run_ts` to derive the entry price for return calculation.
"""
from __future__ import annotations

import logging
import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


# ── Hit thresholds (mirror the public methodology box on /track-record) ─

# A POSITIVE call "hits" when the stock is up by at least this much over
# the horizon. 5% beats noise; below that is effectively flat.
POSITIVE_THRESHOLD = 0.05

# A NEGATIVE call "hits" when the stock is down by at least this much.
NEGATIVE_THRESHOLD = -0.05

# A NEUTRAL ("fairly valued") call "hits" when the stock stays inside
# this symmetric band over the horizon. The prediction is "range-bound";
# anything outside is the call being wrong directionally.
NEUTRAL_BAND_LOW = -0.10
NEUTRAL_BAND_HIGH = 0.10


# Map horizon keyword to (column suffix, calendar-day offset for cutoff).
_HORIZONS: dict[str, tuple[str, int]] = {
    "3mo": ("3m", 90),
    "6mo": ("6m", 180),
    "12mo": ("12m", 365),
}

# Minimum days back the `since` filter is allowed to crop. A 30-day
# window can be cherry-picked; 12 months can't. Server-enforced.
MIN_SINCE_DAYS = 365


@dataclass(frozen=True)
class _Pred:
    """Single prediction row joined with entry + actual price."""
    symbol: str
    sector: str | None
    run_ts: datetime
    predicted_view: str
    predicted_target: float | None
    conviction: int | None
    entry_price: float | None
    actual_price: float | None
    sp_entry_price: float | None
    sp_actual_price: float | None

    @property
    def return_pct(self) -> float | None:
        if self.entry_price is None or self.actual_price is None:
            return None
        if self.entry_price <= 0:
            return None
        return (self.actual_price - self.entry_price) / self.entry_price

    @property
    def sp_return_pct(self) -> float | None:
        if self.sp_entry_price is None or self.sp_actual_price is None:
            return None
        if self.sp_entry_price <= 0:
            return None
        return (self.sp_actual_price - self.sp_entry_price) / self.sp_entry_price

    @property
    def reached_target(self) -> bool | None:
        """Stronger 'magnitude correctness' check: did the stock actually
        reach the published target_base over the horizon? Reported
        alongside the directional check as a stretch metric."""
        if self.predicted_target is None or self.actual_price is None:
            return None
        if self.predicted_view == "POSITIVE":
            return self.actual_price >= self.predicted_target
        if self.predicted_view == "NEGATIVE":
            return self.actual_price <= self.predicted_target
        # For NEUTRAL we don't apply a magnitude check.
        return None


def _is_hit(pred: _Pred) -> bool | None:
    """Directional hit: matches the published methodology thresholds."""
    r = pred.return_pct
    if r is None:
        return None
    view = (pred.predicted_view or "").upper()
    if view == "POSITIVE":
        return r >= POSITIVE_THRESHOLD
    if view == "NEGATIVE":
        return r <= NEGATIVE_THRESHOLD
    if view == "NEUTRAL":
        return NEUTRAL_BAND_LOW <= r <= NEUTRAL_BAND_HIGH
    return None


def _safe_median(xs: list[float]) -> float | None:
    if not xs:
        return None
    try:
        return float(statistics.median(xs))
    except statistics.StatisticsError:
        return None


def _bucket_summary(preds: list[_Pred]) -> dict[str, Any]:
    """Aggregate stats for a list of predictions (one bucket — POSITIVE,
    NEUTRAL, NEGATIVE, or a conviction / sector slice)."""
    out: dict[str, Any] = {
        "count": len(preds),
        "evaluated": 0,
        "hit_rate": None,
        "median_return": None,
        "median_sp_return": None,
        "beat_sp_rate": None,
        "reached_target_rate": None,
    }
    hits = 0
    evaluated = 0
    returns: list[float] = []
    sp_returns: list[float] = []
    beat_sp = 0
    beat_sp_evaluated = 0
    reached = 0
    reached_evaluated = 0
    for p in preds:
        h = _is_hit(p)
        if h is None:
            continue
        evaluated += 1
        if h:
            hits += 1
        r = p.return_pct
        if r is not None:
            returns.append(r)
        spr = p.sp_return_pct
        if spr is not None:
            sp_returns.append(spr)
        if r is not None and spr is not None:
            beat_sp_evaluated += 1
            if r > spr:
                beat_sp += 1
        rt = p.reached_target
        if rt is not None:
            reached_evaluated += 1
            if rt:
                reached += 1
    out["evaluated"] = evaluated
    if evaluated > 0:
        out["hit_rate"] = round(hits / evaluated, 3)
    out["median_return"] = _safe_median(returns)
    out["median_sp_return"] = _safe_median(sp_returns)
    if beat_sp_evaluated > 0:
        out["beat_sp_rate"] = round(beat_sp / beat_sp_evaluated, 3)
    if reached_evaluated > 0:
        out["reached_target_rate"] = round(reached / reached_evaluated, 3)
    # Round medians to 4 decimals for transport.
    if out["median_return"] is not None:
        out["median_return"] = round(out["median_return"], 4)
    if out["median_sp_return"] is not None:
        out["median_sp_return"] = round(out["median_sp_return"], 4)
    return out


def _calendar_offset_for(horizon: str) -> int:
    """Return the calendar-day offset for a given horizon keyword."""
    return _HORIZONS.get(horizon, ("12m", 365))[1]


def _column_for(horizon: str) -> str:
    """Return the actual_price column suffix for a given horizon."""
    return _HORIZONS.get(horizon, ("12m", 365))[0]


def _coerce_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        # Tolerate the ISO-Z suffix and naive ISOs alike.
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    d = datetime.strptime(s[:19], fmt)
                    return d.replace(tzinfo=timezone.utc)
                except ValueError:
                    continue
    return None


def _fetch_predictions(
    conn,
    horizon: str,
    since_iso: str,
    region: str,
) -> list[_Pred]:
    """Fetch evaluable predictions with entry + actual + S&P benchmark prices.

    Performs three lookups per row:
      1. entry_price = market_price_daily.close where (symbol, ts ≈ run_ts)
      2. actual_price = the column already filled by the calibration job
      3. SP500 entry+exit prices via the same logic on a benchmark symbol
    """
    col_actual = f"actual_price_{_column_for(horizon)}"
    is_sqlite = conn.engine.dialect.name == "sqlite"

    # Prefer Polygon's adj-close in the DB; falls back to FMP/Finnhub
    # (whichever provider populated the row).
    if is_sqlite:
        query = f"""
            SELECT
                p.symbol, p.sector, p.run_ts, p.predicted_view,
                p.predicted_target, p.conviction,
                p.{col_actual} AS actual_price,
                (
                  SELECT close FROM market_price_daily
                  WHERE symbol = p.symbol AND region = p.region
                    AND ts >= p.run_ts
                  ORDER BY ts ASC LIMIT 1
                ) AS entry_price,
                (
                  SELECT close FROM market_price_daily
                  WHERE symbol = 'SPY' AND region = 'us'
                    AND ts >= p.run_ts
                  ORDER BY ts ASC LIMIT 1
                ) AS sp_entry_price,
                (
                  SELECT close FROM market_price_daily
                  WHERE symbol = 'SPY' AND region = 'us'
                    AND date(ts) <= date(p.run_ts, '+' || :cal_days || ' days')
                  ORDER BY ts DESC LIMIT 1
                ) AS sp_actual_price
            FROM analyst_predictions p
            WHERE p.region = :reg
              AND p.run_ts >= :since
              AND p.{col_actual} IS NOT NULL
              AND p.predicted_view IN ('POSITIVE','NEUTRAL','NEGATIVE')
            ORDER BY p.run_ts DESC
            LIMIT 5000
        """
    else:
        # Postgres: use make_interval(days => N) — the bind-param + ::int
        # cast in an interval-string-concat form ("(:cal_days::int || ' days')")
        # confuses the SQLAlchemy text parser ("syntax error at or near :").
        # make_interval takes the int directly and is unambiguous.
        query = f"""
            SELECT
                p.symbol, p.sector, p.run_ts, p.predicted_view,
                p.predicted_target, p.conviction,
                p.{col_actual} AS actual_price,
                (
                  SELECT close FROM market_price_daily
                  WHERE symbol = p.symbol AND region = p.region
                    AND ts >= p.run_ts
                  ORDER BY ts ASC LIMIT 1
                ) AS entry_price,
                (
                  SELECT close FROM market_price_daily
                  WHERE symbol = 'SPY' AND region = 'us'
                    AND ts >= p.run_ts
                  ORDER BY ts ASC LIMIT 1
                ) AS sp_entry_price,
                (
                  SELECT close FROM market_price_daily
                  WHERE symbol = 'SPY' AND region = 'us'
                    AND ts <= (p.run_ts + make_interval(days => :cal_days))
                  ORDER BY ts DESC LIMIT 1
                ) AS sp_actual_price
            FROM analyst_predictions p
            WHERE p.region = :reg
              AND p.run_ts >= :since
              AND p.{col_actual} IS NOT NULL
              AND p.predicted_view IN ('POSITIVE','NEUTRAL','NEGATIVE')
            ORDER BY p.run_ts DESC
            LIMIT 5000
        """

    rows = conn.execute(
        text(query),
        {"reg": region, "since": since_iso, "cal_days": _calendar_offset_for(horizon)},
    ).mappings().all()

    out: list[_Pred] = []
    for r in rows:
        ts = _coerce_dt(r["run_ts"])
        if ts is None:
            continue
        out.append(_Pred(
            symbol=r["symbol"],
            sector=r.get("sector"),
            run_ts=ts,
            predicted_view=str(r["predicted_view"] or "").upper(),
            predicted_target=float(r["predicted_target"]) if r["predicted_target"] is not None else None,
            conviction=int(r["conviction"]) if r["conviction"] is not None else None,
            entry_price=float(r["entry_price"]) if r["entry_price"] is not None else None,
            actual_price=float(r["actual_price"]) if r["actual_price"] is not None else None,
            sp_entry_price=float(r["sp_entry_price"]) if r["sp_entry_price"] is not None else None,
            sp_actual_price=float(r["sp_actual_price"]) if r["sp_actual_price"] is not None else None,
        ))
    return out


def _conviction_bucket(c: int | None) -> str:
    if c is None:
        return "unknown"
    if c >= 75:
        return ">=75"
    if c >= 60:
        return "60-74"
    return "<60"


def _best_worst(preds: list[_Pred], k: int = 5) -> tuple[list[dict], list[dict]]:
    """Return (best, worst) call lists. Best = highest *signed* return for
    a POSITIVE call, lowest for NEGATIVE; worst = the inverse."""
    scored: list[tuple[float, _Pred]] = []
    for p in preds:
        r = p.return_pct
        if r is None or _is_hit(p) is None:
            continue
        # Score by "how right we were" — positive for hits, negative for misses.
        if p.predicted_view == "POSITIVE":
            scored.append((r, p))
        elif p.predicted_view == "NEGATIVE":
            scored.append((-r, p))
        else:  # NEUTRAL
            # For NEUTRAL, "right" means small absolute return.
            scored.append((-abs(r), p))
    scored.sort(key=lambda x: -x[0])
    best = [_to_call_dict(p) for _, p in scored[:k]]
    worst = [_to_call_dict(p) for _, p in scored[-k:][::-1]]
    return best, worst


def _to_call_dict(p: _Pred) -> dict[str, Any]:
    return {
        "symbol": p.symbol,
        "sector": p.sector,
        "run_ts": p.run_ts.isoformat(),
        "predicted_view": p.predicted_view,
        "predicted_target": p.predicted_target,
        "conviction": p.conviction,
        "entry_price": p.entry_price,
        "actual_price": p.actual_price,
        "return_pct": p.return_pct,
        "sp_return_pct": p.sp_return_pct,
        "hit": _is_hit(p),
    }


def compute_track_record(
    horizon: str = "12mo",
    since_days: int | None = None,
    region: str = "us",
) -> dict[str, Any]:
    """Public entry point. Returns the full track-record summary shape
    consumed by /track-record/summary."""
    from ..db import get_engine

    if horizon not in _HORIZONS:
        horizon = "12mo"

    # Server-enforced minimum window — prevents cherry-picking a 30-day
    # window that flatters the numbers. Public users always see ≥12mo.
    days = max(int(since_days or MIN_SINCE_DAYS), MIN_SINCE_DAYS)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days))
    since_iso = cutoff.isoformat()

    eng = get_engine()
    with eng.connect() as conn:
        preds = _fetch_predictions(conn, horizon, since_iso, region)

    by_view: dict[str, dict[str, Any]] = {}
    for view in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
        by_view[view] = _bucket_summary([p for p in preds if p.predicted_view == view])

    # Conviction breakdown — same metrics, sliced by conviction band.
    by_conviction: dict[str, dict[str, Any]] = {}
    for label in (">=75", "60-74", "<60", "unknown"):
        slice_ = [p for p in preds if _conviction_bucket(p.conviction) == label]
        if slice_:
            by_conviction[label] = _bucket_summary(slice_)

    # Sector breakdown — only sectors with ≥5 evaluable preds (avoid
    # noisy 1-prediction "100% hit rate" buckets).
    sectors: dict[str, list[_Pred]] = {}
    for p in preds:
        s = (p.sector or "Unknown").strip() or "Unknown"
        sectors.setdefault(s, []).append(p)
    by_sector: dict[str, dict[str, Any]] = {}
    for s, slice_ in sectors.items():
        if len([p for p in slice_ if _is_hit(p) is not None]) < 5:
            continue
        by_sector[s] = _bucket_summary(slice_)

    best_calls, worst_calls = _best_worst(preds)

    # Top-line — across ALL buckets.
    overall = _bucket_summary(preds)

    return {
        "horizon": horizon,
        "since_iso": since_iso,
        "since_days": days,
        "as_of": datetime.now(timezone.utc).isoformat(),
        "predictions_total": len(preds),
        "predictions_evaluated": overall["evaluated"],
        "overall": overall,
        "by_view": by_view,
        "by_conviction": by_conviction,
        "by_sector": by_sector,
        "best_calls": best_calls,
        "worst_calls": worst_calls,
        "thresholds": {
            "positive_min_return": POSITIVE_THRESHOLD,
            "negative_max_return": NEGATIVE_THRESHOLD,
            "neutral_band": [NEUTRAL_BAND_LOW, NEUTRAL_BAND_HIGH],
            "min_since_days": MIN_SINCE_DAYS,
        },
    }


def compute_symbol_track_record(
    symbol: str,
    horizon: str = "12mo",
    region: str = "us",
    since_days: int = 730,
) -> dict | None:
    """Per-symbol track record for the verdict trust line (M2.3).

    Reuses the same evaluable-prediction fetch + hit logic as the aggregate
    summary, post-filtered to one symbol. Returns None (not an empty shape)
    when there are no EVALUATED predictions yet, so the caller can render an
    honest "building track record" state rather than a fake hit-rate.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    if horizon not in _HORIZONS:
        horizon = "12mo"
    days = max(int(since_days or MIN_SINCE_DAYS), MIN_SINCE_DAYS)
    since_iso = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    try:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            preds = _fetch_predictions(conn, horizon, since_iso, region)
    except Exception as e:
        log.warning("compute_symbol_track_record(%s) failed: %s", sym, e)
        return None

    mine = [p for p in preds if (p.symbol or "").upper() == sym]
    evaluated = [p for p in mine if _is_hit(p) is not None]
    if not evaluated:
        return None

    hits = sum(1 for p in evaluated if _is_hit(p))
    bucket = _bucket_summary(mine)
    latest_view = mine[0].predicted_view if mine else None  # _fetch orders run_ts DESC

    return {
        "symbol": sym,
        "horizon": horizon,
        "view": latest_view or None,
        "evaluated_count": len(evaluated),
        "hits": hits,
        "hit_rate": round(hits / len(evaluated), 3),
        "median_return": bucket.get("median_return"),
        "reached_target_rate": bucket.get("reached_target_rate"),
        "beat_sp_rate": bucket.get("beat_sp_rate"),
    }
