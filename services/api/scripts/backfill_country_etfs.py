"""Deep + current backfill of the ~20 single-country iShares MSCI ETFs for the
country-rotation pod (1G), from yfinance into market_price_daily.

International at the INSTRUMENT level is the cheapest genuinely-new orthogonal axis
(country macro + FX, distinct from US sectors). Most of these ETFs launched Mar-1996;
Polygon only covered them from 2024-09, so this fills 1996->present. Raw Close
(auto_adjust=False) to match the Polygon convention already in the table (clean splice).
Idempotent (ON CONFLICT upsert, source='yfinance_deep').

Usage (worker, co-located with Neon):
  PYTHONPATH=/app python -m scripts.backfill_country_etfs
"""
from __future__ import annotations

import logging

from sqlalchemy import text

log = logging.getLogger("backfill_country_etfs")

COUNTRY_ETFS = ["EWJ", "EWG", "EWU", "EWC", "EWA", "EWL", "EWQ", "EWP", "EWI", "EWD",
                "EWH", "EWS", "EWN", "EWW", "EWZ", "EWY", "EWT", "EZA", "EWM", "EWK"]
START = "1996-01-01"
END = "2026-08-01"   # through present; overwrites the stale Polygon tail with fresh yfinance (same raw convention)


def backfill(region: str = "us") -> dict:
    """Fetch START->END daily Close per country ETF from yfinance and upsert to market_price_daily. Returns
    {ok, total_rows, per_symbol}. Never raises."""
    try:
        import yfinance as yf
    except Exception as e:  # pragma: no cover
        log.error("yfinance unavailable: %s", e)
        return {"ok": False, "error": f"yfinance unavailable: {e}"}
    from app.db import get_engine
    eng = get_engine()
    total = 0
    per_symbol: dict[str, int] = {}
    for etf in COUNTRY_ETFS:
        try:
            df = yf.download(etf, start=START, end=END, progress=False, auto_adjust=False, actions=False)
            if df is None or df.empty:
                per_symbol[etf] = 0
                continue
            if hasattr(df.columns, "nlevels") and df.columns.nlevels > 1:
                df.columns = df.columns.get_level_values(0)
            rows = []
            for idx, r in df.iterrows():
                try:
                    cl = float(r["Close"])
                except (TypeError, ValueError):
                    continue
                if cl != cl:  # NaN
                    continue
                try:
                    v = r.get("Volume")
                    vol = float(v) if v == v else None
                except Exception:
                    vol = None
                rows.append({"sym": etf, "region": region, "ts": idx.strftime("%Y-%m-%d"),
                             "close": cl, "volume": vol})
            if not rows:
                per_symbol[etf] = 0
                continue
            with eng.connect() as conn:
                conn.execute(text("""
                    INSERT INTO market_price_daily (symbol, region, ts, close, volume, source, updated_at)
                    VALUES (:sym, :region, :ts, :close, :volume, 'yfinance_deep', now())
                    ON CONFLICT (symbol, region, ts) DO UPDATE
                      SET close = EXCLUDED.close,
                          volume = COALESCE(EXCLUDED.volume, market_price_daily.volume),
                          source = EXCLUDED.source, updated_at = now()
                """), rows)
                conn.commit()
            per_symbol[etf] = len(rows)
            total += len(rows)
            log.info("%s: upserted %d rows (%s .. %s)", etf, len(rows), rows[0]["ts"], rows[-1]["ts"])
        except Exception as e:  # noqa: BLE001
            log.warning("%s backfill failed: %s", etf, e)
            per_symbol[etf] = -1
    return {"ok": True, "total_rows": total, "per_symbol": per_symbol}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    res = backfill()
    print(res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
