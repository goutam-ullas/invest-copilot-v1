# app/evals/merger_pod.py
"""MERGER-ARBITRAGE pod — the classic risk-arb return stream: buy an announced cash-deal target trading BELOW the
offer, earn the spread as the deal converges to close; wear the gap-down when a deal breaks. A genuinely DIFFERENT
return driver (deal-completion risk premium), structurally orthogonal to equity selection, price trend, carry.

WHY IT IS ORTHOGONAL (the 2026-07-27 feasibility spike CONFIRMED this): a clean cash-deal long-target book had
corr_to_SPY = 0.033 — near-zero, the real-arb signature (the position pays off on deal MECHANICS, not the market).
The whole family is a decorrelated diversifier worth adding — IF the edge + crash-tail (a deal breaking inside a
selloff = the family's MAIN risk) survive a powered backtest. The spike could NOT test that: only 20 clean cash
deals / 12 targets came out of `news_events`, all 2025-26, zero deal-break events. Hence this pod was gated on a
FRESH SEC-EDGAR crawl (`merger_crawl.py`) that built a deep 2001+ PIT deal database including the breaks.

VERDICT (2026-07-27, powered: 3,381 cash deals, 309 months 2000-11..2026-07, avg 24 names/month, 309 breaks):
  - net Sharpe **0.417** (gross 0.433), decorrelated from the book — corr to the deterministic hedge sleeve
    **-0.132**, ~0 to each pod (rotation -0.05 / trend +0.05 / carry -0.04 / tail -0.19). Mean completed deal
    +8.2%, break rate 9.2%. -> `pod_admission` = **ADMIT** ("additive low-correlation alpha"). Added to
    `combined_book.default_multistrat_specs`; own sealed `merger_arb:v1` forward track accrues regardless.
  - HONEST NUANCE the spike's 20-deal subset hid: on the FULL powered set corr_to_SPY = **0.22** (NOT ~0) and the
    **GFC regime Sharpe = -1.09** (worst month -13%, maxDD -57%, worst single break -99%). Merger-arb is CRISIS-
    **FRAGILE**, the OPPOSITE of the rotation/tail hedges — it is short a disaster put, so breaks cluster in
    selloffs (2008/2009 = the peak break years). It is a decorrelated RETURN stream (admitted on standalone alpha
    + low book-corr), NOT drawdown insurance. Tail controls: the winsorized-spread + per-name caps here, and the
    multistrat_rp crisis/drawdown DE-RISK guard (cuts gross in a credit crisis) — which is exactly the layer that
    de-levers this pod in a GFC-type regime. The sealed forward ledger is the final arbiter.

DATA (all $0, deterministic, PIT):
  - Deal database `merger_arb_deals` — target/announce_date/offer_price/deal_type/status/close_or_break_date,
    from `merger_crawl.py` (EDGAR PREM14A/DEFM14A/SC 14D9, terms Haiku-extracted like the spike's $0.74 pass).
  - Target prices — `sharadar_sep` (survivorship-free, INCLUDING delisted names, 100% M&A-target coverage). This
    is load-bearing: because the realized price path includes the final delisting mark on a COMPLETED deal (≈ the
    cash offer) and the crash on a BROKEN deal, the pod's P&L is the REAL arb P&L with no outcome model needed —
    convergence and the break-tail both fall out of the actual prices.

SIGNAL (per anchor month, PIT): the ACTIVE announced CASH deals (announce_date <= t, not yet resolved by t) whose
target trades below the offer. Per-deal spread = offer / price - 1 (>0). Long-only book, weight ∝ winsorized
spread (a blown-out spread = high perceived break risk, so the winsor CAP is the tail control; `prob_weight`
down-weights wide spreads further). Held to the next anchor / to resolution. Own model_version 'merger_arb:v1',
book_type 'merger_arb', ~90d settle horizon.

KNOWN SURVIVORSHIP CAVEAT (documented, not hidden): the deal universe = names that reached a proxy / 14D-9, so a
deal that broke BEFORE any proxy filing is under-represented — this MILDLY understates break risk. Most breaks are
post-filing (regulatory/financing), so they ARE in-sample; closing the residual gap needs an 8-K item-1.01
announcement crawl (the documented follow-up). Flagged for honesty.

Plugs into the pod harness: {target: weight} -> paper_book_positions -> write-once sealed -> combined_book.
NEVER trades or moves money — target weights + sealed predictions only.

    python -m app.evals.merger_pod backtest      # deep 2001+ walk-forward + per-regime + corr_to_SPY + break-tail
    python -m app.evals.merger_pod resolve         # fill status/close_or_break_date from sharadar (deterministic)
    python -m app.evals.merger_pod snapshot        # persist + seal today's active-deal book (free)
    python -m app.evals.merger_pod status          # deal-database coverage summary (free)
"""
from __future__ import annotations

import json
import logging
import os
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import text

from .rotation_pod import _next_ym

from . import cost_model as _cm

log = logging.getLogger(__name__)

MERGER_MODEL_VERSION = "merger_arb:v1"
MERGER_HORIZON_DAYS = 90
BENCHMARK = "SPY"
COST_BPS = float(os.getenv("MERGER_ARB_COST_BPS", str(_cm.cost_bps_for("merger_arb"))))

# Tunables (env-overridable, safe defaults) --------------------------------------------------------------------
MAX_PENDENCY_DAYS = int(os.getenv("MERGER_ARB_MAX_PENDENCY_DAYS", "400"))   # cap the hold if a deal never resolves
SPREAD_CAP = float(os.getenv("MERGER_ARB_SPREAD_CAP", "0.25"))             # winsor the per-deal spread (tail control)
MIN_SPREAD = float(os.getenv("MERGER_ARB_MIN_SPREAD", "0.005"))            # ignore ~closed spreads (<0.5% = no edge)
MAX_SPREAD_ENTRY = float(os.getenv("MERGER_ARB_MAX_SPREAD_ENTRY", "0.60")) # >60% gap = distressed/degenerate -> skip
COMPLETE_FRAC = float(os.getenv("MERGER_ARB_COMPLETE_FRAC", "0.90"))       # delisted >= 0.90*offer = completed
NAME_CAP = float(os.getenv("MERGER_ARB_NAME_CAP", "0.20"))                 # per-deal cap in the long-only book
DEAL_TYPES = ("cash",)   # arb book = CASH deals only (stock deals need an acquirer hedge — out of scope)


# ---------------------------------------------------------------------------
# Deal database — self-bootstrapping research table (like signal_forward_ledger). merger_crawl.py is the writer;
# this module owns the schema so the pod is runnable/testable without the crawler (synthetic deals in tests).
# ---------------------------------------------------------------------------

def ensure_deals_table(conn) -> None:
    """Create merger_arb_deals if absent. Additive; no migration-runner change (worker-side research artifact)."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS merger_arb_deals (
          id                 {pk},
          target_symbol      TEXT NOT NULL,
          target_cik         TEXT,
          acquirer           TEXT,
          announce_date      TEXT NOT NULL,
          filing_date        TEXT,
          offer_price        REAL,
          deal_type          TEXT,
          status             TEXT,
          close_or_break_date TEXT,
          source_form        TEXT,
          source_accession   TEXT,
          region             TEXT NOT NULL DEFAULT 'us',
          created_at         {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_merger_deal_key "
        "ON merger_arb_deals(target_symbol, announce_date, acquirer)"))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_merger_deal_sym ON merger_arb_deals(target_symbol, announce_date)"))
    conn.commit()


def _ym_end(ym: str) -> str:
    """'YYYY-MM' -> last calendar day of that month (the monthly anchor date, ISO). Deterministic."""
    y, m = int(ym[:4]), int(ym[5:7])
    nxt = date(y + (m // 12), (m % 12) + 1, 1)
    return (nxt - timedelta(days=1)).isoformat()


def _load_deals(conn, *, deal_types=DEAL_TYPES, region: str = "us") -> list[dict]:
    """All deals of the wanted type(s) with a numeric offer + announce date + a known target. Never raises."""
    try:
        rows = conn.execute(text(
            "SELECT target_symbol, target_cik, acquirer, announce_date, filing_date, offer_price, deal_type, "
            "status, close_or_break_date FROM merger_arb_deals "
            "WHERE offer_price IS NOT NULL AND offer_price > 0 AND announce_date IS NOT NULL "
            "AND region=:reg"), {"reg": region}).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return []
    out = []
    for r in rows:
        d = dict(r._mapping)
        if deal_types and (d.get("deal_type") or "").lower() not in deal_types:
            continue
        d["target_symbol"] = (d["target_symbol"] or "").upper()
        if not d["target_symbol"]:
            continue
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# Price access — sharadar_sep, survivorship-free. closeadj (split+div adjusted) for RETURNS; closeunadj (raw) for
# the SPREAD level (offer is a nominal per-share number, so it must be compared to the raw price you'd pay).
# ---------------------------------------------------------------------------

def _ticker_meta(conn, syms: list[str]) -> dict:
    """{ticker: (isdelisted, lastpricedate)} from sharadar_tickers. For the deterministic resolution date."""
    out: dict = {}
    if not syms:
        return out
    is_sqlite = conn.engine.dialect.name == "sqlite"
    try:
        if is_sqlite:
            for s in syms:
                r = conn.execute(text("SELECT isdelisted, CAST(lastpricedate AS text) FROM sharadar_tickers "
                                      "WHERE ticker=:t LIMIT 1"), {"t": s}).fetchone()
                if r:
                    out[s] = (bool(r[0]), r[1])
        else:
            rows = conn.execute(text(
                "SELECT ticker, isdelisted, CAST(lastpricedate AS text) FROM sharadar_tickers "
                "WHERE ticker = ANY(:t)"), {"t": syms}).fetchall()
            for t, dl, lpd in rows:
                out[t] = (bool(dl), lpd)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    return out


def _batch_close(conn, syms: list[str], d: str, *, col: str = "closeadj") -> dict:
    """{ticker: `col`} = latest close on/before `d` for each ticker, one query. col in {closeadj, closeunadj}."""
    if not syms:
        return {}
    is_sqlite = conn.engine.dialect.name == "sqlite"
    try:
        if is_sqlite:
            out = {}
            for s in syms:
                r = conn.execute(text(f"SELECT {col} FROM sharadar_sep WHERE ticker=:t AND date<=:d "
                                      f"AND {col}>0 ORDER BY date DESC LIMIT 1"), {"t": s, "d": d}).fetchone()
                if r:
                    out[s] = float(r[0])
            return out
        rows = conn.execute(text(
            f"SELECT DISTINCT ON (ticker) ticker, {col} FROM sharadar_sep "
            f"WHERE ticker = ANY(:t) AND date <= :d AND {col} > 0 ORDER BY ticker, date DESC"),
            {"t": list(syms), "d": d}).fetchall()
        return {r[0]: float(r[1]) for r in rows if r[1] is not None}
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}


def _resolution_date(deal: dict, meta: dict) -> str:
    """The date the position exits: the target's last price date if it delisted within the pendency window
    (completed OR broken-and-taken-under), else the pendency cap. Deterministic, PIT-agnostic (a realized fact)."""
    ad = str(deal["announce_date"])[:10]
    cap = (date.fromisoformat(ad) + timedelta(days=MAX_PENDENCY_DAYS)).isoformat()
    delisted, lpd = meta.get(deal["target_symbol"], (False, None))
    if delisted and lpd and ad <= str(lpd)[:10] <= cap:
        return str(lpd)[:10]
    return cap


def classify_outcome(conn, deal: dict, meta: dict) -> tuple[str, str | None]:
    """(status, close_or_break_date) — deterministic from sharadar. completed = target delisted inside the window
    at >= COMPLETE_FRAC of the offer (converged to cash); withdrawn = delisted below that / broke down; pending =
    still trading past the cap (unresolved). Never raises."""
    sym = deal["target_symbol"]
    ad = str(deal["announce_date"])[:10]
    res = _resolution_date(deal, meta)
    delisted, lpd = meta.get(sym, (False, None))
    offer = float(deal["offer_price"])
    if delisted and lpd and ad <= str(lpd)[:10] <= (date.fromisoformat(ad)
                                                    + timedelta(days=MAX_PENDENCY_DAYS)).isoformat():
        final = _batch_close(conn, [sym], str(lpd)[:10], col="closeunadj").get(sym)
        if final is not None and final >= COMPLETE_FRAC * offer:
            return "completed", str(lpd)[:10]
        return "withdrawn", str(lpd)[:10]
    # not delisted inside the window -> either still pending (recent) or an old un-consummated deal
    if date.fromisoformat(res) >= date.today():
        return "pending", None
    return "withdrawn", res


def resolve_outcomes(*, region: str = "us") -> dict:
    """FREE (deterministic). Fill status + close_or_break_date on every deal from sharadar. Idempotent — re-running
    refreshes pending deals as their outcomes land. Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    n = 0
    try:
        with get_engine().connect() as conn:
            ensure_deals_table(conn)
            deals = _load_deals(conn, deal_types=None, region=region)
            meta = _ticker_meta(conn, sorted({d["target_symbol"] for d in deals}))
            for d in deals:
                status, cbd = classify_outcome(conn, d, meta)
                conn.execute(text(
                    "UPDATE merger_arb_deals SET status=:s, close_or_break_date=:c "
                    "WHERE target_symbol=:t AND announce_date=:a AND (acquirer=:q OR (acquirer IS NULL AND :q IS NULL))"),
                    {"s": status, "c": cbd, "t": d["target_symbol"], "a": d["announce_date"],
                     "q": d.get("acquirer")})
                n += 1
            conn.commit()
    except Exception as e:
        log.warning("resolve_outcomes failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "resolved": n}


# ---------------------------------------------------------------------------
# The signal: active-deal spread book at an anchor
# ---------------------------------------------------------------------------

def active_deals(conn, deals: list[dict], meta: dict, anchor_date: str) -> list[dict]:
    """Deals active at `anchor_date` (PIT): announced on/before the anchor and not yet resolved by it. Returns the
    deal dicts (no prices yet). `deals` + `meta` are pre-loaded once for the whole backtest."""
    out = []
    for d in deals:
        ad = str(d["announce_date"])[:10]
        if ad > anchor_date:
            continue
        res = _resolution_date(d, meta)
        if anchor_date >= res:          # already resolved (delisted / capped) by the anchor
            continue
        out.append(d)
    return out


def spread_weights(conn, deals: list[dict], meta: dict, anchor_date: str, *,
                   prob_weight: bool = False) -> tuple[dict, dict]:
    """(weights, diag) for the long-only active-cash-deal book at `anchor_date`. weight ∝ winsorized spread
    (offer/price - 1), per-deal-capped, gross-normalized to 1 (long-only). Deals whose target trades AT/ABOVE the
    offer (spread <= MIN_SPREAD) or has a degenerate gap (>MAX_SPREAD_ENTRY, distressed/likely-break) are dropped.
    `prob_weight` multiplies by an implied-completion proxy (1 - spread/MAX_SPREAD_ENTRY) to fade wide, riskier
    spreads. PIT: uses only the offer (public at announce) and the price at the anchor. Never raises."""
    act = active_deals(conn, deals, meta, anchor_date)
    if not act:
        return {}, {"n_active": 0}
    syms = sorted({d["target_symbol"] for d in act})
    px = _batch_close(conn, syms, anchor_date, col="closeunadj")
    raw: dict = {}
    diag_spreads: dict = {}
    for d in act:
        s = d["target_symbol"]
        p = px.get(s)
        if not p or p <= 0:
            continue
        spread = float(d["offer_price"]) / p - 1.0
        if spread <= MIN_SPREAD or spread > MAX_SPREAD_ENTRY:
            continue
        w = min(spread, SPREAD_CAP)                       # winsorize the tail
        if prob_weight:
            w *= max(0.0, 1.0 - spread / MAX_SPREAD_ENTRY)
        # keep the single largest spread per target (a name can have competing/updated deal rows)
        if s not in raw or spread > diag_spreads.get(s, -1):
            raw[s] = w
            diag_spreads[s] = spread
    if not raw:
        return {}, {"n_active": len(act), "n_priced_with_spread": 0}
    # per-name cap then gross-normalize to a long-only book summing to 1
    capped = {s: min(w, NAME_CAP) for s, w in raw.items()}
    tot = sum(capped.values()) or 1.0
    weights = {s: w / tot for s, w in capped.items()}
    return weights, {"n_active": len(act), "n_positions": len(weights),
                     "avg_spread": round(sum(diag_spreads.values()) / len(diag_spreads), 4),
                     "max_spread": round(max(diag_spreads.values()), 4)}


# ---------------------------------------------------------------------------
# Backtest — deep monthly walk-forward on the deal database + sharadar prices
# ---------------------------------------------------------------------------

def _monthly_return(conn, deals: list[dict], meta: dict, t_end: str, nxt_end: str, *,
                    prob_weight: bool = False) -> tuple[float | None, float, dict]:
    """(gross monthly return, turnover-agnostic gross, weights) for holding the active-deal book from anchor month
    end `t_end` to `nxt_end`. Per-position return from closeadj (total-return, survivorship-free): a completed deal
    that delists mid-month exits at its final mark (≈ cash offer); a break shows as the realized gap-down."""
    weights, _diag = spread_weights(conn, deals, meta, t_end, prob_weight=prob_weight)
    if not weights:
        return None, 0.0, {}
    syms = sorted(weights)
    p0 = _batch_close(conn, syms, t_end, col="closeadj")
    p1 = _batch_close(conn, syms, nxt_end, col="closeadj")
    r = 0.0
    used = 0.0
    for s, w in weights.items():
        a, b = p0.get(s), p1.get(s)
        if a and b and a > 0:
            r += w * (b / a - 1.0)
            used += w
    if used <= 0:
        return None, 0.0, weights
    return r, used, weights


def backtest(*, use_db: bool = True, prob_weight: bool = False) -> dict:
    """Deep monthly walk-forward over the deal database. Reports net-of-cost Sharpe/maxDD, per-regime (2008 GFC &
    2020 COVID are the break-tail regimes), corr_to_SPY (~0 = the real-arb signature), average book breadth, and
    the DEAL-BREAK LOSS DISTRIBUTION (the family's main risk). Deterministic + PIT. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .deep_backbone import _regime
    from .combined_book import _pearson
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes

    with get_engine().connect() as conn:
        ensure_deals_table(conn)
        deals = _load_deals(conn, deal_types=DEAL_TYPES)
        if len(deals) < 20:
            return {"test": "merger_pod", "ok": False, "error": "too_few_deals",
                    "n_deals": len(deals),
                    "hint": "run merger_crawl.py to populate merger_arb_deals (2001+)"}
        meta = _ticker_meta(conn, sorted({d["target_symbol"] for d in deals}))
        # the anchor grid spans the deals' active life
        ann = sorted(str(d["announce_date"])[:10] for d in deals)
        start_ym, end_ym = ann[0][:7], date.today().isoformat()[:7]
        months = []
        ym = start_ym
        while ym <= end_ym:
            months.append(ym)
            ym = _next_ym(ym)
        # SPY monthly returns for corr
        spy_rows = conn.execute(text("SELECT ts, close FROM market_price_daily WHERE symbol='SPY' "
                                     "AND region='us' AND close IS NOT NULL ORDER BY ts")).fetchall()
        spy = _monthly_returns_from_closes(_monthly_closes_from_history(
            [{"ts": str(r[0]), "close": r[1]} for r in spy_rows]))

        gross, net, turns, dates, breadth = [], [], [], [], []
        reg_ret = defaultdict(list)
        prev_w: dict = {}
        for i in range(len(months) - 1):
            t_end, nxt_end = _ym_end(months[i]), _ym_end(months[i + 1])
            r, used, w = _monthly_return(conn, deals, meta, t_end, nxt_end, prob_weight=prob_weight)
            if r is None:
                prev_w = {}
                continue
            turn = 0.5 * sum(abs(w.get(k, 0.0) - prev_w.get(k, 0.0)) for k in set(w) | set(prev_w))
            gross.append(r)
            net.append(r - COST_BPS / 10000.0 * turn)
            turns.append(turn)
            dates.append(months[i + 1])
            breadth.append(len(w))
            reg_ret[_regime(f"{months[i + 1]}-15")].append(r - COST_BPS / 10000.0 * turn)
            prev_w = w

    if len(net) < 12:
        return {"test": "merger_pod", "ok": False, "error": "insufficient_active_months", "n_months": len(net),
                "n_deals": len(deals)}
    ppy = 12.0
    _, _, sh_g = _sharpe(gross, ppy)
    _, _, sh_n = _sharpe(net, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(net)
    per_regime = {reg: {"n": len(v), "sharpe": (round(_sharpe(v, ppy)[2], 3) if len(v) >= 6 else None),
                        "mean_monthly": round(sum(v) / len(v), 4) if v else None,
                        "worst_month": round(min(v), 4) if v else None}
                  for reg, v in reg_ret.items()}
    aligned = [(net[i], spy.get(dates[i])) for i in range(len(net)) if spy.get(dates[i]) is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 12 else None
    breaks = deal_break_distribution()

    return {"test": "merger_pod", "ok": True, "n_deals": len(deals), "n_months": len(net),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "avg_breadth": round(sum(breadth) / len(breadth), 1) if breadth else None,
            "avg_turnover": round(sum(turns) / len(turns), 3) if turns else None,
            "prob_weight": prob_weight,
            "sharpe_gross": round(sh_g or 0, 3), "sharpe_net10bps": round(sh_n or 0, 3),
            "max_drawdown": round(mdd or 0, 3), "calmar": round(calmar or 0, 3),
            "worst_month_net": round(min(net), 4),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "per_regime_net": per_regime,
            "deal_break_distribution": breaks,
            "caveats": ["DEEP + PIT: cash deals from EDGAR (2001+), realized target prices from sharadar_sep "
                        "(survivorship-free, incl. delisted) -> convergence + break-tail both come from real prices.",
                        "SURVIVORSHIP CAVEAT: universe = deals that reached a proxy/14D-9; pre-proxy breaks are "
                        "under-represented, MILDLY understating tail risk (8-K item-1.01 crawl closes it — follow-up).",
                        "corr_to_SPY ~0 is the arb signature (pays on deal mechanics). The pod-relevant test is that "
                        "PLUS the crash-tail (per-regime worst_month in 2008/2020) + corr to the combined book.",
                        "Long-only cash-target book, winsorized-spread sized, per-name capped; net of 10bps x turnover."]}


def deal_break_distribution(*, region: str = "us") -> dict:
    """FREE. The break-tail: over all resolved deals, the realized announce->resolution return of holding the
    target, split completed vs withdrawn, with the loss quantiles + the 2008/2020 concentration (does a selloff
    cluster the breaks?). This is the family's MAIN risk made measurable. Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    try:
        with get_engine().connect() as conn:
            ensure_deals_table(conn)
            deals = _load_deals(conn, deal_types=DEAL_TYPES, region=region)
            if not deals:
                return {"n": 0}
            meta = _ticker_meta(conn, sorted({d["target_symbol"] for d in deals}))
            comp, withdrawn, break_losses, break_years = 0, 0, [], defaultdict(int)
            outcomes = []
            for d in deals:
                sym = d["target_symbol"]
                ad = str(d["announce_date"])[:10]
                status, cbd = classify_outcome(conn, d, meta)
                if status == "pending" or cbd is None:
                    continue
                p0 = _batch_close(conn, [sym], ad, col="closeadj").get(sym)
                p1 = _batch_close(conn, [sym], cbd, col="closeadj").get(sym)
                if not (p0 and p1 and p0 > 0):
                    continue
                ret = p1 / p0 - 1.0
                outcomes.append(ret)
                if status == "completed":
                    comp += 1
                else:
                    withdrawn += 1
                    break_losses.append(ret)
                    break_years[str(cbd)[:4]] += 1
    except Exception as e:
        log.warning("deal_break_distribution failed: %s", e)
        return {"error": str(e)}
    break_losses.sort()

    def _pct(xs, q):
        if not xs:
            return None
        i = max(0, min(len(xs) - 1, int(q * len(xs))))
        return round(xs[i], 4)
    return {"n_resolved": comp + withdrawn, "completed": comp, "withdrawn": withdrawn,
            "break_rate": round(withdrawn / max(1, comp + withdrawn), 3),
            "break_loss_p50": _pct(break_losses, 0.5), "break_loss_p10": _pct(break_losses, 0.1),
            "break_loss_worst": round(break_losses[0], 4) if break_losses else None,
            "mean_completed_return": (round(sum(o for o in outcomes) / len(outcomes), 4) if outcomes else None),
            "breaks_by_year": dict(sorted(break_years.items()))}


# ---------------------------------------------------------------------------
# Return series (for cross-pod corr + the risk-allocation overlay) — same contract as the other pods
# ---------------------------------------------------------------------------

def net_return_series(*, prob_weight: bool = False) -> dict:
    """{ym: net monthly return} of the merger-arb book — for cross-pod corr + PIT trailing-vol in the risk layer."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            ensure_deals_table(conn)
            deals = _load_deals(conn, deal_types=DEAL_TYPES)
            if len(deals) < 20:
                return {}
            meta = _ticker_meta(conn, sorted({d["target_symbol"] for d in deals}))
            ann = sorted(str(d["announce_date"])[:10] for d in deals)
            months = []
            ym = ann[0][:7]
            end_ym = date.today().isoformat()[:7]
            while ym <= end_ym:
                months.append(ym)
                ym = _next_ym(ym)
            prev_w: dict = {}
            for i in range(len(months) - 1):
                t_end, nxt_end = _ym_end(months[i]), _ym_end(months[i + 1])
                r, used, w = _monthly_return(conn, deals, meta, t_end, nxt_end, prob_weight=prob_weight)
                if r is None:
                    prev_w = {}
                    continue
                turn = 0.5 * sum(abs(w.get(k, 0.0) - prev_w.get(k, 0.0)) for k in set(w) | set(prev_w))
                out[months[i + 1]] = float(r - COST_BPS / 10000.0 * turn)
                prev_w = w
    except Exception as e:
        log.warning("merger net_return_series failed: %s", e)
        return {}
    return out


def merger_return_series(anchors, *, horizon_months: int = 12) -> dict:
    """{anchor: realized return} — the active-deal book formed at each anchor's MONTH, held `horizon_months`. For
    placing the merger pod on the equity book's grid (cross-pod corr). Compounds the monthly book returns from the
    anchor forward. Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            ensure_deals_table(conn)
            deals = _load_deals(conn, deal_types=DEAL_TYPES)
            if len(deals) < 20:
                return {}
            meta = _ticker_meta(conn, sorted({d["target_symbol"] for d in deals}))
            for anchor in anchors:
                ym = str(anchor)[:7]
                acc, k = 1.0, 0
                cur = ym
                for _ in range(horizon_months):
                    nxt = _next_ym(cur)
                    r, used, _w = _monthly_return(conn, deals, meta, _ym_end(cur), _ym_end(nxt))
                    if r is not None:
                        acc *= (1.0 + r)
                        k += 1
                    cur = nxt
                out[anchor] = (acc - 1.0) if k > 0 else 0.0
    except Exception as e:
        log.warning("merger_return_series failed: %s", e)
        return {}
    return out


# ---------------------------------------------------------------------------
# Live pod — persist + seal the active-deal book (deterministic; free)
# ---------------------------------------------------------------------------

def persist_merger_book(anchor: str | None = None, *, model_version: str = MERGER_MODEL_VERSION,
                        book_type: str = "merger_arb", region: str = "us", prob_weight: bool = False) -> dict:
    """FREE. Build + persist + SEAL the active-cash-deal book at `anchor`. DETERMINISTIC -> own model_version.
    Long-only spread-sized target book, write-once sealed via the shared _persist_book. Settled at ~90d (deal
    horizon) via settle_book(horizon=MERGER_HORIZON_DAYS, model_version=MERGER_MODEL_VERSION). Never raises."""
    from . import forward_ledger as fl
    if os.getenv("MERGER_ARB_POD_ENABLED", "1").lower() not in ("1", "true", "yes"):
        return {"ok": False, "skipped": True, "reason": "disabled", "anchor": anchor}
    anchor = anchor or date.today().isoformat()
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            ensure_deals_table(conn)
            deals = _load_deals(conn, deal_types=DEAL_TYPES, region=region)
            if not deals:
                return {"ok": False, "error": "no_deals", "anchor": anchor,
                        "hint": "run merger_crawl.py to populate merger_arb_deals"}
            meta = _ticker_meta(conn, sorted({d["target_symbol"] for d in deals}))
            # seal at the actual anchor date (not month-end) so it lines up with the other pods' cadence anchor
            weights, sdiag = spread_weights(conn, deals, meta, anchor[:10], prob_weight=prob_weight)
            if not weights:
                return {"ok": False, "error": "no_active_deals", "anchor": anchor, "diag": sdiag}
            sectors = fl._fetch_sectors(conn, list(weights))
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_merger_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "signal_diag": sdiag, "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def orthogonality(*, prob_weight: bool = False) -> dict:
    """FREE. The ADMISSION test (mirrors the ETF pods): corr of the merger-arb net-return series to each admitted
    deterministic hedge pod AND to their equal-weight combined sleeve, plus corr_to_SPY, then the pod_admission
    verdict. A merger-arb book is a crisis-hedge candidate ONLY if it does NOT amplify the book's crash (its own
    2008/2020 tail is the risk), so crisis_hedge is asserted only when corr_to_SPY <= ~0 AND the 2008/2020 months
    are not deeply negative. Deterministic; never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from .combined_book import _pearson, pod_admission, _pod_net_series
    from .factor_confirm import _sharpe
    mer = net_return_series(prob_weight=prob_weight)
    if len(mer) < 12:
        return {"ok": False, "error": "insufficient_merger_months", "n": len(mer)}
    # the admitted deterministic hedge sleeve (those with a deep monthly net series)
    sleeve = {}
    for bt in ("macro_rotation", "trend_tsmom", "futures_trend", "carry_curve", "long_vol_tail_mt"):
        s = _pod_net_series(bt)
        if s:
            sleeve[bt] = s
    per_pod = {}
    for bt, s in sleeve.items():
        ms = sorted(set(mer) & set(s))
        per_pod[bt] = (round(_pearson([mer[m] for m in ms], [s[m] for m in ms]), 3)
                       if len(ms) >= 12 else None)
    # equal-weight combined hedge sleeve, over months where >=2 pods exist
    allm = sorted(set().union(*[set(s) for s in sleeve.values()])) if sleeve else []
    combined = {}
    for m in allm:
        vals = [s[m] for s in sleeve.values() if m in s]
        if len(vals) >= 2:
            combined[m] = sum(vals) / len(vals)
    cm = sorted(set(mer) & set(combined))
    corr_book = (round(_pearson([mer[m] for m in cm], [combined[m] for m in cm]), 3)
                 if len(cm) >= 12 else None)
    _, _, sh = _sharpe([mer[m] for m in sorted(mer)], 12.0)
    bt_res = backtest(prob_weight=prob_weight)
    corr_spy = bt_res.get("corr_to_spy")
    regimes = bt_res.get("per_regime_net", {})
    crisis_months_ok = all((v.get("mean_monthly") or 0) > -0.03
                           for k, v in regimes.items() if k in ("crisis", "bear"))
    crisis_hedge = bool(corr_spy is not None and corr_spy <= 0.05 and crisis_months_ok)
    adm = pod_admission(corr_to_book=corr_book, standalone_sharpe=round(sh or 0, 3), crisis_hedge=crisis_hedge)
    return {"ok": True, "n_months": len(mer), "standalone_sharpe": round(sh or 0, 3),
            "corr_to_spy": corr_spy, "corr_to_combined_hedge_sleeve": corr_book,
            "corr_to_each_pod": per_pod, "crisis_hedge_asserted": crisis_hedge,
            "per_regime": {k: v.get("sharpe") for k, v in regimes.items()},
            "break_tail": bt_res.get("deal_break_distribution"),
            "admission": adm,
            "note": "Admission = pod_admission(corr to the deterministic hedge sleeve, standalone Sharpe, "
                    "crisis-hedge). Own sealed merger_arb:v1 track accrues regardless; this decides "
                    "default_multistrat_specs membership."}


def status(*, region: str = "us") -> dict:
    """FREE. Deal-database coverage: counts by status + deal_type + year, for the crawl/backtest readiness check."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    try:
        with get_engine().connect() as conn:
            ensure_deals_table(conn)
            deals = _load_deals(conn, deal_types=None, region=region)
            by_type, by_status, by_year = defaultdict(int), defaultdict(int), defaultdict(int)
            for d in deals:
                by_type[(d.get("deal_type") or "?").lower()] += 1
                by_status[d.get("status") or "unresolved"] += 1
                by_year[str(d["announce_date"])[:4]] += 1
    except Exception as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "n_deals": len(deals), "by_deal_type": dict(by_type),
            "by_status": dict(by_status), "by_year": dict(sorted(by_year.items()))}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"MERGER POD: {o.get('error')} ({ {k: o.get(k) for k in ('n_deals', 'n_months', 'hint') if o.get(k)} })"
    br = o.get("deal_break_distribution") or {}
    return "\n".join([
        f"MERGER-ARB POD: deals={o['n_deals']} months={o['n_months']} span={o['span']} "
        f"avg_breadth={o.get('avg_breadth')} prob_weight={o.get('prob_weight')}",
        f"  Sharpe gross={o['sharpe_gross']} net10bps={o['sharpe_net10bps']} maxDD={o['max_drawdown']} "
        f"calmar={o['calmar']} worst_month={o.get('worst_month_net')} | corr_to_SPY={o.get('corr_to_spy')}",
        f"  break-tail: resolved={br.get('n_resolved')} break_rate={br.get('break_rate')} "
        f"loss_p10={br.get('break_loss_p10')} worst={br.get('break_loss_worst')} by_year={br.get('breaks_by_year')}",
        "  per-regime (net): " + ", ".join(f"{k}={v['sharpe']}(n{v['n']},worst{v['worst_month']})"
                                            for k, v in o["per_regime_net"].items()),
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    from . import book_backtest as bb
    bb._ensure_env()
    if mode == "snapshot":
        print(json.dumps(persist_merger_book(), indent=2, default=str))
    elif mode == "resolve":
        print(json.dumps(resolve_outcomes(), indent=2, default=str))
    elif mode == "status":
        print(json.dumps(status(), indent=2, default=str))
    elif mode == "breaks":
        print(json.dumps(deal_break_distribution(), indent=2, default=str))
    elif mode == "ortho":
        print(json.dumps(orthogonality(prob_weight="--prob" in sys.argv), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv, prob_weight="--prob" in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
