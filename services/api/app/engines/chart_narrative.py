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
# A run of consecutive same-direction days is stitched into ONE move. A day
# "participates" when its raw daily move clears PER_DAY_FRAC of the absolute
# floor (so a multi-session grind of 3-5% days qualifies); the run is kept only
# if its CUMULATIVE move clears the full floor. RUN_GAP tolerates a flat day mid-run.
_PER_DAY_FRAC = float(os.getenv("CHART_NARRATIVE_PER_DAY_FRAC", "0.5"))
_RUN_GAP = int(os.getenv("CHART_NARRATIVE_RUN_GAP", "1"))
# Trend-leg (swing/ZigZag) detection — catches slow multi-week drifts that the
# per-day spike detector misses (a 7-week −12% slide of <3.5% days never trips
# the spike bar). A new pivot forms when price reverses _TREND_THRESH% off the
# last extreme; legs kept only if long + large enough to be a real "trend".
_TREND_THRESH = float(os.getenv("CHART_NARRATIVE_TREND_THRESH_PCT", "8.0"))   # reversal %
_TREND_MIN_DAYS = int(os.getenv("CHART_NARRATIVE_TREND_MIN_DAYS", "10"))      # trading days
_TREND_MIN_MOVE = float(os.getenv("CHART_NARRATIVE_TREND_MIN_MOVE_PCT", "8.0"))  # leg %
_TREND_TOP_N = int(os.getenv("CHART_NARRATIVE_TREND_TOP_N", "6"))
# Attribution needs ALL material events in the window, not just the newest-severe
# top-N the display path shows — otherwise an older in-window catalyst (e.g. a
# 9-month-old earnings/regulatory event) gets truncated and its move reads as
# "no clear news". So the narrative fetches events with a high news cap.
_NARRATIVE_NEWS_MAX = int(os.getenv("CHART_NARRATIVE_NEWS_MAX", "500"))

_MONTHS = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _md(d: str) -> str:
    """'2025-08-06' → 'Aug 6'."""
    try:
        _, mm, dd = d.split("-")
        return f"{_MONTHS[int(mm)]} {int(dd)}"
    except Exception:
        return d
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

    # Collapse to one close per calendar date — market_price_daily can carry
    # duplicate rows per date, which would inflate day counts / move spans.
    dates: list[str] = []
    prices: list[float] = []
    for r in rows:
        try:
            c = float(r["close"])
            if c <= 0:
                continue
            d = str(r["ts"])[:10]
            if dates and dates[-1] == d:
                prices[-1] = c          # keep the latest close for that date
            else:
                dates.append(d)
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


def compute_event_reaction(
    dates: list[str], r_idio: list[float], event_date: str,
    react_days: int = _REACT_DAYS,
) -> tuple[float, str] | None:
    """Market-adjusted (idiosyncratic) price reaction to a dated event.

    Returns (reaction_pct, class) where class ∈ {drove, muted, modest} — the
    cumulative idio return over the [event_day, event_day+react_days] window —
    or None when the event date falls outside the series. Standalone so the
    event-study engine can reuse the exact reaction math without re-running the
    whole chart narrative. Never raises."""
    try:
        j = _idx_on_or_after(dates, event_date)
        if j is None:
            return None
        react = _cum_idio_pct(r_idio, j, j + react_days)
        return react, _classify(react)
    except Exception:
        return None


def _event_explanation(title: str, react_pct: float, cls: str) -> str:
    p = f"{react_pct:+.1f}%"
    days = _REACT_DAYS + 1
    when = "that day" if days <= 1 else f"over the next {days} days"
    if cls == "drove":
        return f"{title}. The stock moved {p} vs. the market {when}."
    if cls == "muted":
        return f"{title}, but the stock barely moved ({p} vs. the market) — looks like it was already priced in."
    return f"{title}. A modest {p} move vs. the market {when}."


def _weeks(n_days: int) -> str:
    w = max(1, round(n_days / 5.0))   # ~5 trading days/week
    return f"{w} week{'s' if w != 1 else ''}"


def _trend_legs(dates: list[str], prices: list[float], r_idio: list[float]) -> list[dict]:
    """Percent-reversal ZigZag → major directional legs (the slow multi-week
    trends the per-day spike detector misses). A pivot forms when price reverses
    `_TREND_THRESH`% off the running extreme; legs are kept only when long + large
    enough to be a real trend. The final in-progress leg is included so a current
    trend surfaces. Returns trend-annotation dicts. Never raises."""
    n = len(prices)
    if n < max(3, _TREND_MIN_DAYS):
        return []
    raw: list[tuple[int, int, int]] = []   # (s_idx, e_idx, direction)
    last_pivot = 0
    hi_idx = lo_idx = 0
    trend = 0   # 0 unknown, +1 up, -1 down
    for i in range(1, n):
        if prices[i] > prices[hi_idx]:
            hi_idx = i
        if prices[i] < prices[lo_idx]:
            lo_idx = i
        # reversal DOWN off the running high → confirm a top (ends an up-leg)
        if (trend >= 0 and hi_idx > last_pivot and prices[i] > 0
                and (prices[hi_idx] / prices[i] - 1.0) * 100.0 >= _TREND_THRESH):
            raw.append((last_pivot, hi_idx, 1))
            last_pivot, lo_idx, trend = hi_idx, i, -1
            continue
        # reversal UP off the running low → confirm a bottom (ends a down-leg)
        if (trend <= 0 and lo_idx > last_pivot and prices[lo_idx] > 0
                and (prices[i] / prices[lo_idx] - 1.0) * 100.0 >= _TREND_THRESH):
            raw.append((last_pivot, lo_idx, -1))
            last_pivot, hi_idx, trend = lo_idx, i, 1
            continue
    if (n - 1) > last_pivot:
        d = 1 if prices[n - 1] >= prices[last_pivot] else -1
        raw.append((last_pivot, n - 1, d))

    legs: list[dict] = []
    for s, e, _d in raw:
        ndays = e - s
        if ndays < _TREND_MIN_DAYS:
            continue
        mv = (prices[e] / prices[s] - 1.0) * 100.0
        if abs(mv) < _TREND_MIN_MOVE:
            continue
        idio = _cum_idio_pct(r_idio, s + 1, e)
        up = mv >= 0
        in_progress = e == n - 1
        verb = ("climbing" if up else "sliding") if in_progress else ("climbed" if up else "slid")
        lead = (f"Since {_md(dates[s])}" if in_progress
                else f"Over {_weeks(ndays)} ({_md(dates[s])}–{_md(dates[e])})")
        expl = (f"{lead}, the stock {verb} {mv:+.1f}% "
                f"({idio:+.1f}% beyond the market) — a sustained "
                f"{'up' if up else 'down'}trend{' (ongoing)' if in_progress else ''}.")
        legs.append({
            "start_date": dates[s], "end_date": dates[e], "n_days": ndays,
            "move_pct": round(mv, 1), "idio_pct": round(idio, 1),
            "direction": "up" if up else "down", "in_progress": in_progress,
            "explanation": expl,
        })
    legs.sort(key=lambda L: -abs(L["move_pct"]))
    return legs[:_TREND_TOP_N]


def build_chart_narrative(symbol: str, region: str = "us", window: str = "5y") -> dict:
    """Per-symbol chart narration. Returns event_annotations (keyed by date) +
    move_annotations (significant moves with no explaining event) + a summary.
    Never raises."""
    sym = (symbol or "").strip().upper()
    reg = (region or "us").strip().lower()
    base = {"ok": True, "symbol": sym, "region": reg, "window": window,
            "event_annotations": {}, "move_annotations": [],
            "trend_annotations": [], "summary": None}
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
        per_day_bar = max(_MOVE_ABS_PCT / 100.0 * _PER_DAY_FRAC, _K_STDDEV * vol)

        # ── significant moves: stitch consecutive same-direction days into runs ──
        # so a 3-session rally (e.g. +5.1% / +3.2% / +4.2%) reads as ONE +13% move,
        # not just its biggest single day.
        runs: list[tuple[int, int]] = []   # (start_idx, end_idx) inclusive
        i = 1
        while i < n:
            if abs(raw_daily[i]) < per_day_bar:
                i += 1
                continue
            up = raw_daily[i] > 0
            s_idx = e_idx = i
            gaps = 0
            j = i + 1
            while j < n:
                rj = raw_daily[j]
                participates = abs(rj) >= per_day_bar
                if participates and (rj > 0) == up:
                    e_idx = j               # extend run
                    gaps = 0
                elif participates:
                    break                   # an opposite significant day ends it
                elif gaps < _RUN_GAP:
                    gaps += 1               # tolerate one flat day mid-run
                else:
                    break
                j += 1
            runs.append((s_idx, e_idx))
            i = e_idx + 1

        cand = []   # (abs_idio, s_idx, e_idx, raw_pct, idio_pct, peak_idx)
        for s_idx, e_idx in runs:
            raw_pct = (prices[e_idx] / prices[s_idx - 1] - 1.0) * 100.0
            idio_pct = _cum_idio_pct(r_idio, s_idx, e_idx)
            if abs(raw_pct) < _MOVE_ABS_PCT:
                continue                    # full move didn't clear the floor
            peak = max(range(s_idx, e_idx + 1), key=lambda k: abs(raw_daily[k]))
            cand.append((abs(idio_pct), s_idx, e_idx, raw_pct, idio_pct, peak))
        cand.sort(key=lambda t: (-t[0], t[1]))
        moves = []   # top-N, anchored at the biggest day of each run
        for _ab, s_idx, e_idx, raw_pct, idio_pct, peak in cand[:_TOP_N]:
            moves.append({
                "i": peak, "date": dates[peak],
                "start_date": dates[s_idx], "end_date": dates[e_idx],
                "n_days": e_idx - s_idx + 1,
                "raw_pct": raw_pct, "idio_pct": idio_pct,
                "_s": s_idx, "_e": e_idx,
            })

        # ── events: reaction + classification + (best) annotation per date ──
        ev = fetch_symbol_events(sym, region=reg, lookback_days=lookback,
                                 window=window, news_max=_NARRATIVE_NEWS_MAX)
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
            rc = compute_event_reaction(dates, r_idio, d)
            if rc is None:
                continue
            react, cls = rc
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
                # Quarter-end-dated earnings (reported_at missing) carry an
                # unreliable date — keep the marker but bar it from explaining
                # moves (the correctly-dated 10-Q filing covers the real event).
                "_date_estimated": bool(e.get("_date_estimated")),
                # Price-recap headlines ("Shares Rally…", "Why <X> Stock…")
                # narrate the move rather than cause it — keep the marker but
                # bar it from explaining moves (else "+9.6% driven by: [the
                # stock rallied]" reads as the move causing itself).
                "_price_recap": bool(e.get("_price_recap")),
                "explanation": _event_explanation(e.get("title") or (e.get("type") or "Event"), react, cls),
            }
            event_idx[d] = j

        # ── moves with no explaining event → move_annotations ──
        # An event "explains" a move when it sits within MATCH_DAYS trading days
        # and itself drove a significant reaction.
        # trading-day index → the "drove" event at that index, for attribution.
        drove_by_idx = {
            event_idx[d]: (d, a) for d, a in event_annotations.items()
            if a["reaction_class"] == "drove" and d in event_idx
            and not a.get("_date_estimated")  # wrong-dated markers can't explain moves
            and not a.get("_price_recap")     # recap headlines narrate, don't cause
        }
        move_annotations = []
        n_market = 0
        n_explained = 0
        for m in moves:
            s_i, e_i = m["_s"], m["_e"]
            raw_p, idio_p = round(m["raw_pct"], 1), round(m["idio_pct"], 1)
            # "Over N days (Aug 6–Aug 8), " prefix for stitched runs; nothing for 1-day.
            lead = (f"Over {m['n_days']} days ({_md(m['start_date'])}–{_md(m['end_date'])}), the stock moved"
                    if m["n_days"] > 1 else "Moved")
            # The biggest "drove" event within MATCH_DAYS of the run span explains it.
            # Directional gate (2026-06-02): an event may only explain a move when
            # their directions AGREE. Pre-fix the matcher took the largest-|reaction|
            # drove-event by date-proximity alone, producing contradictory
            # attributions like "+8.8% driven by [Why RDDT Is Nosediving]" (a
            # down-event pinned to an up-move) and "-11.9% driven by [Earnings beat
            # expectations]" (a quarter-end 'beat' label, impact=up, on a down move).
            # Event direction: labeled `impact_direction` when known, else the sign
            # of its market-adjusted reaction. Move direction: the displayed raw_pct.
            move_up = m["raw_pct"] >= 0
            best = None
            for ei, (ed, ea) in drove_by_idx.items():
                if not (s_i - _MATCH_DAYS <= ei <= e_i + _MATCH_DAYS):
                    continue
                _imp = str(ea.get("impact_direction") or "").lower()
                if _imp in ("up", "positive", "bullish"):
                    ev_up = True
                elif _imp in ("down", "negative", "bearish"):
                    ev_up = False
                else:
                    ev_up = (ea.get("reaction_pct") or 0) >= 0
                if ev_up != move_up:
                    continue  # contradictory direction — not a valid explanation
                if best is None or abs(ea["reaction_pct"]) > abs(best[1]["reaction_pct"]):
                    best = (ed, ea)
            if best is not None:
                # Explained move: keep it visible and NAME the catalyst, so the
                # attribution survives even when the driving event is outside the
                # display path's news cap (and thus not shown as its own marker).
                ed, ea = best
                n_explained += 1
                expl = (f"{lead} {raw_p:+.1f}% — driven by: {ea['title']} "
                        f"({_md(ed)}, {ea['reaction_pct']:+.1f}% market-adjusted that session).")
                move_annotations.append({
                    "date": m["date"], "move_pct": raw_p, "idio_pct": idio_p,
                    "start_date": m["start_date"], "end_date": m["end_date"], "n_days": m["n_days"],
                    "market_driven": False, "explained_by": ea["title"],
                    "explained_date": ed, "explanation": expl,
                })
                continue
            market_driven = abs(idio_p) < _IDIO_MIN_PCT and abs(idio_p) < abs(raw_p) * 0.6
            if market_driven:
                n_market += 1
                expl = (f"{lead} {raw_p:+.1f}% along with the broader market "
                        f"(only {idio_p:+.1f}% was specific to the company) — no company-specific news.")
            else:
                expl = (f"{lead} {raw_p:+.1f}% ({idio_p:+.1f}% beyond the market's move) "
                        f"with no clear news behind it.")
            move_annotations.append({
                "date": m["date"], "move_pct": raw_p, "idio_pct": idio_p,
                "start_date": m["start_date"], "end_date": m["end_date"], "n_days": m["n_days"],
                "market_driven": market_driven, "explanation": expl,
            })

        n_unexplained = sum(1 for a in move_annotations if not a.get("explained_by"))
        n_muted = sum(1 for a in event_annotations.values() if a["reaction_class"] == "muted")
        summary = (f"{len(moves)} notable move(s) over the period: "
                   f"{n_explained} attributed to an event, {n_unexplained} without a clear catalyst "
                   f"({n_market} tracked the market). {n_muted} event(s) drew little reaction.")

        # strip the internal priority key
        for a in event_annotations.values():
            a.pop("_prio", None)
            a.pop("_date_estimated", None)
            a.pop("_price_recap", None)

        # ── trend legs: slow multi-week drifts the spike detector misses ──
        trend_annotations = _trend_legs(dates, prices, r_idio)

        out = {**base, "event_annotations": event_annotations,
               "move_annotations": move_annotations,
               "trend_annotations": trend_annotations, "summary": summary}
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
