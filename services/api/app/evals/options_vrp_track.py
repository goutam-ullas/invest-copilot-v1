# app/evals/options_vrp_track.py
"""FORWARD paper VOL-RISK-PREMIUM track — delta-neutral short strangle, held to expiry. $0 data. NEVER trades.

The standalone options-trading investigation (options_shortvol_backtest.py + docs/forecasting/
options-trading-engine-v1.md) found NO trustworthy standalone edge on data-in-hand: the CSP's 2.29 Sharpe is
repackaged equity beta (selling puts into a bull), and the DELTA-NEUTRAL short strangle — the honest VRP harvest —
was NEGATIVE over the 21-month sample. BUT 21 months is one crash-free regime; the verdict is under-powered, not
settled. This module keeps the option open at ZERO cost: seal the delta-neutral short strangle each month FORWARD
and let it accumulate a clean, cross-regime VRP read. IF forward VRP turns positive + orthogonal across a real vol
spike, THAT is the evidence that would justify buying ORATS (IV/quotes, 2007+) and building it properly — not
before. This is a research paper-track ONLY: it seals + settles + tracks P&L; it never sends an order.

WHY held-to-expiry is the one honest structure off Polygon OPRA flat files: they carry per-contract EOD OHLCV
only — NO quotes/IV/greeks — so any spread is ASSUMED. Selling premium and holding to expiry pays the spread ONCE
(entry) and settles at INTRINSIC from the underlying's expiry spot (market_price_daily) — deterministic, no exit
quote, PIT-clean (entry uses only entry-day data; exit uses only expiry-day spot).

CONSTRUCTION: on each monthly 3rd-Friday cycle, per liquid underlying sell a ~5% OTM put + ~5% OTM call expiring
the NEXT 3rd Friday; credit = (put_close + call_close) x (1 - HAIRCUT). Per-$1-notional payoff at expiry =
(credit - max(0, Kp - S_exp) - max(0, S_exp - Kc)) / S0. The monthly VRP return = the equal-weight mean across
names. Self-bootstrapping table `options_vrp_track`; write-once per (model_version, expiry, underlying).

Seal needs the S3 flat files (worker-only creds) → run on the Fly worker via the monthly cadence (best-effort).

    python -m app.evals.options_vrp_track seal       # seal the current cycle's strangle (worker)
    python -m app.evals.options_vrp_track settle      # settle matured strangles from expiry spot
    python -m app.evals.options_vrp_track backtest     # summary from settled rows
"""
from __future__ import annotations

import calendar
import json
import logging
from datetime import date, timedelta

from sqlalchemy import text

log = logging.getLogger(__name__)

VRP_MODEL_VERSION = "options_vrp_strangle:v1"
UNIVERSE = ["SPY", "QQQ", "IWM", "NVDA", "TSLA", "AAPL", "MSFT", "AMZN", "META", "GOOGL", "AMD"]
PUT_OTM, CALL_OTM = 0.05, 0.05
HAIRCUT = 0.05                # entry spread assumption (conservative — flat files have no quotes)


def _third_friday(y: int, m: int) -> date:
    return [d for d in calendar.Calendar().itermonthdates(y, m) if d.month == m and d.weekday() == 4][2]


def _latest_third_friday(ref: date) -> date:
    tf = _third_friday(ref.year, ref.month)
    if tf <= ref:
        return tf
    y, m = (ref.year - 1, 12) if ref.month == 1 else (ref.year, ref.month - 1)
    return _third_friday(y, m)


def _next_third_friday(after: date) -> date:
    y, m = (after.year + 1, 1) if after.month == 12 else (after.year, after.month + 1)
    return _third_friday(y, m)


def _ensure_table(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS options_vrp_track (
          model_version TEXT NOT NULL,
          entry_date    TEXT NOT NULL,
          expiry_date   TEXT NOT NULL,
          underlying    TEXT NOT NULL,
          call_strike   DOUBLE PRECISION,
          put_strike    DOUBLE PRECISION,
          credit        DOUBLE PRECISION,
          s0            DOUBLE PRECISION,
          realized_pnl  DOUBLE PRECISION,
          sealed_at     {ts} DEFAULT {now},
          settled_at    {ts},
          PRIMARY KEY (model_version, expiry_date, underlying)
        )
    """))
    conn.commit()


def _spot_on_or_before(conn, sym: str, d: date) -> float | None:
    r = conn.execute(text("SELECT close FROM market_price_daily WHERE symbol=:s AND region='us' AND ts <= :d "
                          "ORDER BY ts DESC LIMIT 1"), {"s": sym, "d": d.isoformat() + " 23:59:59"}).scalar()
    return float(r) if r is not None else None


def seal_month(ref_date: str | None = None, *, model_version: str = VRP_MODEL_VERSION) -> dict:
    """Seal the CURRENT cycle's delta-neutral short strangle (write-once per expiry). entry = latest 3rd Friday
    <= ref (today); expiry = the next 3rd Friday. Reads entry premiums from the S3 flat files (worker-only).
    Never raises; returns {ok, sealed, expiry, ...}."""
    from ..db import get_engine
    ref = date.fromisoformat(ref_date) if ref_date else date.today()
    entry = _latest_third_friday(ref)
    expiry = _next_third_friday(entry)
    try:
        from .options_shortvol_backtest import load_day, nearest        # lazy: eager _s3() only fires here
        used_d, data = load_day(entry, expiry.strftime("%y%m%d"), set(UNIVERSE))
        if not data:
            return {"ok": False, "error": "no_flatfile_data", "entry": entry.isoformat(), "expiry": expiry.isoformat()}
        with get_engine().connect() as conn:
            _ensure_table(conn)
            exists = conn.execute(text("SELECT count(*) FROM options_vrp_track WHERE model_version=:m "
                                       "AND expiry_date=:e"), {"m": model_version, "e": expiry.isoformat()}).scalar()
            if exists:
                return {"ok": True, "sealed": 0, "expiry": expiry.isoformat(), "note": "already_sealed"}
            sealed = 0
            for und in UNIVERSE:
                d = data.get(und)
                if not d:
                    continue
                s0 = _spot_on_or_before(conn, und, used_d)
                if not s0 or s0 <= 0:
                    continue
                putK = nearest(d["P"], s0 * (1 - PUT_OTM))
                callK = nearest(d["C"], s0 * (1 + CALL_OTM))
                if not putK or not callK:
                    continue
                Kp, cp_px = putK
                Kc, cc_px = callK
                credit = (cp_px + cc_px) * (1 - HAIRCUT)
                conn.execute(text("""
                    INSERT INTO options_vrp_track (model_version, entry_date, expiry_date, underlying,
                                                   call_strike, put_strike, credit, s0)
                    VALUES (:m, :en, :ex, :u, :ck, :pk, :cr, :s0)"""),
                    {"m": model_version, "en": used_d.isoformat(), "ex": expiry.isoformat(), "u": und,
                     "ck": float(Kc), "pk": float(Kp), "cr": float(credit), "s0": float(s0)})
                sealed += 1
            conn.commit()
        return {"ok": True, "sealed": sealed, "entry": used_d.isoformat(), "expiry": expiry.isoformat()}
    except Exception as e:
        log.warning("seal_month failed: %s", e)
        return {"ok": False, "error": str(e), "expiry": expiry.isoformat()}


def settle(ref_date: str | None = None, *, model_version: str = VRP_MODEL_VERSION) -> dict:
    """Fill realized_pnl for any strangle whose expiry has passed (PIT: expiry spot from market_price_daily).
    Per-$1-notional payoff = (credit - max(0,Kp-Sx) - max(0,Sx-Kc)) / s0. Never raises."""
    from ..db import get_engine
    ref = date.fromisoformat(ref_date) if ref_date else date.today()
    now_iso = date.today().isoformat()
    try:
        with get_engine().connect() as conn:
            _ensure_table(conn)
            rows = conn.execute(text("SELECT expiry_date, underlying, call_strike, put_strike, credit, s0 "
                                     "FROM options_vrp_track WHERE model_version=:m AND realized_pnl IS NULL "
                                     "AND expiry_date <= :r"), {"m": model_version, "r": ref.isoformat()}).fetchall()
            settled = 0
            for ex, und, Kc, Kp, credit, s0 in rows:
                sx = _spot_on_or_before(conn, und, date.fromisoformat(str(ex)[:10]))
                if not sx or not s0 or s0 <= 0:
                    continue
                pnl = (float(credit) - max(0.0, float(Kp) - sx) - max(0.0, sx - float(Kc))) / float(s0)
                conn.execute(text("UPDATE options_vrp_track SET realized_pnl=:p, settled_at=:t "
                                  "WHERE model_version=:m AND expiry_date=:e AND underlying=:u"),
                              {"p": pnl, "t": now_iso, "m": model_version, "e": ex, "u": und})
                settled += 1
            conn.commit()
        return {"ok": True, "settled": settled, "matured_rows": len(rows)}
    except Exception as e:
        log.warning("settle failed: %s", e)
        return {"ok": False, "error": str(e)}


def net_return_series(*, model_version: str = VRP_MODEL_VERSION) -> dict:
    """{expiry_ym: equal-weight mean realized VRP P&L across names} — settled cycles only. Never raises."""
    from ..db import get_engine
    try:
        with get_engine().connect() as conn:
            _ensure_table(conn)
            rows = conn.execute(text("SELECT expiry_date, realized_pnl FROM options_vrp_track "
                                     "WHERE model_version=:m AND realized_pnl IS NOT NULL"),
                                {"m": model_version}).fetchall()
        from collections import defaultdict
        by = defaultdict(list)
        for ex, pnl in rows:
            by[str(ex)[:7]].append(float(pnl))
        return {ym: sum(v) / len(v) for ym, v in by.items() if v}
    except Exception as e:
        log.warning("net_return_series failed: %s", e)
        return {}


def status(*, model_version: str = VRP_MODEL_VERSION) -> dict:
    from ..db import get_engine
    try:
        with get_engine().connect() as conn:
            _ensure_table(conn)
            r = conn.execute(text("SELECT count(*), SUM(CASE WHEN realized_pnl IS NOT NULL THEN 1 ELSE 0 END), "
                                  "count(DISTINCT expiry_date), min(entry_date), max(expiry_date) "
                                  "FROM options_vrp_track WHERE model_version=:m"), {"m": model_version}).fetchone()
        return {"ok": True, "rows": int(r[0] or 0), "settled": int(r[1] or 0), "cycles": int(r[2] or 0),
                "span": f"{r[3]}..{r[4]}" if r[3] else None}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def backtest(*, model_version: str = VRP_MODEL_VERSION) -> dict:
    """Summary VRP stats from the SETTLED forward track (accumulates — thin until several cycles settle)."""
    s = net_return_series(model_version=model_version)
    if len(s) < 3:
        return {"test": "options_vrp_track", "ok": False, "error": "too_few_settled_cycles", "n": len(s),
                "note": "forward paper track — accumulates one cycle/month; judge after a vol spike is spanned"}
    v = [s[k] for k in sorted(s)]
    mu = sum(v) / len(v)
    sd = (sum((x - mu) ** 2 for x in v) / len(v)) ** 0.5 or 1e-9
    dates = sorted(s)
    return {"test": "options_vrp_track", "ok": True, "n_months": len(v), "span": f"{dates[0]}..{dates[-1]}",
            "ann_ret": round(mu * 12, 4), "sharpe_ann": round(mu / sd * (12 ** 0.5), 3),
            "worst_month": round(min(v), 4), "win_rate": round(sum(1 for x in v if x > 0) / len(v), 3),
            "note": "delta-neutral short strangle, held-to-expiry, net of 5% entry haircut; NEVER trades"}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "status"
    if mode == "seal":
        print(json.dumps(seal_month(), indent=2, default=str))
    elif mode == "settle":
        print(json.dumps(settle(), indent=2, default=str))
    elif mode == "backtest":
        print(json.dumps(backtest(), indent=2, default=str))
    else:
        print(json.dumps(status(), indent=2, default=str))
