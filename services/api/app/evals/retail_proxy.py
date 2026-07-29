# app/evals/retail_proxy.py
"""RETAIL ETF-PROXY — the replication kit (Track-Along design §5).

The full systematic book is NOT runnable at retail scale (futures notional, shorting/borrow, FX forwards).
This module publishes a SEPARATE, honestly-labeled long-only ETF portfolio that approximates each sleeve's
*shape* (low beta, alternatives-tilted, diversified) with accessible ETFs, sized for a small account.

Two things it does:
  1. `persist_proxy_book(anchor)` — seal the fixed Version-A proxy weights into `paper_book_positions` as
     `book_type='retail_proxy'`, so the proxy gets the SAME write-once forward-ledger honesty as every other
     book: its fidelity vs the real book becomes itself a sealed, verifiable FORWARD record over 2026-27.
  2. `proxy_fidelity_backtest()` — quantify the proxy's historical character (Sharpe / vol / maxDD / beta-to-SPY
     / correlation-to-SPY / tracking error) from ETF prices, and DISCLOSE the fidelity gap sleeve-by-sleeve.

HONEST by construction — RESEARCH, NOT ADVICE. This is "the model's retail approximation," published
identically to everyone, never "what you should buy." It never trades or moves money. Every number is
labeled PAPER / BACKTEST. Never raises to the caller.
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

PROXY_BOOK_TYPE = "retail_proxy"
PROXY_MODEL_VERSION = "retail_proxy:v1"
PROXY_ENABLED = os.getenv("RETAIL_PROXY_ENABLED", "1").lower() in ("1", "true", "yes")

# --- Version A: explicit sleeves, ~12 tickers, full transparency (design §5.2) ---------------------------------
# Each sleeve carries its fidelity honesty (how well the ETF replicates the real book sleeve + what is lost).
PROXY_SLEEVES = [
    {"sleeve": "Managed futures / trend", "book_pods": ["trend_tsmom", "futures_trend", "carry_curve"],
     "etfs": [("DBMF", 0.12), ("KMLM", 0.08)], "fidelity": "high",
     "lost": "DBMF replicates aggregate CTA positioning by regression; lags turns ~1 month. Curve RV not captured."},
    {"sleeve": "Equity factor tilt (long-only)", "book_pods": ["neutral_ls", "qv_factor"],
     "etfs": [("LRGF", 0.12), ("PKW", 0.06), ("MTUM", 0.06)], "fidelity": "low-med",
     "lost": "No shorting -> no market-neutrality: you get the tilt, lose the spread (~0.9 beta). PKW ~ crude low-issuance proxy."},
    {"sleeve": "Merger arb / multi-alt", "book_pods": ["merger_arb"],
     "etfs": [("MNA", 0.12)], "fidelity": "med",
     "lost": "Index-average deal spreads (arb beta), not deal-selection alpha."},
    {"sleeve": "Rates / duration", "book_pods": ["carry_curve"],
     "etfs": [("GOVT", 0.10), ("TLT", 0.04)], "fidelity": "med",
     "lost": "Outright duration only, no curve shape / no short leg."},
    {"sleeve": "Gold", "book_pods": ["trend_tsmom"],
     "etfs": [("GLDM", 0.10)], "fidelity": "high",
     "lost": "~0.10% fee drag only (near-perfect)."},
    {"sleeve": "Dry powder", "book_pods": [],
     "etfs": [("SHY", 0.10)], "fidelity": "high",
     "lost": "T-bill proxy; intentional cash ballast."},
    {"sleeve": "Credit", "book_pods": ["credit_carry"],
     "etfs": [("LQD", 0.06)], "fidelity": "med",
     "lost": "Can't short IEF -> carries unwanted duration; not the isolated spread."},
    {"sleeve": "Tail / crisis", "book_pods": ["long_vol_tail_mt"],
     "etfs": [("TAIL", 0.04)], "fidelity": "med",
     "lost": "Premium bleed by design; sized <=5%. Managed futures is often the better crisis sleeve."},
]

# Structural gaps that CANNOT be closed retail-side (stated on the page, design §5.1).
PROXY_OMITTED_PODS = [
    {"pod": "cot_positioning", "reason": "14 real futures, weekly, notional wall — un-replicable; DBMF captures a sliver."},
    {"pod": "fx_carry", "reason": "No retail FX-carry product survives; folded into managed futures as a diluted proxy."},
    {"pod": "options_flow", "reason": "OPRA positioning signal — no clean long-only ETF analog."},
]

# Blended-character targets from the design (for the disclosure copy, not claims).
PROXY_DESIGN_NOTE = {
    "blended_beta_target": "~0.35-0.45",
    "alternatives_share": "~46% (trend+gold+tail+arb)",
    "all_in_fee_est": "~0.40%",
    "rebalance": "monthly, deterministic rule (same cadence as the real book), published as a sealed diff",
}


def proxy_weights() -> dict:
    """The flat {ETF: target_weight} map (Version A). Sums to 1.0. The single source of truth for the sealed
    book + the paid endpoint + the fidelity backtest."""
    w: dict[str, float] = {}
    for s in PROXY_SLEEVES:
        for tk, wt in s["etfs"]:
            w[tk] = round(w.get(tk, 0.0) + wt, 6)
    return w


def proxy_registry() -> dict:
    """Full published-proxy object: sleeves (with fidelity honesty), flat weights, omitted pods, design note.
    No performance — this is the composition + the disclosed gaps."""
    w = proxy_weights()
    return {
        "book_type": PROXY_BOOK_TYPE, "model_version": PROXY_MODEL_VERSION, "version": "A",
        "sleeves": PROXY_SLEEVES, "weights": w, "n_etfs": len(w),
        "total_weight": round(sum(w.values()), 6),
        "omitted_pods": PROXY_OMITTED_PODS, "design_note": PROXY_DESIGN_NOTE,
        "disclaimer": "Retail ETF approximation of the model book — PAPER, published identically to everyone, "
                      "research not advice. Long-only, no futures/shorting, so every 'spread' collapses to a "
                      "long-biased tilt with residual market beta. Not a recommendation to buy any security.",
    }


# ---------------------------------------------------------------------------
# Seal the proxy as a forward-ledger book (same honesty machinery as every pod).
# ---------------------------------------------------------------------------
def persist_proxy_book(anchor: str | None = None, region: str = "us") -> dict:
    """Seal the fixed Version-A proxy weights into `paper_book_positions` as book_type='retail_proxy' via the
    shared persist+write-once-commit path, so the proxy accrues a sealed FORWARD track (its fidelity vs the real
    book becomes verifiable over time). FREE (no LLM). Never raises."""
    if not PROXY_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    from . import forward_ledger as fl
    anchor = anchor or datetime.now(timezone.utc).date().isoformat()
    weights = proxy_weights()
    commit = None
    try:
        with get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            sectors = {tk: "ETF" for tk in weights}
            _diag, commit = fl._persist_book(conn, anchor, PROXY_MODEL_VERSION, PROXY_BOOK_TYPE,
                                             weights, sectors, region)
    except Exception as e:
        log.warning("persist_proxy_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    out = {"ok": True, "anchor": anchor, "model_version": PROXY_MODEL_VERSION, "book_type": PROXY_BOOK_TYPE,
           "n_positions": len(weights)}
    if commit:
        out["commitment"] = {"digest": commit.get("committed_digest"),
                             "first_seal": commit.get("first_seal"), "verified": commit.get("verified")}
    return out


# ---------------------------------------------------------------------------
# Fidelity backtest — the proxy's own historical character from ETF prices.
# ---------------------------------------------------------------------------
def _month_end_prices(conn, sym: str) -> dict:
    """{'YYYY-MM': close} — last available close of each calendar month for `sym` from market_price_daily
    (the only ETF price source; sharadar_sep has no ETF coverage). Split-adjusted, not dividend-adjusted ->
    total return is slightly understated for the income sleeves (disclosed). Never raises."""
    try:
        rows = conn.execute(text(
            "SELECT substr(CAST(ts AS text),1,7) AS ym, substr(CAST(ts AS text),1,10) AS d, close "
            "FROM market_price_daily WHERE symbol=:s AND close IS NOT NULL ORDER BY ts"),
            {"s": sym}).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}
    out: dict[str, float] = {}
    for ym, _d, close in rows:
        out[ym] = float(close)   # ordered asc -> last write per month wins = month-end
    return out


def _monthly_returns(px: dict) -> dict:
    """{'YYYY-MM': ret} month-over-month from a month-end price map."""
    months = sorted(px)
    out: dict[str, float] = {}
    for i in range(1, len(months)):
        p0, p1 = px[months[i - 1]], px[months[i]]
        if p0 and p0 > 0:
            out[months[i]] = p1 / p0 - 1.0
    return out


def proxy_fidelity_backtest(*, out_path: str = "/tmp/retail_proxy_fidelity.json") -> dict:
    """Compute the proxy's historical character over the widest common window where its ETFs have prices, and
    DISCLOSE the fidelity gap. Reports proxy Sharpe / ann_return / vol / maxDD, beta + correlation + tracking
    error vs SPY (the benchmark the book is NOT trying to beat — near-zero correlation is the goal, not alpha).

    HONEST caveats surfaced in the result: the common ETF window in market_price_daily is short (these ETFs were
    ingested recently), TAIL has no price history (its 4% sleeve is renormalized away and disclosed), and prices
    are split- not dividend-adjusted. Every number is BACKTEST / PAPER. Never raises."""
    from . import portfolio_metrics as pm
    weights = proxy_weights()
    result: dict = {"ok": False, "book_type": PROXY_BOOK_TYPE, "labels": ["PAPER", "BACKTEST"]}
    try:
        with get_engine().connect() as conn:
            rets = {tk: _monthly_returns(_month_end_prices(conn, tk)) for tk in weights}
            spy = _monthly_returns(_month_end_prices(conn, "SPY"))
    except Exception as e:
        log.warning("proxy_fidelity_backtest fetch failed: %s", e)
        return {**result, "error": str(e)}

    have = {tk: r for tk, r in rets.items() if r}
    missing = sorted(set(weights) - set(have))
    if not have:
        return {**result, "error": "no_etf_prices"}

    # Common month set across the ETFs that HAVE data (+ SPY, for the benchmark comparison).
    month_sets = [set(r) for r in have.values()] + [set(spy)]
    common = sorted(set.intersection(*month_sets)) if all(month_sets) else []
    if len(common) < 6:
        return {**result, "error": "window_too_short", "common_months": len(common),
                "note": "The retail-proxy ETFs only have a short overlapping price window in market_price_daily."}

    # Renormalize weights over the ETFs we can actually price (drop TAIL etc.), and DISCLOSE.
    avail_w = {tk: weights[tk] for tk in have}
    wsum = sum(avail_w.values()) or 1.0
    norm_w = {tk: w / wsum for tk, w in avail_w.items()}

    port = [sum(norm_w[tk] * have[tk][m] for tk in have) for m in common]
    bench = [spy[m] for m in common]
    perf = pm._perf(port, 12.0, benchmark=bench)     # 12 periods/yr (monthly)
    spy_perf = pm._perf(bench, 12.0)

    # correlation(proxy, SPY) — the "diversification you can audit" number.
    n = len(port)
    mp = sum(port) / n
    mb = sum(bench) / n
    cov = sum((port[i] - mp) * (bench[i] - mb) for i in range(n)) / n
    sp = math.sqrt(sum((x - mp) ** 2 for x in port) / n)
    sb = math.sqrt(sum((x - mb) ** 2 for x in bench) / n)
    corr = (cov / (sp * sb)) if (sp > 0 and sb > 0) else None

    result.update({
        "ok": True,
        "window": {"start": common[0], "end": common[-1], "months": n},
        "priced_etfs": sorted(have), "unpriced_etfs_omitted": missing,
        "renormalized_weights": {k: round(v, 4) for k, v in norm_w.items()},
        "proxy_performance": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in perf.items()},
        "spy_performance": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in spy_perf.items()},
        "vs_sp500": {
            "beta_to_spy": round(perf["beta"], 3) if perf.get("beta") is not None else None,
            "correlation_to_spy": round(corr, 3) if corr is not None else None,
            "tracking_error_ann": round(perf["tracking_error"], 4) if perf.get("tracking_error") else None,
            "ann_excess_return": round(perf["ann_excess_return"], 4) if perf.get("ann_excess_return") is not None else None,
        },
        "fidelity_gap": {
            "sleeves": [{"sleeve": s["sleeve"], "fidelity": s["fidelity"], "lost": s["lost"]} for s in PROXY_SLEEVES],
            "omitted_pods": PROXY_OMITTED_PODS,
            "structural": [
                "No shorting anywhere -> every spread collapses to a long-biased tilt with residual market beta "
                "(the proxy keeps ~0.35-0.45 beta; the real book targets ~0).",
                "Futures/COT/FX pods are not retail-replicable and are omitted (DBMF captures a sliver).",
                "The tail hedge is negative-carry by design.",
            ],
        },
        "caveats": [
            "BACKTEST / PAPER — no capital moved, no trade placed.",
            f"Short common window ({n} months, {common[0]}..{common[-1]}) — these ETFs were only recently "
            "ingested into market_price_daily; this is NOT a multi-regime test.",
            (f"{', '.join(missing)} had no price history and were renormalized out of the backtest "
             f"(their {round((1 - wsum) * 100, 1)}% target weight is redistributed); disclosed, not hidden."
             if missing else "All Version-A ETFs were priced over the window."),
            "market_price_daily closes are split- but not dividend-adjusted -> income-sleeve total return is "
            "slightly understated (consistent with the book's own ETF-leg settlement).",
            "A true proxy-vs-real-book tracking error awaits the book's forward maturity (2027) — the real "
            "book has no realized forward series yet. This measures only the proxy's own character.",
        ],
        "as_of": datetime.now(timezone.utc).date().isoformat(),
    })
    try:
        with open(out_path, "w") as fh:
            json.dump(result, fh, indent=2, default=str)
        result["persisted_to"] = out_path
    except Exception:
        pass
    return result


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    mode = sys.argv[1] if len(sys.argv) > 1 else "registry"
    if mode == "backtest":
        print(json.dumps(proxy_fidelity_backtest(), indent=2, default=str))
    elif mode == "persist":
        print(json.dumps(persist_proxy_book(anchor=(sys.argv[2] if len(sys.argv) > 2 else None)), indent=2, default=str))
    else:
        print(json.dumps(proxy_registry(), indent=2, default=str))
