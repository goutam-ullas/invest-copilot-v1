# app/evals/rank_ic_probe.py
"""Sprint-1 E1.1 — cross-sectional rank-IC probe (HARNESS-ONLY).

Screens the inversion-informed ANALYST POD (seat_impl="analyst_v3") against the
current price-blind persona NOTCH-GRADER seats, PAIRED, on the same names +
anchors, through the SAME downstream aggregator + kernel (run_engine_pit).

Three arms per (symbol, anchor):
  - spine   : run_llm=False, seat_impl="notch"     (deterministic-only floor)
  - notch   : run_llm=True,  seat_impl="notch"     (current LLM persona seats)
  - analyst : run_llm=True,  seat_impl="analyst_v3"(inversion-informed pod)

Implied return per name = run_engine_pit's `upside_pct` (skip abstained/None).
Realized = `realized_365d_return`. Per anchor, per arm: cross-sectional Spearman
rank-IC of implied vs realized across the PAIRED universe (names present in ALL
arms). Reports per-anchor rank-IC, ΔrankIC(notch-spine), ΔrankIC(analyst-spine),
ΔrankIC(analyst-notch), pooled means, and a sign test across anchors.

CLI:
  python -m app.evals.rank_ic_probe --dry-run          # free, stubs LLM arms
  python -m app.evals.rank_ic_probe --json
  python -m app.evals.rank_ic_probe --symbols AAPL,MSFT --anchors 2023-01-03

--dry-run stubs the LLM arms with a deterministic fake so the plumbing tests
free. WITHOUT --dry-run this issues PAID LLM calls; a cost estimate is printed
first and requires --yes to proceed.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
from typing import Any, Callable

log = logging.getLogger(__name__)

REALIZED_KEY = "realized_365d_return"

_DEFAULT_SYMBOLS = ["AAPL", "MSFT", "GOOGL", "NVDA", "META", "AMZN"]
_DEFAULT_ANCHORS = ["2023-01-03"]

ARMS = ("spine", "notch", "analyst")

# LLM-call estimate: notch arm = 4-5 LLM seats/name, analyst arm = 2 seats/name.
_NOTCH_CALLS_PER_NAME = 4
_ANALYST_CALLS_PER_NAME = 2


# ---------------------------------------------------------------------------
# Rank correlation — scipy.stats.spearmanr if available, else numpy fallback
# ---------------------------------------------------------------------------

# Resolve scipy ONCE at import time — NOT inside _spearman. A failing
# `from scipy.stats import spearmanr` per call cost ~80s of importlib machinery
# in bootstrap hot loops (91k attempts). Cache the callable (or None) here.
try:  # pragma: no cover - availability differs by env
    from scipy.stats import spearmanr as _SCIPY_SPEARMANR  # type: ignore
except Exception:
    _SCIPY_SPEARMANR = None


def _spearman(x: list[float], y: list[float]) -> float | None:
    """Spearman rank correlation. None if < 2 usable points or zero variance."""
    if len(x) != len(y) or len(x) < 2:
        return None
    if _SCIPY_SPEARMANR is not None:
        try:
            rho, _ = _SCIPY_SPEARMANR(x, y)
            if rho is None or (isinstance(rho, float) and math.isnan(rho)):
                return None
            return float(rho)
        except Exception:
            pass
    return _spearman_numpy(x, y)


def _rankdata(a: list[float]) -> list[float]:
    """Average-rank of each element (ties → mean rank), 1-based."""
    order = sorted(range(len(a)), key=lambda i: a[i])
    ranks = [0.0] * len(a)
    i = 0
    while i < len(a):
        j = i
        while j + 1 < len(a) and a[order[j + 1]] == a[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0  # 1-based average rank
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def _spearman_numpy(x: list[float], y: list[float]) -> float | None:
    """Spearman = Pearson on the ranks. Pure-python (numpy not required)."""
    rx = _rankdata(x)
    ry = _rankdata(y)
    n = len(rx)
    mx = sum(rx) / n
    my = sum(ry) / n
    cov = sum((rx[i] - mx) * (ry[i] - my) for i in range(n))
    vx = sum((rx[i] - mx) ** 2 for i in range(n))
    vy = sum((ry[i] - my) ** 2 for i in range(n))
    if vx <= 0 or vy <= 0:
        return None
    return cov / math.sqrt(vx * vy)


# ---------------------------------------------------------------------------
# Paired universe + per-anchor rank-IC
# ---------------------------------------------------------------------------

def _paired_universe(arm_rows: dict[str, dict[str, dict]]) -> list[str]:
    """Symbols present (with a usable implied+realized) in ALL arms."""
    sets = []
    for arm in ARMS:
        rows = arm_rows.get(arm, {})
        usable = {sym for sym, r in rows.items()
                  if r.get("implied") is not None and r.get("realized") is not None}
        sets.append(usable)
    if not sets:
        return []
    common = set.intersection(*sets) if sets else set()
    return sorted(common)


def _anchor_rank_ic(arm_rows: dict[str, dict[str, dict]]) -> dict:
    """Per-arm rank-IC over the PAIRED universe for one anchor."""
    universe = _paired_universe(arm_rows)
    out: dict[str, Any] = {"universe": universe, "n": len(universe), "ic": {}}
    if len(universe) < 2:
        out["ic"] = {arm: None for arm in ARMS}
        out["delta"] = {"notch_minus_spine": None, "analyst_minus_spine": None,
                        "analyst_minus_notch": None}
        return out
    for arm in ARMS:
        rows = arm_rows.get(arm, {})
        implied = [rows[s]["implied"] for s in universe]
        realized = [rows[s]["realized"] for s in universe]
        out["ic"][arm] = _spearman(implied, realized)
    ic = out["ic"]

    def _d(a: str, b: str) -> float | None:
        if ic.get(a) is None or ic.get(b) is None:
            return None
        return ic[a] - ic[b]

    out["delta"] = {
        "notch_minus_spine": _d("notch", "spine"),
        "analyst_minus_spine": _d("analyst", "spine"),
        "analyst_minus_notch": _d("analyst", "notch"),
    }
    return out


def _sign_test(deltas: list[float | None]) -> dict:
    """Simple sign test across anchors: count positive vs negative ΔrankIC and a
    two-sided binomial p under H0: p(pos)=0.5."""
    vals = [d for d in deltas if d is not None and d != 0.0]
    n = len(vals)
    pos = sum(1 for d in vals if d > 0)
    neg = n - pos
    p = _binom_two_sided(pos, n) if n else None
    return {"n": n, "positive": pos, "negative": neg, "p_value": p}


def _binom_two_sided(k: int, n: int, p: float = 0.5) -> float:
    """Two-sided binomial p-value for k successes in n trials under p=0.5."""
    if n == 0:
        return 1.0

    def _pmf(i: int) -> float:
        return math.comb(n, i) * (p ** i) * ((1 - p) ** (n - i))

    obs = _pmf(k)
    total = sum(_pmf(i) for i in range(n + 1) if _pmf(i) <= obs + 1e-12)
    return min(1.0, total)


# ---------------------------------------------------------------------------
# The probe
# ---------------------------------------------------------------------------

def run_rank_ic_probe(symbols: list[str], anchors: list[str], region: str = "us",
                      arms: tuple[str, ...] = ARMS, conn: Any = None,
                      run_engine_pit: Callable | None = None) -> dict:
    """For each (symbol, anchor) run run_engine_pit per arm; collect implied
    (upside_pct) + realized (365d), compute per-anchor paired rank-IC, deltas,
    pooled means and a sign test. Returns a structured dict.

    `run_engine_pit` is injectable for testing/dry-run; defaults to the real one.
    """
    if run_engine_pit is None:
        from .pit_backtest import run_engine_pit as _rep
        run_engine_pit = _rep

    arm_cfg = {
        "spine": {"run_llm": False, "seat_impl": "notch"},
        "notch": {"run_llm": True, "seat_impl": "notch"},
        "analyst": {"run_llm": True, "seat_impl": "analyst_v3"},
    }
    arms = tuple(a for a in arms if a in arm_cfg)

    per_anchor: list[dict] = []
    for anchor in anchors:
        # arm_rows[arm][symbol] = {"implied":.., "realized":..}
        arm_rows: dict[str, dict[str, dict]] = {a: {} for a in arms}
        for sym in symbols:
            for arm in arms:
                cfg = arm_cfg[arm]
                try:
                    res = run_engine_pit(sym, anchor, region, conn=conn,
                                         run_llm=cfg["run_llm"],
                                         seat_impl=cfg["seat_impl"])
                except Exception as e:
                    log.warning("run_engine_pit(%s@%s,%s) failed: %s",
                                sym, anchor, arm, e)
                    res = {}
                implied = res.get("upside_pct")
                realized = res.get(REALIZED_KEY)
                if res.get("abstained"):
                    implied = None
                arm_rows[arm][sym] = {"implied": implied, "realized": realized}
        anchor_res = _anchor_rank_ic(arm_rows)
        anchor_res["anchor"] = anchor
        per_anchor.append(anchor_res)

    # pooled means of per-anchor rank-IC + deltas
    def _mean(vals: list[float | None]) -> float | None:
        xs = [v for v in vals if v is not None]
        return sum(xs) / len(xs) if xs else None

    pooled_ic = {arm: _mean([a["ic"].get(arm) for a in per_anchor])
                 for arm in arms}
    pooled_delta = {
        key: _mean([a["delta"].get(key) for a in per_anchor])
        for key in ("notch_minus_spine", "analyst_minus_spine",
                    "analyst_minus_notch")
    }
    sign = {
        key: _sign_test([a["delta"].get(key) for a in per_anchor])
        for key in ("notch_minus_spine", "analyst_minus_spine",
                    "analyst_minus_notch")
    }

    return {
        "ok": True,
        "version": "rank_ic_probe:v1",
        "arms": list(arms),
        "n_symbols": len(symbols),
        "n_anchors": len(anchors),
        "per_anchor": per_anchor,
        "pooled_rank_ic": pooled_ic,
        "pooled_delta_rank_ic": pooled_delta,
        "sign_test": sign,
    }


# ---------------------------------------------------------------------------
# dry-run fake — deterministic, zero network
# ---------------------------------------------------------------------------

def _fake_engine_pit_factory() -> Callable:
    """A deterministic stand-in for run_engine_pit: derives implied + realized
    from a hash of (symbol, anchor, arm) so the plumbing runs with NO network and
    NO LLM. The analyst arm gets a slightly different implied ordering so deltas
    are non-trivial."""
    def _fake(symbol, anchor_date, region="us", *, conn=None, run_llm=False,
             seat_impl="notch", seed=12345):
        h = abs(hash((symbol, anchor_date, seat_impl))) % 1000
        implied = (h / 1000.0) - 0.5           # ~[-0.5, 0.5]
        rh = abs(hash((symbol, anchor_date))) % 1000
        realized = (rh / 1000.0) - 0.5         # arm-independent realized
        return {"ok": True, "symbol": symbol, "anchor_date": anchor_date,
                "abstained": False, "upside_pct": round(implied, 4),
                REALIZED_KEY: round(realized, 4)}
    return _fake


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _fmt(v: Any) -> str:
    if v is None:
        return "  n/a "
    try:
        return f"{float(v):+.3f}"
    except (TypeError, ValueError):
        return str(v)


def _print_table(res: dict) -> None:
    print(f"\nrank-IC probe — arms={res['arms']} "
          f"symbols={res['n_symbols']} anchors={res['n_anchors']}")
    print("-" * 72)
    hdr = f"{'anchor':<12} {'n':>3}  " + "  ".join(f"{a:>8}" for a in res["arms"])
    print(hdr)
    for a in res["per_anchor"]:
        row = f"{a['anchor']:<12} {a['n']:>3}  " + "  ".join(
            f"{_fmt(a['ic'].get(arm)):>8}" for arm in res["arms"])
        print(row)
    print("-" * 72)
    print("pooled rank-IC:      " + "  ".join(
        f"{arm}={_fmt(res['pooled_rank_ic'].get(arm))}" for arm in res["arms"]))
    pd = res["pooled_delta_rank_ic"]
    print("pooled Δrank-IC:     "
          f"notch-spine={_fmt(pd['notch_minus_spine'])}  "
          f"analyst-spine={_fmt(pd['analyst_minus_spine'])}  "
          f"analyst-notch={_fmt(pd['analyst_minus_notch'])}")
    st = res["sign_test"]
    for key in ("notch_minus_spine", "analyst_minus_spine", "analyst_minus_notch"):
        s = st[key]
        print(f"sign test {key:<20}: +{s['positive']}/-{s['negative']} "
              f"(n={s['n']}, p={_fmt(s['p_value'])})")
    print()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cross-sectional rank-IC probe "
                                 "(analyst pod vs notch seats)")
    ap.add_argument("--symbols", default=",".join(_DEFAULT_SYMBOLS))
    ap.add_argument("--anchors", default=",".join(_DEFAULT_ANCHORS))
    ap.add_argument("--region", default="us")
    ap.add_argument("--json", action="store_true", help="emit JSON")
    ap.add_argument("--dry-run", action="store_true",
                    help="stub the engine (zero network / LLM)")
    ap.add_argument("--yes", action="store_true",
                    help="confirm paid LLM run (required without --dry-run)")
    args = ap.parse_args(argv)

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    anchors = [a.strip() for a in args.anchors.split(",") if a.strip()]

    n = len(symbols) * len(anchors)
    est_calls = n * (_NOTCH_CALLS_PER_NAME + _ANALYST_CALLS_PER_NAME)
    print(f"[cost] {len(symbols)} symbols × {len(anchors)} anchors = {n} "
          f"name-anchors. Paid arms (notch+analyst) ≈ {est_calls} LLM calls "
          f"(~{_NOTCH_CALLS_PER_NAME}/name notch + {_ANALYST_CALLS_PER_NAME}"
          f"/name analyst). spine arm = 0 LLM.")

    engine = None
    if args.dry_run:
        print("[dry-run] using deterministic fake engine — ZERO network/LLM.")
        engine = _fake_engine_pit_factory()
    elif not args.yes:
        print("[abort] paid LLM arms not confirmed. Re-run with --yes to "
              "proceed, or --dry-run to test the plumbing free.")
        return 2

    res = run_rank_ic_probe(symbols, anchors, region=args.region,
                            run_engine_pit=engine)
    if args.json:
        print(json.dumps(res, indent=2, default=str))
    else:
        _print_table(res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
