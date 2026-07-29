# app/evals/options_hf_backtest.py
"""HIGHER-FREQUENCY held-to-expiry short-premium feasibility backtest (research only, NEVER trades).

The parallel HF track. The MONTHLY held-to-expiry investigation (`options_shortvol_backtest.py`) found the
CSP's Sharpe was repackaged equity beta and the delta-neutral strangle VRP was NEGATIVE — but on just 21 monthly
cycles / one crash-free regime. THIS module asks whether a *shorter-dated* premium harvest (overnight 1DTE and
weekly ~5DTE) — the 0-5 DTE band where the "0DTE premium" narrative lives — shows anything different, with far
more statistical power (52-250x more cycles on the same 2yr window).

WHY held-to-expiry is STILL the only honest structure off Polygon OPRA flat files (unchanged from the monthly
work): flat files carry per-contract EOD OHLCV+volume+transactions ONLY — NO quotes (bid/ask), NO IV/greeks/OI,
and EOD marks only (no intraday). So (a) any spread is an ASSUMPTION (swept as a haircut), and (b) TRUE intraday
0DTE (enter 9:30, exit 15:55) is NOT backtestable on this data. The one thing that IS honest: SELL premium at the
entry-day EOD close and HOLD TO EXPIRY — the exit is deterministic intrinsic settlement from the underlying's
expiry-day spot (market_price_daily), so the spread is paid ONCE (entry), needs no exit quote, and is PIT-clean
by construction (entry uses only entry-day data; exit uses only expiry-day spot — no signal/return overlap, unlike
the de-admitted `options_pod.py`).

CADENCES (each is a non-overlapping sequence of held-to-expiry short-premium cycles):
  overnight : every trading day T, sell a contract expiring the NEXT listed expiry <=4 cal days out (~1 trading
              day; Fri->Mon spans the weekend). ~250 cycles/yr.
  weekly    : each Friday, sell a contract expiring the next Friday-ish listed expiry (5-9 cal days). ~52/yr.
  monthly   : each 3rd Friday, sell expiring the next 3rd-Friday-ish listed expiry (25-35 cal days). ~12/yr
              (reproduces the anchor result for comparability).

STRUCTURES (per $1 of unlevered underlying notional; entry credit haircut `h` models the assumed spread):
  csp      : short ~PUT_OTM put                     payoff = credit_p*(1-h) - max(0, Kp - S_exp)
  strangle : short ~PUT_OTM put + ~CALL_OTM call    payoff = (cp+cc)*(1-h) - put_intr - call_intr   (delta-neutral-ish)
  straddle : short ATM put + ATM call               payoff = (cp+cc)*(1-h) - put_intr - call_intr   (max-vega VRP)

The delta-neutral strangle/straddle is the HONEST VRP read; CSP is retained to show the beta contamination.

The HAIRCUT SWEEP is the forecasting-vs-execution test: if the delta-neutral VRP is only positive at an
unrealistically tight assumed spread, the "edge" is spread capture (execution) we structurally cannot harvest;
if it survives a realistic haircut, it is a genuine vol/forecasting edge worth a forward paper track.

Two phases (build once, analyze many times; reproducible + auditable):
  build : download entry-day OPRA files (worker-only S3 creds), extract the ~PUT_OTM/ATM legs per (cadence, name,
          expiry) into Neon `options_hf_cycles`. Idempotent + resumable via `options_hf_ingest_log`. Store entry
          legs ONLY (tiny) — settlement is computed at analysis time from spot.
  run   : read cycles + expiry spot, compute per-structure/per-haircut returns, stats, split-half OOS, per-regime
          (vol-spike windows), and the VRP TERM STRUCTURE across cadences. No S3 needed.

Self-contained (inline import fallback to /app) so `build` runs on the Fly worker shipped over stdin.

    python -m app.evals.options_hf_backtest build --start 2024-08-01 --end 2026-06-30 --limit-days 40
    python -m app.evals.options_hf_backtest run
"""
from __future__ import annotations

import calendar
import gzip
import json
import logging
import os
import statistics
from datetime import date, datetime, timedelta

from sqlalchemy import text

try:
    from .options_flatfile import _s3, BUCKET, parse_contract
    from ..db import get_engine
except ImportError:                        # shipped standalone to the Fly worker
    import sys
    sys.path.insert(0, "/app")
    from app.evals.options_flatfile import _s3, BUCKET, parse_contract
    from app.db import get_engine

log = logging.getLogger(__name__)

OPT_DAY = "us_options_opra/day_aggs_v1"
# Index ETFs (clean, penny-wide, daily expiries) + liquid mega-caps (single-name contrast, wider spreads).
UNIVERSE = ["SPY", "QQQ", "IWM", "NVDA", "TSLA", "AAPL", "MSFT", "AMZN", "META", "GOOGL", "AMD"]
INDEX_ETFS = {"SPY", "QQQ", "IWM"}
PUT_OTM, CALL_OTM = 0.05, 0.05
MIN_TXNS, MIN_VOL, MIN_PX = 20, 30, 0.05    # liquidity floors so the entry EOD close is a trustworthy-ish mark
HAIRCUTS = [0.0, 0.02, 0.05, 0.10, 0.20, 0.35]   # assumed one-sided entry spread as a fraction of premium
MODEL_VERSION = "options_hf:v1"

# Cadence windows: (min_cal_days, max_cal_days) for the target expiry after the entry day.
CADENCES = {
    "overnight": (1, 4),
    "weekly": (5, 9),
    "monthly": (25, 38),
}


# ---------------------------------------------------------------- expiry / calendar helpers
def _third_friday(y: int, m: int) -> date:
    return [d for d in calendar.Calendar().itermonthdates(y, m) if d.month == m and d.weekday() == 4][2]


def _is_third_friday(d: date) -> bool:
    return d.weekday() == 4 and _third_friday(d.year, d.month) == d


def cadences_for_entry(d: date) -> list[str]:
    """Which cadences ENTER on trading day d. overnight: every day. weekly: Fridays. monthly: 3rd Fridays."""
    out = ["overnight"]
    if d.weekday() == 4:
        out.append("weekly")
        if _is_third_friday(d):
            out.append("monthly")
    return out


def _parse_expiry(ticker: str, root: str) -> date | None:
    body = ticker[2:]
    yymmdd = body[len(root):len(root) + 6]
    try:
        return date(2000 + int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:6]))
    except Exception:
        return None


# ---------------------------------------------------------------- storage
def _ensure_tables(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    dbl = "REAL" if is_sqlite else "DOUBLE PRECISION"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS options_hf_cycles (
          model_version TEXT NOT NULL,
          cadence       TEXT NOT NULL,
          entry_date    TEXT NOT NULL,
          expiry_date   TEXT NOT NULL,
          underlying    TEXT NOT NULL,
          s0            {dbl},
          dte_cal       INTEGER,
          put_strike    {dbl},  put_close   {dbl},  put_txn INTEGER,
          call_strike   {dbl},  call_close  {dbl},  call_txn INTEGER,
          atmp_strike   {dbl},  atmp_close  {dbl},
          atmc_strike   {dbl},  atmc_close  {dbl},
          PRIMARY KEY (model_version, cadence, entry_date, underlying)
        )
    """))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_hf_cycles_cad ON options_hf_cycles(cadence, entry_date)"))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS options_hf_ingest_log (
          entry_date  TEXT PRIMARY KEY,
          cycles      INTEGER
        )
    """))
    conn.commit()


def _spot_on_or_before(conn, sym: str, d: date) -> float | None:
    r = conn.execute(text("SELECT close FROM market_price_daily WHERE symbol=:s AND region='us' AND ts <= :d "
                          "AND close IS NOT NULL ORDER BY ts DESC LIMIT 1"),
                     {"s": sym, "d": d.isoformat() + " 23:59:59"}).scalar()
    return float(r) if r is not None else None


def _nearest(strikes: list[tuple], target: float):
    return min(strikes, key=lambda s: abs(s[0] - target)) if strikes else None


# ---------------------------------------------------------------- build (worker: S3)
def _extract_day(raw: str) -> dict:
    """{underlying: {expiry: {'P': [(strike, close, txn)], 'C': [...]}}} for the UNIVERSE, liquid contracts only."""
    lines = raw.splitlines()
    if not lines:
        return {}
    ix = {c: i for i, c in enumerate(lines[0].split(","))}
    ti, vi, ci, tri = ix["ticker"], ix["volume"], ix["close"], ix["transactions"]
    uset = set(UNIVERSE)
    out: dict = {}
    for ln in lines[1:]:
        p = ln.split(",")
        if len(p) <= tri:
            continue
        tick = p[ti].strip()
        pc = parse_contract(tick)
        if not pc:
            continue
        und, cp, strike = pc
        if und not in uset:
            continue
        try:
            vol = int(float(p[vi])); txn = int(float(p[tri])); cl = float(p[ci])
        except Exception:
            continue
        if txn < MIN_TXNS or vol < MIN_VOL or cl < MIN_PX:
            continue
        exp = _parse_expiry(tick, und)
        if not exp:
            continue
        out.setdefault(und, {}).setdefault(exp, {"P": [], "C": []})[cp].append((strike, cl, txn))
    return out


def _build_cycles_for_day(conn, entry: date, day_data: dict) -> int:
    """From one entry day's extracted contracts, build + store cycle entries for each applicable cadence."""
    cads = cadences_for_entry(entry)
    written = 0
    for und in UNIVERSE:
        exps = day_data.get(und)
        if not exps:
            continue
        s0 = _spot_on_or_before(conn, und, entry)
        if not s0 or s0 <= 0:
            continue
        for cad in cads:
            lo, hi = CADENCES[cad]
            # candidate target expiries in the cadence window, with both P and C legs present
            cands = sorted([e for e in exps if lo <= (e - entry).days <= hi
                            and exps[e]["P"] and exps[e]["C"]], key=lambda e: (e - entry).days)
            if not cands:
                continue
            target = cands[0]
            legs = exps[target]
            putK = _nearest(legs["P"], s0 * (1 - PUT_OTM))
            callK = _nearest(legs["C"], s0 * (1 + CALL_OTM))
            atmp = _nearest(legs["P"], s0)
            atmc = _nearest(legs["C"], s0)
            if not (putK and callK and atmp and atmc):
                continue
            conn.execute(text("""
                INSERT INTO options_hf_cycles
                  (model_version, cadence, entry_date, expiry_date, underlying, s0, dte_cal,
                   put_strike, put_close, put_txn, call_strike, call_close, call_txn,
                   atmp_strike, atmp_close, atmc_strike, atmc_close)
                VALUES (:m,:c,:en,:ex,:u,:s0,:dte,:pk,:pc,:pt,:ck,:cc,:ct,:apk,:apc,:ack,:acc)
                ON CONFLICT (model_version, cadence, entry_date, underlying) DO NOTHING
            """), {"m": MODEL_VERSION, "c": cad, "en": entry.isoformat(), "ex": target.isoformat(),
                   "u": und, "s0": float(s0), "dte": (target - entry).days,
                   "pk": float(putK[0]), "pc": float(putK[1]), "pt": int(putK[2]),
                   "ck": float(callK[0]), "cc": float(callK[1]), "ct": int(callK[2]),
                   "apk": float(atmp[0]), "apc": float(atmp[1]),
                   "ack": float(atmc[0]), "acc": float(atmc[1])})
            written += 1
    return written


def build(*, start: str = "2024-08-01", end: str | None = None, limit_days: int | None = None,
          progress_every: int = 5) -> dict:
    """Download entry-day OPRA files, extract legs, store cycles. Resumable via options_hf_ingest_log.
    Iterates weekdays start..end; skips days already logged and days with no S3 file (holidays)."""
    end_d = date.fromisoformat(end) if end else date.today()
    start_d = date.fromisoformat(start)
    eng = get_engine()
    with eng.connect() as conn:
        _ensure_tables(conn)
        done = {r[0] for r in conn.execute(text("SELECT entry_date FROM options_hf_ingest_log")).fetchall()}
    s3 = _s3()
    stats = {"days_done": 0, "days_missing": 0, "cycles": 0, "first": None, "last": None}
    todo = []
    d = start_d
    while d <= end_d:
        if d.weekday() < 5 and d.isoformat() not in done:
            todo.append(d)
        d += timedelta(days=1)
    if limit_days:
        todo = todo[:limit_days]
    log.info("hf build: %d entry-days todo", len(todo))
    with eng.connect() as conn:
        for n, entry in enumerate(todo, 1):
            key = f"{OPT_DAY}/{entry.year}/{entry.month:02d}/{entry.isoformat()}.csv.gz"
            try:
                body = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read()
            except Exception:
                stats["days_missing"] += 1
                continue
            try:
                day_data = _extract_day(gzip.decompress(body).decode())
                w = _build_cycles_for_day(conn, entry, day_data)
                conn.execute(text("INSERT INTO options_hf_ingest_log (entry_date, cycles) VALUES (:e,:c) "
                                  "ON CONFLICT (entry_date) DO UPDATE SET cycles=EXCLUDED.cycles"),
                             {"e": entry.isoformat(), "c": w})
                conn.commit()
                stats["days_done"] += 1; stats["cycles"] += w
                stats["first"] = stats["first"] or entry.isoformat(); stats["last"] = entry.isoformat()
                if n % progress_every == 0:
                    log.info("… %d/%d days, %d cycles", n, len(todo), stats["cycles"])
                    try:
                        open("/tmp/hf_build_progress.txt", "w").write(f"{n}/{len(todo)} last={entry} cyc={stats['cycles']}")
                    except Exception:
                        pass
            except Exception as e:
                log.warning("build %s failed: %s", entry, str(e)[:160])
    return stats


# ---------------------------------------------------------------- run / analyze (no S3)
def _cycle_returns(conn, cad: str, haircut: float) -> list[dict]:
    """Per settled cycle: {entry, expiry, und, dte, csp, strangle, straddle, spy_ret}. Settlement from expiry spot."""
    rows = conn.execute(text("""
        SELECT entry_date, expiry_date, underlying, s0, dte_cal,
               put_strike, put_close, call_strike, call_close,
               atmp_strike, atmp_close, atmc_strike, atmc_close
        FROM options_hf_cycles WHERE model_version=:m AND cadence=:c ORDER BY entry_date
    """), {"m": MODEL_VERSION, "c": cad}).fetchall()
    today = date.today()
    out = []
    for r in rows:
        (en, ex, und, s0, dte, pk, pc, ck, cc, apk, apc, ack, acc) = r
        exp_d = date.fromisoformat(str(ex)[:10])
        if exp_d >= today:        # not yet expired
            continue
        sx = _spot_on_or_before(conn, und, exp_d)
        s0f = float(s0) if s0 else None
        if not sx or not s0f or s0f <= 0:
            continue
        h = haircut
        put_intr = max(0.0, float(pk) - sx); call_intr = max(0.0, sx - float(ck))
        csp = (float(pc) * (1 - h) - put_intr) / s0f
        strangle = ((float(pc) + float(cc)) * (1 - h) - put_intr - call_intr) / s0f
        atmp_intr = max(0.0, float(apk) - sx); atmc_intr = max(0.0, sx - float(ack))
        straddle = ((float(apc) + float(acc)) * (1 - h) - atmp_intr - atmc_intr) / s0f
        spy_e = _spot_on_or_before(conn, "SPY", date.fromisoformat(str(en)[:10]))
        spy_x = _spot_on_or_before(conn, "SPY", exp_d)
        spy_ret = (spy_x / spy_e - 1) if spy_e and spy_x else None
        out.append({"entry": str(en)[:10], "expiry": exp_d.isoformat(), "und": und, "dte": int(dte or 0),
                    "csp": csp, "strangle": strangle, "straddle": straddle, "spy_ret": spy_ret})
    return out


def _agg_by_period(cycles: list[dict], key: str) -> list[tuple[str, float]]:
    """Equal-weight the structure return across names per entry_date -> [(entry_date, mean_ret)] sorted."""
    from collections import defaultdict
    by = defaultdict(list)
    for c in cycles:
        if c[key] is not None:
            by[c["entry"]].append(c[key])
    return [(d, sum(v) / len(v)) for d, v in sorted(by.items()) if v]


def _stats(series: list[float], periods_per_year: float) -> dict | None:
    s = [x for x in series if x is not None]
    if len(s) < 5:
        return None
    mu, sd = statistics.mean(s), statistics.pstdev(s)
    return {"n": len(s), "mean_per_cycle": mu, "ann_ret": mu * periods_per_year,
            "sharpe": (mu / sd * periods_per_year ** 0.5) if sd else None,
            "worst": min(s), "best": max(s), "win_rate": sum(1 for x in s if x > 0) / len(s)}


def _beta_alpha(pairs: list[tuple[float, float]], periods_per_year: float) -> dict:
    pr = [(a, b) for a, b in pairs if a is not None and b is not None]
    if len(pr) < 5:
        return {}
    ys, xs = [a for a, _ in pr], [b for _, b in pr]
    mx, my = statistics.mean(xs), statistics.mean(ys)
    var = statistics.pvariance(xs)
    if not var:
        return {}
    beta = sum((x - mx) * (y - my) for x, y in pr) / len(pr) / var
    return {"beta": beta, "alpha_ann": (my - beta * mx) * periods_per_year}


def _periods_per_year(period_dates: list[str]) -> float:
    if len(period_dates) < 2:
        return 252.0
    d0 = date.fromisoformat(period_dates[0]); d1 = date.fromisoformat(period_dates[-1])
    years = max((d1 - d0).days / 365.25, 1e-6)
    return len(period_dates) / years


# vol-spike windows in the 2024-08..2026-06 sample (entry dates whose hold spanned a known stress event)
REGIME_WINDOWS = {
    "yen_carry_aug24": ("2024-08-01", "2024-08-12"),
    "dec24_hawkish": ("2024-12-16", "2024-12-23"),
    "tariff_apr25": ("2025-03-28", "2025-04-15"),
}


def run(*, haircuts: list[float] | None = None) -> dict:
    haircuts = haircuts or HAIRCUTS
    eng = get_engine()
    result = {"model_version": MODEL_VERSION, "haircuts": haircuts, "cadences": {}, "term_structure": {}}
    with eng.connect() as conn:
        _ensure_tables(conn)
        for cad in CADENCES:
            cyc_by_h = {h: _cycle_returns(conn, cad, h) for h in haircuts}
            base = cyc_by_h[0.05] if 0.05 in cyc_by_h else cyc_by_h[haircuts[0]]
            if not base:
                result["cadences"][cad] = {"n_cycles": 0, "note": "no settled cycles"}
                continue
            entry_dates = sorted({c["entry"] for c in base})
            ppy = _periods_per_year(entry_dates)
            mean_dte = statistics.mean([c["dte"] for c in base]) if base else None
            cad_out = {"n_cycles": len(base), "n_periods": len(entry_dates), "periods_per_year": round(ppy, 1),
                       "mean_dte_cal": round(mean_dte, 2) if mean_dte else None,
                       "n_names": len({c["und"] for c in base}), "structures": {}}
            for struct in ("csp", "strangle", "straddle"):
                per_h = {}
                for h in haircuts:
                    series = _agg_by_period(cyc_by_h[h], struct)
                    dts = [d for d, _ in series]; vals = [v for _, v in series]
                    st = _stats(vals, ppy)
                    if not st:
                        continue
                    # beta/alpha vs SPY same-window (aggregate spy_ret per entry too)
                    spy_series = dict(_agg_by_period(cyc_by_h[h], "spy_ret"))
                    ba = _beta_alpha([(v, spy_series.get(d)) for d, v in series], ppy)
                    per_h[str(h)] = {**st, **ba}
                cad_out["structures"][struct] = per_h
            # split-half OOS + per-regime at the reference haircut 0.05
            ref = 0.05 if 0.05 in haircuts else haircuts[len(haircuts) // 2]
            cad_out["split_half"] = {}
            cad_out["regime"] = {}
            for struct in ("csp", "strangle", "straddle"):
                series = _agg_by_period(cyc_by_h[ref], struct)
                half = len(series) // 2
                sh = {}
                for lab, sub in (("H1", series[:half]), ("H2", series[half:])):
                    st = _stats([v for _, v in sub], ppy)
                    if st:
                        sh[lab] = {"span": f"{sub[0][0]}..{sub[-1][0]}", "ann_ret": st["ann_ret"],
                                   "sharpe": st["sharpe"], "worst": st["worst"], "n": st["n"]}
                cad_out["split_half"][struct] = sh
                # per-regime: mean structure return for cycles ENTERED within each stress window
                reg = {}
                for rlab, (a, b) in REGIME_WINDOWS.items():
                    vals = [c[struct] for c in cyc_by_h[ref] if a <= c["entry"] <= b and c[struct] is not None]
                    if vals:
                        reg[rlab] = {"n": len(vals), "mean": round(sum(vals) / len(vals), 5), "worst": round(min(vals), 5)}
                cad_out["regime"][struct] = reg
            # index-ETF-only subset (clean, penny-wide) at ref haircut, delta-neutral straddle
            idx_cyc = [c for c in cyc_by_h[ref] if c["und"] in INDEX_ETFS]
            idx_series = _agg_by_period(idx_cyc, "straddle")
            st = _stats([v for _, v in idx_series], ppy)
            cad_out["index_only_straddle"] = st
            result["cadences"][cad] = cad_out

        # TERM STRUCTURE: delta-neutral straddle net-of-haircut Sharpe & ann_ret across cadences
        for h in haircuts:
            row = {}
            for cad in CADENCES:
                cyc = _cycle_returns(conn, cad, h)
                series = _agg_by_period(cyc, "straddle")
                dts = [d for d, _ in series]
                st = _stats([v for _, v in series], _periods_per_year(dts))
                if st:
                    row[cad] = {"ann_ret": round(st["ann_ret"], 4), "sharpe": round(st["sharpe"], 3) if st["sharpe"] else None,
                                "mean_per_cycle": round(st["mean_per_cycle"], 6), "n": st["n"]}
            result["term_structure"][str(h)] = row
    return result


def archive(*, days_back: int = 25) -> dict:
    """FORWARD paper-track top-up (run weekly on the worker; $0). Ingest the last `days_back` trading days so the
    cycle panel keeps accumulating before the ~2yr OPRA entitlement window slides past them. The forward track =
    this + `run` (settlement is automatic once the underlying's expiry spot lands in market_price_daily). Lets the
    delta-neutral SHORT-DATED index straddle accrue across a real vol spike — the only $0 evidence that could ever
    justify buying IV data. DORMANT until the prod scheduler is enabled; interim = run this line on the worker."""
    start = (date.today() - timedelta(days=days_back)).isoformat()
    st = build(start=start, end=date.today().isoformat())
    st["mode"] = "archive"; st["window"] = f"{start}..{date.today().isoformat()}"
    return st


def status() -> dict:
    eng = get_engine()
    with eng.connect() as conn:
        _ensure_tables(conn)
        r = conn.execute(text("SELECT cadence, count(*), count(DISTINCT entry_date), min(entry_date), max(entry_date) "
                              "FROM options_hf_cycles WHERE model_version=:m GROUP BY cadence"),
                         {"m": MODEL_VERSION}).fetchall()
        days = conn.execute(text("SELECT count(*) FROM options_hf_ingest_log")).scalar()
    return {"ingest_days": int(days or 0),
            "by_cadence": {row[0]: {"cycles": row[1], "entry_days": row[2], "span": f"{row[3]}..{row[4]}"} for row in r}}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import argparse
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    b = sub.add_parser("build"); b.add_argument("--start", default="2024-08-01"); b.add_argument("--end", default=None)
    b.add_argument("--limit-days", type=int, default=None)
    ar = sub.add_parser("archive"); ar.add_argument("--days-back", type=int, default=25)
    sub.add_parser("run"); sub.add_parser("status")
    a = ap.parse_args()
    if a.cmd == "build":
        print(json.dumps(build(start=a.start, end=a.end, limit_days=a.limit_days), indent=2, default=str))
        print(json.dumps(status(), indent=2, default=str))
    elif a.cmd == "archive":
        print(json.dumps(archive(days_back=a.days_back), indent=2, default=str))
        print(json.dumps(status(), indent=2, default=str))
    elif a.cmd == "run":
        print(json.dumps(run(), indent=2, default=str))
    else:
        print(json.dumps(status(), indent=2, default=str))
