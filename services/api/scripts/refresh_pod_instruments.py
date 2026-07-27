"""Refresh the recent price tail of all pod INSTRUMENT ETFs (sector SPDRs + country ETFs + vol ETFs) via yfinance.

Pod instruments are NOT in the Polygon coverage pipeline — they are yfinance-sourced (source='yfinance_deep')
and kept fresh by manual backfill, and prod's scheduler is deliberately off. This is the single consolidated
"keep pod prices fresh" entry point, run before the monthly cadence (run_monthly_forward_book) so the
deterministic ETF pods (macro_rotation, country_rotation, long_vol_tail_mt) can seal at the CURRENT month.
Futures (@SYM) have their own scripts/backfill_futures.py (different yfinance ticker mapping). Idempotent upsert.

    PYTHONPATH=/app python -m scripts.refresh_pod_instruments
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from sqlalchemy import text

log = logging.getLogger("refresh_pod_instruments")


def _instruments() -> list[str]:
    """Canonical pod-ETF universe, pulled from the pods themselves (DRY) — country + sector + vol."""
    syms: set[str] = set()
    try:
        from app.evals.country_rotation_pod import COUNTRY_ETFS
        syms.update(COUNTRY_ETFS)
    except Exception as e:  # noqa: BLE001
        log.warning("country ETFs unavailable: %s", e)
    try:
        from app.engines.macro_regime_outcomes import _SECTOR_ETFS
        syms.update(_SECTOR_ETFS.values())
    except Exception as e:  # noqa: BLE001
        log.warning("sector ETFs unavailable: %s", e)
    try:
        from app.evals import tailhedge_pod as th
        for attr in ("VOL_ETF", "VOL_ETF_MIDTERM"):
            v = getattr(th, attr, None)
            if v:
                syms.add(v)
        syms.add("VXZ")
    except Exception as e:  # noqa: BLE001
        log.warning("vol ETFs unavailable: %s", e)
    return sorted(syms)


def refresh(lookback_days: int = 180, region: str = "us") -> dict:
    """Fetch the recent `lookback_days` daily Close per pod ETF from yfinance and upsert to market_price_daily.
    Raw Close (auto_adjust=False) matches the existing convention. Returns {ok, total_rows, per_symbol}. Never
    raises."""
    try:
        import yfinance as yf
    except Exception as e:  # pragma: no cover
        log.error("yfinance unavailable: %s", e)
        return {"ok": False, "error": f"yfinance unavailable: {e}"}
    from app.db import get_engine
    eng = get_engine()
    start = (date.today() - timedelta(days=lookback_days)).isoformat()
    end = (date.today() + timedelta(days=1)).isoformat()
    total = 0
    per_symbol: dict[str, int] = {}
    for etf in _instruments():
        try:
            df = yf.download(etf, start=start, end=end, progress=False, auto_adjust=False, actions=False)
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
                if cl != cl:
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
        except Exception as e:  # noqa: BLE001
            log.warning("%s refresh failed: %s", etf, e)
            per_symbol[etf] = -1
    return {"ok": True, "n_instruments": len(per_symbol), "total_rows": total, "per_symbol": per_symbol}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    res = refresh()
    print({k: res[k] for k in ("ok", "n_instruments", "total_rows")} if res.get("ok") else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
