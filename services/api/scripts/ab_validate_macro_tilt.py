#!/usr/bin/env python3
"""
ab_validate_macro_tilt.py — A/B validation harness for the Macro Desk scenario tilt.

Answers the standing "validate the tilt before trusting it" item with its OWN
read, as resolved outcomes accrue: does the regime tilt make the Lead Analyst's
scenario odds MORE accurate over realized outcomes?

THE A/B IS APPLES-TO-APPLES BY CONSTRUCTION
-------------------------------------------
Every verdict run with MACRO_SCENARIO_TILT_ENABLED=1 persists BOTH distributions
on the same row (commit 4e3ed830):
    analyst_research.checklist_json.macro_tilt = {
        pre:  {bull, base, bear},   # UNTILTED odds the LA authored
        post: {bull, base, bear},   # TILTED odds after the regime adjustment
        delta_bear_pp, rationale, signals
    }
So `pre` (untilted) and `post` (tilted) describe the SAME verdict, the SAME
scenario target prices, and the SAME realized outcome — the only thing that
differs is the probability vector. That is exactly the controlled comparison
needed: which probability vector was better calibrated against what happened.

OUTCOME RESOLUTION (reused from analyst_calibration)
----------------------------------------------------
We reuse `analyst_calibration._get_price_at_offset(conn, symbol, run_ts,
trading_days, region)` — the same function the weekly calibration job uses to
look up the realized close ~N trading days after a verdict (±5 calendar-day
window, Postgres + SQLite paths). The horizon is the verdict's own
`time_to_catalyst_days` (clamped to a sane band), defaulting to 90d when absent.
A verdict is SKIPPED (not scored) when not enough wall-clock time has elapsed,
or when no realized price is available yet.

SCORING METRIC (state it)
-------------------------
Two defensible metrics, selectable with --metric:

  brier (default) — Map the realized return to the scenario bucket it landed in:
        realized_price >= bull target  -> "bull"
        realized_price <= bear target  -> "bear"
        otherwise                      -> "base"
    Then score each distribution with multi-class Brier score against the
    one-hot realized bucket:  sum_k (p_k - y_k)^2  over k in {bull, base, bear}.
    LOWER is better. This rewards putting probability mass on the scenario that
    actually happened — the cleanest test of "did the tilt improve calibration".
    (Log-loss is also printed alongside as a secondary read.)

  ev — Probability-weighted expected price:
        EV = p_bull*bull_target + p_base*base_target + p_bear*bear_target
    Score = |EV - realized_price| / realized_price (abs pct error). LOWER is
    better. Tests whether the tilt moved the headline expectation closer to
    what happened. Requires the three scenario targets on the row.

For BOTH metrics we score pre (untilted) and post (tilted) with the IDENTICAL
metric against the IDENTICAL realized outcome, then compare.

AGGREGATION + HONEST SMALL-n
----------------------------
  - mean score post (tilted) vs mean score pre (untilted)
  - n resolved, win-rate (how often post beat pre), ties
  - a verdict LINE: tilt improves / neutral / degrades calibration over n.
  - If n_resolved < --min-n (default 20): we DO NOT print a verdict. We print
    "ACCRUING — n resolved=X (need ~20-30 for a read); the tilted-verdict set
    grows as event-driven reanalysis re-runs names" and still show the
    per-verdict table + the DIRECTIONAL distribution stats (how much the tilt
    moves the odds, by sector / regime) so there is an immediate directional
    read even at n~1.

Read-only. Never raises. Optional --json writes a machine-readable dump.

RUN ON PROD (no deploy — pipe over stdin):
    fly ssh console -a api-morning-silence-6501 \
      -C "/bin/sh -lc 'cd /app && PYTHONPATH=. python3 -'" \
      < scripts/ab_validate_macro_tilt.py

Or with flags (copy the file up first, or run the committed copy on the box):
    fly ssh console -a api-morning-silence-6501 \
      -C "/bin/sh -lc 'cd /app && PYTHONPATH=. python3 scripts/ab_validate_macro_tilt.py --metric brier --min-elapsed-days 45'"

SELF-TEST (no DB, synthetic verdicts with known answers):
    PYTHONPATH=. python3 scripts/ab_validate_macro_tilt.py --selftest

Flags:
    --since YYYY-MM-DD     only verdicts with run_ts >= this date
    --min-elapsed-days N   only score verdicts whose run_ts is >= N days old
                           (so the outcome window has had time to resolve).
                           Default 0 (use each verdict's own horizon to decide).
    --metric brier|ev      scoring metric (default brier)
    --min-n N              n_resolved below this -> ACCRUING, no verdict (default 20)
    --default-horizon N    fallback scenario horizon in calendar days when a
                           verdict lacks time_to_catalyst_days (default 90)
    --region us            region filter (default us)
    --json PATH            also write a JSON dump of per-verdict scores
    --selftest             run the offline self-test and exit
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone, timedelta
from typing import Any

# ── tunable defaults ───────────────────────────────────────────────────────
_DEFAULT_HORIZON_DAYS = 90          # fallback when no time_to_catalyst_days
_HORIZON_MIN_DAYS = 21              # clamp: ignore absurdly short catalysts
_HORIZON_MAX_DAYS = 365             # clamp: ignore absurdly long catalysts
_DEFAULT_MIN_N = 20                 # below this -> ACCRUING, no verdict
# A material mean-score gap below which we call it "neutral" rather than a win
# for either side (avoids declaring a winner on noise).
_BRIER_NEUTRAL_BAND = 0.01
_EV_NEUTRAL_BAND = 0.005


# ── small helpers (pure, testable) ─────────────────────────────────────────

def _f(v: Any) -> float | None:
    try:
        if v is None:
            return None
        x = float(v)
        if x != x:  # NaN
            return None
        return x
    except (TypeError, ValueError):
        return None


def _normalize_dist(d: dict | None) -> dict | None:
    """Return {bull, base, bear} summing to 1.0, or None if not a valid triad."""
    if not isinstance(d, dict):
        return None
    bull, base, bear = _f(d.get("bull")), _f(d.get("base")), _f(d.get("bear"))
    if bull is None or base is None or bear is None:
        return None
    total = bull + base + bear
    if total <= 0:
        return None
    return {"bull": bull / total, "base": base / total, "bear": bear / total}


def realized_bucket(
    realized_price: float, bull_t: float, base_t: float, bear_t: float
) -> str:
    """Which scenario did the realized price land in?

    >= bull target -> bull ; <= bear target -> bear ; else base.
    Robust to targets that are not strictly ordered (uses max/min of the
    bull/bear pair so a mislabeled row can't silently misclassify).
    """
    hi = max(bull_t, bear_t)
    lo = min(bull_t, bear_t)
    if realized_price >= hi:
        return "bull"
    if realized_price <= lo:
        return "bear"
    return "base"


def brier_score(dist: dict, bucket: str) -> float:
    """Multi-class Brier: sum_k (p_k - y_k)^2 over {bull, base, bear}. Lower=better.

    Range [0, 2]. 0 = put 100% on the realized bucket.
    """
    y = {"bull": 0.0, "base": 0.0, "bear": 0.0}
    y[bucket] = 1.0
    return sum((dist[k] - y[k]) ** 2 for k in ("bull", "base", "bear"))


def log_loss(dist: dict, bucket: str, eps: float = 1e-9) -> float:
    """Negative log-likelihood of the realized bucket. Lower=better."""
    p = max(eps, min(1.0, dist.get(bucket, 0.0)))
    return -math.log(p)


def expected_price(dist: dict, bull_t: float, base_t: float, bear_t: float) -> float:
    return dist["bull"] * bull_t + dist["base"] * base_t + dist["bear"] * bear_t


def ev_abs_pct_error(
    dist: dict, realized_price: float, bull_t: float, base_t: float, bear_t: float
) -> float | None:
    """|EV - realized| / realized. Lower=better. None if realized<=0."""
    if realized_price <= 0:
        return None
    ev = expected_price(dist, bull_t, base_t, bear_t)
    return abs(ev - realized_price) / realized_price


def score_pair(
    pre: dict,
    post: dict,
    realized_price: float,
    targets: dict | None,
    metric: str,
) -> dict | None:
    """Score the pre (untilted) and post (tilted) distributions with the same
    metric against the same realized outcome.

    Returns a dict with the two scores + bookkeeping, or None when the row
    lacks what the chosen metric needs (e.g. ev with no targets).
    """
    pre_n = _normalize_dist(pre)
    post_n = _normalize_dist(post)
    if pre_n is None or post_n is None:
        return None

    if metric == "brier":
        if not targets:
            return None
        bull_t = _f(targets.get("bull"))
        base_t = _f(targets.get("base"))
        bear_t = _f(targets.get("bear"))
        if bull_t is None or base_t is None or bear_t is None:
            return None
        bucket = realized_bucket(realized_price, bull_t, base_t, bear_t)
        return {
            "metric": "brier",
            "bucket": bucket,
            "pre_score": brier_score(pre_n, bucket),
            "post_score": brier_score(post_n, bucket),
            "pre_logloss": log_loss(pre_n, bucket),
            "post_logloss": log_loss(post_n, bucket),
        }

    if metric == "ev":
        if not targets:
            return None
        bull_t = _f(targets.get("bull"))
        base_t = _f(targets.get("base"))
        bear_t = _f(targets.get("bear"))
        if bull_t is None or base_t is None or bear_t is None:
            return None
        pre_e = ev_abs_pct_error(pre_n, realized_price, bull_t, base_t, bear_t)
        post_e = ev_abs_pct_error(post_n, realized_price, bull_t, base_t, bear_t)
        if pre_e is None or post_e is None:
            return None
        return {
            "metric": "ev",
            "bucket": realized_bucket(realized_price, bull_t, base_t, bear_t),
            "pre_score": pre_e,
            "post_score": post_e,
            "pre_ev": expected_price(pre_n, bull_t, base_t, bear_t),
            "post_ev": expected_price(post_n, bull_t, base_t, bear_t),
        }

    return None


def _resolve_horizon_days(time_to_catalyst_days: Any, default_horizon: int) -> int:
    """Pick the scenario horizon (calendar days) for an outcome lookup."""
    n = _f(time_to_catalyst_days)
    if n is None or n <= 0:
        n = float(default_horizon)
    return int(max(_HORIZON_MIN_DAYS, min(_HORIZON_MAX_DAYS, n)))


# ── aggregation (pure, testable) ───────────────────────────────────────────

def aggregate(scored: list[dict], metric: str, min_n: int) -> dict:
    """Aggregate per-verdict scores into the headline read.

    `scored` items each have pre_score / post_score (lower=better for both
    metrics). Returns the means, win-rate, n, and a verdict line — or an
    ACCRUING line when n < min_n.
    """
    n = len(scored)
    if n == 0:
        return {
            "n": 0,
            "accruing": True,
            "headline": "ACCRUING — n resolved=0 (no tilted verdicts have a "
            "resolvable outcome yet). The tilted-verdict set grows as "
            "event-driven reanalysis re-runs names.",
        }

    pre_scores = [s["pre_score"] for s in scored]
    post_scores = [s["post_score"] for s in scored]
    mean_pre = sum(pre_scores) / n
    mean_post = sum(post_scores) / n

    # Win-rate: how often the tilt (post) was strictly better (lower) than pre.
    post_wins = sum(1 for s in scored if s["post_score"] < s["pre_score"] - 1e-12)
    pre_wins = sum(1 for s in scored if s["pre_score"] < s["post_score"] - 1e-12)
    ties = n - post_wins - pre_wins

    band = _BRIER_NEUTRAL_BAND if metric == "brier" else _EV_NEUTRAL_BAND
    improvement = mean_pre - mean_post  # positive = tilt lowered mean error

    out = {
        "n": n,
        "accruing": n < min_n,
        "metric": metric,
        "mean_pre": mean_pre,
        "mean_post": mean_post,
        "improvement": improvement,
        "post_win_rate": post_wins / n,
        "post_wins": post_wins,
        "pre_wins": pre_wins,
        "ties": ties,
    }

    if n < min_n:
        out["headline"] = (
            f"ACCRUING — n resolved={n} (need ~{min_n}-30 for a read). "
            "The tilted-verdict set grows as event-driven reanalysis re-runs "
            "names. Directional distribution stats below are an early read only."
        )
        return out

    # Enough data for a verdict.
    if abs(improvement) < band:
        verdict = (
            f"NEUTRAL — the regime tilt did not materially change calibration "
            f"over n={n} resolved (mean {metric} pre={mean_pre:.4f} vs "
            f"post={mean_post:.4f}, |delta|<{band})."
        )
    elif improvement > 0:
        verdict = (
            f"TILT IMPROVES calibration over n={n} resolved (mean {metric} "
            f"{mean_pre:.4f} -> {mean_post:.4f}; tilt won {post_wins}/{n}, "
            f"{100*post_wins/n:.0f}% win-rate)."
        )
    else:
        verdict = (
            f"TILT DEGRADES calibration over n={n} resolved (mean {metric} "
            f"{mean_pre:.4f} -> {mean_post:.4f}; tilt won only {post_wins}/{n}, "
            f"{100*post_wins/n:.0f}% win-rate)."
        )
    out["headline"] = verdict
    return out


def directional_stats(rows: list[dict]) -> dict:
    """Directional read even at low n: how much the tilt moves the odds, and
    in which direction, broken out by sector / regime. Pure over the loaded
    rows (each row has pre, post, sector, regime, delta_bear_pp)."""
    from collections import defaultdict

    n = len(rows)
    deltas = [_f(r.get("delta_bear_pp")) for r in rows]
    deltas = [d for d in deltas if d is not None]

    by_sector: dict[str, list[float]] = defaultdict(list)
    by_regime: dict[str, list[float]] = defaultdict(list)
    bearish = bullish = flat = 0
    for r in rows:
        d = _f(r.get("delta_bear_pp"))
        if d is None:
            continue
        if d > 0.05:
            bearish += 1
        elif d < -0.05:
            bullish += 1
        else:
            flat += 1
        by_sector[r.get("sector") or "Unknown"].append(d)
        by_regime[r.get("regime") or "unknown"].append(d)

    def _summ(m: dict[str, list[float]]) -> dict[str, dict]:
        return {
            k: {
                "n": len(v),
                "mean_delta_bear_pp": round(sum(v) / len(v), 2) if v else 0.0,
            }
            for k, v in sorted(m.items())
        }

    return {
        "n_with_tilt": n,
        "mean_abs_delta_bear_pp": round(sum(abs(d) for d in deltas) / len(deltas), 2) if deltas else 0.0,
        "mean_delta_bear_pp": round(sum(deltas) / len(deltas), 2) if deltas else 0.0,
        "n_bearish_tilt": bearish,
        "n_bullish_tilt": bullish,
        "n_flat": flat,
        "by_sector": _summ(by_sector),
        "by_regime": _summ(by_regime),
    }


# ── DB loading (impure; isolated so the pure scorers stay testable) ────────

def _load_tilted_verdicts(
    conn, since: str | None, region: str
) -> list[dict]:
    """Pull all analyst_research rows that carry a macro_tilt (pre+post).

    Returns one dict per row with the fields the scorer needs. Never raises;
    returns [] on any error.
    """
    from sqlalchemy import text

    try:
        params: dict[str, Any] = {"region": region}
        since_clause = ""
        if since:
            since_clause = " AND run_ts >= :since"
            params["since"] = since
        # checklist_json->'macro_tilt' IS NOT NULL filters to tilted rows.
        # We pull checklist_json, target_range, price_snapshot whole and parse
        # in Python so the script works identically on Postgres + SQLite.
        rows = conn.execute(text(f"""
            SELECT symbol, run_ts, region, checklist_json, target_range, price_snapshot
            FROM analyst_research
            WHERE region = :region
              {since_clause}
              AND checklist_json IS NOT NULL
            ORDER BY run_ts ASC
        """), params).fetchall()
    except Exception as e:
        print(f"  [warn] failed to load analyst_research rows: {e}", file=sys.stderr)
        return []

    out: list[dict] = []
    for r in rows:
        try:
            ck = _as_dict(r._mapping.get("checklist_json"))
            if not ck:
                continue
            mt = ck.get("macro_tilt")
            if not isinstance(mt, dict):
                continue
            pre = mt.get("pre")
            post = mt.get("post")
            if not isinstance(pre, dict) or not isinstance(post, dict):
                continue

            tr = _as_dict(r._mapping.get("target_range")) or {}
            ps = _as_dict(r._mapping.get("price_snapshot")) or {}

            # scenario targets: target_range carries target_low/base/high.
            targets = None
            t_low = _f(tr.get("target_low"))
            t_base = _f(tr.get("target_base"))
            t_high = _f(tr.get("target_high"))
            if t_low is not None and t_base is not None and t_high is not None:
                # bull=high, bear=low (high price = bull scenario).
                targets = {"bull": t_high, "base": t_base, "bear": t_low}

            entry_price = _f(ps.get("price"))

            out.append({
                "symbol": r._mapping.get("symbol"),
                "run_ts": r._mapping.get("run_ts"),
                "region": r._mapping.get("region") or region,
                "pre": pre,
                "post": post,
                "delta_bear_pp": _f(mt.get("delta_bear_pp")),
                "rationale": mt.get("rationale"),
                "sector": ck.get("sector"),
                "regime": _regime_from_rationale(mt.get("rationale")),
                "targets": targets,
                "entry_price": entry_price,
                "time_to_catalyst_days": ck.get("time_to_catalyst_days"),
            })
        except Exception:
            # never let one bad row abort the load
            continue
    return out


def _as_dict(v: Any) -> dict | None:
    """checklist_json / target_range arrive as dict (Postgres JSONB) or str
    (SQLite TEXT). Coerce to dict; None on failure."""
    if v is None:
        return None
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            d = json.loads(v)
            return d if isinstance(d, dict) else None
        except Exception:
            return None
    return None


def _regime_from_rationale(rationale: Any) -> str | None:
    """The tilt rationale starts with '<regime>: ...' — cheap extraction for
    the directional by-regime breakout (the regime isn't stored separately)."""
    if not isinstance(rationale, str) or ":" not in rationale:
        return None
    head = rationale.split(":", 1)[0].strip()
    return head[:40] or None


def _run_ts_to_dt(run_ts: Any) -> datetime | None:
    if isinstance(run_ts, datetime):
        return run_ts if run_ts.tzinfo else run_ts.replace(tzinfo=timezone.utc)
    if isinstance(run_ts, str):
        try:
            dt = datetime.fromisoformat(run_ts.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            return None
    return None


# ── main report ────────────────────────────────────────────────────────────

def run_report(args) -> dict:
    """Load, resolve outcomes, score, aggregate. Never raises. Returns a dict
    (also printed)."""
    from app.db import get_engine
    from app.engines.analyst_calibration import _get_price_at_offset

    eng = get_engine()
    now = datetime.now(timezone.utc)

    with eng.connect() as conn:
        rows = _load_tilted_verdicts(conn, args.since, args.region)

        scored: list[dict] = []
        skipped_not_elapsed = 0
        skipped_no_price = 0
        skipped_no_score = 0

        for row in rows:
            run_dt = _run_ts_to_dt(row["run_ts"])
            if run_dt is None:
                skipped_no_score += 1
                continue

            horizon_cal = _resolve_horizon_days(
                row["time_to_catalyst_days"], args.default_horizon
            )
            elapsed = (now - run_dt).days

            # Gate 1: enough wall-clock time to have an outcome?
            min_elapsed = max(args.min_elapsed_days, horizon_cal)
            if elapsed < min_elapsed:
                skipped_not_elapsed += 1
                continue

            # Resolve realized price ~horizon trading days after run_ts.
            # _get_price_at_offset takes TRADING days; convert calendar->trading.
            trading_days = int(horizon_cal * 252 / 365)
            realized = None
            try:
                realized = _get_price_at_offset(
                    conn, row["symbol"], _iso(run_dt), trading_days, row["region"]
                )
            except Exception:
                realized = None
            if realized is None:
                skipped_no_price += 1
                continue

            sc = score_pair(
                row["pre"], row["post"], realized, row["targets"], args.metric
            )
            if sc is None:
                skipped_no_score += 1
                continue

            sc.update({
                "symbol": row["symbol"],
                "run_ts": _iso(run_dt),
                "sector": row["sector"],
                "regime": row["regime"],
                "horizon_cal_days": horizon_cal,
                "realized_price": round(realized, 2),
                "entry_price": row["entry_price"],
                "delta_bear_pp": row["delta_bear_pp"],
            })
            scored.append(sc)

    agg = aggregate(scored, args.metric, args.min_n)
    direction = directional_stats(rows)

    _print_report(
        rows=rows,
        scored=scored,
        agg=agg,
        direction=direction,
        metric=args.metric,
        skipped={
            "not_elapsed": skipped_not_elapsed,
            "no_price": skipped_no_price,
            "no_score": skipped_no_score,
        },
    )

    result = {
        "metric": args.metric,
        "n_tilted_rows": len(rows),
        "n_resolved": len(scored),
        "aggregate": agg,
        "directional": direction,
        "per_verdict": scored,
    }
    if args.json:
        try:
            with open(args.json, "w") as f:
                json.dump(result, f, indent=2, default=str)
            print(f"\n  JSON dump -> {args.json}")
        except Exception as e:
            print(f"  [warn] could not write --json {args.json}: {e}", file=sys.stderr)
    return result


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _print_report(rows, scored, agg, direction, metric, skipped) -> None:
    print("=" * 78)
    print("  A/B VALIDATION — Macro Desk scenario tilt (tilted/post vs untilted/pre)")
    print("=" * 78)
    print(f"  metric            : {metric}  ({'lower=better, multi-class Brier' if metric=='brier' else 'lower=better, |EV-realized|/realized'})")
    print(f"  tilted rows found : {len(rows)}")
    print(f"  resolved (scored) : {len(scored)}")
    print(f"  skipped           : not-elapsed={skipped['not_elapsed']}  "
          f"no-price={skipped['no_price']}  no-score={skipped['no_score']}")
    print()

    # Per-verdict table (always shown — the immediate read).
    if scored:
        print("  Per-verdict scores (pre=untilted, post=tilted; lower=better):")
        print(f"    {'SYMBOL':<8} {'RUN_TS':<11} {'SECTOR':<16} {'BUCKET':<6} "
              f"{'PRE':>8} {'POST':>8} {'WIN':>5} {'dBEARpp':>8}")
        print("    " + "-" * 74)
        for s in scored:
            win = "post" if s["post_score"] < s["pre_score"] - 1e-12 else (
                "pre" if s["pre_score"] < s["post_score"] - 1e-12 else "tie")
            print(
                f"    {str(s['symbol'])[:8]:<8} "
                f"{str(s['run_ts'])[:10]:<11} "
                f"{str(s.get('sector') or '')[:16]:<16} "
                f"{str(s.get('bucket') or '')[:6]:<6} "
                f"{s['pre_score']:>8.4f} {s['post_score']:>8.4f} {win:>5} "
                f"{(s.get('delta_bear_pp') if s.get('delta_bear_pp') is not None else 0.0):>+8.1f}"
            )
        print()

    # Directional distribution stats (immediate read even at n~1).
    print("  Directional tilt stats (how much the regime moves the odds):")
    print(f"    rows with a tilt        : {direction['n_with_tilt']}")
    print(f"    mean |delta bear|       : {direction['mean_abs_delta_bear_pp']:+.2f} pp")
    print(f"    mean delta bear (signed): {direction['mean_delta_bear_pp']:+.2f} pp "
          f"({'net bearish' if direction['mean_delta_bear_pp']>0 else 'net bullish' if direction['mean_delta_bear_pp']<0 else 'flat'})")
    print(f"    bearish / bullish / flat: {direction['n_bearish_tilt']} / "
          f"{direction['n_bullish_tilt']} / {direction['n_flat']}")
    if direction["by_sector"]:
        print("    by sector (mean delta bear pp):")
        for sec, st in direction["by_sector"].items():
            print(f"        {str(sec)[:24]:<24} {st['mean_delta_bear_pp']:>+7.2f}  (n={st['n']})")
    if direction["by_regime"]:
        print("    by regime (mean delta bear pp):")
        for reg, st in direction["by_regime"].items():
            print(f"        {str(reg)[:24]:<24} {st['mean_delta_bear_pp']:>+7.2f}  (n={st['n']})")
    print()

    # Headline.
    print("-" * 78)
    if not agg.get("accruing") and agg.get("n"):
        print(f"  mean {metric}: pre(untilted)={agg['mean_pre']:.4f}  "
              f"post(tilted)={agg['mean_post']:.4f}  "
              f"improvement={agg['improvement']:+.4f}")
        print(f"  win-rate (tilt better): {100*agg['post_win_rate']:.0f}%  "
              f"(post {agg['post_wins']} / pre {agg['pre_wins']} / tie {agg['ties']})")
    print(f"  >>> {agg['headline']}")
    print("=" * 78)


# ── self-test (offline, no DB) ─────────────────────────────────────────────

def _selftest() -> int:
    """Synthetic verdicts with known pre/post + constructed realized outcomes.
    Asserts the scorer picks the better-calibrated distribution, small-n prints
    ACCRUING (not a verdict), and nothing raises on missing data.
    """
    print("Running self-test (offline, synthetic) ...")
    ok = True

    def check(name: str, cond: bool):
        nonlocal ok
        status = "PASS" if cond else "FAIL"
        if not cond:
            ok = False
        print(f"  [{status}] {name}")

    targets = {"bull": 120.0, "base": 100.0, "bear": 80.0}

    # 1) Realized = 122 (>= bull target -> bull bucket). The "post" dist puts
    #    MORE mass on bull -> should be better (lower Brier).
    pre = {"bull": 0.30, "base": 0.50, "bear": 0.20}
    post = {"bull": 0.55, "base": 0.35, "bear": 0.10}
    sc = score_pair(pre, post, 122.0, targets, "brier")
    check("brier: realized in bull bucket", sc is not None and sc["bucket"] == "bull")
    check("brier: post (bull-heavy) beats pre when bull happens",
          sc is not None and sc["post_score"] < sc["pre_score"])

    # 2) Realized = 78 (<= bear target -> bear bucket). The SAME post dist
    #    (bull-heavy) should now be WORSE than pre — proves the scorer follows
    #    the outcome, not a fixed preference for "post".
    sc2 = score_pair(pre, post, 78.0, targets, "brier")
    check("brier: realized in bear bucket", sc2 is not None and sc2["bucket"] == "bear")
    check("brier: post (bull-heavy) loses when bear happens",
          sc2 is not None and sc2["post_score"] > sc2["pre_score"])

    # 3) EV metric: realized 100 = base target exactly. The dist whose EV is
    #    closest to 100 wins. post puts more on bull => EV higher => farther
    #    from 100 here, so pre should win.
    sc3 = score_pair(pre, post, 100.0, targets, "ev")
    check("ev: scorer returns a result with targets",
          sc3 is not None and "pre_ev" in sc3 and "post_ev" in sc3)
    check("ev: distribution with EV closer to realized wins",
          sc3 is not None and (abs(sc3["pre_ev"] - 100.0) < abs(sc3["post_ev"] - 100.0)) == (sc3["pre_score"] < sc3["post_score"]))

    # 4) Missing data: ev with no targets -> None (never raises).
    check("ev: no targets -> None (no raise)",
          score_pair(pre, post, 100.0, None, "ev") is None)
    check("brier: degenerate dist (sum 0) -> None (no raise)",
          score_pair({"bull": 0, "base": 0, "bear": 0}, post, 100.0, targets, "brier") is None)

    # 5) Aggregation: a clearly tilt-improving synthetic set yields the
    #    IMPROVES verdict at n >= min_n.
    improving = []
    for _ in range(25):
        s = score_pair(pre, post, 122.0, targets, "brier")  # post always wins here
        improving.append(s)
    agg = aggregate(improving, "brier", min_n=20)
    check("aggregate: improving set -> not accruing at n>=min_n",
          agg.get("accruing") is False)
    check("aggregate: improving set -> 'IMPROVES' verdict",
          "IMPROVES" in agg.get("headline", ""))
    check("aggregate: improving set -> 100% win-rate", agg.get("post_win_rate") == 1.0)

    # 6) Small-n -> ACCRUING, no verdict (the honest path).
    agg_small = aggregate(improving[:3], "brier", min_n=20)
    check("aggregate: small n -> accruing flag set", agg_small.get("accruing") is True)
    check("aggregate: small n -> headline says ACCRUING (no verdict word)",
          "ACCRUING" in agg_small.get("headline", "")
          and "IMPROVES" not in agg_small.get("headline", ""))

    # 7) Empty -> n=0 accruing, never raises.
    agg_empty = aggregate([], "brier", min_n=20)
    check("aggregate: empty -> n=0 accruing", agg_empty.get("n") == 0 and agg_empty.get("accruing"))

    # 8) realized_bucket robust to unordered targets.
    check("realized_bucket: handles swapped bull/bear targets",
          realized_bucket(122.0, 80.0, 100.0, 120.0) == "bull")

    # 9) directional_stats never raises on sparse rows.
    ds = directional_stats([
        {"delta_bear_pp": 3.0, "sector": "Energy", "regime": "late_cycle: x"},
        {"delta_bear_pp": -2.0, "sector": "Technology", "regime": "late_cycle: x"},
        {"delta_bear_pp": None, "sector": None, "regime": None},
    ])
    check("directional_stats: counts bearish/bullish", ds["n_bearish_tilt"] == 1 and ds["n_bullish_tilt"] == 1)

    print()
    print("SELF-TEST:", "ALL PASS" if ok else "FAILURES PRESENT")
    return 0 if ok else 1


# ── entry point ────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", default=None, help="ISO date 'YYYY-MM-DD' — only verdicts with run_ts >= this")
    ap.add_argument("--min-elapsed-days", type=int, default=0,
                    help="only score verdicts whose run_ts is >= N days old (default 0: use each verdict's horizon)")
    ap.add_argument("--metric", choices=["brier", "ev"], default="brier", help="scoring metric (default brier)")
    ap.add_argument("--min-n", type=int, default=_DEFAULT_MIN_N,
                    help=f"n_resolved below this -> ACCRUING, no verdict (default {_DEFAULT_MIN_N})")
    ap.add_argument("--default-horizon", type=int, default=_DEFAULT_HORIZON_DAYS,
                    help=f"fallback scenario horizon in calendar days (default {_DEFAULT_HORIZON_DAYS})")
    ap.add_argument("--region", default="us", help="region filter (default us)")
    ap.add_argument("--json", default=None, help="also write a JSON dump to this path")
    ap.add_argument("--selftest", action="store_true", help="run offline self-test and exit")
    args = ap.parse_args()

    if args.selftest:
        return _selftest()

    try:
        run_report(args)
        return 0
    except Exception as e:
        # Never raise to the shell — print and exit 0 (read-only diagnostic).
        print(f"[error] ab_validate_macro_tilt failed: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
