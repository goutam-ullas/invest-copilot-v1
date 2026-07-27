"""Standalone OPTIONS-TRADING feasibility backtest — HELD-TO-EXPIRY short premium (research only, NEVER trades).

This is the STANDALONE options-engine question: trade the OPTIONS THEMSELVES (sell premium), NOT use options
data to pick underlying stocks. (That cross-sectional equity pod, `options_pod.py`, was de-admitted 62fd2e89 as a
lookahead artifact — a different thing.)

WHY held-to-expiry is the one honestly-backtestable design off Polygon OPRA flat files:
  * Flat files carry per-contract EOD OHLCV+volume ONLY — NO quotes (bid/ask), NO IV/greeks/OI. So any spread is
    an ASSUMPTION, not a measurement, and the EOD "close" is a trade print that can be stale for illiquid strikes.
  * If you SELL premium and HOLD TO EXPIRY, the exit is settlement at INTRINSIC value from the underlying's expiry
    spot (market_price_daily) — deterministic, needs no option quote. => spread paid ONCE (entry), no exit spread,
    no reliance on a trustworthy exit print. This is the ONLY structure that sidesteps the missing-quote problem.
  * PIT-clean by construction: entry uses only entry-day data; exit uses only expiry-day spot. No signal overlap
    (unlike the de-admitted pod). A structural premium harvest, not a predictive signal.

STRATEGIES (all 1-month, sell on each monthly 3rd-Friday expiring the next monthly; returns per $1 UNLEVERED notnl):
  CSP     : cash-secured short put ~PUT_OTM below spot        payoff = credit_p - max(0, Kp - S_exp)
  STRANGLE: short put ~PUT_OTM + short call ~CALL_OTM         payoff = credit_p + credit_c - both intrinsics
  CONDOR  : iron condor (short strangle + long WING wings)    defined risk (payoff per unit width)

RESULT (2026-07-28, 21 monthly cycles 2024-08..2026-06, 11 liquid names SPY/QQQ/IWM + 8 mega-caps, 5% haircut):
  CSP      ann +10.1%  Sharpe 2.29  worst_mo -3.7%  beta_to_SPY 0.18   -> LOOKS great, but see STRANGLE
  STRANGLE ann  -6.4%  Sharpe -0.53 worst_mo -11.5% beta_to_SPY -0.84  -> the delta-neutral VOL premium was NEGATIVE
  CONDOR   ann -36%    Sharpe -0.94 worst_mo -31%                        -> 4-leg spread cost is fatal
  VERDICT: the CSP Sharpe is repackaged EQUITY BETA (selling puts into a 2024-26 bull), NOT an options edge — the
  moment you strip drift by going delta-neutral (strangle) the edge inverts to a loss. CSP survives cost (Sharpe
  1.81 even at a punishing 15% haircut) but is (a) mostly beta, (b) un-validatable in a 21-month crash-free sample
  (short-vol always looks great until the steamroller), (c) negatively-diversifying (the put breaches exactly when
  equities fall). NOT a demonstrated standalone edge. Full writeup: docs/forecasting/options-trading-engine-v1.md

Runs on the Fly worker (S3 flat-file creds + co-located Neon). Self-contained; ship over stdin, run detached:
    python -m app.evals.options_shortvol_backtest
"""
from __future__ import annotations
import sys, json, gzip, statistics, calendar
from datetime import date, timedelta
from collections import defaultdict

try:
    from .options_flatfile import _s3, BUCKET, parse_contract
    from ..db import get_engine
except ImportError:                        # shipped standalone to the Fly worker
    sys.path.insert(0, "/app")
    from app.evals.options_flatfile import _s3, BUCKET, parse_contract
    from app.db import get_engine
from sqlalchemy import text

OPT_DAY = "us_options_opra/day_aggs_v1"
UNIVERSE = ["SPY", "QQQ", "IWM", "NVDA", "TSLA", "AAPL", "MSFT", "AMZN", "META", "GOOGL", "AMD"]
PUT_OTM, CALL_OTM, WING = 0.05, 0.05, 0.05
MIN_TXNS, MIN_VOL, MIN_PX = 30, 50, 0.05   # liquidity floors so the EOD close is a trustworthy-ish mark
HAIRCUTS = [0.0, 0.025, 0.05, 0.10, 0.15, 0.20]


def third_friday(y, m):
    return [d for d in calendar.Calendar().itermonthdates(y, m) if d.month == m and d.weekday() == 4][2]


def monthly_expiries(y0, m0, y1, m1):
    out, y, m = [], y0, m0
    while (y, m) <= (y1, m1):
        out.append(third_friday(y, m)); m += 1
        if m == 13: m = 1; y += 1
    return out


_S3 = _s3()
_spot_cache: dict = {}


def spot_on_or_before(conn, sym, d):
    k = (sym, d.isoformat())
    if k in _spot_cache: return _spot_cache[k]
    r = conn.execute(text("SELECT close FROM market_price_daily WHERE symbol=:s AND region='us' AND ts <= :d "
                          "ORDER BY ts DESC LIMIT 1"), {"s": sym, "d": d.isoformat() + " 23:59:59"}).scalar()
    v = float(r) if r is not None else None
    _spot_cache[k] = v
    return v


def load_day(entry_d, exp_yymmdd, uset):
    """{underlying:{'P':[(strike,close)],'C':[...]}} for liquid contracts expiring exp_yymmdd. Steps back <=3d
    if the entry-day file is missing (holiday). Returns (used_date, data)."""
    for back in range(4):
        d = entry_d - timedelta(days=back)
        key = f"{OPT_DAY}/{d.year}/{d.month:02d}/{d.isoformat()}.csv.gz"
        try:
            body = _S3.get_object(Bucket=BUCKET, Key=key)["Body"].read()
        except Exception:
            continue
        lines = gzip.decompress(body).decode().splitlines()
        ix = {c: i for i, c in enumerate(lines[0].split(","))}
        ti, vi, ci, tri = ix["ticker"], ix["volume"], ix["close"], ix["transactions"]
        out = defaultdict(lambda: {"P": [], "C": []})
        for ln in lines[1:]:
            p = ln.split(",")
            if len(p) <= tri: continue
            tick = p[ti].strip(); pc = parse_contract(tick)
            if not pc: continue
            und, cp, strike = pc
            if und not in uset: continue
            if tick[2:][len(und):len(und) + 6] != exp_yymmdd: continue
            try:
                vol = int(float(p[vi])); txn = int(float(p[tri])); cl = float(p[ci])
            except Exception:
                continue
            if txn < MIN_TXNS or vol < MIN_VOL or cl < MIN_PX: continue
            out[und][cp].append((strike, cl))
        return d, out
    return None, {}


def nearest(strikes, target):
    return min(strikes, key=lambda s: abs(s[0] - target)) if strikes else None


def run():
    eng = get_engine(); exps = monthly_expiries(2024, 8, 2026, 7); uset = set(UNIVERSE); rows = []
    with eng.connect() as conn:
        for i in range(len(exps) - 1):
            E_t, E_n = exps[i], exps[i + 1]
            used_d, data = load_day(E_t, E_n.strftime("%y%m%d"), uset)
            if not data: continue
            per = {h: {"csp": [], "strangle": [], "condor": []} for h in HAIRCUTS}; n_names = 0
            for und in UNIVERSE:
                d = data.get(und)
                if not d: continue
                S0, Sx = spot_on_or_before(conn, und, used_d), spot_on_or_before(conn, und, E_n)
                if not S0 or not Sx or S0 <= 0: continue
                putK = nearest(d["P"], S0 * (1 - PUT_OTM))
                if not putK: continue
                callK = nearest(d["C"], S0 * (1 + CALL_OTM))
                putW = nearest(d["P"], S0 * (1 - PUT_OTM - WING))
                callW = nearest(d["C"], S0 * (1 + CALL_OTM + WING)) if callK else None
                Kp, cp_px = putK; put_intr = max(0.0, Kp - Sx); n_names += 1
                if callK: Kc, cc_px = callK; call_intr = max(0.0, Sx - Kc)
                for h in HAIRCUTS:
                    credit_p = cp_px * (1 - h)
                    per[h]["csp"].append((credit_p - put_intr) / S0)
                    if callK:
                        credit_c = cc_px * (1 - h)
                        per[h]["strangle"].append((credit_p + credit_c - put_intr - call_intr) / S0)
                        if putW and callW and putW[0] < Kp and callW[0] > Kc:
                            KpW, pw_px = putW; KcW, cw_px = callW
                            net = credit_p + credit_c - pw_px * (1 + h) - cw_px * (1 + h)
                            payoff = net - (put_intr - max(0.0, KpW - Sx)) - (call_intr - max(0.0, Sx - KcW))
                            width = (Kp - KpW) + (KcW - Kc)
                            if width > 0: per[h]["condor"].append(payoff / width)
            if n_names == 0: continue
            s0, sx = spot_on_or_before(conn, "SPY", used_d), spot_on_or_before(conn, "SPY", E_n)
            rec = {"month": E_t.isoformat(), "n_names": n_names, "spy_ret": (sx / s0 - 1) if s0 and sx else None}
            for h in HAIRCUTS:
                for st in ("csp", "strangle", "condor"):
                    v = per[h][st]; rec[f"{st}_{h}"] = (sum(v) / len(v)) if v else None
            rows.append(rec)
    return rows


def stats(series):
    s = [x for x in series if x is not None]
    if len(s) < 3: return None
    mu, sd = statistics.mean(s), statistics.pstdev(s)
    return {"n": len(s), "ann_ret": mu * 12, "sharpe": (mu / sd * 12 ** 0.5) if sd else None,
            "worst": min(s), "win_rate": sum(1 for x in s if x > 0) / len(s)}


def beta_alpha(strat, spy):
    pr = [(a, b) for a, b in zip(strat, spy) if a is not None and b is not None]
    if len(pr) < 4: return None
    ys, xs = [a for a, _ in pr], [b for _, b in pr]
    mx, my = statistics.mean(xs), statistics.mean(ys)
    var = statistics.pvariance(xs)
    beta = sum((x - mx) * (y - my) for x, y in pr) / len(pr) / var if var else None
    return {"beta": beta, "alpha_ann": (my - beta * mx) * 12 if beta is not None else None}


def main():
    rows = run()
    spy = [r["spy_ret"] for r in rows]; ss = stats(spy)
    print(f"MONTHS {len(rows)} ({rows[0]['month']}..{rows[-1]['month']}) | SPY long: ann={ss['ann_ret']*100:.1f}% "
          f"sharpe={ss['sharpe']:.2f} worst={ss['worst']*100:.1f}%")
    for st in ("csp", "strangle", "condor"):
        print(f"\n== {st.upper()} == haircut ann_ret sharpe worst win% beta alphaAnn")
        for h in HAIRCUTS:
            ser = [r[f"{st}_{h}"] for r in rows]; s = stats(ser)
            if not s: continue
            ba = beta_alpha(ser, spy) or {}
            print(f"  {h*100:4.1f}%  {s['ann_ret']*100:6.1f}%  {(s['sharpe'] or 0):5.2f}  {s['worst']*100:6.1f}%  "
                  f"{s['win_rate']*100:3.0f}%  {ba.get('beta') or 0:5.2f}  {(ba.get('alpha_ann') or 0)*100:5.1f}%")
    n = len(rows); h = n // 2
    print("\n== SPLIT-HALF OOS (haircut 5%) ==")
    for st in ("csp", "strangle", "condor"):
        for lab, sub in (("H1", rows[:h]), ("H2", rows[h:])):
            s = stats([r[f"{st}_0.05"] for r in sub])
            if s: print(f"  {st:8} {lab} {sub[0]['month']}..{sub[-1]['month']}: ann={s['ann_ret']*100:6.1f}% "
                        f"sharpe={(s['sharpe'] or 0):.2f} worst={s['worst']*100:.1f}%")
    print("\nJSON:" + json.dumps(rows, default=str))


if __name__ == "__main__":
    main()
