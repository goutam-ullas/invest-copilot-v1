"""Measuring a mix the user assembled.

CAGR, volatility, Sharpe, maximum drawdown, recovery — over the window the
data actually covers, which is the part most tools get wrong.

The window is the intersection of the chosen assets' histories, and it is
the first thing computed rather than the last thing checked. Adding one
short series silently truncates everything else, and the honest response
is to say so loudly: a mix containing managed futures is measured over
fourteen months no matter how much decade-long history the other holdings
have, and fourteen months cannot support an annualised return.

So there are three tiers, and which one applies is stated in the output:

  * under a year — no annualised figures at all. Compounding a nine-month
    move to a yearly rate is arithmetic dressed as evidence.
  * under three years — figures computed and flagged. A Sharpe ratio from
    twenty observations has a standard error wider than the number.
  * three years and up — reported plainly, still with the window attached.

Sharpe is measured against the actual cash series in the same currency
over the same months, not against an assumed constant. When rates went
from negative to four percent inside this window, a fixed risk-free
assumption is not a simplification, it is a wrong answer.
"""

from __future__ import annotations

import logging
import math

from sqlalchemy import text

from ...db import get_engine

log = logging.getLogger(__name__)

ENGINE_VERSION = "lab_backtest:v1"

CASH_ASSET = "cash"
MONTHS_PER_YEAR = 12

# Below this, annualising is arithmetic dressed as evidence.
MIN_MONTHS_TO_ANNUALISE = 12
# Below this, the figures are computed but carry a health warning.
MIN_MONTHS_FOR_CONFIDENCE = 36

ROLLING_YEARS = (1, 3, 5)
WEIGHT_TOLERANCE = 1e-6


def list_assets() -> list[dict]:
    """The catalogue as ingested, with real coverage. [] on failure."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT asset_id, label, family, description, instrument, currency, "
                "first_month, last_month, observations, caveat, is_cash "
                "FROM lab_asset ORDER BY family, label"
            )).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as exc:
        log.warning("list_assets failed: %s", exc)
        return []


def _series(asset_ids: list[str]) -> dict[str, dict[str, float]]:
    if not asset_ids:
        return {}
    try:
        eng = get_engine()
        placeholders = ", ".join(f":a{i}" for i in range(len(asset_ids)))
        params = {f"a{i}": a for i, a in enumerate(asset_ids)}
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT asset_id, month, total_return FROM lab_asset_return_monthly "
                    f"WHERE asset_id IN ({placeholders}) ORDER BY month"
                ),
                params,
            ).fetchall()
        out: dict[str, dict[str, float]] = {}
        for r in rows:
            m = r._mapping
            out.setdefault(m["asset_id"], {})[m["month"]] = float(m["total_return"])
        return out
    except Exception as exc:
        log.warning("_series failed: %s", exc)
        return {}


def _validate(weights: dict[str, float], known: set[str]) -> dict:
    if not weights:
        return {"ok": False, "error": "no_weights"}
    unknown = [k for k in weights if k not in known]
    if unknown:
        return {"ok": False, "error": "unknown_asset", "unknown": unknown, "supported": sorted(known)}
    if any(w < 0 for w in weights.values()):
        return {"ok": False, "error": "negative_weight"}
    total = sum(weights.values())
    if abs(total - 1.0) > 1e-3:
        return {"ok": False, "error": "weights_do_not_sum_to_one", "total": round(total, 6)}
    return {"ok": True}


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    if len(values) == 1:
        return values[0]
    pos = q * (len(values) - 1)
    low, high = math.floor(pos), math.ceil(pos)
    if low == high:
        return values[int(pos)]
    return values[low] + (values[high] - values[low]) * (pos - low)


def _drawdown(path: list[tuple[str, float]]) -> dict:
    """Deepest peak-to-trough on the month-end wealth path."""
    wealth, peak = 1.0, 1.0
    peak_month = path[0][0] if path else None
    worst = {"depth": 0.0, "peak_month": None, "trough_month": None, "peak_wealth": 1.0}
    curve: list[tuple[str, float]] = []
    for month, ret in path:
        wealth *= (1.0 + ret)
        curve.append((month, wealth))
        if wealth > peak:
            peak, peak_month = wealth, month
        else:
            depth = wealth / peak - 1.0
            if depth < worst["depth"]:
                worst = {
                    "depth": depth, "peak_month": peak_month,
                    "trough_month": month, "peak_wealth": peak,
                }

    recovery_month = None
    if worst["trough_month"]:
        for month, value in curve:
            if month > worst["trough_month"] and value >= worst["peak_wealth"]:
                recovery_month = month
                break

    def _months_between(a: str | None, b: str | None) -> int | None:
        if not a or not b:
            return None
        return (int(b[:4]) - int(a[:4])) * 12 + (int(b[5:]) - int(a[5:]))

    return {
        "max_drawdown": round(worst["depth"], 6),
        "peak_month": worst["peak_month"],
        "trough_month": worst["trough_month"],
        "recovery_month": recovery_month,
        "months_to_recover": _months_between(worst["peak_month"], recovery_month),
        "recovered": recovery_month is not None,
    }


def _rolling(path: list[tuple[str, float]], years: int) -> dict | None:
    window = years * MONTHS_PER_YEAR
    if len(path) < window:
        return None
    outcomes = []
    for start in range(len(path) - window + 1):
        chunk = path[start:start + window]
        growth = 1.0
        for _, r in chunk:
            growth *= (1.0 + r)
        outcomes.append({
            "start": chunk[0][0], "end": chunk[-1][0],
            "annualised": growth ** (1.0 / years) - 1.0 if growth > 0 else -1.0,
            "growth": growth,
        })
    values = sorted(o["annualised"] for o in outcomes)
    losses = [o for o in outcomes if o["growth"] < 1.0]
    return {
        "horizon_years": years,
        "windows": len(outcomes),
        "worst_annualised": round(values[0], 6),
        "median_annualised": round(_percentile(values, 0.5), 6),
        "best_annualised": round(values[-1], 6),
        "share_ending_below_start": round(len(losses) / len(outcomes), 6),
    }


# Windows worth one click, because the interesting stretches are exactly the
# ones a free range control makes you hunt for.
WINDOW_PRESETS = [
    {"key": "full", "label": "Everything available", "first": None, "last": None},
    {"key": "since_2020", "label": "Since 2020", "first": "2020-01", "last": None},
    {"key": "covid", "label": "Covid and after", "first": "2020-02", "last": None},
    {"key": "hiking_cycle", "label": "The hiking cycle", "first": "2022-03", "last": "2023-07"},
    {"key": "post_2022", "label": "Since the 2022 shock", "first": "2022-11", "last": None},
    {"key": "last_3y", "label": "Last three years", "first": None, "last": None, "trailing_months": 36},
    {"key": "last_5y", "label": "Last five years", "first": None, "last": None, "trailing_months": 60},
]

# Named stretches a chosen window can exclude. Stating what a range leaves out
# is the counterweight to letting anyone pick one — a window chosen to avoid
# the bad years is exactly how a backtest is made to lie.
_EXCLUDABLE = [
    ("Covid crash", "2020-02", "2020-03"),
    ("the 2022 inflation shock", "2022-01", "2022-10"),
    ("the hiking cycle", "2022-03", "2023-07"),
    ("the banking stress of 2023", "2023-03", "2023-05"),
]


def _excluded_episodes(first: str, last: str) -> list[str]:
    """Named stretches that fall outside the chosen window."""
    return [
        name for name, start, end in _EXCLUDABLE
        if end < first or start > last
    ]


def run_backtest(
    weights: dict[str, float],
    label: str = "Your mix",
    rebalance: str = "monthly",
    first_month: str | None = None,
    last_month: str | None = None,
    trailing_months: int | None = None,
    book_currency: str | None = None,
) -> dict:
    """What this mix did, over what the data covers. Never raises.

    `book_currency` is the currency the portfolio is kept in; the only cash
    series on file is the euro overnight rate, so a non-euro book's Sharpe
    is measured against a rate that is not its own, and the note says so.

    A window may be narrowed, never widened: the bounds intersect with the
    holdings' own coverage rather than replacing it.
    """
    try:
        catalogue = {a["asset_id"]: a for a in list_assets()}
        if not catalogue:
            return {"ok": False, "error": "no_assets_ingested"}

        check = _validate(weights, set(catalogue))
        if not check["ok"]:
            return check

        held = [a for a, w in weights.items() if w > WEIGHT_TOLERANCE]
        if not held:
            return {"ok": False, "error": "all_weights_zero"}

        needed = sorted(set(held) | {CASH_ASSET})
        series = _series(needed)
        missing = [a for a in held if not series.get(a)]
        if missing:
            return {"ok": False, "error": "series_unavailable", "missing": missing}

        # The window is the intersection, computed first. This is the number
        # that governs whether anything below can be said at all.
        common = set(series[held[0]])
        for asset in held[1:]:
            common &= set(series[asset])
        months = sorted(common)
        # Narrowing only. A requested window that reaches outside the data
        # cannot conjure history, so the bounds intersect rather than replace.
        available_first, available_last = (months[0], months[-1]) if months else (None, None)
        if first_month:
            months = [m for m in months if m >= first_month]
        if last_month:
            months = [m for m in months if m <= last_month]
        if trailing_months and len(months) > trailing_months:
            months = months[-trailing_months:]
        if not months:
            return {
                "ok": False, "error": "no_overlapping_months",
                "detail": "These holdings have no months in common.",
                "spans": {a: {"first": catalogue[a]["first_month"], "last": catalogue[a]["last_month"]} for a in held},
            }

        limiting = min(held, key=lambda a: len(series[a]))
        path = [
            (m, sum(weights[a] * series[a][m] for a in held))
            for m in months
        ]
        n = len(path)

        growth = 1.0
        for _, r in path:
            growth *= (1.0 + r)
        rets = [r for _, r in path]
        mean = sum(rets) / n
        variance = sum((r - mean) ** 2 for r in rets) / (n - 1) if n > 1 else 0.0
        monthly_vol = math.sqrt(variance)

        annualisable = n >= MIN_MONTHS_TO_ANNUALISE
        cagr = (growth ** (MONTHS_PER_YEAR / n) - 1.0) if (annualisable and growth > 0) else None
        volatility = monthly_vol * math.sqrt(MONTHS_PER_YEAR) if annualisable else None

        # Sharpe against the cash series over the same months, not a constant.
        cash = series.get(CASH_ASSET) or {}
        excess = [r - cash.get(m, 0.0) for m, r in path if m in cash]
        sharpe = None
        if annualisable and len(excess) > 1:
            ex_mean = sum(excess) / len(excess)
            ex_var = sum((e - ex_mean) ** 2 for e in excess) / (len(excess) - 1)
            ex_vol = math.sqrt(ex_var)
            if ex_vol > 0:
                sharpe = round((ex_mean * MONTHS_PER_YEAR) / (ex_vol * math.sqrt(MONTHS_PER_YEAR)), 4)

        worst = min(path, key=lambda t: t[1])
        best = max(path, key=lambda t: t[1])

        confidence = (
            "reportable" if n >= MIN_MONTHS_FOR_CONFIDENCE
            else "thin" if annualisable
            else "too_short"
        )

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "label": label,
            "weights": {k: round(float(v), 6) for k, v in weights.items() if v > WEIGHT_TOLERANCE},
            "rebalance": rebalance,
            "window": {
                "first_month": months[0],
                "last_month": months[-1],
                "months": n,
                "years": round(n / MONTHS_PER_YEAR, 2),
                "limited_by": limiting,
                "limited_by_label": catalogue[limiting]["label"],
                "confidence": confidence,
                "is_narrowed": bool(
                    available_first and (months[0] > available_first or months[-1] < available_last)
                ),
                "available_first_month": available_first,
                "available_last_month": available_last,
                "excludes": _excluded_episodes(months[0], months[-1]),
            },
            "annualised_return": round(cagr, 6) if cagr is not None else None,
            "volatility": round(volatility, 6) if volatility is not None else None,
            "sharpe": sharpe,
            "total_growth": round(growth - 1.0, 6),
            "drawdown": _drawdown(path),
            "worst_month": {"month": worst[0], "return": round(worst[1], 6)},
            "best_month": {"month": best[0], "return": round(best[1], 6)},
            "rolling": [r for r in (_rolling(path, y) for y in ROLLING_YEARS) if r],
            "monthly_path": [{"month": m, "return": round(r, 6)} for m, r in path],
            "notes": _notes(
                confidence, n, catalogue[limiting], held, catalogue,
                excludes=_excluded_episodes(months[0], months[-1]),
             book_currency=book_currency),
        }
    except Exception as exc:
        log.exception("run_backtest failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def _join(items: list[str]) -> str:
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def _notes(
    confidence: str,
    months: int,
    limiting: dict,
    held: list[str],
    catalogue: dict,
    excludes: list[str] | None = None,
    book_currency: str | None = None,
) -> list[str]:
    notes: list[str] = []
    if confidence == "too_short":
        notes.append(
            f"Only {months} months of overlapping history — too few to state an "
            f"annual return or a Sharpe ratio, so those are left blank rather "
            f"than computed. Compounding a part-year move to a yearly rate is "
            f"arithmetic, not evidence."
        )
    elif confidence == "thin":
        notes.append(
            f"{months} months of overlapping history. The figures are real but "
            f"the window is short: a Sharpe ratio from this many observations "
            f"has a standard error wider than the number itself."
        )
    notes.append(
        f"The window is set by {limiting['label']}, which is the shortest "
        f"history in this mix ({limiting['first_month']} onward). Every other "
        f"holding is measured over that same window, not its own."
    )
    for asset in held:
        caveat = catalogue[asset].get("caveat")
        if caveat:
            notes.append(f"{catalogue[asset]['label']}: {caveat}")
    excludes = excludes or []
    if excludes:
        notes.append(
            "This window leaves out " + _join(excludes) + ". Choosing a range that "
            "misses the bad stretches is the most common way a backtest flatters a "
            "mix, so it is worth knowing which ones are outside it."
        )
    notes.append(
        "Returns are monthly and rebalanced monthly, gross of tax and of any "
        "cost beyond what is inside the funds themselves. Drawdowns measured on "
        "month-end values are a lower bound."
    )
    ccy = (book_currency or "").upper()
    if ccy and ccy != "EUR":
        notes.append(
            f"Sharpe is measured against the euro overnight rate over the same months, "
            f"because that is the cash series on file. This is a {ccy} book, so its "
            f"Sharpe against the {ccy} overnight rate would differ; that difference is "
            "not computed here. A fixed risk-free assumption would be a wrong answer "
            "rather than a simplification: rates moved from negative to above four "
            "percent inside this window."
        )
    else:
        notes.append(
            "Sharpe is measured against the euro overnight rate over the same "
            "months. Rates moved from negative to above four percent inside this "
            "window, so a fixed risk-free assumption would be a wrong answer rather "
            "than a simplification."
        )
    return notes
