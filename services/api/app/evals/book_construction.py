# app/evals/book_construction.py
"""Portfolio-construction layer — cross-sectional ensemble score -> an investable book of target weights.

Maps the deployable object (the equal-weight 5-seat ensemble score, `forward_ledger.ensemble_scores`) to actual
position weights for ONE anchor's cross-section, with the frictions a real book has:
  - WINSORIZED score tails (survivorship-free / mid-cap fat tails otherwise dominate the book),
  - CAPACITY-aware liquidity tilt (the edge is low-capacity mid-cap -> lean weight toward the more-liquid names),
  - per-NAME cap + per-SECTOR cap (concentration control),
  - TURNOVER control vs the prior book (trade only part-way toward target).

Two book shapes:
  - "ls"        L/S market-neutral, sector-neutral by construction (the honest validation book; matches the
                frozen QV+momentum spine's sector-neutral L/S; isolates alpha, ~market-neutral).
  - "long_only" equal-weight base + score tilt, long-only, explicit per-sector cap (the shape to actually run
                own capital — no borrow/short infrastructure; carries market beta).

DESIGN: these are PURE, dependency-injected functions — `scores`, `sectors`, `adv`, and the prior book are
passed in, so there is NO DB dependency and the whole layer is unit-testable. The callers (`book_backtest`,
`forward_ledger.persist_book_snapshot`) fetch sectors/ADV from the DB and pass them in.

NOT trading code. Produces TARGET WEIGHTS only. Every entry point returns plain dicts and never raises to the
caller; a human executes any real capital. Env-gated knobs, safe defaults.

The 1/N equal-weight seat combination inside the ensemble is FROZEN upstream (`ensemble_scores`, DeMiguel) — this
layer never re-weights seats; it only turns the finished score into deployable weights.
"""
from __future__ import annotations

import logging
import os
from collections import defaultdict

from .factor_confirm import _pctl

log = logging.getLogger(__name__)

# ---- env-gated construction knobs (safe defaults) -------------------------------------------------
NAME_CAP = float(os.getenv("BOOK_NAME_CAP", "0.05"))              # max |weight| per single name
SECTOR_CAP = float(os.getenv("BOOK_SECTOR_CAP", "0.25"))          # long_only: max weight per sector
TURNOVER_BUDGET = float(os.getenv("BOOK_TURNOVER_BUDGET", "0.35"))  # max one-way turnover per rebalance
CAPACITY_FRAC = float(os.getenv("BOOK_CAPACITY_FRAC", "0.5"))     # 0 = pure score, 1 = full liquidity tilt
SCORE_WINSOR = float(os.getenv("BOOK_SCORE_WINSOR", "0.02"))      # winsorize the score cross-section tails
CAP_ITERS = int(os.getenv("BOOK_CAP_ITERS", "200"))              # water-fill iteration budget
_TOL = 1e-12


# ---- small pure helpers ---------------------------------------------------------------------------

def _finite(x) -> bool:
    try:
        return x is not None and x == x and abs(float(x)) != float("inf")
    except Exception:
        return False


def beta_neutralize(weights: dict, betas: dict) -> dict:
    """Residualize a dollar-neutral L/S book against [intercept, market beta] cross-sectionally, so the returned
    book is BOTH dollar-neutral (Σw = 0) AND market-beta-neutral (Σ w·β = 0).

    Sector-neutral ≠ beta-neutral: the L/S book demeans scores WITHIN each sector (net-0 dollar), but the long
    leg can still carry systematically higher market beta than the short leg — that residual net beta is exactly
    what leaks market (SPY) correlation into a supposedly market-neutral book. OLS residual of the weights on
    [1, β] is orthogonal to BOTH regressors by the normal equations, so it removes that net-beta tilt with the
    minimal weight change (2-parameter regression — no numpy needed).

    Names with a missing/non-finite β are filled with the cross-sectional MEAN β (a neutral placeholder — they
    neither add nor remove net beta). Returns the residual weights (NOT gross-normalized — the caller re-projects
    via `_project_ls` to restore gross 1 + name caps). Never raises; returns the input unchanged if < 3 usable
    betas or degenerate β dispersion."""
    if not weights:
        return {}
    syms = list(weights.keys())
    known = [float(betas[s]) for s in syms if _finite(betas.get(s))]
    if len(known) < 3:
        return dict(weights)
    bmean = sum(known) / len(known)
    b = {s: (float(betas[s]) if _finite(betas.get(s)) else bmean) for s in syms}
    n = len(syms)
    mw = sum(weights[s] for s in syms) / n
    mb = sum(b[s] for s in syms) / n
    var = sum((b[s] - mb) ** 2 for s in syms)
    if var <= _TOL:
        return dict(weights)
    cov = sum((weights[s] - mw) * (b[s] - mb) for s in syms)
    slope = cov / var
    intercept = mw - slope * mb
    return {s: weights[s] - (intercept + slope * b[s]) for s in syms}


def _winsorize(vals: list[float], p: float) -> list[float]:
    """Clip a list to its [p, 1-p] percentiles (reuses factor_confirm._pctl — the same winsor the L/S engines
    use). p<=0 is a no-op."""
    if p <= 0 or len(vals) < 5:
        return list(vals)
    s = sorted(vals)
    lo, hi = _pctl(s, p), _pctl(s, 1 - p)
    return [min(hi, max(lo, v)) for v in vals]


def _capacity_multipliers(syms: list[str], adv: dict | None, capacity_frac: float) -> dict:
    """Per-name liquidity multiplier in [1-capacity_frac, 1+capacity_frac]-ish: liquid names up-weighted,
    illiquid down-weighted. Monotone increasing in ADV. adv=None or capacity_frac<=0 -> all 1.0 (no tilt)."""
    if not adv or capacity_frac <= 0:
        return {s: 1.0 for s in syms}
    vals = [adv.get(s) for s in syms if adv.get(s) and adv.get(s) > 0]
    if len(vals) < 3:
        return {s: 1.0 for s in syms}
    med = sorted(vals)[len(vals) // 2] or 1.0
    out = {}
    for s in syms:
        a = adv.get(s)
        if not a or a <= 0:
            out[s] = 1.0 - capacity_frac              # unknown liquidity -> treat as illiquid (conservative)
            continue
        # ratio vs median, log-compressed and clipped to keep the tilt bounded/stable
        r = a / med
        tilt = max(-1.0, min(1.0, (r - 1.0) / (r + 1.0) * 2.0))   # in (-1,1), 0 at the median
        out[s] = max(0.05, 1.0 + capacity_frac * tilt)
    return out


def _waterfill(strength: dict, total: float, cap: float) -> dict:
    """Distribute `total` (>0) across names proportional to `strength` (>0), with each weight <= `cap`.
    Standard water-filling: names that would exceed the cap are pinned at cap, the remainder is redistributed
    proportionally among the rest, repeat. Feasibility: needs cap*n >= total, else returns equal total/n."""
    syms = [s for s, v in strength.items() if v and v > 0]
    n = len(syms)
    if n == 0:
        return {}
    if cap * n <= total + _TOL:                       # cap too tight to matter -> equal weight
        return {s: total / n for s in syms}
    fixed: dict = {}
    pool = set(syms)
    remaining = total
    for _ in range(CAP_ITERS):
        ssum = sum(strength[s] for s in pool)
        if ssum <= 0:
            for s in pool:
                fixed[s] = remaining / len(pool)
            break
        scaled = {s: remaining * strength[s] / ssum for s in pool}
        over = [s for s in pool if scaled[s] > cap + 1e-15]
        if not over:
            fixed.update(scaled)
            break
        for s in over:
            fixed[s] = cap
            remaining -= cap
        pool -= set(over)
        if not pool:
            break
    return fixed


# ---- projectors onto the constraint set (unit gross/sum + caps) — used after construction AND after the
#      turnover blend, so every returned book satisfies the invariants exactly -----------------------

def _project_ls(w: dict, name_cap: float) -> dict:
    """Project arbitrary signed weights onto: net 0, gross 1, |name| <= cap. Split by sign, water-fill each side
    to 0.5. (A linear turnover blend of two books whose long/short SETS differ can drift gross below 1; this
    restores it.)"""
    pos = {s: x for s, x in w.items() if x > 0}
    neg = {s: -x for s, x in w.items() if x < 0}
    if not pos or not neg:
        return {}
    longs = _waterfill(pos, 0.5, name_cap)
    shorts = _waterfill(neg, 0.5, name_cap)
    out = dict(longs)
    for s, x in shorts.items():
        out[s] = out.get(s, 0.0) - x
    return out


def _project_lo(w: dict, sectors: dict, name_cap: float, sector_cap: float) -> dict:
    """Project non-negative weights onto: sum 1, >= 0, name cap, sector cap. Water-fill names, then iteratively
    water-fill sector totals and re-apply the name cap."""
    pos = {s: max(0.0, x) for s, x in w.items()}
    if sum(pos.values()) <= 0:
        pos = {s: 1.0 for s in w}
    out = _waterfill(pos, 1.0, name_cap)
    if sector_cap and sector_cap < 1.0:
        for _ in range(CAP_ITERS):
            sec_tot = defaultdict(float)
            for s, x in out.items():
                sec_tot[sectors.get(s) or "_UNK_"] += x
            if not any(t > sector_cap + 1e-12 for t in sec_tot.values()):
                break
            sec_w = _waterfill({sec: t for sec, t in sec_tot.items()}, 1.0, sector_cap)
            scaled = {}
            for s, x in out.items():
                sec = sectors.get(s) or "_UNK_"
                scaled[s] = x * ((sec_w.get(sec, 0.0) / sec_tot[sec]) if sec_tot[sec] > 0 else 0.0)
            out = _waterfill(scaled, 1.0, name_cap)
    return out


# ---- L/S sector-neutral book ----------------------------------------------------------------------

def _ls_book(scores: dict, sectors: dict, capmul: dict, name_cap: float) -> dict:
    """Dollar-neutral, sector-neutral L/S book from the (winsorized) scores. Within each sector, demean the
    scores; the capacity multiplier scales strength; water-fill each side (longs, shorts) to name_cap. Gross
    exposure = 1 (each side 0.5), net ~ 0 (sum of within-sector-demeaned longs+shorts). Sectors with < 2 names
    are dropped (can't form a within-sector tilt)."""
    by_sec = defaultdict(list)
    for s, sc in scores.items():
        by_sec[sectors.get(s) or "_UNK_"].append((s, sc))
    long_str: dict = {}
    short_str: dict = {}
    n_sec = 0
    for sec, arr in by_sec.items():
        if len(arr) < 2:
            continue
        mu = sum(sc for _, sc in arr) / len(arr)
        pos = {s: (sc - mu) * capmul.get(s, 1.0) for s, sc in arr if (sc - mu) > 0}
        neg = {s: (mu - sc) * capmul.get(s, 1.0) for s, sc in arr if (sc - mu) < 0}
        if not pos or not neg:
            continue
        n_sec += 1
        for s, v in pos.items():
            long_str[s] = v
        for s, v in neg.items():
            short_str[s] = v
    if not long_str or not short_str:
        return {}
    longs = _waterfill(long_str, 0.5, name_cap)
    shorts = _waterfill(short_str, 0.5, name_cap)
    out = dict(longs)
    for s, w in shorts.items():
        out[s] = out.get(s, 0.0) - w
    return out


# ---- long-only tilt book --------------------------------------------------------------------------

def _long_only_book(scores: dict, sectors: dict, capmul: dict, name_cap: float,
                    sector_cap: float, active_frac: float = 1.0) -> dict:
    """Equal-weight base + score tilt, long-only (sums to 1, all >= 0). Strength = capacity-tilted, rank-based
    positive tilt above the equal-weight floor; water-fill to the per-name cap; then enforce the per-sector cap
    (water-fill sector totals) and re-apply the name cap. Explicit sector cap because long-only is long-biased."""
    syms = list(scores.keys())
    n = len(syms)
    if n == 0:
        return {}
    mu = sum(scores.values()) / n
    # strength above the equal-weight floor: bench(1/n) + active tilt from the demeaned score, floored at 0
    gross = sum(abs(scores[s] - mu) for s in syms) or 1.0
    strength = {}
    for s in syms:
        tilt = active_frac * (scores[s] - mu) / gross
        strength[s] = max(0.0, (1.0 / n) + tilt) * capmul.get(s, 1.0)
    return _project_lo(strength, sectors, name_cap, sector_cap)


# ---- turnover control -----------------------------------------------------------------------------

def _one_way_turnover(cur: dict, prev: dict) -> float:
    keys = set(cur) | set(prev)
    return 0.5 * sum(abs(cur.get(k, 0.0) - prev.get(k, 0.0)) for k in keys)


def _turnover_blend(target: dict, prev: dict | None, budget: float) -> dict:
    """Trade only part-way toward `target` if the one-way turnover exceeds `budget`. Turnover is linear in the
    blend fraction, so alpha = min(1, budget/turnover) hits the budget exactly. A convex blend of two
    cap-respecting, dollar-neutral (or sum-1) books preserves those invariants, so no re-projection is needed."""
    if not prev or budget <= 0:
        return target
    t = _one_way_turnover(target, prev)
    if t <= budget + _TOL or t <= 0:
        return target
    alpha = budget / t
    keys = set(target) | set(prev)
    return {k: prev.get(k, 0.0) + alpha * (target.get(k, 0.0) - prev.get(k, 0.0)) for k in keys}


# ---- orchestration --------------------------------------------------------------------------------

def book_weights(scores: dict, sectors: dict, *, adv: dict | None = None, prev: dict | None = None,
                 book_type: str = "ls", name_cap: float = NAME_CAP, sector_cap: float = SECTOR_CAP,
                 turnover_budget: float = TURNOVER_BUDGET, capacity_frac: float = CAPACITY_FRAC,
                 score_winsor: float = SCORE_WINSOR, betas: dict | None = None,
                 beta_neutral: bool = False) -> dict:
    """Cross-sectional ensemble `scores` {symbol: score} for ONE anchor -> target weights {symbol: weight}.

    book_type: "ls" (dollar-neutral, sector-neutral, gross 1, sum ~0) or "long_only" (sums to 1, all >= 0).
    `sectors` {symbol: sector}; `adv` {symbol: avg daily $ volume} (optional capacity tilt); `prev` prior book
    (turnover control). `betas` {symbol: market beta} + `beta_neutral=True` additionally residualizes the L/S
    book against [1, β] so it is market-beta-neutral, not just sector-neutral (ignored for long_only, which is
    long-biased by design). Never raises — returns {} on empty/degenerate input."""
    scores = {s: v for s, v in (scores or {}).items() if v is not None}
    if len(scores) < 4:
        return {}
    syms = list(scores.keys())
    wvals = _winsorize([scores[s] for s in syms], score_winsor)
    wsc = {s: wvals[i] for i, s in enumerate(syms)}
    capmul = _capacity_multipliers(syms, adv, capacity_frac)
    if book_type == "long_only":
        target = _long_only_book(wsc, sectors, capmul, name_cap, sector_cap)
    else:
        target = _ls_book(wsc, sectors, capmul, name_cap)
        if beta_neutral and betas and target:
            # residualize against beta, then re-project onto gross-1 + caps; a couple of passes since the
            # sign-split water-fill can nudge net beta back — converges fast.
            for _ in range(3):
                neutralized = _project_ls(beta_neutralize(target, betas), name_cap)
                if not neutralized:
                    break
                target = neutralized
    if not target:
        return {}
    blended = _turnover_blend(target, prev, turnover_budget)
    if blended is target:
        return target
    # a partial-transition blend can drift gross/caps -> re-project onto the constraint set so every returned
    # book satisfies the invariants exactly (realized turnover ends up reduced toward, not exactly at, budget).
    return _project_lo(blended, sectors, name_cap, sector_cap) if book_type == "long_only" \
        else _project_ls(blended, name_cap)


def book_diagnostics(weights: dict, sectors: dict, betas: dict | None = None) -> dict:
    """FREE. Sanity/构成 summary of a book: gross, net, #long/#short, max |name|, max |sector net|, top holdings.
    If `betas` is passed, also reports `net_beta` (Σ w·β) — the residual market exposure a beta-neutral book
    should drive to ~0. Used by the backtest + the paper-book status; never raises."""
    if not weights:
        return {"n": 0}
    gross = sum(abs(w) for w in weights.values())
    net = sum(weights.values())
    sec_net = defaultdict(float)
    for s, w in weights.items():
        sec_net[sectors.get(s) or "_UNK_"] += w
    longs = {s: w for s, w in weights.items() if w > 0}
    shorts = {s: w for s, w in weights.items() if w < 0}
    out = {
        "n": len(weights), "gross": round(gross, 6), "net": round(net, 6),
        "n_long": len(longs), "n_short": len(shorts),
        "max_abs_name": round(max((abs(w) for w in weights.values()), default=0.0), 6),
        "max_abs_sector_net": round(max((abs(v) for v in sec_net.values()), default=0.0), 6),
        "top_holdings": sorted(weights.items(), key=lambda kv: -abs(kv[1]))[:8],
    }
    if betas:
        out["net_beta"] = round(sum(w * float(betas[s]) for s, w in weights.items() if _finite(betas.get(s))), 6)
    return out
