"""Macro history engine — the long-term cycle/regime substrate (Macro Desk Phase 0a).

This is the keystone of the Macro Research Desk: the part an LLM can't fake.
We pull *decades* of FRED history for the regime-driving series, walk it forward
re-classifying each month with the LIVE `macro_regime.classify_regime` ruleset
(so the historical regime labels are consistent with the regime Dawo shows
today), then compute three durable artifacts:

  • EPISODES        — contiguous runs of a single regime → per-regime duration
                      stats (mean / median / p25 / p75). Persisted one row per
                      episode in `macro_regime_episodes`.
  • TRANSITIONS     — empirical P(next regime | current regime) → the transition
                      matrix in `macro_regime_transitions`.
  • BASE RATES      — conditional base rates in `macro_base_rates`, computed as
                      real numerator / denominator over the history. Recessions
                      are ground-truthed against the NBER recession indicator
                      (FRED `USREC`), NOT the classifier's own label, so the
                      "P(recession | signal)" rates are not circular.

`run_macro_history(region)` is the batch entry. Per-read helpers
`get_regime_stats` + `fetch_base_rate` return `dict | None`. Never raises;
no-ops gracefully when FRED is unreachable or returns no data.

Downstream Phases 0c (regime-conditional outcomes) and 0d (Dawo Macro View)
depend on these tables — the base rates must be REAL.
"""
from __future__ import annotations

import logging
import os
import statistics
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)


# ── Feature flag (matches macro_panel convention: WRITE gated, default "1") ──
MACRO_HISTORY_ENABLED = os.getenv(
    "MACRO_HISTORY_ENABLED", "1"
).lower() in ("1", "true", "yes")


# How far back to ask FRED for. RECPROUSM156N goes to 1961, T10Y2Y to 1976,
# USREC to 1854. Asking for "1950-01-01" is harmless — FRED just returns from
# each series' true start. ~70y of monthly data is plenty.
HISTORY_START_DATE = os.getenv("MACRO_HISTORY_START_DATE", "1950-01-01")

# Regimes the classifier can emit (used to seed a complete transition matrix
# even for regimes that never appear in a given history window).
REGIMES = ("expansion", "late_cycle", "recession", "recovery")


# ── FRED history fetch ─────────────────────────────────────────────────


# The regime-driving series macro_regime.classify_regime reads, mapped to the
# FRED ids macro_panel uses, plus the transform needed to match panel keys.
#   recproba       <- RECPROUSM156N  (NY Fed 12-mo-ahead recession prob, %)
#   t10y2y         <- T10Y2Y         (10Y - 2Y spread, %)
#   lei_yoy        <- USPHCI         (coincident activity index → YoY %)
#   bamlh0a0hym2   <- BAMLH0A0HYM2   (HY OAS, %)
#   unrate         <- UNRATE         (unemployment, %)
#   dgs10/dgs2     <- DGS10 / DGS2   (used to derive t10y2y if T10Y2Y is sparse)
_PANEL_SERIES: dict[str, tuple[str, str]] = {
    "recproba": ("RECPROUSM156N", "latest"),
    "t10y2y": ("T10Y2Y", "latest"),
    "lei_yoy": ("USPHCI", "yoy_pct"),
    "bamlh0a0hym2": ("BAMLH0A0HYM2", "latest"),
    "unrate": ("UNRATE", "latest"),
    "dgs10": ("DGS10", "latest"),
    "dgs2": ("DGS2", "latest"),
}

# NBER recession ground-truth (1 = recession month, 0 = not). Used only for the
# base-rate denominators so "P(recession | signal)" is real history, not the
# classifier labelling itself.
_USREC_SERIES = "USREC"


def _fred(series_id: str, api_key: str | None) -> list[dict[str, Any]]:
    """Fetch a full-history FRED series. Returns [{date, value}] or []."""
    try:
        from .macro_sources import fred_client
    except Exception as e:
        log.warning("macro_history: fred_client unavailable: %s", e)
        return []
    resp = fred_client.fetch_series(
        series_id, start_date=HISTORY_START_DATE, api_key=api_key
    )
    if not resp.get("ok"):
        log.warning(
            "macro_history: FRED fetch %s failed: %s",
            series_id, resp.get("reason"),
        )
        return []
    return resp.get("observations") or []


def _month_key(d: str) -> str:
    """Normalise a FRED date to a 'YYYY-MM' month bucket."""
    return str(d)[:7]


def _to_month_map(obs: list[dict[str, Any]]) -> dict[str, float]:
    """Reduce observations to {`YYYY-MM`: value} (last value wins per month)."""
    out: dict[str, float] = {}
    for ob in obs:
        try:
            out[_month_key(ob["date"])] = float(ob["value"])
        except Exception:
            continue
    return out


def _yoy_month_map(obs: list[dict[str, Any]]) -> dict[str, float]:
    """YoY % change per month for a level series (e.g. USPHCI → lei_yoy)."""
    lvl = _to_month_map(obs)
    out: dict[str, float] = {}
    for ym, v in lvl.items():
        try:
            y, m = ym.split("-")
            prior_key = f"{int(y) - 1}-{m}"
            prior = lvl.get(prior_key)
            if prior is not None and prior != 0:
                out[ym] = (v / prior - 1.0) * 100.0
        except Exception:
            continue
    return out


# ── Build the historical regime series ─────────────────────────────────


def _build_regime_series(api_key: str | None) -> tuple[list[tuple[str, str]], dict[str, int]]:
    """Walk FRED history month-by-month, classify each month with the live
    classifier, and return:
      • a chronological list of (month 'YYYY-MM', regime)
      • a {month: usrec} ground-truth map (1 = NBER recession month)
    Returns ([], {}) gracefully when FRED yields nothing.
    """
    from .macro_regime import classify_regime  # live classifier — reused

    # Fetch each driving series as a month → value map.
    maps: dict[str, dict[str, float]] = {}
    for key, (fid, transform) in _PANEL_SERIES.items():
        obs = _fred(fid, api_key)
        if not obs:
            continue
        maps[key] = _yoy_month_map(obs) if transform == "yoy_pct" else _to_month_map(obs)

    if not maps:
        return [], {}

    usrec = _to_month_map(_fred(_USREC_SERIES, api_key))

    # Union of all months we have *any* data for, sorted chronologically.
    months = sorted({ym for m in maps.values() for ym in m})
    if not months:
        return [], {}

    series: list[tuple[str, str]] = []
    for ym in months:
        panel: dict[str, float] = {}
        for key, m in maps.items():
            v = m.get(ym)
            if v is not None:
                panel[key] = v
        # Derive t10y2y from dgs10-dgs2 when the spread series is missing this
        # month but both legs exist (FRED T10Y2Y starts 1976; legs go earlier).
        if "t10y2y" not in panel and "dgs10" in panel and "dgs2" in panel:
            panel["t10y2y"] = panel["dgs10"] - panel["dgs2"]
        # Need at least one regime-driving signal to classify meaningfully.
        if not any(k in panel for k in ("recproba", "t10y2y", "lei_yoy", "bamlh0a0hym2")):
            continue
        res = classify_regime(panel)
        regime = (res or {}).get("regime")
        if regime:
            series.append((ym, regime))

    return series, {ym: int(v) for ym, v in usrec.items()}


def _month_to_date(ym: str, *, end: bool = False) -> str:
    """'YYYY-MM' → ISO date. start = 1st, end = ~last day of month."""
    try:
        y, m = (int(x) for x in ym.split("-"))
    except Exception:
        return ym
    if not end:
        return date(y, m, 1).isoformat()
    nxt = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
    return (nxt - timedelta(days=1)).isoformat()


# ── Episodes + transitions + base rates ────────────────────────────────


def _compute_episodes(series: list[tuple[str, str]]) -> list[dict]:
    """Collapse the month→regime series into contiguous episodes."""
    episodes: list[dict] = []
    if not series:
        return episodes
    cur_regime = series[0][1]
    start_ym = series[0][0]
    prev_ym = series[0][0]
    for ym, regime in series[1:]:
        if regime != cur_regime:
            episodes.append({
                "regime": cur_regime,
                "start_ym": start_ym,
                "end_ym": prev_ym,
            })
            cur_regime = regime
            start_ym = ym
        prev_ym = ym
    episodes.append({"regime": cur_regime, "start_ym": start_ym, "end_ym": prev_ym})

    for ep in episodes:
        sd = _month_to_date(ep["start_ym"])
        ed = _month_to_date(ep["end_ym"], end=True)
        ep["start_date"] = sd
        ep["end_date"] = ed
        try:
            ep["duration_days"] = (date.fromisoformat(ed) - date.fromisoformat(sd)).days + 1
        except Exception:
            ep["duration_days"] = 0
    return episodes


def _compute_transitions(episodes: list[dict]) -> list[dict]:
    """Empirical P(next regime | current regime) from episode-to-episode
    transitions (episode-level, not month-level — counts how often one regime
    is followed by another)."""
    counts: dict[str, dict[str, int]] = {}
    for a, b in zip(episodes, episodes[1:]):
        fr, to = a["regime"], b["regime"]
        counts.setdefault(fr, {}).setdefault(to, 0)
        counts[fr][to] += 1

    rows: list[dict] = []
    for fr, tos in counts.items():
        total = sum(tos.values())
        for to, c in tos.items():
            rows.append({
                "from_regime": fr,
                "to_regime": to,
                "count": c,
                "prob": round(c / total, 4) if total else None,
            })
    return rows


def _years_span(series: list[tuple[str, str]]) -> float:
    if not series:
        return 0.0
    try:
        s = datetime.strptime(series[0][0], "%Y-%m")
        e = datetime.strptime(series[-1][0], "%Y-%m")
        return round((e - s).days / 365.25, 1)
    except Exception:
        return 0.0


def _recession_within_12m(months: list[str], usrec: dict[str, int], idx: int) -> bool | None:
    """Was there an NBER recession month in (idx, idx+12]? None if the 12-month
    forward window runs off the end of available USREC data."""
    horizon = months[idx + 1: idx + 13]
    if len(horizon) < 1:
        return None
    saw_any = False
    for ym in horizon:
        v = usrec.get(ym)
        if v is None:
            continue
        saw_any = True
        if v == 1:
            return True
    return False if saw_any else None


def _compute_base_rates(
    series: list[tuple[str, str]],
    usrec: dict[str, int],
    api_key: str | None,
) -> list[dict]:
    """Conditional base rates, computed as real numerator/denominator over the
    monthly history. Recession ground-truth = NBER (USREC), not the classifier.

    Conditions computed:
      • curve_inverted_{1,3,6}m -> recession_12m
      • lei_yoy_below_neg2 -> recession_12m
      • hy_oas_above_5 -> recession_12m
      • warning_signal_hit_rate:{curve_inverted,lei_negative,hy_widening}
        (historical hit-rate = P(recession within 12m | signal on this month),
         i.e. how often each warning signal "worked")
    """
    months = [ym for ym, _ in series]
    if not months or not usrec:
        return []

    # Re-fetch the raw driving maps we need for the signal conditions. (Cheap
    # vs. re-classifying; these are the same series already pulled.)
    t10y2y_obs = _fred(_PANEL_SERIES["t10y2y"][0], api_key)
    dgs10_obs = _fred(_PANEL_SERIES["dgs10"][0], api_key)
    dgs2_obs = _fred(_PANEL_SERIES["dgs2"][0], api_key)
    lei_obs = _fred(_PANEL_SERIES["lei_yoy"][0], api_key)
    hy_obs = _fred(_PANEL_SERIES["bamlh0a0hym2"][0], api_key)

    t10y2y = _to_month_map(t10y2y_obs)
    dgs10 = _to_month_map(dgs10_obs)
    dgs2 = _to_month_map(dgs2_obs)
    lei_yoy = _yoy_month_map(lei_obs)
    hy = _to_month_map(hy_obs)

    def curve(ym: str) -> float | None:
        v = t10y2y.get(ym)
        if v is not None:
            return v
        a, b = dgs10.get(ym), dgs2.get(ym)
        return (a - b) if (a is not None and b is not None) else None

    def inverted(ym: str) -> bool:
        c = curve(ym)
        return c is not None and c < 0

    def inverted_for_n_months(idx: int, n: int) -> bool:
        """True if the curve has been inverted for each of the last n months
        (including this one)."""
        window = months[max(0, idx - n + 1): idx + 1]
        if len(window) < n:
            return False
        return all(inverted(ym) for ym in window)

    span_years = _years_span(series)
    rows: list[dict] = []

    def _emit(condition: str, predicate, lookback: float = span_years) -> None:
        num = den = 0
        for i, ym in enumerate(months):
            try:
                if not predicate(i, ym):
                    continue
            except Exception:
                continue
            fut = _recession_within_12m(months, usrec, i)
            if fut is None:
                continue
            den += 1
            if fut:
                num += 1
        rows.append({
            "condition": condition,
            "numerator": num,
            "denominator": den,
            "prob": round(num / den, 4) if den else None,
            "lookback_years": lookback,
        })

    # P(recession within 12m | curve inverted ≥ N months)
    for n in (1, 3, 6):
        _emit(
            f"curve_inverted_{n}m->recession_12m",
            lambda i, ym, n=n: inverted_for_n_months(i, n),
        )

    # P(recession within 12m | LEI YoY < -2%)
    _emit(
        "lei_yoy_below_neg2->recession_12m",
        lambda i, ym: (lei_yoy.get(ym) is not None and lei_yoy[ym] < -2.0),
    )

    # P(recession within 12m | HY OAS > 5%)
    _emit(
        "hy_oas_above_5->recession_12m",
        lambda i, ym: (hy.get(ym) is not None and hy[ym] > 5.0),
    )

    # Warning-signal hit rates (did the signal "work"?). These reuse the same
    # signal definitions classify_regime uses (curve_inverted, lei_negative,
    # hy_widening) so the desk's warnings are calibrated to history.
    _emit(
        "warning_signal_hit_rate:curve_inverted",
        lambda i, ym: inverted(ym),
    )
    _emit(
        "warning_signal_hit_rate:lei_negative",
        lambda i, ym: (lei_yoy.get(ym) is not None and lei_yoy[ym] < 0.0),
    )
    _emit(
        "warning_signal_hit_rate:hy_widening",
        lambda i, ym: (hy.get(ym) is not None and hy[ym] > 4.5),
    )

    return rows


# ── Persistence (idempotent: delete + reinsert per region) ─────────────


def _persist(conn, region: str, episodes: list[dict], transitions: list[dict], base_rates: list[dict]) -> None:
    reg = region.lower()
    conn.execute(text("DELETE FROM macro_regime_episodes WHERE region = :r"), {"r": reg})
    conn.execute(text("DELETE FROM macro_regime_transitions WHERE region = :r"), {"r": reg})
    conn.execute(text("DELETE FROM macro_base_rates WHERE region = :r"), {"r": reg})

    for ep in episodes:
        conn.execute(text("""
            INSERT INTO macro_regime_episodes
              (region, regime, start_date, end_date, duration_days)
            VALUES (:region, :regime, :sd, :ed, :dur)
        """), {
            "region": reg, "regime": ep["regime"],
            "sd": ep["start_date"], "ed": ep["end_date"],
            "dur": int(ep["duration_days"]),
        })

    for tr in transitions:
        conn.execute(text("""
            INSERT INTO macro_regime_transitions
              (region, from_regime, to_regime, count, prob)
            VALUES (:region, :fr, :to, :cnt, :prob)
        """), {
            "region": reg, "fr": tr["from_regime"], "to": tr["to_regime"],
            "cnt": int(tr["count"]), "prob": tr["prob"],
        })

    for br in base_rates:
        conn.execute(text("""
            INSERT INTO macro_base_rates
              (region, condition, numerator, denominator, prob, lookback_years)
            VALUES (:region, :cond, :num, :den, :prob, :lb)
        """), {
            "region": reg, "cond": br["condition"],
            "num": int(br["numerator"]), "den": int(br["denominator"]),
            "prob": br["prob"], "lb": br.get("lookback_years"),
        })


# ── Public batch entry ─────────────────────────────────────────────────


def run_macro_history(region: str = "us") -> dict:
    """Batch entry. Pulls decades of FRED history, re-classifies each month with
    the live regime classifier, computes episodes + transition matrix +
    conditional base rates, and persists idempotently for the region.

    Returns {ok, episodes, transitions, base_rates}. Never raises.
    No-ops gracefully ({ok: False, ...}) when disabled, FRED is unreachable, or
    there is no usable history.
    """
    if not MACRO_HISTORY_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        api_key = (
            settings.FRED_API_KEY
            if hasattr(settings, "FRED_API_KEY")
            else os.getenv("FRED_API_KEY")
        )

        series, usrec = _build_regime_series(api_key)
        if not series:
            log.warning("macro_history: no usable FRED history, skipping")
            return {"ok": False, "reason": "no_history", "episodes": 0, "transitions": 0, "base_rates": 0}

        episodes = _compute_episodes(series)
        transitions = _compute_transitions(episodes)
        base_rates = _compute_base_rates(series, usrec, api_key)

        from ..db import get_engine
        with get_engine().connect() as conn:
            _persist(conn, region, episodes, transitions, base_rates)
            try:
                conn.commit()
            except Exception:
                pass

        log.info(
            "macro_history: %s — %d episodes, %d transitions, %d base_rates over ~%sy",
            region, len(episodes), len(transitions), len(base_rates), _years_span(series),
        )
        return {
            "ok": True,
            "episodes": len(episodes),
            "transitions": len(transitions),
            "base_rates": len(base_rates),
        }
    except Exception as e:
        log.exception("macro_history: run failed: %s", e)
        return {"ok": False, "error": str(e)}


# ── Per-read helpers (dict | None, never raise) ────────────────────────


def get_regime_stats(regime: str, region: str = "us") -> dict | None:
    """Duration stats for a regime + what historically follows it.

    Returns:
      {
        regime, region, n_episodes,
        duration_days: {mean, median, p25, p75, min, max},
        follows: [{to_regime, count, prob}, ...]  (sorted by prob desc)
      }
    None on empty / error.
    """
    try:
        from ..db import get_engine
        with get_engine().connect() as conn:
            rows = conn.execute(text("""
                SELECT duration_days FROM macro_regime_episodes
                WHERE region = :r AND regime = :reg
            """), {"r": region.lower(), "reg": regime}).fetchall()
            if not rows:
                return None
            durations = sorted(int(x[0]) for x in rows if x[0] is not None)
            if not durations:
                return None

            trows = conn.execute(text("""
                SELECT to_regime, count, prob FROM macro_regime_transitions
                WHERE region = :r AND from_regime = :reg
                ORDER BY prob DESC NULLS LAST
            """), {"r": region.lower(), "reg": regime}).fetchall() if conn.engine.dialect.name != "sqlite" else conn.execute(text("""
                SELECT to_regime, count, prob FROM macro_regime_transitions
                WHERE region = :r AND from_regime = :reg
                ORDER BY prob DESC
            """), {"r": region.lower(), "reg": regime}).fetchall()

        n = len(durations)
        def _pct(p: float) -> float:
            if n == 1:
                return float(durations[0])
            idx = min(n - 1, max(0, int(round(p * (n - 1)))))
            return float(durations[idx])

        return {
            "regime": regime,
            "region": region.lower(),
            "n_episodes": n,
            "duration_days": {
                "mean": round(statistics.mean(durations), 1),
                "median": round(statistics.median(durations), 1),
                "p25": _pct(0.25),
                "p75": _pct(0.75),
                "min": durations[0],
                "max": durations[-1],
            },
            "follows": [
                {"to_regime": r[0], "count": int(r[1]), "prob": float(r[2]) if r[2] is not None else None}
                for r in trows
            ],
        }
    except Exception as e:
        log.debug("get_regime_stats(%s) failed: %s", regime, e)
        return None


def fetch_base_rate(condition: str, region: str = "us") -> dict | None:
    """Look up a single conditional base rate by its condition key.
    Returns {condition, region, numerator, denominator, prob, lookback_years}
    or None on miss / error."""
    try:
        from ..db import get_engine
        with get_engine().connect() as conn:
            row = conn.execute(text("""
                SELECT condition, numerator, denominator, prob, lookback_years
                FROM macro_base_rates
                WHERE region = :r AND condition = :c
                ORDER BY id DESC LIMIT 1
            """), {"r": region.lower(), "c": condition}).fetchone()
        if not row:
            return None
        return {
            "condition": row[0],
            "region": region.lower(),
            "numerator": int(row[1]) if row[1] is not None else None,
            "denominator": int(row[2]) if row[2] is not None else None,
            "prob": float(row[3]) if row[3] is not None else None,
            "lookback_years": float(row[4]) if row[4] is not None else None,
        }
    except Exception as e:
        log.debug("fetch_base_rate(%s) failed: %s", condition, e)
        return None
