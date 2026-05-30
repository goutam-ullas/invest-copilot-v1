"""Chart move-attribution — explain what each event did (or didn't do) to price.

Deterministic, market-adjusted narration layer for the symbol price chart. For
each notable EVENT it computes the actual (market-adjusted) price reaction and
classifies it (drove / modest / muted), and for each significant visible MOVE
with no explaining event it says whether the stock just tracked the market or
moved with no identified catalyst.

Reuses, does not duplicate:
  - market_data.fetch_daily_history  (stock + SPY daily closes)
  - symbol_events.fetch_symbol_events (the dated event stream the chart overlays)

Engine contract: build_chart_narrative(...) returns {"ok": bool, ...}, never
raises. An optional Haiku polish pass (flag-gated, off by default) can rewrite
the templated explanations into consultant prose — see _maybe_polish().
"""
from __future__ import annotations

import bisect
import logging
import os

from ..data import market_data
from .symbol_events import fetch_symbol_events

log = logging.getLogger(__name__)

CHART_NARRATIVE_ENABLED = os.getenv("CHART_NARRATIVE_ENABLED", "1").lower() in ("1", "true", "yes")
# A "significant" move is the larger of an absolute floor and K * the stock's own
# daily volatility, so the bar adapts per name.
_MOVE_ABS_PCT = float(os.getenv("CHART_NARRATIVE_MOVE_ABS_PCT", "5.0"))   # percent
_K_STDDEV = float(os.getenv("CHART_NARRATIVE_K_STDDEV", "2.0"))
_MUTED_PCT = float(os.getenv("CHART_NARRATIVE_MUTED_PCT", "1.5"))         # percent
_REACT_DAYS = int(os.getenv("CHART_NARRATIVE_REACT_DAYS", "1"))           # trading days after the event
_MATCH_DAYS = int(os.getenv("CHART_NARRATIVE_MATCH_DAYS", "2"))           # event↔move proximity
_TOP_N = int(os.getenv("CHART_NARRATIVE_TOP_N", "8"))
# A move counts as "company-specific" (vs market-driven) when its market-adjusted
# component is at least this fraction of the absolute floor.
_IDIO_MIN_PCT = _MOVE_ABS_PCT * float(os.getenv("CHART_NARRATIVE_IDIO_MIN_FRAC", "0.5"))

_WINDOW_LOOKBACK = {"month": 35, "year": 380, "3y": 1100, "5y": 1850, "all": 5000}
_TYPE_PRIORITY = {"earnings": 5, "regulatory": 4, "rating": 3, "filing": 2, "news": 1}


def _stddev(xs: list[float]) -> float:
    xs = [x for x in xs if isinstance(x, (int, float))]
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return (sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5


def _series(symbol: str, region: str, lookback: int) -> dict | None:
    """Aligned daily series with per-day market-adjusted (idiosyncratic) returns.
    Returns {dates, prices, r_idio} (returns are fractions) or None."""
    rows = market_data.fetch_daily_history(symbol, lookback_days=lookback, region=region)
    if not rows or len(rows) < 3:
        return None
    spy_rows = market_data.fetch_daily_history("SPY", lookback_days=lookback, region="us") or []
    spy_map = {str(r["ts"])[:10]: float(r["close"]) for r in spy_rows
               if isinstance(r.get("close"), (int, float)) and r["close"]}

    dates: list[str] = []
    prices: list[float] = []
    for r in rows:
        try:
            c = float(r["close"])
            if c <= 0:
                continue
            dates.append(str(r["ts"])[:10])
            prices.append(c)
        except (TypeError, ValueError, KeyError):
            continue
    n = len(prices)
    if n < 3:
        return None

    r_idio = [0.0] * n
    for i in range(1, n):
        r_stock = prices[i] / prices[i - 1] - 1.0 if prices[i - 1] else 0.0
        s_now, s_prev = spy_map.get(dates[i]), spy_map.get(dates[i - 1])
        r_spy = (s_now / s_prev - 1.0) if (s_now and s_prev) else 0.0
        r_idio[i] = r_stock - r_spy
    return {"dates": dates, "prices": prices, "r_idio": r_idio}


def _idx_on_or_after(dates: list[str], date_str: str) -> int | None:
    pos = bisect.bisect_left(dates, date_str)
    return pos if pos < len(dates) else None


def _cum_idio_pct(r_idio: list[float], i0: int, i1: int) -> float:
    """Cumulative idiosyncratic return over trading-day indices [i0, i1], percent."""
    i0 = max(i0, 0)
    i1 = min(i1, len(r_idio) - 1)
    return sum(r_idio[i0:i1 + 1]) * 100.0


def _classify(react_pct: float) -> str:
    if abs(react_pct) >= _MOVE_ABS_PCT:
        return "drove"
    if abs(react_pct) < _MUTED_PCT:
        return "muted"
    return "modest"


def _event_explanation(title: str, react_pct: float, cls: str) -> str:
    p = f"{react_pct:+.1f}%"
    days = _REACT_DAYS + 1
    when = "that day" if days <= 1 else f"over the next {days} days"
    if cls == "drove":
        return f"{title}. The stock moved {p} vs. the market {when}."
    if cls == "muted":
        return f"{title}, but the stock barely moved ({p} vs. the market) — looks like it was already priced in."
    return f"{title}. A modest {p} move vs. the market {when}."


def build_chart_narrative(symbol: str, region: str = "us", window: str = "5y") -> dict:
    """Per-symbol chart narration. Returns event_annotations (keyed by date) +
    move_annotations (significant moves with no explaining event) + a summary.
    Never raises."""
    sym = (symbol or "").strip().upper()
    reg = (region or "us").strip().lower()
    base = {"ok": True, "symbol": sym, "region": reg, "window": window,
            "event_annotations": {}, "move_annotations": [], "summary": None}
    if not CHART_NARRATIVE_ENABLED:
        return {**base, "skipped": True, "reason": "feature_disabled"}
    if not sym:
        return base
    try:
        lookback = _WINDOW_LOOKBACK.get(window, 1850)
        s = _series(sym, reg, lookback)
        if s is None:
            return base
        dates, prices, r_idio = s["dates"], s["prices"], s["r_idio"]
        n = len(dates)
        raw_daily = [0.0] + [prices[i] / prices[i - 1] - 1.0 for i in range(1, n)]
        vol = _stddev(raw_daily[1:])
        thr = max(_MOVE_ABS_PCT / 100.0, _K_STDDEV * vol)

        # ── significant visible (raw) moves, 1-2 day, deduped to local peaks ──
        best = []  # (abs_raw, i, raw_pct, idio_pct)
        for i in range(1, n):
            br, bw = 0.0, 1
            for w in (1, 2):
                if i - w < 0:
                    continue
                raw = prices[i] / prices[i - w] - 1.0
                if abs(raw) > abs(br):
                    br, bw = raw, w
            if abs(br) >= thr:
                idio_pct = _cum_idio_pct(r_idio, i - bw + 1, i)
                best.append((abs(br), i, br * 100.0, idio_pct))
        # Strongest first; on ties prefer the EARLIER day so a move isn't
        # anchored to a trailing flat session (2-day window == 1-day move).
        best.sort(key=lambda t: (-t[0], t[1]))
        moves = []  # deduped, top-N
        taken: list[int] = []
        for ab, i, raw_pct, idio_pct in best:
            if any(abs(i - j) <= 2 for j in taken):
                continue
            taken.append(i)
            moves.append({"i": i, "date": dates[i], "raw_pct": raw_pct, "idio_pct": idio_pct})
            if len(moves) >= _TOP_N:
                break

        # ── events: reaction + classification + (best) annotation per date ──
        ev = fetch_symbol_events(sym, region=reg, lookback_days=lookback, window=window)
        events = (ev or {}).get("events") or []
        event_annotations: dict[str, dict] = {}
        event_idx: dict[str, int] = {}   # date -> trading-day index of its reaction window start
        for e in events:
            d = e.get("date")
            if not d:
                continue
            j = _idx_on_or_after(dates, d)
            if j is None:
                continue
            react = _cum_idio_pct(r_idio, j, j + _REACT_DAYS)
            cls = _classify(react)
            prev = event_annotations.get(d)
            # keep the highest-priority event's wording for a shared date
            pr = _TYPE_PRIORITY.get(e.get("type"), 0)
            if prev is not None and prev["_prio"] >= pr:
                continue
            event_annotations[d] = {
                "_prio": pr,
                "type": e.get("type"),
                "title": e.get("title") or e.get("type") or "Event",
                "impact_direction": e.get("impact_direction"),
                "reaction_pct": round(react, 1),
                "reaction_class": cls,
                "explanation": _event_explanation(e.get("title") or (e.get("type") or "Event"), react, cls),
            }
            event_idx[d] = j

        # ── moves with no explaining event → move_annotations ──
        # An event "explains" a move when it sits within MATCH_DAYS trading days
        # and itself drove a significant reaction.
        explained_idx = {
            event_idx[d] for d, a in event_annotations.items()
            if a["reaction_class"] == "drove" and d in event_idx
        }
        move_annotations = []
        n_market = 0
        for m in moves:
            i = m["i"]
            if any(abs(i - ei) <= _MATCH_DAYS for ei in explained_idx):
                continue  # an event already explains it (its tooltip carries the why)
            raw_p, idio_p = m["raw_pct"], m["idio_pct"]
            market_driven = abs(idio_p) < _IDIO_MIN_PCT and abs(idio_p) < abs(raw_p) * 0.6
            if market_driven:
                n_market += 1
                expl = (f"Moved {raw_p:+.1f}% along with the broader market "
                        f"(only {idio_p:+.1f}% was specific to the company) — no company-specific news.")
            else:
                expl = (f"Moved {raw_p:+.1f}% ({idio_p:+.1f}% beyond the market's move) "
                        f"with no clear news behind it.")
            move_annotations.append({
                "date": m["date"], "move_pct": round(raw_p, 1),
                "idio_pct": round(idio_p, 1), "market_driven": market_driven,
                "explanation": expl,
            })

        n_drove = sum(1 for a in event_annotations.values() if a["reaction_class"] == "drove")
        n_muted = sum(1 for a in event_annotations.values() if a["reaction_class"] == "muted")
        summary = (f"{len(moves)} notable move(s) over the period: "
                   f"{n_drove} event-driven, {len(move_annotations)} without a clear catalyst "
                   f"({n_market} tracked the market). {n_muted} event(s) drew little reaction.")

        # strip the internal priority key
        for a in event_annotations.values():
            a.pop("_prio", None)

        out = {**base, "event_annotations": event_annotations,
               "move_annotations": move_annotations, "summary": summary}
        return _maybe_polish(out)
    except Exception as e:
        log.exception("build_chart_narrative(%s) failed: %s", sym, e)
        return base


def _maybe_polish(out: dict) -> dict:
    """Optional Haiku rewrite of the templated explanations into consultant prose.
    Flag-gated (CHART_NARRATIVE_LLM_ENABLED, default off) + cached upstream. The
    deterministic explanations are the source of truth; polish only rephrases.
    No news text is ever quoted (summarize-only). Returns `out` unchanged on any
    failure or when disabled."""
    if os.getenv("CHART_NARRATIVE_LLM_ENABLED", "0").lower() not in ("1", "true", "yes"):
        return out
    # Deterministic-first: the LLM polish + cache table land in a follow-up step
    # (see plan). Hook left here so enabling the flag is the only change needed.
    return out
