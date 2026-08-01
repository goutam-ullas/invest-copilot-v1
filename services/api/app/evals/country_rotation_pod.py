# app/evals/country_rotation_pod.py
"""COUNTRY / REGIONAL-EQUITY ROTATION pod — cross-country L/S on liquid single-country ETFs.

1G in the 10x-plan: the cheapest genuinely-NEW orthogonal axis once the free US-equity axes are exhausted.
International at the INSTRUMENT level (country ETFs) is orthogonal + free — a DIFFERENT return driver (country
macro + currency) from the US-SECTOR `macro_rotation` pod and the US-index futures trend. Same PROVEN construction
as `rotation_pod` (cross-sectional 12m momentum + regime-conditional base rate + credit-crisis flat guard), on a
~20-country ETF universe instead of the 11 sector SPDRs, reusing that pod's universe-agnostic helpers.

WHY DOLLAR-NEUTRAL CROSS-SECTIONAL IS RIGHT HERE (and not the demean-strips-alpha trap): country rotation alpha
is RELATIVE (which country outperforms), so the cross-sectional demean strips the unwanted GLOBAL-EQUITY BETA and
KEEPS the relative-country rotation alpha — the OPPOSITE of the cross-asset carry case, where the demean stripped
the directional (per-market) alpha. So L/S rotation is the correct, orthogonality-preserving construction.

DETERMINISTIC + PIT + DEEP (survivorship-free — ETFs don't delist): country ETFs backfilled to inception
(mostly 1996+) via yfinance. Plugs into the pod harness: {ETF: weight} -> paper_book_positions
(book_type='country_rotation', model_version 'country_rotation:v1') -> write-once sealed -> settle ~90d ->
combined_book (admission judged on corr-to-book / crisis-hedge, like the sector pod). NEVER trades or moves money.

    python -m app.evals.country_rotation_pod backtest     # deep walk-forward + per-regime + corr_to_SPY
    python -m app.evals.country_rotation_pod snapshot      # persist + seal today's country-rotation book
"""
from __future__ import annotations

import json
import logging

from sqlalchemy import text

from .rotation_pod import (_regime_labels, sector_scores, _rotation_weights, _prev_ym, _next_ym,
                           MOM_LOOKBACK_M)

from . import cost_model as _cm

# TOTAL RETURN: reads close_tr, not close. `close` is split-adjusted ONLY, so this pod was
# dividend-blind in BOTH signal and realized return (TLT −3.44%/yr, HYG −6.31%/yr). NULL must
# stay NULL — an instrument without coverage is ABSENT from the book, never silently priced
# off `close`. See app/evals/price_source.py.
log = logging.getLogger(__name__)

# Country ETFs are ~4x the spread of the broad ETFs carry_pod trades. This module was
# IMPORTING carry_pod.COST_BPS, so it silently inherited the wrong instrument class.
COST_BPS = _cm.cost_bps_for("country_rotation")   # etf_country

COUNTRY_MODEL_VERSION = "country_rotation:v1"
COUNTRY_HORIZON_DAYS = 90
TOP_K = 4     # long top-4 / short bottom-4 of ~20 countries (more breadth than the 11-sector pod's 3)
# Liquid single-country iShares MSCI ETFs (mostly launched 1996; EM ones 2000-03). Deep survivorship-free panel.
COUNTRY_ETFS = ["EWJ", "EWG", "EWU", "EWC", "EWA", "EWL", "EWQ", "EWP", "EWI", "EWD",
                "EWH", "EWS", "EWN", "EWW", "EWZ", "EWY", "EWT", "EZA", "EWM", "EWK"]


def _load_country_monthly_returns(conn):
    """{etf: {'YYYY-MM': monthly_return}} for the country ETFs, from market_price_daily (deep to inception)."""
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    out, country_of = {}, {}
    for etf in COUNTRY_ETFS:
        rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol=:s AND close_tr IS NOT NULL "
                                 "ORDER BY ts"), {"s": etf}).fetchall()
        closes = _monthly_closes_from_history([{"ts": str(r[0]), "close": r[1]} for r in rows])
        out[etf] = _monthly_returns_from_closes(closes)
        country_of[etf] = "country"
    return out, country_of


def backtest(*, use_db: bool = True) -> dict:
    """Deep monthly walk-forward: rank countries by the PIT signal at month t (data <= t), hold the L/S ETF book
    for t+1, string the net returns. Report Sharpe/maxDD, per-regime, corr_to_SPY. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .deep_backbone import _regime
    from .combined_book import _pearson
    from collections import defaultdict
    with get_engine().connect() as conn:
        mret, country_of = _load_country_monthly_returns(conn)
        all_months = sorted({m for e in mret for m in mret[e]})
        labels, crisis = _regime_labels(conn, all_months)
        from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
        spy_rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol='SPY' "
                                     "AND close_tr IS NOT NULL ORDER BY ts")).fetchall()
        spy_ret = _monthly_returns_from_closes(_monthly_closes_from_history(
            [{"ts": str(r[0]), "close": r[1]} for r in spy_rows]))
    gross, net, turns, prev = [], [], [], {}
    reg_ret = defaultdict(list)
    dates = []
    for i in range(MOM_LOOKBACK_M + 6, len(all_months) - 1):
        t, nxt = all_months[i], all_months[i + 1]
        w = {} if t in crisis else _rotation_weights(sector_scores(t, mret, country_of, labels), top_k=TOP_K)
        r = sum(wt * (mret[e].get(nxt) or 0.0) for e, wt in w.items()) if w else 0.0
        turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
        gross.append(r); net.append(r - COST_BPS / 10000.0 * turn); turns.append(turn); prev = w
        dates.append(nxt)
        reg_ret[_regime(f"{nxt}-15")].append(r - COST_BPS / 10000.0 * turn)
    if len(net) < 24:
        return {"test": "country_rotation_pod", "ok": False, "error": "insufficient_history", "n": len(net)}
    ppy = 12.0
    _, _, sh_g = _sharpe(gross, ppy); _, _, sh_n = _sharpe(net, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(net)
    per_regime = {reg: {"n": len(v), "sharpe": (round(_sharpe(v, ppy)[2], 3) if len(v) >= 6 else None)}
                  for reg, v in reg_ret.items()}
    aligned = [(net[i], spy_ret.get(dates[i])) for i in range(len(net)) if spy_ret.get(dates[i]) is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 12 else None
    return {"test": "country_rotation_pod", "ok": True, "n_months": len(net), "n_countries": len(COUNTRY_ETFS),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None, "crisis_months": len(crisis),
            "avg_turnover": round(sum(turns) / len(turns), 3) if turns else None,
            "sharpe_gross": round(sh_g or 0, 3), "sharpe_net10bps": round(sh_n or 0, 3),
            "max_drawdown": round(mdd or 0, 3), "calmar": round(calmar or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "per_regime_net": per_regime,
            "caveats": ["Cross-country L/S (dollar-neutral) — the demean strips global-equity BETA, keeps relative "
                        "rotation alpha. Admission judged on corr-to-book / crisis-hedge, like the sector pod.",
                        "Momentum + regime base rate + credit-crisis flat guard (reused from rotation_pod).",
                        "Raw-close returns (div-blind, matches the sector pod convention) — a v2 refinement."]}


def net_return_series() -> dict:
    """{ 'YYYY-MM': net monthly return } of the deterministic country-rotation backtest — for the corr-to-book
    gate, MV weighting, and cross-pod analysis. Deterministic + PIT. Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            mret, country_of = _load_country_monthly_returns(conn)
            all_months = sorted({m for e in mret for m in mret[e]})
            labels, crisis = _regime_labels(conn, all_months)
        prev: dict = {}
        for i in range(MOM_LOOKBACK_M + 6, len(all_months) - 1):
            t, nxt = all_months[i], all_months[i + 1]
            w = {} if t in crisis else _rotation_weights(sector_scores(t, mret, country_of, labels), top_k=TOP_K)
            r = sum(wt * (mret[e].get(nxt) or 0.0) for e, wt in w.items()) if w else 0.0
            turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
            out[nxt] = r - COST_BPS / 10000.0 * turn
            prev = w
    except Exception as e:
        log.warning("country_rotation net_return_series failed: %s", e)
        return {}
    return out


def persist_country_book(anchor: str | None = None, *, model_version: str = COUNTRY_MODEL_VERSION,
                         book_type: str = "country_rotation", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the country-rotation ETF book at `anchor`. Flat (cash) in a credit crisis.
    Write-once sealed via the shared _persist_book. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            mret, country_of = _load_country_monthly_returns(conn)
            months = sorted({m for e in mret for m in mret[e] if m <= ym})
            labels, crisis = _regime_labels(conn, months)
            if ym in crisis:
                return {"ok": True, "anchor": anchor, "flat": True, "reason": "credit_crisis_guard",
                        "model_version": model_version, "n_positions": 0}
            weights = _rotation_weights(sector_scores(ym, mret, country_of, labels), top_k=TOP_K)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            sectors = {etf: "country" for etf in weights}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_country_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"COUNTRY-ROTATION POD: {o.get('error')} (n={o.get('n')})"
    return "\n".join([
        f"COUNTRY-ROTATION POD (cross-country L/S): months={o['n_months']} countries={o['n_countries']} "
        f"span={o['span']} crisis_flat={o['crisis_months']}",
        f"  Sharpe gross={o['sharpe_gross']} net10bps={o['sharpe_net10bps']} maxDD={o['max_drawdown']} "
        f"calmar={o['calmar']} turnover={o['avg_turnover']} | corr_to_SPY={o.get('corr_to_spy')}",
        "  per-regime (net): " + ", ".join(f"{k}={v['sharpe']}(n{v['n']})" for k, v in o["per_regime_net"].items()),
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_country_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
