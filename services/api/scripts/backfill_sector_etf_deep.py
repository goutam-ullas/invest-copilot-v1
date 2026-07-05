"""Deep-history backfill for the 9 original Select Sector SPDR ETFs (1998→2011).

WHY (2026-07-05, the Factor-#2 regime-component fix): the sector-cycle
conditioner's regime-forward component reads per-regime sector base rates from
`macro_regime_outcomes`, which JOINS regime labels (deep, ~1996+ from FRED) with
sector-ETF monthly returns (from `market_price_daily`). The ETF rows only started
~2010 in prod, so the join was capped at 2010+, where only 2 growth-regimes got
≥3 samples — a THIN base rate that fought the (clean) cross-sectional extension
signal (e.g. it ranked Energy WORST at the 2021-11 anchor because 2010-2022 was
mostly disinflation; energy then ran +55% into 2022).

The 9 original SPDRs launched Dec-1998, so backfilling to inception adds the 2001
+ 2008 recessions and 2002/2009 recoveries and the 2003-08 energy boom. After the
backfill + a `macro_regime_outcomes` rebuild: 26→52 sector rows, expansion-cell
sample_n avg ~106 (was thin), and Energy's expansion-regime forward-return rank
flips from worst → #1 — so the regime component now AGREES with extension that
energy was the cheap/favored sector at 2021-11 (tilt +0.08 → -0.72).

CONVENTION: yfinance `Close` with auto_adjust=False is split-adjusted /
non-dividend-adjusted — VERIFIED to match Polygon's stored close EXACTLY (0.0%
diff at the 2010-2011 overlap for XLE/XLK), so the splice into the existing 2011+
rows is clean (no adjustment-convention level jump). XLRE (2015) / XLC (2018)
can't go deeper — they postdate their sectors — so the deep set is the original 9.

Idempotent (ON CONFLICT upsert, source='yfinance_deep'). Never touches the
extension signal's window (2018-2021 at the 2021 anchor is all pre-existing rows).

Usage (worker):
  PYTHONPATH=/app python -m scripts.backfill_sector_etf_deep
  # then rebuild the base rate:
  PYTHONPATH=/app python -c "from app.engines.macro_regime_outcomes import run_regime_outcomes; print(run_regime_outcomes('us'))"
"""
from __future__ import annotations

import logging

from sqlalchemy import text

log = logging.getLogger("backfill_sector_etf_deep")

# The 9 original Select Sector SPDRs (launched Dec-1998). XLRE/XLC excluded —
# they postdate 1998 and already have full-inception history.
SPDRS = ["XLE", "XLK", "XLF", "XLV", "XLY", "XLP", "XLI", "XLB", "XLU"]
START = "1998-01-01"
END = "2011-06-01"  # small overlap into the existing Polygon rows (identical convention)


def backfill(region: str = "us") -> dict:
    """Fetch 1998→2011 daily Close per SPDR from yfinance and upsert to
    market_price_daily. Returns {ok, total_rows, per_symbol}. Never raises."""
    try:
        import yfinance as yf
    except Exception as e:  # pragma: no cover
        log.error("yfinance unavailable: %s", e)
        return {"ok": False, "error": f"yfinance unavailable: {e}"}

    from app.db import get_engine
    eng = get_engine()
    total = 0
    per_symbol: dict[str, int] = {}
    for etf in SPDRS:
        try:
            df = yf.download(etf, start=START, end=END, progress=False,
                             auto_adjust=False, actions=False)
            if df is None or df.empty:
                per_symbol[etf] = 0
                continue
            if hasattr(df.columns, "nlevels") and df.columns.nlevels > 1:
                df.columns = df.columns.get_level_values(0)
            rows = []
            for idx, r in df.iterrows():
                ts = idx.strftime("%Y-%m-%d")
                try:
                    cl = float(r["Close"])
                except (TypeError, ValueError):
                    continue
                if cl != cl:  # NaN
                    continue
                vol = None
                try:
                    v = r.get("Volume")
                    vol = float(v) if v == v else None
                except Exception:
                    vol = None
                rows.append({"sym": etf, "region": region, "ts": ts,
                             "close": cl, "volume": vol})
            if not rows:
                per_symbol[etf] = 0
                continue
            with eng.connect() as conn:
                conn.execute(text("""
                    INSERT INTO market_price_daily
                      (symbol, region, ts, close, volume, source, updated_at)
                    VALUES (:sym, :region, :ts, :close, :volume, 'yfinance_deep', now())
                    ON CONFLICT (symbol, region, ts) DO UPDATE
                      SET close = EXCLUDED.close,
                          volume = COALESCE(EXCLUDED.volume, market_price_daily.volume),
                          source = EXCLUDED.source, updated_at = now()
                """), rows)
                conn.commit()
            per_symbol[etf] = len(rows)
            total += len(rows)
            log.info("%s: upserted %d rows (%s .. %s)",
                     etf, len(rows), rows[0]["ts"], rows[-1]["ts"])
        except Exception as e:  # noqa: BLE001
            log.warning("%s deep backfill failed: %s", etf, e)
            per_symbol[etf] = -1
    return {"ok": True, "total_rows": total, "per_symbol": per_symbol}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    res = backfill()
    print(res)
    print("\nNEXT: rebuild the regime base rate so it consumes the deep history:")
    print("  python -c \"from app.engines.macro_regime_outcomes import "
          "run_regime_outcomes; print(run_regime_outcomes('us'))\"")
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
